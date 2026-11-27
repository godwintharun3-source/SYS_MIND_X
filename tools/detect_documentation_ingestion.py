#!/usr/bin/env python3
"""Developer CLI to audit and exercise Day 112 documentation ingestion with provenance & versions."""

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
from system_mind.knowledge.ingestion import (  # noqa: E402
    DocumentationIngestor,
    DocumentationSourceMetadata,
    DocumentPlatformScope,
)
from system_mind.knowledge.trust_policy import (  # noqa: E402
    KnowledgeContentFormat,
    KnowledgeSourceKind,
    KnowledgeTrustLevel,
    SourceVerificationMethod,
)
from system_mind.packaging.documentation_ingestion import (  # noqa: E402
    DocumentationIngestionValidator,
)


def _run_mock_ingestion() -> dict[str, object]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    DatabaseMigrator(DatabaseConfig(db_path=":memory:")).apply_all(conn=conn)
    try:
        ingestor = DocumentationIngestor(conn)
        meta_v1 = DocumentationSourceMetadata(
            source_id="apple:launchd-plist",
            source_uri="https://developer.apple.com/library/archive/documentation/MacOSX/launchd",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.HTML_SANITIZED,
            publisher_name="Apple Inc.",
            publisher_domain="developer.apple.com",
            product_name="launchd",
            product_version="15.1",
            doc_version="1.0",
            platform_scope=DocumentPlatformScope.MACOS,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
        )
        r1 = ingestor.ingest_text(
            meta_v1,
            "<html><head><script>alert(1)</script></head><body><h1>launchd.plist</h1><p>Read-only daemon schema.</p></body></html>",
            title="launchd.plist Reference",
        )
        r_dup = ingestor.ingest_text(
            meta_v1,
            "<html><head><script>alert(1)</script></head><body><h1>launchd.plist</h1><p>Read-only daemon schema.</p></body></html>",
            title="launchd.plist Reference",
        )
        meta_v2 = DocumentationSourceMetadata(
            source_id="apple:launchd-plist",
            source_uri="https://developer.apple.com/library/archive/documentation/MacOSX/launchd",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.HTML_SANITIZED,
            publisher_name="Apple Inc.",
            publisher_domain="developer.apple.com",
            product_name="launchd",
            product_version="15.2",
            doc_version="2.0",
            platform_scope=DocumentPlatformScope.MACOS,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
        )
        r2 = ingestor.ingest_text(
            meta_v2,
            "<h1>launchd.plist</h1><p>Updated macOS 15.2 agent schema.</p>",
            title="launchd.plist Reference",
        )
        versions = ingestor.get_version_history("apple:launchd-plist")
        return {
            "initial_status": r1.status.value,
            "duplicate_status": r_dup.status.value,
            "upgrade_status": r2.status.value,
            "version_history_count": len(versions),
            "catalog_count": len(ingestor.get_catalog_view()),
            "scan_proves_safe": False,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit Day 112 documentation ingestion with source and version metadata."
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 112 packaging & charter invariant audit.")
    parser.add_argument("--mock", action="store_true", help="Run mock HTML/dedup/version-upgrade ingestion pipeline.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args(argv)

    payload: dict[str, object] = {"scan_proves_safe": False}
    exit_code = 0

    if args.audit or not args.mock:
        audit_res = DocumentationIngestionValidator.audit()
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
        payload["mock"] = _run_mock_ingestion()

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if "audit" in payload:
            info = payload["audit"]
            print("=" * 72)
            print("SYSTEM MIND X — Day 112 Documentation Ingestion Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if info['valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Module Present      : {'PASSED' if info['module_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Migration 0039      : {'PASSED' if info['migration_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Design Note Present : {'PASSED' if info['design_note_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"CLI Tool Present    : {'PASSED' if info['tool_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Tests Present       : {'PASSED' if info['tests_present'] else 'FAILED'}")  # type: ignore[index]
            print(f"Python AST Safety   : {'PASSED' if info['ast_safety_valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Charter Invariants  : {'PASSED' if info['charter_invariants_valid'] else 'FAILED'}")  # type: ignore[index]
            print(f"Scan Proves Safe    : {info['scan_proves_safe']} (SC-03 Mandatory False)")  # type: ignore[index]
            print("=" * 72)
            for issue in info["issues"]:  # type: ignore[index]
                print(f"[!] {issue}")
        if "mock" in payload:
            m = payload["mock"]
            print(
                f"[+] Mock Ingestion: initial={m['initial_status']}, "  # type: ignore[index]
                f"dup={m['duplicate_status']}, upgrade={m['upgrade_status']}, "  # type: ignore[index]
                f"versions={m['version_history_count']}, scan_proves_safe={m['scan_proves_safe']}"  # type: ignore[index]
            )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
