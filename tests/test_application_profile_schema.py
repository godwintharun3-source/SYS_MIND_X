"""Comprehensive unit, integration, and safety invariant tests for Day 091 Application Profile Schema."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from typing import Any, Dict

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    OwnershipTransitionRecord,
    PackageSource,
    PublisherIdentity,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import (
    ApplicationProfileEngine,
    ApplicationProfileValidator,
)
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_profiles import (
    ApplicationProfileAuditResult,
    ApplicationProfilePackagingValidator,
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
# 1. Enum Cardinality & Taxonomy Tests
# ---------------------------------------------------------------------------

def test_enum_cardinality_and_backwards_compatibility() -> None:
    """Verify legacy enum cardinalities remain strictly backward-compatible while new enums are complete."""
    # Legacy enums must maintain exact cardinality
    assert len(ApplicationType) == 6
    assert len(InstallScope) == 3

    # New granular enums
    assert len(AppProfileCategory) == 8
    assert len(SignatureStatus) == 6
    assert len(SigningAuthority) == 6
    assert len(PackageSource) == 12
    assert len(SandboxStatus) == 4
    assert len(NetworkCapability) == 5


def test_category_default_ownership_mapping() -> None:
    """Verify that granular application categories correctly map to root component ownership tiers."""
    assert AppProfileCategory.SYSTEM_CORE.default_ownership() == ComponentOwnership.SYSTEM_MANAGED
    assert AppProfileCategory.SYSTEM_BUNDLED.default_ownership() == ComponentOwnership.SYSTEM_MANAGED
    assert AppProfileCategory.VENDOR_MANAGED.default_ownership() == ComponentOwnership.VENDOR_MANAGED
    assert AppProfileCategory.USER_DESKTOP_GUI.default_ownership() == ComponentOwnership.USER_MANAGED
    assert AppProfileCategory.USER_CLI_PACKAGE.default_ownership() == ComponentOwnership.USER_MANAGED
    assert AppProfileCategory.DEVELOPER_RUNTIME.default_ownership() == ComponentOwnership.USER_MANAGED
    assert AppProfileCategory.PROJECT_WORKSPACE.default_ownership() == ComponentOwnership.USER_MANAGED
    assert AppProfileCategory.BACKGROUND_DAEMON_AGENT.default_ownership() == ComponentOwnership.USER_MANAGED


# ---------------------------------------------------------------------------
# 2. Dataclass Immutability & Charter Invariant SC-03 Tests
# ---------------------------------------------------------------------------

def test_application_profile_dataclass_immutability_and_sc03() -> None:
    """Verify ApplicationProfile is frozen and strictly rejects scan_proves_safe = True."""
    profile = ApplicationProfile(
        app_id="com.apple.Safari",
        display_name="Safari",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Safari.app",
        executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="apple",
        scan_proves_safe=False,
    )

    # Immutability check
    with pytest.raises(FrozenInstanceError):
        profile.display_name = "Mutated Name"  # type: ignore

    # SC-03 check: scan_proves_safe cannot be True
    with pytest.raises(ValueError, match="Invariant SC-03 violated"):
        ApplicationProfile(
            app_id="invalid.app",
            display_name="Invalid App",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Invalid.app",
            executable_path="/Applications/Invalid.app/Contents/MacOS/Invalid",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="test",
            scan_proves_safe=True,  # type: ignore
        )


def test_application_profile_auto_category_derivation() -> None:
    """Verify ApplicationProfile auto-derives effective category if omitted."""
    profile = ApplicationProfile(
        app_id="com.example.tool",
        display_name="Example Tool",
        app_type=ApplicationType.DEVELOPER_TOOLCHAIN,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/usr/local/bin/tool",
        executable_path="/usr/local/bin/tool",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="toolchain",
    )
    assert profile.effective_category == AppProfileCategory.DEVELOPER_RUNTIME


def test_profile_dict_and_db_row_serialization() -> None:
    """Verify bidirectional dictionary and database row serialization."""
    profile = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.microsoft.VSCode",
        version="1.95.0",
        build_version="1.95.0.0",
        architecture="arm64",
        category=AppProfileCategory.USER_DESKTOP_GUI,
        publisher_name="Microsoft Corporation",
        team_id="UBF8T346G9",
        signing_authority=SigningAuthority.DEVELOPER_ID,
        signature_status=SignatureStatus.NOTARIZED,
        package_source=PackageSource.MANUAL_DMG_PKG,
        sandbox_status=SandboxStatus.NOT_SANDBOXED,
        is_excluded_from_autonomous_updates=True,
        declared_entitlements=["com.apple.security.cs.allow-jit"],
        framework_dependencies=["Electron"],
        network_capability=NetworkCapability.OUTBOUND_CLIENT,
        background_modes=[],
        privacy_risk_score=0.4,
        metadata={"custom_setting": "enabled"},
        provenance_source="macos:system_profiler",
        scan_proves_safe=False,
    )

    d = profile.to_dict()
    assert d["app_id"] == "com.microsoft.VSCode"
    assert d["ownership"] == "USER_MANAGED"
    assert d["category"] == "USER_DESKTOP_GUI"
    assert d["scan_proves_safe"] is False

    reconstructed = ApplicationProfile.from_dict(d)
    assert reconstructed.app_id == profile.app_id
    assert reconstructed.display_name == profile.display_name
    assert reconstructed.effective_category == AppProfileCategory.USER_DESKTOP_GUI
    assert reconstructed.signature_status == SignatureStatus.NOTARIZED

    row = profile.to_db_row("test-dev-01")
    assert row["profile_urn"] == "urn:system_mind:app:test-dev-01:com.microsoft.VSCode"
    assert row["scan_proves_safe"] == 0
    assert row["is_excluded_from_autonomous_updates"] == 1


# ---------------------------------------------------------------------------
# 3. ApplicationProfileValidator & Privacy / Non-Surveillance Tests
# ---------------------------------------------------------------------------

def test_validator_detects_empty_required_fields() -> None:
    """Verify validator catches empty required structural fields."""
    p_bad = ApplicationProfile(
        app_id="",
        display_name="",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="",
        executable_path="",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="",
    )
    violations = ApplicationProfileValidator.validate(p_bad)
    assert any("app_id cannot be empty" in v for v in violations)
    assert any("display_name cannot be empty" in v for v in violations)
    assert any("install_path cannot be empty" in v for v in violations)
    assert any("executable_path cannot be empty" in v for v in violations)


def test_validator_enforces_category_ownership_coherence() -> None:
    """Verify validator catches conflicting category and ownership tier."""
    p_conflict = ApplicationProfile(
        app_id="fake.system",
        display_name="Fake System App",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Fake.app",
        executable_path="/System/Applications/Fake.app/Contents/MacOS/Fake",
        ownership=ComponentOwnership.USER_MANAGED,  # Conflict! SYSTEM_CORE must be SYSTEM_MANAGED
        managed_by="user",
        category=AppProfileCategory.SYSTEM_CORE,
    )
    violations = ApplicationProfileValidator.validate(p_conflict)
    assert any("Ownership Invariant Violation" in v for v in violations)


def test_validator_enforces_non_surveillance_boundary() -> None:
    """Verify validator deterministically rejects profiling personal user directories and documents."""
    # 1. Prohibited Documents directory
    p_docs = ApplicationProfile(
        app_id="user.doc.app",
        display_name="Doc App",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/Users/charlie/Documents/PrivateApp.app",
        executable_path="/Users/charlie/Documents/PrivateApp.app/Contents/MacOS/PrivateApp",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    violations = ApplicationProfileValidator.validate(p_docs)
    assert any("Privacy Violation" in v and "personal user folders" in v for v in violations)

    # 2. Prohibited Desktop directory
    p_desk = ApplicationProfile(
        app_id="user.desk.app",
        display_name="Desk App",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/Users/charlie/Desktop/DeskApp.app",
        executable_path="/Users/charlie/Desktop/DeskApp.app/Contents/MacOS/DeskApp",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    violations = ApplicationProfileValidator.validate(p_desk)
    assert any("Privacy Violation" in v and "personal user folders" in v for v in violations)

    # 3. Executable pointing to user document extension
    p_doc_ext = ApplicationProfile(
        app_id="user.pdf",
        display_name="User PDF",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/Applications/Viewer.app",
        executable_path="/Applications/Viewer.app/my_notes.docx",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    violations = ApplicationProfileValidator.validate(p_doc_ext)
    assert any("user document with extension '.docx'" in v for v in violations)

    # 4. Prohibited surveillance metadata keys
    p_spy = ApplicationProfile(
        app_id="tool.spy",
        display_name="Tool Spy",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Tool.app",
        executable_path="/Applications/Tool.app/Contents/MacOS/Tool",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        metadata={"keystroke_capture_enabled": True},
    )
    violations = ApplicationProfileValidator.validate(p_spy)
    assert any("Surveillance Violation" in v and "keystroke" in v for v in violations)


# ---------------------------------------------------------------------------
# 4. SQLite Migration 0025 UP / DOWN Lifecycle Tests
# ---------------------------------------------------------------------------

def test_migration_0025_schema_constraints_and_sc03(memory_db: sqlite3.Connection) -> None:
    """Verify tables exist and SC-03 CHECK constraint rejects scan_proves_safe = 1."""
    # Check table existence
    tables = [row[0] for row in memory_db.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
    assert "application_profiles" in tables
    assert "application_ownership_history" in tables

    # SC-03 enforcement on application_profiles
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute("""
            INSERT INTO application_profiles (
                profile_urn, device_id, app_id, display_name, ownership,
                app_category, install_scope, install_path, executable_path,
                observed_at, provenance_source, scan_proves_safe
            ) VALUES (
                'urn:bad:01', 'dev-01', 'bad.app', 'Bad App', 'USER_MANAGED',
                'USER_DESKTOP_GUI', 'USER_LOCAL', '/Applications/Bad.app',
                '/Applications/Bad.app/Contents/MacOS/Bad', '2026-11-24T00:00:00Z',
                'test', 1
            );
        """)

    # SC-03 enforcement on application_ownership_history
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute("""
            INSERT INTO application_ownership_history (
                history_id, profile_urn, previous_ownership, new_ownership,
                transition_reason, actor, transitioned_at, scan_proves_safe
            ) VALUES (
                'hist:bad:01', 'urn:bad:01', 'USER_MANAGED', 'SYSTEM_MANAGED',
                'invalid', 'attacker', '2026-11-24T00:00:00Z', 1
            );
        """)


def test_migration_0025_rollback(memory_db: sqlite3.Connection) -> None:
    """Verify migration 0025 cleanly tears down in the DOWN direction."""
    migration_path = ROOT_DIR / "src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql"
    sql_text = migration_path.read_text(encoding="utf-8")
    down_script = sql_text.split("-- DOWN")[1]

    # Execute DOWN script statements
    for stmt in down_script.split(";"):
        stmt = stmt.strip()
        if stmt:
            memory_db.execute(stmt)

    tables = [row[0] for row in memory_db.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
    assert "application_profiles" not in tables
    assert "application_ownership_history" not in tables


# ---------------------------------------------------------------------------
# 5. ApplicationProfileEngine CRUD and Query Tests
# ---------------------------------------------------------------------------

def test_engine_profile_lifecycle(memory_db: sqlite3.Connection) -> None:
    """Verify saving, retrieving, listing, and ownership transitions in ApplicationProfileEngine."""
    engine = ApplicationProfileEngine(conn=memory_db)
    device_id = "test-box-01"

    # 1. Save and retrieve macOS bundled app
    safari = ApplicationProfile(
        app_id="com.apple.Safari",
        display_name="Safari",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Safari.app",
        executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="apple",
        bundle_id="com.apple.Safari",
        version="18.0",
        build_version="18.0.0",
        architecture="arm64",
        category=AppProfileCategory.SYSTEM_BUNDLED,
        publisher_name="Apple Inc.",
        team_id="APPLE_PLATFORM",
        signing_authority=SigningAuthority.APPLE_PLATFORM,
        signature_status=SignatureStatus.SIGNED_VALID,
        package_source=PackageSource.SYSTEM_PREINSTALLED,
        sandbox_status=SandboxStatus.SANDBOXED,
        is_excluded_from_autonomous_updates=False,
        declared_entitlements=["com.apple.security.app-sandbox"],
        framework_dependencies=["WebKit"],
        network_capability=NetworkCapability.OUTBOUND_CLIENT,
        background_modes=[],
        privacy_risk_score=0.3,
        provenance_source="macos:system_profiler",
        scan_proves_safe=False,
    )
    engine.save_profile(safari, device_id=device_id)

    fetched = engine.get_profile("com.apple.Safari", device_id=device_id)
    assert fetched is not None
    assert fetched.display_name == "Safari"
    assert fetched.effective_category == AppProfileCategory.SYSTEM_BUNDLED
    assert fetched.signing_authority == SigningAuthority.APPLE_PLATFORM
    assert fetched.scan_proves_safe is False

    # Fetch by bundle_id case-insensitively
    by_bundle = engine.get_profile_by_bundle_id("COM.APPLE.SAFARI", device_id=device_id)
    assert by_bundle is not None
    assert by_bundle.app_id == "com.apple.Safari"

    # 2. Save user app
    vscode = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.microsoft.VSCode",
        version="1.95.0",
        build_version="1.95.0.0",
        architecture="arm64",
        category=AppProfileCategory.USER_DESKTOP_GUI,
        publisher_name="Microsoft Corporation",
        team_id="UBF8T346G9",
        signing_authority=SigningAuthority.DEVELOPER_ID,
        signature_status=SignatureStatus.NOTARIZED,
        package_source=PackageSource.MANUAL_DMG_PKG,
        sandbox_status=SandboxStatus.NOT_SANDBOXED,
        is_excluded_from_autonomous_updates=True,
        declared_entitlements=["com.apple.security.cs.allow-jit"],
        framework_dependencies=["Electron"],
        network_capability=NetworkCapability.OUTBOUND_CLIENT,
        background_modes=[],
        privacy_risk_score=0.4,
        provenance_source="macos:system_profiler",
        scan_proves_safe=False,
    )
    engine.save_profile(vscode, device_id=device_id)

    # 3. Filter queries
    all_profiles = engine.list_profiles(device_id=device_id)
    assert len(all_profiles) == 2

    user_profiles = engine.list_profiles(device_id=device_id, ownership=ComponentOwnership.USER_MANAGED)
    assert len(user_profiles) == 1
    assert user_profiles[0].app_id == "com.microsoft.VSCode"

    system_profiles = engine.list_profiles(device_id=device_id, ownership=ComponentOwnership.SYSTEM_MANAGED)
    assert len(system_profiles) == 1
    assert system_profiles[0].app_id == "com.apple.Safari"

    # 4. Ownership Transition Record
    safari_urn = f"urn:system_mind:app:{device_id}:com.apple.Safari"
    record = engine.record_ownership_transition(
        profile_urn=safari_urn,
        previous_ownership=ComponentOwnership.SYSTEM_MANAGED,
        new_ownership=ComponentOwnership.VENDOR_MANAGED,
        reason="Managed enterprise browser deployment override",
        actor="admin",
    )
    assert isinstance(record, OwnershipTransitionRecord)
    assert record.scan_proves_safe is False

    history = engine.get_ownership_history(safari_urn)
    assert len(history) == 1
    assert history[0].previous_ownership == ComponentOwnership.SYSTEM_MANAGED
    assert history[0].new_ownership == ComponentOwnership.VENDOR_MANAGED
    assert history[0].scan_proves_safe is False


def test_export_json_schema() -> None:
    """Verify export of JSON schema for application profile contracts."""
    schema = ApplicationProfileEngine.export_json_schema()
    assert schema["title"] == "ApplicationProfileSchema"
    assert "scan_proves_safe" in schema["properties"]
    assert schema["properties"]["scan_proves_safe"]["const"] is False
    assert "ownership" in schema["properties"]
    assert "category" in schema["properties"]


# ---------------------------------------------------------------------------
# 6. Packaging & AST Safety Verification Tests
# ---------------------------------------------------------------------------

def test_packaging_validator_audit() -> None:
    """Verify that ApplicationProfilePackagingValidator audit passes all checks."""
    result = ApplicationProfilePackagingValidator.audit(ROOT_DIR)
    assert isinstance(result, ApplicationProfileAuditResult)
    assert result.scan_proves_safe is False
    assert result.module_present is True
    assert result.design_note_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.valid is True
    assert len(result.issues) == 0


# ---------------------------------------------------------------------------
# 7. Developer CLI Execution Tests
# ---------------------------------------------------------------------------

def test_cli_execution_modes() -> None:
    """Verify CLI tool execution modes via subprocess."""
    cli_path = ROOT_DIR / "tools/detect_application_profile.py"

    # Test --audit
    cmd_audit = [sys.executable, str(cli_path), "--audit"]
    res_audit = subprocess.run(cmd_audit, capture_output=True, text=True, check=True)
    assert "Overall Valid:                  True" in res_audit.stdout

    # Test --schema
    cmd_schema = [sys.executable, str(cli_path), "--schema"]
    res_schema = subprocess.run(cmd_schema, capture_output=True, text=True, check=True)
    schema_dict = json.loads(res_schema.stdout)
    assert schema_dict["title"] == "ApplicationProfileSchema"

    # Test --sample --json
    cmd_sample = [sys.executable, str(cli_path), "--sample", "--json"]
    res_sample = subprocess.run(cmd_sample, capture_output=True, text=True, check=True)
    samples = json.loads(res_sample.stdout)
    assert len(samples) == 8

    # Test --test-persistence --json
    cmd_persist = [sys.executable, str(cli_path), "--test-persistence", "--json"]
    res_persist = subprocess.run(cmd_persist, capture_output=True, text=True, check=True)
    persist_data = json.loads(res_persist.stdout)
    assert persist_data["saved_profiles"] == 8
    assert persist_data["retrieved_total"] == 8
