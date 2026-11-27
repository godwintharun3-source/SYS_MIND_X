#!/usr/bin/env python3
"""SYSTEM MIND X — Application Profile Detail API CLI (Day 105).

Provides inspection, 360-degree profile composition, inventory metrics,
relational view querying, deterministic mock generation, and packaging audit.

Charter Constraints:
- SC-01: Zero Ambient Shell Authority (pure Python, parameterized SQLite).
- SC-02: Component Ownership Sovereignty Protection (USER_MANAGED apps protected).
- SC-03: Universal 'Scan != Safe' Invariant (scan_proves_safe is unconditionally False).
- SC-04: Non-Surveillance Privacy Boundary (no access to personal directories).
- INV-API-04: Non-Disruptive Operational Guarantee (strictly read-only, non-blocking).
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

from system_mind.applications.models import ComponentOwnership
from system_mind.applications.profile_api import (
    ApplicationProfileDetailApi,
    ApplicationProfileQueryRequest,
    ApplicationProfileSummary,
    ApplicationInventoryMetrics,
    ApplicationProfileDetail,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_profile_api import ApplicationProfileApiValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Connect to SQLite database and ensure migrations up to 0036 are applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 105 Application Profile Detail API Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Profile Detail API Inspector (Day 105)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 105 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate and seed deterministic mock application profiles")
    parser.add_argument(
        "--get",
        nargs="?",
        const="urn:system_mind:app:default:com.microsoft.VSCode",
        default=None,
        metavar="ID_OR_URN",
        help="Get 360-degree application profile detail (defaults to VS Code)",
    )
    parser.add_argument("--list", action="store_true", help="List application profiles from inventory overview view")
    parser.add_argument("--summary", action="store_true", help="Display global application inventory metrics")
    parser.add_argument(
        "--filter-ownership",
        type=str,
        choices=["SYSTEM_MANAGED", "VENDOR_MANAGED", "USER_MANAGED"],
        default=None,
        help="Filter application profiles by component ownership tier",
    )
    parser.add_argument(
        "--search",
        type=str,
        default=None,
        metavar="PATTERN",
        help="Search filter matching app_name, bundle_id, or install_path",
    )
    parser.add_argument("--limit", type=int, default=50, help="Maximum number of profile records to return")
    parser.add_argument("--offset", type=int, default=0, help="Offset for pagination")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.get is not None, args.list, args.summary]):
        parser.print_help()
        return 0

    conn = get_database_connection(args.db_path)
    api = ApplicationProfileDetailApi(conn=conn)

    # 1. Audit mode
    if args.audit:
        validator = ApplicationProfileApiValidator(project_root=ROOT_DIR)
        res = validator.validate()
        if args.json:
            print(json.dumps(res.to_dict(), indent=2))
        else:
            print("=" * 72)
            print("SYSTEM MIND X — Day 105 Application Profile Detail API Audit")
            print("=" * 72)
            print(f"Audit Status       : {'PASSED' if res.passed else 'FAILED'}")
            print(f"Migration 0036     : {'PASSED' if res.migration_0036_valid else 'FAILED'}")
            print(f"Profile API Module : {'PASSED' if res.profile_api_module_valid else 'FAILED'}")
            print(f"360 Composition    : {'PASSED' if res.composition_models_valid else 'FAILED'}")
            print(f"Wire Routes        : {'PASSED' if res.wire_routes_valid else 'FAILED'}")
            print(f"Scan != Safe (SC03): {'PASSED' if res.scan_not_safe_enforced else 'FAILED'}")
            print(f"Sovereignty (SC-02): {'PASSED' if res.ownership_sovereignty_enforced else 'FAILED'}")
            print(f"Privacy (SC-04)    : {'PASSED' if res.non_surveillance_boundary_enforced else 'FAILED'}")
            print(f"Non-Blocking       : {'PASSED' if res.non_disruptive_guarantee_enforced else 'FAILED'}")
            print(f"Packaging Validator: {'PASSED' if res.packaging_validator_valid else 'FAILED'}")
            print(f"CLI Tool Present   : {'PASSED' if res.cli_tool_valid else 'FAILED'}")
            if res.errors:
                print("\nAudit Failures:")
                for err in res.errors:
                    print(f"  - [FAIL] {err}")
            print("=" * 72)
        return 0 if res.passed else 1

    # 2. Mock generation mode
    if args.mock:
        seeded = api.generate_mock_profiles()
        for p in seeded:
            api.engine.save_profile(p)
        metrics = api.get_inventory_metrics()
        if args.json:
            print(json.dumps({
                "status": "seeded",
                "seeded_count": len(seeded),
                "profiles": [p.app_id for p in seeded],
                "metrics": metrics.to_dict(),
            }, indent=2))
        else:
            print(f"[SUCCESS] Seeded {len(seeded)} deterministic mock application profiles.")
            print(f"  - App IDs: {', '.join(p.app_id for p in seeded)}")
            print(f"  - Total Profiles in DB: {metrics.total_profiles}")
            print(f"  - USER_MANAGED Protected: {metrics.user_managed_count}")
        return 0

    # 3. Seed mock profiles if querying in-memory or empty database
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) AS c FROM application_profiles")
    if cur.fetchone()["c"] == 0:
        seeded = api.generate_mock_profiles()
        for p in seeded:
            api.engine.save_profile(p)

    # 4. Profile detail mode
    if args.get is not None:
        target = args.get
        detail = api.get_profile_detail(target)
        if detail is None:
            if args.json:
                print(json.dumps({"error": f"Application profile not found for identifier '{target}'"}, indent=2))
            else:
                print(f"[NOT FOUND] Application profile not found for: {target}", file=sys.stderr)
            return 1

        if args.json:
            print(api.export_profile_json(detail))
        else:
            print("=" * 72)
            print(f"Application Profile Detail: {detail.display_name} ({detail.app_id})")
            print("=" * 72)
            print(f"Profile URN        : {detail.profile_urn}")
            print(f"Bundle ID          : {detail.profile.bundle_id or 'N/A'}")
            print(f"Install Path       : {detail.profile.install_path}")
            print(f"Ownership Tier     : {detail.profile.ownership.value}")
            print(f"Ownership Protected: {detail.is_user_managed_protected} (SC-02)")
            print(f"Scan Proves Safe   : {detail.scan_proves_safe} (SC-03 Mandatory False)")
            print(f"Publisher          : {detail.profile.publisher_name or 'N/A'} (Team ID: {detail.profile.team_id or 'N/A'})")
            print(f"Signing Authority  : {detail.profile.signing_authority.value}")
            print(f"Active Version     : {detail.profile.version or 'N/A'}")
            print(f"Category           : {detail.profile.category.value if detail.profile.category else detail.profile.app_type.value}")
            print(f"Purpose Category   : {detail.purpose.purpose_category.value if detail.purpose else 'N/A'} (Confidence: {detail.purpose.confidence if detail.purpose else 0.0})")
            footprint_bytes = detail.footprint_summary.total_bytes if detail.footprint_summary else 0
            footprint_files = detail.footprint_summary.file_count if detail.footprint_summary else 0
            print(f"Disk Footprint     : {footprint_bytes} bytes ({footprint_files} files)")
            print(f"Running Processes  : {len(detail.associated_processes)} associated PIDs")
            print(f"Dependencies       : {len(detail.dependencies)} total dependencies")
            print(f"Permissions        : {len(detail.permissions)} granted permissions")
            print(f"User Tags          : {', '.join(t.tag_name for t in detail.user_tags) if detail.user_tags else 'None'}")
            print(f"Workflows          : {detail.workflow_summary.get('active_workflows', 0) if detail.workflow_summary else 0} active workflows")
            print(f"Baselines          : {1 if detail.behaviour_baseline else 0} baseline records")
            print(f"Deviations         : {len(detail.deviations)} recorded deviations")
            print("=" * 72)
        return 0

    # 5. List profiles mode
    if args.list:
        ownership_enum = ComponentOwnership(args.filter_ownership) if args.filter_ownership else None
        req = ApplicationProfileQueryRequest(
            ownership=ownership_enum,
            search=args.search,
            limit=args.limit,
            offset=args.offset,
        )
        resp = api.list_profiles(req)
        if args.json:
            print(json.dumps(resp.to_dict(), indent=2))
        else:
            print("=" * 80)
            print(f"Application Inventory Overview ({resp.total_count} matching, showing {len(resp.items)})")
            print("=" * 80)
            fmt = "{:<16} {:<24} {:<16} {:<8} {:<12}"
            print(fmt.format("APP ID", "NAME", "OWNERSHIP", "RUNNING", "PURPOSE"))
            print("-" * 80)
            for p in resp.items:
                print(fmt.format(
                    p.app_id[:15],
                    p.display_name[:23],
                    p.ownership[:15],
                    str(p.active_process_count),
                    (p.primary_purpose or "UNKNOWN")[:11],
                ))
            print("=" * 80)
        return 0

    # 6. Global summary metrics mode
    if args.summary:
        metrics = api.get_inventory_metrics()
        if args.json:
            print(json.dumps(metrics.to_dict(), indent=2))
        else:
            print("=" * 72)
            print("SYSTEM MIND X — Application Inventory Global Metrics")
            print("=" * 72)
            print(f"Total Applications : {metrics.total_profiles}")
            print(f"System Managed     : {metrics.system_managed_count}")
            print(f"Vendor Managed     : {metrics.vendor_managed_count}")
            print(f"User Managed       : {metrics.user_managed_count} (Protected from auto-update)")
            print(f"Signed Profiles    : {metrics.signed_count}")
            print(f"Notarized Profiles : {metrics.notarized_count}")
            print(f"Total Deviations   : {metrics.total_deviations}")
            print(f"Apps w/ Deviations : {metrics.apps_with_deviations}")
            print(f"Scan Proves Safe   : {metrics.scan_proves_safe} (SC-03 Mandatory False)")
            print("=" * 72)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
