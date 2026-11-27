"""Packaging and safety invariant validator for Day 109 Ownership Classification & User-App Exclusions."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class OwnershipExclusionsAuditResult:
    """Outcome of auditing Day 109 ownership classification and exclusion gates."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    tool_present: bool
    tests_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def passed(self) -> bool:
        return self.valid

    @property
    def errors(self) -> List[str]:
        return list(self.issues)


class OwnershipExclusionsValidator:
    """Audits Day 109 ownership & exclusion implementation, AST SC-01 safety, and SC-02/SC-03 invariants."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_109_OWNERSHIP_CLASSIFICATION_AND_EXCLUSIONS.md"),
        Path("src/system_mind/applications/classifier.py"),
        Path("src/system_mind/applications/exclusion.py"),
        Path("src/system_mind/applications/gui_inventory.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/updates/validator.py"),
        Path("src/system_mind/packaging/ownership_exclusions.py"),
        Path("tools/detect_ownership_exclusions.py"),
        Path("tests/test_ownership_classification_and_exclusions.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> OwnershipExclusionsAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> OwnershipExclusionsAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 109 file: {rel}")

        module_present = (base / "src/system_mind/applications/exclusion.py").is_file()
        design_note_present = (
            base / "docs/design/DAY_109_OWNERSHIP_CLASSIFICATION_AND_EXCLUSIONS.md"
        ).is_file()
        tool_present = (base / "tools/detect_ownership_exclusions.py").is_file()
        tests_present = (base / "tests/test_ownership_classification_and_exclusions.py").is_file()

        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/applications/classifier.py"),
            Path("src/system_mind/applications/exclusion.py"),
            Path("src/system_mind/updates/validator.py"),
            Path("src/system_mind/packaging/ownership_exclusions.py"),
            Path("tools/detect_ownership_exclusions.py"),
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
                from system_mind.applications.classifier import ApplicationOwnershipClassifier
                from system_mind.applications.exclusion import (
                    OwnershipExclusionAuditSummary,
                    UserAppExclusionEnforcer,
                )
                from system_mind.applications.models import (
                    ApplicationProfile,
                    ApplicationType,
                    ComponentOwnership,
                    InstallScope,
                )

                # SC-02 APFS writable Data volume fail-safe check
                apfs_data_app = ApplicationOwnershipClassifier.classify_path(
                    "/System/Volumes/Data/Applications/Google Chrome.app"
                )
                if apfs_data_app.ownership != ComponentOwnership.USER_MANAGED or not apfs_data_app.is_excluded_from_autonomous_updates:
                    issues.append("SC-02 Failure: /System/Volumes/Data/Applications app was not excluded as USER_MANAGED.")
                    charter_invariants_valid = False

                # SC-02 VENDOR_MANAGED exclusion check
                vendor_prof = ApplicationProfile(
                    app_id="com.microsoft.teams",
                    display_name="Microsoft Teams",
                    app_type=ApplicationType.USER_DESKTOP_APP,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/Applications/Microsoft Teams.app",
                    executable_path="/Applications/Microsoft Teams.app/Contents/MacOS/MSTeams",
                    ownership=ComponentOwnership.VENDOR_MANAGED,
                    managed_by="vendor",
                    is_excluded_from_autonomous_updates=True,
                )
                if not UserAppExclusionEnforcer.evaluate_profile(vendor_prof).is_excluded:
                    issues.append("SC-02 Failure: VENDOR_MANAGED profile was not excluded by UserAppExclusionEnforcer.")
                    charter_invariants_valid = False

                # SC-03 check
                try:
                    OwnershipExclusionAuditSummary(
                        total_profiles=0,
                        excluded_count=0,
                        system_eligible_count=0,
                        user_managed_count=0,
                        vendor_managed_count=0,
                        system_managed_count=0,
                        scan_proves_safe=True,
                    )
                    issues.append("SC-03 Failure: OwnershipExclusionAuditSummary allowed scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass
            except Exception as exc:
                issues.append(f"Invariant self-check failed: {exc}")
                charter_invariants_valid = False

        valid = len(issues) == 0
        return OwnershipExclusionsAuditResult(
            valid=valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            tests_present=tests_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            scan_proves_safe=False,
        )
