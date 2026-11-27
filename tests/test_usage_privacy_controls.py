"""Unit, charter-invariant, migration, HTTP API, and CLI tests for Day 107 Usage Privacy Controls."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest

from system_mind.api.server import create_api_server
from system_mind.applications.profile_api import ApplicationProfileDetailApi
from system_mind.applications.usage_privacy import (
    GLOBAL_APP_SENTINEL,
    PlatformPrivacyCapabilityStatus,
    PrivacyActionType,
    ProhibitedSurveillanceCategory,
    UsagePrivacyController,
    UsagePrivacyMode,
    UsagePrivacyPolicy,
    UsageTelemetryFacet,
    reject_prohibited_surveillance,
    validate_usage_path_boundary,
)
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.usage_privacy import (
    UsagePrivacyAuditResult,
    UsagePrivacyValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    """Clean in-memory SQLite DB with all migrations through 0037 applied."""
    cfg = DatabaseConfig(db_path=":memory:")
    conn = DatabaseConnectionManager.connect(cfg)
    migrator = DatabaseMigrator(
        config=cfg,
        migrations_dir=ROOT_DIR / "src/system_mind/database/migrations",
    )
    migrator.apply_all(conn)
    return conn


@pytest.mark.safety_critical
def test_charter_invariants_sc03_and_sc04_hard_blocks() -> None:
    """Verify SC-03 (scan_proves_safe=False) and SC-04/NG-02 permanent surveillance bans."""
    with pytest.raises(ValueError, match="SC-03"):
        UsagePrivacyPolicy(
            policy_id="bad_pol",
            device_id="default",
            scope="GLOBAL",
            app_id=GLOBAL_APP_SENTINEL,
            privacy_mode=UsagePrivacyMode.BALANCED_PSEUDONYMIZED,
            scan_proves_safe=True,
        )

    for cat in ProhibitedSurveillanceCategory:
        with pytest.raises(ValueError, match="SC-04"):
            reject_prohibited_surveillance(requested_facets=[cat.value])

    for forbidden_key in ("keystroke_buffer", "screen_ocr_text", "clipboard_history", "raw_packet_payload"):
        with pytest.raises(ValueError, match="SC-04"):
            reject_prohibited_surveillance(metadata_keys=[forbidden_key])

    for bad_path in (
        "/Users/alice/Documents/payroll.xlsx",
        "/Users/bob/Desktop/notes.docx",
        "~/Downloads/contract.pdf",
        "/Users/charlie/.ssh/id_ed25519",
    ):
        with pytest.raises(ValueError, match="SC-04"):
            validate_usage_path_boundary(bad_path)

    for ok_path in (
        "/Applications/Visual Studio Code.app",
        "/System/Library/CoreServices/Finder.app",
        "/Library/Caches/com.microsoft.VSCode",
    ):
        assert validate_usage_path_boundary(ok_path) is True


@pytest.mark.unit
def test_usage_privacy_modes_and_mac_privacy_filter_reuse(db_conn: sqlite3.Connection) -> None:
    """Verify BALANCED, STRICT_MINIMAL, AGGREGATE_ONLY, and OFF_EXCLUDED policies & MacPrivacyFilter scrubbing."""
    ctrl = UsagePrivacyController(db_conn=db_conn)

    # Default BALANCED scrubs usernames, tokens, document titles, and window titles
    sample = {
        "process_name": "Electron",
        "executable_path": "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        "command_line_sanitized": "/Applications/VSCode --token=secretvalue123 /Users/alice/workspace",
        "window_title": "Confidential_Plan.docx - Editor",
        "keystrokes": "should-never-survive",
        "extra_path": "/Users/alice/Documents/secret.pdf",
    }
    res_bal = ctrl.scrub_usage_payload("com.microsoft.VSCode", sample, record_audit=True)
    assert res_bal.collection_blocked is False
    assert res_bal.scan_proves_safe is False
    assert "keystrokes" not in res_bal.sanitized_payload
    assert "alice" not in json.dumps(res_bal.sanitized_payload)
    assert "secretvalue123" not in json.dumps(res_bal.sanitized_payload)
    assert res_bal.sanitized_payload["window_title"] == "<REDACTED_WINDOW_METADATA>"
    assert "ARGS_REDACTED_BY_POLICY" in res_bal.sanitized_payload["command_line_sanitized"]
    assert res_bal.audit.total_redactions > 0

    # STRICT_MINIMAL disables network metadata and drops command lines
    strict_pol = ctrl.set_policy(
        app_id="com.microsoft.VSCode",
        privacy_mode=UsagePrivacyMode.STRICT_MINIMAL,
        updated_by="operator:alice",
        reason="Strict workspace mode",
        idempotency_key="pol-strict-001",
    )
    assert strict_pol.collect_network_metadata is False
    assert strict_pol.retention_days == 14
    dec_net = ctrl.evaluate_collection_permission("com.microsoft.VSCode", UsageTelemetryFacet.NETWORK_METADATA)
    assert dec_net.allowed is False

    # OFF_EXCLUDED halts collection cleanly
    ctrl.set_policy(
        app_id="com.google.Chrome",
        privacy_mode=UsagePrivacyMode.OFF_EXCLUDED,
        reason="User paused Chrome usage collection",
        idempotency_key="pol-off-001",
    )
    res_off = ctrl.scrub_usage_payload("com.google.Chrome", sample, record_audit=True)
    assert res_off.collection_blocked is True
    assert res_off.sanitized_payload is None


@pytest.mark.integration
def test_profile_api_privacy_enforcement_and_purge_preserves_sc02() -> None:
    """Verify OFF_EXCLUDED, AGGREGATE_ONLY, and purge_app_usage_metadata preserve SC-02 ownership protection."""
    api = ApplicationProfileDetailApi.create_ephemeral_mock_api()
    ctrl = api.privacy_controller

    # Baseline VSCode has processes, baselines, and deviations
    before = api.get_profile_detail("com.microsoft.VSCode")
    assert before is not None
    assert before.is_user_managed_protected is True
    assert len(before.associated_processes) >= 1
    assert len(before.deviations) >= 1
    assert before.privacy_posture is not None
    assert before.privacy_posture["scan_proves_safe"] is False

    # 1. AGGREGATE_ONLY hides itemized PIDs while retaining numerical summary & structural SC-02 flags
    ctrl.set_policy(
        app_id="com.microsoft.VSCode",
        privacy_mode=UsagePrivacyMode.AGGREGATE_ONLY,
        idempotency_key="idem-agg-1",
    )
    agg_detail = api.get_profile_detail("com.microsoft.VSCode")
    assert agg_detail is not None
    assert agg_detail.associated_processes == ()
    assert agg_detail.process_summary is not None
    assert agg_detail.process_summary.main_pid is None
    assert agg_detail.is_user_managed_protected is True

    # 2. OFF_EXCLUDED withholds usage facets across both detail API and overview summary
    ctrl.set_policy(
        app_id="com.microsoft.VSCode",
        privacy_mode=UsagePrivacyMode.OFF_EXCLUDED,
        idempotency_key="idem-off-1",
    )
    off_detail = api.get_profile_detail("com.microsoft.VSCode")
    assert off_detail is not None
    assert off_detail.associated_processes == ()
    assert off_detail.resource_baselines == ()
    assert off_detail.behaviour_baseline is None
    assert off_detail.deviations == ()
    assert off_detail.profile.is_excluded_from_autonomous_updates is True
    assert off_detail.is_user_managed_protected is True

    listing = api.list_profiles()
    vscode_row = next(item for item in listing.items if item.app_id == "com.microsoft.VSCode")
    assert vscode_row.privacy_mode == "OFF_EXCLUDED"
    assert vscode_row.is_collection_paused is True
    assert vscode_row.active_process_count == 0
    assert vscode_row.total_deviations == 0

    # 3. Purge collected telemetry removes usage rows while leaving profile & ownership intact (SC-02)
    purge_res = ctrl.purge_app_usage_metadata(
        "com.microsoft.VSCode",
        actor="operator:alice",
        idempotency_key="idem-purge-1",
    )
    assert purge_res.total_deleted >= 3
    assert purge_res.structural_profile_preserved is True
    assert purge_res.ownership_protection_preserved is True
    assert purge_res.scan_proves_safe is False

    # Idempotent retry returns same counts without double purge
    purge_retry = ctrl.purge_app_usage_metadata(
        "com.microsoft.VSCode",
        actor="operator:alice",
        idempotency_key="idem-purge-1",
    )
    assert purge_retry.total_deleted == purge_res.total_deleted

    preserved_profile = api.engine.get_profile("com.microsoft.VSCode")
    assert preserved_profile is not None
    assert preserved_profile.is_excluded_from_autonomous_updates is True


@pytest.mark.unit
def test_unsupported_platform_and_denied_tcc_states(db_conn: sqlite3.Connection) -> None:
    """Verify unsupported OS and denied macOS TCC permissions degrade gracefully (AG-05)."""
    linux_ctrl = UsagePrivacyController(db_conn=db_conn, platform_name="linux")
    assert linux_ctrl.platform_status == PlatformPrivacyCapabilityStatus.UNSUPPORTED
    dec_linux = linux_ctrl.evaluate_collection_permission("com.example.App", UsageTelemetryFacet.WINDOW_TITLES)
    assert dec_linux.allowed is False
    assert dec_linux.platform_status == PlatformPrivacyCapabilityStatus.UNSUPPORTED

    denied_ctrl = UsagePrivacyController(db_conn=db_conn, platform_name="darwin", tcc_authorized=False)
    assert denied_ctrl.platform_status == PlatformPrivacyCapabilityStatus.DENIED_TCC
    dec_tcc = denied_ctrl.evaluate_collection_permission("com.example.App", UsageTelemetryFacet.WINDOW_TITLES)
    assert dec_tcc.allowed is False
    assert dec_tcc.platform_status == PlatformPrivacyCapabilityStatus.DENIED_TCC


@pytest.mark.integration
def test_retention_pruning_and_migration_0037_rollback(db_conn: sqlite3.Connection) -> None:
    """Verify retention_days pruning and reversible Migration 0037 up/down lifecycle."""
    api = ApplicationProfileDetailApi(db_conn=db_conn)
    for prof in api.generate_mock_profiles():
        api.engine.save_profile(prof)

    old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    db_conn.execute(
        """
        INSERT INTO process_profile_associations (
            association_id, device_id, pid, ppid, process_urn, process_name, executable_path,
            command_line_sanitized, profile_urn, app_id, process_role, match_strategy,
            confidence_score, ownership, is_user_managed_protected, is_active,
            memory_rss_bytes, cpu_percent, associated_at, scan_proves_safe
        ) VALUES (?, 'default', 9999, 1, 'urn:proc:old', 'Code', '/Applications/Code.app',
                  '', 'urn:system_mind:app:default:com.microsoft.VSCode', 'com.microsoft.VSCode',
                  'MAIN_EXECUTABLE', 'EXACT_EXECUTABLE_PATH', 1.0, 'USER_MANAGED', 1, 1,
                  1024, 1.0, ?, 0)
        """,
        ("assoc_old_9999", old_ts),
    )
    db_conn.commit()

    ctrl = api.privacy_controller
    ctrl.set_policy(app_id="com.microsoft.VSCode", privacy_mode=UsagePrivacyMode.STRICT_MINIMAL, retention_days=14)
    pruned = ctrl.prune_expired_usage_metadata()
    assert pruned == 1

    # Rollback to 36 and re-apply 37 cleanly
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.rollback_to(conn=db_conn, target_version=36)
    cur = db_conn.cursor()
    cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='usage_privacy_policies'")
    assert cur.fetchone()[0] == 0

    migrator.apply_all(conn=db_conn)
    cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='v_application_privacy_posture'")
    assert cur.fetchone()[0] == 1


@pytest.mark.integration
def test_live_http_privacy_endpoints() -> None:
    """Verify GET & POST /api/v1/applications/privacy routes including idempotency & SC-04 rejection."""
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

        # 1. GET /applications/privacy?mock=1
        with urllib.request.urlopen(f"{base}/applications/privacy?mock=1", timeout=5) as res:
            assert res.status == 200
            env = json.loads(res.read().decode("utf-8"))
            assert env["status"] == "success"
            assert env["data"]["scan_proves_safe"] is False
            assert "KEYSTROKES" in env["data"]["prohibited_categories"]

        # 2. Missing idempotency_key returns HTTP 400 E3003
        req_no_key = urllib.request.Request(
            f"{base}/applications/privacy?mock=1",
            data=json.dumps({"payload": {"action": "update_policy"}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_no_key, timeout=5)
        assert exc_info.value.code == 400
        err_env = json.loads(exc_info.value.read().decode("utf-8"))
        assert err_env["error"]["code"] == "E3003"

        # 3. Attempting prohibited surveillance facet returns HTTP 403 E2001_CHARTER_INVARIANT_BREACH
        req_surv = urllib.request.Request(
            f"{base}/applications/privacy?mock=1",
            data=json.dumps({
                "idempotency_key": "http-bad-surv-1",
                "payload": {
                    "action": "update_policy",
                    "app_id": "com.microsoft.VSCode",
                    "privacy_mode": "BALANCED_PSEUDONYMIZED",
                    "requested_facets": ["KEYSTROKES"],
                },
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_surv:
            urllib.request.urlopen(req_surv, timeout=5)
        assert exc_surv.value.code == 403
        surv_body = json.loads(exc_surv.value.read().decode("utf-8"))
        assert surv_body["error"]["code"] == "E2001_CHARTER_INVARIANT_BREACH"

        # 4. Valid policy update + purge
        req_ok = urllib.request.Request(
            f"{base}/applications/privacy?mock=1",
            data=json.dumps({
                "idempotency_key": "http-ok-1",
                "payload": {
                    "action": "update_policy",
                    "app_id": "com.microsoft.VSCode",
                    "privacy_mode": "STRICT_MINIMAL",
                },
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=5) as res_ok:
            assert res_ok.status == 200
            ok_body = json.loads(res_ok.read().decode("utf-8"))
            assert ok_body["data"]["policy"]["privacy_mode"] == "STRICT_MINIMAL"
            assert ok_body["data"]["scan_proves_safe"] is False

        req_purge = urllib.request.Request(
            f"{base}/applications/privacy?mock=1",
            data=json.dumps({
                "idempotency_key": "http-purge-1",
                "payload": {
                    "action": "purge_usage_metadata",
                    "app_id": "com.microsoft.VSCode",
                },
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_purge, timeout=5) as res_p:
            assert res_p.status == 200
            p_body = json.loads(res_p.read().decode("utf-8"))
            assert p_body["data"]["purge_result"]["structural_profile_preserved"] is True
            assert p_body["data"]["purge_result"]["ownership_protection_preserved"] is True
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.unit
def test_usage_privacy_packaging_validator_and_cli() -> None:
    """Verify UsagePrivacyValidator passes cleanly and tools/detect_usage_privacy.py executes."""
    res = UsagePrivacyValidator(project_root=ROOT_DIR).validate()
    assert isinstance(res, UsagePrivacyAuditResult)
    assert res.valid is True
    assert res.passed is True
    assert res.issues == ()
    assert res.scan_proves_safe is False

    cli = ROOT_DIR / "tools/detect_usage_privacy.py"
    assert cli.is_file()
    proc = subprocess.run(
        [sys.executable, str(cli), "--audit", "--mock", "--summary", "--mock-http-check", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["audit"]["valid"] is True
    assert payload["summary"]["scan_proves_safe"] is False
    assert payload["mock_http_check"]["status"] == "PASSED"
