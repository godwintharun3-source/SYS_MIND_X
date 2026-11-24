#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Dependency & Dynamic Library Inspector.

Day 098: Map applications to declared and observed dependencies.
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

from system_mind.applications.dependency_mapper import (
    ApplicationDependencyEntry,
    ApplicationDependencyMapper,
    ApplicationDependencySummary,
    DependencyCategory,
    DetectionNature,
    LinkageType,
    RawDependencyDeclaration,
    categorize_dependency_path,
    parse_macho_load_commands,
    validate_privacy_boundary,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.dependency_mapping import ApplicationDependencyValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 098 Application Dependency Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Dependency & Dynamic Library Inspector (Day 098)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 098 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application dependencies")
    parser.add_argument("--scan", type=str, metavar="BINARY_PATH", help="Scan Mach-O binary directly and parse declared dylibs & rpaths")
    parser.add_argument("--app", type=str, metavar="APP_ID", help="List stored dependencies for an application")
    parser.add_argument("--summary", type=str, metavar="APP_ID", help="Retrieve aggregated dependency summary for an application")
    parser.add_argument("--list-all", action="store_true", help="List dependency summaries for all mapped applications")
    parser.add_argument("--check-protection", type=str, metavar="DEP_PATH", help="Evaluate ABI and autonomous update protection for a shared library (SC-02)")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.scan, args.app, args.summary, args.list_all, args.check_protection]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationDependencyValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 098 Application Dependency Packaging & Invariants Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0029 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03/04): {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nIssues Identified:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 75)
        return 0 if result.valid else 1

    if args.mock:
        mapper = ApplicationDependencyMapper()
        entries, summaries = mapper.generate_mock_dependency_mappings()
        if args.json:
            print(json.dumps({
                "summaries": [s.to_dict() for s in summaries],
                "mappings": [e.to_dict() for e in entries],
            }, indent=2))
        else:
            print("=" * 90)
            print("SYSTEM MIND X — Mock Application Declared & Observed Dependencies")
            print("=" * 90)
            for s in summaries:
                print(f"Application:            {s.app_id}")
                print(f"Profile URN:            {s.profile_urn}")
                print(f"User Protected (SC-02): {s.is_user_managed_protected}")
                print(f"Total Dependencies:     {s.total_dependency_count} (System: {s.system_framework_count}, Bundled: {s.bundled_framework_count}, User Shared: {s.user_shared_library_count}, Packages: {s.package_dependency_count})")
                print(f"Declared vs Observed:   Declared: {s.declared_count} | Observed: {s.observed_count} | Missing: {s.missing_dependency_count}")
                print(f"Scan != Safe (SC-03):   {s.scan_proves_safe}")
                print("-" * 90)
            print(f"{'App ID':<20} {'Category':<22} {'Nature':<10} {'Linkage':<14} {'Name'}")
            print("-" * 90)
            for e in entries:
                cat = e.dependency_category.value
                nat = e.detection_nature.value
                link = e.linkage_type.value
                name = e.dependency_name[:28]
                print(f"{e.app_id:<20} {cat:<22} {nat:<10} {link:<14} {name}")
            print("=" * 90)
        return 0

    if args.scan:
        scan_path = args.scan
        try:
            validate_privacy_boundary(scan_path)
            declarations, rpaths = parse_macho_load_commands(scan_path)
            if args.json:
                print(json.dumps({
                    "dependencies": [
                        {
                            "path": d.raw_path,
                            "linkage": d.linkage_type.value,
                            "compatibility_version": d.compatibility_version,
                            "current_version": d.current_version,
                        }
                        for d in declarations
                    ],
                    "rpaths": rpaths,
                }, indent=2))
            else:
                print(f"Mach-O Binary Load Commands for: {scan_path}")
                print("=" * 80)
                print(f"Declared Dylibs: {len(declarations)}")
                for d in declarations:
                    cat, is_sys = categorize_dependency_path(d.raw_path)
                    sys_tag = " [SYSTEM]" if is_sys else ""
                    print(f"  [{d.linkage_type.value:<14}] ({cat.value:<20}) {d.raw_path}{sys_tag}")
                print(f"\nDeclared LC_RPATHs: {len(rpaths)}")
                for r in rpaths:
                    print(f"  [RPATH] {r}")
                print("=" * 80)
            return 0
        except Exception as exc:
            print(f"Scan failed: {exc}", file=sys.stderr)
            return 1

    conn = get_database_connection(args.db_path)
    mapper = ApplicationDependencyMapper(conn=conn)

    if args.summary:
        summary = mapper.get_dependency_summary(app_id=args.summary, conn=conn)
        if not summary:
            print(f"No dependency summary found for application '{args.summary}'.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(summary.to_dict(), indent=2))
        else:
            print(f"Application Dependency Footprint for '{args.summary}':")
            print(f"  Profile URN:              {summary.profile_urn}")
            print(f"  Total Dependencies:       {summary.total_dependency_count}")
            print(f"    - System Frameworks:    {summary.system_framework_count}")
            print(f"    - Bundled Frameworks:   {summary.bundled_framework_count}")
            print(f"    - User Shared Libs:     {summary.user_shared_library_count}")
            print(f"    - Package Dependencies: {summary.package_dependency_count}")
            print(f"  Declared in Mach-O:       {summary.declared_count}")
            print(f"  Dynamically Observed:     {summary.observed_count}")
            print(f"  Missing / Unresolved:     {summary.missing_dependency_count}")
            print(f"  User Protected (SC-02):   {summary.is_user_managed_protected}")
            print(f"  Last Mapped At:           {summary.last_mapped_at}")
            print(f"  Scan != Safe (SC-03):     {summary.scan_proves_safe}")
        return 0

    if args.list_all:
        summaries = mapper.list_dependency_summaries(conn=conn)
        if not summaries:
            print("No application dependency records found in database.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([s.to_dict() for s in summaries], indent=2))
        else:
            print("=" * 85)
            print("Application Dependency Summaries in Database")
            print("=" * 85)
            for s in summaries:
                print(f"{s.app_id:<30} Total: {s.total_dependency_count:<4} Sys: {s.system_framework_count:<3} Bundle: {s.bundled_framework_count:<3} UserLib: {s.user_shared_library_count:<3} Protected: {s.is_user_managed_protected}")
            print("=" * 85)
        return 0

    if args.app:
        mappings = mapper.get_dependency_mappings(app_id=args.app, conn=conn)
        if not mappings:
            print(f"No dependencies found for application '{args.app}'.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([m.to_dict() for m in mappings], indent=2))
        else:
            print(f"Dependencies for '{args.app}' ({len(mappings)} found):")
            for m in mappings:
                cat = m.dependency_category.value
                nat = m.detection_nature.value
                exists_str = "EXISTS" if m.path_exists else "MISSING"
                print(f"  [{cat:<20}] [{nat:<8}] [{exists_str:<7}] {m.dependency_name} -> {m.resolved_path}")
        return 0

    if args.check_protection:
        dep_path = args.check_protection
        verdict = mapper.evaluate_dependency_protection(dep_path, conn=conn)
        if args.json:
            print(json.dumps(verdict, indent=2))
        else:
            print(f"ABI & Update Protection Evaluation (SC-02) for: {dep_path}")
            print(f"  Category:                         {verdict['dependency_category']}")
            print(f"  Is User Managed Protected:        {verdict['is_user_managed_protected']}")
            print(f"  Autonomous Modification Allowed:  {verdict['is_autonomous_modification_allowed']}")
            print(f"  Dependent Applications Count:     {verdict['dependent_app_count']}")
            print(f"  Dependent User Applications:      {verdict['dependent_user_apps']}")
            print(f"  Rationale:                        {verdict['reason']}")
            print(f"  Scan != Safe (SC-03):             {verdict['scan_proves_safe']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
