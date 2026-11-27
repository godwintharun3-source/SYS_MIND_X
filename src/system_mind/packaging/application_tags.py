"""Packaging and safety invariant validator for Day 102 User-Approved Application Tags and Workflow Context."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationTagAuditResult:
    """Outcome of auditing Day 102 application tag and workflow context components."""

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


class ApplicationTagValidator:
    """Audits completeness, safety, and packaging of Day 102 tag and workflow context components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/workflow_context.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0033_application_tags_and_workflow_contexts.sql"),
        Path("docs/design/DAY_102_USER_APPROVED_APPLICATION_TAGS_AND_WORKFLOW_CONTEXT.md"),
        Path("tools/detect_application_tags.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationTagAuditResult:
        """Executes comprehensive packaging audit across application tag and workflow components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/workflow_context.py")
        migration_file = base / Path("src/system_mind/database/migrations/0033_application_tags_and_workflow_contexts.sql")
        design_note = base / Path("docs/design/DAY_102_USER_APPROVED_APPLICATION_TAGS_AND_WORKFLOW_CONTEXT.md")
        tool_file = base / Path("tools/detect_application_tags.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/application_tags.py"),
            tool_file,
        ]

        for p_file in python_files_to_check:
            if not p_file.is_file():
                continue
            try:
                tree = ast.parse(p_file.read_text(encoding="utf-8"), filename=str(p_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect os.system, subprocess.run(..., shell=True)
                        if isinstance(node.func, ast.Attribute):
                            if node.func.attr == "system" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                                issues.append(f"AST Safety Violation (SC-01): os.system call detected in {p_file.name}:{node.lineno}")
                                ast_safety_valid = False
                            if node.func.attr in ("run", "Popen", "check_output", "call") and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                                for kw in node.keywords:
                                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                        issues.append(f"AST Safety Violation (SC-01): shell=True detected in {p_file.name}:{node.lineno}")
                                        ast_safety_valid = False
            except Exception as exc:
                issues.append(f"Failed to parse AST for {p_file.name}: {exc}")
                ast_safety_valid = False

        # 3. Charter Invariants Verification
        charter_invariants_valid = True

        if migration_present:
            migration_content = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" not in migration_content:
                issues.append("Migration 0033 missing mandatory CHECK (scan_proves_safe = 0) constraint (SC-03).")
                charter_invariants_valid = False
            if "0 AS scan_proves_safe" not in migration_content and "0 as scan_proves_safe" not in migration_content:
                issues.append("Migration 0033 view missing mandatory 0 AS scan_proves_safe column (SC-03).")
                charter_invariants_valid = False
            if "is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0)" not in migration_content:
                issues.append("Migration 0033 missing mandatory is_autonomous_mutation_allowed = 0 constraint (SC-02).")
                charter_invariants_valid = False

        # 4. Functional Verification
        functional_verification_valid = True
        try:
            from system_mind.applications.models import ApplicationProfile, ApplicationType, ComponentOwnership, InstallScope
            from system_mind.applications.workflow_context import (
                ApplicationTagWorkflowManager,
                ApplicationUserTag,
                TagApprovalState,
                TagDomain,
                WorkflowCriticality,
                validate_privacy_boundary,
            )

            # Test privacy boundary rejection (SC-04)
            try:
                validate_privacy_boundary(str(Path.home() / "Documents" / "Secret.docx"))
                issues.append("Privacy boundary failed to reject ~/Documents (SC-04).")
                functional_verification_valid = False
            except ValueError:
                pass  # expected

            # Test safe tag rejection (SC-03)
            try:
                ApplicationUserTag(
                    tag_id="tag_invalid",
                    profile_urn="urn:app:test",
                    app_id="com.test",
                    tag_name="verified_safe",
                    tag_domain=TagDomain.FUNCTIONAL,
                    approval_state=TagApprovalState.USER_CREATED,
                    actor="user",
                )
                issues.append("Failed to reject tag claiming safety 'verified_safe' (SC-03).")
                functional_verification_valid = False
            except ValueError:
                pass  # expected

            manager = ApplicationTagWorkflowManager()

            # Test tag creation and proposal state machine (INV-TAG-01)
            u_tag = manager.create_user_tag("urn:app:test", "com.test", "finance", TagDomain.ORGANIZATIONAL)
            if u_tag.approval_state != TagApprovalState.USER_CREATED or not u_tag.is_active:
                issues.append("User-created tag failed active state assertion.")
                functional_verification_valid = False

            p_tag = manager.propose_tag("urn:app:test", "com.test", "browser-dev", TagDomain.ENVIRONMENT)
            if p_tag.approval_state != TagApprovalState.PROPOSED or p_tag.is_active:
                issues.append("Proposed tag must not be active before approval.")
                functional_verification_valid = False

            # Test in-memory DB persistence and approval workflow
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            if migration_present:
                conn.execute("PRAGMA foreign_keys = OFF;")
                up_sql = migration_content.split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)

                manager.save_tag(p_tag, conn=conn)
                appr_tag = manager.approve_tag("urn:app:test", "browser-dev", actor="user", conn=conn)
                if not appr_tag or appr_tag.approval_state != TagApprovalState.USER_APPROVED or not appr_tag.is_active:
                    issues.append("Tag approval workflow failed.")
                    functional_verification_valid = False

                # Test workflow creation and binding
                wf = manager.create_workflow("Dev Core", "Core workflow", WorkflowCriticality.HIGH, conn=conn)
                binding = manager.bind_application_to_workflow(wf.workflow_id, "urn:app:test", "com.test", conn=conn)
                if not binding:
                    issues.append("Workflow binding failed.")
                    functional_verification_valid = False

        except Exception as exc:
            issues.append(f"Functional verification encountered exception: {exc}")
            functional_verification_valid = False

        valid = (
            len(issues) == 0
            and module_present
            and migration_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
        )

        return ApplicationTagAuditResult(
            valid=valid,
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
