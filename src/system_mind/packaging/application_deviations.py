"""Packaging and safety invariant validator for Day 104 Application Behaviour Deviation Detection."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationDeviationAuditResult:
    """Outcome of auditing Day 104 application behavioral deviation detection components."""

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


class ApplicationDeviationValidator:
    """Audits completeness, safety, and packaging of Day 104 behavioral deviation components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/behaviour_deviation.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0035_application_behaviour_deviations.sql"),
        Path("docs/design/DAY_104_DETECT_BEHAVIOUR_DEVIATIONS_WITHOUT_BLOCKING.md"),
        Path("tools/detect_application_deviations.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationDeviationAuditResult:
        """Executes comprehensive packaging audit across behavioral deviation components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/behaviour_deviation.py")
        migration_file = base / Path("src/system_mind/database/migrations/0035_application_behaviour_deviations.sql")
        design_note = base / Path("docs/design/DAY_104_DETECT_BEHAVIOUR_DEVIATIONS_WITHOUT_BLOCKING.md")
        tool_file = base / Path("tools/detect_application_deviations.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/application_deviations.py"),
            tool_file,
        ]

        prohibited_calls = {"system", "popen", "spawn", "exec", "eval"}
        for py_file in python_files_to_check:
            if not py_file.is_file():
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect subprocess with shell=True
                        if isinstance(node.func, ast.Attribute) and node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(f"AST Safety Violation (SC-01): shell=True detected in {py_file.name}:{node.lineno}")
                                    ast_safety_valid = False
                        # Detect direct os.system or similar prohibited invocations
                        elif isinstance(node.func, ast.Attribute) and node.func.attr in prohibited_calls:
                            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                                issues.append(f"AST Safety Violation (SC-01): Prohibited call '{node.func.attr}' in {py_file.name}:{node.lineno}")
                                ast_safety_valid = False
            except Exception as e:
                issues.append(f"AST parse error in {py_file.name}: {e}")
                ast_safety_valid = False

        # 3. Charter Invariants Validation (SC-02, SC-03, INV-DEV-01)
        charter_invariants_valid = True
        if migration_present:
            mig_content = migration_file.read_text(encoding="utf-8")
            if "CHECK (scan_proves_safe = 0)" not in mig_content:
                issues.append("Migration 0035 missing 'CHECK (scan_proves_safe = 0)' constraint (SC-03)")
                charter_invariants_valid = False
            if "CHECK (is_autonomous_blocking_allowed = 0)" not in mig_content:
                issues.append("Migration 0035 missing 'CHECK (is_autonomous_blocking_allowed = 0)' constraint (SC-02 / INV-DEV-01)")
                charter_invariants_valid = False
            if "ON DELETE CASCADE" not in mig_content:
                issues.append("Migration 0035 missing ON DELETE CASCADE referential integrity")
                charter_invariants_valid = False

        if module_present:
            mod_content = module_file.read_text(encoding="utf-8")
            if "scan_proves_safe: bool = False" not in mod_content:
                issues.append("Module missing mandatory 'scan_proves_safe: bool = False' (SC-03)")
                charter_invariants_valid = False
            if "is_autonomous_blocking_allowed: bool = False" not in mod_content:
                issues.append("Module missing mandatory 'is_autonomous_blocking_allowed: bool = False' (SC-02 / INV-DEV-01)")
                charter_invariants_valid = False

        # 4. Functional In-Memory Verification
        functional_verification_valid = True
        if module_present and migration_present:
            try:
                from system_mind.applications.behaviour_deviation import (
                    ApplicationDeviationDetector,
                    BehaviourDeviationRecord,
                    DeviationCategory,
                    DeviationSeverity,
                    DeviationVerdict,
                )
                from system_mind.database.migrator import DatabaseMigrator

                conn = sqlite3.connect(":memory:")
                conn.row_factory = sqlite3.Row
                migrator = DatabaseMigrator(migrations_dir=base / "src/system_mind/database/migrations")
                migrator.apply_all(conn=conn)

                # Verify mock deviations
                mocks = ApplicationDeviationDetector.generate_mock_deviations()
                if len(mocks) < 3:
                    issues.append("Deterministic mock deviations failed to produce required profiles")
                    functional_verification_valid = False

                for m in mocks:
                    if m.scan_proves_safe is not False:
                        issues.append("Mock deviation violated SC-03 scan_proves_safe")
                        functional_verification_valid = False
                    if m.is_autonomous_blocking_allowed is not False:
                        issues.append("Mock deviation violated SC-02 / INV-DEV-01 is_autonomous_blocking_allowed")
                        functional_verification_valid = False

            except Exception as e:
                issues.append(f"Functional in-memory verification error: {e}")
                functional_verification_valid = False

        overall_valid = (
            len(issues) == 0
            and module_present
            and migration_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
        )

        return ApplicationDeviationAuditResult(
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
