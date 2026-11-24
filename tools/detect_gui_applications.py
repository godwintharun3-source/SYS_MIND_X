#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: GUI Application Inventory & Identifier Inspector.

Day 092: Inventory installed GUI applications and application identifiers.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.gui_inventory import (
    GuiAppInventoryCollector,
    GuiAppInventoryDelta,
    GuiAppInventoryResult,
)
from system_mind.applications.models import ApplicationProfile, ComponentOwnership
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.gui_application_inventory import (
    GuiApplicationInventoryValidator,
)


def main() -> int:
    """CLI Entrypoint for Day 092 GUI Application Inventory Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — GUI Application Inventory & Identifier Inspector (Day 092)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 092 packaging and invariant audit")
    parser.add_argument("--scan", action="store_true", help="Run GUI application inventory scan")
    parser.add_argument("--mock", action="store_true", help="Force mock platform adapter mode")
    parser.add_argument("--persist", action="store_true", help="Persist discovered profiles to SQLite database")
    parser.add_argument("--db-path", type=str, default=":memory:", help="SQLite database path (default: :memory:)")
    parser.add_argument("--delta", action="store_true", help="Demonstrate incremental inventory delta detection")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.scan, args.delta]):
        parser.print_help()
        return 0

    if args.audit:
        result = GuiApplicationInventoryValidator.audit(ROOT_DIR)
        if args.json:
            print(json.dumps({
                "valid": result.valid,
                "issues": list(result.issues),
                "module_present": result.module_present,
                "design_note_present": result.design_note_present,
                "tool_present": result.tool_present,
                "ast_safety_valid": result.ast_safety_valid,
                "charter_invariants_valid": result.charter_invariants_valid,
                "functional_verification_valid": result.functional_verification_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=" * 70)
            print("SYSTEM MIND X — Day 092 GUI Application Inventory Packaging Audit")
            print("=" * 70)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-03):     {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 70)
        return 0 if result.valid else 1

    if args.scan:
        res = GuiAppInventoryCollector.scan(mock=args.mock)
        persisted_count = 0

        if args.persist:
            conn = sqlite3.connect(args.db_path)
            conn.row_factory = sqlite3.Row
            migrator = DatabaseMigrator(DatabaseConfig(db_path=args.db_path))
            migrator.apply_all(conn=conn)
            engine = ApplicationProfileEngine(conn=conn)
            persisted_count = GuiAppInventoryCollector.persist_to_database(
                engine=engine,
                device_id="cli-device",
                profiles=res.profiles,
            )
            conn.close()

        if args.json:
            data = res.to_dict()
            if args.persist:
                data["persisted_count"] = persisted_count
                data["database_path"] = args.db_path
            print(json.dumps(data, indent=2))
        else:
            print("=" * 70)
            print("SYSTEM MIND X — Installed GUI Application Inventory")
            print("=" * 70)
            print(f"Collection Method:      {res.collection_method}")
            print(f"Collection Timestamp:   {res.collection_timestamp}")
            print(f"Host Platform:          {res.host_platform}")
            print(f"Total Discovered:       {res.total_count}")
            print(f"  SYSTEM_MANAGED:       {res.system_managed_count}")
            print(f"  VENDOR_MANAGED:       {res.vendor_managed_count}")
            print(f"  USER_MANAGED:         {res.user_managed_count}")
            print(f"Scan != Safe (SC-03):   {res.scan_proves_safe}")
            if args.persist:
                print(f"Persisted to DB:        {persisted_count} records ({args.db_path})")
            print("-" * 70)
            for p in res.profiles[:10]:
                print(f"[{p.ownership.value}] {p.display_name} ({p.bundle_id or p.app_id})")
                print(f"  Category:     {p.effective_category.value}")
                print(f"  Version:      {p.version} (Build: {p.build_version or 'N/A'})")
                print(f"  Path:         {p.install_path}")
                print(f"  Package:      {p.package_source.value}")
                print(f"  Sandbox:      {p.sandbox_status.value}")
                print(f"  Update Excl:  {p.is_excluded_from_autonomous_updates}")
                print()
            if res.total_count > 10:
                print(f"... and {res.total_count - 10} more application bundles.")
            print("=" * 70)
        return 0

    if args.delta:
        baseline = GuiAppInventoryCollector.get_mock_inventory()
        # Simulate delta: remove 1, update 1, add 1
        current = [p for p in baseline if p.app_id != "com.apple.Terminal"]
        # Update VS Code version
        vscode_orig = next(p for p in current if p.app_id == "com.microsoft.VSCode")
        current.remove(vscode_orig)
        current.append(ApplicationProfile(
            app_id=vscode_orig.app_id,
            display_name=vscode_orig.display_name,
            app_type=vscode_orig.app_type,
            install_scope=vscode_orig.install_scope,
            install_path=vscode_orig.install_path,
            executable_path=vscode_orig.executable_path,
            ownership=vscode_orig.ownership,
            managed_by=vscode_orig.managed_by,
            bundle_id=vscode_orig.bundle_id,
            version="1.96.0",  # Upgraded
            build_version="1.96.0.0",
            architecture=vscode_orig.architecture,
            category=vscode_orig.category,
            publisher_name=vscode_orig.publisher_name,
            team_id=vscode_orig.team_id,
            signing_authority=vscode_orig.signing_authority,
            signature_status=vscode_orig.signature_status,
            package_source=vscode_orig.package_source,
            sandbox_status=vscode_orig.sandbox_status,
            declared_entitlements=vscode_orig.declared_entitlements,
            scan_proves_safe=False,
        ))
        # Add new app
        current.append(ApplicationProfile(
            app_id="org.mozilla.firefox",
            display_name="Firefox",
            app_type=vscode_orig.app_type,
            install_scope=vscode_orig.install_scope,
            install_path="/Applications/Firefox.app",
            executable_path="/Applications/Firefox.app/Contents/MacOS/firefox",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="dmg",
            bundle_id="org.mozilla.firefox",
            version="132.0",
            category=vscode_orig.category,
            scan_proves_safe=False,
        ))

        delta = GuiAppInventoryCollector.compute_deltas(baseline, current)
        if args.json:
            print(json.dumps(delta.to_dict(), indent=2))
        else:
            print("=" * 70)
            print("SYSTEM MIND X — GUI Application Inventory Delta Analysis")
            print("=" * 70)
            print(f"Added Applications:     {len(delta.added)}")
            for a in delta.added:
                print(f"  + {a.display_name} ({a.bundle_id}) v{a.version}")
            print(f"Updated Applications:   {len(delta.updated)}")
            for u in delta.updated:
                print(f"  ~ {u.display_name} ({u.bundle_id}) v{u.version}")
            print(f"Removed Applications:   {len(delta.removed)}")
            for r in delta.removed:
                print(f"  - {r.display_name} ({r.bundle_id})")
            print(f"Unchanged Applications: {delta.unchanged_count}")
            print("=" * 70)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
