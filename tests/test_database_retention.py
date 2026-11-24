"""Unit, integration, and safety tests for Day 085 Database Retention, Compaction, and Backup Policies."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import pytest

from system_mind.packaging.retention import RetentionPackagingValidator
from system_mind.twin.retention import (
    BackupRecord,
    BackupType,
    BackupVerificationResult,
    CompactionResult,
    DatabaseMaintenanceManager,
    MaintenanceRunType,
    MaintenanceStatus,
    PruneResult,
    RetentionPolicyConfig,
    compute_file_sha256,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0020 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


@pytest.fixture
def file_db() -> tuple[sqlite3.Connection, Path, tempfile.TemporaryDirectory]:
    """Fixture providing an on-disk SQLite database with migrations 0001 through 0020 applied."""
    tmp_dir = tempfile.TemporaryDirectory()
    db_path = Path(tmp_dir.name) / "test_digital_twin.sqlite"
    conn = sqlite3.connect(str(db_path))
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn, db_path, tmp_dir


def test_migration_0020_up_and_down_lifecycle():
    """Validates that migration 0020 applies UP cleanly and reverses DOWN completely."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"

    # Apply 0001 to 0019
    for i in range(1, 20):
        mig = list(mig_dir.glob(f"{i:04d}_*.sql"))[0]
        up_sql = mig.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    # Apply 0020 UP
    mig_20 = list(mig_dir.glob("0020_*.sql"))[0]
    content_20 = mig_20.read_text(encoding="utf-8")
    up_20, down_20 = content_20.split("-- DOWN")
    conn.executescript(up_20.replace("-- UP", ""))

    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {r[0] for r in cursor.fetchall()}
    assert "database_retention_policies" in tables
    assert "database_maintenance_runs" in tables
    assert "database_backups" in tables

    # Verify default policies seeded
    cursor.execute("SELECT COUNT(*) FROM database_retention_policies;")
    assert cursor.fetchone()[0] == 7

    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = {r[0] for r in cursor.fetchall()}
    assert "idx_retention_domain" in indexes
    assert "idx_maint_runs_device_epoch" in indexes
    assert "idx_backups_device_epoch" in indexes
    assert "idx_backups_sha256" in indexes

    # Apply 0020 DOWN
    conn.executescript(down_20)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables_down = {r[0] for r in cursor.fetchall()}
    assert "database_retention_policies" not in tables_down
    assert "database_maintenance_runs" not in tables_down
    assert "database_backups" not in tables_down

    conn.close()


def test_retention_policy_config_dataclass_invariants():
    """Validates Charter Invariant SC-03 and retention bounds on RetentionPolicyConfig."""
    cfg = RetentionPolicyConfig(
        policy_id="pol-1",
        domain_name="TELEMETRY",
        target_table="telemetry_table",
        retention_days=14,
        scan_proves_safe=False,
    )
    assert cfg.retention_days == 14
    assert cfg.scan_proves_safe is False
    assert cfg.to_dict()["scan_proves_safe"] is False

    # Invariant SC-03: scan_proves_safe cannot be True
    with pytest.raises(ValueError, match="Charter Invariant Violation \\(SC-03\\)"):
        RetentionPolicyConfig(
            policy_id="pol-bad",
            domain_name="TELEMETRY",
            target_table="telemetry_table",
            retention_days=14,
            scan_proves_safe=True,
        )

    # Retention days must be positive
    with pytest.raises(ValueError, match="Retention days must be positive"):
        RetentionPolicyConfig(
            policy_id="pol-bad",
            domain_name="TELEMETRY",
            target_table="telemetry_table",
            retention_days=0,
        )


def test_maintenance_run_and_backup_dataclass_invariants():
    """Validates Charter Invariant SC-03 on PruneResult, CompactionResult, and BackupRecord."""
    with pytest.raises(ValueError, match="Charter Invariant Violation \\(SC-03\\)"):
        PruneResult(
            run_id="run-1",
            dry_run=False,
            total_records_pruned=10,
            records_pruned_by_table={},
            duration_ms=5.0,
            success=True,
            scan_proves_safe=True,
        )

    with pytest.raises(ValueError, match="Charter Invariant Violation \\(SC-03\\)"):
        CompactionResult(
            run_id="run-2",
            initial_size_bytes=1000,
            final_size_bytes=500,
            bytes_freed=500,
            reclaimed_ratio=0.5,
            integrity_verified=True,
            duration_ms=10.0,
            success=True,
            scan_proves_safe=True,
        )

    with pytest.raises(ValueError, match="Charter Invariant Violation \\(SC-03\\)"):
        BackupRecord(
            backup_id="bkp-1",
            device_id="dev-1",
            backup_type="FULL_ONLINE",
            source_db_path="main.db",
            backup_file_path="bkp.db",
            size_bytes=1000,
            sha256_hash="abc",
            created_at_iso="2026-11-20T00:00:00Z",
            created_at_epoch_ms=1732000000000,
            wal_checkpointed=True,
            integrity_verified=True,
            scan_proves_safe=True,
        )


def test_get_and_update_retention_policies(memory_db: sqlite3.Connection):
    """Validates policy inspection and reconfiguration via DatabaseMaintenanceManager."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    policies = manager.get_policies()
    assert len(policies) == 7
    domains = {p.domain_name for p in policies}
    assert "OBSERVATIONS" in domains
    assert "PROCESS_LIFECYCLE" in domains
    assert "FILE_LIFECYCLE" in domains

    # Update policy
    updated = manager.update_policy(domain_name="OBSERVATIONS", retention_days=14, is_enabled=False)
    assert updated is True

    pol_map = {p.domain_name: p for p in manager.get_policies()}
    assert pol_map["OBSERVATIONS"].retention_days == 14
    assert pol_map["OBSERVATIONS"].is_enabled is False

    # Invalid retention days
    with pytest.raises(ValueError, match="Retention days must be positive"):
        manager.update_policy(domain_name="OBSERVATIONS", retention_days=-5)


def test_retention_pruning_dry_run_and_execution(memory_db: sqlite3.Connection):
    """Validates dry-run vs live pruning across expired telemetry tables."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    now_ms = 1732000000000
    old_ms = now_ms - (20 * 86_400_000)  # 20 days ago (past 7-day observation threshold)

    # Seed observations
    memory_db.execute(
        """
        INSERT INTO system_observation_records (
            record_id, device_id, entity_urn, collector_id, observation_type,
            observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
            provenance_status, sequence_number, payload_sha256, payload_json, scan_proves_safe
        ) VALUES 
        ('obs-1', 'test-host', 'urn:systemmind:host:1', 'c1', 'STATE_SNAPSHOT', 'old', ?, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 1, 'h1', '{}', 0),
        ('obs-2', 'test-host', 'urn:systemmind:host:1', 'c1', 'STATE_SNAPSHOT', 'old', ?, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 2, 'h2', '{}', 0),
        ('obs-3', 'test-host', 'urn:systemmind:host:1', 'c1', 'STATE_SNAPSHOT', 'new', ?, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 3, 'h3', '{}', 0)
        """,
        (old_ms, old_ms, now_ms),
    )
    memory_db.commit()

    # Dry run should report 2 pruned, but records remain in database
    dry_result = manager.apply_retention_pruning(current_epoch_ms=now_ms, dry_run=True)
    assert dry_result.dry_run is True
    assert dry_result.total_records_pruned == 2
    assert dry_result.records_pruned_by_table["system_observation_records"] == 2

    cursor = memory_db.cursor()
    cursor.execute("SELECT COUNT(*) FROM system_observation_records;")
    assert cursor.fetchone()[0] == 3

    # Live run should actually delete the 2 expired records
    live_result = manager.apply_retention_pruning(current_epoch_ms=now_ms, dry_run=False)
    assert live_result.dry_run is False
    assert live_result.total_records_pruned == 2
    assert live_result.success is True

    cursor.execute("SELECT COUNT(*) FROM system_observation_records;")
    assert cursor.fetchone()[0] == 1  # only obs-3 retained

    # Check maintenance run was logged
    cursor.execute("SELECT COUNT(*) FROM database_maintenance_runs WHERE run_type = 'RETENTION_PRUNE';")
    assert cursor.fetchone()[0] == 1


def test_active_process_and_active_file_preservation_invariant(memory_db: sqlite3.Connection):
    """Validates INV-RET-02: active processes and active files are NEVER pruned regardless of age."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    now_ms = 1732000000000
    old_ms = now_ms - (60 * 86_400_000)  # 60 days ago (past 30-day process/file retention threshold)

    # 1. Active Process from 60 days ago (exit_epoch_ms is NULL)
    # 2. Exited Process from 60 days ago (exit_epoch_ms is old_ms + 1000)
    memory_db.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            user_name, uid, start_epoch_ms, exit_epoch_ms, ownership, detection_source,
            observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES 
        ('proc-active-old', 'test-host', 'urn:systemmind:proc:active', 'PROCESS_SPAWNED', 101, 1, 'daemon', '/bin/daemon', 'root', 0, ?, NULL, 'SYSTEM_MANAGED', 'audit', 't', ?, 0),
        ('proc-exited-old', 'test-host', 'urn:systemmind:proc:exited', 'PROCESS_EXITED', 102, 1, 'make', '/bin/make', 'root', 0, ?, ?, 'USER_MANAGED', 'audit', 't', ?, 0)
        """,
        (old_ms, old_ms, old_ms, old_ms + 1000, old_ms + 1000),
    )

    # 3. Active File from 60 days ago (deleted_epoch_ms is NULL)
    # 4. Deleted File from 60 days ago (deleted_epoch_ms is old_ms + 1000)
    memory_db.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, monitored_root,
            file_name, trust_state, ownership, detection_source, observed_at_iso,
            observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms, scan_proves_safe
        ) VALUES 
        ('file-active-old', 'test-host', 'urn:systemmind:file:active', 'FILE_CREATED', '/etc/master.passwd', '/etc', 'master.passwd', 'SYSTEM_CORE_IMMUTABLE', 'SYSTEM_MANAGED', 'audit', 't', ?, ?, NULL, 0),
        ('file-deleted-old', 'test-host', 'urn:systemmind:file:deleted', 'FILE_DELETED', '/tmp/scratch.txt', '/tmp', 'scratch.txt', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 'audit', 't', ?, ?, ?, 0)
        """,
        (old_ms, old_ms, old_ms, old_ms, old_ms + 1000),
    )
    memory_db.commit()

    # Apply pruning
    res = manager.apply_retention_pruning(current_epoch_ms=now_ms, dry_run=False)
    assert res.success is True

    cursor = memory_db.cursor()

    # Active process MUST be preserved!
    cursor.execute("SELECT COUNT(*) FROM process_lifecycle_events WHERE event_id = 'proc-active-old';")
    assert cursor.fetchone()[0] == 1, "INV-RET-02 VIOLATION: Active process was purged!"

    # Exited process MUST be pruned!
    cursor.execute("SELECT COUNT(*) FROM process_lifecycle_events WHERE event_id = 'proc-exited-old';")
    assert cursor.fetchone()[0] == 0, "Expected exited old process to be pruned."

    # Active file MUST be preserved!
    cursor.execute("SELECT COUNT(*) FROM file_lifecycle_events WHERE event_id = 'file-active-old';")
    assert cursor.fetchone()[0] == 1, "INV-RET-02 VIOLATION: Active file was purged!"

    # Deleted file MUST be pruned!
    cursor.execute("SELECT COUNT(*) FROM file_lifecycle_events WHERE event_id = 'file-deleted-old';")
    assert cursor.fetchone()[0] == 0, "Expected deleted old file to be pruned."


def test_compaction_vacuum_and_wal_checkpoint(file_db):
    """Validates compaction vacuuming and WAL checkpointing on a physical SQLite database."""
    conn, db_path, tmp_dir = file_db
    manager = DatabaseMaintenanceManager(conn, db_path=str(db_path), device_id="test-host")

    # Insert a substantial amount of data to grow the file
    cursor = conn.cursor()
    large_payload = "x" * 1024
    for i in range(500):
        cursor.execute(
            """
            INSERT INTO system_observation_records (
                record_id, device_id, entity_urn, collector_id, observation_type,
                observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
                provenance_status, sequence_number, payload_sha256, payload_json, scan_proves_safe
            ) VALUES (?, 'test-host', 'urn:systemmind:host:1', 'c1', 'STATE_SNAPSHOT', 'iso', 1000, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', ?, 'hash', ?, 0);
            """,
            (f"rec-{i}", i, large_payload),
        )
    conn.commit()

    size_before_delete = os.path.getsize(db_path)
    assert size_before_delete > 500_000

    # Delete all 500 records (freelist pages created, but file size unchanged without VACUUM)
    cursor.execute("DELETE FROM system_observation_records;")
    conn.commit()

    # Execute compaction
    res = manager.execute_compaction(vacuum=True)
    assert res.success is True
    assert res.integrity_verified is True
    assert res.bytes_freed > 0
    assert res.final_size_bytes < size_before_delete
    assert os.path.getsize(db_path) == res.final_size_bytes

    tmp_dir.cleanup()


def test_online_hot_backup_creation_and_integrity(memory_db: sqlite3.Connection):
    """Validates non-blocking online hot backup creation and SHA-256 integrity verification."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    with tempfile.TemporaryDirectory() as tmp_dir:
        bkp_path = Path(tmp_dir) / "hot_backup.sqlite"
        bkp = manager.create_online_backup(
            destination_file_path=bkp_path,
            backup_type=BackupType.FULL_ONLINE,
            verify_integrity=True,
            metadata={"source": "test_suite"},
        )

        assert bkp_path.is_file()
        assert bkp.size_bytes == os.path.getsize(bkp_path)
        assert bkp.sha256_hash == compute_file_sha256(bkp_path)
        assert bkp.integrity_verified is True
        assert bkp.wal_checkpointed is True

        # Check backup registered in database_backups
        backups = manager.list_backups()
        assert len(backups) == 1
        assert backups[0].backup_id == bkp.backup_id
        assert backups[0].sha256_hash == bkp.sha256_hash


def test_backup_verification_and_corruption_detection(memory_db: sqlite3.Connection):
    """Validates cryptographic digest matching and page corruption detection during backup verification."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    with tempfile.TemporaryDirectory() as tmp_dir:
        bkp_path = Path(tmp_dir) / "valid_backup.sqlite"
        bkp = manager.create_online_backup(bkp_path, verify_integrity=True)

        # 1. Valid backup verification
        v_ok = manager.verify_backup(bkp_path, expected_sha256=bkp.sha256_hash)
        assert v_ok.valid is True
        assert v_ok.hash_matches is True
        assert v_ok.integrity_ok is True

        # 2. Corrupt the backup file
        corrupt_path = Path(tmp_dir) / "corrupt_backup.sqlite"
        corrupt_path.write_bytes(bkp_path.read_bytes())
        with open(corrupt_path, "r+b") as f:
            f.seek(100)
            f.write(b"CORRUPTED_DATABASE_PAGE_HEADER_TAMPERED")

        # 3. Corrupted backup verification must fail
        v_corrupt = manager.verify_backup(corrupt_path, expected_sha256=bkp.sha256_hash)
        assert v_corrupt.valid is False
        assert v_corrupt.hash_matches is False


def test_backup_rotation_prune_old_backups(memory_db: sqlite3.Connection):
    """Validates backup rotation by count and age thresholds."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    with tempfile.TemporaryDirectory() as tmp_dir:
        b_dir = Path(tmp_dir)
        # Create 4 backups
        for i in range(4):
            b_path = b_dir / f"backup_{i}.sqlite"
            manager.create_online_backup(b_path, verify_integrity=False)
            time.sleep(0.01)

        assert len(list(b_dir.glob("*.sqlite"))) == 4

        # Prune with max_backups=2
        deleted = manager.prune_old_backups(backup_dir=b_dir, max_backups=2, max_age_days=30)
        assert len(deleted) == 2
        assert len(list(b_dir.glob("*.sqlite"))) == 2


def test_full_maintenance_cycle(memory_db: sqlite3.Connection):
    """Validates complete atomic maintenance sequence: backup -> prune -> compact -> verify."""
    manager = DatabaseMaintenanceManager(memory_db, db_path=":memory:", device_id="test-host")

    with tempfile.TemporaryDirectory() as tmp_dir:
        b_path = Path(tmp_dir) / "cycle_backup.sqlite"
        res = manager.run_full_maintenance_cycle(backup_destination=b_path)

        assert "backup" in res
        assert res["backup"]["integrity_verified"] is True
        assert "retention_prune" in res
        assert res["retention_prune"]["success"] is True
        assert "compaction" in res
        assert res["compaction"]["integrity_verified"] is True
        assert res["final_integrity_check"]["ok"] is True


def test_ast_safety_zero_ambient_shell():
    """Validates Charter Invariant SC-01: zero shell execution AST nodes in code."""
    targets = [
        ROOT_DIR / "src/system_mind/twin/retention.py",
        ROOT_DIR / "src/system_mind/packaging/retention.py",
        ROOT_DIR / "tools/detect_database_retention.py",
    ]

    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in (
                    "system",
                    "popen",
                    "spawn",
                ), f"Prohibited shell execution node {node.func.attr} found in {path.name}"


def test_packaging_validator_audit():
    """Validates that RetentionPackagingValidator passes all packaging and safety checks."""
    result = RetentionPackagingValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert len(result.issues) == 0
    assert result.scan_proves_safe is False
    assert result.module_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
