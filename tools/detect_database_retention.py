#!/usr/bin/env python3
"""Developer CLI tool to inspect database retention policies, compaction vacuum, and hot backups."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any, Dict, List, Optional

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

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


def run_audit(json_output: bool = False) -> int:
    """Audits Day 085 database retention, compaction, and backup packaging and safety invariants."""
    result = RetentionPackagingValidator.audit(ROOT_DIR)

    if json_output:
        payload = {
            "valid": result.valid,
            "issues": list(result.issues),
            "module_present": result.module_present,
            "design_note_present": result.design_note_present,
            "migration_present": result.migration_present,
            "tool_present": result.tool_present,
            "ast_safety_valid": result.ast_safety_valid,
            "charter_invariants_valid": result.charter_invariants_valid,
            "functional_verification_valid": result.functional_verification_valid,
            "scan_proves_safe": result.scan_proves_safe,
        }
        print(json.dumps(payload, indent=2))
        return 0 if result.valid else 1

    print("=================================================================")
    print(" SYSTEM MIND X — Database Retention & Compaction Invariant Audit")
    print(f" Monorepo root: {ROOT_DIR}")
    print("-----------------------------------------------------------------")
    print(f"[*] module_present:                  {'PASSED' if result.module_present else 'FAILED'}")
    print(f"[*] design_note_present:             {'PASSED' if result.design_note_present else 'FAILED'}")
    print(f"[*] migration_present:               {'PASSED' if result.migration_present else 'FAILED'}")
    print(f"[*] tool_present:                    {'PASSED' if result.tool_present else 'FAILED'}")
    print(f"[*] ast_safety_valid:                {'PASSED' if result.ast_safety_valid else 'FAILED'}")
    print(f"[*] charter_invariants_valid:        {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
    print(f"[*] functional_verification_valid:   {'PASSED' if result.functional_verification_valid else 'FAILED'}")
    print("-----------------------------------------------------------------")
    if result.issues:
        print("[!] Issues identified:")
        for issue in result.issues:
            print(f"    - {issue}")
    status_str = "PASSED" if result.valid else "FAILED"
    print(f"[+] All checks {status_str}. Overall status: {status_str}")
    print(f"    Charter Invariant SC-03: scan_proves_safe = {result.scan_proves_safe}")
    print("=================================================================")
    return 0 if result.valid else 1


def create_demo_database(db_file: Path) -> sqlite3.Connection:
    """Creates a local SQLite database populated with migrations 0001 through 0020 and sample data."""
    conn = sqlite3.connect(str(db_file))
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    old_ms = now_ms - (35 * 86_400_000)  # 35 days ago

    # Seed observations (1 old, 1 fresh)
    conn.execute(
        """
        INSERT INTO system_observation_records (
            record_id, device_id, entity_urn, collector_id, observation_type,
            observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
            provenance_status, sequence_number, payload_sha256, payload_json, scan_proves_safe
        ) VALUES 
        ('obs-old', 'dev-01', 'urn:systemmind:host:dev', 'col-1', 'STATE_SNAPSHOT', 'old', ?, 0.95, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 1, 'h1', '{}', 0),
        ('obs-new', 'dev-01', 'urn:systemmind:host:dev', 'col-1', 'STATE_SNAPSHOT', 'new', ?, 0.95, 'SUBSYSTEM_VERIFIED', 'VERIFIED_KERNEL', 2, 'h2', '{}', 0)
        """,
        (old_ms, now_ms),
    )

    # Seed processes (1 active, 1 exited old, 1 exited fresh)
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            user_name, uid, start_epoch_ms, exit_epoch_ms, ownership, detection_source,
            observed_at_iso, observed_at_epoch_ms, scan_proves_safe
        ) VALUES 
        ('proc-active', 'dev-01', 'urn:systemmind:proc:dev:1:100', 'PROCESS_SPAWNED', 100, 1, 'daemon', '/bin/daemon', 'root', 0, ?, NULL, 'SYSTEM_MANAGED', 'audit', 't', ?, 0),
        ('proc-exited-old', 'dev-01', 'urn:systemmind:proc:dev:1:200', 'PROCESS_EXITED', 200, 1, 'make', '/bin/make', 'user', 501, ?, ?, 'USER_MANAGED', 'audit', 't', ?, 0),
        ('proc-exited-fresh', 'dev-01', 'urn:systemmind:proc:dev:1:300', 'PROCESS_EXITED', 300, 1, 'git', '/bin/git', 'user', 501, ?, ?, 'USER_MANAGED', 'audit', 't', ?, 0)
        """,
        (old_ms, old_ms, old_ms, old_ms + 1000, old_ms + 1000, now_ms - 2000, now_ms, now_ms),
    )

    # Seed files (1 active, 1 deleted old, 1 deleted fresh)
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, monitored_root,
            file_name, trust_state, ownership, detection_source, observed_at_iso,
            observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms, scan_proves_safe
        ) VALUES 
        ('file-active', 'dev-01', 'urn:systemmind:file:active', 'FILE_CREATED', '/etc/hosts', '/etc', 'hosts', 'SYSTEM_CORE_IMMUTABLE', 'SYSTEM_MANAGED', 'audit', 't', ?, ?, NULL, 0),
        ('file-deleted-old', 'dev-01', 'urn:systemmind:file:old', 'FILE_DELETED', '/tmp/old.log', '/tmp', 'old.log', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 'audit', 't', ?, ?, ?, 0),
        ('file-deleted-fresh', 'dev-01', 'urn:systemmind:file:fresh', 'FILE_DELETED', '/tmp/new.log', '/tmp', 'new.log', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 'audit', 't', ?, ?, ?, 0)
        """,
        (old_ms, old_ms, old_ms, old_ms, old_ms + 1000, now_ms, now_ms - 1000, now_ms),
    )
    conn.commit()
    return conn


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect database retention policies, compaction vacuum, and hot backups."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit across Day 085 retention components.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display current retention policy definitions and database status.",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Execute retention policy pruning across expired operational tables.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate pruning without committing changes to disk.",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Execute WAL checkpoint and page vacuuming to reclaim disk space.",
    )
    parser.add_argument(
        "--backup",
        type=str,
        help="Create a verified online hot backup snapshot at specified file destination.",
    )
    parser.add_argument(
        "--verify",
        type=str,
        help="Verify cryptographic SHA-256 digest and page integrity of a backup file.",
    )
    parser.add_argument(
        "--full-maintenance",
        type=str,
        help="Run full maintenance cycle (backup -> prune -> compact -> verify) with backup destination.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format.",
    )

    args = parser.parse_args()

    if args.audit:
        return run_audit(json_output=args.json)

    # Use a temporary database for demo commands
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_file = Path(tmp_dir) / "demo_digital_twin.sqlite"
        conn = create_demo_database(db_file)
        manager = DatabaseMaintenanceManager(conn, db_path=str(db_file), device_id="macbook-air-m1-01")

        if args.status:
            policies = manager.get_policies()
            ok, msg = manager.verify_database_integrity()
            db_size = manager._get_database_size_bytes()
            if args.json:
                print(
                    json.dumps(
                        {
                            "database_path": str(db_file),
                            "database_size_bytes": db_size,
                            "integrity_status": msg,
                            "policies": [p.to_dict() for p in policies],
                        },
                        indent=2,
                    )
                )
            else:
                print("=================================================================")
                print(" SYSTEM MIND X — Database Retention & Maintenance Status")
                print(f" Database Size:     {db_size} bytes")
                print(f" Integrity Check:   {msg}")
                print("-----------------------------------------------------------------")
                print("Configured Retention Policies:")
                for p in policies:
                    status_lbl = "ENABLED" if p.is_enabled else "DISABLED"
                    print(f"  - [{status_lbl:<8}] {p.domain_name:<26} -> {p.target_table:<28} ({p.retention_days} days)")
                print("=================================================================")
            return 0

        if args.prune:
            res = manager.apply_retention_pruning(dry_run=args.dry_run)
            if args.json:
                print(json.dumps(res.to_dict(), indent=2))
            else:
                print("=================================================================")
                print(f" SYSTEM MIND X — Retention Pruning ({'DRY RUN' if args.dry_run else 'EXECUTED'})")
                print(f" Run ID:        {res.run_id}")
                print(f" Total Pruned:  {res.total_records_pruned} records in {res.duration_ms}ms")
                print("-----------------------------------------------------------------")
                for tbl, count in res.records_pruned_by_table.items():
                    print(f"  - {tbl:<32}: {count} rows")
                print("=================================================================")
            return 0 if res.success else 1

        if args.compact:
            res = manager.execute_compaction(vacuum=True)
            if args.json:
                print(json.dumps(res.to_dict(), indent=2))
            else:
                print("=================================================================")
                print(" SYSTEM MIND X — Database Compaction & Vacuum")
                print(f" Run ID:             {res.run_id}")
                print(f" Initial Size:       {res.initial_size_bytes} bytes")
                print(f" Final Size:         {res.final_size_bytes} bytes")
                print(f" Bytes Reclaimed:    {res.bytes_freed} bytes ({res.reclaimed_ratio * 100:.2f}%)")
                print(f" Integrity Verified: {'PASSED' if res.integrity_verified else 'FAILED'}")
                print(f" Duration:           {res.duration_ms}ms")
                print("=================================================================")
            return 0 if res.success else 1

        if args.backup:
            target = Path(args.backup).resolve()
            rec = manager.create_online_backup(target, verify_integrity=True)
            if args.json:
                print(json.dumps(rec.to_dict(), indent=2))
            else:
                print("=================================================================")
                print(" SYSTEM MIND X — Verified Online Hot Backup")
                print(f" Backup ID:          {rec.backup_id}")
                print(f" Destination:        {rec.backup_file_path}")
                print(f" Size:               {rec.size_bytes} bytes")
                print(f" SHA-256 Digest:     {rec.sha256_hash}")
                print(f" WAL Checkpoint:     {'COMPLETED' if rec.wal_checkpointed else 'FAILED'}")
                print(f" Integrity Verified: {'PASSED' if rec.integrity_verified else 'FAILED'}")
                print("=================================================================")
            return 0

        if args.verify:
            v_res = manager.verify_backup(args.verify)
            if args.json:
                print(json.dumps(v_res.to_dict(), indent=2))
            else:
                print("=================================================================")
                print(" SYSTEM MIND X — Backup Verification")
                print(f" Target File:        {v_res.backup_file_path}")
                print(f" Computed SHA-256:   {v_res.sha256_hash}")
                print(f" Page Integrity:     {v_res.integrity_message}")
                print(f" Overall Status:     {'VALID' if v_res.valid else 'INVALID'}")
                print("=================================================================")
            return 0 if v_res.valid else 1

        if args.full_maintenance:
            b_target = Path(args.full_maintenance) / "scheduled_backup.sqlite"
            cycle_res = manager.run_full_maintenance_cycle(backup_destination=b_target)
            if args.json:
                print(json.dumps(cycle_res, indent=2))
            else:
                print("=================================================================")
                print(" SYSTEM MIND X — Full Maintenance Cycle Completed")
                print(" Summary:")
                print(f"  - Backup Size:     {cycle_res.get('backup', {}).get('size_bytes')} bytes")
                print(f"  - Records Pruned:  {cycle_res.get('retention_prune', {}).get('total_records_pruned')}")
                print(f"  - Bytes Reclaimed: {cycle_res.get('compaction', {}).get('bytes_freed')}")
                print(f"  - Final Integrity: {cycle_res.get('final_integrity_check', {}).get('message')}")
                print("=================================================================")
            return 0

        parser.print_help()
        return 0


if __name__ == "__main__":
    sys.exit(main())
