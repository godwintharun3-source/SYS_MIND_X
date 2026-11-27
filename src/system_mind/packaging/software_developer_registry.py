"""Packaging and safety invariant validator for Day 115 Software & Developer Doc Registry."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class SoftwareDeveloperRegistryAuditResult:
    """Outcome of auditing Day 115 software/developer doc registry, migration 0042, CLI, and invariants."""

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


class SoftwareDeveloperRegistryValidator:
    """Audits Day 115 completeness, migration 0042 reversibility, AST SC-01, and SC-02/03/04."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_115_SOFTWARE_AND_DEVELOPER_DOCUMENTATION_SOURCE_REGISTRY.md"),
        Path("src/system_mind/knowledge/software_developer_registry.py"),
        Path("src/system_mind/database/migrations/0042_software_developer_documentation_registry.sql"),
        Path("src/system_mind/packaging/software_developer_registry.py"),
        Path("tools/detect_software_developer_registry.py"),
        Path("tests/test_software_developer_registry.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> SoftwareDeveloperRegistryAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> SoftwareDeveloperRegistryAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 115 file: {rel}")

        module_present = (base / "src/system_mind/knowledge/software_developer_registry.py").is_file()
        mig_path = base / "src/system_mind/database/migrations/0042_software_developer_documentation_registry.sql"
        migration_present = mig_path.is_file()
        design_note_present = (
            base / "docs/design/DAY_115_SOFTWARE_AND_DEVELOPER_DOCUMENTATION_SOURCE_REGISTRY.md"
        ).is_file()
        tool_present = (base / "tools/detect_software_developer_registry.py").is_file()
        tests_present = (base / "tests/test_software_developer_registry.py").is_file()

        if migration_present:
            sql_text = mig_path.read_text(encoding="utf-8")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                issues.append("Migration 0042 missing reversible -- UP / -- DOWN markers.")
            for chk in (
                "CHECK (can_install_or_modify_packages = 0)",
                "CHECK (can_execute_samples = 0)",
                "CHECK (can_bypass_policy_gate = 0)",
                "CHECK (scan_proves_safe = 0)",
            ):
                if chk not in sql_text:
                    issues.append(f"Migration 0042 missing {chk}.")

        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/knowledge/software_developer_registry.py"),
            Path("src/system_mind/packaging/software_developer_registry.py"),
            Path("tools/detect_software_developer_registry.py"),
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
                from system_mind.core.types import ComponentOwnership
                from system_mind.knowledge.software_developer_registry import (
                    DeveloperEcosystem,
                    SoftwareDeveloperDocRegistry,
                    SoftwareDeveloperSourceSpec,
                    SoftwareDocCategory,
                )
                from system_mind.knowledge.trust_policy import (
                    KnowledgeContentFormat,
                    KnowledgeTrustLevel,
                    SourceVerificationMethod,
                )

                try:
                    SoftwareDeveloperSourceSpec(
                        source_id="bad",
                        ecosystem=DeveloperEcosystem.PYTHON_PYPI,
                        category=SoftwareDocCategory.LANGUAGE_RUNTIME,
                        package_or_tool_name="pip",
                        source_uri="https://pypi.org/project/pip/",
                        content_format=KnowledgeContentFormat.MARKDOWN,
                        claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                        verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                        ownership_class=ComponentOwnership.USER_MANAGED,
                        is_excluded_from_autonomous_updates=False,
                    )
                    issues.append("SC-02 Failure: USER_MANAGED software doc allowed auto-update flag.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                reg = SoftwareDeveloperDocRegistry.create_default(allow_extended_dev_domains=True)
                if len(reg.list_sources()) < 4:
                    issues.append("Default software/developer doc registry missing expected sources.")
                    charter_invariants_valid = False
            except Exception as exc:
                issues.append(f"Charter self-check failed: {exc}")
                charter_invariants_valid = False

        return SoftwareDeveloperRegistryAuditResult(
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
