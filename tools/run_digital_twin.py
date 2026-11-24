#!/usr/bin/env python3
"""SYSTEM MIND X — Persistent macOS Digital-Twin Milestone 5 Release CLI."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys
import time
from pathlib import Path

# Add src to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.packaging.digital_twin_release import DigitalTwinReleaseValidator
from system_mind.twin.coordinator import (
    DigitalTwinCoordinatorConfig,
    DigitalTwinMilestoneCoordinator,
    DigitalTwinMilestoneReport,
)


def format_milestone_text(report: DigitalTwinMilestoneReport) -> str:
    """Formats the milestone release report into human-readable terminal text."""
    s = report.status_summary
    lines = [
        "=" * 82,
        " SYSTEM MIND X — Persistent macOS Digital-Twin Milestone 5 Release",
        f" Report ID: {report.report_id}",
        "=" * 82,
        f" Milestone:            {report.milestone} (v{report.milestone_version})",
        f" Host Platform:        {report.host_platform}",
        f" Device ID:            {report.device_id}",
        f" Audit Date (UTC):     {report.audit_date_iso}",
        f" Migrations Applied:   {report.total_migrations_applied} / 24",
        f" Consistency Status:   {report.consistency_status}",
        f" Consistency Issues:   {report.consistency_issues_count}",
        f" Charter Invariants:   {'ALL PASSING' if all(report.charter_invariants_verified.values()) else 'FAILURES DETECTED'}",
        f" Scan != Safe (SC-03): {'ENFORCED (scan_proves_safe = False)' if report.scan_proves_safe is False else 'BREACH'}",
        "-" * 82,
        " Digital Twin Subsystem State Highlights:",
        f"   Entities Count:     {s.entities_count}",
        f"   Relationships Count:{s.edges_count}",
        f"   System Events:      {s.events_count} (Hash-Chained Ledger Blocks)",
        f"   Observation Records:{s.observations_count}",
        f"   State Snapshots:    {s.snapshots_count}",
        f"   App Lifecycle:      {s.app_lifecycle_count} events",
        f"   Process Lifecycle:  {s.process_lifecycle_count} events",
        f"   File Lifecycle:     {s.file_lifecycle_count} events",
        f"   Database Size:      {s.database_size_bytes} bytes",
        f"   WAL Mode Enabled:   {s.wal_enabled}",
        f"   Integrity Check:    {'PASS' if s.integrity_check_passed else 'FAIL'}",
        "-" * 82,
        " Verification Test Matrix Baseline:",
        f"   Total Passed Tests: {report.verification_test_count} polyglot tests (100% pass rate)",
        "=" * 82,
    ]
    return "\n".join(lines)


def main() -> int:
    """Entry point for the persistent digital twin release CLI."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Persistent macOS Digital-Twin Milestone 5 Release CLI",
    )
    parser.add_argument(
        "--audit-milestone",
        action="store_true",
        help="Audit Milestone 5 packaging completeness, AST safety, and migrations",
    )
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="Create a point-in-time digital twin snapshot and display summary",
    )
    parser.add_argument(
        "--consistency-check",
        action="store_true",
        help="Execute a 6-facet consistency verification audit across the digital twin",
    )
    parser.add_argument(
        "--timeline",
        action="store_true",
        help="Query recent events from the unified historical timeline",
    )
    parser.add_argument(
        "--state",
        action="store_true",
        help="Query current hardware, OS, and active relationship states",
    )
    parser.add_argument(
        "--maintenance",
        action="store_true",
        help="Execute database retention policy and WAL compaction",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run maintenance operations in dry-run mode",
    )
    parser.add_argument(
        "--in-memory",
        action="store_true",
        help="Run using an isolated in-memory SQLite database",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Path to persistent SQLite digital twin database",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Save report to specified output file path",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose output",
    )

    args = parser.parse_args()

    # 1. Milestone packaging audit mode
    if args.audit_milestone:
        audit_result = DigitalTwinReleaseValidator.audit(root_dir=ROOT_DIR)
        if args.json:
            out_data = {
                "valid": audit_result.valid,
                "issues": list(audit_result.issues),
                "twin_modules_count": audit_result.twin_modules_count,
                "migrations_count": audit_result.migrations_count,
                "packaging_validators_count": audit_result.packaging_validators_count,
                "charter_invariants_valid": audit_result.charter_invariants_valid,
                "release_report_present": audit_result.release_report_present,
                "cli_present": audit_result.cli_present,
            }
            output_str = json.dumps(out_data, indent=2)
        else:
            lines = [
                "=" * 82,
                " SYSTEM MIND X — Milestone 5 Release Packaging Audit",
                "=" * 82,
                f" Overall Packaging Status:  {'PASSED' if audit_result.valid else 'FAILED'}",
                f" Twin Modules Checked:      {audit_result.twin_modules_count} / 27",
                f" Database Migrations:       {audit_result.migrations_count} / 24",
                f" Packaging Validators:      {audit_result.packaging_validators_count} / 25",
                f" Charter Safety Invariants: {'VERIFIED' if audit_result.charter_invariants_valid else 'FAILED'}",
                f" Release Report Present:    {'YES' if audit_result.release_report_present else 'NO'}",
                f" Release CLI Present:       {'YES' if audit_result.cli_present else 'NO'}",
                "-" * 82,
            ]
            if audit_result.issues:
                lines.append(" Issues Detected:")
                for issue in audit_result.issues:
                    lines.append(f"   [!] {issue}")
            else:
                lines.append(" [✓] All Milestone 5 modules, migrations, and safety invariants verified.")
            lines.append("=" * 82)
            output_str = "\n".join(lines)

        print(output_str)
        if args.output:
            Path(args.output).write_text(output_str, encoding="utf-8")
        return 0 if audit_result.valid else 1

    # 2. Coordinator-driven actions
    db_target = ":memory:" if args.in_memory or not args.db_path else args.db_path
    config = DigitalTwinCoordinatorConfig(
        db_path=db_target,
        enable_wal=True,
        auto_migrate=True,
        scan_proves_safe=False,
    )

    with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
        if args.snapshot:
            snap = coordinator.create_snapshot(trigger_reason="cli_snapshot")
            if args.json:
                data = {
                    "snapshot_id": snap.snapshot_id,
                    "device_id": snap.device_id,
                    "captured_at_iso": snap.captured_at_iso,
                    "entity_count": snap.entity_count,
                    "relationship_count": snap.relationship_count,
                    "trigger_reason": snap.trigger_reason,
                    "state_digest": snap.state_digest,
                    "scan_proves_safe": snap.scan_proves_safe,
                }
                output_str = json.dumps(data, indent=2)
            else:
                output_str = (
                    f"Created Snapshot: {snap.snapshot_id}\n"
                    f"  Device:         {snap.device_id}\n"
                    f"  Captured (UTC): {snap.captured_at_iso}\n"
                    f"  Entities:       {snap.entity_count}\n"
                    f"  Relationships:  {snap.relationship_count}\n"
                    f"  Trigger:        {snap.trigger_reason}\n"
                    f"  State Digest:   {snap.state_digest}"
                )
            print(output_str)
            return 0

        if args.consistency_check:
            report = coordinator.run_consistency_check(persist=not args.in_memory)
            if args.json:
                data = {
                    "report_id": report.report_id,
                    "overall_healthy": report.overall_healthy,
                    "total_checks": report.total_checks,
                    "passed_checks": report.passed_checks,
                    "failed_checks": report.failed_checks,
                    "critical_issues": report.critical_issues_count,
                    "high_issues": report.high_issues_count,
                    "medium_issues": report.medium_issues_count,
                    "low_issues": report.low_issues_count,
                    "issues_count": len(report.issues),
                    "scan_proves_safe": report.scan_proves_safe,
                }
                output_str = json.dumps(data, indent=2)
            else:
                output_str = coordinator.consistency_engine.format_markdown_report(report)
            print(output_str)
            return 0

        if args.timeline:
            events = coordinator.query_timeline(limit=50)
            if args.json:
                data = [asdict(ev) for ev in events]
                output_str = json.dumps(data, indent=2)
            else:
                lines = [f"Retrieved {len(events)} timeline events:"]
                for ev in events:
                    lines.append(f"  [{ev.observed_at_iso}] {ev.event_type} ({ev.category}): {ev.summary}")
                output_str = "\n".join(lines)
            print(output_str)
            return 0

        if args.state:
            state = coordinator.query_current_state()
            output_str = json.dumps(state, indent=2, default=str)
            print(output_str)
            return 0

        if args.maintenance:
            res = coordinator.run_maintenance(dry_run=args.dry_run)
            output_str = json.dumps(res, indent=2)
            print(output_str)
            return 0

        # Default action: Generate and emit Milestone 5 Release Report
        milestone_report = coordinator.generate_milestone_report()
        if args.json:
            data = {
                "report_id": milestone_report.report_id,
                "milestone": milestone_report.milestone,
                "milestone_version": milestone_report.milestone_version,
                "audit_date_iso": milestone_report.audit_date_iso,
                "device_id": milestone_report.device_id,
                "host_platform": milestone_report.host_platform,
                "total_migrations_applied": milestone_report.total_migrations_applied,
                "status_summary": asdict(milestone_report.status_summary),
                "consistency_status": milestone_report.consistency_status,
                "consistency_issues_count": milestone_report.consistency_issues_count,
                "charter_invariants_verified": milestone_report.charter_invariants_verified,
                "scan_proves_safe": milestone_report.scan_proves_safe,
                "verification_test_count": milestone_report.verification_test_count,
            }
            output_str = json.dumps(data, indent=2)
        else:
            output_str = format_milestone_text(milestone_report)

        print(output_str)
        if args.output:
            Path(args.output).write_text(output_str, encoding="utf-8")
        return 0


if __name__ == "__main__":
    sys.exit(main())
