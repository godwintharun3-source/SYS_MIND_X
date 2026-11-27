"""Packaging and safety invariant validator for Day 114 Hardware & Vendor Doc Registry."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class HardwareVendorRegistryAuditResult:
    """Outcome of auditing Day 114 hardware/vendor doc registry, migration 0041, CLI, and invariants."""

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


class HardwareVendorRegistryValidator:
    """Audits Day 114 completeness, migration 0041 reversibility, AST SC-01, and SC-02/03/NG-01."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_114_HARDWARE_AND_VENDOR_DOCUMENTATION_SOURCE_REGISTRY.md"),
        Path("src/system_mind/knowledge/hardware_vendor_registry.py"),
        Path("src/system_mind/database/migrations/0041_hardware_vendor_documentation_registry.sql"),
        Path("src/system_mind/packaging/hardware_vendor_registry.py"),
        Path("tools/detect_hardware_vendor_registry.py"),
        Path("tests/test_hardware_vendor_registry.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> HardwareVendorRegistryAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> HardwareVendorRegistryAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 114 file: {rel}")

        module_present = (base / "src/system_mind/knowledge/hardware_vendor_registry.py").is_file()
        mig_path = base / "src/system_mind/database/migrations/0041_hardware_vendor_documentation_registry.sql"
        migration_present = mig_path.is_file()
        design_note_present = (
            base / "docs/design/DAY_114_HARDWARE_AND_VENDOR_DOCUMENTATION_SOURCE_REGISTRY.md"
        ).is_file()
        tool_present = (base / "tools/detect_hardware_vendor_registry.py").is_file()
        tests_present = (base / "tests/test_hardware_vendor_registry.py").is_file()

        if migration_present:
            sql_text = mig_path.read_text(encoding="utf-8")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                issues.append("Migration 0041 missing reversible -- UP / -- DOWN markers.")
            for chk in (
                "CHECK (is_autonomous_flashing_allowed = 0)",
                "CHECK (can_execute_firmware = 0)",
                "CHECK (can_bypass_policy_gate = 0)",
                "CHECK (scan_proves_safe = 0)",
            ):
                if chk not in sql_text:
                    issues.append(f"Migration 0041 missing {chk}.")

        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/knowledge/hardware_vendor_registry.py"),
            Path("src/system_mind/packaging/hardware_vendor_registry.py"),
            Path("tools/detect_hardware_vendor_registry.py"),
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
                from system_mind.knowledge.hardware_vendor_registry import (
                    HardwareArchScope,
                    HardwareSubsystem,
                    HardwareVendorDocRegistry,
                    HardwareVendorSourceSpec,
                )
                from system_mind.knowledge.ingestion import DocumentPlatformScope
                from system_mind.knowledge.trust_policy import (
                    KnowledgeContentFormat,
                    KnowledgeTrustLevel,
                    SourceVerificationMethod,
                )

                try:
                    HardwareVendorSourceSpec(
                        source_id="bad",
                        vendor_id="bad",
                        vendor_name="bad",
                        vendor_domain="support.apple.com",
                        hardware_subsystem=HardwareSubsystem.CPU_SOC,
                        architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
                        platform_scope=DocumentPlatformScope.MACOS,
                        ownership_class=ComponentOwnership.VENDOR_MANAGED,
                        claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                        verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                        source_uri="https://support.apple.com/docs",
                        content_format=KnowledgeContentFormat.MARKDOWN,
                        product_name="Bad",
                        is_autonomous_flashing_allowed=True,
                    )
                    issues.append("NG-01 Failure: HardwareVendorSourceSpec allowed autonomous flashing.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                reg = HardwareVendorDocRegistry.create_default(allow_extended_oem_domains=True)
                if len(reg.list_sources()) < 4:
                    issues.append("Default hardware/vendor doc registry missing expected sources.")
                    charter_invariants_valid = False
            except Exception as exc:
                issues.append(f"Charter self-check failed: {exc}")
                charter_invariants_valid = False

        return HardwareVendorRegistryAuditResult(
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
