"""Packaging, safety boundary, and migration validator for Day 107 Usage Metadata Privacy Controls."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class UsagePrivacyAuditResult:
    """Outcome of auditing Day 107 usage metadata privacy controls."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    migration_present: bool
    design_note_present: bool
    tool_present: bool
    api_integration_valid: bool
    ui_integration_valid: bool
    ast_safety_valid: bool
    ts_sandbox_safety_valid: bool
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


class UsagePrivacyValidator:
    """Audits Day 107 usage privacy controller, migration 0037, API/UI integration, and invariants."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_107_PRIVACY_CONTROLS_USAGE_METADATA.md"),
        Path("src/system_mind/database/migrations/0037_application_usage_privacy_controls.sql"),
        Path("src/system_mind/applications/usage_privacy.py"),
        Path("src/system_mind/packaging/usage_privacy.py"),
        Path("tools/detect_usage_privacy.py"),
        Path("tests/test_usage_privacy_controls.py"),
    ]

    BANNED_TS_MODULES = ("child_process", "execa", "shelljs", "sudo-prompt", "node-pty", "ffi-napi")
    BANNED_TS_SINKS = ("eval(", "new Function(", "dangerouslySetInnerHTML")

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> UsagePrivacyAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> UsagePrivacyAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. File completeness
        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 107 file: {rel}")

        module_present = (base / "src/system_mind/applications/usage_privacy.py").is_file()
        mig_path = base / "src/system_mind/database/migrations/0037_application_usage_privacy_controls.sql"
        migration_present = mig_path.is_file()
        design_note_present = (base / "docs/design/DAY_107_PRIVACY_CONTROLS_USAGE_METADATA.md").is_file()
        tool_present = (base / "tools/detect_usage_privacy.py").is_file()

        # 2. Migration 0037 checks
        if migration_present:
            sql_txt = mig_path.read_text(encoding="utf-8")
            for required_token in (
                "usage_privacy_policies",
                "usage_privacy_redaction_events",
                "v_application_privacy_posture",
                "CHECK (scan_proves_safe = 0)",
                "0 AS scan_proves_safe",
                "OFF_EXCLUDED",
                "AGGREGATE_ONLY",
                "STRICT_MINIMAL",
                "BALANCED_PSEUDONYMIZED",
                "-- DOWN",
            ):
                if required_token not in sql_txt:
                    issues.append(f"Migration 0037 missing required SQL construct: {required_token}")

        # 3. API integration checks
        api_integration_valid = True
        server_path = base / "src/system_mind/api/server.py"
        profile_api_path = base / "src/system_mind/applications/profile_api.py"
        if server_path.is_file() and profile_api_path.is_file():
            srv_txt = server_path.read_text(encoding="utf-8")
            papi_txt = profile_api_path.read_text(encoding="utf-8")
            if "/api/v1/applications/privacy" not in srv_txt or "idempotency_key" not in srv_txt:
                issues.append("server.py missing /api/v1/applications/privacy or idempotency_key enforcement.")
                api_integration_valid = False
            if "privacy_controller" not in papi_txt or "apply_privacy_controls_to_detail_dict" not in papi_txt:
                issues.append("profile_api.py missing UsagePrivacyController integration.")
                api_integration_valid = False
        else:
            api_integration_valid = False
            issues.append("Missing API server or profile_api module.")

        # 4. UI integration & sandbox checks
        ui_integration_valid = True
        ts_sandbox_safety_valid = True
        client_ts = base / "apps/desktop/src/services/client.ts"
        model_ts = base / "apps/desktop/src/services/applicationInventoryModel.ts"
        inv_tsx = base / "apps/desktop/src/components/ApplicationInventoryView.tsx"
        det_tsx = base / "apps/desktop/src/components/ApplicationProfileDetailPanel.tsx"

        if client_ts.is_file() and model_ts.is_file() and inv_tsx.is_file() and det_tsx.is_file():
            c_txt = client_ts.read_text(encoding="utf-8")
            m_txt = model_ts.read_text(encoding="utf-8")
            i_txt = inv_tsx.read_text(encoding="utf-8")
            d_txt = det_tsx.read_text(encoding="utf-8")
            for fn in ("getUsagePrivacy", "updateUsagePrivacy"):
                if fn not in c_txt:
                    issues.append(f"client.ts missing Day 107 privacy method: {fn}")
                    ui_integration_valid = False
            for helper in ("USAGE_PRIVACY_MODES", "PROHIBITED_SURVEILLANCE_LABELS", "formatPrivacyModeBadge"):
                if helper not in m_txt:
                    issues.append(f"applicationInventoryModel.ts missing Day 107 helper: {helper}")
                    ui_integration_valid = False
            if "onUpdatePrivacyMode" not in d_txt or "onPurgeUsageMetadata" not in d_txt or "Usage Metadata" not in i_txt:
                issues.append("Desktop UI components missing Day 107 privacy controls.")
                ui_integration_valid = False
        else:
            ui_integration_valid = False
            issues.append("Missing expected desktop UI files for privacy controls.")

        ts_dir = base / "apps/desktop/src"
        if ts_dir.is_dir():
            for ts_file in sorted(ts_dir.rglob("*.ts*")):
                txt = ts_file.read_text(encoding="utf-8")
                rel = ts_file.relative_to(base)
                for mod in cls.BANNED_TS_MODULES:
                    if f'"{mod}"' in txt or f"'{mod}'" in txt:
                        issues.append(f"Presentation Sandbox Violation (SC-01): banned import '{mod}' in {rel}")
                        ts_sandbox_safety_valid = False
                for sink in cls.BANNED_TS_SINKS:
                    if sink in txt:
                        issues.append(f"Presentation Sandbox Violation (SC-01): unsafe sink '{sink}' in {rel}")
                        ts_sandbox_safety_valid = False
        else:
            ts_sandbox_safety_valid = False
            issues.append("Missing apps/desktop/src directory.")

        # 5. Python AST safety (SC-01)
        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/applications/usage_privacy.py"),
            Path("src/system_mind/packaging/usage_privacy.py"),
            Path("tools/detect_usage_privacy.py"),
        ):
            py_path = base / rel_py
            if not py_path.is_file():
                continue
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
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

        # 6. Runtime invariant checks on controller primitives
        charter_invariants_valid = True
        if base == ROOT_DIR:
            try:
                from system_mind.applications.usage_privacy import (
                    ProhibitedSurveillanceCategory,
                    UsagePrivacyMode,
                    UsagePrivacyPolicy,
                    reject_prohibited_surveillance,
                    validate_usage_path_boundary,
                )

                # SC-03 check
                try:
                    UsagePrivacyPolicy(
                        policy_id="bad",
                        device_id="default",
                        scope="GLOBAL",
                        app_id="__GLOBAL__",
                        privacy_mode=UsagePrivacyMode.BALANCED_PSEUDONYMIZED,
                        scan_proves_safe=True,
                    )
                    issues.append("Charter Invariant Failure (SC-03): accepted scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                # SC-04 surveillance check
                try:
                    reject_prohibited_surveillance(
                        requested_facets=[ProhibitedSurveillanceCategory.KEYSTROKES.value]
                    )
                    issues.append("Charter Invariant Failure (SC-04): allowed KEYSTROKES facet.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                # SC-04 path check
                try:
                    validate_usage_path_boundary("/Users/alice/Documents/tax_return.pdf")
                    issues.append("Charter Invariant Failure (SC-04): allowed personal document path.")
                    charter_invariants_valid = False
                except ValueError:
                    pass
            except Exception as exc:
                issues.append(f"Invariant self-test error: {exc}")
                charter_invariants_valid = False

        valid = len(issues) == 0
        return UsagePrivacyAuditResult(
            valid=valid,
            issues=tuple(issues),
            module_present=module_present,
            migration_present=migration_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            api_integration_valid=api_integration_valid,
            ui_integration_valid=ui_integration_valid,
            ast_safety_valid=ast_safety_valid,
            ts_sandbox_safety_valid=ts_sandbox_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            scan_proves_safe=False,
        )
