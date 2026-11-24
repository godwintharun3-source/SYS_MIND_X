"""Automated test suite for Day 099: Collect resource-use baselines for selected applications.

Verifies:
- INV-BASE-01: Multi-State Baseline Taxonomy (IDLE, ACTIVE, BACKGROUND, PEAK, AGGREGATE).
- INV-BASE-02: Multi-Facet Statistical Baseline Metrics (RSS, VMS, CPU %, process count, thread count).
- INV-BASE-03: Component Ownership & Sovereignty Protection (SC-02: user applications protected from autonomous kill/throttle).
- INV-BASE-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-BASE-05: Non-Surveillance Privacy Boundary (SC-04: coarse metrics only, no memory or document inspection).
- INV-BASE-06: Zero Ambient Shell Authority (SC-01: AST check for zero shell=True/os.system).
- INV-BASE-07: Incremental Baseline Accumulation (sample counts, running averages, peaks, time windows).
- INV-BASE-08: Non-Blocking Forensic Deviation Analysis (deviation ratios without automated blocking).
- INV-BASE-09: Relational Persistence & Aggregation (migration 0030 & view v_application_resource_baselines).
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
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.resource_baseline import (
    ApplicationResourceBaseline,
    ApplicationResourceBaselineCollector,
    ExecutionState,
    ResourceDeviationResult,
    ResourceSampleInput,
    validate_privacy_boundary,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.resource_baseline import (
    ApplicationResourceBaselineAuditResult,
    ApplicationResourceBaselineValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestApplicationResourceBaselines(unittest.TestCase):
    """Test suite for application resource-use baselines across execution states."""

    def setUp(self) -> None:
        """Create fresh in-memory database with all migrations applied."""
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
        self.migrator.apply_all(self.conn)
        self.engine = ApplicationProfileEngine(conn=self.conn)
        self.collector = ApplicationResourceBaselineCollector(conn=self.conn, device_id="default")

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
        """Invariant SC-01: Verify AST of Day 099 files contains zero shell=True and zero os.system."""
        files_to_check = [
            ROOT_DIR / "src/system_mind/applications/resource_baseline.py",
            ROOT_DIR / "src/system_mind/packaging/resource_baseline.py",
            ROOT_DIR / "tools/detect_resource_baselines.py",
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

    def test_charter_safety_sc02_user_managed_sovereignty(self) -> None:
        """Invariant SC-02: Verify USER_MANAGED applications are protected from autonomous throttling and killing."""
        # Record baselines
        sample1 = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=400 * 1024 * 1024,
            cpu_percent=10.0,
            process_count=5,
            sampled_at="2026-11-24T00:00:00Z",
        )
        sample2 = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=420 * 1024 * 1024,
            cpu_percent=12.0,
            process_count=5,
            sampled_at="2026-11-24T00:01:00Z",
        )
        self.collector.record_sample(sample1, profile=self.chrome_profile, conn=self.conn)
        self.collector.record_sample(sample2, profile=self.chrome_profile, conn=self.conn)

        # Huge spike sample
        spike_sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=1500 * 1024 * 1024,  # >3.5x baseline
            cpu_percent=95.0,                     # >8x baseline
            process_count=15,
        )
        result = self.collector.evaluate_resource_deviation(spike_sample, conn=self.conn)

        self.assertTrue(result.is_anomalous)
        self.assertTrue(result.is_user_managed_protected)
        self.assertFalse(result.is_autonomous_throttling_allowed)
        self.assertFalse(result.is_autonomous_termination_allowed)
        self.assertIn("SC-02", result.rationale)
        self.assertFalse(result.scan_proves_safe)

    def test_charter_safety_sc03_scan_proves_safe_rejection(self) -> None:
        """Invariant SC-03: Verify dataclasses raise ValueError when scan_proves_safe=True."""
        with self.assertRaises(ValueError):
            ApplicationResourceBaseline(
                baseline_id="bad_base",
                device_id="default",
                profile_urn="urn:system_mind:app:default:com.google.Chrome",
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                sample_count=1,
                observation_window_seconds=1.0,
                avg_memory_rss_bytes=1000,
                peak_memory_rss_bytes=1000,
                min_memory_rss_bytes=1000,
                avg_memory_vms_bytes=2000,
                avg_cpu_percent=1.0,
                peak_cpu_percent=1.0,
                avg_process_count=1.0,
                peak_process_count=1,
                avg_thread_count=1.0,
                is_user_managed_protected=True,
                first_sampled_at="2026-11-24T00:00:00Z",
                last_sampled_at="2026-11-24T00:00:00Z",
                scan_proves_safe=True,  # type: ignore
            )

        with self.assertRaises(ValueError):
            ResourceDeviationResult(
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                is_anomalous=False,
                memory_deviation_factor=1.0,
                cpu_deviation_factor=1.0,
                process_deviation_factor=1.0,
                is_user_managed_protected=True,
                is_autonomous_throttling_allowed=False,
                is_autonomous_termination_allowed=False,
                rationale="test",
                scan_proves_safe=True,  # type: ignore
            )

    def test_charter_safety_sc03_migration_check_constraint(self) -> None:
        """Invariant SC-03: Verify SQLite CHECK constraint rejects scan_proves_safe=1."""
        cursor = self.conn.cursor()
        with self.assertRaises(sqlite3.IntegrityError):
            cursor.execute(
                """
                INSERT INTO application_resource_baselines (
                    baseline_id, device_id, profile_urn, app_id, execution_state,
                    sample_count, observation_window_seconds, avg_memory_rss_bytes,
                    peak_memory_rss_bytes, min_memory_rss_bytes, avg_memory_vms_bytes,
                    avg_cpu_percent, peak_cpu_percent, avg_process_count, peak_process_count,
                    avg_thread_count, is_user_managed_protected, first_sampled_at,
                    last_sampled_at, scan_proves_safe
                ) VALUES (
                    'inv_test', 'default', 'urn:system_mind:app:default:com.google.Chrome',
                    'com.google.Chrome', 'ACTIVE', 1, 10.0, 1000, 1000, 1000, 2000,
                    1.0, 1.0, 1.0, 1, 1.0, 1, '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z', 1
                )
                """
            )

    def test_charter_safety_sc04_non_surveillance_boundary(self) -> None:
        """Invariant SC-04: Verify rejection of personal user folders, documents, and credentials."""
        forbidden_paths = [
            "/Users/alice/Documents/metrics.xlsx",
            "/Users/bob/Desktop/profile.json",
            "/Users/charlie/Downloads/telemetry.txt",
            "/Users/david/.ssh/id_ed25519",
            "/Users/eve/.aws/credentials",
            "/Applications/App.app/Contents/Resources/summary.docx",
        ]
        for path in forbidden_paths:
            with self.assertRaises(ValueError, msg=f"Should reject forbidden path: {path}"):
                validate_privacy_boundary(path)

        # Allowed paths must not raise
        allowed_paths = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Library/Application Support/CrashReporter",
            "/System/Library/CoreServices",
        ]
        for path in allowed_paths:
            validate_privacy_boundary(path)

    def test_execution_state_enum(self) -> None:
        """Verify ExecutionState enum members and cardinalities."""
        self.assertEqual(len(ExecutionState), 5)
        self.assertIn("IDLE", [e.value for e in ExecutionState])
        self.assertIn("ACTIVE", [e.value for e in ExecutionState])
        self.assertIn("BACKGROUND", [e.value for e in ExecutionState])
        self.assertIn("PEAK", [e.value for e in ExecutionState])
        self.assertIn("AGGREGATE", [e.value for e in ExecutionState])

    def test_initial_baseline_creation(self) -> None:
        """Verify recording the first sample initializes a baseline record accurately."""
        sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=300000000,
            memory_vms_bytes=2000000000,
            cpu_percent=5.5,
            process_count=4,
            thread_count=16,
            sampled_at="2026-11-24T12:00:00Z",
        )
        baseline = self.collector.record_sample(sample, profile=self.chrome_profile, conn=self.conn)

        self.assertEqual(baseline.app_id, "com.google.Chrome")
        self.assertEqual(baseline.execution_state, ExecutionState.ACTIVE)
        self.assertEqual(baseline.sample_count, 1)
        self.assertEqual(baseline.avg_memory_rss_bytes, 300000000)
        self.assertEqual(baseline.peak_memory_rss_bytes, 300000000)
        self.assertEqual(baseline.min_memory_rss_bytes, 300000000)
        self.assertEqual(baseline.avg_cpu_percent, 5.5)
        self.assertEqual(baseline.peak_cpu_percent, 5.5)
        self.assertEqual(baseline.avg_process_count, 4.0)
        self.assertEqual(baseline.peak_process_count, 4)
        self.assertEqual(baseline.avg_thread_count, 16.0)
        self.assertTrue(baseline.is_user_managed_protected)
        self.assertFalse(baseline.scan_proves_safe)

    def test_incremental_statistical_accumulation(self) -> None:
        """Verify multiple samples compute running averages, peaks, and min correctly."""
        # Sample 1: 100 MB, 10% CPU
        s1 = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=100 * 1024 * 1024,
            cpu_percent=10.0,
            process_count=2,
            thread_count=10,
            sampled_at="2026-11-24T12:00:00Z",
        )
        self.collector.record_sample(s1, profile=self.chrome_profile, conn=self.conn)

        # Sample 2: 300 MB, 30% CPU
        s2 = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=300 * 1024 * 1024,
            cpu_percent=30.0,
            process_count=4,
            thread_count=20,
            sampled_at="2026-11-24T12:01:00Z",
        )
        baseline = self.collector.record_sample(s2, profile=self.chrome_profile, conn=self.conn)

        self.assertEqual(baseline.sample_count, 2)
        # Average: (100 + 300) / 2 = 200 MB
        expected_avg_rss = 200 * 1024 * 1024
        self.assertEqual(baseline.avg_memory_rss_bytes, expected_avg_rss)
        self.assertEqual(baseline.peak_memory_rss_bytes, 300 * 1024 * 1024)
        self.assertEqual(baseline.min_memory_rss_bytes, 100 * 1024 * 1024)
        # CPU: (10 + 30) / 2 = 20%
        self.assertEqual(baseline.avg_cpu_percent, 20.0)
        self.assertEqual(baseline.peak_cpu_percent, 30.0)
        self.assertEqual(baseline.avg_process_count, 3.0)
        self.assertEqual(baseline.peak_process_count, 4)
        self.assertEqual(baseline.avg_thread_count, 15.0)
        self.assertGreaterEqual(baseline.observation_window_seconds, 60.0)

    def test_multi_state_baselines_per_application(self) -> None:
        """Verify an application can maintain distinct baselines for IDLE vs ACTIVE vs PEAK."""
        idle_sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.IDLE,
            memory_rss_bytes=150 * 1024 * 1024,
            cpu_percent=1.0,
            process_count=3,
        )
        active_sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=450 * 1024 * 1024,
            cpu_percent=15.0,
            process_count=8,
        )
        self.collector.record_sample(idle_sample, profile=self.chrome_profile, conn=self.conn)
        self.collector.record_sample(active_sample, profile=self.chrome_profile, conn=self.conn)

        b_idle = self.collector.get_baseline("com.google.Chrome", execution_state=ExecutionState.IDLE, conn=self.conn)
        b_active = self.collector.get_baseline("com.google.Chrome", execution_state=ExecutionState.ACTIVE, conn=self.conn)

        self.assertIsNotNone(b_idle)
        self.assertIsNotNone(b_active)
        self.assertNotEqual(b_idle.avg_memory_rss_bytes, b_active.avg_memory_rss_bytes)
        self.assertNotEqual(b_idle.avg_cpu_percent, b_active.avg_cpu_percent)

    def test_deviation_evaluation_within_baseline(self) -> None:
        """Verify normal telemetry produces is_anomalous=False."""
        for _ in range(3):
            s = ResourceSampleInput(
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                memory_rss_bytes=400 * 1024 * 1024,
                cpu_percent=10.0,
            )
            self.collector.record_sample(s, profile=self.chrome_profile, conn=self.conn)

        test_sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=420 * 1024 * 1024,
            cpu_percent=12.0,
        )
        result = self.collector.evaluate_resource_deviation(test_sample, conn=self.conn)
        self.assertFalse(result.is_anomalous)
        self.assertLess(result.memory_deviation_factor, 2.5)
        self.assertLess(result.cpu_deviation_factor, 3.0)

    def test_deviation_evaluation_memory_spike(self) -> None:
        """Verify memory spike triggers is_anomalous=True while respecting SC-02 sovereignty."""
        for _ in range(3):
            s = ResourceSampleInput(
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                memory_rss_bytes=200 * 1024 * 1024,
                cpu_percent=5.0,
            )
            self.collector.record_sample(s, profile=self.chrome_profile, conn=self.conn)

        # 600 MB memory spike (3.0x baseline)
        spike = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=600 * 1024 * 1024,
            cpu_percent=6.0,
        )
        result = self.collector.evaluate_resource_deviation(spike, conn=self.conn)
        self.assertTrue(result.is_anomalous)
        self.assertGreaterEqual(result.memory_deviation_factor, 2.5)
        self.assertTrue(result.is_user_managed_protected)
        self.assertFalse(result.is_autonomous_throttling_allowed)

    def test_deviation_evaluation_cpu_spike(self) -> None:
        """Verify CPU spike triggers is_anomalous=True while respecting SC-02 sovereignty."""
        for _ in range(3):
            s = ResourceSampleInput(
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                memory_rss_bytes=300 * 1024 * 1024,
                cpu_percent=5.0,
            )
            self.collector.record_sample(s, profile=self.chrome_profile, conn=self.conn)

        # 25% CPU spike (5.0x baseline)
        spike = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=310 * 1024 * 1024,
            cpu_percent=25.0,
        )
        result = self.collector.evaluate_resource_deviation(spike, conn=self.conn)
        self.assertTrue(result.is_anomalous)
        self.assertGreaterEqual(result.cpu_deviation_factor, 3.0)
        self.assertTrue(result.is_user_managed_protected)
        self.assertFalse(result.is_autonomous_throttling_allowed)

    def test_deviation_evaluation_insufficient_samples(self) -> None:
        """Verify evaluation returns is_anomalous=False when sample count < 2."""
        s = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=1000 * 1024 * 1024,
            cpu_percent=90.0,
        )
        self.collector.record_sample(s, profile=self.chrome_profile, conn=self.conn)

        spike = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=5000 * 1024 * 1024,
            cpu_percent=99.0,
        )
        result = self.collector.evaluate_resource_deviation(spike, conn=self.conn)
        self.assertFalse(result.is_anomalous)
        self.assertIn("Insufficient baseline history", result.rationale)

    def test_migration_0030_schema_and_view(self) -> None:
        """Verify migration 0030 columns, indexes, and view v_application_resource_baselines."""
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA table_info(application_resource_baselines);")
        columns = {row["name"] for row in cursor.fetchall()}
        required = {
            "baseline_id", "device_id", "profile_urn", "app_id", "execution_state",
            "sample_count", "observation_window_seconds", "avg_memory_rss_bytes",
            "peak_memory_rss_bytes", "min_memory_rss_bytes", "avg_memory_vms_bytes",
            "avg_cpu_percent", "peak_cpu_percent", "avg_process_count", "peak_process_count",
            "avg_thread_count", "is_user_managed_protected", "first_sampled_at",
            "last_sampled_at", "scan_proves_safe"
        }
        self.assertTrue(required.issubset(columns))

        # Check view
        cursor.execute("SELECT * FROM v_application_resource_baselines;")
        _ = cursor.fetchall()

    def test_migration_0030_foreign_key_cascade(self) -> None:
        """Verify deleting an application profile cascades to delete its resource baselines."""
        sample = ResourceSampleInput(
            app_id="com.apple.Safari",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=250000000,
            cpu_percent=4.0,
        )
        self.collector.record_sample(sample, profile=self.safari_profile, conn=self.conn)

        before = self.collector.list_baselines("com.apple.Safari", conn=self.conn)
        self.assertEqual(len(before), 1)

        # Delete application profile
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM application_profiles WHERE app_id = 'com.apple.Safari';")
        self.conn.commit()

        after = self.collector.list_baselines("com.apple.Safari", conn=self.conn)
        self.assertEqual(len(after), 0)

    def test_migration_0030_rollback_to_29(self) -> None:
        """Verify migration 0030 rolls back cleanly to migration 0029."""
        self.migrator.rollback_to(29, conn=self.conn)
        cursor = self.conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_resource_baselines';")
        self.assertIsNone(cursor.fetchone())
        cursor.execute("SELECT name FROM sqlite_master WHERE type='view' AND name='v_application_resource_baselines';")
        self.assertIsNone(cursor.fetchone())

        # Re-apply to 30 for tearDown
        self.migrator.apply_all(self.conn)

    def test_application_profile_engine_helpers(self) -> None:
        """Verify ApplicationProfileEngine integration helper methods for baselines."""
        sample = ResourceSampleInput(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            memory_rss_bytes=450 * 1024 * 1024,
            cpu_percent=8.0,
        )
        baseline = self.engine.record_resource_sample(sample, profile=self.chrome_profile)
        self.assertIsNotNone(baseline)
        self.assertEqual(baseline.app_id, "com.google.Chrome")

        retrieved = self.engine.get_resource_baseline("com.google.Chrome", execution_state=ExecutionState.ACTIVE)
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.app_id, "com.google.Chrome")

        all_baselines = self.engine.list_resource_baselines("com.google.Chrome")
        self.assertEqual(len(all_baselines), 1)

        deviation = self.engine.evaluate_resource_deviation(sample)
        self.assertIsNotNone(deviation)
        self.assertEqual(deviation.app_id, "com.google.Chrome")

    def test_mock_baselines_generation(self) -> None:
        """Verify generate_mock_baselines produces valid baselines and deviation evaluations."""
        baselines, deviations = self.collector.generate_mock_baselines()
        self.assertEqual(len(baselines), 4)
        self.assertEqual(len(deviations), 1)
        for b in baselines:
            self.assertFalse(b.scan_proves_safe)
            self.assertGreater(b.sample_count, 0)
        self.assertTrue(deviations[0].is_anomalous)
        self.assertFalse(deviations[0].scan_proves_safe)

    def test_packaging_validator_audit(self) -> None:
        """Verify Day 099 ApplicationResourceBaselineValidator audit passes completely."""
        audit_res = ApplicationResourceBaselineValidator.audit(ROOT_DIR)
        self.assertTrue(audit_res.is_valid, f"Audit failed: {audit_res.issues}")
        self.assertTrue(audit_res.cli_tool_present)
        self.assertTrue(audit_res.ast_safety_passed)
        self.assertTrue(audit_res.charter_invariants_passed)
        self.assertTrue(audit_res.functional_verification_passed)
        self.assertFalse(audit_res.scan_proves_safe)

    def test_cli_tool_audit_execution(self) -> None:
        """Verify tools/detect_resource_baselines.py --audit executes cleanly."""
        tool_path = ROOT_DIR / "tools/detect_resource_baselines.py"
        res = subprocess.run(
            [sys.executable, str(tool_path), "--audit"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"CLI audit failed: {res.stderr}\n{res.stdout}")
        self.assertIn("Overall Valid:                  True", res.stdout)

    def test_cli_tool_mock_execution(self) -> None:
        """Verify tools/detect_resource_baselines.py --mock --json outputs valid JSON."""
        tool_path = ROOT_DIR / "tools/detect_resource_baselines.py"
        res = subprocess.run(
            [sys.executable, str(tool_path), "--mock", "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"CLI mock failed: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertIn("baselines", data)
        self.assertIn("deviations", data)
        self.assertEqual(data["baselines"][0]["app_id"], "com.google.Chrome")


if __name__ == "__main__":
    unittest.main()
