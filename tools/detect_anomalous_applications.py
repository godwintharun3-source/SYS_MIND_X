#!/usr/bin/env python3
"""SYSTEM MIND X — Renamed, Unsigned & Partially Installed Applications CLI & Auditor (Day 108)."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.anomalous_apps import ApplicationAnomalyInspector
from system_mind.packaging.anomalous_apps import AnomalousAppsValidator


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Anomalous (Renamed / Unsigned / Partial) Application Auditor (Day 108)"
    )
    parser.add_argument("--audit", action="store_true", help="Audit Day 108 packaging, AST safety, and invariants")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock anomalous bundle report")
    parser.add_argument("--inspect-dir", metavar="DIR", help="Read-only scan of an isolated directory for anomalous bundles")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    args = parser.parse_args()

    if not any([args.audit, args.mock, args.inspect_dir]):
        parser.print_help()
        return 0

    exit_code = 0
    payload: Dict[str, Any] = {"scan_proves_safe": False}

    if args.audit:
        res = AnomalousAppsValidator(project_root=ROOT_DIR).validate()
        payload["audit"] = asdict(res)
        if not res.valid:
            exit_code = 1
        if not args.json:
            print("=" * 72)
            print("SYSTEM MIND X — Day 108 Renamed/Unsigned/Partial Applications Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if res.valid else 'FAILED'}")
            print(f"Module Present      : {'PASSED' if res.module_present else 'FAILED'}")
            print(f"Design Note Present : {'PASSED' if res.design_note_present else 'FAILED'}")
            print(f"CLI Tool Present    : {'PASSED' if res.tool_present else 'FAILED'}")
            print(f"Tests Present       : {'PASSED' if res.tests_present else 'FAILED'}")
            print(f"Python AST Safety   : {'PASSED' if res.ast_safety_valid else 'FAILED'}")
            print(f"Charter Invariants  : {'PASSED' if res.charter_invariants_valid else 'FAILED'}")
            print(f"Scan Proves Safe    : {res.scan_proves_safe} (SC-03 Mandatory False)")
            if res.issues:
                for issue in res.issues:
                    print(f"  - [FAIL] {issue}")
            print("=" * 72)

    if args.mock:
        report = ApplicationAnomalyInspector.generate_mock_report()
        payload["mock_report"] = report.to_dict()
        if not args.json:
            print(
                f"[+] Mock Report: scanned={report.scanned_bundles_count}, "
                f"renamed={report.renamed_count}, unsigned={report.unsigned_count}, "
                f"partial={report.partial_count}, scan_proves_safe={report.scan_proves_safe}"
            )

    if args.inspect_dir:
        report = ApplicationAnomalyInspector.inspect_roots([Path(args.inspect_dir)])
        payload["inspect_report"] = report.to_dict()
        if not args.json:
            print(json.dumps(report.to_dict(), indent=2))

    if args.json:
        print(json.dumps(payload, indent=2))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
