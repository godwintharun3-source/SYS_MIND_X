"""Comprehensive unit, contract, safety-critical, and integration tests for Day 105.

Tests:
1. Universal 'Scan != Safe' Invariant Enforcement (SC-03).
2. Component Ownership Sovereignty Protection (SC-02).
3. Non-Surveillance Privacy Boundary Enforcement (SC-04).
4. Non-Disruptive Operational Guarantee (INV-API-04 / INV-DEV-01).
5. Zero Ambient Shell Authority AST Verification (SC-01).
6. Composite 360-degree Profile Detail Domain Models.
7. Profile Detail Aggregation Across 11 Profiling Facets.
8. Lookup by App ID vs Profile URN.
9. Lookup Non-Existent Profile Handling.
10. Paginated Profile Inventory Listing & Filtering.
11. System-Wide Inventory Metrics Aggregation.
12. Single-Profile Export to JSON Envelope.
13. Wire Protocol ApiRequest Envelope Handler.
14. Mutating Operation Rejection (Read-Only Enforcement).
15. SQLite Migration 0036 Relational Views & Metrics.
16. Migration 0036 Rollback and Re-Apply.
17. Live HTTP Server Wire Endpoints (/api/v1/applications/profiles, /profile, /summary).
18. Packaging Validator Audit & AuditResult Invariant.
19. Developer CLI Tool Subprocess Execution.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import pytest

from system_mind.api.models import ApiRequest, ApiResponse, ErrorCode, ApiStatus
from system_mind.governance.models import ActorIdentity, IdentityType
from system_mind.api.server import create_api_server
from system_mind.applications.models import (
    AppProfileCategory,
    ApplicationProfile,
    ApplicationType,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.profile_api import (
    ApplicationInventoryMetrics,
    ApplicationProfileDetail,
    ApplicationProfileDetailApi,
    ApplicationProfileQueryRequest,
    ApplicationProfileQueryResponse,
    ApplicationProfileSummary,
    validate_privacy_boundary,
)
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_profile_api import (
    ApplicationProfileApiAuditResult,
    ApplicationProfileApiValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    """Fixture providing a clean in-memory SQLite connection with migrations applied up to 0036."""
    cfg = DatabaseConfig(db_path=":memory:")
    conn = DatabaseConnectionManager.connect(cfg)
    migrator = DatabaseMigrator(config=cfg, migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn)
    return conn


@pytest.fixture
def profile_api(db_conn: sqlite3.Connection) -> ApplicationProfileDetailApi:
    """Fixture providing an initialized ApplicationProfileDetailApi seeded with mock profiles."""
    api = ApplicationProfileDetailApi(db_conn=db_conn)
    mocks = api.generate_mock_profiles()
    for p in mocks:
        api.engine.save_profile(p)
    return api


# ==============================================================================
# 1. Charter Invariants (SC-01, SC-02, SC-03, SC-04, INV-API-04)
# ==============================================================================

@pytest.mark.safety_critical
def test_universal_scan_not_safe_invariant_sc03() -> None:
    """Charter Invariant SC-03: scan_proves_safe is unconditionally False."""
    metrics = ApplicationInventoryMetrics(
        total_profiles=10,
        user_managed_count=5,
        vendor_managed_count=3,
        system_managed_count=2,
        protected_count=8,
        signed_count=9,
        notarized_count=8,
        total_deviations=0,
        apps_with_deviations=0,
        scan_proves_safe=False,
    )
    assert metrics.scan_proves_safe is False
    assert metrics.to_dict()["scan_proves_safe"] is False

    with pytest.raises(ValueError, match="SC-03"):
        ApplicationInventoryMetrics(
            total_profiles=10,
            user_managed_count=5,
            vendor_managed_count=3,
            system_managed_count=2,
            protected_count=8,
            signed_count=9,
            notarized_count=8,
            total_deviations=0,
            apps_with_deviations=0,
            scan_proves_safe=True,  # Prohibited
        )


@pytest.mark.safety_critical
def test_component_ownership_sovereignty_sc02(profile_api: ApplicationProfileDetailApi) -> None:
    """Charter Invariant SC-02: USER_MANAGED and VENDOR_MANAGED apps are protected from auto-updates."""
    # User-managed: VSCode
    vscode_detail = profile_api.get_profile_detail("com.microsoft.VSCode")
    assert vscode_detail is not None
    assert vscode_detail.profile.ownership == ComponentOwnership.USER_MANAGED
    assert vscode_detail.is_user_managed_protected is True
    assert vscode_detail.profile.is_excluded_from_autonomous_updates is True

    # System-managed: Calculator
    calc_detail = profile_api.get_profile_detail("com.apple.calculator")
    assert calc_detail is not None
    assert calc_detail.profile.ownership == ComponentOwnership.SYSTEM_MANAGED
    assert calc_detail.is_user_managed_protected is False


@pytest.mark.safety_critical
def test_non_surveillance_privacy_boundary_sc04() -> None:
    """Charter Invariant SC-04: Non-surveillance boundary strictly forbids personal file tracking."""
    # Permitted application metadata paths
    valid_paths = [
        "/Applications/Visual Studio Code.app",
        "/System/Library/CoreServices/Finder.app",
        "/usr/local/bin/python3",
        "/Library/Application Support/MyApp",
    ]
    for p in valid_paths:
        validate_privacy_boundary(p)  # Should not raise

    # Prohibited personal folder paths
    prohibited_paths = [
        "/Users/alice/Documents/report.docx",
        "/Users/bob/Desktop/secret.pdf",
        "/Users/charlie/Downloads/invoice.pages",
        "/Users/david/.ssh/id_rsa",
    ]
    for p in prohibited_paths:
        with pytest.raises(ValueError, match="SC-04"):
            validate_privacy_boundary(p)


@pytest.mark.safety_critical
def test_non_disruptive_operational_guarantee_inv_api_04(profile_api: ApplicationProfileDetailApi) -> None:
    """Charter Invariant INV-API-04 / INV-DEV-01: Profile detail API is strictly non-disruptive."""
    detail = profile_api.get_profile_detail("com.microsoft.VSCode")
    assert detail is not None
    assert detail.is_autonomous_blocking_allowed is False
    assert detail.to_dict()["is_autonomous_blocking_allowed"] is False


@pytest.mark.safety_critical
def test_zero_ambient_shell_authority_ast_sc01() -> None:
    """Charter Invariant SC-01: Verify zero ambient shell execution in Day 105 modules."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/applications/profile_api.py",
        ROOT_DIR / "src/system_mind/packaging/application_profile_api.py",
        ROOT_DIR / "tools/detect_application_profile_detail.py",
    ]
    prohibited_attrs = {"system", "popen", "spawn", "exec", "eval"}
    for f in files_to_check:
        assert f.is_file(), f"File {f} must exist"
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                                assert kw.value.value is False, f"shell=True found in {f.name}:{node.lineno}"
                    if node.func.attr in prohibited_attrs:
                        if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                            pytest.fail(f"Prohibited call {node.func.attr} found in {f.name}:{node.lineno}")


# ==============================================================================
# 2. 360-Degree Composition & Profile Detail Retrieval
# ==============================================================================

@pytest.mark.unit
def test_360_degree_profile_detail_composition(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies that get_profile_detail aggregates all 11 profiling facets."""
    detail = profile_api.get_profile_detail("com.microsoft.VSCode")
    assert detail is not None
    assert isinstance(detail, ApplicationProfileDetail)

    # 1. Catalog Profile
    assert detail.profile.app_id == "com.microsoft.VSCode"
    assert detail.profile_urn == "urn:system_mind:app:default:com.microsoft.VSCode"
    assert detail.display_name == "Visual Studio Code"

    # 2. Ownership
    assert detail.is_user_managed_protected is True
    assert isinstance(detail.ownership_history, tuple)

    # 3. Version history
    assert isinstance(detail.version_history, tuple)

    # 4. Dependencies
    assert isinstance(detail.dependencies, tuple)

    # 5. Directory mappings & Footprint
    assert isinstance(detail.directory_mappings, tuple)

    # 6. Process associations
    assert isinstance(detail.associated_processes, tuple)

    # 7. Resource baselines
    assert isinstance(detail.resource_baselines, tuple)

    # 8. Permissions & Entitlements
    assert isinstance(detail.permissions, tuple)

    # 9. Purpose classification
    # detail.purpose may be None if none recorded, but attribute is present
    assert hasattr(detail, "purpose")

    # 10. User tags & Workflow context
    assert isinstance(detail.user_tags, tuple)
    assert hasattr(detail, "workflow_summary")

    # 11. Behaviour baselines & Deviations
    assert hasattr(detail, "behaviour_baseline")
    assert isinstance(detail.deviations, tuple)
    assert isinstance(detail.deviation_summary, dict)

    # Serialization test
    d_dict = detail.to_dict()
    assert d_dict["app_id"] == "com.microsoft.VSCode"
    assert d_dict["scan_proves_safe"] is False
    assert d_dict["is_autonomous_blocking_allowed"] is False
    assert d_dict["privacy_boundary_validated"] is True


@pytest.mark.unit
def test_lookup_by_app_id_and_profile_urn(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies detail lookup works equivalently with app_id and canonical profile_urn."""
    detail_by_id = profile_api.get_profile_detail("com.microsoft.VSCode")
    detail_by_urn = profile_api.get_profile_detail("urn:system_mind:app:default:com.microsoft.VSCode")

    assert detail_by_id is not None
    assert detail_by_urn is not None
    assert detail_by_id.app_id == detail_by_urn.app_id
    assert detail_by_id.profile_urn == detail_by_urn.profile_urn


@pytest.mark.unit
def test_lookup_non_existent_profile(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies lookup for non-existent profile returns None without error."""
    detail = profile_api.get_profile_detail("com.nonexistent.app.12345")
    assert detail is None


@pytest.mark.unit
def test_list_profiles_paginated_and_filtered(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies list_profiles supports pagination and ownership filtering."""
    # Unfiltered listing
    req_all = ApplicationProfileQueryRequest(limit=10, offset=0)
    resp_all = profile_api.list_profiles(req_all)
    assert isinstance(resp_all, ApplicationProfileQueryResponse)
    assert resp_all.total_count >= 4
    assert len(resp_all.items) >= 4
    assert resp_all.scan_proves_safe is False

    # Filter by USER_MANAGED
    req_user = ApplicationProfileQueryRequest(ownership=ComponentOwnership.USER_MANAGED)
    resp_user = profile_api.list_profiles(req_user)
    assert all(item.ownership == "USER_MANAGED" for item in resp_user.items)
    assert all(item.is_user_managed_protected is True for item in resp_user.items)

    # Filter by search string
    req_search = ApplicationProfileQueryRequest(search="Code")
    resp_search = profile_api.list_profiles(req_search)
    assert len(resp_search.items) >= 1
    assert any("Code" in item.display_name for item in resp_search.items)


@pytest.mark.unit
def test_get_inventory_metrics_aggregation(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies system-wide inventory metrics aggregation."""
    metrics = profile_api.get_inventory_metrics()
    assert isinstance(metrics, ApplicationInventoryMetrics)
    assert metrics.total_profiles >= 4
    assert metrics.user_managed_count >= 2  # VSCode, Chrome
    assert metrics.system_managed_count >= 2  # Finder, Calculator
    assert metrics.protected_count >= 2
    assert metrics.scan_proves_safe is False


@pytest.mark.unit
def test_export_profile_json(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies export_profile_json produces valid JSON string with mandatory invariants."""
    detail = profile_api.get_profile_detail("com.microsoft.VSCode")
    assert detail is not None
    json_str = profile_api.export_profile_json(detail)
    assert isinstance(json_str, str)
    parsed = json.loads(json_str)
    assert parsed["app_id"] == "com.microsoft.VSCode"
    assert parsed["scan_proves_safe"] is False
    assert parsed["is_autonomous_blocking_allowed"] is False


# ==============================================================================
# 3. Wire Protocol & Mutating Operation Rejection
# ==============================================================================

@pytest.mark.contract
def test_wire_protocol_api_request_handler(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies handle_api_request processes read requests and returns valid ApiResponse envelopes."""
    identity = ActorIdentity(
        identity_id="user-001",
        identity_type=IdentityType.LOCAL_CONSOLE_USER,
        principal_name="Operator",
    )

    # 1. list_profiles operation
    req_list = ApiRequest(
        request_id="req-test-001",
        api_version="1.0.0",
        method_urn="applications.list_profiles",
        caller_identity=identity,
        params={"limit": 10},
    )
    resp_list = profile_api.handle_api_request(req_list)
    assert isinstance(resp_list, ApiResponse)
    assert resp_list.status == ApiStatus.SUCCESS
    assert resp_list.data is not None
    assert "items" in resp_list.data

    # 2. get_profile_detail operation
    req_get = ApiRequest(
        request_id="req-test-002",
        api_version="1.0.0",
        method_urn="applications.get_profile_detail",
        caller_identity=identity,
        params={"app_id": "com.microsoft.VSCode"},
    )
    resp_get = profile_api.handle_api_request(req_get)
    assert resp_get.status == ApiStatus.SUCCESS
    assert resp_get.data is not None
    assert resp_get.data["app_id"] == "com.microsoft.VSCode"

    # 3. get_summary_metrics operation
    req_summary = ApiRequest(
        request_id="req-test-003",
        api_version="1.0.0",
        method_urn="applications.get_summary_metrics",
        caller_identity=identity,
        params={},
    )
    resp_summary = profile_api.handle_api_request(req_summary)
    assert resp_summary.status == ApiStatus.SUCCESS
    assert resp_summary.data is not None
    assert "total_profiles" in resp_summary.data


@pytest.mark.safety_critical
def test_wire_protocol_mutating_operation_rejection(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies that mutating operations are strictly rejected with RFC 7807 error."""
    req_mutating = ApiRequest(
        request_id="req-test-004",
        api_version="1.0.0",
        method_urn="applications.delete_profile",
        caller_identity=ActorIdentity(
            identity_id="user-001",
            identity_type=IdentityType.LOCAL_CONSOLE_USER,
            principal_name="Operator",
        ),
        params={"app_id": "com.microsoft.VSCode"},
        is_mutating=True,  # Mutating operation
    )
    resp = profile_api.handle_api_request(req_mutating)
    assert resp.status == ApiStatus.POLICY_REJECTED
    assert resp.error is not None
    assert resp.error.code == ErrorCode.E2001_CHARTER_INVARIANT_BREACH  # E2001 invariant breach
    assert "read-only" in resp.error.message.lower()


# ==============================================================================
# 4. Database Migration 0036 & Relational Views
# ==============================================================================

@pytest.mark.integration
def test_migration_0036_views_and_metrics(db_conn: sqlite3.Connection) -> None:
    """Verifies Migration 0036 views v_application_inventory_overview and v_application_inventory_metrics."""
    cur = db_conn.cursor()

    # Verify overview view exists and can be queried
    cur.execute("SELECT * FROM v_application_inventory_overview LIMIT 1")
    row = cur.fetchone()
    # If table is empty, row is None, but query syntax succeeds without OperationalError
    if row is not None:
        assert "scan_proves_safe" in row.keys()
        assert row["scan_proves_safe"] == 0
        assert "is_user_managed_protected" in row.keys()

    # Verify metrics view exists and produces non-null integers
    cur.execute("SELECT * FROM v_application_inventory_metrics")
    metrics_row = cur.fetchone()
    assert metrics_row is not None
    assert metrics_row["total_profiles"] >= 0
    assert metrics_row["scan_proves_safe"] == 0


@pytest.mark.integration
def test_migration_0036_rollback_and_reapply(db_conn: sqlite3.Connection) -> None:
    """Verifies Migration 0036 down rollback and re-apply cleanly."""
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")

    # Rollback version 36
    migrator.rollback_to(conn=db_conn, target_version=35)
    cur = db_conn.cursor()
    cur.execute("SELECT COUNT(*) AS c FROM sqlite_master WHERE type='view' AND name='v_application_inventory_overview'")
    assert cur.fetchone()["c"] == 0

    # Re-apply version 36
    migrator.apply_all(conn=db_conn)
    cur.execute("SELECT COUNT(*) AS c FROM sqlite_master WHERE type='view' AND name='v_application_inventory_overview'")
    assert cur.fetchone()["c"] == 1


# ==============================================================================
# 5. Live HTTP Server Wire Endpoints
# ==============================================================================

@pytest.mark.integration
def test_live_http_server_profile_endpoints(profile_api: ApplicationProfileDetailApi) -> None:
    """Verifies live HTTP server endpoints return HTTP 200 and compliant wire envelopes."""
    # Find a free port
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = create_api_server(
        host="127.0.0.1",
        port=port,
        profile_api=profile_api,
    )
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.3)

    try:
        base = f"http://127.0.0.1:{port}/api/v1"

        # 1. GET /api/v1/applications/profiles
        with urllib.request.urlopen(f"{base}/applications/profiles?limit=5") as res:
            assert res.status == 200
            data = json.loads(res.read().decode("utf-8"))
            assert data["status"] == "success"
            assert "items" in data["data"]
            assert data["data"]["scan_proves_safe"] is False

        # 2. GET /api/v1/applications/profile?id=com.microsoft.VSCode
        with urllib.request.urlopen(f"{base}/applications/profile?id=com.microsoft.VSCode") as res:
            assert res.status == 200
            data = json.loads(res.read().decode("utf-8"))
            assert data["status"] == "success"
            assert data["data"]["app_id"] == "com.microsoft.VSCode"
            assert data["data"]["scan_proves_safe"] is False

        # 3. GET /api/v1/applications/summary
        with urllib.request.urlopen(f"{base}/applications/summary") as res:
            assert res.status == 200
            data = json.loads(res.read().decode("utf-8"))
            assert data["status"] == "success"
            assert "total_profiles" in data["data"]
            assert data["data"]["scan_proves_safe"] is False

    finally:
        server.shutdown()
        server.server_close()


# ==============================================================================
# 6. Packaging Validator & CLI Subprocess Execution
# ==============================================================================

@pytest.mark.unit
def test_packaging_validator_audit() -> None:
    """Verifies that ApplicationProfileApiValidator audits all Day 105 requirements and passes."""
    validator = ApplicationProfileApiValidator(project_root=ROOT_DIR)
    result = validator.validate()
    assert isinstance(result, ApplicationProfileApiAuditResult)
    assert result.valid is True
    assert result.passed is True
    assert result.scan_proves_safe is False
    assert len(result.issues) == 0


@pytest.mark.unit
def test_cli_tool_subprocess_execution() -> None:
    """Verifies that tools/detect_application_profile_detail.py runs cleanly via subprocess."""
    cli_path = ROOT_DIR / "tools/detect_application_profile_detail.py"
    assert cli_path.is_file()

    # 1. Audit flag
    res_audit = subprocess.run(
        [sys.executable, str(cli_path), "--audit"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Audit Status       : PASSED" in res_audit.stdout

    # 2. Summary flag with JSON
    res_summary = subprocess.run(
        [sys.executable, str(cli_path), "--summary", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    summary_data = json.loads(res_summary.stdout)
    assert "total_profiles" in summary_data
    assert summary_data["scan_proves_safe"] is False

    # 3. List flag with JSON
    res_list = subprocess.run(
        [sys.executable, str(cli_path), "--list", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    list_data = json.loads(res_list.stdout)
    assert "items" in list_data
    assert list_data["scan_proves_safe"] is False

    # 4. Get flag with JSON
    res_get = subprocess.run(
        [sys.executable, str(cli_path), "--get", "com.microsoft.VSCode", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    get_data = json.loads(res_get.stdout)
    assert get_data["app_id"] == "com.microsoft.VSCode"
    assert get_data["scan_proves_safe"] is False
