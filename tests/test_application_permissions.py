"""Automated test suite for Day 100: Application Permissions and Entitlements.

Verifies:
- Entitlement classification and Hardened Runtime exception detection
- Info.plist privacy usage description extraction
- Migration 0031 schema, indexes, cascade deletion, and rollback to 30
- Aggregated view v_application_permission_summary metrics
- Charter safety invariants:
  - SC-01: Zero ambient shell authority (AST analysis)
  - SC-02: Component ownership sovereignty protection (autonomous mutation blocked)
  - SC-03: Universal 'scan_proves_safe = False' enforcement
  - SC-04: Non-surveillance privacy boundary rejection
- ApplicationProfileEngine helper integration
- Developer CLI tool and packaging audit validation
"""

from __future__ import annotations

import ast
from pathlib import Path
import plistlib
import sqlite3
import tempfile
from typing import Any, Dict, List
import uuid

import pytest

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.permission_recorder import (
    ApplicationPermissionEntry,
    ApplicationPermissionRecorder,
    ApplicationPermissionSummary,
    AuthorizationStatus,
    PermissionCategory,
    PermissionType,
    validate_privacy_boundary,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_permissions import (
    ApplicationPermissionAuditResult,
    ApplicationPermissionValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database with all migrations applied through 0031."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


@pytest.fixture
def sample_profile(memory_db: sqlite3.Connection) -> ApplicationProfile:
    """Fixture creating and saving a test ApplicationProfile."""
    profile = ApplicationProfile(
        app_id="com.example.photoviewer",
        display_name="Photo Viewer Pro",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/PhotoViewer.app",
        executable_path="/Applications/PhotoViewer.app/Contents/MacOS/PhotoViewer",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="system",
        category=AppProfileCategory.USER_DESKTOP_GUI,
    )
    engine = ApplicationProfileEngine(db_path=":memory:")
    # Replace internal connection with fixture connection
    engine._conn = memory_db
    engine.save_profile(profile)
    return profile


class TestApplicationPermissions:
    """Test suite verifying Day 100 application permission and entitlement recording."""

    def test_permission_type_and_category_enums(self) -> None:
        """Verifies enum values and integrity for PermissionType and PermissionCategory."""
        assert PermissionType.ENTITLEMENT.value == "ENTITLEMENT"
        assert PermissionType.PRIVACY_USAGE_DESCRIPTION.value == "PRIVACY_USAGE_DESCRIPTION"
        assert PermissionType.TCC_AUTHORIZATION.value == "TCC_AUTHORIZATION"

        expected_cats = {
            "SANDBOX",
            "HARDENED_RUNTIME",
            "NETWORK",
            "PRIVACY_CAMERA",
            "PRIVACY_MICROPHONE",
            "PRIVACY_LOCATION",
            "PRIVACY_FILES",
            "PRIVACY_MEDIA",
            "AUTOMATION_CONTROL",
            "INPUT_MONITORING",
            "SYSTEM_ADMINISTRATION",
            "OTHER",
        }
        actual_cats = {c.value for c in PermissionCategory}
        assert expected_cats == actual_cats

    def test_authorization_status_enum(self) -> None:
        """Verifies AuthorizationStatus enum states."""
        expected_statuses = {"DECLARED", "GRANTED", "DENIED", "NOT_DETERMINED", "RESTRICTED", "UNKNOWN"}
        actual_statuses = {s.value for s in AuthorizationStatus}
        assert expected_statuses == actual_statuses

    def test_permission_entry_creation_and_to_dict(self) -> None:
        """Verifies ApplicationPermissionEntry creation, constraints, and serialization."""
        entry = ApplicationPermissionEntry(
            entry_id="test-entry-1",
            profile_urn="urn:app:test",
            app_id="test.app",
            permission_type=PermissionType.ENTITLEMENT,
            identifier="com.apple.security.app-sandbox",
            category=PermissionCategory.SANDBOX,
            display_name="App Sandbox",
            declared_description="Enables App Sandbox containment",
            authorization_status=AuthorizationStatus.DECLARED,
            risk_weight=0.0,
            is_hardened_runtime_exception=False,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
        )
        d = entry.to_dict()
        assert d["entry_id"] == "test-entry-1"
        assert d["category"] == "SANDBOX"
        assert d["risk_weight"] == 0.0
        assert d["scan_proves_safe"] is False
        assert d["is_user_managed_protected"] is True

    def test_permission_summary_creation_and_to_dict(self) -> None:
        """Verifies ApplicationPermissionSummary creation and serialization."""
        summary = ApplicationPermissionSummary(
            profile_urn="urn:app:test",
            app_id="test.app",
            display_name="Test App",
            ownership="USER_MANAGED",
            app_category="USER_DESKTOP_GUI",
            total_entries_count=5,
            entitlements_count=3,
            privacy_descriptions_count=2,
            tcc_authorizations_count=0,
            is_sandboxed=True,
            hardened_runtime_exceptions_count=1,
            high_risk_entries_count=1,
            composite_permission_risk_score=24.5,
            scan_proves_safe=False,
        )
        d = summary.to_dict()
        assert d["total_entries_count"] == 5
        assert d["is_sandboxed"] is True
        assert d["composite_permission_risk_score"] == 24.5
        assert d["scan_proves_safe"] is False

    def test_charter_safety_sc03_scan_proves_safe_rejection(self) -> None:
        """Verifies Charter Invariant SC-03: scan_proves_safe MUST always be False."""
        with pytest.raises(ValueError, match="Invariant SC-03 violated"):
            ApplicationPermissionEntry(
                entry_id="illegal-entry",
                profile_urn="urn:app:test",
                app_id="test.app",
                permission_type=PermissionType.ENTITLEMENT,
                identifier="com.apple.security.app-sandbox",
                category=PermissionCategory.SANDBOX,
                display_name="App Sandbox",
                scan_proves_safe=True,  # VIOLATION
            )

        with pytest.raises(ValueError, match="Invariant SC-03 violated"):
            ApplicationPermissionSummary(
                profile_urn="urn:app:test",
                app_id="test.app",
                display_name="Test App",
                ownership="USER_MANAGED",
                app_category="USER_DESKTOP_GUI",
                total_entries_count=0,
                entitlements_count=0,
                privacy_descriptions_count=0,
                tcc_authorizations_count=0,
                is_sandboxed=False,
                hardened_runtime_exceptions_count=0,
                high_risk_entries_count=0,
                composite_permission_risk_score=0.0,
                scan_proves_safe=True,  # VIOLATION
            )

    def test_charter_safety_sc03_migration_check_constraint(self, memory_db: sqlite3.Connection) -> None:
        """Verifies database schema check constraint enforces scan_proves_safe = 0."""
        # Attempt to insert row with scan_proves_safe = 1
        query = """
        INSERT INTO application_permissions_and_entitlements (
            entry_id, profile_urn, app_id, permission_type, identifier,
            category, display_name, declared_description, authorization_status,
            risk_weight, is_hardened_runtime_exception, is_user_managed_protected,
            is_autonomous_mutation_allowed, observed_at, scan_proves_safe
        ) VALUES ('bad-id', 'urn:system_mind:app:default:test', 'test', 'ENTITLEMENT', 'test.key',
                  'SANDBOX', 'Test', '', 'DECLARED', 1.0, 0, 1, 0, '2026-11-24T00:00:00Z', 1);
        """
        with pytest.raises(sqlite3.IntegrityError):
            memory_db.execute(query)

    def test_charter_safety_sc04_non_surveillance_boundary(self) -> None:
        """Verifies Charter Invariant SC-04: privacy boundary rejects personal user directories."""
        home = Path.home()
        prohibited_paths = [
            home / "Documents" / "Confidential.docx",
            home / "Desktop" / "PrivateKey.pem",
            home / "Downloads" / "BankStatement.pdf",
            home / ".ssh" / "id_rsa",
            home / ".aws" / "credentials",
        ]
        for p in prohibited_paths:
            with pytest.raises(ValueError, match="Privacy Boundary Violation"):
                validate_privacy_boundary(p)

        # Allowed system & application paths
        allowed_paths = [
            Path("/Applications/Safari.app"),
            Path("/Library/Application Support"),
            Path("/System/Applications/Utilities/Terminal.app"),
        ]
        for p in allowed_paths:
            # Does not raise
            validate_privacy_boundary(p)

    def test_charter_safety_sc02_user_managed_sovereignty(self) -> None:
        """Verifies Charter Invariant SC-02: permissions of user/vendor applications cannot be altered autonomously."""
        # USER_MANAGED
        eval_user = ApplicationPermissionRecorder.evaluate_permission_protection(
            profile_urn="urn:app:user",
            ownership=ComponentOwnership.USER_MANAGED,
        )
        assert eval_user["is_user_managed_protected"] is True
        assert eval_user["is_autonomous_mutation_allowed"] is False
        assert "SC-02" in eval_user["protection_reason"]

        # VENDOR_MANAGED
        eval_vendor = ApplicationPermissionRecorder.evaluate_permission_protection(
            profile_urn="urn:app:vendor",
            ownership=ComponentOwnership.VENDOR_MANAGED,
        )
        assert eval_vendor["is_user_managed_protected"] is True
        assert eval_vendor["is_autonomous_mutation_allowed"] is False

        # SYSTEM_MANAGED: still False for safety (all mutations require human review)
        eval_sys = ApplicationPermissionRecorder.evaluate_permission_protection(
            profile_urn="urn:app:sys",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
        )
        assert eval_sys["is_user_managed_protected"] is False
        assert eval_sys["is_autonomous_mutation_allowed"] is False

    def test_charter_safety_sc01_zero_ambient_shell(self) -> None:
        """Verifies Charter Invariant SC-01: zero os.system or subprocess shell=True."""
        files = [
            ROOT_DIR / "src/system_mind/applications/permission_recorder.py",
            ROOT_DIR / "src/system_mind/packaging/application_permissions.py",
            ROOT_DIR / "tools/detect_application_permissions.py",
        ]
        for f in files:
            tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Attribute):
                        assert not (node.func.attr == "system" and getattr(node.func.value, "id", None) == "os")
                        if node.func.attr in ("run", "Popen", "call") and getattr(node.func.value, "id", None) == "subprocess":
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                                    assert kw.value.value is not True

    def test_classify_entitlement_known(self) -> None:
        """Verifies classification of standard macOS entitlements."""
        e_sandbox = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.app-sandbox", "urn:app:1", "app1"
        )
        assert e_sandbox.category == PermissionCategory.SANDBOX
        assert e_sandbox.risk_weight == 0.0
        assert not e_sandbox.is_hardened_runtime_exception

        e_net = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.network.client", "urn:app:1", "app1"
        )
        assert e_net.category == PermissionCategory.NETWORK
        assert e_net.risk_weight == 2.0

        e_cam = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.device.camera", "urn:app:1", "app1"
        )
        assert e_cam.category == PermissionCategory.PRIVACY_CAMERA
        assert e_cam.risk_weight == 6.0

    def test_classify_entitlement_hardened_runtime_exceptions(self) -> None:
        """Verifies classification of Hardened Runtime exception flags with high risk weights."""
        e_jit = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.cs.allow-jit", "urn:app:1", "app1"
        )
        assert e_jit.category == PermissionCategory.HARDENED_RUNTIME
        assert e_jit.is_hardened_runtime_exception is True
        assert e_jit.risk_weight >= 7.0

        e_novalidate = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.cs.disable-library-validation", "urn:app:1", "app1"
        )
        assert e_novalidate.category == PermissionCategory.HARDENED_RUNTIME
        assert e_novalidate.is_hardened_runtime_exception is True
        assert e_novalidate.risk_weight == 9.0

        e_unsigned = ApplicationPermissionRecorder.classify_entitlement(
            "com.apple.security.cs.allow-unsigned-executable-memory", "urn:app:1", "app1"
        )
        assert e_unsigned.is_hardened_runtime_exception is True
        assert e_unsigned.risk_weight == 8.5

    def test_classify_entitlement_unknown_fallback(self) -> None:
        """Verifies graceful classification of unrecognized entitlement keys."""
        e_custom = ApplicationPermissionRecorder.classify_entitlement(
            "com.vendor.custom-capability", "urn:app:1", "app1"
        )
        assert e_custom.category == PermissionCategory.OTHER
        assert e_custom.display_name == "Custom Capability"
        assert e_custom.risk_weight == 1.0

    def test_classify_usage_description_known(self) -> None:
        """Verifies classification of Info.plist privacy usage description keys."""
        u_cam = ApplicationPermissionRecorder.classify_usage_description(
            desc_key="NSCameraUsageDescription",
            text_content="App needs camera to take photos.",
            profile_urn="urn:app:1",
            app_id="app1",
        )
        assert u_cam.category == PermissionCategory.PRIVACY_CAMERA
        assert u_cam.permission_type == PermissionType.PRIVACY_USAGE_DESCRIPTION
        assert u_cam.declared_description == "App needs camera to take photos."
        assert u_cam.risk_weight == 6.0

        u_events = ApplicationPermissionRecorder.classify_usage_description(
            desc_key="NSAppleEventsUsageDescription",
            text_content="Scripting automation access",
            profile_urn="urn:app:1",
            app_id="app1",
        )
        assert u_events.category == PermissionCategory.AUTOMATION_CONTROL
        assert u_events.risk_weight == 7.5

    def test_extract_privacy_usage_descriptions_from_dict(self) -> None:
        """Verifies extraction of privacy usage descriptions from dictionary."""
        info_data = {
            "CFBundleIdentifier": "com.example.app",
            "CFBundleName": "Example App",
            "NSCameraUsageDescription": "Camera access for QR scanning.",
            "NSMicrophoneUsageDescription": "Microphone access for voice notes.",
            "NSLocationWhenInUseUsageDescription": "Location for geotagging.",
            "SomeOtherKey": "Irrelevant value",
        }
        entries = ApplicationPermissionRecorder.extract_privacy_usage_descriptions(
            info_plist_input=info_data,
            profile_urn="urn:app:ex",
            app_id="com.example.app",
        )
        assert len(entries) == 3
        cats = {e.category for e in entries}
        assert PermissionCategory.PRIVACY_CAMERA in cats
        assert PermissionCategory.PRIVACY_MICROPHONE in cats
        assert PermissionCategory.PRIVACY_LOCATION in cats

    def test_extract_privacy_usage_descriptions_from_plist_file(self) -> None:
        """Verifies extraction of privacy usage descriptions from serialized Info.plist on disk."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            bundle_dir = Path(tmp_dir) / "TestApp.app"
            contents_dir = bundle_dir / "Contents"
            contents_dir.mkdir(parents=True)
            plist_file = contents_dir / "Info.plist"

            data = {
                "CFBundleIdentifier": "com.test.app",
                "NSPhotoLibraryUsageDescription": "Access to view photo albums.",
                "NSAppleEventsUsageDescription": "Control system via AppleScript.",
            }
            with open(plist_file, "wb") as fp:
                plistlib.dump(data, fp)

            entries = ApplicationPermissionRecorder.extract_privacy_usage_descriptions(
                info_plist_input=bundle_dir,
                profile_urn="urn:app:test",
                app_id="com.test.app",
            )
            assert len(entries) == 2
            ids = {e.identifier for e in entries}
            assert "NSPhotoLibraryUsageDescription" in ids
            assert "NSAppleEventsUsageDescription" in ids

    def test_record_application_capabilities_merges_entitlements_and_usages(
        self, memory_db: sqlite3.Connection, sample_profile: ApplicationProfile
    ) -> None:
        """Verifies recording merges Info.plist descriptions with declared entitlements."""
        profile_urn = f"urn:system_mind:app:default:{sample_profile.app_id}"
        info_dict = {
            "NSCameraUsageDescription": "Capture profile photos.",
            "NSPhotoLibraryUsageDescription": "Select photos from library.",
        }
        entitlements = [
            "com.apple.security.app-sandbox",
            "com.apple.security.network.client",
            "com.apple.security.files.user-selected.read-only",
        ]

        entries = ApplicationPermissionRecorder.record_application_capabilities(
            profile_urn=profile_urn,
            app_id=sample_profile.app_id,
            declared_entitlements=entitlements,
            info_plist_data=info_dict,
            db_conn=memory_db,
        )
        assert len(entries) == 5

        # Query database directly
        db_entries = ApplicationPermissionRecorder.get_application_permissions(
            profile_urn=profile_urn,
            db_conn=memory_db,
        )
        assert len(db_entries) == 5

    def test_migration_0031_schema_and_view(
        self, memory_db: sqlite3.Connection, sample_profile: ApplicationProfile
    ) -> None:
        """Verifies Migration 0031 view aggregation math and risk scoring."""
        profile_urn = f"urn:system_mind:app:default:{sample_profile.app_id}"

        # Insert 1 sandbox entitlement (weight 0.0), 1 HR exception (weight 9.0), 1 privacy description (weight 6.0)
        e1 = ApplicationPermissionRecorder.classify_entitlement("com.apple.security.app-sandbox", profile_urn, sample_profile.app_id)
        e2 = ApplicationPermissionRecorder.classify_entitlement("com.apple.security.cs.disable-library-validation", profile_urn, sample_profile.app_id)
        u1 = ApplicationPermissionRecorder.classify_usage_description("NSCameraUsageDescription", "Camera access", profile_urn, sample_profile.app_id)

        ApplicationPermissionRecorder.save_permission_entries([e1, e2, u1], memory_db)

        summary = ApplicationPermissionRecorder.get_application_permission_summary(profile_urn, memory_db)
        assert summary is not None
        assert summary.total_entries_count == 3
        assert summary.entitlements_count == 2
        assert summary.privacy_descriptions_count == 1
        assert summary.is_sandboxed is True
        assert summary.hardened_runtime_exceptions_count == 1
        assert summary.high_risk_entries_count == 1
        # composite risk score = min(100.0, (0.0 + 9.0 + 6.0) * 3.5) = 15.0 * 3.5 = 52.5
        assert summary.composite_permission_risk_score == 52.5
        assert summary.scan_proves_safe is False

    def test_migration_0031_foreign_key_cascade(
        self, memory_db: sqlite3.Connection, sample_profile: ApplicationProfile
    ) -> None:
        """Verifies cascading deletion: deleting an application profile removes its permission entries."""
        profile_urn = f"urn:system_mind:app:default:{sample_profile.app_id}"
        e1 = ApplicationPermissionRecorder.classify_entitlement("com.apple.security.app-sandbox", profile_urn, sample_profile.app_id)
        ApplicationPermissionRecorder.save_permission_entries([e1], memory_db)

        # Confirm entry exists
        entries = ApplicationPermissionRecorder.get_application_permissions(profile_urn, memory_db)
        assert len(entries) == 1

        # Delete profile
        memory_db.execute("DELETE FROM application_profiles WHERE profile_urn = ?", (profile_urn,))
        memory_db.commit()

        # Entries should be cascaded
        after = ApplicationPermissionRecorder.get_application_permissions(profile_urn, memory_db)
        assert len(after) == 0

    def test_migration_0031_rollback_to_30(self, memory_db: sqlite3.Connection) -> None:
        """Verifies migration 0031 rollback cleanly drops table and view."""
        migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        rolled = migrator.rollback_to(30, conn=memory_db)
        assert len(rolled) >= 1

        # Check table no longer exists
        cursor = memory_db.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_permissions_and_entitlements';")
        assert cursor.fetchone() is None

        # Re-apply for cleanliness
        migrator.apply_all(conn=memory_db)

    def test_mock_permissions_generation(self) -> None:
        """Verifies deterministic mock permission generation for standard applications."""
        chrome_mock = ApplicationPermissionRecorder.generate_mock_permissions("urn:app:chrome", "com.google.chrome")
        assert len(chrome_mock) >= 5
        assert any(e.identifier == "com.apple.security.app-sandbox" for e in chrome_mock)
        assert any(e.identifier == "NSCameraUsageDescription" for e in chrome_mock)

        vscode_mock = ApplicationPermissionRecorder.generate_mock_permissions("urn:app:vscode", "com.microsoft.vscode")
        assert any(e.is_hardened_runtime_exception for e in vscode_mock)
        assert any(e.identifier == "NSAppleEventsUsageDescription" for e in vscode_mock)

        terminal_mock = ApplicationPermissionRecorder.generate_mock_permissions("urn:app:terminal", "com.apple.terminal")
        assert any("SystemAdministration" in e.identifier for e in terminal_mock)

    def test_application_profile_engine_helpers(
        self, memory_db: sqlite3.Connection, sample_profile: ApplicationProfile
    ) -> None:
        """Verifies ApplicationProfileEngine helper methods for permissions and entitlements."""
        profile_urn = f"urn:system_mind:app:default:{sample_profile.app_id}"
        engine = ApplicationProfileEngine(db_path=":memory:")
        engine._conn = memory_db

        # Record permissions via engine
        entries = engine.record_permissions_and_entitlements(
            profile_urn=profile_urn,
            app_id=sample_profile.app_id,
            declared_entitlements=["com.apple.security.app-sandbox", "com.apple.security.network.client"],
            info_plist_data={"NSCameraUsageDescription": "Camera test"},
        )
        assert len(entries) == 3

        # Retrieve permissions via engine
        retrieved = engine.get_application_permissions(profile_urn)
        assert len(retrieved) == 3

        # Retrieve summary via engine
        summary = engine.get_permission_summary(profile_urn)
        assert summary is not None
        assert summary.total_entries_count == 3
        assert summary.is_sandboxed is True

        # Protection evaluation via engine
        prot = engine.evaluate_permission_protection(profile_urn, sample_profile.ownership)
        assert prot["is_user_managed_protected"] is True
        assert prot["is_autonomous_mutation_allowed"] is False

    def test_packaging_validator_audit(self) -> None:
        """Verifies Day 100 ApplicationPermissionValidator audit passes cleanly."""
        result = ApplicationPermissionValidator.audit(ROOT_DIR)
        assert result.valid is True
        assert result.module_present is True
        assert result.migration_present is True
        assert result.design_note_present is True
        assert result.tool_present is True
        assert result.ast_safety_valid is True
        assert result.charter_invariants_valid is True
        assert result.functional_verification_valid is True
        assert result.scan_proves_safe is False
        assert len(result.issues) == 0
