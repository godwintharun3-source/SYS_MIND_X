#!/usr/bin/env python3
"""Developer CLI to audit and exercise Day 115 software and developer documentation registry."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from system_mind.database.connection import DatabaseConfig  # noqa: E402
from system_mind.database.migrator import DatabaseMigrator  # noqa: E402
from system_mind.knowledge.ingestion import DocumentationIngestor  # noqa: E402
from system_mind.knowledge.software_developer_registry import (  # noqa: E402
    SoftwareDeveloperDocRegistry,
    SoftwareDeveloperRegistryStore,
)
from system_mind.packaging.software_developer_registry import (  # noqa: E402
    SoftwareDeveloperRegistryValidator,
)


def _run_mock_registry_sync() -> dict[str, object]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    DatabaseMigrator(DatabaseConfig(db_path=":memory:")).apply_all(conn=conn)
    try:
        reg = SoftwareDeveloperDocRegistry.create_default(allow_extended_dev_domains=True)
        ingestor = DocumentationIngestor(conn, policy_config=reg.policy_config)
        store = SoftwareDeveloperRegistryStore(conn)
        summary = reg.sync_all(ingestor, store=store)
        view_rows = store.list_registry_view()
        return {
            "registered_count": len(reg.list_sources()),
            "ingested_count": summary.ingested_count,
            "quarantined_count": summary.quarantined_count,
            "rejected_count": summary.rejected_count,
            "view_rows": len(view_rows),
            "can_install_or_modify_packages": summary.can_install_or_modify_packages,
            "can_execute_samples": summary.can_execute_samples,
            "scan_proves_safe": False,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit Day 115 software and developer documentation source registry."
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 115 packaging & charter invariant audit.")
    parser.add_argument("--mock", action="store_true", help="Run MOCK_ONLY software/developer registry sync pipeline.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    payload: dict[str, object] = {"scan_proves_safe": False}
    exit_code = 0

    if args.audit or not args.mock:
        audit_res = SoftwareDeveloperRegistryValidator.audit()
        payload["audit"] = {
            "valid": audit_res.valid,
            "issues": list(audit_res.issues),
            "module_present": audit_res.module_present,
            "migration_present": audit_res.migration_present,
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
        payload["mock"] = _run_mock_registry_sync()

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if "audit" in payload:
            info = payload["audit"]
            print("=" * 72)
            print("SYSTEM MIND X — Day 115 Software & Developer Doc Registry Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if info['valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Module Present      : {'PASSED' if info['module_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Migration 0042      : {'PASSED' if info['migration_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Design Note Present : {'PASSED' if info['design_note_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"CLI Tool Present    : {'PASSED' if info['tool_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Tests Present       : {'PASSED' if info['tests_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Python AST Safety   : {'PASSED' if info['ast_safety_valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Charter Invariants  : {'PASSED' if info['charter_invariants_valid'] else 'FAILED'}")  # type: ignore[index]
            print("Scan Proves Safe    : False (SC-03 Mandatory False)")
            print("=" * 72)
        if "mock" in payload:
            m = payload["mock"]
            print(
                f"[+] Mock SW/Dev Registry: registered={m['registered_count']}, "  # type: ignore[index]
                f"ingested={m['ingested_count']}, view_rows={m['view_rows']}, "  # type: ignore[index]
                f"pkg_mutate={m['can_install_or_modify_packages']}, "  # type: ignore[index]
                f"scan_proves_safe={m['scan_proves_safe']}"  # type: ignore[index]
            )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
