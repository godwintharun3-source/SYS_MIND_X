"""Unit, integration, and safety-critical tests for Day 095 Application Version Tracking and Update Ownership."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

import pytest

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    PackageSource,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.version_tracker import (
    ApplicationVersionDelta,
    ApplicationVersionTracker,
    UpdateManagerType,
    VersionTransitionRecord,
    VersionTransitionType,
    compare_versions,
    parse_version_tuple,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.version_tracking import VersionTrackingValidator

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.mark.safety_critical
class TestVersionTrackingSafetyInvariants(unittest.TestCase):
    """Enforces non-negotiable safety and charter invariants (SC-01, SC-02, SC-03, SC-04)."""

    def test_version_transition_record_sc03_invariant(self) -> None:
        """Enforces Charter Invariant SC-03: VersionTransitionRecord must reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
            VersionTransitionRecord(
                version_history_id="test_id",
                profile_urn="urn:system_mind:app:default:com.test.app",
                app_id="com.test.app",
                previous_version="1.0.0",
                new_version="1.1.0",
                scan_proves_safe=True,  # type: ignore
            )
        self.assertIn("scan_proves_safe must be False", str(ctx.exception))

    def test_application_version_delta_sc03_invariant(self) -> None:
        """Enforces Charter Invariant SC-03: ApplicationVersionDelta must reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
            ApplicationVersionDelta(
                upgrades=[],
                downgrades=[],
                build_updates=[],
                new_installations=[],
                reinstalls=[],
                unchanged_count=0,
                scan_proves_safe=True,  # type: ignore
            )
        self.assertIn("scan_proves_safe must be False", str(ctx.exception))

    def test_update_ownership_sc02_invariant(self) -> None:
        """Enforces Charter Invariant SC-02: USER_MANAGED and VENDOR_MANAGED barred from autonomous updates."""
        # USER_MANAGED must be barred from autonomous updates
        user_allowed, user_reason = ApplicationVersionTracker.evaluate_update_permission(
            ComponentOwnership.USER_MANAGED, UpdateManagerType.HOMEBREW_CASK
        )
        self.assertFalse(user_allowed)
        self.assertIn("USER_MANAGED", user_reason)
        self.assertIn("SC-02", user_reason)

        # VENDOR_MANAGED must be barred from autonomous updates
        vendor_allowed, vendor_reason = ApplicationVersionTracker.evaluate_update_permission(
            ComponentOwnership.VENDOR_MANAGED, UpdateManagerType.VENDOR_AUTOUPDATE
        )
        self.assertFalse(vendor_allowed)
        self.assertIn("VENDOR_MANAGED", vendor_reason)

        # Only SYSTEM_MANAGED core OS components are eligible for autonomous updates
        sys_allowed, sys_reason = ApplicationVersionTracker.evaluate_update_permission(
            ComponentOwnership.SYSTEM_MANAGED, UpdateManagerType.MACOS_SOFTWARE_UPDATE
        )
        self.assertTrue(sys_allowed)
        self.assertIn("SYSTEM_MANAGED", sys_reason)

    def test_privacy_boundary_sc04_rejection(self) -> None:
        """Enforces Charter Invariant SC-04: Non-surveillance boundary strictly rejects user documents & secrets."""
        home = Path.home()

        forbidden_targets = [
            home / "Documents" / "Notes.txt",
            home / "Desktop" / "PrivateApp.app",
            home / "Downloads" / "Contract.pdf",
            home / "Pictures" / "Photo.jpg",
            home / ".ssh" / "id_rsa",
            home / ".aws" / "credentials",
            home / ".gnupg" / "secring.gpg",
            Path("/var/tmp/confidential_contract.docx"),
            Path("/tmp/presentation.pdf"),
            Path("/opt/notes.pages"),
            Path("/Users/shared/budget.xlsx"),
        ]

        for target in forbidden_targets:
            with self.assertRaises(ValueError, msg=f"Should reject forbidden path: {target}"):
                ApplicationVersionTracker.validate_privacy_boundary(target)

    def test_privacy_boundary_permits_application_roots(self) -> None:
        """Permits standard system and user application directories under non-surveillance boundary."""
        allowed_targets = [
            Path("/Applications/Safari.app"),
            Path("/System/Applications/Utilities/Terminal.app"),
            Path("/usr/local/bin/git"),
            Path("/opt/homebrew/bin/ripgrep"),
            Path.home() / "Applications/CustomEditor.app",
        ]

        for target in allowed_targets:
            validated = ApplicationVersionTracker.validate_privacy_boundary(target)
            self.assertEqual(validated, target.resolve())


class TestVersionComparisonAndClassification(unittest.TestCase):
    """Tests semantic version parsing, comparison, and transition classification."""

    def test_parse_version_tuple(self) -> None:
        """Verify version strings parse into comparable integer/string tuples."""
        self.assertEqual(parse_version_tuple("1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version_tuple("v2.0.1"), (2, 0, 1))
        self.assertEqual(parse_version_tuple("131.0.6778.86"), (131, 0, 6778, 86))
        self.assertEqual(parse_version_tuple("2.0-rc1"), (2, 0))
        self.assertEqual(parse_version_tuple(""), (0,))

    def test_compare_versions(self) -> None:
        """Verify three-way version comparison (-1, 0, 1)."""
        # Identical
        self.assertEqual(compare_versions("1.0.0", "1.0.0"), 0)
        self.assertEqual(compare_versions("2.5", "2.5.0"), 0)

        # Newer (v1 > v2)
        self.assertEqual(compare_versions("1.0.1", "1.0.0"), 1)
        self.assertEqual(compare_versions("1.1.0", "1.0.9"), 1)
        self.assertEqual(compare_versions("2.0.0", "1.99.99"), 1)
        self.assertEqual(compare_versions("131.0.6778.86", "130.0.6723.91"), 1)

        # Older (v1 < v2)
        self.assertEqual(compare_versions("1.0.0", "1.0.1"), -1)
        self.assertEqual(compare_versions("1.9.9", "2.0.0"), -1)
        self.assertEqual(compare_versions("20.18.0", "22.11.0"), -1)

    def test_classify_transition_types(self) -> None:
        """Verify classification of version transitions and downgrade anomaly detection."""
        tracker = ApplicationVersionTracker()

        # Initial discovery
        tt = tracker.classify_transition(previous_version=None, new_version="1.0.0")
        self.assertEqual(tt, VersionTransitionType.INITIAL_DISCOVERY)

        tt = tracker.classify_transition(previous_version="", new_version="1.0.0")
        self.assertEqual(tt, VersionTransitionType.INITIAL_DISCOVERY)

        # Upgrade
        tt = tracker.classify_transition(previous_version="1.0.0", new_version="1.1.0")
        self.assertEqual(tt, VersionTransitionType.UPGRADE)

        # Downgrade (anomaly)
        tt = tracker.classify_transition(previous_version="2.0.0", new_version="1.9.0")
        self.assertEqual(tt, VersionTransitionType.DOWNGRADE)

        # Build update
        tt = tracker.classify_transition(
            previous_version="1.0.0",
            new_version="1.0.0",
            previous_build="100",
            new_build="105",
        )
        self.assertEqual(tt, VersionTransitionType.BUILD_UPDATE)

        # Build downgrade
        tt = tracker.classify_transition(
            previous_version="1.0.0",
            new_version="1.0.0",
            previous_build="105",
            new_build="100",
        )
        self.assertEqual(tt, VersionTransitionType.DOWNGRADE)

        # Reinstall same version
        tt = tracker.classify_transition(
            previous_version="1.0.0",
            new_version="1.0.0",
            previous_build="100",
            new_build="100",
        )
        self.assertEqual(tt, VersionTransitionType.REINSTALL_SAME_VERSION)

    def test_transition_record_downgrade_properties(self) -> None:
        """Verify is_downgrade and downgrade_reason properties on VersionTransitionRecord."""
        rec_upgrade = VersionTransitionRecord(
            version_history_id="vh:01",
            profile_urn="urn:app:test",
            app_id="com.test.app",
            previous_version="1.0.0",
            new_version="1.1.0",
            transition_type=VersionTransitionType.UPGRADE,
        )
        self.assertFalse(rec_upgrade.is_downgrade)
        self.assertEqual(rec_upgrade.downgrade_reason, "")

        rec_downgrade = VersionTransitionRecord(
            version_history_id="vh:02",
            profile_urn="urn:app:test",
            app_id="com.test.app",
            previous_version="2.0.0",
            new_version="1.9.0",
            transition_type=VersionTransitionType.DOWNGRADE,
        )
        self.assertTrue(rec_downgrade.is_downgrade)
        self.assertIn("rollback anomaly from 2.0.0 to 1.9.0", rec_downgrade.downgrade_reason)


class TestUpdateManagerResolution(unittest.TestCase):
    """Tests attribution of application update mechanisms and package managers."""

    def test_from_package_source(self) -> None:
        """Verify PackageSource to UpdateManagerType resolution."""
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.MAC_APP_STORE),
            UpdateManagerType.MAC_APP_STORE,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.HOMEBREW_CASK),
            UpdateManagerType.HOMEBREW_CASK,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.HOMEBREW_FORMULA),
            UpdateManagerType.HOMEBREW_FORMULA,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.CARGO),
            UpdateManagerType.CARGO,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.PIPX),
            UpdateManagerType.PIPX,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.SYSTEM_PREINSTALLED),
            UpdateManagerType.MACOS_SOFTWARE_UPDATE,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.MANUAL_DMG_PKG),
            UpdateManagerType.MANUAL_INSTALL,
        )

    def test_path_heuristics_update_manager(self) -> None:
        """Verify path-based heuristics when source is UNKNOWN."""
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.UNKNOWN, "/opt/homebrew/bin/ripgrep"),
            UpdateManagerType.HOMEBREW_FORMULA,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.UNKNOWN, "/opt/homebrew/Caskroom/slack/4.36.140"),
            UpdateManagerType.HOMEBREW_CASK,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.UNKNOWN, "/System/Applications/Safari.app"),
            UpdateManagerType.MACOS_SOFTWARE_UPDATE,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.UNKNOWN, "/Users/dev/.cargo/bin/bat"),
            UpdateManagerType.CARGO,
        )
        self.assertEqual(
            UpdateManagerType.from_package_source(PackageSource.UNKNOWN, "/Users/dev/.local/pipx/venvs/black/bin/black"),
            UpdateManagerType.PIPX,
        )

    def test_detect_update_manager_fallback(self) -> None:
        """Verify detect_update_manager resolution with explicit managed_by string."""
        mgr = ApplicationVersionTracker.detect_update_manager(
            ComponentOwnership.USER_MANAGED, managed_by="HOMEBREW_CASK"
        )
        self.assertEqual(mgr, UpdateManagerType.HOMEBREW_CASK)

        mgr_path = ApplicationVersionTracker.detect_update_manager(
            ComponentOwnership.USER_MANAGED, install_path="/opt/homebrew/bin/curl"
        )
        self.assertEqual(mgr_path, UpdateManagerType.HOMEBREW_FORMULA)


class TestVersionTrackingDatabasePersistence(unittest.TestCase):
    """Tests SQLite migration 0026, version transition persistence, queries, and deltas."""

    def setUp(self) -> None:
        """Initialize in-memory database with all migrations applied."""
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        self.migrator.apply_all(conn=self.conn)
        self.engine = ApplicationProfileEngine(conn=self.conn)
        self.tracker = ApplicationVersionTracker(conn=self.conn)

    def tearDown(self) -> None:
        """Close database connection."""
        self.conn.close()

    def test_migration_0026_applied_and_rollback(self) -> None:
        """Verify migration 0026 creates table and rollback removes it cleanly."""
        tables = [r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertIn("application_version_history", tables)

        # Rollback to 25
        self.migrator.rollback_to(25, conn=self.conn)
        tables_after = [r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("application_version_history", tables_after)

        # Re-apply
        self.migrator.apply_all(conn=self.conn)

    def test_track_profile_update_and_history(self) -> None:
        """Verify initial discovery, upgrade, downgrade, and history retrieval."""
        app_id = "com.example.editor"

        # 1. Initial version save
        p1 = ApplicationProfile(
            app_id=app_id,
            display_name="Editor",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Editor.app",
            executable_path="/Applications/Editor.app/Contents/MacOS/Editor",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            version="1.0.0",
            build_version="100",
            is_excluded_from_autonomous_updates=True,
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )
        rec1 = self.engine.save_profile(p1, track_version=True)
        self.assertIsNotNone(rec1)
        self.assertEqual(rec1.transition_type, VersionTransitionType.INITIAL_DISCOVERY)
        self.assertFalse(rec1.is_autonomous_update_allowed)

        # 2. Upgrade save
        p2 = ApplicationProfile(
            app_id=app_id,
            display_name="Editor",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Editor.app",
            executable_path="/Applications/Editor.app/Contents/MacOS/Editor",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            version="1.1.0",
            build_version="110",
            is_excluded_from_autonomous_updates=True,
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )
        rec2 = self.engine.save_profile(p2, track_version=True)
        self.assertIsNotNone(rec2)
        self.assertEqual(rec2.transition_type, VersionTransitionType.UPGRADE)

        # 3. Downgrade save (anomaly)
        p3 = ApplicationProfile(
            app_id=app_id,
            display_name="Editor",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Editor.app",
            executable_path="/Applications/Editor.app/Contents/MacOS/Editor",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            version="1.0.5",
            build_version="105",
            is_excluded_from_autonomous_updates=True,
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )
        rec3 = self.engine.save_profile(p3, track_version=True)
        self.assertIsNotNone(rec3)
        self.assertEqual(rec3.transition_type, VersionTransitionType.DOWNGRADE)
        self.assertTrue(rec3.is_downgrade)

        # 4. Query history
        history = self.engine.get_version_history(app_id)
        self.assertEqual(len(history), 3)
        self.assertEqual(history[0].transition_type, VersionTransitionType.DOWNGRADE)
        self.assertEqual(history[1].transition_type, VersionTransitionType.UPGRADE)
        self.assertEqual(history[2].transition_type, VersionTransitionType.INITIAL_DISCOVERY)

        # 5. Query downgrades
        downgrades = self.engine.get_version_downgrades()
        self.assertEqual(len(downgrades), 1)
        self.assertEqual(downgrades[0].app_id, app_id)
        self.assertEqual(downgrades[0].previous_version, "1.1.0")
        self.assertEqual(downgrades[0].new_version, "1.0.5")

    def test_batch_inventory_deltas(self) -> None:
        """Verify ApplicationVersionDelta batch calculation across multiple profiles."""
        p_init = ApplicationProfile(
            app_id="com.app.one",
            display_name="App One",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/AppOne.app",
            executable_path="/Applications/AppOne.app/Contents/MacOS/AppOne",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            version="1.0.0",
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )

        delta = self.tracker.track_inventory_deltas([p_init])
        self.assertEqual(delta.total_transitions, 1)
        self.assertEqual(len(delta.new_installations), 1)
        self.assertEqual(delta.scan_proves_safe, False)


class TestPackagingAndCliValidation(unittest.TestCase):
    """Tests packaging validation engine and developer CLI commands."""

    def test_packaging_validator_audit(self) -> None:
        """Verify VersionTrackingValidator.audit reports valid=True across all components."""
        audit_res = VersionTrackingValidator.audit(ROOT_DIR)
        self.assertTrue(audit_res.valid, f"Packaging audit issues: {audit_res.issues}")
        self.assertTrue(audit_res.module_present)
        self.assertTrue(audit_res.migration_present)
        self.assertTrue(audit_res.design_note_present)
        self.assertTrue(audit_res.tool_present)
        self.assertTrue(audit_res.ast_safety_valid)
        self.assertTrue(audit_res.charter_invariants_valid)
        self.assertTrue(audit_res.functional_verification_valid)
        self.assertFalse(audit_res.scan_proves_safe)

    def test_cli_audit_command(self) -> None:
        """Verify CLI --audit runs and exits 0."""
        cmd = [sys.executable, str(ROOT_DIR / "tools/detect_version_tracking.py"), "--audit", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"CLI --audit failed: {proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertTrue(data["valid"])
        self.assertFalse(data["scan_proves_safe"])

    def test_cli_mock_command(self) -> None:
        """Verify CLI --mock runs and produces structured delta report."""
        cmd = [sys.executable, str(ROOT_DIR / "tools/detect_version_tracking.py"), "--mock", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"CLI --mock failed: {proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertGreaterEqual(data["upgrades_count"], 1)
        self.assertGreaterEqual(data["downgrades_count"], 1)
        self.assertFalse(data["scan_proves_safe"])

    def test_cli_check_update_commands(self) -> None:
        """Verify CLI --check-update correctly enforces SC-02 permissions."""
        # System managed -> Allowed
        cmd_sys = [
            sys.executable,
            str(ROOT_DIR / "tools/detect_version_tracking.py"),
            "--check-update",
            "com.apple.Safari",
            "--json",
        ]
        proc_sys = subprocess.run(cmd_sys, capture_output=True, text=True, check=False)
        self.assertEqual(proc_sys.returncode, 0, f"CLI --check-update Safari failed: {proc_sys.stderr}")
        data_sys = json.loads(proc_sys.stdout)
        self.assertTrue(data_sys["is_autonomous_update_allowed"])

        # User managed -> Blocked (SC-02)
        cmd_user = [
            sys.executable,
            str(ROOT_DIR / "tools/detect_version_tracking.py"),
            "--check-update",
            "com.google.Chrome",
            "--json",
        ]
        proc_user = subprocess.run(cmd_user, capture_output=True, text=True, check=False)
        self.assertEqual(proc_user.returncode, 0, f"CLI --check-update Chrome failed: {proc_user.stderr}")
        data_user = json.loads(proc_user.stdout)
        self.assertFalse(data_user["is_autonomous_update_allowed"])
        self.assertIn("SC-02", data_user["update_permission_reason"])

    def test_cli_history_and_downgrades(self) -> None:
        """Verify CLI --history and --downgrades execution."""
        cmd_hist = [
            sys.executable,
            str(ROOT_DIR / "tools/detect_version_tracking.py"),
            "--history",
            "com.test.app",
            "--json",
        ]
        proc_hist = subprocess.run(cmd_hist, capture_output=True, text=True, check=False)
        self.assertEqual(proc_hist.returncode, 0, f"CLI --history failed: {proc_hist.stderr}")
        hist_data = json.loads(proc_hist.stdout)
        self.assertGreaterEqual(len(hist_data), 1)

        cmd_down = [
            sys.executable,
            str(ROOT_DIR / "tools/detect_version_tracking.py"),
            "--downgrades",
            "--json",
        ]
        proc_down = subprocess.run(cmd_down, capture_output=True, text=True, check=False)
        self.assertEqual(proc_down.returncode, 0, f"CLI --downgrades failed: {proc_down.stderr}")
        down_data = json.loads(proc_down.stdout)
        self.assertGreaterEqual(len(down_data), 1)
