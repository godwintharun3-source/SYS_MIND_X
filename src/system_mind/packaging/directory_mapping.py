"""Packaging and safety invariant validator for Day 096 Application Directory Mapping."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class DirectoryMappingAuditResult:
    """Outcome of auditing Day 096 application directory mapping components."""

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


class DirectoryMappingValidator:
    """Audits completeness, safety, and packaging of Day 096 directory mapping components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/directory_mapper.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0027_application_directory_mappings.sql"),
        Path("docs/design/DAY_096_MAP_APPLICATION_BUNDLES_AND_SUPPORT_DIRECTORIES.md"),
        Path("tools/detect_application_directories.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> DirectoryMappingAuditResult:
        """Executes comprehensive packaging audit across directory mapping components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        mapper_module = base / Path("src/system_mind/applications/directory_mapper.py")
        migration_file = base / Path("src/system_mind/database/migrations/0027_application_directory_mappings.sql")
        design_note = base / Path("docs/design/DAY_096_MAP_APPLICATION_BUNDLES_AND_SUPPORT_DIRECTORIES.md")
        tool_file = base / Path("tools/detect_application_directories.py")

        module_present = mapper_module.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            mapper_module,
            base / Path("src/system_mind/packaging/directory_mapping.py"),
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
            from system_mind.applications.directory_mapper import (
                ApplicationDirectoryEntry,
                ApplicationDirectoryMapper,
                ApplicationFootprintSummary,
                DirectoryCategory,
            )
            from system_mind.applications.models import (
                ApplicationProfile,
                ApplicationType,
                AppProfileCategory,
                ComponentOwnership,
                InstallScope,
            )

            # Invariant SC-03: ApplicationDirectoryEntry must reject scan_proves_safe=True
            try:
                ApplicationDirectoryEntry(
                    mapping_id="test_id",
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    directory_type=DirectoryCategory.BUNDLE_ROOT,
                    path="/Applications/Test.app",
                    is_user_level=False,
                    path_exists=True,
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationDirectoryEntry accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: ApplicationFootprintSummary must reject scan_proves_safe=True
            try:
                ApplicationFootprintSummary(
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    total_directories_mapped=1,
                    existing_directories_count=1,
                    total_estimated_size_bytes=1000,
                    total_file_count=5,
                    last_mapped_at="2026-11-24T00:00:00Z",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationFootprintSummary accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-04: Non-Surveillance Boundary - reject user document paths and credentials
            prohibited_paths = [
                "/Users/test/Documents/secret.docx",
                "/Users/test/Desktop/notes.txt",
                "/Users/test/Downloads/installer.dmg.pdf",
                "/Users/test/.ssh/id_rsa",
                "/Users/test/.aws/credentials",
            ]
            for p in prohibited_paths:
                try:
                    ApplicationDirectoryMapper.validate_privacy_boundary(p)
                    issues.append(f"Charter Invariant Failure (SC-04): validate_privacy_boundary accepted forbidden path '{p}'.")
                    charter_invariants_valid = False
                except ValueError:
                    pass  # Correctly rejected

            # Invariant SC-02: Component Ownership Protection
            mapper = ApplicationDirectoryMapper()
            dummy_user_profile = ApplicationProfile(
                app_id="com.example.editor",
                display_name="Editor",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path="/Users/test/Applications/Editor.app",
                executable_path="/Users/test/Applications/Editor.app/Contents/MacOS/Editor",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
                is_excluded_from_autonomous_updates=True,
            )
            verdict = mapper.evaluate_ownership_isolation(dummy_user_profile)
            if verdict["is_autonomous_maintenance_allowed"]:
                issues.append("Charter Invariant Failure (SC-02): USER_MANAGED application allowed autonomous maintenance.")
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
            cursor.execute("PRAGMA table_info(application_directory_mappings);")
            cols = {r["name"] for r in cursor.fetchall()}
            required_cols = {
                "mapping_id", "profile_urn", "app_id", "directory_type", "path",
                "is_user_level", "path_exists", "estimated_size_bytes", "file_count",
                "discovered_at", "scan_proves_safe"
            }
            if not required_cols.issubset(cols):
                missing = required_cols - cols
                issues.append(f"Migration 0027 missing columns in application_directory_mappings: {missing}")
                functional_verification_valid = False

            # Check view
            cursor.execute("SELECT * FROM v_application_footprint_summary;")
            _ = cursor.fetchall()

            # Test insertion with scan_proves_safe = 1 (should FAIL check constraint)
            from system_mind.applications.directory_mapper import ApplicationDirectoryMapper
            mapper = ApplicationDirectoryMapper(conn)

            # Insert application profile first to satisfy foreign key
            cursor.execute(
                """
                INSERT INTO application_profiles (
                    profile_urn, device_id, app_id, display_name, architecture,
                    ownership, app_category, install_scope, install_path, executable_path,
                    is_excluded_from_autonomous_updates, observed_at,
                    provenance_source, scan_proves_safe
                ) VALUES (
                    'urn:app:test:1', 'test_dev', 'com.test.app', 'Test App', 'arm64',
                    'USER_MANAGED', 'USER_DESKTOP_GUI', 'USER_LOCAL', '/Applications/Test.app',
                    '/Applications/Test.app/Contents/MacOS/Test', 1, '2026-11-24T00:00:00Z',
                    'test', 0
                )
                """
            )
            conn.commit()

            try:
                cursor.execute(
                    """
                    INSERT INTO application_directory_mappings (
                        mapping_id, profile_urn, app_id, directory_type, path,
                        is_user_level, path_exists, estimated_size_bytes, file_count,
                        discovered_at, scan_proves_safe
                    ) VALUES (
                        'm1', 'urn:app:test:1', 'com.test.app', 'BUNDLE_ROOT', '/Applications/Test.app',
                        0, 1, 1000, 10, '2026-11-24T00:00:00Z', 1
                    )
                    """
                )
                issues.append("Migration CHECK failure: scan_proves_safe=1 was accepted into application_directory_mappings.")
                functional_verification_valid = False
            except sqlite3.IntegrityError:
                pass  # Correctly rejected by CHECK constraint

            # Test valid mock footprint generation & persistence
            entries, summary = mapper.generate_mock_footprint(
                app_id="com.test.app",
                display_name="Test App",
                profile_urn="urn:app:test:1",
                is_sandboxed=True,
            )
            saved_count = mapper.save_directory_mappings(entries, conn=conn)
            if saved_count != len(entries):
                issues.append(f"Failed to save all directory entries: saved {saved_count}/{len(entries)}")
                functional_verification_valid = False

            retrieved = mapper.get_directory_mappings(profile_urn="urn:app:test:1", conn=conn)
            if len(retrieved) != len(entries):
                issues.append(f"Retrieved mappings count mismatch: {len(retrieved)} vs {len(entries)}")
                functional_verification_valid = False

            db_summary = mapper.get_footprint_summary(profile_urn="urn:app:test:1", conn=conn)
            if not db_summary:
                issues.append("Failed to retrieve footprint summary from v_application_footprint_summary.")
                functional_verification_valid = False
            elif db_summary.total_directories_mapped != len(entries):
                issues.append(f"Footprint summary mapped count mismatch: {db_summary.total_directories_mapped} vs {len(entries)}")
                functional_verification_valid = False

            # Test rollback of migration 0027 to 26
            migrator.rollback_to(26, conn=conn)
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_directory_mappings';")
            if cursor.fetchone():
                issues.append("Migration 0027 rollback failed: table still exists.")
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

        return DirectoryMappingAuditResult(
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
