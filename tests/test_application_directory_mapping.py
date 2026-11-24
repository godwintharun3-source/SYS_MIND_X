"""Automated test suite for Day 096: Map application bundles to installed files and support directories.

Verifies:
- INV-DIR-01: Deterministic Directory Categorization (strictly typed DirectoryCategory enum).
- INV-DIR-02: Non-Surveillance Privacy Boundary (SC-04: rejects personal user data and document formats).
- INV-DIR-03: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe must always be False/0).
- INV-DIR-04: Component Ownership Protection (SC-02: user-managed directories isolated from autonomous system maintenance).
- INV-DIR-05: Zero Ambient Shell Authority (SC-01: pure Python pathlib/os.scandir without du, find, ls, rm).
- INV-DIR-06: Traversal & Symlink Safety (depth limit, file count limit, non-follow symlinks, graceful error handling).
- INV-DIR-07: Dual-Scope Topology Resolution (segregation of system-wide /Library from user-level ~/Library).
- INV-DIR-08: Relational Referential Integrity (foreign key cascade to application_profiles).
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from system_mind.applications.directory_mapper import (
    ApplicationDirectoryEntry,
    ApplicationDirectoryMapper,
    ApplicationFootprintSummary,
    DirectoryCategory,
    estimate_directory_footprint,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.directory_mapping import (
    DirectoryMappingAuditResult,
    DirectoryMappingValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestApplicationDirectoryMapping(unittest.TestCase):
    """Test suite for application bundle and support directory mapping."""

    def setUp(self) -> None:
        """Create fresh in-memory database with all migrations applied."""
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        self.migrator.apply_all(self.conn)
        self.engine = ApplicationProfileEngine(conn=self.conn)
        self.mapper = ApplicationDirectoryMapper(self.conn)

    def tearDown(self) -> None:
        """Close database connection."""
        self.conn.close()

    # -------------------------------------------------------------------------
    # 1. Safety Critical Tests (SC-01, SC-02, SC-03, SC-04)
    # -------------------------------------------------------------------------

    def test_sc03_scan_proves_safe_entry_rejection(self) -> None:
        """SC-03: ApplicationDirectoryEntry must strictly reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
            ApplicationDirectoryEntry(
                mapping_id="m1",
                profile_urn="urn:app:test",
                app_id="com.test.app",
                directory_type=DirectoryCategory.BUNDLE_ROOT,
                path="/Applications/Test.app",
                is_user_level=False,
                path_exists=True,
                scan_proves_safe=True,  # type: ignore
            )
        self.assertIn("SC-03", str(ctx.exception))

    def test_sc03_scan_proves_safe_summary_rejection(self) -> None:
        """SC-03: ApplicationFootprintSummary must strictly reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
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
        self.assertIn("SC-03", str(ctx.exception))

    def test_sc04_privacy_boundary_personal_user_folders(self) -> None:
        """SC-04: Non-surveillance boundary strictly rejects paths inside personal folders."""
        forbidden_paths = [
            "/Users/test/Documents/Financials.xlsx",
            "/Users/test/Desktop/meeting_notes.txt",
            "/Users/test/Downloads/TaxReturn.pdf",
            "/Users/test/Pictures/vacation.jpg",
            "/Users/test/Movies/family.mp4",
            "/Users/test/Music/song.mp3",
        ]
        for path in forbidden_paths:
            with self.assertRaises(ValueError) as ctx:
                ApplicationDirectoryMapper.validate_privacy_boundary(path)
            self.assertIn("SC-04", str(ctx.exception))

    def test_sc04_privacy_boundary_private_credentials(self) -> None:
        """SC-04: Non-surveillance boundary strictly rejects private credential paths."""
        cred_paths = [
            "/Users/test/.ssh/id_rsa",
            "/Users/test/.aws/credentials",
            "/Users/test/.gnupg/secring.gpg",
            "/Users/test/.kube/config",
        ]
        for path in cred_paths:
            with self.assertRaises(ValueError) as ctx:
                ApplicationDirectoryMapper.validate_privacy_boundary(path)
            self.assertIn("SC-04", str(ctx.exception))

    def test_sc04_privacy_boundary_document_extensions(self) -> None:
        """SC-04: Non-surveillance boundary strictly rejects personal document file extensions."""
        doc_files = [
            "/Library/Application Support/app/user_memo.docx",
            "/Library/Application Support/app/sheet.xlsx",
            "/Library/Application Support/app/presentation.key",
            "/Library/Application Support/app/document.pages",
        ]
        for path in doc_files:
            with self.assertRaises(ValueError) as ctx:
                ApplicationDirectoryMapper.validate_privacy_boundary(path)
            self.assertIn("SC-04", str(ctx.exception))

    def test_sc02_component_ownership_isolation(self) -> None:
        """SC-02: Files belonging to USER_MANAGED applications are isolated from autonomous maintenance."""
        user_profile = ApplicationProfile(
            app_id="com.sublimetext.4",
            display_name="Sublime Text",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.USER_LOCAL,
            install_path="/Applications/Sublime Text.app",
            executable_path="/Applications/Sublime Text.app/Contents/MacOS/sublime_text",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user",
            is_excluded_from_autonomous_updates=True,
        )
        verdict = self.mapper.evaluate_ownership_isolation(user_profile)
        self.assertFalse(verdict["is_autonomous_maintenance_allowed"])
        self.assertFalse(verdict["is_autonomous_deletion_allowed"])
        self.assertIn("SC-02", verdict["reason"])
        self.assertFalse(verdict["scan_proves_safe"])

        # System profile permits governed maintenance
        sys_profile = ApplicationProfile(
            app_id="com.apple.Safari",
            display_name="Safari",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app",
            executable_path="/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="system",
            is_excluded_from_autonomous_updates=False,
        )
        sys_verdict = self.mapper.evaluate_ownership_isolation(sys_profile)
        self.assertTrue(sys_verdict["is_autonomous_maintenance_allowed"])
        self.assertFalse(sys_verdict["is_autonomous_deletion_allowed"])

    def test_sc01_ast_safety_zero_ambient_shell(self) -> None:
        """SC-01: Verify directory mapping modules do not use shell=True or os.system."""
        files_to_check = [
            ROOT_DIR / "src/system_mind/applications/directory_mapper.py",
            ROOT_DIR / "src/system_mind/packaging/directory_mapping.py",
            ROOT_DIR / "tools/detect_application_directories.py",
        ]
        for f in files_to_check:
            tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            self.fail(f"AST Safety violation: shell=True found in {f}")
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                        if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                            self.fail(f"AST Safety violation: os.system found in {f}")

    # -------------------------------------------------------------------------
    # 2. Path Resolution & Footprint Estimation Tests
    # -------------------------------------------------------------------------

    def test_gui_path_resolution(self) -> None:
        """Verify standard candidate support directory resolution for macOS GUI applications."""
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_home = Path(temp_dir) / "fake_user"
            fake_home.mkdir(parents=True, exist_ok=True)

            candidates = self.mapper.resolve_gui_application_paths(
                bundle_id="com.google.Chrome",
                display_name="Google Chrome",
                install_path="/Applications/Google Chrome.app",
                user_home=fake_home,
            )

            categories = {c[0] for c in candidates}
            self.assertIn(DirectoryCategory.BUNDLE_ROOT, categories)
            self.assertIn(DirectoryCategory.APPLICATION_SUPPORT, categories)
            self.assertIn(DirectoryCategory.PREFERENCES, categories)
            self.assertIn(DirectoryCategory.CACHES, categories)
            self.assertIn(DirectoryCategory.LOGS, categories)
            self.assertIn(DirectoryCategory.CONTAINER, categories)
            self.assertIn(DirectoryCategory.LAUNCH_AGENT, categories)
            self.assertIn(DirectoryCategory.SAVED_STATE, categories)
            self.assertIn(DirectoryCategory.WEBKIT_STORAGE, categories)

            # Check separation of system-wide vs user-level
            user_entries = [c for c in candidates if c[2] is True]
            system_entries = [c for c in candidates if c[2] is False]
            self.assertTrue(len(user_entries) > 0)
            self.assertTrue(len(system_entries) > 0)

    def test_cli_path_resolution(self) -> None:
        """Verify candidate support paths for command-line tools."""
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_home = Path(temp_dir) / "fake_user"
            fake_home.mkdir(parents=True, exist_ok=True)

            candidates = self.mapper.resolve_cli_tool_paths(
                executable_path="/opt/homebrew/bin/ripgrep",
                install_path="/opt/homebrew/bin/ripgrep",
                app_id="ripgrep",
                display_name="ripgrep",
                user_home=fake_home,
            )

            categories = {c[0] for c in candidates}
            self.assertIn(DirectoryCategory.CLI_BINARY, categories)
            self.assertIn(DirectoryCategory.CLI_CONFIG, categories)
            self.assertIn(DirectoryCategory.CLI_DATA, categories)
            self.assertIn(DirectoryCategory.CACHES, categories)

    def test_directory_footprint_estimation_pure_python(self) -> None:
        """INV-DIR-05: Footprint estimation calculates size and file counts without shell tools."""
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir) / "test_app_support"
            base_dir.mkdir(parents=True, exist_ok=True)

            # Create test files
            (base_dir / "config.json").write_text('{"key": "value"}', encoding="utf-8")
            sub_dir = base_dir / "cache"
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "data.bin").write_bytes(b"\x00" * 1024)
            (sub_dir / "log.txt").write_text("log line\n", encoding="utf-8")

            total_bytes, file_count = estimate_directory_footprint(base_dir)
            self.assertEqual(file_count, 3)
            self.assertGreater(total_bytes, 1024)

    def test_directory_footprint_symlink_safety(self) -> None:
        """INV-DIR-06: Footprint estimation does not follow directory symlinks."""
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir) / "app_dir"
            base_dir.mkdir(parents=True, exist_ok=True)
            external_dir = Path(temp_dir) / "external_dir"
            external_dir.mkdir(parents=True, exist_ok=True)

            (base_dir / "file1.txt").write_text("content", encoding="utf-8")
            (external_dir / "huge_file.bin").write_bytes(b"\x00" * 100000)

            # Create symlink inside base_dir pointing to external_dir
            symlink_p = base_dir / "external_link"
            try:
                symlink_p.symlink_to(external_dir, target_is_directory=True)
            except OSError:
                # If symlinks cannot be created on test environment, skip symlink assertion
                return

            total_bytes, file_count = estimate_directory_footprint(base_dir)
            # Should count file1.txt, but ignore the directory symlink
            self.assertEqual(file_count, 1)
            self.assertLess(total_bytes, 100000)

    # -------------------------------------------------------------------------
    # 3. Database Schema, Migration, and Cascade Tests
    # -------------------------------------------------------------------------

    def test_migration_0027_apply_and_rollback(self) -> None:
        """Verify migration 0027 creates table and view, and rolls back cleanly."""
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA table_info(application_directory_mappings);")
        cols = {r["name"] for r in cursor.fetchall()}
        self.assertIn("mapping_id", cols)
        self.assertIn("profile_urn", cols)
        self.assertIn("directory_type", cols)
        self.assertIn("path", cols)
        self.assertIn("path_exists", cols)
        self.assertIn("estimated_size_bytes", cols)
        self.assertIn("file_count", cols)
        self.assertIn("scan_proves_safe", cols)

        # Rollback migration 0027 to 26
        self.migrator.rollback_to(26, conn=self.conn)
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_directory_mappings';")
        self.assertIsNone(cursor.fetchone())
        cursor.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='v_application_footprint_summary';")
        self.assertIsNone(cursor.fetchone())

        # Re-apply to leave database clean
        self.migrator.apply_all(self.conn)

    def test_migration_0027_check_constraint_scan_proves_safe(self) -> None:
        """Migration 0027 check constraint rejects scan_proves_safe = 1."""
        # Insert prerequisite profile
        self._insert_dummy_profile("com.test.check", "urn:app:test:check")

        cursor = self.conn.cursor()
        with self.assertRaises(sqlite3.IntegrityError):
            cursor.execute(
                """
                INSERT INTO application_directory_mappings (
                    mapping_id, profile_urn, app_id, directory_type, path,
                    is_user_level, path_exists, estimated_size_bytes, file_count,
                    discovered_at, scan_proves_safe
                ) VALUES (
                    'm_invalid', 'urn:app:test:check', 'com.test.check', 'BUNDLE_ROOT', '/Applications/Test.app',
                    0, 1, 1000, 10, '2026-11-24T00:00:00Z', 1
                )
                """
            )
            self.conn.commit()

    def test_migration_0027_foreign_key_cascade(self) -> None:
        """Deleting an application profile cascades to delete its directory mappings."""
        urn = "urn:app:test:cascade"
        self._insert_dummy_profile("com.test.cascade", urn)

        entry = ApplicationDirectoryEntry(
            mapping_id="map_cascade",
            profile_urn=urn,
            app_id="com.test.cascade",
            directory_type=DirectoryCategory.BUNDLE_ROOT,
            path="/Applications/Cascade.app",
            is_user_level=False,
            path_exists=True,
            estimated_size_bytes=5000,
            file_count=12,
            scan_proves_safe=False,
        )
        self.mapper.save_directory_mappings([entry])

        mappings = self.mapper.get_directory_mappings(profile_urn=urn)
        self.assertEqual(len(mappings), 1)

        # Delete profile
        self.conn.execute("DELETE FROM application_profiles WHERE profile_urn = ?", (urn,))
        self.conn.commit()

        # Mappings should be deleted by cascade
        mappings_after = self.mapper.get_directory_mappings(profile_urn=urn)
        self.assertEqual(len(mappings_after), 0)

    # -------------------------------------------------------------------------
    # 4. Profile Engine Integration & Footprint Summary Tests
    # -------------------------------------------------------------------------

    def test_map_and_save_directories_profile_engine(self) -> None:
        """Verify ApplicationProfileEngine.map_and_save_directories and get_footprint_summary."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            fake_home = temp_path / "user_home"
            fake_home.mkdir(parents=True, exist_ok=True)

            # Create fake application bundle and support dir
            fake_app = temp_path / "DemoApp.app"
            fake_app.mkdir(parents=True, exist_ok=True)
            (fake_app / "Info.plist").write_text("<plist></plist>", encoding="utf-8")

            fake_support = fake_home / "Library/Application Support/DemoApp"
            fake_support.mkdir(parents=True, exist_ok=True)
            (fake_support / "config.db").write_bytes(b"\x00" * 4096)

            profile = ApplicationProfile(
                app_id="com.demo.app",
                display_name="DemoApp",
                bundle_id="com.demo.app",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path=str(fake_app),
                executable_path=str(fake_app / "Contents/MacOS/DemoApp"),
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
            )
            self.engine.save_profile(profile)

            mappings = self.engine.map_and_save_directories(
                profile=profile,
                user_home=fake_home,
                calculate_sizes=True,
                only_existing=False,
            )
            self.assertTrue(len(mappings) > 0)

            # Check footprint summary from view
            summary = self.engine.get_footprint_summary(app_id="com.demo.app")
            self.assertIsNotNone(summary)
            self.assertEqual(summary.app_id, "com.demo.app")
            self.assertGreaterEqual(summary.existing_directories_count, 2)
            self.assertGreaterEqual(summary.total_file_count, 2)
            self.assertGreaterEqual(summary.total_estimated_size_bytes, 4096)
            self.assertFalse(summary.scan_proves_safe)

    def test_directory_mappings_query_filters(self) -> None:
        """Verify filtering directory mappings by directory_type and only_existing."""
        urn = "urn:app:test:filters"
        self._insert_dummy_profile("com.test.filters", urn)

        entries = [
            ApplicationDirectoryEntry(
                mapping_id="m_b",
                profile_urn=urn,
                app_id="com.test.filters",
                directory_type=DirectoryCategory.BUNDLE_ROOT,
                path="/Applications/Filters.app",
                is_user_level=False,
                path_exists=True,
                estimated_size_bytes=1000,
                file_count=5,
            ),
            ApplicationDirectoryEntry(
                mapping_id="m_c",
                profile_urn=urn,
                app_id="com.test.filters",
                directory_type=DirectoryCategory.CACHES,
                path="/Users/demo/Library/Caches/com.test.filters",
                is_user_level=True,
                path_exists=True,
                estimated_size_bytes=500,
                file_count=2,
            ),
            ApplicationDirectoryEntry(
                mapping_id="m_l",
                profile_urn=urn,
                app_id="com.test.filters",
                directory_type=DirectoryCategory.LOGS,
                path="/Library/Logs/Filters",
                is_user_level=False,
                path_exists=False,
                estimated_size_bytes=0,
                file_count=0,
            ),
        ]
        self.mapper.save_directory_mappings(entries)

        # Filter by type
        caches = self.mapper.get_directory_mappings(profile_urn=urn, directory_type=DirectoryCategory.CACHES)
        self.assertEqual(len(caches), 1)
        self.assertEqual(caches[0].directory_type, DirectoryCategory.CACHES)

        # Filter only existing
        existing = self.mapper.get_directory_mappings(profile_urn=urn, only_existing=True)
        self.assertEqual(len(existing), 2)

    def test_mock_footprint_generation(self) -> None:
        """Verify deterministic mock footprint generation."""
        entries, summary = self.mapper.generate_mock_footprint(
            app_id="com.google.Chrome",
            display_name="Google Chrome",
            is_sandboxed=True,
        )
        self.assertEqual(len(entries), 9)  # 8 standard + 1 container
        self.assertEqual(summary.total_directories_mapped, 9)
        self.assertGreater(summary.total_estimated_size_bytes, 0)
        self.assertFalse(summary.scan_proves_safe)

    # -------------------------------------------------------------------------
    # 5. Packaging & CLI Execution Tests
    # -------------------------------------------------------------------------

    def test_packaging_audit_passes(self) -> None:
        """Verify that DirectoryMappingValidator packaging audit passes with 0 issues."""
        result = DirectoryMappingValidator.audit(ROOT_DIR)
        self.assertTrue(result.valid, f"Packaging audit failed: {result.issues}")
        self.assertEqual(len(result.issues), 0)
        self.assertTrue(result.module_present)
        self.assertTrue(result.migration_present)
        self.assertTrue(result.design_note_present)
        self.assertTrue(result.tool_present)
        self.assertTrue(result.ast_safety_valid)
        self.assertTrue(result.charter_invariants_valid)
        self.assertTrue(result.functional_verification_valid)
        self.assertFalse(result.scan_proves_safe)

    def test_cli_tool_audit_execution(self) -> None:
        """Verify running `tools/detect_application_directories.py --audit --json`."""
        proc = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_application_directories.py"), "--audit", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"CLI --audit failed: {proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertTrue(data["valid"])
        self.assertEqual(len(data["issues"]), 0)
        self.assertFalse(data["scan_proves_safe"])

    def test_cli_tool_mock_execution(self) -> None:
        """Verify running `tools/detect_application_directories.py --mock --json`."""
        proc = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_application_directories.py"), "--mock", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"CLI --mock failed: {proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertIn("summary", data)
        self.assertIn("entries", data)
        self.assertFalse(data["summary"]["scan_proves_safe"])
        self.assertEqual(data["summary"]["app_id"], "com.google.Chrome")

    def test_cli_tool_check_isolation_execution(self) -> None:
        """Verify running `tools/detect_application_directories.py --check-isolation`."""
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "tools/detect_application_directories.py"),
                "--check-isolation",
                "com.google.Chrome",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"CLI --check-isolation failed: {proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertEqual(data["ownership"], "USER_MANAGED")
        self.assertFalse(data["is_autonomous_maintenance_allowed"])
        self.assertFalse(data["scan_proves_safe"])

    # -------------------------------------------------------------------------
    # Helper Methods
    # -------------------------------------------------------------------------

    def _insert_dummy_profile(self, app_id: str, profile_urn: str) -> None:
        """Insert a minimal valid application profile into DB to satisfy foreign keys."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO application_profiles (
                profile_urn, device_id, app_id, display_name, architecture,
                ownership, app_category, install_scope, install_path, executable_path,
                is_excluded_from_autonomous_updates, observed_at,
                provenance_source, scan_proves_safe
            ) VALUES (
                ?, 'default', ?, 'Test App', 'arm64',
                'USER_MANAGED', 'USER_DESKTOP_GUI', 'SYSTEM_WIDE', '/Applications/Test.app',
                '/Applications/Test.app/Contents/MacOS/Test', 1, '2026-11-24T00:00:00Z',
                'test', 0
            )
            """,
            (profile_urn, app_id),
        )
        self.conn.commit()


if __name__ == "__main__":
    unittest.main()
