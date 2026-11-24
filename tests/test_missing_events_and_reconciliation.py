"""Unit, integration, and safety tests for Day 087 Missing Events and Reconciliation Behaviour."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import time
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.missing_events import (
    MissingEventsAuditResult,
    MissingEventsPackagingValidator,
)
from system_mind.twin.event_store import SystemEventStore, SystemEventType
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.missing_events import (
    MissingEventDetectionRecord,
    MissingEventReason,
    MissingEventReconciliationEngine,
    MissingEventReconciliationSummary,
    MissingEventStatus,
    SyntheticEventRecord,
)
from system_mind.twin.models import TwinEntity, TwinEntityType
from system_mind.twin.reconciliation import CollectorGap

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0022 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0022_up_and_down_lifecycle(memory_db: sqlite3.Connection):
    """Validates that migration 0022 UP creates expected schema and DOWN cleanly drops tables and indexes."""
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='missing_event_detections';"
    )
    assert cursor.fetchone() is not None

    # Verify check constraint for scan_proves_safe = 0
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO missing_event_detections (
                detection_id, device_id, entity_urn, domain, detection_reason,
                inferred_event_type, inferred_epoch_ms, confidence_score, status,
                detected_at_iso, scan_proves_safe
            ) VALUES ('d-bad', 'dev-1', 'urn:1', 'process', 'UNOBSERVED_TERMINATION',
                      'PROCESS_EXITED', 1000, 0.8, 'RECONCILED', '2026-11-23T00:00:00Z', 1);
            """
        )

    # Test DOWN migration
    mig_file = ROOT_DIR / "src/system_mind/database/migrations/0022_missing_events_and_reconciliation.sql"
    sql = mig_file.read_text(encoding="utf-8")
    down_sql = sql.split("-- DOWN")[1]
    memory_db.executescript(down_sql)

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='missing_event_detections';"
    )
    assert cursor.fetchone() is None

    # Re-apply UP
    up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
    memory_db.executescript(up_sql)


def test_dataclass_invariants_and_charter_contracts():
    """Enforces non-negotiable Charter invariant SC-03: scan_proves_safe is NEVER True."""
    with pytest.raises(ValueError, match="Charter invariant violation"):
        MissingEventDetectionRecord(
            detection_id="d-1",
            device_id="dev-1",
            entity_urn="urn:proc:1",
            domain="process",
            detection_reason=MissingEventReason.UNOBSERVED_TERMINATION,
            inferred_event_type="PROCESS_EXITED",
            inferred_epoch_ms=1000,
            scan_proves_safe=True,
        )

    with pytest.raises(ValueError, match="Charter invariant violation"):
        SyntheticEventRecord(
            event_id="s-1",
            device_id="dev-1",
            entity_urn="urn:proc:1",
            event_type="PROCESS_EXITED",
            timestamp_epoch_ms=1000,
            timestamp_iso="2026-11-23T00:00:00Z",
            payload={},
            confidence_score=0.8,
            scan_proves_safe=True,
        )

    with pytest.raises(ValueError, match="Charter invariant violation"):
        MissingEventReconciliationSummary(
            total_detections=1,
            unobserved_terminations_count=1,
            unobserved_inceptions_count=0,
            sequence_gaps_count=0,
            total_missing_events_inferred=1,
            average_confidence_discount=0.1,
            scan_proves_safe=True,
        )

    # Field validations
    with pytest.raises(ValueError, match="detection_id must not be empty"):
        MissingEventDetectionRecord(
            detection_id="",
            device_id="dev-1",
            entity_urn="urn:proc:1",
            domain="process",
            detection_reason=MissingEventReason.UNOBSERVED_TERMINATION,
            inferred_event_type="PROCESS_EXITED",
            inferred_epoch_ms=1000,
        )

    with pytest.raises(ValueError, match="confidence_score must be between 0.0 and 1.0"):
        MissingEventDetectionRecord(
            detection_id="d-2",
            device_id="dev-1",
            entity_urn="urn:proc:1",
            domain="process",
            detection_reason=MissingEventReason.UNOBSERVED_TERMINATION,
            inferred_event_type="PROCESS_EXITED",
            inferred_epoch_ms=1000,
            confidence_score=1.5,
        )


def test_unobserved_termination_detection_and_synthetic_exit(memory_db: sqlite3.Connection):
    """Verifies that an unobserved entity termination synthesizes an exit event and updates graph."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device", graph=graph)

    urn = "urn:systemmind:proc:test-device:100:1000"
    proc_entity = TwinEntity(
        entity_id=urn,
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 100, "name": "daemon", "spawn_epoch_ms": 1000},
        provenance_source="collector.macos_process",
    )
    graph.add_entity(proc_entity)

    det, syn = engine.reconcile_unobserved_termination(
        entity_urn=urn,
        domain="process",
        last_observed_epoch_ms=2000,
        sweep_completed_epoch_ms=6000,
        gap_id="gap-01",
        spawn_epoch_ms=1000,
        ownership=ComponentOwnership.USER_MANAGED,
    )

    assert det.detection_reason == MissingEventReason.UNOBSERVED_TERMINATION
    assert det.inferred_event_type == "PROCESS_EXITED"
    assert det.inferred_epoch_ms == 4000  # Midpoint of [2000, 6000]
    assert det.confidence_score < 0.90  # Epistemic discounting applied
    assert det.status == MissingEventStatus.RECONCILED

    # Check graph entity state
    updated_entity = graph.get_entity(urn)
    assert updated_entity is not None
    assert updated_entity.is_stale is True
    assert updated_entity.attributes["stale_reason"] == "UNOBSERVED_TERMINATION"
    assert updated_entity.attributes["exit_epoch_ms"] == 4000
    assert updated_entity.attributes["runtime_ms"] == 3000

    # Check synthetic event in event store
    records = engine.event_store.query_events(entity_urn=urn)
    assert len(records) >= 1
    assert records[-1].event_type == SystemEventType.PROCESS_EXITED


def test_unobserved_inception_detection_and_synthetic_spawn(memory_db: sqlite3.Connection):
    """Verifies that an entity observed without prior spawn receives a synthetic spawn event."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device", graph=graph)

    urn = "urn:systemmind:proc:test-device:200:3000"
    det, syn = engine.reconcile_unobserved_inception(
        entity_urn=urn,
        domain="process",
        observed_epoch_ms=3000,
        collector_sweep_start_epoch_ms=1000,
        ownership=ComponentOwnership.USER_MANAGED,
        details={"pid": 200, "name": "unexpected_worker"},
    )

    assert det.detection_reason == MissingEventReason.UNOBSERVED_INCEPTION
    assert det.inferred_event_type == "PROCESS_SPAWNED"
    assert det.inferred_epoch_ms == 1000
    assert det.confidence_score == 0.72  # 0.90 * 0.80

    # Graph node backfilled
    entity = graph.get_entity(urn)
    assert entity is not None
    assert entity.is_stale is False
    assert entity.provenance_source == "synthetic_reconciliation"

    # Ledger event emitted
    records = engine.event_store.query_events(entity_urn=urn)
    assert len(records) == 1
    assert records[0].event_type == SystemEventType.PROCESS_SPAWNED


def test_source_monotonic_sequence_gap_tracking(memory_db: sqlite3.Connection):
    """Verifies stream sequence continuity detection and gap reporting."""
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device")

    # In-order stream 1
    assert engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=1) is None
    assert engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=2) is None
    assert engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=3) is None

    # Gap in stream 1 (3 -> 7)
    gap_det = engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=7)
    assert gap_det is not None
    assert gap_det.reason == MissingEventReason.SEQUENCE_GAP
    assert gap_det.expected_seq_number == 4
    assert gap_det.actual_seq_number == 7
    assert gap_det.missing_count == 3

    # Subsequent event is now continuous
    assert engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=8) is None

    # Separate stream 2 is independent
    assert engine.track_sequence_continuity(source_stream_id="stream-2", sequence_number=10) is None
    assert engine.track_sequence_continuity(source_stream_id="stream-2", sequence_number=11) is None


def test_collector_sweep_gap_reconciliation(memory_db: sqlite3.Connection):
    """Verifies reconciliation across population diffs before and after a collector gap."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device", graph=graph)

    gap = CollectorGap(
        gap_id="gap-sweep-01",
        collector_id="macos_process",
        device_id="test-device",
        domain="process",
        gap_start_epoch_ms=1000,
        gap_end_epoch_ms=4000,
        gap_duration_ms=3000,
        expected_cadence_ms=1000,
        gap_classification="PROLONGED_OUTAGE",
        detected_at_iso="2026-11-23T00:00:00Z",
    )

    # Pre-gap: entities A and B
    e_a = TwinEntity(
        entity_id="urn:systemmind:proc:test-device:A:1000",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 10},
        provenance_source="collector.macos_process",
    )
    e_b = TwinEntity(
        entity_id="urn:systemmind:proc:test-device:B:1000",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 20},
        provenance_source="collector.macos_process",
    )
    graph.add_entity(e_a)
    graph.add_entity(e_b)

    # Post-gap: entities B and C (A disappeared, C newly appeared)
    e_c = TwinEntity(
        entity_id="urn:systemmind:proc:test-device:C:4000",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 30},
        provenance_source="collector.macos_process",
    )

    results = engine.reconcile_collector_sweep_gap(
        gap=gap,
        pre_entities=[e_a, e_b],
        post_entities=[e_b, e_c],
    )

    assert len(results) == 2
    det_map = {r[0].entity_urn: r[0] for r in results}

    assert "urn:systemmind:proc:test-device:A:1000" in det_map
    assert det_map["urn:systemmind:proc:test-device:A:1000"].reason == MissingEventReason.UNOBSERVED_TERMINATION

    assert "urn:systemmind:proc:test-device:C:4000" in det_map
    assert det_map["urn:systemmind:proc:test-device:C:4000"].reason == MissingEventReason.UNOBSERVED_INCEPTION

    # Verify entity A is stale in graph
    assert graph.get_entity("urn:systemmind:proc:test-device:A:1000").is_stale is True
    # Verify entity C is in graph and active
    assert graph.get_entity("urn:systemmind:proc:test-device:C:4000").is_stale is False


def test_confidence_discounting_across_gap_durations(memory_db: sqlite3.Connection):
    """Verifies epistemic confidence discounting based on temporal uncertainty duration."""
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device", base_confidence=0.90)

    # 10 second gap -> minimum 5% discount
    disc_10s = engine.calculate_discount_pct(10_000)
    assert disc_10s == 0.0667  # 0.05 + (10/30)*0.05 = 0.0667

    # 60 second gap -> 15% discount
    disc_60s = engine.calculate_discount_pct(60_000)
    assert disc_60s == 0.15

    # 300 second gap -> capped at 50% discount
    disc_300s = engine.calculate_discount_pct(300_000)
    assert disc_300s == 0.50

    # 1000 second gap -> still capped at 50% discount
    disc_1000s = engine.calculate_discount_pct(1_000_000)
    assert disc_1000s == 0.50


def test_process_lifecycle_table_reconciliation_update(memory_db: sqlite3.Connection):
    """Verifies that process_lifecycle_events unclosed rows receive inferred exit timestamps."""
    cursor = memory_db.cursor()
    proc_urn = "urn:systemmind:proc:test-device:500:1000"

    cursor.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, pid, ppid, process_name,
            binary_path, user_name, uid, event_type, start_epoch_ms,
            observed_at_iso, observed_at_epoch_ms, ownership, detection_source, scan_proves_safe
        ) VALUES ('evt-proc-500', 'test-device', ?, 500, 1, 'orphan_daemon',
                  '/bin/orphan', 'test_user', 501, 'PROCESS_SPAWNED', 1000,
                  '2026-11-23T00:00:00Z', 1000, 'USER_MANAGED', 'collector.macos_process', 0);
        """,
        (proc_urn,),
    )
    memory_db.commit()

    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device")
    engine.reconcile_unobserved_termination(
        entity_urn=proc_urn,
        domain="process",
        last_observed_epoch_ms=2000,
        sweep_completed_epoch_ms=6000,
        spawn_epoch_ms=1000,
    )

    cursor.execute(
        "SELECT exit_epoch_ms, exit_status, runtime_ms FROM process_lifecycle_events WHERE entity_urn = ?;",
        (proc_urn,),
    )
    row = cursor.fetchone()
    assert row is not None
    assert row[0] == 4000  # Exit at midpoint
    assert row[1] == "TERMINATED_INFERRED"
    assert row[2] == 3000  # Runtime: 4000 - 1000


def test_append_only_ledger_reconciliation_integrity(memory_db: sqlite3.Connection):
    """Verifies cryptographic hash chaining and immutability for synthetic events."""
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device")

    urn_1 = "urn:systemmind:proc:test-device:rec-1:2000"
    urn_2 = "urn:systemmind:proc:test-device:rec-2:3000"

    engine.reconcile_unobserved_inception(entity_urn=urn_1, domain="process", observed_epoch_ms=2000)
    engine.reconcile_unobserved_termination(entity_urn=urn_2, domain="process", last_observed_epoch_ms=3000, sweep_completed_epoch_ms=5000)

    events = engine.event_store.query_events()
    assert len(events) >= 2

    # Verify sequential block indexing and hash chaining
    for i in range(1, len(events)):
        prev = events[i - 1]
        curr = events[i]
        assert curr.sequence_number == prev.sequence_number + 1
        assert curr.prev_event_hash == prev.event_hash
        assert len(curr.event_hash) == 64  # SHA-256


def test_graph_state_preservation_and_stale_markers(memory_db: sqlite3.Connection):
    """Verifies that multiple entities can be marked stale without corrupting graph topology."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device", graph=graph)

    for i in range(1, 4):
        urn = f"urn:systemmind:proc:test-device:{i * 10}:1000"
        entity = TwinEntity(
            entity_id=urn,
            entity_type=TwinEntityType.PROCESS,
            ownership=ComponentOwnership.USER_MANAGED,
            attributes={"pid": i * 10, "tag": f"proc_{i}"},
            provenance_source="collector.macos_process",
        )
        graph.add_entity(entity)

    # Reconcile entity 2 termination
    urn_2 = "urn:systemmind:proc:test-device:20:1000"
    engine.reconcile_unobserved_termination(
        entity_urn=urn_2,
        domain="process",
        last_observed_epoch_ms=2000,
        sweep_completed_epoch_ms=4000,
    )

    assert graph.get_entity("urn:systemmind:proc:test-device:10:1000").is_stale is False
    assert graph.get_entity("urn:systemmind:proc:test-device:20:1000").is_stale is True
    assert graph.get_entity("urn:systemmind:proc:test-device:30:1000").is_stale is False


def test_ast_safety_zero_ambient_shell():
    """Validates that no Day 087 modules use prohibited shell execution primitives."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/twin/missing_events.py",
        ROOT_DIR / "src/system_mind/packaging/missing_events.py",
        ROOT_DIR / "tools/detect_missing_events.py",
    ]

    for f in files_to_check:
        assert f.is_file(), f"Expected file {f} to exist"
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    if func.attr == "system" and isinstance(func.value, ast.Name) and func.value.id == "os":
                        pytest.fail(f"Prohibited os.system found in {f.name}")
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        pytest.fail(f"Prohibited shell=True found in {f.name}")


def test_packaging_validator_audit():
    """Verifies that MissingEventsPackagingValidator reports all components valid and present."""
    result = MissingEventsPackagingValidator.audit(ROOT_DIR)
    assert result.valid is True, f"Audit failed with issues: {result.issues}"
    assert result.module_present is True
    assert result.design_note_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.scan_proves_safe is False
    assert len(result.issues) == 0


def test_query_and_filtering_of_detections(memory_db: sqlite3.Connection):
    """Verifies flexible querying, domain filtering, and summary aggregation for detections."""
    engine = MissingEventReconciliationEngine(conn=memory_db, device_id="test-device")

    # Ingest diverse detections
    engine.reconcile_unobserved_termination(entity_urn="urn:systemmind:proc:test-device:1:1000", domain="process", last_observed_epoch_ms=1000, sweep_completed_epoch_ms=2000)
    engine.reconcile_unobserved_inception(entity_urn="urn:systemmind:proc:test-device:2:3000", domain="process", observed_epoch_ms=3000)
    engine.reconcile_unobserved_termination(entity_urn="urn:systemmind:file:test-device:1:4000", domain="file", last_observed_epoch_ms=4000, sweep_completed_epoch_ms=5000)
    engine.track_sequence_continuity(source_stream_id="stream-a", sequence_number=1)
    engine.track_sequence_continuity(source_stream_id="stream-a", sequence_number=5)

    # Filter by domain
    proc_dets = engine.get_detections(domain="process")
    assert len(proc_dets) == 2

    file_dets = engine.get_detections(domain="file")
    assert len(file_dets) == 1

    # Filter by reason
    seq_dets = engine.get_detections(reason=MissingEventReason.SEQUENCE_GAP)
    assert len(seq_dets) == 1

    # Check summary
    summary = engine.get_reconciliation_summary()
    assert summary.total_detections == 4
    assert summary.unobserved_terminations_count == 2
    assert summary.unobserved_inceptions_count == 1
    assert summary.sequence_gaps_count == 1
    assert summary.reconciled_count == 3
    assert summary.scan_proves_safe is False
