"""Packaging and safety invariant validator for Day 099 Application Resource Baseline Collection."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationResourceBaselineAuditResult:
    """Outcome of auditing Day 099 application resource baseline components."""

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


class ApplicationResourceBaselineValidator:
    """Audits completeness, safety, and packaging of Day 099 application resource baseline components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/resource_baseline.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0030_application_resource_baselines.sql"),
        Path("docs/design/DAY_099_COLLECT_RESOURCE_USE_BASELINES_FOR_SELECTED_APPLICATIONS.md"),
        Path("tools/detect_resource_baselines.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationResourceBaselineAuditResult:
        """Executes comprehensive packaging audit across resource baseline components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/resource_baseline.py")
        migration_file = base / Path("src/system_mind/database/migrations/0030_application_resource_baselines.sql")
        design_note = base / Path("docs/design/DAY_099_COLLECT_RESOURCE_USE_BASELINES_FOR_SELECTED_APPLICATIONS.md")
        tool_file = base / Path("tools/detect_resource_baselines.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/resource_baseline.py"),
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
            from system_mind.applications.resource_baseline import (
                ApplicationResourceBaseline,
                ApplicationResourceBaselineCollector,
                ExecutionState,
                ResourceDeviationResult,
                ResourceSampleInput,
                validate_privacy_boundary,
            )

            # Invariant SC-03: ApplicationResourceBaseline must reject scan_proves_safe=True
            try:
                ApplicationResourceBaseline(
                    baseline_id="b1",
                    device_id="d1",
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    execution_state=ExecutionState.ACTIVE,
                    sample_count=1,
                    observation_window_seconds=10.0,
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
                issues.append("Charter Invariant Failure (SC-03): ApplicationResourceBaseline accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: ResourceDeviationResult must reject scan_proves_safe=True
            try:
                ResourceDeviationResult(
                    app_id="com.test.app",
                    execution_state=ExecutionState.ACTIVE,
                    is_anomalous=True,
                    memory_deviation_factor=3.0,
                    cpu_deviation_factor=1.0,
                    process_deviation_factor=1.0,
                    is_user_managed_protected=True,
                    is_autonomous_throttling_allowed=False,
                    is_autonomous_termination_allowed=False,
                    rationale="Test",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ResourceDeviationResult accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-04: Non-Surveillance Privacy Boundary
            try:
                validate_privacy_boundary("/Users/alice/Documents/plan.docx")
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

            # Invariant SC-02: Component Ownership Sovereignty Protection
            collector = ApplicationResourceBaselineCollector()
            baselines, deviations = collector.generate_mock_baselines(device_id="test_dev")
            for dev in deviations:
                if dev.is_user_managed_protected:
                    if dev.is_autonomous_throttling_allowed or dev.is_autonomous_termination_allowed:
                        issues.append("Charter Invariant Failure (SC-02): Autonomous throttling or termination allowed for USER_MANAGED application baseline deviation.")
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
            cursor.execute("PRAGMA table_info(application_resource_baselines);")
            cols = {r["name"] for r in cursor.fetchall()}
            required_cols = {
                "baseline_id", "device_id", "profile_urn", "app_id", "execution_state",
                "sample_count", "observation_window_seconds", "avg_memory_rss_bytes",
                "peak_memory_rss_bytes", "min_memory_rss_bytes", "avg_memory_vms_bytes",
                "avg_cpu_percent", "peak_cpu_percent", "avg_process_count", "peak_process_count",
                "avg_thread_count", "is_user_managed_protected", "first_sampled_at",
                "last_sampled_at", "scan_proves_safe"
            }
            if not required_cols.issubset(cols):
                missing = required_cols - cols
                issues.append(f"Migration 0030 missing columns in application_resource_baselines: {missing}")
                functional_verification_valid = False

            # Check view
            cursor.execute("SELECT * FROM v_application_resource_baselines;")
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
                    'urn:app:test:base:1', 'test_dev', 'com.test.baseapp', 'Test Base App', 'arm64',
                    'USER_MANAGED', 'USER_DESKTOP_GUI', 'USER_LOCAL', '/Applications/TestBase.app',
                    '/Applications/TestBase.app/Contents/MacOS/TestBase', 1, '2026-11-24T00:00:00Z',
                    'test', 0
                )
                """
            )
            conn.commit()

            # Test insertion with scan_proves_safe = 1 (should FAIL check constraint)
            try:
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
                        'base_inv', 'test_dev', 'urn:app:test:base:1', 'com.test.baseapp', 'ACTIVE',
                        1, 10.0, 1000, 1000, 1000, 2000, 1.0, 1.0, 1.0, 1, 1.0, 1,
                        '2026-11-24T00:00:00Z', '2026-11-24T00:00:00Z', 1
                    )
                    """
                )
                issues.append("Migration CHECK failure: scan_proves_safe=1 was accepted into application_resource_baselines.")
                functional_verification_valid = False
            except sqlite3.IntegrityError:
                pass  # Correctly rejected

            # Test valid mock baseline generation & persistence
            from system_mind.applications.resource_baseline import ApplicationResourceBaselineCollector
            collector = ApplicationResourceBaselineCollector(conn)

            baselines, _ = collector.generate_mock_baselines(device_id="test_dev")
            saved_count = 0
            for b in baselines:
                if collector.save_baseline(b, conn=conn):
                    saved_count += 1
            if saved_count != len(baselines):
                issues.append(f"Failed to save all baselines: saved {saved_count}/{len(baselines)}")
                functional_verification_valid = False

            retrieved = collector.get_baseline("com.google.Chrome", conn=conn)
            if not retrieved or retrieved.sample_count != 120:
                issues.append("Retrieved Chrome baseline was invalid or sample count mismatch.")
                functional_verification_valid = False

            # Test rollback of migration 0030 to 29
            migrator.rollback_to(29, conn=conn)
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='application_resource_baselines';")
            if cursor.fetchone():
                issues.append("Migration 0030 rollback failed: table still exists.")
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

        return ApplicationResourceBaselineAuditResult(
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
