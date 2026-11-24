"""Packaging and safety invariant validator for Day 085 Database Retention, Compaction, and Backup Policies."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class RetentionAuditResult:
    """Outcome of auditing Day 085 database retention, compaction, and backup policies."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class RetentionPackagingValidator:
    """Audits the completeness, safety, and packaging of Day 085 retention and maintenance components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0020_retention_compaction_backup_policies.sql"),
        Path("src/system_mind/twin/retention.py"),
        Path("docs/design/DAY_085_DATABASE_RETENTION_COMPACTION_BACKUP.md"),
        Path("tools/detect_database_retention.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> RetentionAuditResult:
        """Executes comprehensive packaging audit across retention and maintenance components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0020_retention_compaction_backup_policies.sql"
        )
        module_file = base / "src/system_mind/twin/retention.py"
        design_file = (
            base / "docs/design/DAY_085_DATABASE_RETENTION_COMPACTION_BACKUP.md"
        )
        tool_file = base / "tools/detect_database_retention.py"

        migration_present = migration_file.is_file()
        if not migration_present:
            issues.append(f"Missing migration file: {migration_file.relative_to(base)}")

        module_present = module_file.is_file()
        if not module_present:
            issues.append(f"Missing maintenance module: {module_file.relative_to(base)}")

        design_note_present = design_file.is_file()
        if not design_note_present:
            issues.append(f"Missing design note: {design_file.relative_to(base)}")

        tool_present = tool_file.is_file()
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file.relative_to(base)}")

        # AST Safety Check (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        for target in [module_file, tool_file]:
            if target.is_file():
                try:
                    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if node.func.attr in ("system", "popen", "spawn"):
                                    ast_safety_valid = False
                                    issues.append(
                                        f"Prohibited shell execution AST node '{node.func.attr}' in {target.name}"
                                    )
                except Exception as exc:
                    ast_safety_valid = False
                    issues.append(f"AST parse error in {target.name}: {exc}")

        # Charter Invariant Checks (SC-03 & migrations)
        charter_invariants_valid = True
        if migration_present:
            sql_text = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0020 missing scan_proves_safe in tables.")
            if "database_retention_policies" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0020 missing database_retention_policies table.")
            if "database_maintenance_runs" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0020 missing database_maintenance_runs table.")
            if "database_backups" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0020 missing database_backups table.")
            if "-- DOWN" not in sql_text or "DROP TABLE" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0020 missing complete DOWN migration rollback statements.")

        # Functional verification in temporary SQLite DB
        functional_verification_valid = True
        if migration_present and module_present:
            try:
                conn = sqlite3.connect(":memory:")
                mig_dir = base / "src/system_mind/database/migrations"
                for mig_num in range(1, 21):
                    matching = list(mig_dir.glob(f"{mig_num:04d}_*.sql"))
                    if matching:
                        sql_content = matching[0].read_text(encoding="utf-8")
                        up_part = sql_content.split("-- DOWN")[0]
                        conn.executescript(up_part)

                from system_mind.twin.retention import (
                    BackupType,
                    DatabaseMaintenanceManager,
                )

                manager = DatabaseMaintenanceManager(conn, db_path=":memory:", device_id="audit-device")

                # Verify default policies seeded
                policies = manager.get_policies()
                if len(policies) < 7:
                    functional_verification_valid = False
                    issues.append(f"Expected at least 7 default policies seeded; found {len(policies)}")

                now_ms = 1732000000000
                old_ms = now_ms - (40 * 86_400_000)  # 40 days ago

                # Seed sample data for testing pruning:
                # 1. Observations: 1 old, 1 fresh
                conn.execute(
                    """
                    INSERT INTO system_observation_records (
                        record_id, device_id, entity_urn, collector_id, observation_type,
                        observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
                        provenance_status, sequence_number, payload_sha256, payload_json, scan_proves_safe
                    ) VALUES 
                    ('obs-old', 'audit-device', 'urn:systemmind:host:1', 'col-1', 'STATE_SNAPSHOT', 'old', ?, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 1, 'h1', '{}', 0),
                    ('obs-new', 'audit-device', 'urn:systemmind:host:1', 'col-1', 'STATE_SNAPSHOT', 'new', ?, 0.9, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 2, 'h2', '{}', 0)
                    """,
                    (old_ms, now_ms),
                )

                # 2. Processes: 1 active (must NEVER be pruned!), 1 exited old (pruned), 1 exited fresh (retained)
                conn.execute(
                    """
                    INSERT INTO process_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
                        user_name, uid, start_epoch_ms, exit_epoch_ms, ownership, detection_source,
                        observed_at_iso, observed_at_epoch_ms, scan_proves_safe
                    ) VALUES 
                    ('proc-active', 'audit-device', 'urn:systemmind:proc:active', 'PROCESS_SPAWNED', 10, 1, 'daemon', '/bin/daemon', 'root', 0, ?, NULL, 'SYSTEM_MANAGED', 'audit', 't', ?, 0),
                    ('proc-exited-old', 'audit-device', 'urn:systemmind:proc:old', 'PROCESS_EXITED', 20, 1, 'build', '/bin/make', 'root', 0, ?, ?, 'USER_MANAGED', 'audit', 't', ?, 0),
                    ('proc-exited-fresh', 'audit-device', 'urn:systemmind:proc:fresh', 'PROCESS_EXITED', 30, 1, 'git', '/bin/git', 'root', 0, ?, ?, 'USER_MANAGED', 'audit', 't', ?, 0)
                    """,
                    (old_ms, old_ms, old_ms, old_ms + 1000, old_ms + 1000, now_ms - 1000, now_ms, now_ms),
                )

                # 3. Files: 1 active (must NEVER be pruned!), 1 deleted old (pruned), 1 deleted fresh (retained)
                conn.execute(
                    """
                    INSERT INTO file_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, canonical_path, monitored_root,
                        file_name, trust_state, ownership, detection_source, observed_at_iso,
                        observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms, scan_proves_safe
                    ) VALUES 
                    ('file-active', 'audit-device', 'urn:systemmind:file:active', 'FILE_CREATED', '/etc/hosts', '/etc', 'hosts', 'SYSTEM_CORE_IMMUTABLE', 'SYSTEM_MANAGED', 'audit', 't', ?, ?, NULL, 0),
                    ('file-deleted-old', 'audit-device', 'urn:systemmind:file:old', 'FILE_DELETED', '/tmp/old.log', '/tmp', 'old.log', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 'audit', 't', ?, ?, ?, 0),
                    ('file-deleted-fresh', 'audit-device', 'urn:systemmind:file:fresh', 'FILE_DELETED', '/tmp/new.log', '/tmp', 'new.log', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 'audit', 't', ?, ?, ?, 0)
                    """,
                    (old_ms, old_ms, old_ms, old_ms, old_ms + 1000, now_ms, now_ms - 1000, now_ms),
                )
                conn.commit()

                # Test dry-run pruning
                dry_result = manager.apply_retention_pruning(current_epoch_ms=now_ms, dry_run=True)
                if dry_result.total_records_pruned < 3:
                    functional_verification_valid = False
                    issues.append(f"Dry-run expected >= 3 pruned records; got {dry_result.total_records_pruned}")

                # Test actual pruning
                prune_result = manager.apply_retention_pruning(current_epoch_ms=now_ms, dry_run=False)
                if not prune_result.success:
                    functional_verification_valid = False
                    issues.append(f"Retention pruning failed: {prune_result.error}")

                # Verify INV-RET-02: Active process and active file preserved
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM process_lifecycle_events WHERE event_id = 'proc-active';")
                if cursor.fetchone()[0] != 1:
                    functional_verification_valid = False
                    issues.append("INV-RET-02 violation: Active process was purged!")

                cursor.execute("SELECT COUNT(*) FROM file_lifecycle_events WHERE event_id = 'file-active';")
                if cursor.fetchone()[0] != 1:
                    functional_verification_valid = False
                    issues.append("INV-RET-02 violation: Active file was purged!")

                # Verify compaction
                compact_res = manager.execute_compaction(vacuum=True)
                if not compact_res.success or not compact_res.integrity_verified:
                    functional_verification_valid = False
                    issues.append("Compaction or integrity check failed.")

                # Verify online backup
                with tempfile.TemporaryDirectory() as tmp_dir:
                    bkp_path = Path(tmp_dir) / "test_backup.sqlite"
                    bkp_record = manager.create_online_backup(bkp_path, backup_type=BackupType.FULL_ONLINE, verify_integrity=True)
                    if not bkp_record.integrity_verified or not bkp_path.is_file():
                        functional_verification_valid = False
                        issues.append("Online hot backup creation or integrity verification failed.")

                    # Verify backup verification method
                    v_res = manager.verify_backup(bkp_path, expected_sha256=bkp_record.sha256_hash)
                    if not v_res.valid or not v_res.hash_matches or not v_res.integrity_ok:
                        functional_verification_valid = False
                        issues.append("Backup verification method reported invalid snapshot.")

                conn.close()
            except Exception as exc:
                functional_verification_valid = False
                issues.append(f"Functional verification exception: {exc}")

        is_valid = (
            migration_present
            and module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return RetentionAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
