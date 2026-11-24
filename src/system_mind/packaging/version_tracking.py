"""Packaging and safety invariant validator for Day 095 Application Version Tracking and Update Ownership."""

from __future__ import annotations

import ast
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class VersionTrackingAuditResult:
    """Outcome of auditing Day 095 application version tracking and update ownership components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    migration_present: bool
    design_note_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class VersionTrackingValidator:
    """Audits completeness, safety, and packaging of Day 095 version tracking components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/version_tracker.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0026_application_version_history.sql"),
        Path("docs/design/DAY_095_TRACK_APPLICATION_VERSIONS_AND_UPDATE_OWNERSHIP.md"),
        Path("tools/detect_version_tracking.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> VersionTrackingAuditResult:
        """Executes comprehensive packaging audit across version tracking components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        tracker_module = base / Path("src/system_mind/applications/version_tracker.py")
        migration_file = base / Path("src/system_mind/database/migrations/0026_application_version_history.sql")
        design_note = base / Path("docs/design/DAY_095_TRACK_APPLICATION_VERSIONS_AND_UPDATE_OWNERSHIP.md")
        tool_file = base / Path("tools/detect_version_tracking.py")

        module_present = tracker_module.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            tracker_module,
            base / Path("src/system_mind/packaging/version_tracking.py"),
            tool_file,
        ]

        for py_path in python_files_to_check:
            if not py_path.is_file():
                continue
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect shell=True
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                issues.append(f"AST Safety Violation (SC-01): shell=True in {py_path}")
                                ast_safety_valid = False
                        # Detect os.system
                        if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                            if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                                issues.append(f"AST Safety Violation (SC-01): os.system in {py_path}")
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parsing error in {py_path}: {exc}")
                ast_safety_valid = False

        # 3. Charter Invariants Verification
        charter_invariants_valid = True
        try:
            from system_mind.applications.models import ComponentOwnership
            from system_mind.applications.version_tracker import (
                ApplicationVersionDelta,
                ApplicationVersionTracker,
                UpdateManagerType,
                VersionTransitionRecord,
                VersionTransitionType,
                compare_versions,
            )

            # Invariant SC-03: VersionTransitionRecord must reject scan_proves_safe=True
            try:
                VersionTransitionRecord(
                    version_history_id="test_id",
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    previous_version="",
                    new_version="1.0.0",
                    transition_type=VersionTransitionType.INITIAL_DISCOVERY,
                    update_ownership_tier=ComponentOwnership.USER_MANAGED,
                    update_manager=UpdateManagerType.UNKNOWN,
                    is_autonomous_update_allowed=False,
                    detected_at="2026-11-24T00:00:00Z",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): VersionTransitionRecord accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: ApplicationVersionDelta must reject scan_proves_safe=True
            try:
                ApplicationVersionDelta(
                    upgrades=[],
                    downgrades=[],
                    build_updates=[],
                    new_installations=[],
                    reinstalls=[],
                    unchanged_count=0,
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationVersionDelta accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-02: Update Ownership - USER_MANAGED and VENDOR_MANAGED barred from autonomous updates
            user_allowed, _ = ApplicationVersionTracker.evaluate_update_permission(
                ComponentOwnership.USER_MANAGED, UpdateManagerType.HOMEBREW_CASK
            )
            if user_allowed:
                issues.append("Charter Invariant Failure (SC-02): USER_MANAGED returned is_autonomous_update_allowed=True.")
                charter_invariants_valid = False

            vendor_allowed, _ = ApplicationVersionTracker.evaluate_update_permission(
                ComponentOwnership.VENDOR_MANAGED, UpdateManagerType.VENDOR_AUTOUPDATE
            )
            if vendor_allowed:
                issues.append("Charter Invariant Failure (SC-02): VENDOR_MANAGED returned is_autonomous_update_allowed=True.")
                charter_invariants_valid = False

            sys_allowed, _ = ApplicationVersionTracker.evaluate_update_permission(
                ComponentOwnership.SYSTEM_MANAGED, UpdateManagerType.MACOS_SOFTWARE_UPDATE
            )
            if not sys_allowed:
                issues.append("Charter Invariant Failure: SYSTEM_MANAGED core OS must return is_autonomous_update_allowed=True.")
                charter_invariants_valid = False

            # Invariant SC-04: Non-surveillance privacy boundary validation
            forbidden_cases = [
                Path.home() / "Documents" / "Version.txt",
                Path.home() / ".ssh" / "known_hosts",
                Path.home() / "Desktop" / "PrivateApp.app",
                Path("/tmp/some_confidential_contract.docx"),
            ]
            for forbidden_path in forbidden_cases:
                try:
                    ApplicationVersionTracker.validate_privacy_boundary(forbidden_path)
                    issues.append(f"Charter Invariant Failure (SC-04): validate_privacy_boundary accepted {forbidden_path}.")
                    charter_invariants_valid = False
                except ValueError:
                    pass  # Correctly rejected

        except ImportError as exc:
            issues.append(f"Failed to import version_tracker module: {exc}")
            charter_invariants_valid = False

        # 4. Functional Verification
        functional_verification_valid = True
        try:
            from system_mind.applications.models import (
                ApplicationProfile,
                ApplicationType,
                AppProfileCategory,
                ComponentOwnership,
                InstallScope,
            )
            from system_mind.applications.profile import ApplicationProfileEngine
            from system_mind.applications.version_tracker import (
                ApplicationVersionTracker,
                UpdateManagerType,
                VersionTransitionType,
                compare_versions,
            )
            from system_mind.database.migrator import DatabaseMigrator

            # 4a. Verify compare_versions
            if compare_versions("1.0.0", "1.1.0") != -1:
                issues.append("Functional Verification Failed: compare_versions('1.0.0', '1.1.0') != -1.")
                functional_verification_valid = False
            if compare_versions("2.5.0", "2.4.9") != 1:
                issues.append("Functional Verification Failed: compare_versions('2.5.0', '2.4.9') != 1.")
                functional_verification_valid = False
            if compare_versions("3.0", "3.0.0") != 0:
                issues.append("Functional Verification Failed: compare_versions('3.0', '3.0.0') != 0.")
                functional_verification_valid = False

            # 4b. Verify classify_transition
            tracker = ApplicationVersionTracker()
            tt_init = tracker.classify_transition(previous_version=None, new_version="1.0.0")
            if tt_init != VersionTransitionType.INITIAL_DISCOVERY:
                issues.append("Functional Verification Failed: Initial discovery transition misclassified.")
                functional_verification_valid = False

            tt_up = tracker.classify_transition(previous_version="1.0.0", new_version="1.1.0")
            if tt_up != VersionTransitionType.UPGRADE:
                issues.append("Functional Verification Failed: Upgrade transition misclassified.")
                functional_verification_valid = False

            tt_down = tracker.classify_transition(previous_version="2.0.0", new_version="1.9.0")
            if tt_down != VersionTransitionType.DOWNGRADE:
                issues.append("Functional Verification Failed: Downgrade transition misclassified.")
                functional_verification_valid = False

            tt_build = tracker.classify_transition(previous_version="1.0.0", new_version="1.0.0", previous_build="100", new_build="105")
            if tt_build != VersionTransitionType.BUILD_UPDATE:
                issues.append("Functional Verification Failed: Build update transition misclassified.")
                functional_verification_valid = False

            # 4c. Verify migration 0026 apply and rollback on in-memory sqlite
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            migrator = DatabaseMigrator(migrations_dir=base / "src/system_mind/database/migrations")
            migrator.apply_all(conn=conn)

            # Check table exists
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            if "application_version_history" not in tables:
                issues.append("Functional Verification Failed: application_version_history table not created by migrations.")
                functional_verification_valid = False

            # 4d. Verify profile save with version tracking and query history
            prof_engine = ApplicationProfileEngine(conn=conn)
            p1 = ApplicationProfile(
                app_id="com.example.editor",
                display_name="Example Editor",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path=str(Path.home() / "Applications/ExampleEditor.app"),
                executable_path=str(Path.home() / "Applications/ExampleEditor.app/Contents/MacOS/ExampleEditor"),
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="HOMEBREW_CASK",
                version="1.0.0",
                build_version="100",
                is_excluded_from_autonomous_updates=True,
                category=AppProfileCategory.USER_DESKTOP_GUI,
                scan_proves_safe=False,
            )
            prof_engine.save_profile(p1, track_version=True)

            # Now save upgraded version
            p2 = ApplicationProfile(
                app_id="com.example.editor",
                display_name="Example Editor",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path=str(Path.home() / "Applications/ExampleEditor.app"),
                executable_path=str(Path.home() / "Applications/ExampleEditor.app/Contents/MacOS/ExampleEditor"),
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="HOMEBREW_CASK",
                version="1.1.0",
                build_version="110",
                is_excluded_from_autonomous_updates=True,
                category=AppProfileCategory.USER_DESKTOP_GUI,
                scan_proves_safe=False,
            )
            prof_engine.save_profile(p2, track_version=True)

            # Check history
            history = prof_engine.get_version_history("com.example.editor")
            if len(history) != 2:
                issues.append(f"Functional Verification Failed: Expected 2 history entries, got {len(history)}.")
                functional_verification_valid = False
            elif history[0].transition_type != VersionTransitionType.UPGRADE:
                issues.append("Functional Verification Failed: Expected latest transition to be UPGRADE.")
                functional_verification_valid = False

            # Rollback migration 0026 to 25
            migrator.rollback_to(25, conn=conn)
            tables_after_rollback = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            if "application_version_history" in tables_after_rollback:
                issues.append("Functional Verification Failed: application_version_history table still present after rollback to 25.")
                functional_verification_valid = False

            conn.close()

        except Exception as exc:
            issues.append(f"Functional verification failed with exception: {exc}")
            functional_verification_valid = False

        overall_valid = (
            module_present
            and migration_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return VersionTrackingAuditResult(
            valid=overall_valid,
            issues=tuple(issues),
            module_present=module_present,
            migration_present=migration_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
