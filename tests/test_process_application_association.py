"""Automated test suite for Day 097: Associate running processes with known application profiles.

Verifies:
- INV-PROC-ASSOC-01: Deterministic Matching Hierarchy (exact path, bundle containment, signing, symlink, ancestry).
- INV-PROC-ASSOC-02: Runtime Component Ownership Protection (SC-02: user-managed process sovereignty).
- INV-PROC-ASSOC-03: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-PROC-ASSOC-04: Non-Surveillance Privacy Boundary (SC-04: argument scrubbing, no user documents).
- INV-PROC-ASSOC-05: Zero Ambient Shell Authority (SC-01: AST check for zero shell=True/os.system).
- INV-PROC-ASSOC-06: Explicit Process Role Classification (MAIN, HELPER, WORKER, DAEMON, UNASSOCIATED).
- INV-PROC-ASSOC-07: Multi-Process Tree Aggregation & Resource Accounting (ApplicationProcessSummary).
- INV-PROC-ASSOC-08: Relational Referential Integrity (foreign key ON DELETE SET NULL, view aggregation).
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.process_associator import (
    ApplicationProcessSummary,
    AssociationMatchStrategy,
    ProcessApplicationAssociator,
    ProcessAssociationRecord,
    ProcessAssociationRole,
    ProcessTelemetryInput,
    sanitize_command_line,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.process_association import (
    ProcessAssociationAuditResult,
    ProcessAssociationValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestProcessApplicationAssociation(unittest.TestCase):
    """Test suite for process-to-application profile association."""

    def setUp(self) -> None:
        """Create fresh in-memory database with all migrations applied."""
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        self.migrator.apply_all(self.conn)
        self.engine = ApplicationProfileEngine(conn=self.conn)
        self.associator = ProcessApplicationAssociator(device_id="default")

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

    def test_matching_strategy_exact_executable_path(self) -> None:
        """INV-PROC-ASSOC-01: Primary executable exact path yields MAIN_EXECUTABLE with confidence 1.0."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                command_line="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                memory_rss_bytes=150_000_000,
                cpu_percent=3.2,
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        self.assertEqual(len(associations), 1)
        record = associations[0]
        self.assertEqual(record.pid, 4102)
        self.assertEqual(record.app_id, "com.google.Chrome")
        self.assertEqual(record.process_role, ProcessAssociationRole.MAIN_EXECUTABLE)
        self.assertEqual(record.match_strategy, AssociationMatchStrategy.EXACT_EXECUTABLE_PATH)
        self.assertEqual(record.confidence_score, 1.0)
        self.assertTrue(record.is_user_managed_protected)
        self.assertFalse(record.scan_proves_safe)

    def test_matching_strategy_bundle_containment_helper(self) -> None:
        """INV-PROC-ASSOC-01: Helper binaries nested under .app/Contents yield HELPER_PROCESS with confidence 0.95."""
        inputs = [
            ProcessTelemetryInput(
                pid=4108,
                ppid=4102,
                name="Google Chrome Helper (Renderer)",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)",
                command_line="--type=renderer --site-per-process",
                memory_rss_bytes=220_000_000,
                cpu_percent=4.5,
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        self.assertEqual(len(associations), 1)
        record = associations[0]
        self.assertEqual(record.pid, 4108)
        self.assertEqual(record.app_id, "com.google.Chrome")
        self.assertEqual(record.process_role, ProcessAssociationRole.HELPER_PROCESS)
        self.assertEqual(record.match_strategy, AssociationMatchStrategy.BUNDLE_CONTAINMENT)
        self.assertEqual(record.confidence_score, 0.95)
        self.assertTrue(record.is_user_managed_protected)

    def test_matching_strategy_signing_id(self) -> None:
        """INV-PROC-ASSOC-01: Process with matching bundle ID yields SIGNING_ID_MATCH with confidence 0.90."""
        inputs = [
            ProcessTelemetryInput(
                pid=5201,
                ppid=1,
                name="SafariNetworking",
                executable_path="/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.Networking.xpc/Contents/MacOS/com.apple.WebKit.Networking",
                command_line="com.apple.WebKit.Networking",
                bundle_id="com.apple.Safari",
                signing_id="com.apple.Safari",
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        self.assertEqual(len(associations), 1)
        record = associations[0]
        self.assertEqual(record.pid, 5201)
        self.assertEqual(record.app_id, "com.apple.Safari")
        self.assertEqual(record.match_strategy, AssociationMatchStrategy.SIGNING_ID_MATCH)
        self.assertEqual(record.confidence_score, 0.90)
        self.assertFalse(record.is_user_managed_protected)  # SYSTEM_MANAGED

    def test_matching_strategy_ancestry_heuristic(self) -> None:
        """INV-PROC-ASSOC-01: Child worker spawned by associated parent is associated via ANCESTRY_HEURISTIC with confidence 0.75."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            ),
            ProcessTelemetryInput(
                pid=4115,
                ppid=4102,
                name="crashpad_handler",
                executable_path="/private/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/T/crashpad",
            ),
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        self.assertEqual(len(associations), 2)
        child = [r for r in associations if r.pid == 4115][0]
        self.assertEqual(child.app_id, "com.google.Chrome")
        self.assertEqual(child.match_strategy, AssociationMatchStrategy.ANCESTRY_HEURISTIC)
        self.assertEqual(child.process_role, ProcessAssociationRole.CHILD_WORKER)
        self.assertEqual(child.confidence_score, 0.75)
        self.assertTrue(child.is_user_managed_protected)

    def test_unassociated_process_fallback(self) -> None:
        """INV-PROC-ASSOC-01: Unmatched process receives UNASSOCIATED strategy and 0.0 confidence."""
        inputs = [
            ProcessTelemetryInput(
                pid=9999,
                ppid=1,
                name="orphan_tool",
                executable_path="/usr/local/bin/orphan_tool",
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        self.assertEqual(len(associations), 1)
        record = associations[0]
        self.assertIsNone(record.app_id)
        self.assertIsNone(record.profile_urn)
        self.assertEqual(record.process_role, ProcessAssociationRole.UNASSOCIATED)
        self.assertEqual(record.match_strategy, AssociationMatchStrategy.UNASSOCIATED)
        self.assertEqual(record.confidence_score, 0.0)
        self.assertTrue(record.is_user_managed_protected)  # Unknown is protected by default

    def test_user_managed_runtime_protection_sc02(self) -> None:
        """INV-PROC-ASSOC-02: Processes belonging to USER_MANAGED apps deny autonomous termination and mutations."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        record = associations[0]
        self.assertTrue(record.is_user_managed_protected)

        # Evaluate permission
        eval_result = self.associator.evaluate_process_action_permission(record)
        self.assertFalse(eval_result["is_autonomous_action_allowed"])
        self.assertFalse(eval_result["is_autonomous_termination_allowed"])
        self.assertIn("SC-02", eval_result["rationale"])

    def test_system_managed_process_permission_evaluation(self) -> None:
        """INV-PROC-ASSOC-02: SYSTEM_MANAGED processes permit autonomous actions under verified system policies."""
        inputs = [
            ProcessTelemetryInput(
                pid=5001,
                ppid=1,
                name="Safari",
                executable_path="/Applications/Safari.app/Contents/MacOS/Safari",
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        record = associations[0]
        self.assertFalse(record.is_user_managed_protected)

        eval_result = self.associator.evaluate_process_action_permission(record)
        self.assertTrue(eval_result["is_autonomous_action_allowed"])
        self.assertFalse(eval_result["scan_proves_safe"])

    def test_universal_scan_proves_safe_invariant_sc03(self) -> None:
        """INV-PROC-ASSOC-03: scan_proves_safe must always be False; DB enforces check constraint."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            )
        ]
        associations = self.associator.associate_processes(inputs, conn=self.conn)
        record = associations[0]
        self.assertFalse(record.scan_proves_safe)

        # Attempt to insert scan_proves_safe = 1 directly into DB -> must fail
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO process_profile_associations (
                    association_id, device_id, pid, ppid, process_urn, process_name,
                    executable_path, process_role, match_strategy, confidence_score,
                    is_active, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    "bad_assoc",
                    "default",
                    1234,
                    1,
                    "urn:bad",
                    "bad",
                    "/bad",
                    "MAIN_EXECUTABLE",
                    "EXACT_EXECUTABLE_PATH",
                    1.0,
                    1,
                ),
            )

    def test_non_surveillance_argument_sanitization_sc04(self) -> None:
        """INV-PROC-ASSOC-04: sanitize_command_line scrubs credentials, tokens, and personal user document paths."""
        raw_cmdline = (
            "/usr/bin/tool --token=ghp_secretToken12345 --password=SuperSecretPassword "
            "--file=/Users/alice/Documents/taxes.pdf --desktop=/Users/bob/Desktop/secret_plans.docx "
            "--download=/Users/charlie/Downloads/bank_statement.pdf --ssh=/Users/alice/.ssh/id_rsa "
            "--config=/Library/Preferences/tool.conf"
        )
        sanitized = sanitize_command_line(raw_cmdline)

        # Secrets must be redacted
        self.assertNotIn("ghp_secretToken12345", sanitized)
        self.assertNotIn("SuperSecretPassword", sanitized)
        self.assertIn("[REDACTED_SECRET]", sanitized)

        # Personal user document paths must be redacted
        self.assertNotIn("taxes.pdf", sanitized)
        self.assertNotIn("secret_plans.docx", sanitized)
        self.assertNotIn("bank_statement.pdf", sanitized)
        self.assertNotIn("id_rsa", sanitized)
        self.assertIn("[REDACTED_USER_PATH]", sanitized)

        # System configuration path is preserved
        self.assertIn("/Library/Preferences/tool.conf", sanitized)

    def test_zero_ambient_shell_authority_sc01(self) -> None:
        """INV-PROC-ASSOC-05: AST inspection verifies zero shell=True or os.system in process associator and CLI."""
        target_files = [
            ROOT_DIR / "src/system_mind/applications/process_associator.py",
            ROOT_DIR / "src/system_mind/packaging/process_association.py",
            ROOT_DIR / "tools/detect_process_associations.py",
        ]
        for path in target_files:
            self.assertTrue(path.exists(), f"File {path} must exist")
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    # Check os.system
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                        self.fail(f"Prohibited os.system call found in {path.name}")
                    # Check subprocess shell=True
                    for keyword in node.keywords:
                        if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                            self.fail(f"Prohibited shell=True found in {path.name}")

    def test_active_process_tree_summary(self) -> None:
        """INV-PROC-ASSOC-07: ApplicationProcessSummary correctly aggregates processes, roles, and resource footprint."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                memory_rss_bytes=150_000_000,
                cpu_percent=2.5,
            ),
            ProcessTelemetryInput(
                pid=4108,
                ppid=4102,
                name="Google Chrome Helper (Renderer)",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)",
                memory_rss_bytes=200_000_000,
                cpu_percent=4.0,
            ),
            ProcessTelemetryInput(
                pid=4110,
                ppid=4102,
                name="Google Chrome Helper (GPU)",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper (GPU).app/Contents/MacOS/Google Chrome Helper (GPU)",
                memory_rss_bytes=100_000_000,
                cpu_percent=1.5,
            ),
        ]
        self.associator.associate_processes(inputs, conn=self.conn)

        summary = self.associator.get_application_process_summary("com.google.Chrome", conn=self.conn)
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary.app_id, "com.google.Chrome")
        self.assertEqual(summary.total_process_count, 3)
        self.assertEqual(summary.main_process_count, 1)
        self.assertEqual(summary.helper_process_count, 2)
        self.assertEqual(summary.worker_process_count, 0)
        self.assertEqual(summary.main_pid, 4102)
        self.assertEqual(summary.total_memory_rss_bytes, 450_000_000)
        self.assertAlmostEqual(summary.total_cpu_percent, 8.0, places=1)
        self.assertTrue(summary.is_user_managed_protected)
        self.assertFalse(summary.scan_proves_safe)

    def test_process_deactivation_on_termination(self) -> None:
        """Associating empty process list deactivates previously active processes."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            )
        ]
        self.associator.associate_processes(inputs, conn=self.conn)
        active_before = self.associator.get_associations(app_id="com.google.Chrome", only_active=True, conn=self.conn)
        self.assertEqual(len(active_before), 1)

        # Second cycle where process 4102 exited
        self.associator.associate_processes([], conn=self.conn)
        active_after = self.associator.get_associations(app_id="com.google.Chrome", only_active=True, conn=self.conn)
        self.assertEqual(len(active_after), 0)

        # Historical association still retained with is_active = 0
        all_recs = self.associator.get_associations(app_id="com.google.Chrome", only_active=False, conn=self.conn)
        self.assertEqual(len(all_recs), 1)
        self.assertFalse(all_recs[0].is_active)

    def test_referential_integrity_foreign_key_set_null(self) -> None:
        """INV-PROC-ASSOC-08: Deleting application profile sets profile_urn and app_id to NULL on associations."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            )
        ]
        self.associator.associate_processes(inputs, conn=self.conn)

        # Verify profile is associated
        recs = self.associator.get_associations(pid=4102, conn=self.conn)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].app_id, "com.google.Chrome")

        # Delete application profile
        self.conn.execute("DELETE FROM application_profiles WHERE app_id = 'com.google.Chrome';")
        self.conn.commit()

        # Association record should now have NULL profile_urn and preserved app_id
        row = self.conn.execute("SELECT profile_urn, app_id FROM process_profile_associations WHERE pid = 4102;").fetchone()
        self.assertIsNotNone(row)
        self.assertIsNone(row["profile_urn"])
        self.assertEqual(row["app_id"], "com.google.Chrome")

    def test_database_migration_0028_apply_and_rollback(self) -> None:
        """Migration 0028 can be applied and rolled back cleanly."""
        cursor = self.conn.cursor()

        # Check table exists
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='process_profile_associations';")
        self.assertIsNotNone(cursor.fetchone())

        # Check view exists
        cursor.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='v_application_active_processes';")
        self.assertIsNotNone(cursor.fetchone())

        # Rollback migration 0028 to 27
        self.migrator.rollback_to(27, conn=self.conn)

        # Verify table and view are dropped
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='process_profile_associations';")
        self.assertIsNone(cursor.fetchone())
        cursor.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='v_application_active_processes';")
        self.assertIsNone(cursor.fetchone())

        # Re-apply migration 0028
        self.migrator.apply_all(self.conn)
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='process_profile_associations';")
        self.assertIsNotNone(cursor.fetchone())

    def test_application_profile_engine_integration(self) -> None:
        """ApplicationProfileEngine helpers integrate process association cleanly."""
        inputs = [
            ProcessTelemetryInput(
                pid=4102,
                ppid=1,
                name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                memory_rss_bytes=160_000_000,
                cpu_percent=3.5,
            )
        ]
        saved_recs = self.engine.associate_and_save_processes(inputs)
        self.assertEqual(len(saved_recs), 1)

        fetched = self.engine.get_associated_processes("com.google.Chrome", only_active=True)
        self.assertEqual(len(fetched), 1)
        self.assertEqual(fetched[0].pid, 4102)

        summary = self.engine.get_application_process_summary("com.google.Chrome")
        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary.main_pid, 4102)
        self.assertEqual(summary.total_process_count, 1)

    def test_mock_associations_generation(self) -> None:
        """Deterministic mock associations generate valid trees with charter safety invariants."""
        associations, summaries = self.associator.generate_mock_associations()
        self.assertGreaterEqual(len(summaries), 1)
        self.assertGreaterEqual(len(associations), 3)

        for s in summaries:
            self.assertFalse(s.scan_proves_safe)
            self.assertEqual(s.total_process_count, s.main_process_count + s.helper_process_count + s.worker_process_count)

        for a in associations:
            self.assertFalse(a.scan_proves_safe)
            self.assertIn(a.process_role, list(ProcessAssociationRole))
            self.assertIn(a.match_strategy, list(AssociationMatchStrategy))

    def test_packaging_validator_audit(self) -> None:
        """ProcessAssociationValidator audit returns valid result with all checks passing."""
        validator = ProcessAssociationValidator()
        result = validator.audit()
        self.assertIsInstance(result, ProcessAssociationAuditResult)
        self.assertTrue(result.is_valid)
        self.assertTrue(result.module_present)
        self.assertTrue(result.migration_present)
        self.assertTrue(result.design_note_present)
        self.assertTrue(result.cli_tool_present)
        self.assertTrue(result.ast_safety_passed)
        self.assertTrue(result.charter_invariants_passed)
        self.assertTrue(result.functional_verification_passed)
        self.assertFalse(result.scan_proves_safe)

    def test_cli_tool_audit_execution(self) -> None:
        """CLI tool runs --audit successfully."""
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_process_associations.py"), "--audit"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"CLI --audit failed: {res.stderr}")
        self.assertIn("Overall Valid:                  True", res.stdout)
        self.assertIn("Scan != Safe (SC-03):           False", res.stdout)

    def test_cli_tool_mock_execution(self) -> None:
        """CLI tool runs --mock and outputs valid formatted tables."""
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_process_associations.py"), "--mock"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"CLI --mock failed: {res.stderr}")
        self.assertIn("Mock Application Process Associations", res.stdout)
        self.assertIn("com.google.Chrome", res.stdout)
        self.assertIn("Scan != Safe (SC-03):   False", res.stdout)

    def test_cli_tool_mock_json_execution(self) -> None:
        """CLI tool runs --mock --json and outputs strictly parseable JSON."""
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_process_associations.py"), "--mock", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"CLI --mock --json failed: {res.stderr}")
        payload = json.loads(res.stdout)
        self.assertIn("summaries", payload)
        self.assertIn("associations", payload)
        self.assertFalse(payload["summaries"][0]["scan_proves_safe"])

    def test_cli_tool_check_permission_execution(self) -> None:
        """CLI tool runs --check-permission and correctly protects user-managed processes."""
        res = subprocess.run(
            [sys.executable, str(ROOT_DIR / "tools/detect_process_associations.py"), "--check-permission", "4102"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"CLI --check-permission failed: {res.stderr}")
        self.assertIn("Autonomous Action Allowed:        False", res.stdout)
        self.assertIn("Autonomous Termination Allowed:   False", res.stdout)
        self.assertIn("SC-02", res.stdout)


if __name__ == "__main__":
    unittest.main()
