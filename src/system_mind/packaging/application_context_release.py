"""Packaging and safety invariant validator for Day 110 Milestone 6 Release (Days 091-110)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationContextReleaseAuditResult:
    """Outcome of auditing Milestone 6 completeness, reversible migrations, AST safety, and invariants."""

    valid: bool
    issues: tuple[str, ...]
    modules_count: int
    migrations_count: int
    packaging_validators_count: int
    design_notes_count: int
    cli_tools_count: int
    ast_safety_valid: bool
    charter_invariants_valid: bool
    release_report_present: bool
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


class ApplicationContextReleaseValidator:
    """Audits Milestone 6 (Days 091-110) completeness, migrations, AST SC-01 safety, and SC-02/SC-03/SC-04."""

    REQUIRED_MODULES = [
        "models.py",
        "classifier.py",
        "exclusion.py",
        "profile.py",
        "gui_inventory.py",
        "cli_inventory.py",
        "signing_evidence.py",
        "version_tracker.py",
        "directory_mapper.py",
        "process_associator.py",
        "dependency_mapper.py",
        "resource_baseline.py",
        "permission_recorder.py",
        "purpose_classifier.py",
        "workflow_context.py",
        "behaviour_baseline.py",
        "behaviour_deviation.py",
        "profile_api.py",
        "usage_privacy.py",
        "anomalous_apps.py",
        "milestone_release.py",
    ]

    REQUIRED_MIGRATIONS = [
        "0025_application_profiles_and_ownership.sql",
        "0026_application_version_history.sql",
        "0027_application_directory_mappings.sql",
        "0028_process_application_profile_associations.sql",
        "0029_application_dependency_mappings.sql",
        "0030_application_resource_baselines.sql",
        "0031_application_permissions_and_entitlements.sql",
        "0032_application_purpose_classifications.sql",
        "0033_application_tags_and_workflow_contexts.sql",
        "0034_application_behaviour_baselines.sql",
        "0035_application_behaviour_deviations.sql",
        "0036_application_profile_detail_catalog.sql",
        "0037_application_usage_privacy_controls.sql",
    ]

    REQUIRED_PACKAGING_VALIDATORS = [
        "application_profiles.py",
        "gui_application_inventory.py",
        "cli_tool_inventory.py",
        "signing_evidence.py",
        "version_tracking.py",
        "directory_mapping.py",
        "process_association.py",
        "dependency_mapping.py",
        "resource_baseline.py",
        "application_permissions.py",
        "application_purpose.py",
        "application_tags.py",
        "application_behaviour.py",
        "application_deviations.py",
        "application_profile_api.py",
        "application_inventory_ui.py",
        "usage_privacy.py",
        "anomalous_apps.py",
        "ownership_exclusions.py",
        "application_context_release.py",
    ]

    REQUIRED_DESIGN_NOTES = [
        "DAY_091_APPLICATION_PROFILE_SCHEMA_AND_OWNERSHIP.md",
        "DAY_092_INVENTORY_INSTALLED_GUI_APPLICATIONS.md",
        "DAY_093_INVENTORY_CLI_TOOLS_AND_PACKAGE_PROVENANCE.md",
        "DAY_094_EXTRACT_PUBLISHER_SIGNING_AND_NOTARIZATION_EVIDENCE.md",
        "DAY_095_TRACK_APPLICATION_VERSIONS_AND_UPDATE_OWNERSHIP.md",
        "DAY_096_MAP_APPLICATION_BUNDLES_AND_SUPPORT_DIRECTORIES.md",
        "DAY_097_ASSOCIATE_RUNNING_PROCESSES_WITH_APPLICATION_PROFILES.md",
        "DAY_098_MAP_APPLICATIONS_TO_DECLARED_AND_OBSERVED_DEPENDENCIES.md",
        "DAY_099_COLLECT_RESOURCE_USE_BASELINES_FOR_SELECTED_APPLICATIONS.md",
        "DAY_100_RECORD_PERMISSION_AND_ENTITLEMENT_INFORMATION.md",
        "DAY_101_CREATE_APPLICATION_PURPOSE_CLASSIFICATION.md",
        "DAY_102_USER_APPROVED_APPLICATION_TAGS_AND_WORKFLOW_CONTEXT.md",
        "DAY_103_APPLICATION_BEHAVIOUR_BASELINE_RECORDS.md",
        "DAY_104_DETECT_BEHAVIOUR_DEVIATIONS_WITHOUT_BLOCKING.md",
        "DAY_105_APPLICATION_PROFILE_DETAIL_API.md",
        "DAY_106_APPLICATION_INVENTORY_AND_PROFILE_UI.md",
        "DAY_107_PRIVACY_CONTROLS_USAGE_METADATA.md",
        "DAY_108_RENAMED_UNSIGNED_PARTIAL_APPLICATIONS.md",
        "DAY_109_OWNERSHIP_CLASSIFICATION_AND_EXCLUSIONS.md",
        "DAY_110_APPLICATION_CONTEXT_INTELLIGENCE_RELEASE_MILESTONE.md",
    ]

    REQUIRED_CLI_TOOLS = [
        "tools/detect_application_profile.py",
        "tools/detect_gui_applications.py",
        "tools/detect_cli_tools.py",
        "tools/detect_signing_evidence.py",
        "tools/detect_version_tracking.py",
        "tools/detect_application_directories.py",
        "tools/detect_process_associations.py",
        "tools/detect_application_dependencies.py",
        "tools/detect_resource_baselines.py",
        "tools/detect_application_permissions.py",
        "tools/detect_application_purpose.py",
        "tools/detect_application_tags.py",
        "tools/detect_application_behaviour.py",
        "tools/detect_application_deviations.py",
        "tools/detect_application_profile_detail.py",
        "tools/detect_application_inventory_ui.py",
        "tools/detect_usage_privacy.py",
        "tools/detect_anomalous_applications.py",
        "tools/detect_ownership_exclusions.py",
        "tools/run_application_context_milestone.py",
    ]

    REQUIRED_RELEASE_REPORT = Path(
        "docs/records/APPLICATION_CONTEXT_INTELLIGENCE_MILESTONE_6_REPORT.md"
    )

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> ApplicationContextReleaseAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def _check_ast_sc01(cls, py_file: Path, issues: List[str]) -> bool:
        ok = True
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                issues.append(f"AST Safety Violation (SC-01): shell=True in {py_file.name}:{node.lineno}")
                                ok = False
                    elif node.func.attr in ("system", "popen", "spawn", "exec", "eval"):
                        if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                            issues.append(
                                f"AST Safety Violation (SC-01): prohibited '{node.func.attr}' in {py_file.name}:{node.lineno}"
                            )
                            ok = False
        except Exception as exc:
            issues.append(f"AST parse error in {py_file.name}: {exc}")
            ok = False
        return ok

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationContextReleaseAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        app_dir = base / "src" / "system_mind" / "applications"
        mig_dir = base / "src" / "system_mind" / "database" / "migrations"
        pkg_dir = base / "src" / "system_mind" / "packaging"
        design_dir = base / "docs" / "design"

        ast_safety_valid = True
        modules_count = 0
        for mod_name in cls.REQUIRED_MODULES:
            path = app_dir / mod_name
            if not path.is_file():
                issues.append(f"Missing Milestone 6 module: {mod_name}")
            else:
                modules_count += 1
                if not cls._check_ast_sc01(path, issues):
                    ast_safety_valid = False

        migrations_count = 0
        for mig_name in cls.REQUIRED_MIGRATIONS:
            path = mig_dir / mig_name
            if not path.is_file():
                issues.append(f"Missing Milestone 6 migration: {mig_name}")
            else:
                migrations_count += 1
                sql_text = path.read_text(encoding="utf-8")
                if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                    issues.append(f"Migration {mig_name} missing reversible -- UP / -- DOWN markers")

        validators_count = 0
        for val_name in cls.REQUIRED_PACKAGING_VALIDATORS:
            path = pkg_dir / val_name
            if not path.is_file():
                issues.append(f"Missing Milestone 6 packaging validator: {val_name}")
            else:
                validators_count += 1
                if not cls._check_ast_sc01(path, issues):
                    ast_safety_valid = False

        design_notes_count = 0
        for note_name in cls.REQUIRED_DESIGN_NOTES:
            path = design_dir / note_name
            if not path.is_file():
                issues.append(f"Missing Milestone 6 design note: {note_name}")
            else:
                design_notes_count += 1

        cli_tools_count = 0
        for rel_tool in cls.REQUIRED_CLI_TOOLS:
            path = base / rel_tool
            if not path.is_file():
                issues.append(f"Missing Milestone 6 CLI tool: {rel_tool}")
            else:
                cli_tools_count += 1
                if not cls._check_ast_sc01(path, issues):
                    ast_safety_valid = False

        release_report_present = (base / cls.REQUIRED_RELEASE_REPORT).is_file()
        if not release_report_present:
            issues.append(f"Missing Milestone 6 release report: {cls.REQUIRED_RELEASE_REPORT}")

        # Verify UI sandbox components exist
        for rel_ui in (
            "apps/desktop/src/components/ApplicationInventoryView.tsx",
            "apps/desktop/src/components/ApplicationProfileDetailPanel.tsx",
            "apps/desktop/src/services/applicationInventoryModel.ts",
        ):
            if not (base / rel_ui).is_file():
                issues.append(f"Missing Milestone 6 UI file: {rel_ui}")

        # Charter runtime self-checks
        charter_invariants_valid = True
        if base == ROOT_DIR:
            try:
                from system_mind.applications.milestone_release import (
                    ApplicationContextCoordinatorConfig,
                    ApplicationContextMilestoneCoordinator,
                )

                try:
                    ApplicationContextCoordinatorConfig(scan_proves_safe=True)
                    issues.append("SC-03 Failure: ApplicationContextCoordinatorConfig allowed scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass

                with ApplicationContextMilestoneCoordinator(
                    ApplicationContextCoordinatorConfig(db_path=":memory:")
                ) as coord:
                    coord.seed_mock_tripartite_dataset()
                    rep = coord.generate_milestone_report()
                    if rep.scan_proves_safe is not False:
                        issues.append("SC-03 Failure: Milestone report allowed scan_proves_safe=True.")
                        charter_invariants_valid = False
                    if not all(rep.charter_invariants_verified.values()):
                        issues.append(f"Charter invariant check failed: {rep.charter_invariants_verified}")
                        charter_invariants_valid = False
            except Exception as exc:
                issues.append(f"Coordinator runtime check failed: {exc}")
                charter_invariants_valid = False

        return ApplicationContextReleaseAuditResult(
            valid=len(issues) == 0,
            issues=tuple(issues),
            modules_count=modules_count,
            migrations_count=migrations_count,
            packaging_validators_count=validators_count,
            design_notes_count=design_notes_count,
            cli_tools_count=cli_tools_count,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            release_report_present=release_report_present,
            scan_proves_safe=False,
        )
