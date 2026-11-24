"""Packaging and safety invariant validator for Day 098 Application Dependency Mapping."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationDependencyAuditResult:
    """Outcome of auditing Day 098 application dependency mapping components."""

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

    @property
    def is_valid(self) -> bool:
        """Alias for valid property."""
        return self.valid

    @property
    def cli_tool_present(self) -> bool:
        """Alias for tool_present property."""
        return self.tool_present

    @property
    def ast_safety_passed(self) -> bool:
        """Alias for ast_safety_valid property."""
        return self.ast_safety_valid

    @property
    def charter_invariants_passed(self) -> bool:
        """Alias for charter_invariants_valid property."""
        return self.charter_invariants_valid

    @property
    def functional_verification_passed(self) -> bool:
        """Alias for functional_verification_valid property."""
        return self.functional_verification_valid


class ApplicationDependencyValidator:
    """Audits completeness, safety, and packaging of Day 098 application dependency components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/dependency_mapper.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0029_application_dependency_mappings.sql"),
        Path("docs/design/DAY_098_MAP_APPLICATIONS_TO_DECLARED_AND_OBSERVED_DEPENDENCIES.md"),
        Path("tools/detect_application_dependencies.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationDependencyAuditResult:
        """Executes comprehensive packaging audit across application dependency components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/dependency_mapper.py")
        migration_file = base / Path("src/system_mind/database/migrations/0029_application_dependency_mappings.sql")
        design_note = base / Path("docs/design/DAY_098_MAP_APPLICATIONS_TO_DECLARED_AND_OBSERVED_DEPENDENCIES.md")
        tool_file = base / Path("tools/detect_application_dependencies.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/dependency_mapping.py"),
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
            from system_mind.applications.dependency_mapper import (
                ApplicationDependencyEntry,
                ApplicationDependencyMapper,
                ApplicationDependencySummary,
                DependencyCategory,
                DetectionNature,
                LinkageType,
                categorize_dependency_path,
                validate_privacy_boundary,
            )

            # Invariant SC-03: ApplicationDependencyEntry must reject scan_proves_safe=True
            try:
                ApplicationDependencyEntry(
                    mapping_id="dep1",
                    device_id="dev1",
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    dependency_name="libfoo.dylib",
                    dependency_path="/usr/lib/libfoo.dylib",
                    resolved_path="/usr/lib/libfoo.dylib",
                    dependency_category=DependencyCategory.SYSTEM_FRAMEWORK,
                    detection_nature=DetectionNature.DECLARED,
                    linkage_type=LinkageType.DYNAMIC_LINK,
                    is_system_provided=True,
                    is_user_managed_protected=False,
                    path_exists=True,
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationDependencyEntry accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: ApplicationDependencySummary must reject scan_proves_safe=True
            try:
                ApplicationDependencySummary(
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    total_dependency_count=1,
                    system_framework_count=1,
                    bundled_framework_count=0,
                    user_shared_library_count=0,
                    package_dependency_count=0,
                    declared_count=1,
                    observed_count=0,
                    missing_dependency_count=0,
                    is_user_managed_protected=False,
                    last_mapped_at="2026-11-24T00:00:00Z",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationDependencySummary accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-04: Non-Surveillance Privacy Boundary
            try:
                validate_privacy_boundary("/Users/alice/Documents/financials.xlsx")
                issues.append("Charter Invariant Failure (SC-04): validate_privacy_boundary allowed personal user path.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            try:
                validate_privacy_boundary("/Users/bob/.ssh/id_rsa")
                issues.append("Charter Invariant Failure (SC-04): validate_privacy_boundary allowed private ssh path.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-02: Component Ownership & ABI Protection evaluation
            cat_sys, is_sys = categorize_dependency_path("/System/Library/Frameworks/Foundation.framework/Foundation")
            if cat_sys != DependencyCategory.SYSTEM_FRAMEWORK or not is_sys:
                issues.append(f"Categorization mismatch for system framework: {cat_sys}, is_sys={is_sys}")
                charter_invariants_valid = False

            cat_brew, is_sys_brew = categorize_dependency_path("/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib")
            if cat_brew != DependencyCategory.USER_SHARED_LIBRARY or is_sys_brew:
                issues.append(f"Categorization mismatch for user shared lib: {cat_brew}, is_sys={is_sys_brew}")
                charter_invariants_valid = False

        except Exception as exc:
            issues.append(f"Error validating charter invariants: {exc}")
            charter_invariants_valid = False

        # 4. Functional & Migration Verification
        functional_verification_valid = True
        try:
            from system_mind.database.migrator import DatabaseMigrator

            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            migrator = DatabaseMigrator(migrations_dir=base / Path("src/system_mind/database/migrations"))
            migrator.apply_all(conn)

            # Check table columns
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(application_dependency_mappings);")
            cols = {r["name"] for r in cursor.fetchall()}
            required_cols = {
                "mapping_id", "device_id", "profile_urn", "app_id", "dependency_name",
                "dependency_path", "resolved_path", "dependency_category", "detection_nature",
                "linkage_type", "is_system_provided", "is_user_managed_protected", "path_exists",
                "version_compatibility", "mapped_at", "scan_proves_safe"
            }
            if not required_cols.issubset(cols):
                missing = required_cols - cols
                issues.append(f"Migration 0029 missing columns in application_dependency_mappings: {missing}")
                functional_verification_valid = False

            # Check view
            cursor.execute("SELECT * FROM v_application_dependency_summary;")
            _ = cursor.fetchall()

            # Insert application profile first to satisfy foreign key
            cursor.execute(
                """
                INSERT INTO application_profiles (
                    profile_urn, device_id, app_id, display_name, architecture,
                    ownership, app_category, install_scope, install_path, executable_path,
                    is_excluded_from_autonomous_updates, observed_at,
                    provenance_source, scan_proves_safe
                ) VALUES (
                    'urn:app:test:dep:1', 'test_dev', 'com.test.depapp', 'Test Dep App', 'arm64',
                    'USER_MANAGED', 'USER_DESKTOP_GUI', 'USER_LOCAL', '/Applications/TestDep.app',
                    '/Applications/TestDep.app/Contents/MacOS/TestDep', 1, '2026-11-24T00:00:00Z',
                    'test', 0
                )
                """
            )
            conn.commit()

            # Test insertion with scan_proves_safe = 1 (should FAIL check constraint)
            try:
                cursor.execute(
                    """
                    INSERT INTO application_dependency_mappings (
                        mapping_id, device_id, profile_urn, app_id, dependency_name,
                        dependency_path, resolved_path, dependency_category, detection_nature,
                        linkage_type, is_system_provided, is_user_managed_protected, path_exists,
                        version_compatibility, mapped_at, scan_proves_safe
                    ) VALUES (
                        'dep_inv', 'test_dev', 'urn:app:test:dep:1', 'com.test.depapp', 'bad.dylib',
                        '/usr/lib/bad.dylib', '/usr/lib/bad.dylib', 'SYSTEM_FRAMEWORK', 'DECLARED',
                        'DYNAMIC_LINK', 1, 0, 1, '1.0', '2026-11-24T00:00:00Z', 1
                    )
                    """
                )
                issues.append("Migration CHECK failure: scan_proves_safe=1 was accepted into application_dependency_mappings.")
                functional_verification_valid = False
            except sqlite3.IntegrityError:
                pass  # Correctly rejected

            # Test valid mock dependency generation & persistence
            from system_mind.applications.dependency_mapper import ApplicationDependencyMapper
            mapper = ApplicationDependencyMapper(conn)

            entries, summaries = mapper.generate_mock_dependency_mappings(device_id="test_dev")
            saved_count = mapper.save_dependency_mappings(entries, conn=conn)
            if saved_count != len(entries):
                issues.append(f"Failed to save all dependency mappings: saved {saved_count}/{len(entries)}")
                functional_verification_valid = False

            retrieved = mapper.get_dependency_mappings(app_id="com.google.Chrome", conn=conn)
            if len(retrieved) == 0:
                issues.append("Retrieved Chrome dependency count was zero.")
                functional_verification_valid = False

            summary = mapper.get_dependency_summary(app_id="com.google.Chrome", conn=conn)
            if not summary or summary.total_dependency_count == 0:
                issues.append("Retrieved Chrome dependency summary was invalid or zero count.")
                functional_verification_valid = False

            # Test rollback of migration 0029 to 28
            migrator.rollback_to(28, conn=conn)
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_dependency_mappings';")
            if cursor.fetchone():
                issues.append("Migration 0029 rollback failed: table still exists.")
                functional_verification_valid = False

        except Exception as exc:
            issues.append(f"Functional verification failed with exception: {exc}")
            functional_verification_valid = False

        is_valid = (
            module_present
            and migration_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return ApplicationDependencyAuditResult(
            valid=is_valid,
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
