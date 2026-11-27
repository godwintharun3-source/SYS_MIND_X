"""Packaging and safety invariant validator for Day 108 Renamed, Unsigned & Partial Applications."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class AnomalousAppsAuditResult:
    """Outcome of auditing Day 108 anomalous application inspection modules and tests."""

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


class AnomalousAppsValidator:
    """Audits Day 108 file completeness, AST SC-01 safety, and charter invariants."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_108_RENAMED_UNSIGNED_PARTIAL_APPLICATIONS.md"),
        Path("src/system_mind/applications/anomalous_apps.py"),
        Path("src/system_mind/applications/gui_inventory.py"),
        Path("src/system_mind/packaging/anomalous_apps.py"),
        Path("tools/detect_anomalous_applications.py"),
        Path("tests/test_renamed_unsigned_partial_apps.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> AnomalousAppsAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> AnomalousAppsAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 108 file: {rel}")

        module_present = (base / "src/system_mind/applications/anomalous_apps.py").is_file()
        design_note_present = (
            base / "docs/design/DAY_108_RENAMED_UNSIGNED_PARTIAL_APPLICATIONS.md"
        ).is_file()
        tool_present = (base / "tools/detect_anomalous_applications.py").is_file()
        tests_present = (base / "tests/test_renamed_unsigned_partial_apps.py").is_file()

        # Verify zero ambient shell (SC-01)
        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/applications/anomalous_apps.py"),
            Path("src/system_mind/packaging/anomalous_apps.py"),
            Path("tools/detect_anomalous_applications.py"),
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

        # Runtime charter checks
        charter_invariants_valid = True
        if base == ROOT_DIR:
            try:
                from system_mind.applications.anomalous_apps import (
                    AnomalousApplicationFinding,
                    AnomalySeverity,
                    ApplicationAnomalyCategory,
                    ApplicationAnomalyInspector,
                )
                from system_mind.applications.models import ComponentOwnership, SignatureStatus

                # SC-03 check
                try:
                    AnomalousApplicationFinding(
                        finding_id="bad",
                        category=ApplicationAnomalyCategory.UNSIGNED_BUNDLE,
                        severity=AnomalySeverity.MEDIUM,
                        bundle_path="/Applications/Bad.app",
                        app_id="local.bad",
                        display_name="Bad",
                        expected_name="signed",
                        observed_name="UNSIGNED",
                        ownership=ComponentOwnership.USER_MANAGED,
                        signature_status=SignatureStatus.UNSIGNED,
                        install_completeness="COMPLETE",
                        is_user_managed_protected=True,
                        is_excluded_from_autonomous_updates=True,
                        explanation="test",
                        scan_proves_safe=True,
                    )
                    issues.append("Charter Invariant Failure (SC-03): Finding allowed scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                # SC-04 check
                try:
                    ApplicationAnomalyInspector.inspect_bundle(Path.home() / "Documents" / "Secret.app")
                    issues.append("Charter Invariant Failure (SC-04): Allowed personal folder inspection.")
                    charter_invariants_valid = False
                except ValueError:
                    pass
            except Exception as exc:
                issues.append(f"Invariant self-check failed: {exc}")
                charter_invariants_valid = False

        valid = len(issues) == 0
        return AnomalousAppsAuditResult(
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
