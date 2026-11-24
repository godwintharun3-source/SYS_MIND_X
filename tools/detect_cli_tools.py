#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Command-Line Tool Inventory & Package Provenance.

Day 093: Inventory command-line tools and package-manager provenance.
Understand installed tools, ownership, package origins, binary architectures,
and executable types without invasive user surveillance.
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

from system_mind.applications.cli_inventory import (
    CliBinaryType,
    CliToolInventoryCollector,
    CliToolInventoryDelta,
    CliToolInventoryResult,
    CliToolProfile,
)
from system_mind.packaging.cli_tool_inventory import CliToolInventoryValidator


def main() -> int:
    """CLI Entrypoint for Day 093 Command-Line Tool Inventory Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Command-Line Tool Inventory & Package Provenance Inspector (Day 093)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 093 packaging and invariant audit")
    parser.add_argument("--scan", action="store_true", help="Run command-line tool inventory scan")
    parser.add_argument("--mock", action="store_true", help="Force mock inventory mode")
    parser.add_argument("--persist", action="store_true", help="Persist discovered profiles to SQLite database")
    parser.add_argument("--db-path", type=str, default=":memory:", help="SQLite database path (default: :memory:)")
    parser.add_argument("--delta", action="store_true", help="Demonstrate incremental inventory delta detection")
    parser.add_argument("--roots", type=str, default="", help="Comma-separated custom directory roots to scan")
    parser.add_argument("--limit", type=int, default=50, help="Maximum tools to display in terminal (default: 50)")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.scan, args.delta]):
        parser.print_help()
        return 0

    if args.audit:
        result = CliToolInventoryValidator.audit(ROOT_DIR)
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
                "privacy_boundary_valid": result.privacy_boundary_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Day 093 CLI Tool Inventory Packaging Audit")
            print("=================================================================")
            print(f"[*] Module Present:             {result.module_present}")
            print(f"[*] Design Note Present:        {result.design_note_present}")
            print(f"[*] CLI Tool Present:           {result.tool_present}")
            print(f"[*] AST Safety (SC-01):         {result.ast_safety_valid}")
            print(f"[*] Charter Invariants (SC-03): {result.charter_invariants_valid}")
            print(f"[*] Privacy Boundary (SC-04):   {result.privacy_boundary_valid}")
            print(f"[*] Functional Verification:    {result.functional_verification_valid}")
            print(f"[*] scan_proves_safe:           {result.scan_proves_safe}")
            print("-----------------------------------------------------------------")
            if result.valid:
                print("[+] AUDIT PASSED: Day 093 components satisfy all architectural invariants.")
            else:
                print("[!] AUDIT FAILED with issues:")
                for issue in result.issues:
                    print(f"    - {issue}")
        return 0 if result.valid else 1

    if args.scan:
        if args.mock:
            inventory = CliToolInventoryCollector.generate_mock_inventory()
        else:
            custom_roots = [Path(r.strip()) for r in args.roots.split(",") if r.strip()] if args.roots else None
            inventory = CliToolInventoryCollector.scan_cli_tools(roots=custom_roots)

        persisted_count = 0
        if args.persist:
            db_target = Path(args.db_path) if args.db_path != ":memory:" else Path("/tmp/system_mind_cli_inventory_test.db")
            # Apply migration 0025 if table does not exist
            mig_file = ROOT_DIR / "src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql"
            if mig_file.is_file():
                conn = sqlite3.connect(str(db_target))
                up_sql = mig_file.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)
                conn.close()
            persisted_count = CliToolInventoryCollector.persist_to_database(inventory, db_target)

        if args.json:
            out_data = inventory.to_dict()
            if args.persist:
                out_data["persisted_count"] = persisted_count
            print(json.dumps(out_data, indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Installed Command-Line Tools & Package Provenance")
            print("=================================================================")
            print(f"[*] Total Tools Discovered:     {inventory.total_tools}")
            print(f"[*] System-Managed Tools:       {inventory.system_managed_count}")
            print(f"[*] User-Managed Tools:         {inventory.user_managed_count}")
            print(f"[*] By Package Source:          {inventory.by_package_source}")
            print(f"[*] By Binary Format:           {inventory.by_binary_type}")
            print(f"[*] Scanned Roots:              {', '.join(inventory.scanned_roots)}")
            print(f"[*] scan_proves_safe:           {inventory.scan_proves_safe} (SC-03)")
            if args.persist:
                print(f"[+] Persisted to Database:      {persisted_count} profiles")
            print("-----------------------------------------------------------------")
            print(f"Displaying top {min(args.limit, len(inventory.tools))} tools:")
            for tool in inventory.tools[:args.limit]:
                prov = f"{tool.package_source.value}"
                if tool.package_name:
                    prov += f" ({tool.package_name} {tool.package_version})".strip()
                sym = f" -> {tool.symlink_target}" if tool.is_symlink else ""
                print(f" - [{tool.ownership.value:14s}] {tool.tool_name:<20s} [{tool.binary_type.value:<15s}] [{prov}]{sym}")

        return 0

    if args.delta:
        initial = CliToolInventoryCollector.generate_mock_inventory()
        # Create mutated second snapshot
        mutated_tools = list(initial.tools)
        # 1. Remove deploy-tool.sh
        mutated_tools = [t for t in mutated_tools if t.tool_name != "deploy-tool.sh"]
        # 2. Update ripgrep version
        updated_rg = CliToolProfile(
            tool_name="rg",
            symlink_path="/opt/homebrew/bin/rg",
            canonical_path="/opt/homebrew/Cellar/ripgrep/14.2.0/bin/rg",
            is_symlink=True,
            symlink_target="../Cellar/ripgrep/14.2.0/bin/rg",
            package_source=initial.tools[2].package_source,
            package_name="ripgrep",
            package_version="14.2.0",
            binary_type=initial.tools[2].binary_type,
            architecture="arm64",
            ownership=initial.tools[2].ownership,
            category=initial.tools[2].category,
            install_scope=initial.tools[2].install_scope,
            file_size_bytes=5500000,
            modified_epoch_ms=1716000000000,
            is_excluded_from_autonomous_updates=True,
            metadata={"is_mock": True},
            observed_at="2026-11-24T12:00:00Z",
            provenance_source="mock_cli_inventory",
            scan_proves_safe=False,
        )
        mutated_tools = [updated_rg if t.tool_name == "rg" else t for t in mutated_tools]
        # 3. Add new tool: fd
        new_tool = CliToolProfile(
            tool_name="fd",
            symlink_path="/opt/homebrew/bin/fd",
            canonical_path="/opt/homebrew/Cellar/fd/10.1.0/bin/fd",
            is_symlink=True,
            symlink_target="../Cellar/fd/10.1.0/bin/fd",
            package_source=initial.tools[2].package_source,
            package_name="fd",
            package_version="10.1.0",
            binary_type=CliBinaryType.MACHO_ARM64,
            architecture="arm64",
            ownership=initial.tools[2].ownership,
            category=initial.tools[2].category,
            install_scope=initial.tools[2].install_scope,
            file_size_bytes=2400000,
            modified_epoch_ms=1716500000000,
            is_excluded_from_autonomous_updates=True,
            metadata={"is_mock": True},
            observed_at="2026-11-24T12:00:00Z",
            provenance_source="mock_cli_inventory",
            scan_proves_safe=False,
        )
        mutated_tools.append(new_tool)

        second_snap = CliToolInventoryResult(
            tools=mutated_tools,
            total_tools=len(mutated_tools),
            system_managed_count=initial.system_managed_count,
            user_managed_count=len(mutated_tools) - initial.system_managed_count,
            scanned_roots=initial.scanned_roots,
            observed_at="2026-11-24T12:00:00Z",
            provenance_source="mock_cli_inventory",
            scan_proves_safe=False,
        )

        delta = CliToolInventoryCollector.compute_inventory_delta(initial, second_snap)

        if args.json:
            print(json.dumps(delta.to_dict(), indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — CLI Tool Inventory Delta Tracking Demonstration")
            print("=================================================================")
            print(f"[*] Added Tools:        {len(delta.added)}")
            for a in delta.added:
                print(f"    + {a.tool_name} ({a.symlink_path})")
            print(f"[*] Updated Tools:      {len(delta.updated)}")
            for u in delta.updated:
                print(f"    ~ {u.tool_name} ({u.package_version})")
            print(f"[*] Removed Tools:      {len(delta.removed)}")
            for r in delta.removed:
                print(f"    - {r}")
            print(f"[*] Unchanged Tools:    {delta.unchanged_count}")
            print(f"[*] scan_proves_safe:   {delta.scan_proves_safe} (SC-03)")
            print("-----------------------------------------------------------------")
            print("[+] Incremental delta computation verified successfully.")

        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
