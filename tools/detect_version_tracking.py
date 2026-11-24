#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Version & Update Ownership Inspector.

Day 095: Track application versions and update ownership.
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
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.version_tracker import (
    ApplicationVersionDelta,
    ApplicationVersionTracker,
    UpdateManagerType,
    VersionTransitionRecord,
    VersionTransitionType,
    compare_versions,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.version_tracking import VersionTrackingValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 095 Application Version & Update Ownership Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Version & Update Ownership Inspector (Day 095)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 095 packaging and invariant audit")
    parser.add_argument("--history", type=str, metavar="APP_ID", help="Query version transition history for application identifier")
    parser.add_argument("--downgrades", action="store_true", help="Query all detected version downgrade anomalies")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock version transitions and delta report")
    parser.add_argument("--check-update", type=str, metavar="APP_ID", help="Inspect update manager and evaluate autonomous update permissions (SC-02)")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.history, args.downgrades, args.mock, args.check_update]):
        parser.print_help()
        return 0

    if args.audit:
        result = VersionTrackingValidator.audit(ROOT_DIR)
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
            print("=" * 70)
            print("SYSTEM MIND X — Day 095 Version Tracking & Update Ownership Packaging Audit")
            print("=" * 70)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0026 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03):  {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 70)
        return 0 if result.valid else 1

    tracker = ApplicationVersionTracker()

    if args.mock:
        delta = tracker.generate_mock_delta()
        if args.json:
            print(json.dumps(delta.to_dict(), indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Version Transition Delta Report (Total: {delta.total_scanned})")
            print("=" * 70)
            print(f"Upgrades:          {delta.upgrades_count}")
            print(f"Downgrades:        {delta.downgrades_count} (Flagged Anomalies)")
            print(f"Build Updates:     {delta.build_updates_count}")
            print(f"Reinstalls:        {delta.reinstalls_count}")
            print(f"Initial Discovered:{delta.initial_discoveries_count}")
            print(f"Scan != Safe:      {delta.scan_proves_safe} (SC-03)")
            print("-" * 70)
            for t in delta.transitions:
                flag = " [!] DOWNGRADE" if t.is_downgrade else ""
                prev = t.previous_version or "None"
                auto_str = "Allowed" if t.is_autonomous_update_allowed else "Blocked (SC-02)"
                print(f"[{t.transition_type.value:18}] {t.app_id:<24} {prev} -> {t.new_version}{flag}")
                print(f"   Ownership: {t.ownership.value:<14} Manager: {t.update_manager.value:<20} Auto-Update: {auto_str}")
                if t.downgrade_reason:
                    print(f"   Reason: {t.downgrade_reason}")
            print("=" * 70)
        return 0

    # Database-dependent commands
    conn = get_database_connection(args.db_path)
    engine = ApplicationProfileEngine(conn=conn)

    if args.check_update:
        app_id = args.check_update
        # Populate mock profiles if in-memory
        if not args.db_path:
            mock_delta = tracker.generate_mock_delta()
            for t in mock_delta.transitions:
                prof = ApplicationProfile(
                    app_id=t.app_id,
                    display_name=t.app_id.split(".")[-1].capitalize(),
                    app_type=ApplicationType.USER_DESKTOP_APP if t.ownership != ComponentOwnership.SYSTEM_MANAGED else ApplicationType.SYSTEM_CORE,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path=f"/Applications/{t.app_id.split('.')[-1]}.app",
                    executable_path=f"/Applications/{t.app_id.split('.')[-1]}.app/Contents/MacOS/{t.app_id.split('.')[-1]}",
                    ownership=t.ownership,
                    managed_by=t.update_manager.value,
                    version=t.new_version,
                    is_excluded_from_autonomous_updates=not t.is_autonomous_update_allowed,
                    category=AppProfileCategory.USER_DESKTOP_GUI if t.ownership != ComponentOwnership.SYSTEM_MANAGED else AppProfileCategory.SYSTEM_CORE,
                    scan_proves_safe=False,
                )
                engine.save_profile(prof, track_version=True)

        profile = engine.get_profile(app_id)
        if not profile:
            print(f"Error: Application profile '{app_id}' not found.", file=sys.stderr)
            conn.close()
            return 1

        manager = tracker.detect_update_manager(profile.ownership, profile.managed_by, profile.install_path)
        allowed, reason = tracker.evaluate_update_permission(profile.ownership, manager)

        data = {
            "app_id": profile.app_id,
            "display_name": profile.display_name,
            "ownership": profile.ownership.value,
            "managed_by": profile.managed_by,
            "detected_update_manager": manager.value,
            "is_autonomous_update_allowed": allowed,
            "update_permission_reason": reason,
            "is_excluded_from_autonomous_updates": profile.is_excluded_from_autonomous_updates,
            "scan_proves_safe": False,
        }

        if args.json:
            print(json.dumps(data, indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Update Ownership Evaluation: {profile.display_name}")
            print("=" * 70)
            print(f"App Identifier:         {profile.app_id}")
            print(f"Ownership Category:     {profile.ownership.value}")
            print(f"Reported Managed By:    {profile.managed_by}")
            print(f"Detected Update Manager:{manager.value}")
            print(f"Autonomous Update:      {'ALLOWED' if allowed else 'BLOCKED (SC-02)'}")
            print(f"Governance Rationale:   {reason}")
            print(f"Scan != Safe (SC-03):   False")
            print("=" * 70)

        conn.close()
        return 0

    if args.history:
        app_id = args.history
        # Populate mock if in-memory
        if not args.db_path:
            # Create baseline then update to simulate history
            p_base = ApplicationProfile(
                app_id=app_id,
                display_name=app_id.split(".")[-1].capitalize(),
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path=f"/Applications/{app_id.split('.')[-1]}.app",
                executable_path=f"/Applications/{app_id.split('.')[-1]}.app/Contents/MacOS/app",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="HOMEBREW_CASK",
                version="1.0.0",
                build_version="100",
                is_excluded_from_autonomous_updates=True,
                category=AppProfileCategory.USER_DESKTOP_GUI,
                scan_proves_safe=False,
            )
            engine.save_profile(p_base, track_version=True)
            p_up = ApplicationProfile(
                app_id=app_id,
                display_name=app_id.split(".")[-1].capitalize(),
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path=f"/Applications/{app_id.split('.')[-1]}.app",
                executable_path=f"/Applications/{app_id.split('.')[-1]}.app/Contents/MacOS/app",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="HOMEBREW_CASK",
                version="1.2.0",
                build_version="120",
                is_excluded_from_autonomous_updates=True,
                category=AppProfileCategory.USER_DESKTOP_GUI,
                scan_proves_safe=False,
            )
            engine.save_profile(p_up, track_version=True)

        history = engine.get_version_history(app_id)
        if args.json:
            print(json.dumps([h.to_dict() for h in history], indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Version Transition History: {app_id} (Records: {len(history)})")
            print("=" * 70)
            for h in history:
                prev = h.previous_version or "None"
                flag = " [!] DOWNGRADE" if h.is_downgrade else ""
                print(f"[{h.transition_timestamp}] {h.transition_type.value:18} {prev} -> {h.new_version}{flag}")
                print(f"   Ownership: {h.ownership.value:<14} Manager: {h.update_manager.value:<18} Autonomous: {h.is_autonomous_update_allowed}")
            print("=" * 70)

        conn.close()
        return 0

    if args.downgrades:
        # Populate mock if in-memory
        if not args.db_path:
            mock_delta = tracker.generate_mock_delta()
            for t in mock_delta.transitions:
                prof = ApplicationProfile(
                    app_id=t.app_id,
                    display_name=t.app_id.split(".")[-1].capitalize(),
                    app_type=ApplicationType.USER_DESKTOP_APP if t.ownership != ComponentOwnership.SYSTEM_MANAGED else ApplicationType.SYSTEM_CORE,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path=f"/Applications/{t.app_id.split('.')[-1]}.app",
                    executable_path=f"/Applications/{t.app_id.split('.')[-1]}.app/Contents/MacOS/{t.app_id.split('.')[-1]}",
                    ownership=t.ownership,
                    managed_by=t.update_manager.value,
                    version=t.new_version,
                    is_excluded_from_autonomous_updates=not t.is_autonomous_update_allowed,
                    category=AppProfileCategory.USER_DESKTOP_GUI if t.ownership != ComponentOwnership.SYSTEM_MANAGED else AppProfileCategory.SYSTEM_CORE,
                    scan_proves_safe=False,
                )
                engine.save_profile(prof, device_id="mock")
                tracker.record_transition(t, conn=conn)

        downgrades = engine.get_version_downgrades()
        if args.json:
            print(json.dumps([d.to_dict() for d in downgrades], indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Version Downgrade Anomalies (Total: {len(downgrades)})")
            print("=" * 70)
            for d in downgrades:
                print(f"[{d.transition_timestamp}] App: {d.app_id}")
                print(f"   Version Change: {d.previous_version} -> {d.new_version} (DOWNGRADE)")
                print(f"   Reason / Anomaly: {d.downgrade_reason}")
                print(f"   Manager: {d.update_manager.value} | Ownership: {d.ownership.value}")
            print("=" * 70)

        conn.close()
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
