"""Packaging and safety invariant validator for Day 091 Application Profile Schema and Ownership."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationProfileAuditResult:
    """Outcome of auditing Day 091 application profile schema components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class ApplicationProfilePackagingValidator:
    """Audits completeness, safety, and packaging of Day 091 application profile schema components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/classifier.py"),
        Path("src/system_mind/applications/exclusion.py"),
        Path("docs/design/DAY_091_APPLICATION_PROFILE_SCHEMA_AND_OWNERSHIP.md"),
        Path("tools/detect_application_profile.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationProfileAuditResult:
        """Executes comprehensive packaging audit across application profile components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        files_present: Dict[str, bool] = {}
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            exists = full_path.is_file()
            files_present[str(req)] = exists
            if not exists:
                issues.append(f"Missing required component file: {req}")

        migration_file = base / Path("src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql")
        profile_module = base / Path("src/system_mind/applications/profile.py")
        models_module = base / Path("src/system_mind/applications/models.py")
        design_note = base / Path("docs/design/DAY_091_APPLICATION_PROFILE_SCHEMA_AND_OWNERSHIP.md")
        tool_file = base / Path("tools/detect_application_profile.py")

        migration_present = migration_file.is_file()
        module_present = profile_module.is_file() and models_module.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. Check Migration 0025 SQL schema & SC-03 invariant
        if migration_present:
            content = migration_file.read_text(encoding="utf-8")
            if "-- UP" not in content or "-- DOWN" not in content:
                issues.append("Migration 0025 missing -- UP or -- DOWN markers.")
            if "application_profiles" not in content:
                issues.append("Migration 0025 does not create 'application_profiles' table.")
            if "application_ownership_history" not in content:
                issues.append("Migration 0025 does not create 'application_ownership_history' table.")
            # Both tables must enforce SC-03: scan_proves_safe = 0
            sc_count = content.count("CHECK (scan_proves_safe = 0)")
            if sc_count < 2:
                issues.append(f"Migration 0025 must enforce CHECK (scan_proves_safe = 0) on both tables (found {sc_count}).")

        # 3. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            profile_module,
            models_module,
            base / Path("src/system_mind/applications/classifier.py"),
            base / Path("src/system_mind/applications/exclusion.py"),
            base / Path("src/system_mind/packaging/application_profiles.py"),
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
            except Exception as e:
                issues.append(f"AST parsing error in {py_path}: {e}")
                ast_safety_valid = False

        # 4. Charter Invariants Verification
        charter_invariants_valid = True
        try:
            from system_mind.applications.models import (
                ApplicationProfile,
                ApplicationType,
                AppProfileCategory,
                ComponentOwnership,
                InstallScope,
            )
            # Verify SC-03 invariant in ApplicationProfile
            try:
                ApplicationProfile(
                    app_id="test.invalid",
                    display_name="Invalid App",
                    app_type=ApplicationType.USER_DESKTOP_APP,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/Applications/Test.app",
                    executable_path="/Applications/Test.app/Contents/MacOS/Test",
                    ownership=ComponentOwnership.USER_MANAGED,
                    managed_by="test",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure: ApplicationProfile did not reject scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Verify len of legacy enums for backwards compatibility
            if len(ApplicationType) != 6:
                issues.append(f"ApplicationType enum cardinality changed: expected 6, got {len(ApplicationType)}")
                charter_invariants_valid = False
            if len(InstallScope) != 3:
                issues.append(f"InstallScope enum cardinality changed: expected 3, got {len(InstallScope)}")
                charter_invariants_valid = False
            if len(AppProfileCategory) != 8:
                issues.append(f"AppProfileCategory enum cardinality mismatch: expected 8, got {len(AppProfileCategory)}")
                charter_invariants_valid = False

        except ImportError as e:
            issues.append(f"Failed to import application models: {e}")
            charter_invariants_valid = False

        # 5. Functional Verification (in-memory SQLite migration & profile engine operations)
        functional_verification_valid = True
        try:
            from system_mind.applications.profile import (
                ApplicationProfileEngine,
                ApplicationProfileValidator,
            )
            from system_mind.database.migrator import DatabaseMigrator
            from system_mind.database.connection import DatabaseConfig

            test_conn = sqlite3.connect(":memory:")
            test_conn.row_factory = sqlite3.Row
            migrator = DatabaseMigrator(DatabaseConfig(db_path=":memory:"))
            migrator.apply_all(conn=test_conn)

            engine = ApplicationProfileEngine(conn=test_conn)
            
            # Create a valid profile
            profile = ApplicationProfile(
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
                category=AppProfileCategory.SYSTEM_BUNDLED,
                scan_proves_safe=False,
            )
            engine.save_profile(profile, device_id="dev-test-01")
            retrieved = engine.get_profile("com.apple.Safari", device_id="dev-test-01")
            if not retrieved or retrieved.display_name != "Safari":
                issues.append("Functional Verification Failed: unable to save and retrieve profile.")
                functional_verification_valid = False

            # Verify non-surveillance boundary rejection
            surveillance_profile = ApplicationProfile(
                app_id="spy.app",
                display_name="SpyApp",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path="/Users/alice/Documents/SpyApp.app",  # Forbidden private folder!
                executable_path="/Users/alice/Documents/SpyApp.app/Contents/MacOS/SpyApp",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
                scan_proves_safe=False,
            )
            violations = ApplicationProfileValidator.validate(surveillance_profile)
            if not any("Privacy Violation" in v for v in violations):
                issues.append("Functional Verification Failed: validator did not catch personal folder privacy violation.")
                functional_verification_valid = False

            test_conn.close()
        except Exception as e:
            issues.append(f"Functional verification failed with exception: {e}")
            functional_verification_valid = False

        overall_valid = (
            migration_present
            and module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return ApplicationProfileAuditResult(
            valid=overall_valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
