"""Packaging, safety boundary, and wire alignment validator for Day 106 Application Inventory and Profile UI."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationInventoryUiAuditResult:
    """Outcome of auditing Day 106 application inventory and profile UI components."""

    valid: bool
    issues: tuple[str, ...]
    ui_files_present: bool
    design_note_present: bool
    tool_present: bool
    ts_sandbox_safety_valid: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    api_alignment_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is strictly False."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def passed(self) -> bool:
        """Alias for valid property."""
        return self.valid

    @property
    def errors(self) -> List[str]:
        """Alias for issues list."""
        return list(self.issues)


class ApplicationInventoryUiValidator:
    """Audits completeness, presentation sandbox boundaries, and API alignment of Day 106 UI."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_106_APPLICATION_INVENTORY_AND_PROFILE_UI.md"),
        Path("apps/desktop/src/types/api.ts"),
        Path("apps/desktop/src/services/client.ts"),
        Path("apps/desktop/src/services/applicationInventoryModel.ts"),
        Path("apps/desktop/src/services/mockCatalog.ts"),
        Path("apps/desktop/src/components/ApplicationInventoryView.tsx"),
        Path("apps/desktop/src/components/ApplicationProfileDetailPanel.tsx"),
        Path("apps/desktop/src/App.tsx"),
        Path("apps/desktop/src/styles/index.css"),
        Path("apps/desktop/src/__tests__/applicationInventory.test.ts"),
        Path("tools/detect_application_inventory_ui.py"),
    ]

    BANNED_TS_MODULES = (
        "child_process",
        "execa",
        "shelljs",
        "sudo-prompt",
        "node-pty",
        "ffi-napi",
    )

    BANNED_TS_SINKS = (
        "eval(",
        "new Function(",
        "dangerouslySetInnerHTML",
    )

    def __init__(self, project_root: Optional[Path] = None) -> None:
        """Initialize validator with optional project root override."""
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> ApplicationInventoryUiAuditResult:
        """Execute audit against configured project root."""
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationInventoryUiAuditResult:
        """Run comprehensive validation of Day 106 UI files, boundaries, and contracts."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files exist
        missing_count = 0
        for req in cls.REQUIRED_FILES:
            if not (base / req).is_file():
                issues.append(f"Missing required Day 106 UI file: {req}")
                missing_count += 1

        ui_files_present = missing_count == 0
        design_note_present = (base / "docs/design/DAY_106_APPLICATION_INVENTORY_AND_PROFILE_UI.md").is_file()
        tool_present = (base / "tools/detect_application_inventory_ui.py").is_file()

        # 2. Check TypeScript / TSX presentation sandbox boundaries (SC-01)
        ts_sandbox_safety_valid = True
        ts_dir = base / "apps/desktop/src"
        if ts_dir.is_dir():
            for ts_file in sorted(ts_dir.rglob("*.ts*")):
                rel_name = ts_file.relative_to(base)
                content = ts_file.read_text(encoding="utf-8")
                for mod in cls.BANNED_TS_MODULES:
                    if f'"{mod}"' in content or f"'{mod}'" in content:
                        issues.append(
                            f"Presentation Boundary Violation (SC-01): banned import '{mod}' in {rel_name}"
                        )
                        ts_sandbox_safety_valid = False
                for sink in cls.BANNED_TS_SINKS:
                    if sink in content:
                        issues.append(
                            f"Presentation Safety Violation (SC-01): unsafe sink '{sink}' in {rel_name}"
                        )
                        ts_sandbox_safety_valid = False
        else:
            ts_sandbox_safety_valid = False
            issues.append("Missing apps/desktop/src directory.")

        # 3. Check Python AST safety for validator and CLI tool (SC-01)
        ast_safety_valid = True
        for py_rel in (
            Path("src/system_mind/packaging/application_inventory_ui.py"),
            Path("tools/detect_application_inventory_ui.py"),
        ):
            py_file = base / py_rel
            if not py_file.is_file():
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(
                                        f"AST Safety Violation (SC-01): shell=True in {py_rel}:{node.lineno}"
                                    )
                                    ast_safety_valid = False
                        elif node.func.attr in ("system", "popen", "spawn"):
                            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                                issues.append(
                                    f"AST Safety Violation (SC-01): prohibited '{node.func.attr}' in {py_rel}:{node.lineno}"
                                )
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parse failure in {py_rel}: {exc}")
                ast_safety_valid = False

        # 4. Verify charter invariant markers across UI logic and components
        charter_invariants_valid = True
        model_file = base / "apps/desktop/src/services/applicationInventoryModel.ts"
        inv_comp = base / "apps/desktop/src/components/ApplicationInventoryView.tsx"
        det_comp = base / "apps/desktop/src/components/ApplicationProfileDetailPanel.tsx"
        app_tsx = base / "apps/desktop/src/App.tsx"

        if model_file.is_file():
            m_txt = model_file.read_text(encoding="utf-8")
            for required_fn in (
                "isPersonalSurveillancePath",
                "sanitizePathForDisplay",
                "evaluateSovereigntyDisplay",
                "evaluateScanNotSafeNotice",
                "deriveInventoryUiState",
            ):
                if required_fn not in m_txt:
                    issues.append(f"View-model missing required invariant helper: {required_fn}")
                    charter_invariants_valid = False
        else:
            charter_invariants_valid = False

        if inv_comp.is_file() and det_comp.is_file():
            combined_ui = inv_comp.read_text(encoding="utf-8") + "\n" + det_comp.read_text(encoding="utf-8")
            for marker in (
                "scan_proves_safe",
                "is_autonomous_blocking_allowed",
                "sanitizePathForDisplay",
                "evaluateSovereigntyDisplay",
                "evaluateScanNotSafeNotice",
            ):
                if marker not in combined_ui:
                    issues.append(f"UI components missing mandatory safety marker: {marker}")
                    charter_invariants_valid = False
        else:
            charter_invariants_valid = False

        if app_tsx.is_file():
            app_txt = app_tsx.read_text(encoding="utf-8")
            if "ApplicationInventoryView" not in app_txt or '"applications"' not in app_txt:
                issues.append("App.tsx must integrate ApplicationInventoryView under 'applications' tab")
                charter_invariants_valid = False

        # 5. Wire alignment verification against backend API DTO keys
        api_alignment_valid = True
        client_file = base / "apps/desktop/src/services/client.ts"
        types_file = base / "apps/desktop/src/types/api.ts"
        if client_file.is_file() and types_file.is_file():
            c_txt = client_file.read_text(encoding="utf-8")
            t_txt = types_file.read_text(encoding="utf-8")
            for endpoint_fn in (
                "getApplicationProfiles",
                "getApplicationProfileDetail",
                "getApplicationInventoryMetrics",
            ):
                if endpoint_fn not in c_txt:
                    issues.append(f"client.ts missing Day 105/106 endpoint method: {endpoint_fn}")
                    api_alignment_valid = False
            for dto in (
                "ApplicationProfileSummary",
                "ApplicationInventoryMetrics",
                "ApplicationProfileDetail",
                "ApplicationProfileQueryResponse",
                "ApplicationInventoryFilterState",
            ):
                if dto not in t_txt:
                    issues.append(f"types/api.ts missing DTO contract: {dto}")
                    api_alignment_valid = False
        else:
            api_alignment_valid = False

        # Verify ephemeral mock API produces matching keys
        if base == ROOT_DIR:
            try:
                from system_mind.applications.profile_api import ApplicationProfileDetailApi

                mock_api = ApplicationProfileDetailApi.create_ephemeral_mock_api()
                listing = mock_api.list_profiles()
                if listing.total_count < 5:
                    issues.append("Ephemeral mock catalog expected >= 5 profiles across all ownership tiers")
                    api_alignment_valid = False
                detail = mock_api.get_profile_detail("com.microsoft.VSCode")
                if detail is None:
                    issues.append("Ephemeral mock catalog failed to resolve com.microsoft.VSCode")
                    api_alignment_valid = False
                else:
                    d = detail.to_dict()
                    if d.get("scan_proves_safe") is not False:
                        issues.append("API detail returned scan_proves_safe != False")
                        api_alignment_valid = False
                    if d.get("is_autonomous_blocking_allowed") is not False:
                        issues.append("API detail returned is_autonomous_blocking_allowed != False")
                        api_alignment_valid = False
            except Exception as exc:
                issues.append(f"Backend mock catalog contract check failed: {exc}")
                api_alignment_valid = False

        valid = len(issues) == 0
        return ApplicationInventoryUiAuditResult(
            valid=valid,
            issues=tuple(issues),
            ui_files_present=ui_files_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ts_sandbox_safety_valid=ts_sandbox_safety_valid,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            api_alignment_valid=api_alignment_valid,
            scan_proves_safe=False,
        )
