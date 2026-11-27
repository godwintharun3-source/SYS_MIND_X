"""Comprehensive unit, contract, and safety-critical tests for Day 102 User-Approved Application Tags and Workflow Context.

Verifies:
- INV-TAG-01: User sovereignty and explicit approval state machine.
- INV-TAG-02 / SC-02: Component ownership sovereignty protection.
- INV-TAG-03 / SC-03: Universal 'scan_proves_safe = False' invariant.
- INV-TAG-04 / SC-04: Non-surveillance privacy boundary rejection.
- INV-TAG-05 / SC-01: Zero ambient shell authority (pure Python / parameterized SQL).
- INV-TAG-06: Structured workflow context modeling and criticality.
- INV-TAG-07: Verifiable audit trail and attribution.
- INV-TAG-08: Relational integrity with foreign key cascade.
- Migration 0033 apply, rollback, and re-apply.
- Packaging validator and developer CLI tool execution.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.workflow_context import (
    ApplicationTagWorkflowManager,
    ApplicationUserTag,
    ApplicationWorkflowBinding,
    ApplicationWorkflowContext,
    TagApprovalState,
    TagDomain,
    WorkflowCriticality,
    WorkflowStatus,
    validate_privacy_boundary,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_tags import ApplicationTagValidator

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database with all migrations applied through 0033."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


@pytest.fixture
def manager(db_conn: sqlite3.Connection) -> ApplicationTagWorkflowManager:
    """Fixture providing an ApplicationTagWorkflowManager instance bound to in-memory DB."""
    return ApplicationTagWorkflowManager(db_conn=db_conn)


# ---------------------------------------------------------------------------
# 1. Domain Taxonomy & Dataclass Contract Tests
# ---------------------------------------------------------------------------

def test_tag_and_workflow_taxonomies() -> None:
    """Verify enum members across tag approval states, domains, criticality, and status."""
    assert {s.value for s in TagApprovalState} == {"USER_CREATED", "USER_APPROVED", "PROPOSED", "REJECTED"}
    assert {d.value for d in TagDomain} == {"ORGANIZATIONAL", "ENVIRONMENT", "DATA_SENSITIVITY", "FUNCTIONAL", "MAINTENANCE"}
    assert {c.value for c in WorkflowCriticality} == {"MISSION_CRITICAL", "HIGH", "STANDARD", "LOW"}
    assert {st.value for st in WorkflowStatus} == {"ACTIVE", "DORMANT", "ARCHIVED"}


def test_tag_contract_and_sc03_safety_claims() -> None:
    """Verify ApplicationUserTag enforces SC-03: scan_proves_safe = False and forbids safety-claiming names."""
    tag = ApplicationUserTag(
        tag_id="tag_1",
        profile_urn="urn:system_mind:app:default:com.test.app",
        app_id="com.test.app",
        tag_name="development",
        tag_domain=TagDomain.FUNCTIONAL,
        approval_state=TagApprovalState.USER_CREATED,
        actor="user",
        scan_proves_safe=False,
    )
    assert tag.is_active is True
    assert tag.scan_proves_safe is False

    # Attempting to set scan_proves_safe=True must raise ValueError (SC-03)
    with pytest.raises(ValueError, match="SC-03 Invariant Violation"):
        ApplicationUserTag(
            tag_id="tag_invalid",
            profile_urn="urn:system_mind:app:default:com.test.app",
            app_id="com.test.app",
            tag_name="development",
            tag_domain=TagDomain.FUNCTIONAL,
            approval_state=TagApprovalState.USER_CREATED,
            actor="user",
            scan_proves_safe=True,
        )

    # Forbidding tags claiming safety (e.g. 'safe', 'verified_safe', 'malware_free')
    for bad_tag in ("safe", "verified_safe", "trusted_clean", "malware_free"):
        with pytest.raises(ValueError, match="Tag name '.*' claiming safety is strictly prohibited"):
            ApplicationUserTag(
                tag_id="tag_bad",
                profile_urn="urn:system_mind:app:default:com.test.app",
                app_id="com.test.app",
                tag_name=bad_tag,
                tag_domain=TagDomain.FUNCTIONAL,
                approval_state=TagApprovalState.USER_CREATED,
                actor="user",
            )


def test_workflow_and_binding_contract_invariants() -> None:
    """Verify workflow and binding contracts enforce SC-02 and SC-03 invariants."""
    wf = ApplicationWorkflowContext(
        workflow_id="wf_1",
        workflow_name="Core Dev",
        criticality=WorkflowCriticality.MISSION_CRITICAL,
        scan_proves_safe=False,
    )
    assert wf.scan_proves_safe is False
    assert wf.is_autonomous_mutation_allowed is False

    with pytest.raises(ValueError, match="SC-03 Invariant Violation"):
        ApplicationWorkflowContext(
            workflow_id="wf_bad",
            workflow_name="Bad",
            scan_proves_safe=True,
        )

    with pytest.raises(ValueError, match="SC-02 Invariant Violation"):
        ApplicationWorkflowBinding(
            binding_id="b_bad",
            workflow_id="wf_1",
            profile_urn="urn:app:test",
            app_id="com.test",
            is_autonomous_mutation_allowed=True,
        )


# ---------------------------------------------------------------------------
# 2. Tag State Machine & Sovereignty Tests (INV-TAG-01, INV-TAG-02)
# ---------------------------------------------------------------------------

def test_tag_lifecycle_state_machine(manager: ApplicationTagWorkflowManager, db_conn: sqlite3.Connection) -> None:
    """Verify tag creation, proposal, human approval, and rejection workflow."""
    # Register dummy profile for foreign key
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn
    profile = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    engine.save_profile(profile)

    # 1. Create User Tag (starts in USER_CREATED and active)
    u_tag = manager.create_user_tag(
        profile_urn=profile.profile_urn,
        app_id=profile.app_id,
        tag_name="primary-ide",
        tag_domain=TagDomain.FUNCTIONAL,
    )
    assert u_tag.approval_state == TagApprovalState.USER_CREATED
    assert u_tag.is_active is True
    assert u_tag.approved_at is not None

    # 2. Propose Tag by Agent (starts in PROPOSED and inactive)
    p_tag = manager.propose_tag(
        profile_urn=profile.profile_urn,
        app_id=profile.app_id,
        tag_name="cloud-deployment",
        tag_domain=TagDomain.ENVIRONMENT,
        actor="agent_proposal",
    )
    assert p_tag.approval_state == TagApprovalState.PROPOSED
    assert p_tag.is_active is False
    assert p_tag.approved_at is None

    # Retrieve only active tags: should only find u_tag
    active_tags = manager.get_tags_for_profile(profile.profile_urn, only_active=True)
    assert len(active_tags) == 1
    assert active_tags[0].tag_name == "primary-ide"

    # 3. Human User Approves the Proposed Tag
    appr_tag = manager.approve_tag(profile.profile_urn, "cloud-deployment", actor="user")
    assert appr_tag is not None
    assert appr_tag.approval_state == TagApprovalState.USER_APPROVED
    assert appr_tag.is_active is True
    assert appr_tag.approved_at is not None

    # Both are active now
    active_tags_now = manager.get_tags_for_profile(profile.profile_urn, only_active=True)
    assert len(active_tags_now) == 2

    # 4. Propose and Reject a Tag
    r_tag = manager.propose_tag(
        profile_urn=profile.profile_urn,
        app_id=profile.app_id,
        tag_name="unwanted-tag",
        actor="agent_proposal",
    )
    rejected = manager.reject_tag(profile.profile_urn, "unwanted-tag", actor="user")
    assert rejected is not None
    assert rejected.approval_state == TagApprovalState.REJECTED
    assert rejected.is_active is False

    # 5. Delete a Tag
    deleted = manager.delete_tag(profile.profile_urn, "unwanted-tag")
    assert deleted is True


def test_tag_protection_sc02(manager: ApplicationTagWorkflowManager) -> None:
    """Verify SC-02 sovereignty bars autonomous modification of user-app tags."""
    user_prof = ApplicationProfile(
        app_id="com.google.Chrome",
        display_name="Google Chrome",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Google Chrome.app",
        executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="vendor",
    )
    prot = manager.evaluate_tag_protection(user_prof)
    assert prot["is_user_managed_protected"] is True
    assert prot["is_autonomous_mutation_allowed"] is False
    assert prot["sovereignty_verdict"] == "PROTECTED_USER_SOVEREIGNTY"


# ---------------------------------------------------------------------------
# 3. Workflow Operational Context & Summary View Tests (INV-TAG-06)
# ---------------------------------------------------------------------------

def test_workflow_contexts_and_bindings(manager: ApplicationTagWorkflowManager, db_conn: sqlite3.Connection) -> None:
    """Verify creating workflows, binding applications, and querying v_application_workflow_summary."""
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn

    profile = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    engine.save_profile(profile)

    # Add tags
    manager.create_user_tag(profile.profile_urn, profile.app_id, "work")
    manager.create_user_tag(profile.profile_urn, profile.app_id, "coding")
    manager.propose_tag(profile.profile_urn, profile.app_id, "proposed-env")

    # Create Workflow
    wf = manager.create_workflow(
        workflow_name="Full-Stack Dev",
        description="Full stack web and backend development",
        criticality=WorkflowCriticality.MISSION_CRITICAL,
    )
    assert wf.workflow_name == "Full-Stack Dev"
    assert wf.criticality == WorkflowCriticality.MISSION_CRITICAL

    # Bind profile
    binding = manager.bind_application_to_workflow(
        workflow_id=wf.workflow_id,
        profile_urn=profile.profile_urn,
        app_id=profile.app_id,
        role_in_workflow="PRIMARY_IDE",
    )
    assert binding.role_in_workflow == "PRIMARY_IDE"

    # Query bindings
    bindings = manager.get_workflow_bindings(workflow_id=wf.workflow_id)
    assert len(bindings) == 1
    assert bindings[0].profile_urn == profile.profile_urn

    # Query summary view
    summary = manager.get_workflow_summary(profile.profile_urn)
    assert summary is not None
    assert summary["total_tags_count"] == 3
    assert summary["active_tags_count"] == 2
    assert summary["proposed_tags_count"] == 1
    assert summary["total_workflows_count"] == 1
    assert "work" in summary["active_tags"]
    assert "coding" in summary["active_tags"]
    assert summary["scan_proves_safe"] is False


# ---------------------------------------------------------------------------
# 4. Privacy Boundary & AST Safety Tests (SC-01, SC-04)
# ---------------------------------------------------------------------------

def test_privacy_boundary_validation_sc04() -> None:
    """Verify non-surveillance privacy boundary strictly forbids inspecting personal folders/documents."""
    home = Path.home()

    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*Documents"):
        validate_privacy_boundary(str(home / "Documents" / "Taxes.xlsx"))

    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*Desktop"):
        validate_privacy_boundary(str(home / "Desktop" / "Private.docx"))

    with pytest.raises(ValueError, match="Cannot inspect user document format '.pdf'"):
        validate_privacy_boundary("/tmp/confidential.pdf")

    assert validate_privacy_boundary("/Applications/Visual Studio Code.app") is True


def test_ast_safety_zero_ambient_shell_sc01() -> None:
    """Verify zero calls to os.system or subprocess(..., shell=True) in Day 102 components."""
    target_files = [
        ROOT_DIR / "src/system_mind/applications/workflow_context.py",
        ROOT_DIR / "src/system_mind/packaging/application_tags.py",
        ROOT_DIR / "tools/detect_application_tags.py",
    ]
    for p_file in target_files:
        assert p_file.is_file(), f"Target file missing: {p_file}"
        tree = ast.parse(p_file.read_text(encoding="utf-8"), filename=str(p_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "system" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                    pytest.fail(f"AST Safety Violation (SC-01): os.system call detected in {p_file.name}:{node.lineno}")
                if node.func.attr in ("run", "Popen", "check_output", "call") and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            pytest.fail(f"AST Safety Violation (SC-01): shell=True detected in {p_file.name}:{node.lineno}")


# ---------------------------------------------------------------------------
# 5. Database Cascade & Migration Rollback Tests (INV-TAG-08)
# ---------------------------------------------------------------------------

def test_foreign_key_cascade_deletion(manager: ApplicationTagWorkflowManager, db_conn: sqlite3.Connection) -> None:
    """Verify deleting an application profile cleanly cascades to tags and workflow bindings."""
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn

    profile = ApplicationProfile(
        app_id="com.cascade.tagtest",
        display_name="Cascade Tag Test",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/CascadeTag.app",
        executable_path="/Applications/CascadeTag.app/Contents/MacOS/CascadeTag",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    engine.save_profile(profile)

    manager.create_user_tag(profile.profile_urn, profile.app_id, "temporary-tag")
    wf = manager.create_workflow("Temporary Workflow")
    manager.bind_application_to_workflow(wf.workflow_id, profile.profile_urn, profile.app_id)

    # Confirm created
    assert len(manager.get_tags_for_profile(profile.profile_urn)) == 1
    assert len(manager.get_workflow_bindings(profile_urn=profile.profile_urn)) == 1

    # Delete profile
    db_conn.execute("DELETE FROM application_profiles WHERE profile_urn = ?", (profile.profile_urn,))
    db_conn.commit()

    # Cascade must remove tags and bindings
    assert len(manager.get_tags_for_profile(profile.profile_urn)) == 0
    assert len(manager.get_workflow_bindings(profile_urn=profile.profile_urn)) == 0


def test_migration_0033_rollback_and_reapply(db_conn: sqlite3.Connection) -> None:
    """Verify clean rollback and re-apply of migration 0033."""
    migration_file = ROOT_DIR / "src/system_mind/database/migrations/0033_application_tags_and_workflow_contexts.sql"
    assert migration_file.is_file()
    sql = migration_file.read_text(encoding="utf-8")

    up_sql = sql.split("-- DOWN")[0]
    down_sql = sql.split("-- DOWN")[1]

    # Rollback
    db_conn.executescript(down_sql)

    cur = db_conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE name IN ('application_user_tags', 'application_workflow_contexts', 'application_workflow_bindings', 'v_application_workflow_summary')"
    )
    assert cur.fetchone()[0] == 0

    # Re-apply
    db_conn.executescript(up_sql)
    cur = db_conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE name IN ('application_user_tags', 'application_workflow_contexts', 'application_workflow_bindings', 'v_application_workflow_summary')"
    )
    assert cur.fetchone()[0] == 4  # 3 tables + 1 view


# ---------------------------------------------------------------------------
# 6. Packaging Validator & CLI Tool Tests
# ---------------------------------------------------------------------------

def test_packaging_validator_audit() -> None:
    """Verify that ApplicationTagValidator passes all packaging checks."""
    result = ApplicationTagValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert result.module_present is True
    assert result.migration_present is True
    assert result.design_note_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.scan_proves_safe is False
    assert len(result.issues) == 0


def test_cli_audit_and_mock_commands() -> None:
    """Verify running detect_application_tags.py --audit and --mock succeeds."""
    proc = subprocess.run(
        [sys.executable, str(ROOT_DIR / "tools/detect_application_tags.py"), "--audit", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["valid"] is True
    assert data["scan_proves_safe"] is False

    proc_mock = subprocess.run(
        [sys.executable, str(ROOT_DIR / "tools/detect_application_tags.py"), "--mock", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_mock.returncode == 0
    mock_data = json.loads(proc_mock.stdout)
    assert "workflows" in mock_data
    assert "tags" in mock_data
    assert "bindings" in mock_data
