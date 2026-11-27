#!/usr/bin/env python3
"""SYSTEM MIND X — Application Behavioural Deviation Inspector (Day 104).

Provides inspection, deterministic mock generation, observation evaluation,
and audit facilities for application behavioral deviations without disruptive blocking.

Charter Constraints:
- SC-01: Zero Ambient Shell Authority (pure Python, parameterized SQLite).
- SC-02: Component Ownership Sovereignty Protection (user apps cannot be killed/blocked autonomously).
- SC-03: Universal 'Scan != Safe' Invariant (scan_proves_safe is unconditionally False).
- SC-04: Non-Surveillance Privacy Boundary (no access to ~/Documents, ~/Desktop, ~/.ssh).
- INV-DEV-01: Non-Disruptive Operational Guarantee (is_autonomous_blocking_allowed = False).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.behaviour_baseline import (
    ApplicationBehaviourBaseline,
    ApplicationBehaviourBaselineManager,
    BehaviourObservationInput,
    ObservationType,
)
from system_mind.applications.behaviour_deviation import (
    ApplicationDeviationDetector,
    BehaviourDeviationRecord,
    DeviationCategory,
    DeviationSeverity,
    DeviationVerdict,
)
from system_mind.applications.models import ComponentOwnership
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_deviations import ApplicationDeviationValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Connect to SQLite database and ensure migrations up to 0035 are applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 104 Application Behavioural Deviation Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Behavioural Deviation Inspector (Day 104)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 104 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application deviations")
    parser.add_argument("--list-deviations", action="store_true", help="List all application deviations in database")
    parser.add_argument(
        "--profile",
        nargs="?",
        const="urn:system_mind:app:default:com.microsoft.VSCode",
        default=None,
        metavar="PROFILE_URN",
        help="Inspect behavioral deviations for application profile (defaults to VS Code)",
    )
    parser.add_argument(
        "--summary",
        nargs="?",
        const="urn:system_mind:app:default:com.microsoft.VSCode",
        default=None,
        metavar="PROFILE_URN",
        help="Show summarized deviation metrics from view (defaults to VS Code)",
    )
    parser.add_argument(
        "--eval-obs",
        nargs=3,
        metavar=("PROFILE_URN", "OBS_TYPE", "VALUE"),
        help="Evaluate a runtime observation against established baseline (PROFILE_URN, OBS_TYPE, VALUE)",
    )
    parser.add_argument(
        "--check-protection",
        type=str,
        metavar="PROFILE_URN",
        help="Evaluate non-blocking sovereignty protection under SC-02 and INV-DEV-01",
    )
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")

    args = parser.parse_args()

    if not any([
        args.audit, args.mock, args.list_deviations, args.profile,
        args.summary, args.eval_obs, args.check_protection,
    ]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationDeviationValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 104 Behavioural Deviations Packaging Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0035 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (SC-01):             {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03):  {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan Proves Safe (SC-03):       {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues Detected:")
                for issue in result.issues:
                    print(f"  [!] {issue}")
            print("=" * 75)
        return 0 if result.valid else 1

    if args.mock:
        mock_deviations = ApplicationDeviationDetector.generate_mock_deviations()
        if args.json:
            print(json.dumps([d.to_dict() for d in mock_deviations], indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Deterministic Mock Application Behavioural Deviations")
            print("=" * 80)
            for d in mock_deviations:
                print(f"Application:        {d.app_id} ({d.profile_urn})")
                print(f"Category:           {d.category.value} | Severity: {d.severity.value} | Verdict: {d.verdict.value}")
                print(f"Observed:           {d.observed_value}")
                print(f"Expected:           {d.baseline_expectation}")
                print(f"Anomaly Score:      {d.anomaly_score:.2f} (Benign Candidate: {d.is_benign_adaptation_candidate})")
                print(f"Explanation:        {d.explanation}")
                print(f"Autonomous Block:   {d.is_autonomous_blocking_allowed} (INV-DEV-01: Strictly Prohibited)")
                print(f"Protected (SC-02):  {d.is_user_managed_protected}")
                print(f"Scan != Safe:       {d.scan_proves_safe} (SC-03 Enforced)")
                print("-" * 80)
        return 0

    # Database-backed commands
    conn = get_database_connection(args.db_path)

    if args.list_deviations:
        deviations = ApplicationDeviationDetector.list_all_deviations(conn)
        if not deviations:
            # Seed with mocks if empty
            for m in ApplicationDeviationDetector.generate_mock_deviations():
                try:
                    # Seed minimal application_profile if not present to satisfy FK
                    conn.cursor().execute(
                        """
                        INSERT OR IGNORE INTO application_profiles (
                            profile_urn, app_id, app_type, app_category, display_name,
                            install_scope, ownership, package_source, sandbox_status,
                            signature_status, signing_authority, network_capability,
                            is_excluded_from_autonomous_updates, privacy_risk_score,
                            created_at, updated_at
                        ) VALUES (?, ?, 'GUI_APP', 'DEVELOPER_TOOL', ?, 'USER_LOCAL', 'USER_MANAGED', 'DIRECT_DOWNLOAD', 'NOT_SANDBOXED', 'VALID_SIGNATURE', 'DEVELOPER_ID', 'FULL_CLIENT_SERVER', 1, 0.2, '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z')
                        """,
                        (m.profile_urn, m.app_id, m.app_id),
                    )
                    conn.commit()
                    ApplicationDeviationDetector.save_deviation(conn, m)
                except sqlite3.IntegrityError:
                    pass
            deviations = ApplicationDeviationDetector.list_all_deviations(conn)

        if args.json:
            print(json.dumps([d.to_dict() for d in deviations], indent=2))
        else:
            print("=" * 80)
            print(f"Application Behavioural Deviations ({len(deviations)} recorded)")
            print("=" * 80)
            for d in deviations:
                print(f"  - [{d.severity.value:<8}] {d.app_id:<22} {d.category.value:<20} {d.verdict.value:<20} (Score: {d.anomaly_score:.2f})")
            print("=" * 80)
        return 0

    if args.profile is not None:
        profile_urn = args.profile
        deviations = ApplicationDeviationDetector.get_deviations_for_profile(conn, profile_urn)
        if not deviations:
            # Look up mock representation if not found in db
            mocks = [m for m in ApplicationDeviationDetector.generate_mock_deviations() if m.profile_urn == profile_urn]
            deviations = mocks

        if not deviations:
            print(f"[-] No behavioral deviations found for {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps([d.to_dict() for d in deviations], indent=2))
        else:
            print("=" * 75)
            print(f"Application Behavioural Deviations: {profile_urn}")
            print("=" * 75)
            for d in deviations:
                print(f"Deviation ID:       {d.deviation_id}")
                print(f"Category:           {d.category.value}")
                print(f"Severity:           {d.severity.value}")
                print(f"Verdict:            {d.verdict.value}")
                print(f"Observed:           {d.observed_value}")
                print(f"Expected:           {d.baseline_expectation}")
                print(f"Anomaly Score:      {d.anomaly_score:.2f}")
                print(f"Benign Candidate:   {d.is_benign_adaptation_candidate}")
                print(f"Protected User App: {d.is_user_managed_protected} (SC-02)")
                print(f"Autonomous Block:   {d.is_autonomous_blocking_allowed} (INV-DEV-01)")
                print(f"Scan Proves Safe:   {d.scan_proves_safe} (SC-03)")
                print(f"Explanation:        {d.explanation}")
                print("-" * 75)
            print("=" * 75)
        return 0

    if args.summary is not None:
        profile_urn = args.summary
        summ = ApplicationDeviationDetector.get_deviation_summary(conn, profile_urn)
        if not summ:
            # Fallback mock summary
            mocks = [m for m in ApplicationDeviationDetector.generate_mock_deviations() if m.profile_urn == profile_urn]
            if mocks:
                d = mocks[0]
                summ = {
                    "profile_urn": d.profile_urn,
                    "app_id": d.app_id,
                    "display_name": d.app_id,
                    "ownership": "USER_MANAGED",
                    "app_category": "DEVELOPER_TOOL",
                    "total_deviations": len(mocks),
                    "high_critical_count": sum(1 for m in mocks if m.severity in (DeviationSeverity.HIGH, DeviationSeverity.CRITICAL)),
                    "medium_count": sum(1 for m in mocks if m.severity == DeviationSeverity.MEDIUM),
                    "low_info_count": sum(1 for m in mocks if m.severity in (DeviationSeverity.LOW, DeviationSeverity.INFO)),
                    "benign_adaptation_count": sum(1 for m in mocks if m.is_benign_adaptation_candidate),
                    "max_anomaly_score": max(m.anomaly_score for m in mocks),
                    "is_autonomous_blocking_allowed": 0,
                    "scan_proves_safe": 0,
                }

        if not summ:
            print(f"[-] No deviation summary found for {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(summ, indent=2))
        else:
            print("=" * 75)
            print(f"Behavioral Deviation Summary for: {profile_urn}")
            print("=" * 75)
            for k, v in summ.items():
                print(f"  {k:<32} : {v}")
            print("=" * 75)
        return 0

    if args.eval_obs:
        profile_urn, obs_type_str, value = args.eval_obs
        try:
            obs_type = ObservationType(obs_type_str.upper())
        except ValueError:
            print(f"[-] Invalid observation type '{obs_type_str}'. Valid types: {[t.value for t in ObservationType]}", file=sys.stderr)
            return 1

        # Look up baseline or mock baseline
        baseline = ApplicationBehaviourBaselineManager.get_baseline(conn, profile_urn)
        if not baseline:
            mocks = {m.profile_urn: m for m in ApplicationBehaviourBaselineManager.generate_mock_baselines()}
            baseline = mocks.get(profile_urn)

        if not baseline:
            print(f"[-] No behavioral baseline established for {profile_urn}. Establish baseline before evaluating deviations.", file=sys.stderr)
            return 1

        obs = BehaviourObservationInput(
            profile_urn=profile_urn,
            app_id=baseline.app_id,
            observation_type=obs_type,
            observed_value=value,
        )

        dev = ApplicationDeviationDetector.evaluate_observation(
            baseline=baseline,
            observation=obs,
            is_user_managed=baseline.is_user_managed_protected,
        )

        if dev:
            try:
                ApplicationDeviationDetector.save_deviation(conn, dev)
            except sqlite3.Error:
                pass  # in-memory demo fallback

            if args.json:
                print(json.dumps(dev.to_dict(), indent=2))
            else:
                print("=" * 75)
                print("[!] Behavioral Deviation Detected (NON-BLOCKING ALERT)")
                print("=" * 75)
                print(f"Category:           {dev.category.value}")
                print(f"Severity:           {dev.severity.value}")
                print(f"Verdict:            {dev.verdict.value}")
                print(f"Observed:           {dev.observed_value}")
                print(f"Expected:           {dev.baseline_expectation}")
                print(f"Anomaly Score:      {dev.anomaly_score:.2f}")
                print(f"Benign Candidate:   {dev.is_benign_adaptation_candidate}")
                print(f"Autonomous Block:   {dev.is_autonomous_blocking_allowed} (INV-DEV-01)")
                print(f"Explanation:        {dev.explanation}")
                print("=" * 75)
        else:
            if args.json:
                print(json.dumps({
                    "status": "CONSISTENT_WITH_BASELINE",
                    "profile_urn": profile_urn,
                    "observation_type": obs_type.value,
                    "observed_value": value,
                    "scan_proves_safe": False,
                }, indent=2))
            else:
                print(f"[+] Observation '{value}' is consistent with established baseline for {profile_urn}. (Scan != Safe)")
        return 0

    if args.check_protection:
        profile_urn = args.check_protection
        is_user = "user" in profile_urn.lower() or "google" in profile_urn.lower() or "microsoft" in profile_urn.lower()
        prot = ApplicationDeviationDetector.evaluate_blocking_sovereignty(
            profile_urn=profile_urn,
            ownership=ComponentOwnership.USER_MANAGED if is_user else ComponentOwnership.SYSTEM_MANAGED,
        )
        if args.json:
            print(json.dumps(prot, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Non-Disruptive Operational Guarantee & Sovereignty (SC-02 / INV-DEV-01)")
            print("=" * 75)
            print(f"Profile URN:                {prot['profile_urn']}")
            print(f"Ownership:                  {prot['ownership']}")
            print(f"Protected User Component:   {prot['is_user_managed_protected']}")
            print(f"Autonomous Blocking Allowed:{prot['is_autonomous_blocking_allowed']} (INV-DEV-01: Prohibited)")
            print(f"Verdict:                    {prot['sovereignty_verdict']}")
            print(f"Enforcement Rule:           {prot['enforcement_rule']}")
            print(f"Scan Proves Safe (SC-03):   {prot['scan_proves_safe']}")
            print("=" * 75)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
