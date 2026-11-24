#!/usr/bin/env python3
"""SYSTEM MIND X — Digital Twin Consistency Report Generator & Invariant Auditor (Day 089).

Evaluates structural, relational, temporal, and cryptographic consistency across
in-memory digital twin property graphs and SQLite event ledgers.

Enforces:
- SC-01: Zero ambient shell authority (pure in-memory Python and parameterized SQL)
- SC-02: Component ownership preservation (SYSTEM_MANAGED, VENDOR_MANAGED, USER_MANAGED)
- SC-03: Universal 'Scan != Safe' Invariant (scan_proves_safe = False)
- INV-CONS-01 through INV-CONS-08: Referential integrity, lineage acyclicity, temporal
  validity alignment, attributive binding, ledger hash continuity, and actionable remediations.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Optional

# Ensure src/ is on sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from system_mind.packaging.twin_consistency import TwinConsistencyPackagingValidator
from system_mind.twin.consistency import (
    ConsistencyReportConfig,
    DigitalTwinConsistencyEngine,
    DigitalTwinConsistencyReport,
)
from system_mind.twin.graph import DigitalTwinGraph


def run_packaging_audit() -> int:
    """Executes Day 089 packaging, safety, and functional validation audit."""
    print("=" * 65)
    print(" SYSTEM MIND X — Digital Twin Consistency Invariant Audit")
    print(f" Monorepo root: {ROOT_DIR}")
    print("-" * 65)

    audit = TwinConsistencyPackagingValidator.audit(ROOT_DIR)

    checks = [
        ("module_present", audit.module_present),
        ("design_note_present", audit.design_note_present),
        ("migration_present", audit.migration_present),
        ("tool_present", audit.tool_present),
        ("ast_safety_valid", audit.ast_safety_valid),
        ("charter_invariants_valid", audit.charter_invariants_valid),
        ("functional_verification_valid", audit.functional_verification_valid),
    ]

    for name, passed in checks:
        status_str = "PASSED" if passed else "FAILED"
        print(f"[*] {name:<30}: {status_str}")

    print("-" * 65)
    if audit.valid and not audit.issues:
        print("[+] All checks PASSED. Overall status: PASSED")
        print("    Charter Invariant SC-03: scan_proves_safe = False")
        print("=" * 65)
        return 0

    print("[-] Audit FAILED with issues:")
    for issue in audit.issues:
        print(f"    - {issue}")
    print("=" * 65)
    return 1


def setup_in_memory_connection(root_dir: Path) -> sqlite3.Connection:
    """Initializes in-memory SQLite connection with migrations applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = root_dir / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def render_terminal_report(report: DigitalTwinConsistencyReport, verbose: bool = False) -> None:
    """Prints a structured summary table to standard output."""
    status_label = "HEALTHY (0 Critical / High Issues)" if report.overall_healthy else "DEGRADED (Issues Detected)"
    print("=" * 80)
    print(" SYSTEM MIND X — Digital Twin Consistency & Integrity Report")
    print("-" * 80)
    print(f" Report ID:       {report.report_id}")
    print(f" Device ID:       {report.device_id}")
    print(f" Executed At:     {report.executed_at_iso}")
    print(f" Overall Status:  {status_label}")
    print(f" Charter Safety:  scan_proves_safe = {report.scan_proves_safe} (SC-03 Enforced)")
    print("-" * 80)
    print(f" Checks Executed: {report.total_checks} | Passed: {report.passed_checks} | Failed: {report.failed_checks}")
    print(f" Issues by Tier:  CRITICAL: {report.critical_issues_count} | HIGH: {report.high_issues_count} | MEDIUM: {report.medium_issues_count} | LOW: {report.low_issues_count}")
    print("=" * 80)

    print("\n[+] Integrity Rule Results:")
    print(f"{'Rule Code':<14} | {'Category':<22} | {'Issues':<6} | {'Status'}")
    print("-" * 80)
    for s in report.check_summaries:
        status_sym = "PASS" if s.passed else "FAIL"
        print(f"{s.rule_code:<14} | {s.category.value:<22} | {s.issue_count:<6} | {status_sym}")
    print("-" * 80)

    if report.issues and (verbose or not report.overall_healthy):
        print("\n[-] Detected Inconsistencies & Remediation Actions:")
        print(f"{'Severity':<10} | {'Rule':<12} | {'Description':<35} | {'Action'}")
        print("-" * 80)
        for issue in report.issues:
            desc = issue.description[:33] + ".." if len(issue.description) > 35 else issue.description
            print(f"{issue.severity.value:<10} | {issue.rule_code:<12} | {desc:<35} | {issue.suggested_action}")
        print("-" * 80)
    elif not report.issues:
        print("\n[+] Perfect structural coherence: zero inconsistencies detected.")
    print("=" * 80)


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Generate Digital Twin Consistency Report (Day 089)."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run Day 089 packaging and safety invariant audit.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run comprehensive digital twin consistency evaluation.",
    )
    parser.add_argument(
        "--in-memory",
        action="store_true",
        help="Execute against transient in-memory replica with all migrations applied.",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default="",
        help="Path to SQLite database file.",
    )
    parser.add_argument(
        "--device-id",
        type=str,
        default="default_device",
        help="Target device ID to evaluate.",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Persist report and issues to consistency_check_reports tables.",
    )
    parser.add_argument(
        "--format",
        choices=["text", "json", "markdown"],
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="",
        help="Path to write report output.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show detailed list of all detected anomalies.",
    )

    args = parser.parse_args()

    if args.audit:
        return run_packaging_audit()

    if not args.check:
        parser.print_help()
        return 0

    # Establish database connection
    if args.in_memory or not args.db_path:
        conn = setup_in_memory_connection(ROOT_DIR)
    else:
        conn = sqlite3.connect(args.db_path)

    graph = DigitalTwinGraph()
    engine = DigitalTwinConsistencyEngine(conn=conn, graph=graph, device_id=args.device_id)

    config = ConsistencyReportConfig(device_id=args.device_id)
    report = engine.generate_consistency_report(config=config, persist=args.persist)

    # Format output
    if args.format == "json":
        output_str = json.dumps(report.to_dict(), indent=2)
    elif args.format == "markdown":
        output_str = engine.format_markdown_report(report)
    else:
        output_str = ""
        render_terminal_report(report, verbose=args.verbose)

    if args.output and output_str:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_str, encoding="utf-8")
        print(f"[+] Report written to {out_path}")
    elif output_str and args.format != "text":
        print(output_str)

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
