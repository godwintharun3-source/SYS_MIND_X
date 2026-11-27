#!/usr/bin/env python3
"""Developer CLI to inspect application ownership classifications and user-app exclusions (Day 109)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from system_mind.applications.classifier import ApplicationOwnershipClassifier  # noqa: E402
from system_mind.applications.exclusion import UserAppExclusionEnforcer  # noqa: E402
from system_mind.applications.models import (  # noqa: E402
    ApplicationProfile,
    ApplicationType,
    ComponentOwnership,
    InstallScope,
)
from system_mind.packaging.ownership_exclusions import OwnershipExclusionsValidator  # noqa: E402


def _build_mock_profiles() -> list[ApplicationProfile]:
    """Build synthetic tripartite sample profiles without scanning personal folders."""
    return [
        ApplicationProfile(
            app_id="com.apple.Safari",
            display_name="Safari",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/System/Applications/Safari.app",
            executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="os_vendor",
            is_excluded_from_autonomous_updates=False,
        ),
        ApplicationProfile(
            app_id="com.microsoft.teams",
            display_name="Microsoft Teams",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Microsoft Teams.app",
            executable_path="/Applications/Microsoft Teams.app/Contents/MacOS/MSTeams",
            ownership=ComponentOwnership.VENDOR_MANAGED,
            managed_by="vendor_autoupdate",
            is_excluded_from_autonomous_updates=True,
        ),
        ApplicationOwnershipClassifier.classify_path("/System/Volumes/Data/Applications/Google Chrome.app"),
        ApplicationOwnershipClassifier.classify_path("/Users/dev/workspace/.venv/lib/python3.12/site-packages"),
        ApplicationOwnershipClassifier.classify_path("~/.zshrc"),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect Day 109 ownership classifications, exclusion verdicts, and SC-02 invariants."
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 109 packaging & charter audit.")
    parser.add_argument("--mock", action="store_true", help="Evaluate mock tripartite ownership & exclusion matrix.")
    parser.add_argument("--classify-path", type=str, help="Classify and evaluate exclusion for a single path.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    payload: dict[str, object] = {"scan_proves_safe": False}
    exit_code = 0

    if args.audit or (not args.mock and not args.classify_path):
        audit_res = OwnershipExclusionsValidator.audit()
        payload["audit"] = {
            "valid": audit_res.valid,
            "issues": list(audit_res.issues),
            "module_present": audit_res.module_present,
            "design_note_present": audit_res.design_note_present,
            "tool_present": audit_res.tool_present,
            "tests_present": audit_res.tests_present,
            "ast_safety_valid": audit_res.ast_safety_valid,
            "charter_invariants_valid": audit_res.charter_invariants_valid,
            "scan_proves_safe": audit_res.scan_proves_safe,
        }
        if not audit_res.valid:
            exit_code = 1

    if args.mock:
        summary = UserAppExclusionEnforcer.evaluate_profiles_batch(_build_mock_profiles())
        payload["mock"] = summary.to_dict()

    if args.classify_path:
        profile = ApplicationOwnershipClassifier.classify_path(args.classify_path)
        verdict = UserAppExclusionEnforcer.evaluate_profile(profile)
        payload["path_evaluation"] = {
            "input_path": args.classify_path,
            "ownership": profile.ownership.value,
            "app_type": profile.app_type.value,
            "is_excluded": verdict.is_excluded,
            "matching_rule": verdict.matching_rule,
            "reason": verdict.reason,
            "scan_proves_safe": False,
        }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if "audit" in payload:
            audit_info = payload["audit"]
            print("=" * 72)
            print("SYSTEM MIND X — Day 109 Ownership & User-App Exclusions Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if audit_info['valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Module Present      : {'PASSED' if audit_info['module_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Design Note Present : {'PASSED' if audit_info['design_note_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"CLI Tool Present    : {'PASSED' if audit_info['tool_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Tests Present       : {'PASSED' if audit_info['tests_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Python AST Safety   : {'PASSED' if audit_info['ast_safety_valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Charter Invariants  : {'PASSED' if audit_info['charter_invariants_valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Scan Proves Safe    : {audit_info['scan_proves_safe']} (SC-03 Mandatory False)")  # type: ignore[index]
            print("=" * 72)
            for issue in audit_info["issues"]:  # type: ignore[index]
                print(f"[!] {issue}")
        if "mock" in payload:
            mock_info = payload["mock"]
            print(
                f"[+] Mock Matrix: total={mock_info['total_profiles']}, "  # type: ignore[index]
                f"excluded={mock_info['excluded_count']}, "  # type: ignore[index]
                f"system_eligible={mock_info['system_eligible_count']}, "  # type: ignore[index]
                f"scan_proves_safe={mock_info['scan_proves_safe']}"  # type: ignore[index]
            )
        if "path_evaluation" in payload:
            eval_info = payload["path_evaluation"]
            print(
                f"[+] Path Check: ownership={eval_info['ownership']}, "  # type: ignore[index]
                f"is_excluded={eval_info['is_excluded']}, "  # type: ignore[index]
                f"rule={eval_info['matching_rule']}"  # type: ignore[index]
            )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
