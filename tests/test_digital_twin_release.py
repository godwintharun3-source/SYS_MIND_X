"""Tests for Milestone 5: Persistent macOS Digital-Twin Release & Architecture Freeze."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import pytest

from system_mind.packaging.digital_twin_release import (
    DigitalTwinReleaseAuditResult,
    DigitalTwinReleaseValidator,
)
from system_mind.twin.coordinator import (
    DigitalTwinCoordinatorConfig,
    DigitalTwinMilestoneCoordinator,
    DigitalTwinMilestoneReport,
    DigitalTwinStatusSummary,
)
from system_mind.twin.snapshots import DigitalTwinSnapshot

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestDigitalTwinReleasePackagingValidator:
    """Tests the Milestone 5 packaging validator."""

    def test_packaging_validator_audit_passes(self) -> None:
        """Verifies that the repository passes full Milestone 5 packaging audit."""
        result = DigitalTwinReleaseValidator.audit(root_dir=ROOT_DIR)
        assert result.valid is True
        assert len(result.issues) == 0
        assert result.twin_modules_count == 27
        assert result.migrations_count == 24
        assert result.packaging_validators_count == 25
        assert result.charter_invariants_valid is True
        assert result.release_report_present is True
        assert result.cli_present is True

    def test_packaging_validator_detects_missing_module(self) -> None:
        """Verifies that audit catches missing twin modules."""
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            twin_dir = temp_root / "src" / "system_mind" / "twin"
            twin_dir.mkdir(parents=True)
            # Create dummy modules except one
            for mod in DigitalTwinReleaseValidator.REQUIRED_TWIN_MODULES[:-1]:
                (twin_dir / mod).write_text("# dummy", encoding="utf-8")

            result = DigitalTwinReleaseValidator.audit(root_dir=temp_root)
            assert result.valid is False
            assert any("Missing required twin module" in issue for issue in result.issues)

    def test_packaging_validator_detects_sc01_shell_violation(self) -> None:
        """Verifies that AST analysis catches banned shell=True invocations."""
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            twin_dir = temp_root / "src" / "system_mind" / "twin"
            twin_dir.mkdir(parents=True)
            for mod in DigitalTwinReleaseValidator.REQUIRED_TWIN_MODULES:
                if mod == "coordinator.py":
                    # Introduce banned shell=True
                    (twin_dir / mod).write_text(
                        "import subprocess\nsubprocess.run('ls', shell=True)\n",
                        encoding="utf-8",
                    )
                else:
                    (twin_dir / mod).write_text("# clean", encoding="utf-8")

            result = DigitalTwinReleaseValidator.audit(root_dir=temp_root)
            assert result.valid is False
            assert any("SC-01 violation: shell=True" in issue for issue in result.issues)


class TestDigitalTwinMilestoneCoordinator:
    """Tests the unified digital twin coordinator."""

    def test_coordinator_initialization_in_memory(self) -> None:
        """Verifies coordinator initializes in-memory with migrations applied."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            status = coordinator.get_status()
            assert status.integrity_check_passed is True
            assert status.entities_count == 0
            assert status.events_count == 0
            assert coordinator.device_id is not None
            assert len(coordinator.device_id) > 0

    def test_coordinator_create_snapshot(self) -> None:
        """Verifies point-in-time snapshot creation."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            snap = coordinator.create_snapshot(trigger_reason="unit_test")
            assert isinstance(snap, DigitalTwinSnapshot)
            assert snap.device_id == coordinator.device_id
            assert snap.trigger_reason == "unit_test"
            assert snap.entity_count == 0
            assert snap.relationship_count == 0
            assert snap.scan_proves_safe is False
            assert len(snap.state_digest) == 64

    def test_coordinator_consistency_check(self) -> None:
        """Verifies 6-facet consistency verification execution."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            report = coordinator.run_consistency_check(persist=False)
            assert report.overall_healthy is True
            assert report.total_checks == 6
            assert report.passed_checks == 6
            assert report.failed_checks == 0
            assert report.critical_issues_count == 0
            assert report.scan_proves_safe is False

    def test_coordinator_maintenance_dry_run_and_active(self) -> None:
        """Verifies retention pruning and maintenance execution."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            # Dry-run
            dry_res = coordinator.run_maintenance(dry_run=True)
            assert dry_res["dry_run"] is True
            assert dry_res["compaction"]["status"] == "skipped_dry_run"
            assert dry_res["retention"]["dry_run"] is True

            # Active run
            active_res = coordinator.run_maintenance(dry_run=False)
            assert active_res["dry_run"] is False
            assert active_res["retention"]["dry_run"] is False

    def test_coordinator_query_timeline(self) -> None:
        """Verifies timeline event querying."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            events = coordinator.query_timeline(limit=10)
            assert isinstance(events, list)
            assert len(events) == 0

    def test_coordinator_query_current_state(self) -> None:
        """Verifies querying relational state views for current host state."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            state = coordinator.query_current_state()
            assert "device_id" in state
            assert state["device_id"] == coordinator.device_id
            assert "application_process_trees_count" in state

    def test_coordinator_generate_milestone_report(self) -> None:
        """Verifies authoritative Milestone 5 release report generation."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            report = coordinator.generate_milestone_report()
            assert isinstance(report, DigitalTwinMilestoneReport)
            assert report.milestone == "Milestone 5: Temporal Digital Twin and Event History"
            assert report.milestone_version == "1.0.0"
            assert report.total_migrations_applied == 24
            assert report.consistency_status == "HEALTHY"
            assert report.consistency_issues_count == 0
            assert report.scan_proves_safe is False
            assert report.verification_test_count >= 982
            assert all(report.charter_invariants_verified.values())

    def test_coordinator_format_markdown_report(self) -> None:
        """Verifies Markdown summary formatting of the milestone report."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", auto_migrate=True)
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            report = coordinator.generate_milestone_report()
            md = coordinator.format_markdown_report(report)
            assert "# SYSTEM MIND X — Milestone 5 Release Certification Report" in md
            assert report.report_id in md
            assert "scan_proves_safe = False" in md
            assert "Total Entities" in md
            assert "PASS" in md

    def test_coordinator_charter_invariant_sc03_enforced(self) -> None:
        """Verifies SC-03 invariant enforcement on report and config."""
        config = DigitalTwinCoordinatorConfig(db_path=":memory:", scan_proves_safe=False)
        assert config.scan_proves_safe is False
        with DigitalTwinMilestoneCoordinator(config=config) as coordinator:
            report = coordinator.generate_milestone_report()
            assert report.scan_proves_safe is False


class TestDigitalTwinCLI:
    """Tests the developer CLI tool (tools/run_digital_twin.py)."""

    def test_cli_audit_milestone(self) -> None:
        """Verifies python3 tools/run_digital_twin.py --audit-milestone."""
        cmd = [sys.executable, str(ROOT_DIR / "tools" / "run_digital_twin.py"), "--audit-milestone"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert proc.returncode == 0
        assert "Overall Packaging Status:  PASSED" in proc.stdout
        assert "Database Migrations:       24 / 24" in proc.stdout

    def test_cli_audit_milestone_json(self) -> None:
        """Verifies python3 tools/run_digital_twin.py --audit-milestone --json."""
        cmd = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--audit-milestone",
            "--json",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert proc.returncode == 0
        data = json.loads(proc.stdout)
        assert data["valid"] is True
        assert data["migrations_count"] == 24
        assert data["twin_modules_count"] == 27

    def test_cli_milestone_assessment(self) -> None:
        """Verifies python3 tools/run_digital_twin.py --in-memory."""
        cmd = [sys.executable, str(ROOT_DIR / "tools" / "run_digital_twin.py"), "--in-memory"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert proc.returncode == 0
        assert "Persistent macOS Digital-Twin Milestone 5 Release" in proc.stdout
        assert "Migrations Applied:   24 / 24" in proc.stdout
        assert "Consistency Status:   HEALTHY" in proc.stdout

    def test_cli_milestone_assessment_json(self) -> None:
        """Verifies python3 tools/run_digital_twin.py --in-memory --json."""
        cmd = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--in-memory",
            "--json",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert proc.returncode == 0
        lines = [l for l in proc.stdout.splitlines() if not l.startswith("{") or '"report_id"' in l or '"milestone"' in l]
        # Parse JSON output from end of stdout
        json_start = proc.stdout.find('{\n  "report_id":')
        assert json_start != -1
        data = json.loads(proc.stdout[json_start:])
        assert data["milestone"] == "Milestone 5: Temporal Digital Twin and Event History"
        assert data["total_migrations_applied"] == 24
        assert data["scan_proves_safe"] is False

    def test_cli_snapshot_and_consistency(self) -> None:
        """Verifies snapshot creation and consistency check via CLI."""
        # Snapshot
        cmd_snap = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--in-memory",
            "--snapshot",
        ]
        proc_snap = subprocess.run(cmd_snap, capture_output=True, text=True, check=False)
        assert proc_snap.returncode == 0
        assert "Created Snapshot:" in proc_snap.stdout

        # Consistency check
        cmd_check = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--in-memory",
            "--consistency-check",
            "--json",
        ]
        proc_check = subprocess.run(cmd_check, capture_output=True, text=True, check=False)
        assert proc_check.returncode == 0
        json_start = proc_check.stdout.find('{\n  "report_id":')
        assert json_start != -1
        data = json.loads(proc_check.stdout[json_start:])
        assert data["overall_healthy"] is True
        assert data["total_checks"] == 6

    def test_cli_timeline_and_maintenance(self) -> None:
        """Verifies timeline retrieval and maintenance dry-run via CLI."""
        cmd_timeline = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--in-memory",
            "--timeline",
        ]
        proc_t = subprocess.run(cmd_timeline, capture_output=True, text=True, check=False)
        assert proc_t.returncode == 0
        assert "Retrieved 0 timeline events" in proc_t.stdout

        cmd_maint = [
            sys.executable,
            str(ROOT_DIR / "tools" / "run_digital_twin.py"),
            "--in-memory",
            "--maintenance",
            "--dry-run",
        ]
        proc_m = subprocess.run(cmd_maint, capture_output=True, text=True, check=False)
        assert proc_m.returncode == 0
        json_start = proc_m.stdout.find('{\n  "retention":')
        assert json_start != -1
        data = json.loads(proc_m.stdout[json_start:])
        assert data["dry_run"] is True
