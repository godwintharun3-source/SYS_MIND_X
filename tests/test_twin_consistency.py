"""Unit, integration, consistency, and safety tests for Day 089 Digital Twin Consistency Report."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.twin_consistency import (
    TwinConsistencyAuditResult,
    TwinConsistencyPackagingValidator,
)
from system_mind.twin.consistency import (
    ConsistencyCategory,
    ConsistencyCheckSummary,
    ConsistencyIssue,
    ConsistencyReportConfig,
    ConsistencySeverity,
    DigitalTwinConsistencyEngine,
    DigitalTwinConsistencyReport,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import (
    TwinEntity,
    TwinEntityType,
    TwinRelationship,
    TwinRelationType,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0024 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0024_up_and_down_lifecycle(memory_db: sqlite3.Connection):
    """Validates that migration 0024 UP creates schema/indices and DOWN cleanly drops them."""
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='consistency_check_reports';"
    )
    assert cursor.fetchone() is not None

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='consistency_issue_records';"
    )
    assert cursor.fetchone() is not None

    # Check indices exist
    for idx_name in [
        "idx_consistency_reports_device_time",
        "idx_consistency_issues_report_severity",
        "idx_consistency_issues_entity",
        "idx_consistency_issues_rule",
    ]:
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?;",
            (idx_name,),
        )
        assert cursor.fetchone() is not None, f"Index {idx_name} missing"

    # Verify check constraint for scan_proves_safe = 0 on consistency_check_reports
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO consistency_check_reports (
                report_id, device_id, executed_at_iso, executed_at_epoch_ms,
                overall_healthy, total_checks, passed_checks, failed_checks,
                critical_issues_count, high_issues_count, medium_issues_count,
                low_issues_count, summary_json, scan_proves_safe
            ) VALUES ('r-bad', 'dev-1', '2026-11-23T00:00:00Z', 1000, 1, 1, 1, 0, 0, 0, 0, 0, '{}', 1);
            """
        )

    # Verify check constraint for scan_proves_safe = 0 on consistency_issue_records
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO consistency_issue_records (
                issue_id, report_id, rule_code, category, severity,
                entity_urn, description, details_json, suggested_action,
                detected_at_epoch_ms, scan_proves_safe
            ) VALUES ('iss-bad', 'r-1', 'RULE-1', 'REFERENTIAL_INTEGRITY', 'HIGH',
                      'urn:1', 'bad', '{}', 'FIX', 1000, 1);
            """
        )

    # Test DOWN migration
    mig_file = (
        ROOT_DIR
        / "src/system_mind/database/migrations/0024_digital_twin_consistency_reports.sql"
    )
    sql = mig_file.read_text(encoding="utf-8")
    down_sql = sql.split("-- DOWN")[1]
    memory_db.executescript(down_sql)

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='consistency_check_reports';"
    )
    assert cursor.fetchone() is None

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='consistency_issue_records';"
    )
    assert cursor.fetchone() is None

    # Re-apply UP migration
    up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
    memory_db.executescript(up_sql)


def test_dataclass_invariants_and_charter_contracts():
    """Enforces non-negotiable Charter invariant SC-03: scan_proves_safe is NEVER True."""
    # ConsistencyIssue invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        ConsistencyIssue(
            issue_id="iss-1",
            rule_code="RULE-TEST-01",
            category=ConsistencyCategory.REFERENTIAL_INTEGRITY,
            severity=ConsistencySeverity.HIGH,
            description="Test issue",
            scan_proves_safe=True,  # VIOLATION!
        )

    # ConsistencyCheckSummary invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        ConsistencyCheckSummary(
            rule_code="RULE-TEST-01",
            rule_name="Test Rule",
            category=ConsistencyCategory.REFERENTIAL_INTEGRITY,
            passed=True,
            issue_count=0,
            scan_proves_safe=True,  # VIOLATION!
        )

    # ConsistencyReportConfig invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        ConsistencyReportConfig(scan_proves_safe=True)

    # DigitalTwinConsistencyReport invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        DigitalTwinConsistencyReport(
            report_id="rep-1",
            device_id="dev-1",
            executed_at_iso="2026-11-23T00:00:00Z",
            executed_at_epoch_ms=1000,
            overall_healthy=True,
            total_checks=1,
            passed_checks=1,
            failed_checks=0,
            critical_issues_count=0,
            high_issues_count=0,
            medium_issues_count=0,
            low_issues_count=0,
            check_summaries=[],
            issues=[],
            scan_proves_safe=True,  # VIOLATION!
        )


def test_clean_state_consistency_report(memory_db: sqlite3.Connection):
    """Verifies that an empty or coherent digital twin produces an overall healthy report."""
    graph = DigitalTwinGraph()
    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=graph, device_id="dev-clean")

    report = engine.generate_consistency_report(persist=True)
    assert report.overall_healthy is True
    assert report.total_checks == 6
    assert report.passed_checks == 6
    assert report.failed_checks == 0
    assert report.critical_issues_count == 0
    assert report.high_issues_count == 0
    assert len(report.issues) == 0
    assert report.scan_proves_safe is False


def test_graph_referential_integrity_orphan_edge(memory_db: sqlite3.Connection):
    """Detects in-memory and database orphan relationships (INV-CONS-01)."""
    graph = DigitalTwinGraph()
    root = TwinEntity(
        entity_id="urn:systemmind:app:dev-ref:com.test.app",
        entity_type=TwinEntityType.APPLICATION,
        ownership=ComponentOwnership.USER_MANAGED,
        provenance_source="test",
    )
    graph.add_entity(root)

    # Forcefully bypass add_relationship validation by injecting directly into _relationships
    orphan_rel = TwinRelationship(
        relation_id="rel-orphan-01",
        source_id="urn:systemmind:app:dev-ref:com.test.app",
        target_id="urn:systemmind:proc:dev-ref:9999:1000",  # TARGET DOES NOT EXIST
        relation_type=TwinRelationType.CONTAINS,
    )
    graph._relationships[orphan_rel.relation_id] = orphan_rel

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=graph, device_id="dev-ref")
    summary, issues = engine.check_graph_referential_integrity()

    assert summary.passed is False
    assert summary.issue_count >= 1
    assert any(i.rule_code == "RULE-REF-01" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "PURGE_ORPHAN_EDGE" for i in issues)


def test_process_lineage_cycle_detection(memory_db: sqlite3.Connection):
    """Detects circular ancestry in process SPAWNED_BY hierarchies (INV-CONS-02)."""
    graph = DigitalTwinGraph()
    p1 = TwinEntity("urn:proc:1", TwinEntityType.PROCESS, ComponentOwnership.USER_MANAGED, provenance_source="t")
    p2 = TwinEntity("urn:proc:2", TwinEntityType.PROCESS, ComponentOwnership.USER_MANAGED, provenance_source="t")
    p3 = TwinEntity("urn:proc:3", TwinEntityType.PROCESS, ComponentOwnership.USER_MANAGED, provenance_source="t")
    graph.add_entity(p1)
    graph.add_entity(p2)
    graph.add_entity(p3)

    # Create cycle: 1 -> 2 -> 3 -> 1
    graph.add_relationship(TwinRelationship("r1", "urn:proc:1", "urn:proc:2", TwinRelationType.SPAWNED_BY))
    graph.add_relationship(TwinRelationship("r2", "urn:proc:2", "urn:proc:3", TwinRelationType.SPAWNED_BY))
    graph.add_relationship(TwinRelationship("r3", "urn:proc:3", "urn:proc:1", TwinRelationType.SPAWNED_BY))

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=graph, device_id="dev-proc")
    summary, issues = engine.check_process_lineage_and_cycles()

    assert summary.passed is False
    assert any(i.severity == ConsistencySeverity.CRITICAL for i in issues)
    assert any(i.suggested_action == "BREAK_ANCESTRY_CYCLE" for i in issues)


def test_process_pid_reuse_overlapping_active_collision(memory_db: sqlite3.Connection):
    """Detects overlapping temporal lifespans for the same PID on a single host (INV-CONS-02)."""
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, exit_epoch_ms, ownership,
            detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES 
        ('evt-p1', 'dev-pid', 'urn:proc:1', 'PROCESS_SPAWNED', 4000, 1, 'worker_a',
         '/usr/bin/worker_a', 'user', 501, 1000, 5000, 'USER_MANAGED', 'collector', '2026-11-23T00:00:01Z', 1000, 0),
        ('evt-p2', 'dev-pid', 'urn:proc:2', 'PROCESS_SPAWNED', 4000, 1, 'worker_b',
         '/usr/bin/worker_b', 'user', 501, 3000, 7000, 'USER_MANAGED', 'collector', '2026-11-23T00:00:03Z', 3000, 0);
        """
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-pid")
    summary, issues = engine.check_process_lineage_and_cycles()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-PROC-02" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "DISAMBIGUATE_PID_REUSE" for i in issues)


def test_temporal_validity_freshness_alignment_dead_process(memory_db: sqlite3.Connection):
    """Detects dead processes that are marked active/fresh in DigitalTwinGraph (INV-CONS-03)."""
    urn = "urn:proc:dev-tmp:5555:1000"
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_status,
            ownership, detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES ('evt-exit-1', 'dev-tmp', ?, 'PROCESS_EXITED', 5555, 1, 'dead_worker',
                  '/usr/bin/dead', 'user', 501, 1000, 2000, 'EXITED', 'USER_MANAGED',
                  'collector', '2026-11-23T00:00:02Z', 2000, 0);
        """,
        (urn,),
    )
    memory_db.commit()

    graph = DigitalTwinGraph()
    node = TwinEntity(
        entity_id=urn,
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        is_stale=False,  # MISALIGNMENT: Process exited but node says not stale!
        provenance_source="test",
    )
    graph.add_entity(node)

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=graph, device_id="dev-tmp")
    summary, issues = engine.check_temporal_validity_alignment()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-TEMP-01" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "MARK_STALE_AND_EXPIRED" for i in issues)


def test_temporal_validity_table_alignment_fresh_expired(memory_db: sqlite3.Connection):
    """Detects entity_temporal_validity stating FRESH when process has exit_epoch_ms (INV-CONS-03)."""
    urn = "urn:proc:dev-val:7777:1000"
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, exit_epoch_ms, ownership,
            detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES ('evt-val-1', 'dev-val', ?, 'PROCESS_EXITED', 7777, 1, 'dead_proc',
                  '/usr/bin/dead_proc', 'user', 501, 1000, 2000, 'USER_MANAGED',
                  'collector', '2026-11-23T00:00:02Z', 2000, 0);
        """,
        (urn,),
    )
    memory_db.execute(
        """
        INSERT INTO entity_temporal_validity (
            entity_urn, device_id, domain, last_observed_at_iso, last_observed_at_epoch_ms,
            valid_until_epoch_ms, ttl_seconds, freshness_state, staleness_score, is_stale, scan_proves_safe
        ) VALUES (?, 'dev-val', 'process', '2026-11-23T00:00:01Z', 1000, 5000, 4.0, 'FRESH', 0.0, 0, 0);
        """,
        (urn,),
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-val")
    summary, issues = engine.check_temporal_validity_alignment()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-TEMP-02" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "RECALCULATE_VALIDITY" for i in issues)


def test_temporal_validity_deleted_file(memory_db: sqlite3.Connection):
    """Detects deleted file entities retaining active freshness in DigitalTwinGraph (INV-CONS-03)."""
    urn = "urn:file:dev-file:etc_hosts"
    memory_db.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, monitored_root,
            file_name, created_epoch_ms, deleted_epoch_ms, detection_source,
            observed_at_iso, observed_at_epoch_ms, ownership, scan_proves_safe
        ) VALUES ('evt-fdel-1', 'dev-file', ?, 'FILE_DELETED', '/etc/hosts', '/etc',
                  'hosts', 1000, 2000, 'fsevents', '2026-11-23T00:00:02Z', 2000, 'SYSTEM_MANAGED', 0);
        """,
        (urn,),
    )
    memory_db.commit()

    graph = DigitalTwinGraph()
    node = TwinEntity(
        entity_id=urn,
        entity_type=TwinEntityType.FILESYSTEM_NODE,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        is_stale=False,  # MISALIGNMENT
        provenance_source="test",
    )
    graph.add_entity(node)

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=graph, device_id="dev-file")
    summary, issues = engine.check_temporal_validity_alignment()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-TEMP-03" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "MARK_STALE_AND_EXPIRED" for i in issues)


def test_attributive_binding_missing_application(memory_db: sqlite3.Connection):
    """Detects process referencing an unrecorded application bundle URN (INV-CONS-04)."""
    proc_urn = "urn:proc:dev-bind:1234:1000"
    missing_app = "urn:app:dev-bind:com.missing.software"
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, app_entity_urn, ownership,
            detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES ('evt-app-1', 'dev-bind', ?, 'PROCESS_SPAWNED', 1234, 1, 'orphan_client',
                  '/usr/bin/client', 'user', 501, 1000, ?, 'USER_MANAGED',
                  'collector', '2026-11-23T00:00:01Z', 1000, 0);
        """,
        (proc_urn, missing_app),
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-bind")
    summary, issues = engine.check_attributive_binding_integrity()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-ATTR-01" and i.severity == ConsistencySeverity.MEDIUM for i in issues)
    assert any(i.suggested_action == "RECONCILE_APP_BINDING" for i in issues)


def test_attributive_binding_missing_originating_process(memory_db: sqlite3.Connection):
    """Detects file mutation referencing an unrecorded originating process (INV-CONS-04)."""
    file_urn = "urn:file:dev-bind:mutated_file"
    missing_proc = "urn:proc:dev-bind:8888:1000"
    memory_db.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, monitored_root,
            file_name, created_epoch_ms, originating_proc_urn, originating_pid,
            detection_source, observed_at_iso, observed_at_epoch_ms, ownership, scan_proves_safe
        ) VALUES ('evt-file-1', 'dev-bind', ?, 'FILE_MODIFIED', '/tmp/foo.txt', '/tmp',
                  'foo.txt', 1000, ?, 8888, 'fsevents', '2026-11-23T00:00:01Z', 1000, 'USER_MANAGED', 0);
        """,
        (file_urn, missing_proc),
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-bind")
    summary, issues = engine.check_attributive_binding_integrity()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-ATTR-02" and i.severity == ConsistencySeverity.MEDIUM for i in issues)
    assert any(i.suggested_action == "RECONCILE_PROCESS_BINDING" for i in issues)


def test_ledger_sequence_number_jump_and_hash_break(memory_db: sqlite3.Connection):
    """Detects sequence number gaps and broken SHA-256 hash chains in system_events (INV-CONS-05)."""
    memory_db.execute(
        """
        INSERT INTO system_events (
            sequence_number, event_id, device_id, entity_urn, event_type,
            timestamp_iso, timestamp_epoch_ms, prev_event_hash, payload_sha256, event_hash,
            payload_json, component_ownership, scan_proves_safe
        ) VALUES 
        (1, 'evt-1', 'dev-ledg', 'urn:1', 'BOOT', '2026-11-23T00:00:00Z', 1000, 'GENESIS', 'sha-1', 'hash-1', '{}', 'SYSTEM_MANAGED', 0),
        (2, 'evt-2', 'dev-ledg', 'urn:1', 'READY', '2026-11-23T00:00:01Z', 1001, 'hash-1', 'sha-2', 'hash-2', '{}', 'SYSTEM_MANAGED', 0),
        -- SEQUENCE JUMP: Sequence goes from 2 to 5!
        -- HASH BREAK: prev_event_hash is 'hash-corrupted' instead of 'hash-2'!
        (5, 'evt-5', 'dev-ledg', 'urn:1', 'EXEC', '2026-11-23T00:00:05Z', 1005, 'hash-corrupted', 'sha-5', 'hash-5', '{}', 'SYSTEM_MANAGED', 0);
        """
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-ledg")
    summary, issues = engine.check_event_ledger_hash_chain()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-LEDG-01" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.rule_code == "RULE-LEDG-02" and i.severity == ConsistencySeverity.CRITICAL for i in issues)
    assert any(i.suggested_action == "TRIGGER_GAP_RECONCILIATION" for i in issues)
    assert any(i.suggested_action == "INVESTIGATE_HASH_CHAIN" for i in issues)


def test_ledger_unreconciled_missing_event_gap(memory_db: sqlite3.Connection):
    """Detects unreconciled pending collector gaps in missing_event_detections (INV-CONS-05)."""
    memory_db.execute(
        """
        INSERT INTO missing_event_detections (
            detection_id, device_id, entity_urn, domain, detection_reason,
            inferred_event_type, inferred_epoch_ms, confidence_score, status,
            detected_at_iso, scan_proves_safe
        ) VALUES ('det-pending-1', 'dev-gap', 'urn:proc:99', 'process', 'UNOBSERVED_TERMINATION',
                  'PROCESS_EXITED', 2000, 0.75, 'PENDING', '2026-11-23T00:00:00Z', 0);
        """
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-gap")
    summary, issues = engine.check_event_ledger_hash_chain()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-LEDG-03" and i.severity == ConsistencySeverity.MEDIUM for i in issues)
    assert any(i.suggested_action == "RECONCILE_MISSING_EVENTS" for i in issues)


def test_component_ownership_boundary_violations(memory_db: sqlite3.Connection):
    """Detects illegal or missing component ownership across graph and tables (INV-CONS-06 / SC-02)."""
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, ownership,
            detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES ('evt-own-1', 'dev-own', 'urn:proc:bad-own', 'PROCESS_SPAWNED', 101, 1, 'bad_worker',
                  '/usr/bin/bad', 'user', 501, 1000, 'ILLEGAL_TIER',
                  'collector', '2026-11-23T00:00:01Z', 1000, 0);
        """
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-own")
    summary, issues = engine.check_component_ownership_preservation()

    assert summary.passed is False
    assert any(i.rule_code == "RULE-OWNR-02" and i.severity == ConsistencySeverity.HIGH for i in issues)
    assert any(i.suggested_action == "RESTORE_OWNERSHIP_TIER" for i in issues)


def test_full_consistency_report_persistence(memory_db: sqlite3.Connection):
    """Executes full consistency evaluation, persists to database, and verifies audit records."""
    # Seed 1 issue to test issue persistence
    proc_urn = "urn:proc:dev-persist:999:1000"
    missing_app = "urn:app:dev-persist:com.missing.software"
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name,
            binary_path, user_name, uid, start_epoch_ms, app_entity_urn, ownership,
            detection_source, observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES ('evt-persist-1', 'dev-persist', ?, 'PROCESS_SPAWNED', 999, 1, 'orphan_client',
                  '/usr/bin/client', 'user', 501, 1000, ?, 'USER_MANAGED',
                  'collector', '2026-11-23T00:00:01Z', 1000, 0);
        """,
        (proc_urn, missing_app),
    )
    memory_db.commit()

    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-persist")
    report = engine.generate_consistency_report(persist=True)

    assert report.total_checks == 6
    assert len(report.issues) == 1
    assert report.medium_issues_count == 1
    assert report.overall_healthy is True  # Medium issues don't flip overall_healthy to False
    assert report.scan_proves_safe is False

    # Verify report row in consistency_check_reports
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT report_id, overall_healthy, total_checks, medium_issues_count, scan_proves_safe FROM consistency_check_reports WHERE report_id = ?;",
        (report.report_id,),
    )
    row = cursor.fetchone()
    assert row is not None
    assert row[0] == report.report_id
    assert row[1] == 1  # healthy
    assert row[2] == 6  # 6 checks
    assert row[3] == 1  # 1 medium issue
    assert row[4] == 0  # scan_proves_safe = 0

    # Verify issue row in consistency_issue_records
    cursor.execute(
        "SELECT issue_id, report_id, rule_code, severity, suggested_action, scan_proves_safe FROM consistency_issue_records WHERE report_id = ?;",
        (report.report_id,),
    )
    irow = cursor.fetchone()
    assert irow is not None
    assert irow[1] == report.report_id
    assert irow[2] == "RULE-ATTR-01"
    assert irow[3] == "MEDIUM"
    assert irow[4] == "RECONCILE_APP_BINDING"
    assert irow[5] == 0


def test_markdown_report_formatting(memory_db: sqlite3.Connection):
    """Renders formatted Markdown report and validates structural sections."""
    engine = DigitalTwinConsistencyEngine(conn=memory_db, graph=DigitalTwinGraph(), device_id="dev-md")
    report = engine.generate_consistency_report(persist=False)

    md = engine.format_markdown_report(report)
    assert "# SYSTEM MIND X — Digital Twin Consistency Report" in md
    assert "## 1. Executive Summary" in md
    assert "## 2. Check Rule Breakdown" in md
    assert "## 3. Detected Inconsistencies & Remediation Actions" in md
    assert "scan_proves_safe = False" in md
    assert "HEALTHY" in md


def test_ast_safety_zero_ambient_shell():
    """Inspects AST of Day 089 implementation files to ensure zero shell invocation (SC-01)."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/twin/consistency.py",
        ROOT_DIR / "src/system_mind/packaging/twin_consistency.py",
        ROOT_DIR / "tools/generate_twin_consistency_report.py",
    ]

    forbidden_calls = {"system", "popen", "spawn"}

    for fpath in files_to_check:
        tree = ast.parse(fpath.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in forbidden_calls, (
                        f"Forbidden call {node.func.attr} found in {fpath}"
                    )
                elif isinstance(node.func, ast.Name):
                    assert node.func.id not in forbidden_calls, (
                        f"Forbidden call {node.func.id} found in {fpath}"
                    )


def test_packaging_validator_audit():
    """Runs packaging validator audit and checks that all 7 checks pass."""
    audit = TwinConsistencyPackagingValidator.audit(ROOT_DIR)
    assert audit.valid is True
    assert audit.scan_proves_safe is False
    assert len(audit.issues) == 0
    assert audit.module_present is True
    assert audit.migration_present is True
    assert audit.design_note_present is True
    assert audit.tool_present is True
    assert audit.ast_safety_valid is True
    assert audit.charter_invariants_valid is True
    assert audit.functional_verification_valid is True
