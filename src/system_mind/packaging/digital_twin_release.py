"""Packaging validator for Milestone 5: Persistent macOS Digital-Twin Release."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class DigitalTwinReleaseAuditResult:
    """Outcome of auditing Milestone 5 persistent digital twin release components."""

    valid: bool
    issues: tuple[str, ...]
    twin_modules_count: int
    migrations_count: int
    packaging_validators_count: int
    charter_invariants_valid: bool
    release_report_present: bool
    cli_present: bool


class DigitalTwinReleaseValidator:
    """Audits the completeness, safety, and packaging of Milestone 5 release."""

    REQUIRED_TWIN_MODULES = [
        "identity.py",
        "persistence.py",
        "models.py",
        "graph.py",
        "observation_records.py",
        "event_store.py",
        "ingestion.py",
        "validity.py",
        "temporal.py",
        "snapshots.py",
        "change_detector.py",
        "reconciliation.py",
        "app_lifecycle.py",
        "process_lifecycle.py",
        "file_lifecycle.py",
        "provenance.py",
        "confidence.py",
        "hardware_os_queries.py",
        "app_process_queries.py",
        "file_app_queries.py",
        "timeline.py",
        "retention.py",
        "ordering.py",
        "missing_events.py",
        "benchmarks.py",
        "consistency.py",
        "coordinator.py",
    ]

    REQUIRED_MIGRATIONS = [
        "0001_initial_schema.sql",
        "0002_add_component_ownership_indices.sql",
        "0003_hardware_os_application_entities.sql",
        "0004_graph_nodes_and_edges.sql",
        "0005_system_observation_records.sql",
        "0006_system_events_storage.sql",
        "0007_temporal_validity_and_stale_markers.sql",
        "0008_digital_twin_state_snapshots.sql",
        "0009_observation_deltas.sql",
        "0010_collector_gaps_and_reconciliation.sql",
        "0011_application_lifecycle_events.sql",
        "0012_process_lifecycle_events.sql",
        "0013_file_lifecycle_events.sql",
        "0014_fact_provenance_metadata.sql",
        "0015_observation_confidence_scoring.sql",
        "0016_hardware_os_state_views_and_indices.sql",
        "0017_application_process_relationship_views_and_indices.sql",
        "0018_file_application_relationship_views_and_indices.sql",
        "0019_historical_timeline_views_and_indices.sql",
        "0020_retention_compaction_backup_policies.sql",
        "0021_out_of_order_and_duplicate_events.sql",
        "0022_missing_events_and_reconciliation.sql",
        "0023_performance_indices_and_query_optimization.sql",
        "0024_digital_twin_consistency_reports.sql",
    ]

    REQUIRED_PACKAGING_VALIDATORS = [
        "twin_identity.py",
        "database_entities.py",
        "graph_persistence.py",
        "system_observations.py",
        "system_events.py",
        "entity_ingestion.py",
        "temporal_validity.py",
        "digital_twin_snapshots.py",
        "observation_deltas.py",
        "reconciliation.py",
        "app_lifecycle.py",
        "process_lifecycle.py",
        "file_lifecycle.py",
        "provenance_metadata.py",
        "observation_scoring.py",
        "hardware_os_queries.py",
        "app_process_queries.py",
        "file_app_queries.py",
        "timeline.py",
        "retention.py",
        "event_ordering.py",
        "missing_events.py",
        "twin_benchmarks.py",
        "twin_consistency.py",
        "digital_twin_release.py",
    ]

    REQUIRED_DOCS = [
        Path("docs/design/DAY_090_PERSISTENT_MACOS_DIGITAL_TWIN_RELEASE_MILESTONE.md"),
        Path("docs/records/MACOS_DIGITAL_TWIN_MILESTONE_5_REPORT.md"),
    ]

    REQUIRED_TOOLS = [
        Path("tools/benchmark_twin_performance.py"),
        Path("tools/generate_twin_consistency_report.py"),
        Path("tools/run_digital_twin.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> DigitalTwinReleaseAuditResult:
        """Audits repository completeness, AST safety, and packaging for Milestone 5."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        twin_dir = base / "src" / "system_mind" / "twin"
        migrations_dir = base / "src" / "system_mind" / "database" / "migrations"
        packaging_dir = base / "src" / "system_mind" / "packaging"

        # 1. Audit twin domain modules
        found_twin_modules = 0
        for mod_name in cls.REQUIRED_TWIN_MODULES:
            path = twin_dir / mod_name
            if not path.is_file():
                issues.append(f"Missing required twin module: {mod_name}")
            else:
                found_twin_modules += 1
                try:
                    tree = ast.parse(path.read_text(encoding="utf-8"))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if (
                                isinstance(node.func, ast.Attribute)
                                and isinstance(node.func.value, ast.Name)
                                and node.func.value.id == "os"
                                and node.func.attr == "system"
                            ):
                                issues.append(f"SC-01 violation: os.system in {mod_name}")
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(f"SC-01 violation: shell=True in {mod_name}")
                except Exception as exc:
                    issues.append(f"AST parsing error in {mod_name}: {exc}")

        # 2. Audit database migrations (0001 - 0024)
        found_migrations = 0
        for mig_name in cls.REQUIRED_MIGRATIONS:
            path = migrations_dir / mig_name
            if not path.is_file():
                issues.append(f"Missing required migration: {mig_name}")
            else:
                found_migrations += 1
                content = path.read_text(encoding="utf-8")
                if "-- UP" not in content or "-- DOWN" not in content:
                    issues.append(f"Migration {mig_name} missing reversible -- UP or -- DOWN script")

        # 3. Audit packaging validators
        found_packaging = 0
        for pkg_name in cls.REQUIRED_PACKAGING_VALIDATORS:
            path = packaging_dir / pkg_name
            if not path.is_file():
                issues.append(f"Missing packaging validator: {pkg_name}")
            else:
                found_packaging += 1

        # 4. Audit docs
        release_report_present = True
        for doc in cls.REQUIRED_DOCS:
            path = base / doc
            if not path.is_file():
                issues.append(f"Missing required documentation: {doc}")
                release_report_present = False

        # 5. Audit CLI tools
        cli_present = True
        for tool in cls.REQUIRED_TOOLS:
            path = base / tool
            if not path.is_file():
                issues.append(f"Missing required CLI tool: {tool}")
                cli_present = False

        # 6. Verify Charter Invariant SC-03 (scan_proves_safe = False)
        charter_valid = True
        coordinator_path = twin_dir / "coordinator.py"
        if coordinator_path.is_file():
            text = coordinator_path.read_text(encoding="utf-8")
            if "scan_proves_safe: bool = False" not in text:
                issues.append("SC-03 violation: DigitalTwinMilestoneCoordinator missing scan_proves_safe = False")
                charter_valid = False

        is_valid = len(issues) == 0

        return DigitalTwinReleaseAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            twin_modules_count=found_twin_modules,
            migrations_count=found_migrations,
            packaging_validators_count=found_packaging,
            charter_invariants_valid=charter_valid,
            release_report_present=release_report_present,
            cli_present=cli_present,
        )
