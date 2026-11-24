#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Permissions and Entitlements Inspector.

Day 100: Record permission and entitlement information where accessible.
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
from system_mind.applications.permission_recorder import (
    ApplicationPermissionEntry,
    ApplicationPermissionRecorder,
    ApplicationPermissionSummary,
    AuthorizationStatus,
    PermissionCategory,
    PermissionType,
    validate_privacy_boundary,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.signing_evidence import SigningEvidenceExtractor
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_permissions import ApplicationPermissionValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 100 Application Permissions and Entitlements Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Permissions & Entitlements Inspector (Day 100)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 100 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application permission profiles")
    parser.add_argument("--scan", type=str, metavar="PATH", help="Scan bundle or Info.plist for declared entitlements & privacy usages")
    parser.add_argument("--app", type=str, metavar="PROFILE_URN", help="Retrieve stored permission entries for an application profile")
    parser.add_argument("--summary", type=str, metavar="PROFILE_URN", help="Retrieve aggregated permission summary for an application profile")
    parser.add_argument("--list-all", action="store_true", help="List all application permission summaries in database")
    parser.add_argument("--check-protection", type=str, metavar="PROFILE_URN", help="Evaluate permission protection and sovereignty under SC-02")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.scan, args.app, args.summary, args.list_all, args.check_protection]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationPermissionValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 100 Permissions & Entitlements Packaging Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0031 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety Valid (SC-01):       {result.ast_safety_valid}")
            print(f"Charter Invariants Valid:       {result.charter_invariants_valid}")
            print(f"Functional Verification Valid:  {result.functional_verification_valid}")
            print(f"Universal Scan != Safe (SC-03): {result.scan_proves_safe} (MUST be False)")
            print("=" * 75)
            if result.issues:
                print("Issues Detected:")
                for issue in result.issues:
                    print(f"  - {issue}")
            else:
                print("[+] All Day 100 packaging, module inventories, AST safety, and charter invariants PASSED.")
        return 0 if result.valid else 1

    if args.mock:
        db_path = args.db_path or ":memory:"
        engine = ApplicationProfileEngine(db_path=db_path)
        conn = engine.conn
        migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        migrator.apply_all(conn=conn)

        mock_apps = [
            ("com.google.chrome", "Google Chrome", ComponentOwnership.USER_MANAGED, AppProfileCategory.USER_DESKTOP_GUI),
            ("com.microsoft.vscode", "Visual Studio Code", ComponentOwnership.USER_MANAGED, AppProfileCategory.DEVELOPER_RUNTIME),
            ("com.apple.terminal", "Terminal", ComponentOwnership.SYSTEM_MANAGED, AppProfileCategory.SYSTEM_CORE),
            ("com.apple.safari", "Safari", ComponentOwnership.SYSTEM_MANAGED, AppProfileCategory.SYSTEM_CORE),
        ]

        summaries: List[Dict[str, Any]] = []

        for app_id, name, ownership, cat in mock_apps:
            profile = ApplicationProfile(
                app_id=app_id,
                display_name=name,
                app_type=ApplicationType.USER_DESKTOP_APP if ownership == ComponentOwnership.USER_MANAGED else ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path=f"/Applications/{name}.app",
                executable_path=f"/Applications/{name}.app/Contents/MacOS/{name}",
                ownership=ownership,
                managed_by="system",
                category=cat,
            )
            engine.save_profile(profile)
            profile_urn = f"urn:system_mind:app:default:{app_id}"

            entries = ApplicationPermissionRecorder.generate_mock_permissions(
                profile_urn=profile_urn,
                app_id=app_id,
                category=cat.value,
            )
            ApplicationPermissionRecorder.save_permission_entries(entries, conn)
            summary = ApplicationPermissionRecorder.get_application_permission_summary(profile_urn, conn)
            if summary:
                summaries.append(summary.to_dict())

        if args.json:
            print(json.dumps(summaries, indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Mock Application Permissions & Entitlements")
            print("=" * 80)
            for s in summaries:
                print(f"App: {s['display_name']} ({s['app_id']})")
                print(f"  Ownership:                 {s['ownership']}")
                print(f"  Category:                  {s['app_category']}")
                print(f"  Total Entries:             {s['total_entries_count']}")
                print(f"  Entitlements:              {s['entitlements_count']}")
                print(f"  Privacy Descriptions:      {s['privacy_descriptions_count']}")
                print(f"  Sandboxed:                 {s['is_sandboxed']}")
                print(f"  Hardened Runtime Excs:     {s['hardened_runtime_exceptions_count']}")
                print(f"  High-Risk Capabilities:    {s['high_risk_entries_count']}")
                print(f"  Composite Risk Score:      {s['composite_permission_risk_score']}/100.0")
                print(f"  Scan != Safe (SC-03):      {s['scan_proves_safe']}")
                print("-" * 80)
        return 0

    if args.scan:
        target_path = Path(args.scan)
        try:
            valid_path = validate_privacy_boundary(target_path)
        except ValueError as exc:
            print(f"[!] Error: {exc}", file=sys.stderr)
            return 1

        profile_urn = f"urn:app:scan:{valid_path.name}"
        app_id = valid_path.stem

        # Extract declared code signing entitlements using SigningEvidenceExtractor
        extractor = SigningEvidenceExtractor()
        entitlements = extractor.extract_entitlements(valid_path)

        entries = ApplicationPermissionRecorder.record_application_capabilities(
            profile_urn=profile_urn,
            app_id=app_id,
            bundle_path=valid_path,
            declared_entitlements=entitlements,
        )

        output_data = [e.to_dict() for e in entries]
        if args.json:
            print(json.dumps(output_data, indent=2))
        else:
            print(f"Scanned: {valid_path} ({len(entries)} entries found)")
            for e in entries:
                print(f"  [{e.permission_type.value}] {e.display_name} ({e.identifier})")
                print(f"    Category: {e.category.value} | Weight: {e.risk_weight} | Status: {e.authorization_status.value}")
                if e.declared_description:
                    print(f"    Description: \"{e.declared_description}\"")
        return 0

    if args.app:
        conn = get_database_connection(args.db_path)
        entries = ApplicationPermissionRecorder.get_application_permissions(args.app, conn)
        if args.json:
            print(json.dumps([e.to_dict() for e in entries], indent=2))
        else:
            print(f"Permission Entries for {args.app}: ({len(entries)} entries)")
            for e in entries:
                print(f"  - [{e.permission_type.value}] {e.display_name} ({e.identifier})")
                print(f"    Category: {e.category.value} | Weight: {e.risk_weight} | HR Exception: {e.is_hardened_runtime_exception}")
                if e.declared_description:
                    print(f"    Description: \"{e.declared_description}\"")
        return 0

    if args.summary:
        conn = get_database_connection(args.db_path)
        summary = ApplicationPermissionRecorder.get_application_permission_summary(args.summary, conn)
        if summary:
            if args.json:
                print(json.dumps(summary.to_dict(), indent=2))
            else:
                s = summary.to_dict()
                print(f"Permission Summary for {s['display_name']} ({s['profile_urn']}):")
                print(f"  Total Entries:          {s['total_entries_count']}")
                print(f"  Entitlements Count:     {s['entitlements_count']}")
                print(f"  Privacy Descriptions:   {s['privacy_descriptions_count']}")
                print(f"  Sandboxed:              {s['is_sandboxed']}")
                print(f"  Hardened Runtime Excs:  {s['hardened_runtime_exceptions_count']}")
                print(f"  High-Risk Count:        {s['high_risk_entries_count']}")
                print(f"  Composite Risk Score:   {s['composite_permission_risk_score']}/100.0")
        else:
            print(f"No summary found for {args.summary}", file=sys.stderr)
            return 1
        return 0

    if args.list_all:
        conn = get_database_connection(args.db_path)
        summaries = ApplicationPermissionRecorder.list_all_summaries(conn)
        if args.json:
            print(json.dumps([s.to_dict() for s in summaries], indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Recorded Application Permission Summaries")
            print("=" * 80)
            for s in summaries:
                sd = s.to_dict()
                print(f"{sd['display_name']:<28} | Score: {sd['composite_permission_risk_score']:>4.1f}/100 | Entries: {sd['total_entries_count']:>2} | Sandbox: {str(sd['is_sandboxed']):<5}")
        return 0

    if args.check_protection:
        conn = get_database_connection(args.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT ownership FROM application_profiles WHERE profile_urn = ?", (args.check_protection,))
        row = cursor.fetchone()
        ownership = row["ownership"] if row else "USER_MANAGED"
        result = ApplicationPermissionRecorder.evaluate_permission_protection(args.check_protection, ownership)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Permission Sovereignty Evaluation (SC-02) for {args.check_protection}:")
            print(f"  Ownership:                          {result['ownership']}")
            print(f"  User-Managed Protected:             {result['is_user_managed_protected']}")
            print(f"  Autonomous Mutation Allowed:        {result['is_autonomous_mutation_allowed']}")
            print(f"  Protection Reason:                  {result['protection_reason']}")
            print(f"  Scan != Safe (SC-03):               {result['scan_proves_safe']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
