#!/usr/bin/env python3
"""SYSTEM MIND X — Application Inventory & Profile UI Inspector & Auditor (Day 106).

Audits presentation sandbox boundaries, UI component completeness, charter invariants
(SC-01..SC-04, INV-DEV-01), and verifies live loopback wire contract alignment
against the Day 105 Application Profile Detail API (?mock=1 isolated mode).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import socket
import sys
import threading
import time
import urllib.request
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.api.server import create_api_server
from system_mind.packaging.application_inventory_ui import ApplicationInventoryUiValidator


def run_ephemeral_mock_http_check() -> Dict[str, Any]:
    """Spin up an ephemeral loopback API server and verify UI endpoints under ?mock=1."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = create_api_server(host="127.0.0.1", port=port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.15)

    try:
        base = f"http://127.0.0.1:{port}/api/v1"
        results: Dict[str, Any] = {}

        with urllib.request.urlopen(f"{base}/applications/summary?mock=1", timeout=5) as res:
            summary_env = json.loads(res.read().decode("utf-8"))
            assert summary_env["status"] == "success"
            assert summary_env["mock_mode"] is True
            assert summary_env["data"]["scan_proves_safe"] is False
            results["summary_total_profiles"] = summary_env["data"]["total_profiles"]

        with urllib.request.urlopen(f"{base}/applications/profiles?mock=1&limit=10", timeout=5) as res:
            list_env = json.loads(res.read().decode("utf-8"))
            assert list_env["status"] == "success"
            assert list_env["mock_mode"] is True
            assert list_env["data"]["scan_proves_safe"] is False
            results["listed_profiles_count"] = len(list_env["data"]["items"])

        with urllib.request.urlopen(f"{base}/applications/profile?id=com.microsoft.VSCode&mock=1", timeout=5) as res:
            detail_env = json.loads(res.read().decode("utf-8"))
            assert detail_env["status"] == "success"
            assert detail_env["mock_mode"] is True
            d = detail_env["data"]
            assert d["scan_proves_safe"] is False
            assert d["is_autonomous_blocking_allowed"] is False
            assert d["is_user_managed_protected"] is True
            results["detail_app_id"] = d["app_id"]
            results["detail_facets_verified"] = {
                "dependencies": len(d["dependencies"]),
                "permissions": len(d["permissions"]),
                "directory_mappings": len(d["directory_mappings"]),
                "associated_processes": len(d["associated_processes"]),
                "resource_baselines": len(d["resource_baselines"]),
                "user_tags": len(d["user_tags"]),
                "deviations": len(d["deviations"]),
                "version_history": len(d["version_history"]),
                "has_purpose": d["purpose"] is not None,
                "has_behaviour_baseline": d["behaviour_baseline"] is not None,
            }

        results["status"] = "PASSED"
        results["scan_proves_safe"] = False
        return results
    finally:
        server.shutdown()
        server.server_close()


def main() -> int:
    """CLI entrypoint for Day 106 Application Inventory & Profile UI auditor."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Inventory & Profile UI Auditor (Day 106)"
    )
    parser.add_argument("--audit", action="store_true", help="Audit Day 106 UI files, sandbox boundaries, and invariants")
    parser.add_argument("--mock-http-check", action="store_true", help="Verify loopback HTTP wire routes with ?mock=1")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    args = parser.parse_args()

    if not args.audit and not args.mock_http_check:
        parser.print_help()
        return 0

    exit_code = 0
    payload: Dict[str, Any] = {"scan_proves_safe": False}

    if args.audit:
        res = ApplicationInventoryUiValidator(project_root=ROOT_DIR).validate()
        payload["audit"] = asdict(res)
        if not res.valid:
            exit_code = 1
        if not args.json:
            print("=" * 72)
            print("SYSTEM MIND X — Day 106 Application Inventory & Profile UI Audit")
            print("=" * 72)
            print(f"Audit Status         : {'PASSED' if res.valid else 'FAILED'}")
            print(f"UI Files Present     : {'PASSED' if res.ui_files_present else 'FAILED'}")
            print(f"Design Note Present  : {'PASSED' if res.design_note_present else 'FAILED'}")
            print(f"CLI Tool Present     : {'PASSED' if res.tool_present else 'FAILED'}")
            print(f"TS Sandbox Safety    : {'PASSED' if res.ts_sandbox_safety_valid else 'FAILED'}")
            print(f"Python AST Safety    : {'PASSED' if res.ast_safety_valid else 'FAILED'}")
            print(f"Charter Invariants   : {'PASSED' if res.charter_invariants_valid else 'FAILED'}")
            print(f"API Wire Alignment   : {'PASSED' if res.api_alignment_valid else 'FAILED'}")
            print(f"Scan Proves Safe     : {res.scan_proves_safe} (SC-03 Mandatory False)")
            if res.issues:
                print("\nIssues:")
                for issue in res.issues:
                    print(f"  - [FAIL] {issue}")
            print("=" * 72)

    if args.mock_http_check:
        http_res = run_ephemeral_mock_http_check()
        payload["mock_http_check"] = http_res
        if not args.json:
            print("[+] Ephemeral Loopback HTTP ?mock=1 Wire Check PASSED:")
            print(f"    - Summary Total Profiles : {http_res['summary_total_profiles']}")
            print(f"    - Listed Profiles Count  : {http_res['listed_profiles_count']}")
            print(f"    - Detail App Verified    : {http_res['detail_app_id']}")
            print(f"    - Facets Populated       : {http_res['detail_facets_verified']}")

    if args.json:
        print(json.dumps(payload, indent=2))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
