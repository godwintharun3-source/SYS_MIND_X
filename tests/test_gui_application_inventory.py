"""Comprehensive unit, integration, and safety invariant tests for Day 092 GUI Application Inventory."""

from __future__ import annotations

import json
from pathlib import Path
import plistlib
import sqlite3
import struct
import subprocess
import sys
import tempfile
from typing import Any, Dict

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent

from system_mind.applications.gui_inventory import (
    GuiAppInventoryCollector,
    GuiAppInventoryDelta,
    GuiAppInventoryResult,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.gui_application_inventory import (
    GuiApplicationInventoryAuditResult,
    GuiApplicationInventoryValidator,
)


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database migrated up to 0025."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(DatabaseConfig(db_path=":memory:"))
    migrator.apply_all(conn=conn)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# 1. Mock Mode & Inventory Result Model Tests
# ---------------------------------------------------------------------------

def test_gui_inventory_mock_mode() -> None:
    """Verify GUI application inventory detection in mock platform mode."""
    res = GuiAppInventoryCollector.scan(mock=True)

    assert isinstance(res, GuiAppInventoryResult)
    assert res.collection_method == "MOCK_PLATFORM_ADAPTER"
    assert res.total_count == 7
    assert res.system_managed_count == 3
    assert res.vendor_managed_count == 1
    assert res.user_managed_count == 3
    assert len(res.profiles) == 7
    assert res.scan_proves_safe is False

    # Check lookups
    finder = res.find_by_bundle_id("com.apple.finder")
    assert finder is not None
    assert finder.display_name == "Finder"
    assert finder.ownership == ComponentOwnership.SYSTEM_MANAGED
    assert finder.effective_category == AppProfileCategory.SYSTEM_CORE
    assert finder.sandbox_status == SandboxStatus.SANDBOXED

    safari = res.find_by_name("Safari")
    assert safari is not None
    assert safari.bundle_id == "com.apple.Safari"
    assert safari.effective_category == AppProfileCategory.SYSTEM_BUNDLED

    teams = res.find_by_bundle_id("com.microsoft.teams2")
    assert teams is not None
    assert teams.ownership == ComponentOwnership.VENDOR_MANAGED
    assert teams.effective_category == AppProfileCategory.VENDOR_MANAGED

    vscode = res.find_by_bundle_id("com.microsoft.VSCode")
    assert vscode is not None
    assert vscode.ownership == ComponentOwnership.USER_MANAGED
    assert vscode.effective_category == AppProfileCategory.USER_DESKTOP_GUI
    assert vscode.is_excluded_from_autonomous_updates is True


def test_gui_inventory_charter_invariant_sc03() -> None:
    """Verify Charter Invariant SC-03: scan_proves_safe cannot be True."""
    with pytest.raises(ValueError, match="Charter Invariant Violation"):
        GuiAppInventoryResult(
            collection_timestamp="2026-11-24T00:00:00Z",
            collection_method="TEST",
            host_platform="macOS",
            scan_proves_safe=True,  # type: ignore
        )


def test_gui_inventory_filtering_and_serialization() -> None:
    """Verify filter helpers and dictionary serialization."""
    res = GuiAppInventoryCollector.scan(mock=True)

    sys_apps = res.filter_by_ownership(ComponentOwnership.SYSTEM_MANAGED)
    assert len(sys_apps) == 3

    user_apps = res.filter_by_ownership(ComponentOwnership.USER_MANAGED)
    assert len(user_apps) == 3

    core_apps = res.filter_by_category(AppProfileCategory.SYSTEM_CORE)
    assert len(core_apps) == 1
    assert core_apps[0].display_name == "Finder"

    d = res.to_dict()
    assert d["total_count"] == 7
    assert d["scan_proves_safe"] is False
    assert len(d["profiles"]) == 7


# ---------------------------------------------------------------------------
# 2. Bundle Parsing & Introspection Tests
# ---------------------------------------------------------------------------

def test_scan_single_bundle_synthetic(tmp_path: Path) -> None:
    """Verify safe parsing and attribute extraction from a synthetic .app bundle."""
    bundle_dir = tmp_path / "DemoApp.app"
    contents_dir = bundle_dir / "Contents"
    macos_dir = contents_dir / "MacOS"
    macos_dir.mkdir(parents=True)

    # Executable binary
    exec_file = macos_dir / "DemoApp"
    exec_file.write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x02")  # Universal Mach-O fat binary

    # Info.plist
    plist_data = {
        "CFBundleIdentifier": "com.developer.DemoApp",
        "CFBundleDisplayName": "Demo Application",
        "CFBundleShortVersionString": "2.5.1",
        "CFBundleVersion": "251",
        "CFBundleExecutable": "DemoApp",
    }
    plist_file = contents_dir / "Info.plist"
    with open(plist_file, "wb") as fp:
        plistlib.dump(plist_data, fp)

    profile = GuiAppInventoryCollector.scan_single_bundle(bundle_dir)
    assert profile is not None
    assert profile.app_id == "com.developer.DemoApp"
    assert profile.display_name == "Demo Application"
    assert profile.version == "2.5.1"
    assert profile.build_version == "251"
    assert profile.architecture == "universal"
    assert profile.package_source == PackageSource.MANUAL_DMG_PKG
    assert profile.ownership == ComponentOwnership.USER_MANAGED
    assert profile.is_excluded_from_autonomous_updates is True
    assert profile.scan_proves_safe is False


def test_scan_single_bundle_mas_receipt_detection(tmp_path: Path) -> None:
    """Verify Mac App Store provenance and sandbox detection via _MASReceipt."""
    bundle_dir = tmp_path / "StoreApp.app"
    contents_dir = bundle_dir / "Contents"
    receipt_dir = contents_dir / "_MASReceipt"
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "receipt").write_bytes(b"MOCK_RECEIPT_BYTES")

    plist_data = {
        "CFBundleIdentifier": "com.vendor.StoreApp",
        "CFBundleName": "StoreApp",
        "CFBundleShortVersionString": "1.0",
        "CFBundleExecutable": "StoreApp",
    }
    plist_file = contents_dir / "Info.plist"
    with open(plist_file, "wb") as fp:
        plistlib.dump(plist_data, fp)

    profile = GuiAppInventoryCollector.scan_single_bundle(bundle_dir)
    assert profile is not None
    assert profile.package_source == PackageSource.MAC_APP_STORE
    assert profile.sandbox_status == SandboxStatus.SANDBOXED
    assert "com.apple.security.app-sandbox" in profile.declared_entitlements


def test_scan_single_bundle_corrupt_or_invalid(tmp_path: Path) -> None:
    """Verify robust handling of corrupt or invalid application bundles."""
    # 1. Non-directory file ending in .app
    fake_file = tmp_path / "Fake.app"
    fake_file.write_text("not a directory")
    assert GuiAppInventoryCollector.scan_single_bundle(fake_file) is None

    # 2. Directory without .app extension
    not_app = tmp_path / "NotApp"
    not_app.mkdir()
    assert GuiAppInventoryCollector.scan_single_bundle(not_app) is None

    # 3. .app directory missing Contents/Info.plist
    empty_app = tmp_path / "Empty.app"
    empty_app.mkdir()
    assert GuiAppInventoryCollector.scan_single_bundle(empty_app) is None

    # 4. Corrupt Info.plist bytes
    corrupt_app = tmp_path / "Corrupt.app"
    (corrupt_app / "Contents").mkdir(parents=True)
    (corrupt_app / "Contents" / "Info.plist").write_bytes(b"INVALID_NOT_A_PLIST")
    assert GuiAppInventoryCollector.scan_single_bundle(corrupt_app) is None


# ---------------------------------------------------------------------------
# 3. Binary Architecture Detection Tests
# ---------------------------------------------------------------------------

def test_detect_architecture_mach_o(tmp_path: Path) -> None:
    """Verify Mach-O binary architecture detection for arm64, x86_64, and universal."""
    # 1. Universal binary: 0xcafebabe
    uni_file = tmp_path / "bin_universal"
    uni_file.write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x02")
    assert GuiAppInventoryCollector.detect_architecture(uni_file) == "universal"

    # 2. 64-bit Mach-O arm64 (0xcffaedfe + cpu_type 0x0100000c)
    arm_file = tmp_path / "bin_arm64"
    arm_header = b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000c)
    arm_file.write_bytes(arm_header)
    assert GuiAppInventoryCollector.detect_architecture(arm_file) == "arm64"

    # 3. 64-bit Mach-O x86_64 (0xcffaedfe + cpu_type 0x01000007)
    x86_file = tmp_path / "bin_x86"
    x86_header = b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x01000007)
    x86_file.write_bytes(x86_header)
    assert GuiAppInventoryCollector.detect_architecture(x86_file) == "x86_64"

    # 4. None / missing file fallback
    assert GuiAppInventoryCollector.detect_architecture(None) in ("arm64", "x86_64")


# ---------------------------------------------------------------------------
# 4. Incremental Delta Tracking Tests
# ---------------------------------------------------------------------------

def test_inventory_delta_computation() -> None:
    """Verify detection of added, updated, removed, and unchanged applications."""
    baseline = GuiAppInventoryCollector.get_mock_inventory()

    # Create current state: remove 1 (Terminal), update 1 (VS Code), add 1 (Firefox)
    current = [p for p in baseline if p.app_id != "com.apple.Terminal"]

    # Update VS Code version
    vscode_orig = next(p for p in current if p.app_id == "com.microsoft.VSCode")
    current.remove(vscode_orig)
    current.append(ApplicationProfile(
        app_id=vscode_orig.app_id,
        display_name=vscode_orig.display_name,
        app_type=vscode_orig.app_type,
        install_scope=vscode_orig.install_scope,
        install_path=vscode_orig.install_path,
        executable_path=vscode_orig.executable_path,
        ownership=vscode_orig.ownership,
        managed_by=vscode_orig.managed_by,
        bundle_id=vscode_orig.bundle_id,
        version="1.96.0",  # Upgraded
        build_version="1.96.0.0",
        architecture=vscode_orig.architecture,
        category=vscode_orig.category,
        publisher_name=vscode_orig.publisher_name,
        team_id=vscode_orig.team_id,
        signing_authority=vscode_orig.signing_authority,
        signature_status=vscode_orig.signature_status,
        package_source=vscode_orig.package_source,
        sandbox_status=vscode_orig.sandbox_status,
        scan_proves_safe=False,
    ))

    # Add Firefox
    current.append(ApplicationProfile(
        app_id="org.mozilla.firefox",
        display_name="Firefox",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Firefox.app",
        executable_path="/Applications/Firefox.app/Contents/MacOS/firefox",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by=PackageSource.MANUAL_DMG_PKG.value,
        bundle_id="org.mozilla.firefox",
        version="132.0",
        scan_proves_safe=False,
    ))

    delta = GuiAppInventoryCollector.compute_deltas(baseline, current)
    assert isinstance(delta, GuiAppInventoryDelta)
    assert len(delta.added) == 1
    assert delta.added[0].bundle_id == "org.mozilla.firefox"

    assert len(delta.updated) == 1
    assert delta.updated[0].bundle_id == "com.microsoft.VSCode"
    assert delta.updated[0].version == "1.96.0"

    assert len(delta.removed) == 1
    assert delta.removed[0].bundle_id == "com.apple.Terminal"

    assert delta.unchanged_count == 5
    assert delta.scan_proves_safe is False

    d = delta.to_dict()
    assert d["added_count"] == 1
    assert d["updated_count"] == 1
    assert d["removed_count"] == 1
    assert d["unchanged_count"] == 5


# ---------------------------------------------------------------------------
# 5. SQLite Database Persistence Tests (Migration 0025)
# ---------------------------------------------------------------------------

def test_persist_to_database_integration(memory_db: sqlite3.Connection) -> None:
    """Verify persisting discovered application inventory into migration 0025 application_profiles table."""
    engine = ApplicationProfileEngine(conn=memory_db)
    res = GuiAppInventoryCollector.scan(mock=True)

    persisted = GuiAppInventoryCollector.persist_to_database(
        engine=engine,
        device_id="test-box-day92",
        profiles=res.profiles,
    )
    assert persisted == 7

    # Retrieve and verify from SQLite
    all_profiles = engine.list_profiles(device_id="test-box-day92")
    assert len(all_profiles) == 7

    user_managed = engine.list_profiles(device_id="test-box-day92", ownership=ComponentOwnership.USER_MANAGED)
    assert len(user_managed) == 3

    sys_managed = engine.list_profiles(device_id="test-box-day92", ownership=ComponentOwnership.SYSTEM_MANAGED)
    assert len(sys_managed) == 3

    # Verify SC-03 invariant in DB
    cursor = memory_db.execute("SELECT scan_proves_safe FROM application_profiles WHERE device_id = ?", ("test-box-day92",))
    for row in cursor.fetchall():
        assert row[0] == 0


# ---------------------------------------------------------------------------
# 6. Privacy & Non-Surveillance Boundary Tests
# ---------------------------------------------------------------------------

def test_non_surveillance_boundary_omits_forbidden_roots() -> None:
    """Verify that default search roots do not include personal user document or secret folders."""
    forbidden_tokens = ["documents", "desktop", "downloads", ".ssh", ".aws", ".gnupg"]
    for root in GuiAppInventoryCollector.DEFAULT_SEARCH_ROOTS:
        root_str = str(root).lower()
        for token in forbidden_tokens:
            assert f"/{token}" not in root_str
            assert f"\\{token}" not in root_str


# ---------------------------------------------------------------------------
# 7. Packaging Validator & CLI Execution Tests
# ---------------------------------------------------------------------------

def test_packaging_validator_audit() -> None:
    """Verify that GuiApplicationInventoryValidator audit passes all checks."""
    result = GuiApplicationInventoryValidator.audit(ROOT_DIR)
    assert isinstance(result, GuiApplicationInventoryAuditResult)
    assert result.scan_proves_safe is False
    assert result.module_present is True
    assert result.design_note_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.valid is True
    assert len(result.issues) == 0


def test_cli_execution_modes() -> None:
    """Verify CLI tool execution modes via subprocess."""
    cli_path = ROOT_DIR / "tools/detect_gui_applications.py"

    # 1. Test --audit
    cmd_audit = [sys.executable, str(cli_path), "--audit"]
    res_audit = subprocess.run(cmd_audit, capture_output=True, text=True, check=True)
    assert "Overall Valid:                  True" in res_audit.stdout

    # 2. Test --scan --mock --json
    cmd_scan = [sys.executable, str(cli_path), "--scan", "--mock", "--json"]
    res_scan = subprocess.run(cmd_scan, capture_output=True, text=True, check=True)
    scan_dict = json.loads(res_scan.stdout)
    assert scan_dict["total_count"] == 7
    assert scan_dict["collection_method"] == "MOCK_PLATFORM_ADAPTER"

    # 3. Test --delta --json
    cmd_delta = [sys.executable, str(cli_path), "--delta", "--json"]
    res_delta = subprocess.run(cmd_delta, capture_output=True, text=True, check=True)
    delta_dict = json.loads(res_delta.stdout)
    assert delta_dict["added_count"] == 1
    assert delta_dict["updated_count"] == 1
    assert delta_dict["removed_count"] == 1
