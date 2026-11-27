#!/usr/bin/env python3
"""SYSTEM MIND X — Usage Metadata Privacy Controls CLI & Auditor (Day 107).

Inspects, configures, scrubs, purges, and audits application usage metadata privacy
policies under Charter Invariants SC-01, SC-02, SC-03, SC-04, NG-02, and NG-06.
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
from system_mind.applications.profile_api import ApplicationProfileDetailApi
from system_mind.applications.usage_privacy import (
    GLOBAL_APP_SENTINEL,
    UsagePrivacyController,
    UsagePrivacyMode,
)
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.usage_privacy import UsagePrivacyValidator


def _open_controller(db_path: str, use_mock: bool) -> UsagePrivacyController:
    if use_mock:
        api = ApplicationProfileDetailApi.create_ephemeral_mock_api()
        return api.privacy_controller
    cfg = DatabaseConfig(db_path=db_path)
    conn = DatabaseConnectionManager.connect(cfg)
    DatabaseMigrator(config=cfg).apply_all(conn)
    return UsagePrivacyController(db_conn=conn)


def run_mock_http_check() -> Dict[str, Any]:
    """Verify live loopback HTTP GET & POST /api/v1/applications/privacy contracts."""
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
        with urllib.request.urlopen(f"{base}/applications/privacy?mock=1", timeout=5) as res:
            get_env = json.loads(res.read().decode("utf-8"))
            assert get_env["status"] == "success"
            assert get_env["data"]["scan_proves_safe"] is False

        post_body = json.dumps({
            "version": "1.0.0",
            "idempotency_key": "cli-check-key-001",
            "caller_identity": "cli:auditor",
            "payload": {
                "action": "update_policy",
                "app_id": "com.microsoft.VSCode",
                "privacy_mode": "STRICT_MINIMAL",
                "reason": "CLI HTTP check verification",
            },
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/applications/privacy?mock=1",
            data=post_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            post_env = json.loads(res.read().decode("utf-8"))
            assert post_env["status"] == "success"
            assert post_env["data"]["policy"]["privacy_mode"] == "STRICT_MINIMAL"
            assert post_env["data"]["scan_proves_safe"] is False

        return {
            "status": "PASSED",
            "vscode_policy_mode": post_env["data"]["policy"]["privacy_mode"],
            "scan_proves_safe": False,
        }
    finally:
        server.shutdown()
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Usage Metadata Privacy Controls CLI (Day 107)"
    )
    parser.add_argument("--audit", action="store_true", help="Audit Day 107 packaging, migration, API/UI, and invariants")
    parser.add_argument("--summary", action="store_true", help="Display system-wide usage privacy posture summary")
    parser.add_argument("--get", metavar="APP_ID", help="Inspect effective privacy policy for an application")
    parser.add_argument("--set-mode", choices=[m.value for m in UsagePrivacyMode], help="Update privacy collection mode")
    parser.add_argument("--app-id", default=GLOBAL_APP_SENTINEL, help="Target app_id for --set-mode (default: global)")
    parser.add_argument("--retention-days", type=int, default=None, help="Optional retention window override (0-3650)")
    parser.add_argument("--purge", metavar="APP_ID", help="Purge collected runtime usage metadata for an application")
    parser.add_argument("--scrub", metavar="TEXT", help="Demonstrate SC-04 sanitization across sample metadata/path text")
    parser.add_argument("--mock", action="store_true", help="Use isolated seeded mock catalog in memory")
    parser.add_argument("--mock-http-check", action="store_true", help="Verify GET/POST /api/v1/applications/privacy")
    parser.add_argument("--db-path", default=":memory:", help="SQLite database path (default :memory:)")
    parser.add_argument("--json", action="store_true", help="Output structured JSON")
    args = parser.parse_args()

    if not any([args.audit, args.summary, args.get, args.set_mode, args.purge, args.scrub, args.mock_http_check]):
        parser.print_help()
        return 0

    exit_code = 0
    output: Dict[str, Any] = {"scan_proves_safe": False}

    if args.audit:
        audit_res = UsagePrivacyValidator(project_root=ROOT_DIR).validate()
        output["audit"] = asdict(audit_res)
        if not audit_res.valid:
            exit_code = 1
        if not args.json:
            print("=" * 72)
            print("SYSTEM MIND X — Day 107 Usage Metadata Privacy Controls Audit")
            print("=" * 72)
            print(f"Audit Status        : {'PASSED' if audit_res.valid else 'FAILED'}")
            print(f"Module Present      : {'PASSED' if audit_res.module_present else 'FAILED'}")
            print(f"Migration 0037      : {'PASSED' if audit_res.migration_present else 'FAILED'}")
            print(f"Design Note Present : {'PASSED' if audit_res.design_note_present else 'FAILED'}")
            print(f"API Integration     : {'PASSED' if audit_res.api_integration_valid else 'FAILED'}")
            print(f"UI Integration      : {'PASSED' if audit_res.ui_integration_valid else 'FAILED'}")
            print(f"TS Sandbox Safety   : {'PASSED' if audit_res.ts_sandbox_safety_valid else 'FAILED'}")
            print(f"Python AST Safety   : {'PASSED' if audit_res.ast_safety_valid else 'FAILED'}")
            print(f"Charter Invariants  : {'PASSED' if audit_res.charter_invariants_valid else 'FAILED'}")
            print(f"Scan Proves Safe    : {audit_res.scan_proves_safe} (SC-03 Mandatory False)")
            if audit_res.issues:
                for iss in audit_res.issues:
                    print(f"  - [FAIL] {iss}")
            print("=" * 72)

    if args.mock_http_check:
        http_res = run_mock_http_check()
        output["mock_http_check"] = http_res
        if not args.json:
            print(f"[+] Loopback HTTP /api/v1/applications/privacy Check PASSED: {http_res}")

    if any([args.summary, args.get, args.set_mode, args.purge, args.scrub]):
        ctrl = _open_controller(args.db_path, args.mock)
        if args.set_mode:
            pol = ctrl.set_policy(
                app_id=args.app_id,
                privacy_mode=UsagePrivacyMode(args.set_mode),
                retention_days=args.retention_days,
                reason="Updated via tools/detect_usage_privacy.py",
            )
            output["updated_policy"] = pol.to_dict()
            if not args.json:
                print(f"[+] Updated policy ({pol.app_id}) -> {pol.privacy_mode.value} (retention={pol.retention_days}d)")
        if args.purge:
            purged = ctrl.purge_app_usage_metadata(app_id=args.purge, actor="cli:operator")
            output["purge_result"] = purged.to_dict()
            if not args.json:
                print(f"[+] Purged {purged.total_deleted} usage rows for {purged.app_id}; structural profile preserved.")
        if args.get:
            pol = ctrl.get_effective_policy(app_id=args.get)
            output["policy"] = pol.to_dict()
            if not args.json:
                print(json.dumps(pol.to_dict(), indent=2))
        if args.scrub:
            res = ctrl.scrub_usage_payload(
                app_id=args.app_id,
                payload={"sample": args.scrub},
                record_audit=True,
            )
            output["scrub_result"] = res.to_dict()
            if not args.json:
                print(f"[+] Scrubbed Output ({res.policy_applied.privacy_mode.value}): {res.sanitized_payload}")
        if args.summary:
            summary = ctrl.get_privacy_summary()
            output["summary"] = summary.to_dict()
            if not args.json:
                print(json.dumps(summary.to_dict(), indent=2))

    if args.json:
        print(json.dumps(output, indent=2))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
