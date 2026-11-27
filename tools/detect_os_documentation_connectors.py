#!/usr/bin/env python3
"""Developer CLI to audit and exercise Day 113 OS documentation connector interfaces."""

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
from system_mind.knowledge.os_connectors import (  # noqa: E402
    OSConnectorStore,
    OSDocumentationConnectorRegistry,
)
from system_mind.packaging.os_documentation_connectors import (  # noqa: E402
    OsDocumentationConnectorsValidator,
)


def _run_mock_connectors() -> dict[str, object]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    DatabaseMigrator(DatabaseConfig(db_path=":memory:")).apply_all(conn=conn)
    try:
        ingestor = DocumentationIngestor(conn)
        store = OSConnectorStore(conn)
        reg = OSDocumentationConnectorRegistry.create_default(mock_mode=True)
        probes = reg.probe_all(store=store)
        summaries = reg.sync_all(ingestor, store=store)
        return {
            "connectors": [p.connector_id for p in probes],
            "capability_statuses": {p.connector_id: p.status.value for p in probes},
            "total_ingested": sum(s.ingested_count for s in summaries),
            "catalog_view_rows": len(store.list_connector_status_view()),
            "scan_proves_safe": False,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit Day 113 OS documentation connector interfaces across the platform matrix."
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 113 packaging & charter invariant audit.")
    parser.add_argument("--mock", action="store_true", help="Run MOCK_ONLY OS documentation connector probe & sync.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    payload: dict[str, object] = {"scan_proves_safe": False}
    exit_code = 0

    if args.audit or not args.mock:
        audit_res = OsDocumentationConnectorsValidator.audit()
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
        payload["mock"] = _run_mock_connectors()

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if "audit" in payload:
            info = payload["audit"]
            print("=" * 72)
            print("SYSTEM MIND X — Day 113 OS Documentation Connectors Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if info['valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Module Present      : {'PASSED' if info['module_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Migration 0040      : {'PASSED' if info['migration_present'] else 'FAILED'}")  # type: ignore[index]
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
                f"[+] Mock OS Connectors: count={len(m['connectors'])}, "  # type: ignore[index,arg-type]
                f"total_ingested={m['total_ingested']}, "  # type: ignore[index]
                f"view_rows={m['catalog_view_rows']}, scan_proves_safe={m['scan_proves_safe']}"  # type: ignore[index]
            )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
