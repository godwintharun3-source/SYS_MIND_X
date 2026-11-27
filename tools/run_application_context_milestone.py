#!/usr/bin/env python3
"""SYSTEM MIND X — Milestone 6: Application Context Intelligence Release CLI (Day 110)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from system_mind.applications.milestone_release import (  # noqa: E402
    ApplicationContextCoordinatorConfig,
    ApplicationContextMilestoneCoordinator,
    ApplicationContextMilestoneReport,
)
from system_mind.packaging.application_context_release import (  # noqa: E402
    ApplicationContextReleaseValidator,
)


def _format_report_text(report: ApplicationContextMilestoneReport) -> str:
    s = report.status_summary
    lines = [
        "=" * 82,
        " SYSTEM MIND X — Milestone 6: Application Context Intelligence Release",
        f" Report ID: {report.report_id}",
        "=" * 82,
        f" Milestone:            {report.milestone} (v{report.milestone_version})",
        f" Host Platform:        {report.host_platform}",
        f" Device ID:            {report.device_id}",
        f" Audit Date (UTC):     {report.audit_date_iso}",
        f" M6 Migrations:        {report.milestone6_migrations_applied} / 13 (Total DB: {report.total_migrations_applied})",
        f" Charter Invariants:   {'ALL PASSING' if all(report.charter_invariants_verified.values()) else 'FAILURES DETECTED'}",
        f" Scan != Safe (SC-03): {'ENFORCED (scan_proves_safe = False)' if report.scan_proves_safe is False else 'BREACH'}",
        "-" * 82,
        f" Profiles:             {s.profiles_count} (SYSTEM={s.system_managed_count}, VENDOR={s.vendor_managed_count}, USER={s.user_managed_count})",
        f" Excluded Updates:     {s.excluded_profiles_count}",
        f" SQLite Integrity:     {'PASS' if s.integrity_check_passed else 'FAIL'}",
        "=" * 82,
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Milestone 6 Application Context Intelligence Release CLI"
    )
    parser.add_argument("--audit-milestone", action="store_true", help="Audit Milestone 6 completeness, AST SC-01 safety, and migrations.")
    parser.add_argument("--seed-mock", action="store_true", help="Seed isolated synthetic tripartite data (safe mock preview).")
    parser.add_argument("--in-memory", action="store_true", help="Use an isolated in-memory SQLite database.")
    parser.add_argument("--db-path", type=str, default=None, help="Path to SQLite database.")
    parser.add_argument("--markdown", action="store_true", help="Render certification Markdown snapshot.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    parser.add_argument("--output", type=str, default=None, help="Optional file path to write formatted output.")
    args = parser.parse_args(argv)

    if args.audit_milestone:
        audit_res = ApplicationContextReleaseValidator.audit(root_dir=ROOT_DIR)
        if args.json:
            out_str = json.dumps(
                {
                    "valid": audit_res.valid,
                    "issues": list(audit_res.issues),
                    "modules_count": audit_res.modules_count,
                    "migrations_count": audit_res.migrations_count,
                    "packaging_validators_count": audit_res.packaging_validators_count,
                    "design_notes_count": audit_res.design_notes_count,
                    "cli_tools_count": audit_res.cli_tools_count,
                    "ast_safety_valid": audit_res.ast_safety_valid,
                    "charter_invariants_valid": audit_res.charter_invariants_valid,
                    "release_report_present": audit_res.release_report_present,
                    "scan_proves_safe": audit_res.scan_proves_safe,
                },
                indent=2,
            )
        else:
            lines = [
                "=" * 82,
                " SYSTEM MIND X — Milestone 6 Release Packaging Audit",
                "=" * 82,
                f" Overall Packaging Status:  {'PASSED' if audit_res.valid else 'FAILED'}",
                f" Application Modules:       {audit_res.modules_count} / 21",
                f" Database Migrations (M6):  {audit_res.migrations_count} / 13",
                f" Packaging Validators:      {audit_res.packaging_validators_count} / 20",
                f" Design Notes (091-110):    {audit_res.design_notes_count} / 20",
                f" CLI Tools:                 {audit_res.cli_tools_count} / 20",
                f" Python AST Safety (SC-01): {'PASSED' if audit_res.ast_safety_valid else 'FAILED'}",
                f" Charter Invariants:        {'VERIFIED' if audit_res.charter_invariants_valid else 'FAILED'}",
                f" Release Report Present:    {'YES' if audit_res.release_report_present else 'NO'}",
                f" Scan != Safe (SC-03):      {audit_res.scan_proves_safe}",
                "=" * 82,
            ]
            for issue in audit_res.issues:
                lines.append(f" [!] {issue}")
            out_str = "\n".join(lines)
        print(out_str)
        if args.output:
            Path(args.output).write_text(out_str, encoding="utf-8")
        return 0 if audit_res.valid else 1

    db_target = ":memory:" if args.in_memory or not args.db_path else args.db_path
    cfg = ApplicationContextCoordinatorConfig(db_path=db_target, auto_migrate=True, scan_proves_safe=False)
    with ApplicationContextMilestoneCoordinator(cfg) as coord:
        if args.seed_mock:
            coord.seed_mock_tripartite_dataset()
        report = coord.generate_milestone_report()
        if args.json:
            out_str = json.dumps(report.to_dict(), indent=2)
        elif args.markdown:
            out_str = coord.format_markdown_report(report)
        else:
            out_str = _format_report_text(report)
        print(out_str)
        if args.output:
            Path(args.output).write_text(out_str, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
