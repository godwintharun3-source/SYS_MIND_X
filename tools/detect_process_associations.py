#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Process-to-Application Profile Association Inspector.

Day 097: Associate running processes with known application profiles.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional
import uuid

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.process_associator import (
    ApplicationProcessSummary,
    AssociationMatchStrategy,
    ProcessApplicationAssociator,
    ProcessAssociationRecord,
    ProcessAssociationRole,
    ProcessTelemetryInput,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.macos.process_detector import MacProcessDetector
from system_mind.packaging.process_association import ProcessAssociationValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 097 Process-to-Application Association Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Process-to-Application Profile Association Inspector (Day 097)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 097 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application process associations")
    parser.add_argument("--associate-live", action="store_true", help="Inspect live host processes and associate with database application profiles")
    parser.add_argument("--summary", type=str, metavar="APP_ID", help="Retrieve active process tree summary for an application")
    parser.add_argument("--list-all", action="store_true", help="List active process summaries for all mapped applications")
    parser.add_argument("--processes", type=str, metavar="APP_ID", help="List all running processes associated with an application profile")
    parser.add_argument("--check-permission", type=int, metavar="PID", help="Evaluate autonomous action and termination permissions for a PID (SC-02)")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.associate_live, args.summary, args.list_all, args.processes, args.check_permission is not None]):
        parser.print_help()
        return 0

    if args.audit:
        result = ProcessAssociationValidator.audit(ROOT_DIR)
        if args.json:
            print(json.dumps({
                "valid": result.valid,
                "issues": list(result.issues),
                "module_present": result.module_present,
                "migration_present": result.migration_present,
                "design_note_present": result.design_note_present,
                "tool_present": result.tool_present,
                "ast_safety_valid": result.ast_safety_valid,
                "charter_invariants_valid": result.charter_invariants_valid,
                "functional_verification_valid": result.functional_verification_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Day 097 Process Association Packaging & Invariants Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0028 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03/04): {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nIssues Identified:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 75)
        return 0 if result.valid else 1

    if args.mock:
        associator = ProcessApplicationAssociator()
        records, summaries = associator.generate_mock_process_associations()
        if args.json:
            print(json.dumps({
                "summaries": [s.to_dict() for s in summaries],
                "associations": [r.to_dict() for r in records],
            }, indent=2))
        else:
            print("=" * 85)
            print("SYSTEM MIND X — Mock Application Process Associations & Active Trees")
            print("=" * 85)
            for s in summaries:
                mem_mb = s.total_memory_rss_bytes / (1024 * 1024)
                print(f"Application:            {s.app_id} ({s.ownership})")
                print(f"Profile URN:            {s.profile_urn}")
                print(f"User Protection (SC-02):{s.is_user_managed_protected}")
                print(f"Main Process PID:       {s.main_pid}")
                print(f"Total Active Processes: {s.total_process_count} (Main: {s.main_process_count}, Helpers: {s.helper_process_count}, Workers: {s.worker_process_count})")
                print(f"Resource Footprint:     {mem_mb:.1f} MB RSS | {s.total_cpu_percent:.1f}% CPU")
                print(f"Scan != Safe (SC-03):   {s.scan_proves_safe}")
                print("-" * 85)
            print(f"{'PID':<7} {'Role':<18} {'Strategy':<22} {'Conf':<6} {'Name':<24} {'Path'}")
            print("-" * 85)
            for r in records:
                role = r.process_role.value
                strat = r.match_strategy.value
                conf = f"{r.confidence_score:.2f}"
                name = r.process_name[:22]
                path = r.executable_path[:40]
                print(f"{r.pid:<7} {role:<18} {strat:<22} {conf:<6} {name:<24} {path}")
            print("=" * 85)
        return 0

    conn = get_database_connection(args.db_path)
    engine = ApplicationProfileEngine(conn=conn)
    associator = ProcessApplicationAssociator(conn=conn)

    if args.associate_live:
        # Collect live processes using unprivileged MacProcessDetector
        detector = MacProcessDetector()
        report = detector.collect()
        profiles = engine.list_profiles()
        
        telemetry_inputs: List[ProcessTelemetryInput] = []
        for p in report.processes:
            cmd_binary = p.command.split()[0] if p.command else ""
            name = Path(cmd_binary).name if cmd_binary else p.command[:20]
            telemetry_inputs.append(
                ProcessTelemetryInput(
                    pid=p.pid,
                    ppid=p.ppid,
                    name=name,
                    executable_path=cmd_binary,
                    command_line=p.command,
                    user_name=p.user,
                    uid=p.uid,
                    memory_rss_bytes=p.rss_bytes,
                    cpu_percent=p.cpu_percent,
                )
            )

        associations = associator.associate_batch(telemetry_inputs, profiles)
        associator.save_associations(associations, conn=conn)
        active_summaries = associator.list_active_application_summaries(conn=conn)

        if args.json:
            print(json.dumps({
                "total_processes_observed": len(telemetry_inputs),
                "associations_count": len(associations),
                "active_applications": [s.to_dict() for s in active_summaries],
            }, indent=2))
        else:
            print(f"Observed {len(telemetry_inputs)} live processes. Associated {len(associations)} with application profiles.")
            print(f"Active Mapped Application Profiles: {len(active_summaries)}")
            for s in active_summaries:
                mem_mb = s.total_memory_rss_bytes / (1024 * 1024)
                print(f"  - [{s.app_id}] {s.total_process_count} procs (Main PID: {s.main_pid}) | {mem_mb:.1f} MB RSS | {s.total_cpu_percent:.1f}% CPU")
        return 0

    if args.summary:
        summary = associator.get_application_process_summary(app_id=args.summary, conn=conn)
        if not summary:
            print(f"No active running processes associated with '{args.summary}'.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(summary.to_dict(), indent=2))
        else:
            mem_mb = summary.total_memory_rss_bytes / (1024 * 1024)
            print(f"Active Process Tree Summary for '{args.summary}':")
            print(f"  Profile URN:              {summary.profile_urn}")
            print(f"  Ownership Tier:           {summary.ownership}")
            print(f"  User Protected (SC-02):   {summary.is_user_managed_protected}")
            print(f"  Main Executable PID:      {summary.main_pid}")
            print(f"  Total Process Count:      {summary.total_process_count}")
            print(f"    - Main Executables:     {summary.main_process_count}")
            print(f"    - Helper Processes:     {summary.helper_process_count}")
            print(f"    - Worker Processes:     {summary.worker_process_count}")
            print(f"  Aggregate Memory RSS:     {summary.total_memory_rss_bytes:,} bytes ({mem_mb:.2f} MB)")
            print(f"  Aggregate CPU:            {summary.total_cpu_percent:.1f}%")
            print(f"  Last Associated At:       {summary.last_associated_at}")
        return 0

    if args.list_all:
        summaries = associator.list_active_application_summaries(conn=conn)
        if not summaries:
            print("No active application process trees currently in database.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([s.to_dict() for s in summaries], indent=2))
        else:
            print("=" * 80)
            print("Active Application Process Trees in Database")
            print("=" * 80)
            for s in summaries:
                mem_mb = s.total_memory_rss_bytes / (1024 * 1024)
                print(f"{s.app_id:<32} {s.ownership:<14} Procs: {s.total_process_count:<3} RSS: {mem_mb:<6.1f} MB CPU: {s.total_cpu_percent:<4.1f}% Main PID: {s.main_pid}")
            print("=" * 80)
        return 0

    if args.processes:
        records = associator.get_associations(app_id=args.processes, only_active=True, conn=conn)
        if not records:
            print(f"No running processes found for application '{args.processes}'.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([r.to_dict() for r in records], indent=2))
        else:
            print(f"Running Processes for '{args.processes}' ({len(records)} found):")
            for r in records:
                role = r.process_role.value
                strat = r.match_strategy.value
                conf = f"{r.confidence_score:.2f}"
                print(f"  PID {r.pid:<6} [{role:<16}] Strategy: {strat:<22} Conf: {conf} Path: {r.executable_path}")
        return 0

    if args.check_permission is not None:
        target_pid = args.check_permission
        records = associator.get_associations(pid=target_pid, conn=conn)
        if not records:
            # Fallback to ephemeral unassociated record
            rec = ProcessAssociationRecord(
                association_id=str(uuid.uuid4()),
                device_id="default",
                pid=target_pid,
                ppid=1,
                process_urn=f"urn:proc:{target_pid}",
                process_name=f"pid_{target_pid}",
                executable_path="",
                process_role=ProcessAssociationRole.UNASSOCIATED,
                match_strategy=AssociationMatchStrategy.UNASSOCIATED,
                ownership="USER_MANAGED",
                is_user_managed_protected=True,
                scan_proves_safe=False,
            )
        else:
            rec = records[0]

        verdict = associator.evaluate_process_action_permission(rec)
        if args.json:
            print(json.dumps(verdict, indent=2))
        else:
            print(f"Process Action Permission Evaluation for PID {target_pid}:")
            print(f"  Process Name:                     {verdict['process_name']}")
            print(f"  Ownership Tier:                   {verdict['ownership']}")
            print(f"  Autonomous Action Allowed:        {verdict['is_autonomous_action_allowed']}")
            print(f"  Autonomous Termination Allowed:   {verdict['is_autonomous_termination_allowed']}")
            print(f"  Rationale:                        {verdict['reason']}")
            print(f"  Scan != Safe (SC-03):             {verdict['scan_proves_safe']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
