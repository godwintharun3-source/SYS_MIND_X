"""Comprehensive packaging, safety boundary, and live wire tests for Day 106 Application Inventory and Profile UI."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest

from system_mind.api.server import create_api_server
from system_mind.packaging import (
    ApplicationInventoryUiAuditResult,
    ApplicationInventoryUiValidator,
    FrontendScaffoldValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_ui_packaging_validator_passes() -> None:
    """Verify Day 106 UI validator passes all file, sandbox, invariant, and wire checks."""
    res = ApplicationInventoryUiValidator(project_root=ROOT_DIR).validate()
    assert isinstance(res, ApplicationInventoryUiAuditResult)
    assert res.valid is True
    assert res.passed is True
    assert res.ui_files_present is True
    assert res.design_note_present is True
    assert res.tool_present is True
    assert res.ts_sandbox_safety_valid is True
    assert res.ast_safety_valid is True
    assert res.charter_invariants_valid is True
    assert res.api_alignment_valid is True
    assert res.scan_proves_safe is False
    assert res.issues == ()


@pytest.mark.safety_critical
def test_ui_audit_result_enforces_sc03() -> None:
    """Verify ApplicationInventoryUiAuditResult rejects scan_proves_safe=True."""
    with pytest.raises(ValueError, match="SC-03"):
        ApplicationInventoryUiAuditResult(
            valid=True,
            issues=(),
            ui_files_present=True,
            design_note_present=True,
            tool_present=True,
            ts_sandbox_safety_valid=True,
            ast_safety_valid=True,
            charter_invariants_valid=True,
            api_alignment_valid=True,
            scan_proves_safe=True,
        )


@pytest.mark.unit
def test_validator_detects_missing_files_and_banned_imports(tmp_path: Path) -> None:
    """Verify validator rejects missing UI files and banned ambient execution imports in TS."""
    res_missing = ApplicationInventoryUiValidator.audit(root_dir=tmp_path)
    assert res_missing.valid is False
    assert res_missing.ui_files_present is False
    assert any("Missing required Day 106 UI file" in issue for issue in res_missing.issues)

    # Create desktop src with banned child_process import & eval sink
    ts_src = tmp_path / "apps" / "desktop" / "src" / "components"
    ts_src.mkdir(parents=True)
    (ts_src / "Bad.tsx").write_text(
        'import { exec } from "child_process";\nconst x = eval("1+1");\n',
        encoding="utf-8",
    )
    res_bad = ApplicationInventoryUiValidator.audit(root_dir=tmp_path)
    assert res_bad.valid is False
    assert res_bad.ts_sandbox_safety_valid is False
    assert any("child_process" in issue for issue in res_bad.issues)
    assert any("eval(" in issue for issue in res_bad.issues)


@pytest.mark.unit
def test_frontend_scaffold_validator_compatibility() -> None:
    """Verify Day 029 FrontendScaffoldValidator remains 100% compliant after Day 106 additions."""
    res = FrontendScaffoldValidator.audit_scaffold(root_dir=ROOT_DIR)
    assert res.is_valid is True
    assert res.wire_types_complete is True
    assert res.prohibited_packages == []


@pytest.mark.safety_critical
def test_day_106_python_ast_zero_ambient_shell() -> None:
    """Verify Day 106 Python validator and CLI contain zero ambient shell execution calls."""
    targets = [
        ROOT_DIR / "src/system_mind/packaging/application_inventory_ui.py",
        ROOT_DIR / "tools/detect_application_inventory_ui.py",
    ]
    for target in targets:
        tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            pytest.fail(f"shell=True detected in {target.name}:{node.lineno}")
                elif node.func.attr in ("system", "popen", "spawn"):
                    if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                        pytest.fail(f"Prohibited call {node.func.attr} in {target.name}:{node.lineno}")


@pytest.mark.integration
def test_live_http_server_mock_catalog_powers_ui_contracts() -> None:
    """Verify live loopback HTTP ?mock=1 endpoints return rich multi-facet payloads aligned with UI DTOs."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = create_api_server(host="127.0.0.1", port=port)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.15)

    try:
        base = f"http://127.0.0.1:{port}/api/v1"

        # 1. Summary endpoint in ?mock=1 mode covers all 3 tripartite ownership tiers
        with urllib.request.urlopen(f"{base}/applications/summary?mock=1", timeout=5) as res:
            assert res.status == 200
            env = json.loads(res.read().decode("utf-8"))
            assert env["status"] == "success"
            assert env["mock_mode"] is True
            m = env["data"]
            assert m["total_profiles"] >= 5
            assert m["user_managed_count"] >= 2
            assert m["vendor_managed_count"] >= 1
            assert m["system_managed_count"] >= 2
            assert m["scan_proves_safe"] is False

        # 2. Profiles list with protected_only filter
        with urllib.request.urlopen(
            f"{base}/applications/profiles?mock=1&protected_only=1&limit=20", timeout=5
        ) as res:
            assert res.status == 200
            env = json.loads(res.read().decode("utf-8"))
            assert env["mock_mode"] is True
            items = env["data"]["items"]
            assert len(items) >= 3
            assert all(item["is_user_managed_protected"] is True for item in items)
            assert all(item["scan_proves_safe"] is False for item in items)

        # 3. 360-degree detail endpoint with all 11 facets & dict-serialized version history
        with urllib.request.urlopen(
            f"{base}/applications/profile?id=com.microsoft.VSCode&mock=1", timeout=5
        ) as res:
            assert res.status == 200
            env = json.loads(res.read().decode("utf-8"))
            assert env["mock_mode"] is True
            d = env["data"]
            assert d["app_id"] == "com.microsoft.VSCode"
            assert d["scan_proves_safe"] is False
            assert d["is_autonomous_blocking_allowed"] is False
            assert d["is_user_managed_protected"] is True
            assert len(d["dependencies"]) >= 1
            assert len(d["permissions"]) >= 1
            assert len(d["directory_mappings"]) >= 1
            assert len(d["associated_processes"]) >= 1
            assert len(d["resource_baselines"]) >= 1
            assert len(d["user_tags"]) >= 1
            assert len(d["deviations"]) >= 1
            assert len(d["version_history"]) >= 1
            assert isinstance(d["version_history"][0], dict)
            assert d["purpose"]["primary_purpose"] == "DEVELOPER_TOOL"
            assert d["behaviour_baseline"]["behavior_fingerprint"]

        # 4. Real 404 RFC 7807 error envelope for unknown app ID
        try:
            urllib.request.urlopen(f"{base}/applications/profile?id=com.does.not.exist&mock=1", timeout=5)
            pytest.fail("Expected HTTP 404 for unknown profile")
        except urllib.error.HTTPError as err:
            assert err.code == 404
            err_body = json.loads(err.read().decode("utf-8"))
            assert err_body["status"] == "error"
            assert err_body["error"]["code"] == "E5001"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.unit
def test_cli_ui_auditor_subprocess() -> None:
    """Verify tools/detect_application_inventory_ui.py --audit --mock-http-check --json passes cleanly."""
    cli = ROOT_DIR / "tools/detect_application_inventory_ui.py"
    assert cli.is_file()
    res = subprocess.run(
        [sys.executable, str(cli), "--audit", "--mock-http-check", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(res.stdout)
    assert data["scan_proves_safe"] is False
    assert data["audit"]["valid"] is True
    assert data["mock_http_check"]["status"] == "PASSED"
    assert data["mock_http_check"]["detail_facets_verified"]["resource_baselines"] >= 1
