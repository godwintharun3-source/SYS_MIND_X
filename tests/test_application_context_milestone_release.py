"""Comprehensive tests for Day 110 Milestone 6: Application Context Intelligence Release."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent

from system_mind.applications.milestone_release import (
    ApplicationContextCoordinatorConfig,
    ApplicationContextMilestoneCoordinator,
    ApplicationContextMilestoneReport,
    ApplicationContextStatusSummary,
)
from system_mind.applications.usage_privacy import UsagePrivacyMode
from system_mind.packaging.application_context_release import (
    ApplicationContextReleaseAuditResult,
    ApplicationContextReleaseValidator,
)


@pytest.mark.unit
def test_coordinator_charter_sc03_invariants() -> None:
    """Release coordinator config and models must strictly reject scan_proves_safe=True."""
    with pytest.raises(ValueError, match="SC-03"):
        ApplicationContextCoordinatorConfig(scan_proves_safe=True)

    with pytest.raises(ValueError, match="SC-03"):
        ApplicationContextStatusSummary(
            device_id="default",
            profiles_count=0,
            system_managed_count=0,
            vendor_managed_count=0,
            user_managed_count=0,
            excluded_profiles_count=0,
            cli_tools_count=0,
            version_history_count=0,
            directory_mappings_count=0,
            process_associations_count=0,
            dependencies_count=0,
            resource_baselines_count=0,
            permissions_count=0,
            purpose_classifications_count=0,
            user_tags_count=0,
            workflow_contexts_count=0,
            behaviour_baselines_count=0,
            behaviour_deviations_count=0,
            privacy_policies_count=0,
            privacy_redaction_events_count=0,
            database_size_bytes=0,
            wal_enabled=False,
            integrity_check_passed=True,
            scan_proves_safe=True,
        )


@pytest.mark.integration
def test_milestone_coordinator_lifecycle_seeding_and_report() -> None:
    """Coordinator applies migrations 0001-0037, seeds mock tripartite dataset, and certifies M6."""
    cfg = ApplicationContextCoordinatorConfig(db_path=":memory:", device_id="m6-test-dev", auto_migrate=True)
    with ApplicationContextMilestoneCoordinator(cfg) as coord:
        seeded = coord.seed_mock_tripartite_dataset()
        assert len(seeded) == 3

        status = coord.get_status()
        assert status.profiles_count == 3
        assert status.system_managed_count == 1
        assert status.vendor_managed_count == 1
        assert status.user_managed_count == 1
        assert status.excluded_profiles_count == 2
        assert status.version_history_count == 3
        assert status.integrity_check_passed is True
        assert status.scan_proves_safe is False

        # Privacy purge on user-managed VSCode leaves profile & SC-02 exclusion untouched
        coord.profile_api.privacy_controller.set_policy(
            app_id="com.microsoft.VSCode",
            privacy_mode=UsagePrivacyMode.STRICT_MINIMAL,
        )
        purge_res = coord.profile_api.privacy_controller.purge_app_usage_metadata("com.microsoft.VSCode")
        assert purge_res.structural_profile_preserved is True
        assert purge_res.ownership_protection_preserved is True

        report = coord.generate_milestone_report()
        assert isinstance(report, ApplicationContextMilestoneReport)
        assert report.scan_proves_safe is False
        assert report.milestone6_migrations_applied == 13
        assert report.total_migrations_applied >= 37
        assert all(report.charter_invariants_verified.values())
        assert report.exclusion_audit["excluded_count"] == 2
        assert report.exclusion_audit["system_eligible_count"] == 1

        md = coord.format_markdown_report(report)
        assert "Milestone 6 Certification Snapshot" in md
        assert "`13 / 13`" in md


@pytest.mark.unit
def test_milestone_6_packaging_validator_audit() -> None:
    """Validates all 21 M6 modules, 13 reversible migrations, 20 validators, 20 notes, 20 CLIs, and report."""
    audit = ApplicationContextReleaseValidator.audit()
    assert isinstance(audit, ApplicationContextReleaseAuditResult)
    assert audit.valid is True, f"Milestone 6 audit issues: {audit.issues}"
    assert audit.modules_count == 21
    assert audit.migrations_count == 13
    assert audit.packaging_validators_count == 20
    assert audit.design_notes_count == 20
    assert audit.cli_tools_count == 20
    assert audit.ast_safety_valid is True
    assert audit.charter_invariants_valid is True
    assert audit.release_report_present is True
    assert audit.scan_proves_safe is False


@pytest.mark.unit
def test_milestone_6_release_cli_subprocess() -> None:
    """Executes Milestone 6 CLI in both --audit-milestone and --seed-mock modes cleanly."""
    proc_audit = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "tools/run_application_context_milestone.py"),
            "--audit-milestone",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_audit.returncode == 0, proc_audit.stderr
    audit_json = json.loads(proc_audit.stdout)
    assert audit_json["valid"] is True
    assert audit_json["migrations_count"] == 13
    assert audit_json["scan_proves_safe"] is False

    proc_mock = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "tools/run_application_context_milestone.py"),
            "--seed-mock",
            "--in-memory",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_mock.returncode == 0, proc_mock.stderr
    mock_json = json.loads(proc_mock.stdout)
    assert mock_json["milestone6_migrations_applied"] == 13
    assert mock_json["total_migrations_applied"] >= 37
    assert mock_json["status_summary"]["profiles_count"] == 3
    assert mock_json["scan_proves_safe"] is False
