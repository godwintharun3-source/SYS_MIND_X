"""Packaging and safety invariant validator for Day 092 GUI Application Inventory."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class GuiApplicationInventoryAuditResult:
    """Outcome of auditing Day 092 GUI application inventory components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class GuiApplicationInventoryValidator:
    """Audits completeness, safety, and packaging of Day 092 GUI application inventory components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/gui_inventory.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("docs/design/DAY_092_INVENTORY_INSTALLED_GUI_APPLICATIONS.md"),
        Path("tools/detect_gui_applications.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> GuiApplicationInventoryAuditResult:
        """Executes comprehensive packaging audit across GUI application inventory components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        gui_module = base / Path("src/system_mind/applications/gui_inventory.py")
        design_note = base / Path("docs/design/DAY_092_INVENTORY_INSTALLED_GUI_APPLICATIONS.md")
        tool_file = base / Path("tools/detect_gui_applications.py")

        module_present = gui_module.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            gui_module,
            base / Path("src/system_mind/packaging/gui_application_inventory.py"),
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
            from system_mind.applications.gui_inventory import (
                GuiAppInventoryCollector,
                GuiAppInventoryResult,
            )
            # Verify SC-03 invariant in GuiAppInventoryResult
            try:
                GuiAppInventoryResult(
                    collection_timestamp="2026-11-24T00:00:00Z",
                    collection_method="TEST",
                    host_platform="macOS",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure: GuiAppInventoryResult did not reject scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected
        except ImportError as exc:
            issues.append(f"Failed to import gui_inventory module: {exc}")
            charter_invariants_valid = False

        # 4. Functional Verification (mock inventory scan and database persistence)
        functional_verification_valid = True
        try:
            from system_mind.applications.gui_inventory import (
                GuiAppInventoryCollector,
                GuiAppInventoryResult,
            )
            from system_mind.applications.profile import ApplicationProfileEngine
            from system_mind.database.migrator import DatabaseMigrator
            from system_mind.database.connection import DatabaseConfig

            res = GuiAppInventoryCollector.scan(mock=True)
            if not isinstance(res, GuiAppInventoryResult):
                issues.append("Functional Verification Failed: scan(mock=True) did not return GuiAppInventoryResult.")
                functional_verification_valid = False
            elif res.total_count == 0 or len(res.profiles) == 0:
                issues.append("Functional Verification Failed: mock inventory returned 0 profiles.")
                functional_verification_valid = False
            elif res.scan_proves_safe is not False:
                issues.append("Functional Verification Failed: scan_proves_safe is not False.")
                functional_verification_valid = False

            # Verify in-memory persistence against migration 0025
            test_conn = sqlite3.connect(":memory:")
            test_conn.row_factory = sqlite3.Row
            migrator = DatabaseMigrator(DatabaseConfig(db_path=":memory:"))
            migrator.apply_all(conn=test_conn)

            engine = ApplicationProfileEngine(conn=test_conn)
            persisted_count = GuiAppInventoryCollector.persist_to_database(
                engine=engine,
                device_id="test-box-audit",
                profiles=res.profiles,
            )
            if persisted_count != res.total_count:
                issues.append(f"Functional Verification Failed: expected {res.total_count} persisted, got {persisted_count}.")
                functional_verification_valid = False

            test_conn.close()
        except Exception as exc:
            issues.append(f"Functional verification failed with exception: {exc}")
            functional_verification_valid = False

        overall_valid = (
            module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return GuiApplicationInventoryAuditResult(
            valid=overall_valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
