#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Bundle & Support Directory Inspector.

Day 096: Map application bundles to installed files and support directories.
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

from system_mind.applications.directory_mapper import (
    ApplicationDirectoryEntry,
    ApplicationDirectoryMapper,
    ApplicationFootprintSummary,
    DirectoryCategory,
    estimate_directory_footprint,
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
from system_mind.packaging.directory_mapping import DirectoryMappingValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 096 Application Directory Mapping Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Bundle & Support Directory Inspector (Day 096)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 096 packaging and invariant audit")
    parser.add_argument("--map", type=str, metavar="APP_ID", help="Map installed directories for an application identifier")
    parser.add_argument("--path", type=str, metavar="BUNDLE_PATH", help="Map support directories for a specific bundle or executable path")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application footprint report")
    parser.add_argument("--summary", type=str, metavar="APP_ID", help="Retrieve stored footprint summary from database")
    parser.add_argument("--list-mapped", type=str, metavar="APP_ID", help="List stored directory mappings from database")
    parser.add_argument("--check-isolation", type=str, metavar="APP_ID", help="Evaluate ownership isolation and maintenance permissions (SC-02)")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.map, args.path, args.mock, args.summary, args.list_mapped, args.check_isolation]):
        parser.print_help()
        return 0

    if args.audit:
        result = DirectoryMappingValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 096 Directory Mapping Packaging & Invariants Audit")
            print("=" * 70)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0027 Present:         {result.migration_present}")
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
            print("=" * 70)
        return 0 if result.valid else 1

    if args.mock:
        mapper = ApplicationDirectoryMapper()
        entries, summary = mapper.generate_mock_footprint(
            app_id="com.google.Chrome",
            display_name="Google Chrome",
            is_sandboxed=False,
        )
        if args.json:
            print(json.dumps({
                "summary": summary.to_dict(),
                "entries": [e.to_dict() for e in entries],
            }, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Mock Application Footprint Report")
            print("=" * 75)
            print(f"Profile URN:                {summary.profile_urn}")
            print(f"App Identifier:             {summary.app_id}")
            print(f"Total Directories Mapped:   {summary.total_directories_mapped}")
            print(f"Existing Directories Count: {summary.existing_directories_count}")
            print(f"Total Disk Footprint:       {summary.total_estimated_size_bytes:,} bytes ({summary.total_estimated_size_bytes / (1024*1024):.2f} MB)")
            print(f"Total Files Indexed:        {summary.total_file_count:,}")
            print(f"Scan != Safe (SC-03):       {summary.scan_proves_safe}")
            print("-" * 75)
            print(f"{'Category':<22} {'Scope':<8} {'Exists':<8} {'Size (KB)':<12} {'Path'}")
            print("-" * 75)
            for e in entries:
                scope = "User" if e.is_user_level else "System"
                size_kb = f"{e.estimated_size_bytes / 1024:.1f}"
                exists_str = "YES" if e.path_exists else "NO"
                print(f"{e.directory_type.value:<22} {scope:<8} {exists_str:<8} {size_kb:<12} {e.path}")
            print("=" * 75)
        return 0

    conn = get_database_connection(args.db_path)
    engine = ApplicationProfileEngine(conn=conn)
    mapper = ApplicationDirectoryMapper(conn=conn)

    if args.path:
        bundle_p = Path(args.path)
        if not bundle_p.exists():
            print(f"Error: Path '{bundle_p}' does not exist on host.", file=sys.stderr)
            return 1

        app_name = bundle_p.stem
        # Synthesize ephemeral profile for discovery
        profile = ApplicationProfile(
            app_id=f"local.{app_name.lower()}",
            display_name=app_name,
            bundle_id=f"local.{app_name.lower()}",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path=str(bundle_p),
            executable_path=str(bundle_p / "Contents/MacOS" / app_name),
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user",
        )
        entries = mapper.map_application(profile, calculate_sizes=True)
        if args.json:
            print(json.dumps([e.to_dict() for e in entries], indent=2))
        else:
            print(f"Mapped {len(entries)} locations for '{bundle_p}':")
            for e in entries:
                exists_str = "EXISTS" if e.path_exists else "ABSENT"
                print(f"  [{e.directory_type.value:<18}] ({exists_str}) {e.path} ({e.estimated_size_bytes} bytes)")
        return 0

    if args.map:
        profile = engine.get_profile(args.map)
        if not profile:
            print(f"Error: Application profile '{args.map}' not found in database.", file=sys.stderr)
            return 1

        entries = engine.map_and_save_directories(profile, calculate_sizes=True)
        summary = engine.get_footprint_summary(app_id=args.map)
        if args.json:
            print(json.dumps({
                "summary": summary.to_dict() if summary else None,
                "mappings": [e.to_dict() for e in entries],
            }, indent=2))
        else:
            print(f"Successfully mapped and persisted {len(entries)} directories for '{args.map}'.")
            if summary:
                print(f"Footprint: {summary.total_estimated_size_bytes:,} bytes across {summary.total_file_count} files in {summary.existing_directories_count} existing directories.")
        return 0

    if args.summary:
        summary = mapper.get_footprint_summary(app_id=args.summary)
        if not summary:
            print(f"No footprint summary found for app '{args.summary}'.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(summary.to_dict(), indent=2))
        else:
            print(f"Footprint Summary for '{args.summary}':")
            print(f"  Total Mapped:    {summary.total_directories_mapped}")
            print(f"  Existing Count:  {summary.existing_directories_count}")
            print(f"  Total Size:      {summary.total_estimated_size_bytes:,} bytes ({summary.total_estimated_size_bytes / (1024*1024):.2f} MB)")
            print(f"  Total Files:     {summary.total_file_count:,}")
            print(f"  Last Mapped At:  {summary.last_mapped_at}")
        return 0

    if args.list_mapped:
        mappings = mapper.get_directory_mappings(app_id=args.list_mapped)
        if not mappings:
            print(f"No directory mappings found for app '{args.list_mapped}'.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([m.to_dict() for m in mappings], indent=2))
        else:
            print(f"Mapped Directories for '{args.list_mapped}':")
            for m in mappings:
                status = "EXISTS" if m.path_exists else "ABSENT"
                print(f"  [{m.directory_type.value:<20}] ({status}) {m.path} ({m.file_count} files, {m.estimated_size_bytes} bytes)")
        return 0

    if args.check_isolation:
        profile = engine.get_profile(args.check_isolation)
        if not profile:
            # Fallback to dummy profile if not present in db
            if not args.json:
                print(f"Note: Profile '{args.check_isolation}' not in DB. Evaluating as USER_MANAGED fallback.")
            profile = ApplicationProfile(
                app_id=args.check_isolation,
                display_name=args.check_isolation,
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path=f"/Applications/{args.check_isolation}.app",
                executable_path=f"/Applications/{args.check_isolation}.app/Contents/MacOS/{args.check_isolation}",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
            )
        verdict = mapper.evaluate_ownership_isolation(profile)
        if args.json:
            print(json.dumps(verdict, indent=2))
        else:
            print(f"Component Ownership Isolation Evaluation for '{profile.app_id}':")
            print(f"  Ownership Tier:                   {verdict['ownership']}")
            print(f"  Autonomous Maintenance Allowed:   {verdict['is_autonomous_maintenance_allowed']}")
            print(f"  Autonomous Deletion Allowed:      {verdict['is_autonomous_deletion_allowed']}")
            print(f"  Rationale:                        {verdict['reason']}")
            print(f"  Scan != Safe (SC-03):             {verdict['scan_proves_safe']}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
