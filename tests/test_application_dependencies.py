"""Automated test suite for Day 098: Map applications to declared and observed dependencies.

Verifies:
- INV-DEP-01: Dual-Mode Dependency Introspection (declared Mach-O & observed runtime).
- INV-DEP-02: Strictly Typed Dependency Taxonomy (DependencyCategory, DetectionNature, LinkageType).
- INV-DEP-03: Component Ownership & ABI Breakage Protection (SC-02: user-managed protection).
- INV-DEP-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-DEP-05: Non-Surveillance Privacy Boundary (SC-04: no personal user content or memory scraping).
- INV-DEP-06: Zero Ambient Shell Authority (SC-01: AST check for zero shell=True/os.system).
- INV-DEP-07: RPATH & Bundle Resolution (resolving @rpath, @executable_path, @loader_path).
- INV-DEP-08: Relational Persistence & Aggregation (migration 0029 & summary view).
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest

from system_mind.applications.dependency_mapper import (
    ApplicationDependencyEntry,
    ApplicationDependencyMapper,
    ApplicationDependencySummary,
    DependencyCategory,
    DetectionNature,
    LinkageType,
    RawDependencyDeclaration,
    categorize_dependency_path,
    format_version,
    parse_macho_load_commands,
    resolve_rpath_variable,
    validate_privacy_boundary,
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
from system_mind.packaging.dependency_mapping import (
    ApplicationDependencyAuditResult,
    ApplicationDependencyValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestApplicationDependencies(unittest.TestCase):
    """Test suite for application declared and observed dependency mapping."""

    def setUp(self) -> None:
        """Create fresh in-memory database with all migrations applied."""
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        self.migrator.apply_all(self.conn)
        self.engine = ApplicationProfileEngine(conn=self.conn)
        self.mapper = ApplicationDependencyMapper(conn=self.conn, device_id="default")

        # Seed sample application profiles
        self.chrome_profile = ApplicationProfile(
            app_id="com.google.Chrome",
            display_name="Google Chrome",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Google Chrome.app",
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user",
            bundle_id="com.google.Chrome",
            version="125.0.6422.142",
            is_excluded_from_autonomous_updates=True,
            scan_proves_safe=False,
        )
        self.engine.save_profile(self.chrome_profile)

        self.safari_profile = ApplicationProfile(
            app_id="com.apple.Safari",
            display_name="Safari",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Safari.app",
            executable_path="/Applications/Safari.app/Contents/MacOS/Safari",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="system",
            bundle_id="com.apple.Safari",
            version="17.5",
            is_excluded_from_autonomous_updates=False,
            scan_proves_safe=False,
        )
        self.engine.save_profile(self.safari_profile)

    def tearDown(self) -> None:
        """Close in-memory database."""
        self.conn.close()

    def test_charter_safety_sc01_zero_ambient_shell(self) -> None:
        """Invariant SC-01: Verify AST of Day 098 files contains zero shell=True and zero os.system."""
        files_to_check = [
            ROOT_DIR / "src/system_mind/applications/dependency_mapper.py",
            ROOT_DIR / "src/system_mind/packaging/dependency_mapping.py",
            ROOT_DIR / "tools/detect_application_dependencies.py",
        ]
        for fpath in files_to_check:
            tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=str(fpath))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                            self.assertNotEqual(
                                kw.value.value,
                                True,
                                f"shell=True found in {fpath} at line {node.lineno}",
                            )
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                        if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                            self.fail(f"os.system found in {fpath} at line {node.lineno}")

    def test_charter_safety_sc02_user_managed_abi_protection(self) -> None:
        """Invariant SC-02: Verify shared dependencies relied on by user apps are protected from autonomous modification."""
        # Map a user application relying on a shared library
        dep_entry = ApplicationDependencyEntry(
            mapping_id="dep_ssl_1",
            device_id="default",
            profile_urn="urn:system_mind:app:default:com.google.Chrome",
            app_id="com.google.Chrome",
            dependency_name="libssl.3.dylib",
            dependency_path="/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
            resolved_path="/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
            dependency_category=DependencyCategory.USER_SHARED_LIBRARY,
            detection_nature=DetectionNature.OBSERVED,
            linkage_type=LinkageType.RUNTIME_LOAD,
            is_system_provided=False,
            is_user_managed_protected=True,
            path_exists=True,
            version_compatibility="3.0.0",
            mapped_at="2026-11-24T00:00:00Z",
            scan_proves_safe=False,
        )
        self.mapper.save_dependency_mappings([dep_entry], conn=self.conn)

        verdict = self.mapper.evaluate_dependency_protection(
            "/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
            conn=self.conn,
        )
        self.assertTrue(verdict["is_user_managed_protected"])
        self.assertFalse(verdict["is_autonomous_update_allowed"])
        self.assertFalse(verdict["is_autonomous_modification_allowed"])
        self.assertIn("com.google.Chrome", verdict["dependent_apps"])
        self.assertFalse(verdict["scan_proves_safe"])

    def test_charter_safety_sc03_scan_proves_safe_rejection(self) -> None:
        """Invariant SC-03: Verify dataclasses raise ValueError when scan_proves_safe=True."""
        with self.assertRaises(ValueError):
            ApplicationDependencyEntry(
                mapping_id="bad_dep",
                device_id="default",
                profile_urn="urn:system_mind:app:default:com.google.Chrome",
                app_id="com.google.Chrome",
                dependency_name="Foundation.framework",
                dependency_path="/System/Library/Frameworks/Foundation.framework",
                resolved_path="/System/Library/Frameworks/Foundation.framework",
                dependency_category=DependencyCategory.SYSTEM_FRAMEWORK,
                detection_nature=DetectionNature.DECLARED,
                linkage_type=LinkageType.DYNAMIC_LINK,
                is_system_provided=True,
                is_user_managed_protected=False,
                path_exists=True,
                scan_proves_safe=True,  # type: ignore
            )

        with self.assertRaises(ValueError):
            ApplicationDependencySummary(
                profile_urn="urn:system_mind:app:default:com.google.Chrome",
                app_id="com.google.Chrome",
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

    def test_charter_safety_sc03_migration_check_constraint(self) -> None:
        """Invariant SC-03: Verify SQLite CHECK constraint rejects scan_proves_safe=1."""
        cursor = self.conn.cursor()
        with self.assertRaises(sqlite3.IntegrityError):
            cursor.execute(
                """
                INSERT INTO application_dependency_mappings (
                    mapping_id, device_id, profile_urn, app_id, dependency_name,
                    dependency_path, resolved_path, dependency_category, detection_nature,
                    linkage_type, is_system_provided, is_user_managed_protected, path_exists,
                    version_compatibility, mapped_at, scan_proves_safe
                ) VALUES (
                    'inv_test', 'default', 'urn:system_mind:app:default:com.google.Chrome',
                    'com.google.Chrome', 'test.dylib', '/usr/lib/test.dylib', '/usr/lib/test.dylib',
                    'SYSTEM_FRAMEWORK', 'DECLARED', 'DYNAMIC_LINK', 1, 0, 1, '1.0',
                    '2026-11-24T00:00:00Z', 1
                )
                """
            )

    def test_charter_safety_sc04_non_surveillance_boundary(self) -> None:
        """Invariant SC-04: Verify rejection of personal user folders and documents."""
        forbidden_paths = [
            "/Users/alice/Documents/plan.dylib",
            "/Users/bob/Desktop/secret.dylib",
            "/Users/charlie/Downloads/unknown.dylib",
            "/Users/david/.ssh/id_rsa",
            "/Users/eve/.aws/credentials",
            "/Applications/MyApp.app/Contents/Resources/notes.docx",
            "/Applications/MyApp.app/Contents/Resources/summary.pdf",
        ]
        for path in forbidden_paths:
            with self.assertRaises(ValueError, msg=f"Should reject forbidden path: {path}"):
                validate_privacy_boundary(path)

        # Allowed paths must not raise
        allowed_paths = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/usr/lib/libSystem.B.dylib",
            "/opt/homebrew/lib/libssl.dylib",
            "/System/Library/Frameworks/Cocoa.framework/Cocoa",
        ]
        for path in allowed_paths:
            validate_privacy_boundary(path)

    def test_version_formatting(self) -> None:
        """Verify format_version decodes 32-bit Mach-O version packed integers."""
        # 0x00010203 -> major 1, minor 2, patch 3
        ver_int = (1 << 16) | (2 << 8) | 3
        self.assertEqual(format_version(ver_int), "1.2.3")
        self.assertEqual(format_version(0), "")

    def test_macho_load_command_parsing_synthetic_64bit(self) -> None:
        """Verify pure Python parser correctly extracts LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_RPATH from Mach-O 64-bit."""
        with tempfile.NamedTemporaryFile(suffix=".dylib", delete=False) as tf:
            temp_path = tf.name

        try:
            # Build synthetic 64-bit Mach-O binary
            # Header: magic(4), cputype(4), cpusubtype(4), filetype(4), ncmds(4), sizeofcmds(4), flags(4), reserved(4) = 32 bytes
            magic = 0xFEEDFACF  # MH_MAGIC_64
            cputype = 0x01000007  # CPU_TYPE_X86_64
            cpusubtype = 3
            filetype = 2  # MH_EXECUTE
            ncmds = 3
            flags = 0

            # Command 1: LC_LOAD_DYLIB (0x0C) -> /usr/lib/libSystem.B.dylib
            cmd1_type = 0x0C
            dylib1_str = b"/usr/lib/libSystem.B.dylib\x00"
            cmd1_name_offset = 24
            cmd1_size = 24 + len(dylib1_str)
            # pad to multiple of 8
            pad1 = (8 - (cmd1_size % 8)) % 8
            cmd1_size += pad1
            dylib1_str += b"\x00" * pad1
            cmd1_bytes = struct.pack("<IIIIII", cmd1_type, cmd1_size, cmd1_name_offset, 0, 0x00010000, 0x00010000) + dylib1_str

            # Command 2: LC_LOAD_WEAK_DYLIB (0x80000018) -> /usr/lib/libweak.dylib
            cmd2_type = 0x18 | 0x80000000
            dylib2_str = b"/usr/lib/libweak.dylib\x00"
            cmd2_name_offset = 24
            cmd2_size = 24 + len(dylib2_str)
            pad2 = (8 - (cmd2_size % 8)) % 8
            cmd2_size += pad2
            dylib2_str += b"\x00" * pad2
            cmd2_bytes = struct.pack("<IIIIII", cmd2_type, cmd2_size, cmd2_name_offset, 0, 0x00020000, 0x00020000) + dylib2_str

            # Command 3: LC_RPATH (0x8000001C) -> @executable_path/../Frameworks
            cmd3_type = 0x1C | 0x80000000
            rpath_str = b"@executable_path/../Frameworks\x00"
            cmd3_path_offset = 12
            cmd3_size = 12 + len(rpath_str)
            pad3 = (8 - (cmd3_size % 8)) % 8
            cmd3_size += pad3
            rpath_str += b"\x00" * pad3
            cmd3_bytes = struct.pack("<III", cmd3_type, cmd3_size, cmd3_path_offset) + rpath_str

            sizeofcmds = len(cmd1_bytes) + len(cmd2_bytes) + len(cmd3_bytes)
            header = struct.pack("<IIIIIIII", magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, 0)

            with open(temp_path, "wb") as f:
                f.write(header + cmd1_bytes + cmd2_bytes + cmd3_bytes)

            decls, rpaths = parse_macho_load_commands(temp_path)
            self.assertEqual(len(decls), 2)
            self.assertEqual(decls[0].raw_path, "/usr/lib/libSystem.B.dylib")
            self.assertEqual(decls[0].linkage_type, LinkageType.DYNAMIC_LINK)
            self.assertEqual(decls[1].raw_path, "/usr/lib/libweak.dylib")
            self.assertEqual(decls[1].linkage_type, LinkageType.WEAK_LINK)

            self.assertEqual(len(rpaths), 1)
            self.assertEqual(rpaths[0], "@executable_path/../Frameworks")

        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_macho_load_command_parsing_synthetic_fat(self) -> None:
        """Verify pure Python parser correctly navigates universal / Fat binary headers."""
        with tempfile.NamedTemporaryFile(suffix=".dylib", delete=False) as tf:
            temp_path = tf.name

        try:
            # Build synthetic thin 64-bit binary
            magic = 0xFEEDFACF
            cputype = 0x01000007
            cpusubtype = 3
            filetype = 2
            ncmds = 1
            cmd_type = 0x0C
            dylib_str = b"/usr/lib/libSystem.B.dylib\x00"
            cmd_name_offset = 24
            cmd_size = 24 + len(dylib_str)
            pad = (8 - (cmd_size % 8)) % 8
            cmd_size += pad
            dylib_str += b"\x00" * pad
            cmd_bytes = struct.pack("<IIIIII", cmd_type, cmd_size, cmd_name_offset, 0, 0x00010000, 0x00010000) + dylib_str
            sizeofcmds = len(cmd_bytes)
            thin_header = struct.pack("<IIIIIIII", magic, cputype, cpusubtype, filetype, ncmds, sizeofcmds, 0, 0)
            thin_slice = thin_header + cmd_bytes

            # Build fat header
            # Fat header: magic(4), nfat_arch(4) = 8 bytes
            # Arch struct: cputype(4), cpusubtype(4), offset(4), size(4), align(4) = 20 bytes
            fat_magic = 0xCAFEBABE
            nfat_arch = 1
            offset = 4096  # page aligned slice
            size = len(thin_slice)
            align = 12

            fat_header = struct.pack(">II", fat_magic, nfat_arch)
            arch_entry = struct.pack(">IIIII", cputype, cpusubtype, offset, size, align)

            padding = b"\x00" * (offset - (len(fat_header) + len(arch_entry)))

            with open(temp_path, "wb") as f:
                f.write(fat_header + arch_entry + padding + thin_slice)

            decls, rpaths = parse_macho_load_commands(temp_path)
            self.assertEqual(len(decls), 1)
            self.assertEqual(decls[0].raw_path, "/usr/lib/libSystem.B.dylib")

        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_macho_parsing_real_system_binary_on_darwin(self) -> None:
        """Verify parsing a real macOS system binary without external subshells."""
        if sys.platform != "darwin" or not os.path.exists("/bin/ls"):
            self.skipTest("Not on macOS or /bin/ls missing.")

        decls, rpaths = parse_macho_load_commands("/bin/ls")
        paths = [d.raw_path for d in decls]
        self.assertIn("/usr/lib/libSystem.B.dylib", paths)

    def test_dependency_categorization(self) -> None:
        """Verify categorize_dependency_path classifies frameworks, libraries and packages accurately."""
        test_cases = [
            ("/System/Library/Frameworks/Cocoa.framework/Versions/A/Cocoa", DependencyCategory.SYSTEM_FRAMEWORK, True),
            ("/usr/lib/libSystem.B.dylib", DependencyCategory.SYSTEM_FRAMEWORK, True),
            ("@rpath/MyFramework.framework/MyFramework", DependencyCategory.BUNDLED_FRAMEWORK, False),
            ("/Applications/App.app/Contents/Frameworks/Helper.framework/Helper", DependencyCategory.BUNDLED_FRAMEWORK, False),
            ("/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib", DependencyCategory.USER_SHARED_LIBRARY, False),
            ("/usr/local/lib/libcustom.dylib", DependencyCategory.USER_SHARED_LIBRARY, False),
            ("/Users/alice/.cargo/bin/libmycrate.dylib", DependencyCategory.PACKAGE_DEPENDENCY, False),
            ("/Users/alice/.npm-global/lib/node_modules/addon.node", DependencyCategory.PACKAGE_DEPENDENCY, False),
            ("/Applications/App.app/Contents/PlugIns/MyPlugin.bundle/MyPlugin", DependencyCategory.DYNAMIC_PLUGIN, False),
            ("/random/path/library.so", DependencyCategory.UNKNOWN, False),
        ]
        for path, expected_cat, expected_sys in test_cases:
            cat, is_sys = categorize_dependency_path(path)
            self.assertEqual(cat, expected_cat, f"Mismatch for {path}")
            self.assertEqual(is_sys, expected_sys, f"System flag mismatch for {path}")

    def test_rpath_resolution(self) -> None:
        """Verify resolve_rpath_variable expands @executable_path, @loader_path, and @rpath."""
        exec_path = "/Applications/Foo.app/Contents/MacOS/Foo"
        bundle_root = "/Applications/Foo.app"

        # @executable_path
        resolved = resolve_rpath_variable(
            "@executable_path/../Frameworks/Bar.framework/Bar",
            executable_path=exec_path,
            bundle_root=bundle_root,
        )
        self.assertEqual(resolved, "/Applications/Foo.app/Contents/Frameworks/Bar.framework/Bar")

        # @rpath with rpaths list
        rpaths = ["@executable_path/../Frameworks"]
        resolved_rpath = resolve_rpath_variable(
            "@rpath/Bar.framework/Bar",
            executable_path=exec_path,
            bundle_root=bundle_root,
            rpaths=rpaths,
        )
        self.assertEqual(resolved_rpath, "/Applications/Foo.app/Contents/Frameworks/Bar.framework/Bar")

    def test_dual_mode_mapping_engine(self) -> None:
        """Verify ApplicationDependencyMapper maps declared and observed libraries, merging into BOTH."""
        profile = ApplicationProfile(
            app_id="com.example.DemoApp",
            display_name="Demo App",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/DemoApp.app",
            executable_path="/Applications/DemoApp.app/Contents/MacOS/DemoApp",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user",
            bundle_id="com.example.DemoApp",
            version="1.0.0",
            is_excluded_from_autonomous_updates=True,
            scan_proves_safe=False,
        )
        self.engine.save_profile(profile)

        # Mock observed libraries loaded in process
        observed = [
            "/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation",
            "/opt/homebrew/lib/libsqlite3.dylib",
        ]

        # Map dependencies (with non-existent binary fallback to observed)
        entries = self.mapper.map_application_dependencies(
            profile=profile,
            observed_libraries=observed,
            conn=self.conn,
            save=True,
        )

        self.assertEqual(len(entries), 2)
        summary = self.mapper.get_dependency_summary(app_id="com.example.DemoApp", conn=self.conn)
        self.assertIsNotNone(summary)
        self.assertEqual(summary.total_dependency_count, 2)
        self.assertEqual(summary.system_framework_count, 1)
        self.assertEqual(summary.user_shared_library_count, 1)
        self.assertTrue(summary.is_user_managed_protected)
        self.assertFalse(summary.scan_proves_safe)

    def test_migration_0029_schema_and_view(self) -> None:
        """Verify migration 0029 tables, columns, indexes, and summary view."""
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA table_info(application_dependency_mappings);")
        columns = {row["name"] for row in cursor.fetchall()}
        required = {
            "mapping_id", "device_id", "profile_urn", "app_id", "dependency_name",
            "dependency_path", "resolved_path", "dependency_category", "detection_nature",
            "linkage_type", "is_system_provided", "is_user_managed_protected", "path_exists",
            "version_compatibility", "mapped_at", "scan_proves_safe"
        }
        self.assertTrue(required.issubset(columns))

        # Check view
        cursor.execute("SELECT * FROM v_application_dependency_summary;")
        _ = cursor.fetchall()

    def test_migration_0029_foreign_key_cascade(self) -> None:
        """Verify deleting an application profile cascades to delete its dependency mappings."""
        entry = ApplicationDependencyEntry(
            mapping_id="cascade_dep",
            device_id="default",
            profile_urn="urn:system_mind:app:default:com.apple.Safari",
            app_id="com.apple.Safari",
            dependency_name="SafariCore.framework",
            dependency_path="/System/Library/PrivateFrameworks/SafariCore.framework",
            resolved_path="/System/Library/PrivateFrameworks/SafariCore.framework",
            dependency_category=DependencyCategory.SYSTEM_FRAMEWORK,
            detection_nature=DetectionNature.DECLARED,
            linkage_type=LinkageType.DYNAMIC_LINK,
            is_system_provided=True,
            is_user_managed_protected=False,
            path_exists=True,
            scan_proves_safe=False,
        )
        self.mapper.save_dependency_mappings([entry], conn=self.conn)

        # Confirm saved
        before = self.mapper.get_dependency_mappings(app_id="com.apple.Safari", conn=self.conn)
        self.assertEqual(len(before), 1)

        # Delete application profile
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM application_profiles WHERE app_id = 'com.apple.Safari';")
        self.conn.commit()

        # Should be cascaded
        after = self.mapper.get_dependency_mappings(app_id="com.apple.Safari", conn=self.conn)
        self.assertEqual(len(after), 0)

    def test_migration_0029_rollback_to_28(self) -> None:
        """Verify migration 0029 rolls back cleanly to migration 0028."""
        self.migrator.rollback_to(28, conn=self.conn)
        cursor = self.conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_dependency_mappings';")
        self.assertIsNone(cursor.fetchone())
        cursor.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='v_application_dependency_summary';")
        self.assertIsNone(cursor.fetchone())

        # Re-apply to 29 for tearDown
        self.migrator.apply_all(self.conn)

    def test_application_profile_engine_helpers(self) -> None:
        """Verify ApplicationProfileEngine integration helper methods for dependencies."""
        entries, _ = self.mapper.generate_mock_dependency_mappings()
        self.mapper.save_dependency_mappings(entries, conn=self.conn)

        deps = self.engine.get_application_dependencies(app_id="com.google.Chrome")
        self.assertGreaterEqual(len(deps), 1)

        summary = self.engine.get_dependency_summary(app_id="com.google.Chrome")
        self.assertIsNotNone(summary)
        self.assertEqual(summary.app_id, "com.google.Chrome")

    def test_packaging_validator_audit(self) -> None:
        """Verify Day 098 ApplicationDependencyValidator audit passes completely."""
        audit_res = ApplicationDependencyValidator.audit(ROOT_DIR)
        self.assertTrue(audit_res.is_valid, f"Audit failed: {audit_res.issues}")
        self.assertTrue(audit_res.cli_tool_present)
        self.assertTrue(audit_res.ast_safety_passed)
        self.assertTrue(audit_res.charter_invariants_passed)
        self.assertTrue(audit_res.functional_verification_passed)
        self.assertFalse(audit_res.scan_proves_safe)

    def test_cli_tool_audit_execution(self) -> None:
        """Verify tools/detect_application_dependencies.py --audit executes cleanly."""
        tool_path = ROOT_DIR / "tools/detect_application_dependencies.py"
        res = subprocess.run(
            [sys.executable, str(tool_path), "--audit"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"CLI audit failed: {res.stderr}\n{res.stdout}")
        self.assertIn("Overall Valid:                  True", res.stdout)

    def test_cli_tool_mock_execution(self) -> None:
        """Verify tools/detect_application_dependencies.py --mock --json outputs valid JSON."""
        tool_path = ROOT_DIR / "tools/detect_application_dependencies.py"
        res = subprocess.run(
            [sys.executable, str(tool_path), "--mock", "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"CLI mock failed: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertIn("summaries", data)
        self.assertIn("mappings", data)
        self.assertEqual(data["summaries"][0]["app_id"], "com.google.Chrome")

    def test_missing_and_corrupt_macho_handling(self) -> None:
        """Verify parse_macho_load_commands safely handles corrupt, truncated or non-Mach-O files."""
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tf:
            tf.write(b"NOT_A_MACHO_BINARY_FILE_RANDOM_TEXT_1234567890")
            corrupt_path = tf.name

        try:
            decls, rpaths = parse_macho_load_commands(corrupt_path)
            self.assertEqual(decls, [])
            self.assertEqual(rpaths, [])
        finally:
            if os.path.exists(corrupt_path):
                os.remove(corrupt_path)

        # Non-existent file
        decls, rpaths = parse_macho_load_commands("/non/existent/path/binary")
        self.assertEqual(decls, [])
        self.assertEqual(rpaths, [])

    def test_unresolved_missing_dependency_detection(self) -> None:
        """Verify missing libraries are identified with path_exists=False and reflected in summary."""
        entry = ApplicationDependencyEntry(
            mapping_id="missing_dep_1",
            device_id="default",
            profile_urn="urn:system_mind:app:default:com.google.Chrome",
            app_id="com.google.Chrome",
            dependency_name="libghost.dylib",
            dependency_path="/usr/local/lib/libghost.dylib",
            resolved_path="/usr/local/lib/libghost.dylib",
            dependency_category=DependencyCategory.USER_SHARED_LIBRARY,
            detection_nature=DetectionNature.DECLARED,
            linkage_type=LinkageType.DYNAMIC_LINK,
            is_system_provided=False,
            is_user_managed_protected=True,
            path_exists=False,
            scan_proves_safe=False,
        )
        self.mapper.save_dependency_mappings([entry], conn=self.conn)

        missing_deps = self.mapper.get_dependency_mappings(
            app_id="com.google.Chrome",
            missing_only=True,
            conn=self.conn,
        )
        self.assertEqual(len(missing_deps), 1)
        self.assertEqual(missing_deps[0].dependency_name, "libghost.dylib")
        self.assertFalse(missing_deps[0].path_exists)

        summary = self.mapper.get_dependency_summary(app_id="com.google.Chrome", conn=self.conn)
        self.assertIsNotNone(summary)
        self.assertGreaterEqual(summary.missing_dependency_count, 1)


if __name__ == "__main__":
    unittest.main()
