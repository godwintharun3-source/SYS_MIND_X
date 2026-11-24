"""Packaging and safety invariant validator for Day 080 Observation Confidence and Source-Quality Scoring."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ObservationScoringAuditResult:
    """Outcome of auditing Day 080 observation confidence scoring components and invariants."""

    valid: bool
    issues: tuple[str, ...]
    confidence_module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_scoring_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class ObservationScoringValidator:
    """Audits the completeness, safety, and packaging of Day 080 observation confidence scoring."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0015_observation_confidence_scoring.sql"),
        Path("src/system_mind/twin/confidence.py"),
        Path("docs/design/DAY_080_OBSERVATION_CONFIDENCE_AND_SOURCE_QUALITY_SCORING.md"),
        Path("tools/detect_observation_scoring.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ObservationScoringAuditResult:
        """Executes comprehensive packaging audit across observation scoring components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0015_observation_confidence_scoring.sql"
        )
        module_file = base / "src/system_mind/twin/confidence.py"
        design_file = (
            base / "docs/design/DAY_080_OBSERVATION_CONFIDENCE_AND_SOURCE_QUALITY_SCORING.md"
        )
        tool_file = base / "tools/detect_observation_scoring.py"

        migration_present = migration_file.is_file()
        if not migration_present:
            issues.append(f"Missing migration file: {migration_file.relative_to(base)}")

        confidence_module_present = module_file.is_file()
        if not confidence_module_present:
            issues.append(f"Missing confidence module: {module_file.relative_to(base)}")

        design_note_present = design_file.is_file()
        if not design_note_present:
            issues.append(f"Missing design note: {design_file.relative_to(base)}")

        tool_present = tool_file.is_file()
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file.relative_to(base)}")

        # AST Safety Check (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        for target in [module_file, tool_file]:
            if target.is_file():
                try:
                    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if node.func.attr in ("system", "popen", "spawn"):
                                    ast_safety_valid = False
                                    issues.append(
                                        f"Prohibited shell execution AST node '{node.func.attr}' in {target.name}"
                                    )
                except Exception as exc:
                    ast_safety_valid = False
                    issues.append(f"AST parse error in {target.name}: {exc}")

        # Charter Invariant Checks (SC-03: scan_proves_safe check constraint & score bounds)
        charter_invariants_valid = True
        if migration_present:
            sql_text = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe" not in sql_text or "CHECK (scan_proves_safe = 0)" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0015 missing CHECK (scan_proves_safe = 0) constraint.")
            if "CHECK (final_confidence_score >= 0.0 AND final_confidence_score <= 1.0)" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0015 missing bounded final_confidence_score constraint.")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0015 missing reversible -- UP or -- DOWN markers.")

        # Functional Confidence Scoring Test
        functional_scoring_valid = True
        if migration_present and confidence_module_present:
            try:
                from system_mind.twin.confidence import (
                    CollectorQualityRegistry,
                    ConfidenceTier,
                    ObservationConfidenceScorer,
                    ObservationQualityAssessment,
                    ObservationQualityManager,
                    resolve_tier_from_score,
                )

                conn = sqlite3.connect(":memory:")
                up_sql = sql_text.split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)

                mgr = ObservationQualityManager(conn)

                # Test 1: Authoritative kernel observation
                eval_kernel = ObservationConfidenceScorer.evaluate(
                    observation_record_id="rec-cpu-01",
                    entity_urn="urn:systemmind:cpu:dev-01:cpu0",
                    collector_id="macos_cpu_detector",
                    device_id="dev-01",
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                    latency_ms=5.0,
                )
                if eval_kernel.confidence_tier != ConfidenceTier.KERNEL_AUTHORITATIVE:
                    functional_scoring_valid = False
                    issues.append(f"Expected KERNEL_AUTHORITATIVE, got {eval_kernel.confidence_tier}")
                if eval_kernel.final_confidence_score < 0.95:
                    functional_scoring_valid = False
                    issues.append(f"Expected score >= 0.95, got {eval_kernel.final_confidence_score}")

                # Test 2: Degraded observation with latency and partial penalties
                eval_degraded = ObservationConfidenceScorer.evaluate(
                    observation_record_id="rec-cpu-02",
                    entity_urn="urn:systemmind:cpu:dev-01:cpu0",
                    collector_id="macos_cpu_detector",
                    device_id="dev-01",
                    observed_at_iso="2026-11-19T10:00:01Z",
                    observed_at_epoch_ms=1700000001000,
                    latency_ms=4500.0,
                    unavailable_attributes=["thermal_state", "voltage"],
                    collector_gap_seconds=120.0,
                )
                if eval_degraded.final_confidence_score >= eval_kernel.final_confidence_score:
                    functional_scoring_valid = False
                    issues.append("Penalties failed to degrade confidence score.")
                if not eval_degraded.penalties:
                    functional_scoring_valid = False
                    issues.append("Expected penalty factors recorded in assessment.")

                # Test 3: Multi-sensor corroboration bonus
                eval_corroborated = ObservationConfidenceScorer.evaluate(
                    observation_record_id="rec-proc-01",
                    entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
                    collector_id="macos_process_detector",
                    device_id="dev-01",
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                    corroborating_collectors=["macos_endpoint_security", "macos_user_agent"],
                )
                eval_uncorroborated = ObservationConfidenceScorer.evaluate(
                    observation_record_id="rec-proc-02",
                    entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
                    collector_id="macos_process_detector",
                    device_id="dev-01",
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                )
                if eval_corroborated.final_confidence_score <= eval_uncorroborated.final_confidence_score:
                    functional_scoring_valid = False
                    issues.append("Corroboration bonus failed to increase confidence score.")

                # Test 4: Mock adapter hard cap (INV-CONF-02)
                eval_mock = ObservationConfidenceScorer.evaluate(
                    observation_record_id="rec-mock-01",
                    entity_urn="urn:systemmind:host:dev-01",
                    collector_id="mock_platform_adapter",
                    device_id="dev-01",
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                    corroborating_collectors=["macos_cpu_detector"],
                    is_mock=True,
                )
                if eval_mock.confidence_tier != ConfidenceTier.ESTIMATED_MOCK:
                    functional_scoring_valid = False
                    issues.append(f"Mock collector must be ESTIMATED_MOCK, got {eval_mock.confidence_tier}")
                if eval_mock.final_confidence_score > 0.39:
                    functional_scoring_valid = False
                    issues.append(f"Mock collector score must be <= 0.39, got {eval_mock.final_confidence_score}")

                # Test 5: Persistence and retrieval
                mgr.record_assessments_batch([eval_kernel, eval_degraded, eval_corroborated, eval_mock])

                retrieved = mgr.get_assessment_for_observation("rec-cpu-01")
                if not retrieved or retrieved.score_id != eval_kernel.score_id:
                    functional_scoring_valid = False
                    issues.append("Failed to retrieve assessment for observation record ID.")

                entity_scores = mgr.get_assessments_for_entity("urn:systemmind:cpu:dev-01:cpu0")
                if len(entity_scores) != 2:
                    functional_scoring_valid = False
                    issues.append(f"Expected 2 assessments for entity URN, got {len(entity_scores)}")

                kernel_scores = mgr.get_assessments_by_tier(ConfidenceTier.KERNEL_AUTHORITATIVE)
                if len(kernel_scores) != 1:
                    functional_scoring_valid = False
                    issues.append(f"Expected 1 KERNEL_AUTHORITATIVE assessment, got {len(kernel_scores)}")

                mean_c = mgr.get_mean_confidence("dev-01")
                if not (0.0 < mean_c <= 1.0):
                    functional_scoring_valid = False
                    issues.append(f"Invalid mean confidence calculated: {mean_c}")

                # Test 6: Inviolable SC-03 check
                try:
                    ObservationQualityAssessment(
                        score_id="invalid",
                        observation_record_id="invalid",
                        entity_urn="urn:systemmind:host:dev-01",
                        collector_id="collector",
                        device_id="dev-01",
                        base_source_quality=0.9,
                        final_confidence_score=0.9,
                        confidence_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
                        latency_ms=1.0,
                        penalties={},
                        corroborating_sources=[],
                        evaluated_at_iso="2026-11-19T10:00:00Z",
                        evaluated_at_epoch_ms=1700000000000,
                        rationale="invalid",
                        scan_proves_safe=True,  # Prohibited!
                    )
                    functional_scoring_valid = False
                    issues.append("Assessment failed to reject scan_proves_safe=True.")
                except ValueError:
                    pass  # Correctly rejected

                conn.close()
            except Exception as e:
                functional_scoring_valid = False
                issues.append(f"Functional scoring validation error: {e}")

        all_valid = (
            migration_present
            and confidence_module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_scoring_valid
            and len(issues) == 0
        )

        return ObservationScoringAuditResult(
            valid=all_valid,
            issues=tuple(issues),
            confidence_module_present=confidence_module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_scoring_valid=functional_scoring_valid,
            scan_proves_safe=False,
        )
