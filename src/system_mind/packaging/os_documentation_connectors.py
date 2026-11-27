"""Packaging and safety invariant validator for Day 113 OS Documentation Connector Interfaces."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class OsDocumentationConnectorsAuditResult:
    """Outcome of auditing Day 113 OS connector interfaces, migration 0040, CLI, and invariants."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    migration_present: bool
    design_note_present: bool
    tool_present: bool
    tests_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def passed(self) -> bool:
        return self.valid

    @property
    def errors(self) -> List[str]:
        return list(self.issues)


class OsDocumentationConnectorsValidator:
    """Audits Day 113 completeness, migration 0040 reversibility, AST SC-01, and SC-02/03/04."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_113_OS_DOCUMENTATION_CONNECTOR_INTERFACES.md"),
        Path("src/system_mind/knowledge/os_connectors.py"),
        Path("src/system_mind/database/migrations/0040_os_documentation_connectors.sql"),
        Path("src/system_mind/packaging/os_documentation_connectors.py"),
        Path("tools/detect_os_documentation_connectors.py"),
        Path("tests/test_os_documentation_connectors.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> OsDocumentationConnectorsAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> OsDocumentationConnectorsAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 113 file: {rel}")

        module_present = (base / "src/system_mind/knowledge/os_connectors.py").is_file()
        mig_path = base / "src/system_mind/database/migrations/0040_os_documentation_connectors.sql"
        migration_present = mig_path.is_file()
        design_note_present = (
            base / "docs/design/DAY_113_OS_DOCUMENTATION_CONNECTOR_INTERFACES.md"
        ).is_file()
        tool_present = (base / "tools/detect_os_documentation_connectors.py").is_file()
        tests_present = (base / "tests/test_os_documentation_connectors.py").is_file()

        if migration_present:
            sql_text = mig_path.read_text(encoding="utf-8")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                issues.append("Migration 0040 missing reversible -- UP / -- DOWN markers.")
            for chk in (
                "CHECK (scan_proves_safe = 0)",
                "CHECK (can_bypass_policy_gate = 0)",
                "CHECK (can_execute_untrusted = 0)",
            ):
                if chk not in sql_text:
                    issues.append(f"Migration 0040 missing {chk}.")

        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/knowledge/os_connectors.py"),
            Path("src/system_mind/packaging/os_documentation_connectors.py"),
            Path("tools/detect_os_documentation_connectors.py"),
        ):
            py_file = base / rel_py
            if not py_file.is_file():
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(f"AST Safety Violation (SC-01): shell=True in {rel_py}:{node.lineno}")
                                    ast_safety_valid = False
                        elif node.func.attr in ("system", "popen", "spawn", "exec", "eval"):
                            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                                issues.append(
                                    f"AST Safety Violation (SC-01): prohibited '{node.func.attr}' in {rel_py}:{node.lineno}"
                                )
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parse error in {rel_py}: {exc}")
                ast_safety_valid = False

        charter_invariants_valid = True
        if base == ROOT_DIR:
            try:
                from system_mind.core.types import CapabilityStatus
                from system_mind.knowledge.ingestion import DocumentPlatformScope
                from system_mind.knowledge.os_connectors import (
                    OSConnectorCapabilityReport,
                    OSConnectorErrorCode,
                    OSDocumentationConnectorRegistry,
                )
                from system_mind.platform.matrix import PlatformTargetId

                try:
                    OSConnectorCapabilityReport(
                        connector_id="bad",
                        platform_target_id=PlatformTargetId.MACOS_APPLE_SILICON,
                        platform_scope=DocumentPlatformScope.MACOS,
                        display_name="bad",
                        status=CapabilityStatus.MOCK_ONLY,
                        error_code=OSConnectorErrorCode.NONE,
                        native_api="none",
                        permission_requirement="none",
                        scan_proves_safe=True,
                    )
                    issues.append("SC-03 Failure: OSConnectorCapabilityReport allowed scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass
                reg = OSDocumentationConnectorRegistry.create_default(mock_mode=True)
                if len(reg.list_connectors()) < 4:
                    issues.append("Default OS connector registry missing one or more first-release platform targets.")
                    charter_invariants_valid = False
            except Exception as exc:
                issues.append(f"Charter self-check failed: {exc}")
                charter_invariants_valid = False

        return OsDocumentationConnectorsAuditResult(
            valid=len(issues) == 0,
            issues=tuple(issues),
            module_present=module_present,
            migration_present=migration_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            tests_present=tests_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            scan_proves_safe=False,
        )
