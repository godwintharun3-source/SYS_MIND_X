"""Packaging and safety invariant validator for Day 097 Process Application Profile Association."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ProcessAssociationAuditResult:
    """Outcome of auditing Day 097 process-to-application association components."""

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


class ProcessAssociationValidator:
    """Audits completeness, safety, and packaging of Day 097 process association components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/process_associator.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0028_process_application_profile_associations.sql"),
        Path("docs/design/DAY_097_ASSOCIATE_RUNNING_PROCESSES_WITH_APPLICATION_PROFILES.md"),
        Path("tools/detect_process_associations.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ProcessAssociationAuditResult:
        """Executes comprehensive packaging audit across process association components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/process_associator.py")
        migration_file = base / Path("src/system_mind/database/migrations/0028_process_application_profile_associations.sql")
        design_note = base / Path("docs/design/DAY_097_ASSOCIATE_RUNNING_PROCESSES_WITH_APPLICATION_PROFILES.md")
        tool_file = base / Path("tools/detect_process_associations.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/process_association.py"),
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
            from system_mind.applications.process_associator import (
                ApplicationProcessSummary,
                AssociationMatchStrategy,
                ProcessApplicationAssociator,
                ProcessAssociationRecord,
                ProcessAssociationRole,
                sanitize_command_line,
            )

            # Invariant SC-03: ProcessAssociationRecord must reject scan_proves_safe=True
            try:
                ProcessAssociationRecord(
                    association_id="assoc1",
                    device_id="dev1",
                    pid=100,
                    ppid=1,
                    process_urn="urn:proc:100",
                    process_name="test",
                    executable_path="/bin/test",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ProcessAssociationRecord accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: ApplicationProcessSummary must reject scan_proves_safe=True
            try:
                ApplicationProcessSummary(
                    profile_urn="urn:app:test",
                    app_id="com.test.app",
                    ownership="USER_MANAGED",
                    is_user_managed_protected=True,
                    total_process_count=1,
                    main_process_count=1,
                    helper_process_count=0,
                    worker_process_count=0,
                    total_memory_rss_bytes=1000,
                    total_cpu_percent=1.0,
                    main_pid=100,
                    last_associated_at="2026-11-24T00:00:00Z",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): ApplicationProcessSummary accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-04: Non-Surveillance & Sensitive Argument Scrubbing
            raw_cmd = "--token=secret123 --password mypass /Users/alice/Documents/plan.docx Bearer eyJhbGciOi"
            sanitized = sanitize_command_line(raw_cmd)
            if "secret123" in sanitized or "mypass" in sanitized or "plan.docx" in sanitized:
                issues.append("Charter Invariant Failure (SC-04): sanitize_command_line failed to scrub sensitive credentials or document paths.")
                charter_invariants_valid = False

            # Invariant SC-02: Component Ownership Protection at Runtime
            associator = ProcessApplicationAssociator()
            dummy_record = ProcessAssociationRecord(
                association_id="a1",
                device_id="d1",
                pid=500,
                ppid=1,
                process_urn="urn:proc:d1:500:0",
                process_name="Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                profile_urn="urn:app:d1:com.google.Chrome",
                app_id="com.google.Chrome",
                process_role=ProcessAssociationRole.MAIN_EXECUTABLE,
                match_strategy=AssociationMatchStrategy.EXACT_EXECUTABLE_PATH,
                confidence_score=1.0,
                ownership="USER_MANAGED",
                is_user_managed_protected=True,
                scan_proves_safe=False,
            )
            perm = associator.evaluate_process_action_permission(dummy_record)
            if perm["is_autonomous_action_allowed"]:
                issues.append("Charter Invariant Failure (SC-02): evaluate_process_action_permission allowed autonomous action on USER_MANAGED process.")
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
            cursor.execute("PRAGMA table_info(process_profile_associations);")
            cols = {r["name"] for r in cursor.fetchall()}
            required_cols = {
                "association_id", "device_id", "pid", "ppid", "process_urn",
                "process_name", "executable_path", "command_line_sanitized",
                "profile_urn", "app_id", "process_role", "match_strategy",
                "confidence_score", "ownership", "is_user_managed_protected",
                "is_active", "memory_rss_bytes", "cpu_percent", "associated_at",
                "scan_proves_safe"
            }
            if not required_cols.issubset(cols):
                missing = required_cols - cols
                issues.append(f"Migration 0028 missing columns in process_profile_associations: {missing}")
                functional_verification_valid = False

            # Check view
            cursor.execute("SELECT * FROM v_application_active_processes;")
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
                    'urn:app:test:proc:1', 'test_dev', 'com.test.app', 'Test App', 'arm64',
                    'USER_MANAGED', 'USER_DESKTOP_GUI', 'USER_LOCAL', '/Applications/Test.app',
                    '/Applications/Test.app/Contents/MacOS/Test', 1, '2026-11-24T00:00:00Z',
                    'test', 0
                )
                """
            )
            conn.commit()

            # Test insertion with scan_proves_safe = 1 (should FAIL check constraint)
            try:
                cursor.execute(
                    """
                    INSERT INTO process_profile_associations (
                        association_id, device_id, pid, ppid, process_urn, process_name,
                        executable_path, command_line_sanitized, profile_urn, app_id,
                        process_role, match_strategy, confidence_score, ownership,
                        is_user_managed_protected, is_active, memory_rss_bytes,
                        cpu_percent, associated_at, scan_proves_safe
                    ) VALUES (
                        'a_inv', 'test_dev', 999, 1, 'urn:proc:999', 'test',
                        '/bin/test', '', 'urn:app:test:proc:1', 'com.test.app',
                        'MAIN_EXECUTABLE', 'EXACT_EXECUTABLE_PATH', 1.0, 'USER_MANAGED',
                        1, 1, 1000, 1.0, '2026-11-24T00:00:00Z', 1
                    )
                    """
                )
                issues.append("Migration CHECK failure: scan_proves_safe=1 was accepted into process_profile_associations.")
                functional_verification_valid = False
            except sqlite3.IntegrityError:
                pass  # Correctly rejected

            # Test valid mock process generation & persistence
            from system_mind.applications.process_associator import ProcessApplicationAssociator
            associator = ProcessApplicationAssociator(conn)

            records, summaries = associator.generate_mock_process_associations(device_id="test_dev")
            saved_count = associator.save_associations(records, conn=conn)
            if saved_count != len(records):
                issues.append(f"Failed to save all process associations: saved {saved_count}/{len(records)}")
                functional_verification_valid = False

            retrieved = associator.get_associations(app_id="com.google.Chrome", conn=conn)
            if len(retrieved) != 3:
                issues.append(f"Retrieved Chrome process count mismatch: {len(retrieved)} vs 3")
                functional_verification_valid = False

            # Test rollback of migration 0028 to 27
            migrator.rollback_to(27, conn=conn)
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='process_profile_associations';")
            if cursor.fetchone():
                issues.append("Migration 0028 rollback failed: table still exists.")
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

        return ProcessAssociationAuditResult(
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
