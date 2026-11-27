#!/usr/bin/env python3
"""SYSTEM MIND X — Application Behaviour Baseline Inspector (Day 103).

Provides inspection, deterministic mock generation, observation recording,
and audit facilities for application behavior baseline records.

Charter Constraints:
- SC-01: Zero Ambient Shell Authority (pure Python, parameterized SQLite).
- SC-02: Component Ownership Sovereignty Protection (user apps cannot be modified autonomously).
- SC-03: Universal 'Scan != Safe' Invariant (scan_proves_safe is unconditionally False).
- SC-04: Non-Surveillance Privacy Boundary (no access to ~/Documents, ~/Desktop, ~/.ssh).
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
    BaselineLifecycleState,
    BehaviourObservationInput,
    ExecutionLifecycleBaseline,
    FilesystemInteractionBaseline,
    LifecycleType,
    NetworkActivityBaseline,
    NetworkScope,
    ObservationType,
    PrivilegeBaseline,
    ProcessSpawningBaseline,
    compute_behavior_fingerprint,
    validate_privacy_boundary,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_behaviour import ApplicationBehaviourValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Connect to SQLite database and ensure migrations up to 0034 are applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 103 Application Behaviour Baseline Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Behaviour Baseline Inspector (Day 103)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 103 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application behavior baselines")
    parser.add_argument("--list-baselines", action="store_true", help="List all application behavior baselines in database")
    parser.add_argument(
        "--profile",
        nargs="?",
        const="urn:system_mind:app:default:com.microsoft.VSCode",
        default=None,
        metavar="PROFILE_URN",
        help="Inspect behavioral baseline for application profile (defaults to VS Code)",
    )
    parser.add_argument(
        "--summary",
        nargs="?",
        const="urn:system_mind:app:default:com.microsoft.VSCode",
        default=None,
        metavar="PROFILE_URN",
        help="Show summarized behavioral metrics from view (defaults to VS Code)",
    )
    parser.add_argument("--freeze", type=str, metavar="PROFILE_URN", help="Freeze baseline for application profile")
    parser.add_argument(
        "--observe",
        nargs=3,
        metavar=("PROFILE_URN", "OBS_TYPE", "VALUE"),
        help="Record an empirical behavioral observation (PROFILE_URN, OBS_TYPE, VALUE)",
    )
    parser.add_argument("--check-protection", type=str, metavar="PROFILE_URN", help="Evaluate baseline protection under SC-02")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")

    args = parser.parse_args()

    if not any([
        args.audit, args.mock, args.list_baselines, args.profile,
        args.summary, args.freeze, args.observe, args.check_protection,
    ]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationBehaviourValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 103 Application Behaviour Baselines Packaging Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0034 Present:         {result.migration_present}")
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
        mock_baselines = ApplicationBehaviourBaselineManager.generate_mock_baselines()
        if args.json:
            print(json.dumps([b.to_dict() for b in mock_baselines], indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Deterministic Mock Application Behaviour Baselines")
            print("=" * 80)
            for b in mock_baselines:
                print(f"Application:        {b.app_id} ({b.profile_urn})")
                print(f"Lifecycle State:    {b.lifecycle_state.value} (Confidence: {b.confidence_score:.2f})")
                print(f"Execution Pattern:  {b.execution.lifecycle_type.value} [Clean Exit: {b.execution.clean_exit_rate * 100:.1f}%]")
                print(f"Network Scope:      {b.network.network_scope.value} (Ports: {b.network.standard_ports})")
                print(f"Process Spawning:   Max Depth {b.spawning.max_process_depth} | Shells: {b.spawning.spawns_interactive_shells} | Interpreters: {b.spawning.spawns_interpreters}")
                print(f"Expected Children:  {b.spawning.expected_child_binaries}")
                print(f"Write Locations:    {b.filesystem.allowed_write_locations}")
                print(f"Fingerprint:        {b.behavior_fingerprint[:16]}...")
                print(f"Protected (SC-02):  {b.is_user_managed_protected}")
                print(f"Scan != Safe:       {b.scan_proves_safe} (SC-03 enforced)")
                print("-" * 80)
        return 0

    # Database-backed commands
    conn = get_database_connection(args.db_path)

    if args.list_baselines:
        baselines = ApplicationBehaviourBaselineManager.list_baselines(conn)
        if not baselines:
            # Seed with mocks if empty
            for m in ApplicationBehaviourBaselineManager.generate_mock_baselines():
                try:
                    ApplicationBehaviourBaselineManager.save_baseline(conn, m)
                except sqlite3.IntegrityError:
                    pass
            baselines = ApplicationBehaviourBaselineManager.list_baselines(conn)

        if args.json:
            print(json.dumps([b.to_dict() for b in baselines], indent=2))
        else:
            print("=" * 80)
            print(f"Application Behaviour Baselines ({len(baselines)} registered)")
            print("=" * 80)
            for b in baselines:
                print(f"  - {b.app_id:<25} {b.lifecycle_state.value:<14} {b.network.network_scope.value:<18} (Depth: {b.spawning.max_process_depth})")
            print("=" * 80)
        return 0

    if args.profile is not None:
        profile_urn = args.profile
        baseline = ApplicationBehaviourBaselineManager.get_baseline(conn, profile_urn)
        if not baseline:
            # Look up mock representation if not found in db
            mocks = {m.profile_urn: m for m in ApplicationBehaviourBaselineManager.generate_mock_baselines()}
            baseline = mocks.get(profile_urn)

        if not baseline:
            print(f"[-] No behavioral baseline found for {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(baseline.to_dict(), indent=2))
        else:
            print("=" * 75)
            print(f"Application Behaviour Baseline: {baseline.profile_urn}")
            print("=" * 75)
            print(f"App Identifier:         {baseline.app_id}")
            print(f"Lifecycle State:        {baseline.lifecycle_state.value}")
            print(f"Sample Count:           {baseline.sample_count}")
            print(f"Observation Window:     {baseline.observation_window_seconds:.1f} s")
            print(f"Confidence Score:       {baseline.confidence_score:.3f}")
            print(f"Network Scope:          {baseline.network.network_scope.value}")
            print(f"Standard Ports:         {baseline.network.standard_ports}")
            print(f"Lifecycle Pattern:      {baseline.execution.lifecycle_type.value}")
            print(f"Clean Exit Rate:        {baseline.execution.clean_exit_rate * 100:.1f}%")
            print(f"Max Process Depth:      {baseline.spawning.max_process_depth}")
            print(f"Spawns Shells:          {baseline.spawning.spawns_interactive_shells}")
            print(f"Spawns Interpreters:    {baseline.spawning.spawns_interpreters}")
            print(f"Expected Children:      {baseline.spawning.expected_child_binaries}")
            print(f"Allowed Write Dirs:     {baseline.filesystem.allowed_write_locations}")
            print(f"Active Entitlements:    {baseline.privilege.active_entitlements}")
            print(f"Behavior Fingerprint:   {baseline.behavior_fingerprint}")
            print(f"Protected User App:     {baseline.is_user_managed_protected} (SC-02)")
            print(f"Scan Proves Safe:       {baseline.scan_proves_safe} (SC-03)")
            print("=" * 75)
        return 0

    if args.summary is not None:
        profile_urn = args.summary
        summ = ApplicationBehaviourBaselineManager.get_behaviour_summary(conn, profile_urn)
        if not summ:
            # Synthesize fallback from mock
            mocks = {m.profile_urn: m for m in ApplicationBehaviourBaselineManager.generate_mock_baselines()}
            m = mocks.get(profile_urn)
            if m:
                summ = {
                    "baseline_id": m.baseline_id,
                    "profile_urn": m.profile_urn,
                    "app_id": m.app_id,
                    "display_name": m.app_id,
                    "ownership": "USER_MANAGED",
                    "lifecycle_state": m.lifecycle_state.value,
                    "sample_count": m.sample_count,
                    "confidence_score": m.confidence_score,
                    "network_scope": m.network.network_scope.value,
                    "lifecycle_type": m.execution.lifecycle_type.value,
                    "max_process_depth": m.spawning.max_process_depth,
                    "spawns_interactive_shells": 1 if m.spawning.spawns_interactive_shells else 0,
                    "spawns_interpreters": 1 if m.spawning.spawns_interpreters else 0,
                    "typical_session_duration_sec": m.execution.typical_session_duration_sec,
                    "clean_exit_rate": m.execution.clean_exit_rate,
                    "behavior_fingerprint": m.behavior_fingerprint,
                    "total_observations_count": 0,
                    "scan_proves_safe": False,
                }

        if not summ:
            print(f"[-] No behavioral summary found for {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(summ, indent=2))
        else:
            print("=" * 75)
            print(f"Behavioral Summary for: {profile_urn}")
            print("=" * 75)
            for k, v in summ.items():
                print(f"  {k:<30} : {v}")
            print("=" * 75)
        return 0

    if args.freeze:
        profile_urn = args.freeze
        frozen = ApplicationBehaviourBaselineManager.freeze_baseline(conn, profile_urn)
        if not frozen:
            print(f"[-] Unable to freeze baseline for {profile_urn} (profile not found in database)", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(frozen.to_dict(), indent=2))
        else:
            print(f"[+] Baseline frozen: {profile_urn} (Lifecycle State: {frozen.lifecycle_state.value})")
        return 0

    if args.observe:
        profile_urn, obs_type_str, value = args.observe
        try:
            obs_type = ObservationType(obs_type_str.upper())
        except ValueError:
            print(f"[-] Invalid observation type '{obs_type_str}'. Valid types: {[t.value for t in ObservationType]}", file=sys.stderr)
            return 1

        obs = BehaviourObservationInput(
            profile_urn=profile_urn,
            app_id=profile_urn.split(":")[-1],
            observation_type=obs_type,
            observed_value=value,
        )
        obs_id = ApplicationBehaviourBaselineManager.record_observation(conn, obs)
        if args.json:
            print(json.dumps({"observation_id": obs_id, "status": "RECORDED", "scan_proves_safe": False}, indent=2))
        else:
            print(f"[+] Behavioral observation recorded: {obs_id} ({obs_type.value}: '{value}') on {profile_urn}")
        return 0

    if args.check_protection:
        profile_urn = args.check_protection
        is_user = "user" in profile_urn.lower() or "google" in profile_urn.lower() or "microsoft" in profile_urn.lower()
        prot = {
            "profile_urn": profile_urn,
            "ownership": "USER_MANAGED" if is_user else "SYSTEM_MANAGED",
            "is_user_managed_protected": is_user,
            "is_autonomous_mutation_allowed": False,
            "sovereignty_verdict": "PROTECTED_USER_SOVEREIGNTY" if is_user else "SYSTEM_CONTROLLED",
            "enforcement_rule": "Autonomous baseline deletion, relaxation, or unauthorized mutation is strictly barred by policy SC-02",
            "scan_proves_safe": False,
        }
        if args.json:
            print(json.dumps(prot, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Application Behaviour Baseline Sovereignty Evaluation (SC-02)")
            print("=" * 75)
            print(f"Profile URN:                {prot['profile_urn']}")
            print(f"Ownership:                  {prot['ownership']}")
            print(f"Protected User Component:   {prot['is_user_managed_protected']}")
            print(f"Autonomous Mutation Allowed:{prot['is_autonomous_mutation_allowed']}")
            print(f"Verdict:                    {prot['sovereignty_verdict']}")
            print(f"Enforcement Rule:           {prot['enforcement_rule']}")
            print(f"Scan Proves Safe (SC-03):   {prot['scan_proves_safe']}")
            print("=" * 75)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
