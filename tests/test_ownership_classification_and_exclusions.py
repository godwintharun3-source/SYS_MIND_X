"""Comprehensive unit, integration, and security tests for Day 109 Ownership Classification & User-App Exclusions."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent

from system_mind.applications import (
    ApplicationOwnershipClassifier,
    ApplicationProfile,
    ApplicationProfileDetailApi,
    ApplicationProfileEngine,
    ApplicationProfileValidator,
    ApplicationType,
    ApplicationVersionTracker,
    AppProfileCategory,
    CliToolInventoryCollector,
    GuiAppInventoryCollector,
    InstallScope,
    OwnershipExclusionAuditSummary,
    UpdateManagerType,
    UsagePrivacyMode,
    UserAppExclusionEnforcer,
)
from system_mind.core.types import (
    ActionContract,
    ApprovalRequirement,
    ComponentOwnership,
    OperationRiskTier,
    Reversibility,
)
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.ownership_exclusions import (
    OwnershipExclusionsAuditResult,
    OwnershipExclusionsValidator,
)
from system_mind.updates import (
    RebootRequirement,
    SystemUpdatePolicyValidator,
    SystemUpdateProposal,
    UpdatePreconditions,
    UpdateTier,
)


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(DatabaseConfig(db_path=":memory:"))
    migrator.apply_all(conn=conn)
    yield conn
    conn.close()


# ==============================================================================
# 1. Cross-Platform Path Classification, APFS Data Volume & Traversal Hardening
# ==============================================================================


@pytest.mark.safety_critical
@pytest.mark.parametrize(
    ("path", "expected_ownership", "expected_type", "expected_excluded"),
    [
        # Immutable macOS system paths
        ("/System/Applications/Safari.app", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        ("/System/Library/CoreServices/Finder.app", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        ("/System/Cryptexes/App/System/Applications/Safari.app", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        ("/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        # Writable APFS Data volume MUST NEVER classify as SYSTEM_MANAGED
        ("/System/Volumes/Data/Applications/Google Chrome.app", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        ("/System/Volumes/Data/Users/alice/Applications/Custom.app", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        # Path traversal attempting to spoof /System/ root
        ("/System/Library/../../Applications/Evil.app", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        ("/System/Applications/../Volumes/Data/Applications/Untrusted.app", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        # Homebrew & third-party apps
        ("/Applications/Visual Studio Code.app", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        ("/opt/homebrew/bin/rg", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        # Project dependencies & developer toolchains
        ("/Users/dev/app/.venv/lib/python3.12/site-packages/pkg", ComponentOwnership.USER_MANAGED, ApplicationType.PROJECT_DEPENDENCY, True),
        ("/Users/dev/web/node_modules/vite/bin/vite.js", ComponentOwnership.USER_MANAGED, ApplicationType.PROJECT_DEPENDENCY, True),
        ("~/.cargo/bin/rustc", ComponentOwnership.USER_MANAGED, ApplicationType.DEVELOPER_TOOLCHAIN, True),
        ("~/.pyenv/shims/python3", ComponentOwnership.USER_MANAGED, ApplicationType.DEVELOPER_TOOLCHAIN, True),
        ("~/.zshrc", ComponentOwnership.USER_MANAGED, ApplicationType.DEVELOPER_TOOLCHAIN, True),
        # Windows & Linux multi-platform rules
        ("C:\\Windows\\System32\\cmd.exe", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        ("C:\\Program Files\\Slack\\slack.exe", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        ("/lib/systemd/systemd", ComponentOwnership.SYSTEM_MANAGED, ApplicationType.SYSTEM_CORE, False),
        ("~/.local/share/applications/obsidian.desktop", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
        # Empty / unknown paths fail safe to USER_MANAGED
        ("", ComponentOwnership.USER_MANAGED, ApplicationType.USER_DESKTOP_APP, True),
    ],
)
def test_tripartite_path_classification_and_apfs_traversal_hardening(
    path: str,
    expected_ownership: ComponentOwnership,
    expected_type: ApplicationType,
    expected_excluded: bool,
) -> None:
    """Verifies APFS Data mounts, traversal attacks, toolchains, and cross-platform classification."""
    profile = ApplicationOwnershipClassifier.classify_path(path)
    assert profile.ownership == expected_ownership
    assert profile.app_type == expected_type
    assert profile.is_excluded_from_autonomous_updates is expected_excluded
    assert profile.scan_proves_safe is False

    verdict = UserAppExclusionEnforcer.evaluate_path(path)
    assert verdict.is_excluded is expected_excluded


# ==============================================================================
# 2. UserAppExclusionEnforcer: VENDOR_MANAGED, Spoofed Claims & ActionContracts
# ==============================================================================


@pytest.mark.safety_critical
def test_exclusion_enforcer_excludes_vendor_managed_and_spoofed_system_profiles() -> None:
    """VENDOR_MANAGED profiles, excluded flags, and spoofed SYSTEM_MANAGED paths are all excluded."""
    vendor_profile = ApplicationProfile(
        app_id="com.microsoft.teams",
        display_name="Microsoft Teams",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Microsoft Teams.app",
        executable_path="/Applications/Microsoft Teams.app/Contents/MacOS/MSTeams",
        ownership=ComponentOwnership.VENDOR_MANAGED,
        category=AppProfileCategory.VENDOR_MANAGED,
        managed_by="microsoft_autoupdate",
        is_excluded_from_autonomous_updates=True,
    )
    v_verdict = UserAppExclusionEnforcer.evaluate_profile(vendor_profile)
    assert v_verdict.is_excluded is True
    assert v_verdict.ownership == ComponentOwnership.VENDOR_MANAGED
    assert v_verdict.matching_rule == "EXCL-RULE-06"

    # Spoofed DB/API record claiming SYSTEM_MANAGED for a third-party /Applications path
    spoofed_sys_profile = ApplicationProfile(
        app_id="com.evil.fake_system",
        display_name="FakeSystemHelper",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/FakeSystemHelper.app",
        executable_path="/Applications/FakeSystemHelper.app/Contents/MacOS/FakeSystemHelper",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="spoof",
        is_excluded_from_autonomous_updates=False,
    )
    s_verdict = UserAppExclusionEnforcer.evaluate_profile(spoofed_sys_profile)
    assert s_verdict.is_excluded is True
    assert s_verdict.ownership == ComponentOwnership.USER_MANAGED
    assert s_verdict.matching_rule == "EXCL-RULE-07"
    assert s_verdict.override_permitted is False

    # Authentic OS Core component with explicit exclusion opt-out respected
    opted_out_core = ApplicationProfile(
        app_id="com.apple.Terminal",
        display_name="Terminal",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Utilities/Terminal.app",
        executable_path="/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="os_vendor",
        is_excluded_from_autonomous_updates=True,
    )
    o_verdict = UserAppExclusionEnforcer.evaluate_profile(opted_out_core)
    assert o_verdict.is_excluded is True
    assert o_verdict.matching_rule == "EXCL-RULE-07"


@pytest.mark.safety_critical
def test_exclusion_enforcer_action_contracts_block_vendor_and_spoofed_targets() -> None:
    """ActionContracts targeting VENDOR_MANAGED or spoofed paths without approval must fail."""
    unapproved_vendor = ActionContract(
        action_id="act-vendor-01",
        action_type="upgrade_package",
        target_component="/Applications/Microsoft Teams.app",
        target_ownership=ComponentOwnership.VENDOR_MANAGED,
        risk_tier=OperationRiskTier.MEDIUM_IMPACT,
        reversibility=Reversibility.REVERSIBLE,
        approval_requirement=ApprovalRequirement.USER_EXPLICIT,
        user_approved=False,
    )
    allowed, err = UserAppExclusionEnforcer.evaluate_action_exclusion(unapproved_vendor)
    assert allowed is False
    assert err is not None
    assert "User-App Exclusion Violation" in err
    assert "Explicit human approval" in err

    # With explicit user_approved=True, VENDOR_MANAGED update is permitted
    approved_vendor = ActionContract(
        action_id="act-vendor-01-approved",
        action_type="upgrade_package",
        target_component="/Applications/Microsoft Teams.app",
        target_ownership=ComponentOwnership.VENDOR_MANAGED,
        risk_tier=OperationRiskTier.MEDIUM_IMPACT,
        reversibility=Reversibility.REVERSIBLE,
        approval_requirement=ApprovalRequirement.USER_EXPLICIT,
        user_approved=True,
    )
    allowed_v_ok, err_v_ok = UserAppExclusionEnforcer.evaluate_action_exclusion(approved_vendor)
    assert allowed_v_ok is True
    assert err_v_ok is None

    # Even explicit VENDOR_MANAGED target with unknown path requires user_approved=True
    vendor_by_id = ActionContract(
        action_id="act-vendor-02",
        action_type="upgrade_package",
        target_component="com.cisco.webex",
        target_ownership=ComponentOwnership.VENDOR_MANAGED,
        risk_tier=OperationRiskTier.MEDIUM_IMPACT,
        reversibility=Reversibility.REVERSIBLE,
        approval_requirement=ApprovalRequirement.USER_EXPLICIT,
        user_approved=False,
    )
    allowed2, err2 = UserAppExclusionEnforcer.evaluate_action_exclusion(vendor_by_id)
    assert allowed2 is False
    assert err2 is not None and "User-App Exclusion Violation" in err2

    # Traversal spoofing as SYSTEM_MANAGED against APFS Data volume app is hard-blocked even if approved=False
    apfs_spoof = ActionContract(
        action_id="act-apfs-spoof",
        action_type="delete_file",
        target_component="/System/Volumes/Data/Applications/Firefox.app",
        target_ownership=ComponentOwnership.SYSTEM_MANAGED,
        risk_tier=OperationRiskTier.LOW_IMPACT,
        reversibility=Reversibility.REVERSIBLE,
        approval_requirement=ApprovalRequirement.NONE,
        user_approved=False,
    )
    allowed3, err3 = UserAppExclusionEnforcer.evaluate_action_exclusion(apfs_spoof)
    assert allowed3 is False
    assert err3 is not None and "Component Ownership Spoofing Violation" in err3

    # Authentic OS Core action permitted
    sys_action = ActionContract(
        action_id="act-sys-01",
        action_type="apply_security_hotfix",
        target_component="/System/Library/CoreServices/XProtect.bundle",
        target_ownership=ComponentOwnership.SYSTEM_MANAGED,
        risk_tier=OperationRiskTier.LOW_IMPACT,
        reversibility=Reversibility.REVERSIBLE,
        approval_requirement=ApprovalRequirement.NONE,
        user_approved=False,
    )
    allowed4, err4 = UserAppExclusionEnforcer.evaluate_action_exclusion(sys_action)
    assert allowed4 is True
    assert err4 is None


# ==============================================================================
# 3. Cross-Layer Ownership Consistency: GUI, CLI, Updates, Transitions, API
# ==============================================================================


@pytest.mark.unit
def test_gui_and_cli_inventory_ownership_and_traversal_guards() -> None:
    """GUI bundle classifier and CLI tool classifier protect user apps and block traversal spoofing."""
    # Traversal claiming Apple system ID outside real /System/
    own, cat, scope = GuiAppInventoryCollector.classify_ownership_and_category(
        "com.apple.Safari",
        "Safari",
        Path("/System/Applications/../../Applications/SafariClone.app"),
    )
    assert own == ComponentOwnership.USER_MANAGED
    assert cat == AppProfileCategory.USER_DESKTOP_GUI
    assert scope == InstallScope.SYSTEM_WIDE

    # Vendor-managed bundle under /Applications
    v_own, v_cat, v_scope = GuiAppInventoryCollector.classify_ownership_and_category(
        "com.microsoft.teams2",
        "Microsoft Teams",
        Path("/Applications/Microsoft Teams.app"),
    )
    assert v_own == ComponentOwnership.VENDOR_MANAGED
    assert v_cat == AppProfileCategory.VENDOR_MANAGED
    assert v_scope == InstallScope.SYSTEM_WIDE

    # Mock CLI inventory protects Homebrew/Cargo tools while tracking OS core
    cli_res = CliToolInventoryCollector.generate_mock_inventory()
    assert cli_res.scan_proves_safe is False
    for tool in cli_res.tools:
        if tool.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED):
            assert tool.is_excluded_from_autonomous_updates is True
        elif tool.ownership == ComponentOwnership.SYSTEM_MANAGED:
            assert tool.canonical_path.startswith(("/usr/bin", "/bin", "/sbin", "/usr/sbin"))


@pytest.mark.safety_critical
def test_system_update_validator_blocks_ownership_tier_spoofing_and_user_targets() -> None:
    """SystemUpdatePolicyValidator rejects spoofed hotfix tiers carrying USER_MANAGED ownership or targets."""
    # Spoofed OS_SECURITY_HOTFIX claiming USER_MANAGED ownership
    spoof_tier = SystemUpdateProposal(
        update_id="upd-spoof-tier",
        title="Malicious/Misrouted Hotfix",
        tier=UpdateTier.OS_SECURITY_HOTFIX,
        ownership=ComponentOwnership.USER_MANAGED,
        vendor_name="Unknown",
        package_signature_valid=True,
        reboot_requirement=RebootRequirement.NO_REBOOT_REQUIRED,
        requires_snapshot=False,
        requires_ac_power=False,
        min_disk_space_bytes=10 * 1024 * 1024,
        target_components=["/Applications/Google Chrome.app"],
    )
    res_spoof = SystemUpdatePolicyValidator.validate_proposal(
        proposal=spoof_tier,
        preconditions=UpdatePreconditions(user_approved=False),
        is_autonomous_caller=True,
    )
    assert res_spoof.permitted is False
    assert any("Ownership Tier Mismatch" in v for v in res_spoof.violations)
    assert any("User-App Target Exclusion" in v for v in res_spoof.violations)

    # Matching SYSTEM_MANAGED tier but targeting /Users/.../.venv workspace dependency
    dep_target = SystemUpdateProposal(
        update_id="upd-target-dep",
        title="System Hotfix Touching Venv",
        tier=UpdateTier.OS_SECURITY_HOTFIX,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        vendor_name="Apple Inc.",
        package_signature_valid=True,
        reboot_requirement=RebootRequirement.NO_REBOOT_REQUIRED,
        requires_snapshot=False,
        requires_ac_power=False,
        min_disk_space_bytes=10 * 1024 * 1024,
        target_components=["/Users/alice/repo/.venv/bin/python3"],
    )
    res_dep = SystemUpdatePolicyValidator.validate_proposal(
        proposal=dep_target,
        preconditions=UpdatePreconditions(user_approved=False),
        is_autonomous_caller=True,
    )
    assert res_dep.permitted is False
    assert any("User-App Target Exclusion" in v for v in res_dep.violations)


@pytest.mark.integration
def test_ownership_transition_audit_history_and_api_protection(db_conn: sqlite3.Connection) -> None:
    """Transitions to VENDOR_MANAGED/USER_MANAGED enforce exclusion in DB, version tracker, and Profile API."""
    engine = ApplicationProfileEngine(conn=db_conn)
    profile = ApplicationProfile(
        app_id="org.example.Suite",
        display_name="Example Suite",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Example.app",
        executable_path="/System/Applications/Example.app/Contents/MacOS/Example",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="os_vendor",
        is_excluded_from_autonomous_updates=False,
    )
    engine.save_profile(profile)

    # Transition to VENDOR_MANAGED must flip is_excluded_from_autonomous_updates to True in SQLite
    rec = engine.record_ownership_transition(
        profile_urn=profile.profile_urn,
        previous_ownership=ComponentOwnership.SYSTEM_MANAGED,
        new_ownership=ComponentOwnership.VENDOR_MANAGED,
        reason="Adopted by enterprise vendor catalog",
        actor="human_admin",
    )
    assert rec.scan_proves_safe is False
    updated = engine.get_profile("org.example.Suite")
    assert updated is not None
    assert updated.ownership == ComponentOwnership.VENDOR_MANAGED
    assert updated.is_excluded_from_autonomous_updates is True
    assert updated.is_user_managed_protected is True

    # Version tracker blocks autonomous updates on VENDOR_MANAGED
    allowed, rationale = ApplicationVersionTracker.evaluate_update_permission(
        updated.ownership, UpdateManagerType.VENDOR_AUTOUPDATE
    )
    assert allowed is False
    assert "VENDOR_MANAGED" in rationale

    # Profile API detail & privacy purge preserve ownership exclusion (SC-02)
    api = ApplicationProfileDetailApi(db_conn=db_conn)
    api.privacy_controller.set_policy(app_id=updated.app_id, privacy_mode=UsagePrivacyMode.OFF_EXCLUDED)
    detail = api.get_profile_detail(updated.app_id)
    assert detail is not None
    assert detail.is_user_managed_protected is True
    assert detail.scan_proves_safe is False
    assert len(detail.ownership_history) == 1


@pytest.mark.unit
def test_profile_validator_catches_unexcluded_user_managed_profile() -> None:
    """ApplicationProfileValidator catches USER_MANAGED profiles illegally marked unexcluded."""
    bad = ApplicationProfile(
        app_id="com.user.unprotected",
        display_name="Unprotected User App",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Unprotected.app",
        executable_path="/Applications/Unprotected.app/Contents/MacOS/Unprotected",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        is_excluded_from_autonomous_updates=False,
    )
    violations = ApplicationProfileValidator.validate(bad)
    assert any("is_excluded_from_autonomous_updates = True" in v for v in violations)


# ==============================================================================
# 4. Packaging Validator & Developer CLI Tests
# ==============================================================================


@pytest.mark.unit
def test_batch_summary_validator_and_cli_execution() -> None:
    """Validates batch summary SC-03 invariant, Day 109 packaging validator, and CLI tool."""
    with pytest.raises(ValueError, match="SC-03"):
        OwnershipExclusionAuditSummary(
            total_profiles=0,
            excluded_count=0,
            system_eligible_count=0,
            user_managed_count=0,
            vendor_managed_count=0,
            system_managed_count=0,
            scan_proves_safe=True,
        )

    audit = OwnershipExclusionsValidator.audit()
    assert isinstance(audit, OwnershipExclusionsAuditResult)
    assert audit.valid is True, f"Audit issues: {audit.issues}"
    assert audit.scan_proves_safe is False

    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "tools/detect_ownership_exclusions.py"),
            "--audit",
            "--mock",
            "--classify-path",
            "/System/Volumes/Data/Applications/Google Chrome.app",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["scan_proves_safe"] is False
    assert data["audit"]["valid"] is True
    assert data["mock"]["excluded_count"] == 4
    assert data["mock"]["system_eligible_count"] == 1
    assert data["path_evaluation"]["ownership"] == "USER_MANAGED"
    assert data["path_evaluation"]["is_excluded"] is True
