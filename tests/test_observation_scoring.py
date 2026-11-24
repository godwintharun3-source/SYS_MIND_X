"""Comprehensive unit, integration, and safety invariant tests for Day 080 Observation Confidence Scoring."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.packaging.observation_scoring import ObservationScoringValidator
from system_mind.twin.confidence import (
    CollectorQualityRegistry,
    ConfidenceTier,
    ObservationConfidenceScorer,
    ObservationQualityAssessment,
    ObservationQualityManager,
    SourceQualityProfile,
    resolve_tier_from_score,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT_DIR / "src/system_mind/database/migrations"


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Provides an in-memory SQLite connection with migrations 0001 through 0015 applied."""
    conn = sqlite3.connect(":memory:")
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    yield conn
    conn.close()


def test_migration_0015_up_and_down_lifecycle() -> None:
    """Validates that migration 0015 applies cleanly and rolls down cleanly."""
    mig_path = MIGRATIONS_DIR / "0015_observation_confidence_scoring.sql"
    assert mig_path.is_file(), "Migration 0015 file must exist."
    content = mig_path.read_text(encoding="utf-8")
    parts = content.split("-- DOWN")
    up_sql = parts[0].replace("-- UP", "")
    down_sql = parts[1]

    conn = sqlite3.connect(":memory:")
    # Apply UP
    conn.executescript(up_sql)
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    assert "observation_quality_scores" in tables

    # Verify indexes
    indexes = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()]
    assert "idx_obs_quality_record_id" in indexes
    assert "idx_obs_quality_entity_urn" in indexes
    assert "idx_obs_quality_device_id" in indexes
    assert "idx_obs_quality_tier" in indexes
    assert "idx_obs_quality_score" in indexes
    assert "idx_obs_quality_epoch_ms" in indexes

    # Apply DOWN
    conn.executescript(down_sql)
    tables_after = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    assert "observation_quality_scores" not in tables_after

    indexes_after = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()]
    assert "idx_obs_quality_record_id" not in indexes_after
    conn.close()


def test_assessment_dataclass_invariants() -> None:
    """Validates dataclass validation rules, charter invariant SC-03, and serialization."""
    # Valid construction
    assessment = ObservationQualityAssessment(
        score_id="score-01",
        observation_record_id="rec-01",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        base_source_quality=0.98,
        final_confidence_score=0.98,
        confidence_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
        latency_ms=4.2,
        penalties={},
        corroborating_sources=[],
        evaluated_at_iso="2026-11-19T10:00:00Z",
        evaluated_at_epoch_ms=1700000000000,
        rationale="Authoritative kernel sysctl",
        scan_proves_safe=False,
    )
    assert assessment.final_confidence_score == 0.98
    assert assessment.confidence_tier == ConfidenceTier.KERNEL_AUTHORITATIVE

    # Inviolable SC-03 invariant: scan_proves_safe cannot be True
    with pytest.raises(ValueError, match="Charter Invariant SC-03"):
        ObservationQualityAssessment(
            score_id="score-bad",
            observation_record_id="rec-01",
            entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
            collector_id="macos_cpu_detector",
            device_id="dev-01",
            base_source_quality=0.98,
            final_confidence_score=0.98,
            confidence_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            latency_ms=4.2,
            penalties={},
            corroborating_sources=[],
            evaluated_at_iso="2026-11-19T10:00:00Z",
            evaluated_at_epoch_ms=1700000000000,
            rationale="Attempted safe claim",
            scan_proves_safe=True,
        )

    # Score bounds [0.0, 1.0]
    with pytest.raises(ValueError, match="final_confidence_score"):
        ObservationQualityAssessment(
            score_id="score-bad",
            observation_record_id="rec-01",
            entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
            collector_id="macos_cpu_detector",
            device_id="dev-01",
            base_source_quality=0.98,
            final_confidence_score=1.5,
            confidence_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            latency_ms=4.2,
            penalties={},
            corroborating_sources=[],
            evaluated_at_iso="2026-11-19T10:00:00Z",
            evaluated_at_epoch_ms=1700000000000,
            rationale="Out of bounds",
        )

    # Entity URN prefix
    with pytest.raises(ValueError, match="urn:systemmind:"):
        ObservationQualityAssessment(
            score_id="score-bad",
            observation_record_id="rec-01",
            entity_urn="invalid_urn",
            collector_id="macos_cpu_detector",
            device_id="dev-01",
            base_source_quality=0.98,
            final_confidence_score=0.98,
            confidence_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            latency_ms=4.2,
            penalties={},
            corroborating_sources=[],
            evaluated_at_iso="2026-11-19T10:00:00Z",
            evaluated_at_epoch_ms=1700000000000,
            rationale="Invalid URN",
        )

    # Roundtrip dictionary serialization
    serialized = assessment.to_dict()
    deserialized = ObservationQualityAssessment.from_dict(serialized)
    assert deserialized == assessment


def test_collector_quality_registry_profiles() -> None:
    """Validates CollectorQualityRegistry profiles, default tiers, and mock constraints."""
    cpu_prof = CollectorQualityRegistry.get_profile("macos_cpu_detector")
    assert cpu_prof.base_quality == 0.98
    assert cpu_prof.default_tier == ConfidenceTier.KERNEL_AUTHORITATIVE
    assert not cpu_prof.is_mock

    mem_prof = CollectorQualityRegistry.get_profile("macos_memory_detector")
    assert mem_prof.base_quality == 0.97
    assert mem_prof.default_tier == ConfidenceTier.KERNEL_AUTHORITATIVE

    fs_prof = CollectorQualityRegistry.get_profile("macos_fsevents")
    assert fs_prof.base_quality == 0.94
    assert fs_prof.default_tier == ConfidenceTier.SUBSYSTEM_VERIFIED

    proc_prof = CollectorQualityRegistry.get_profile("macos_process_detector")
    assert proc_prof.base_quality == 0.78
    assert proc_prof.default_tier == ConfidenceTier.HEURISTIC_PARSED

    mock_prof = CollectorQualityRegistry.get_profile("mock_platform_adapter")
    assert mock_prof.base_quality == 0.30
    assert mock_prof.default_tier == ConfidenceTier.ESTIMATED_MOCK
    assert mock_prof.is_mock

    # Unregistered mock name inferred as mock
    inferred_mock = CollectorQualityRegistry.get_profile("unregistered_synthetic_sensor")
    assert inferred_mock.is_mock
    assert inferred_mock.base_quality <= 0.40
    assert inferred_mock.default_tier == ConfidenceTier.ESTIMATED_MOCK

    # SourceQualityProfile mock cap enforcement
    with pytest.raises(ValueError, match="Mock collector base_quality cannot exceed 0.40"):
        SourceQualityProfile(
            collector_id="invalid_mock",
            base_quality=0.85,
            expected_latency_ms=1.0,
            default_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            is_mock=True,
        )


def test_tier_resolution_mapping() -> None:
    """Validates deterministic mapping from continuous scores to ConfidenceTier."""
    assert resolve_tier_from_score(1.00) == ConfidenceTier.KERNEL_AUTHORITATIVE
    assert resolve_tier_from_score(0.95) == ConfidenceTier.KERNEL_AUTHORITATIVE
    assert resolve_tier_from_score(0.94) == ConfidenceTier.SUBSYSTEM_VERIFIED
    assert resolve_tier_from_score(0.80) == ConfidenceTier.SUBSYSTEM_VERIFIED
    assert resolve_tier_from_score(0.79) == ConfidenceTier.HEURISTIC_PARSED
    assert resolve_tier_from_score(0.60) == ConfidenceTier.HEURISTIC_PARSED
    assert resolve_tier_from_score(0.59) == ConfidenceTier.DEGRADED_PARTIAL
    assert resolve_tier_from_score(0.40) == ConfidenceTier.DEGRADED_PARTIAL
    assert resolve_tier_from_score(0.39) == ConfidenceTier.ESTIMATED_MOCK
    assert resolve_tier_from_score(0.00) == ConfidenceTier.ESTIMATED_MOCK
    # Mocks always forced to ESTIMATED_MOCK regardless of raw score
    assert resolve_tier_from_score(0.99, is_mock=True) == ConfidenceTier.ESTIMATED_MOCK


def test_latency_penalty_degradation() -> None:
    """Validates monotonic penalty degradation when observation latency exceeds baseline."""
    # Under expected latency (no penalty)
    eval_fast = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-01",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        latency_ms=5.0,
    )
    assert "latency_delay" not in eval_fast.penalties
    assert eval_fast.final_confidence_score == 0.98

    # Moderate latency (1000ms latency on 5ms expected -> excess 995ms)
    eval_moderate = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-02",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        latency_ms=1000.0,
    )
    assert "latency_delay" in eval_moderate.penalties
    assert 0.0 < eval_moderate.penalties["latency_delay"] < 0.10
    assert eval_moderate.final_confidence_score < eval_fast.final_confidence_score

    # Extreme latency (capped at 0.30 maximum penalty)
    eval_slow = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-03",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        latency_ms=15000.0,
    )
    assert eval_slow.penalties["latency_delay"] == 0.30
    assert eval_slow.final_confidence_score < eval_moderate.final_confidence_score


def test_partial_attributes_penalty() -> None:
    """Validates completeness penalties for missing observation attributes."""
    eval_1_missing = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-01",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        unavailable_attributes=["voltage"],
    )
    assert eval_1_missing.penalties["partial_attributes"] == 0.10

    eval_3_missing = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-02",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        unavailable_attributes=["voltage", "current", "temperature"],
    )
    assert eval_3_missing.penalties["partial_attributes"] == 0.30

    # Capped at 0.50
    eval_7_missing = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-03",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        unavailable_attributes=[f"attr_{i}" for i in range(7)],
    )
    assert eval_7_missing.penalties["partial_attributes"] == 0.50


def test_userspace_and_collector_gap_penalties() -> None:
    """Validates user-space heuristic penalty and epistemic gap penalty composition."""
    eval_gap = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-01",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        is_user_space_heuristic=True,
        collector_gap_seconds=60.0,
    )
    assert eval_gap.penalties["heuristic_parsing"] == 0.15
    assert "collector_gap" in eval_gap.penalties
    assert eval_gap.penalties["collector_gap"] == 0.15  # min(0.50, max(0.05, 0.05 + (60/30)*0.05)) = 0.15

    # Multiplicative formulation: Q_base * (1 - 0.15) * (1 - 0.15) = 0.78 * 0.85 * 0.85 = 0.56355
    expected_score = round(0.78 * (1.0 - 0.15) * (1.0 - 0.15), 4)
    assert eval_gap.final_confidence_score == expected_score
    assert eval_gap.confidence_tier == ConfidenceTier.DEGRADED_PARTIAL


def test_multi_sensor_corroboration_bonus() -> None:
    """Validates multi-collector corroboration bonus and bounded clamp."""
    eval_base = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-01",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
    )
    assert eval_base.final_confidence_score == 0.78

    # 1 independent corroborator (+0.05)
    eval_1_corr = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-02",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        corroborating_collectors=["macos_endpoint_security"],
    )
    assert eval_1_corr.final_confidence_score == 0.83
    assert eval_1_corr.confidence_tier == ConfidenceTier.SUBSYSTEM_VERIFIED

    # 2 independent corroborators (+0.10)
    eval_2_corr = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-03",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        corroborating_collectors=["macos_endpoint_security", "macos_user_agent"],
    )
    assert eval_2_corr.final_confidence_score == 0.88

    # 4 corroborators capped at +0.15
    eval_4_corr = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-04",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        corroborating_collectors=["c1", "c2", "c3", "c4"],
    )
    assert eval_4_corr.final_confidence_score == 0.93  # 0.78 + 0.15 = 0.93

    # Upper clamp: cannot exceed 1.0
    eval_clamped = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-05",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        corroborating_collectors=["sensor1", "sensor2"],
    )
    assert eval_clamped.final_confidence_score == 1.0


def test_mock_adapter_strict_cap() -> None:
    """Validates that mock simulation collectors are strictly capped at <= 0.39 (INV-CONF-02)."""
    eval_mock = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-mock-01",
        entity_urn="urn:systemmind:host:dev-01",
        collector_id="mock_platform_adapter",
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        corroborating_collectors=["macos_cpu_detector", "macos_memory_detector"],
        is_mock=True,
    )
    assert eval_mock.confidence_tier == ConfidenceTier.ESTIMATED_MOCK
    assert eval_mock.final_confidence_score <= 0.39
    assert eval_mock.base_source_quality <= 0.35


def test_observation_quality_manager_persistence_and_queries(memory_db: sqlite3.Connection) -> None:
    """Validates SQLite database persistence, retrieval, tier queries, and raw constraint enforcement."""
    mgr = ObservationQualityManager(memory_db)
    device_id = "dev-01"

    eval1 = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-cpu-01",
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        collector_id="macos_cpu_detector",
        device_id=device_id,
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
    )
    eval2 = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-fs-01",
        entity_urn="urn:systemmind:file:dev-01:vol01:hash123",
        collector_id="macos_fsevents",
        device_id=device_id,
        observed_at_iso="2026-11-19T10:00:01Z",
        observed_at_epoch_ms=1700000001000,
    )
    eval3 = ObservationConfidenceScorer.evaluate(
        observation_record_id="rec-proc-01",
        entity_urn="urn:systemmind:proc:dev-01:1700000000000:100:abc",
        collector_id="macos_process_detector",
        device_id=device_id,
        observed_at_iso="2026-11-19T10:00:02Z",
        observed_at_epoch_ms=1700000002000,
    )

    mgr.record_assessment(eval1)
    mgr.record_assessments_batch([eval2, eval3])

    # Retrieve by observation record id
    retrieved = mgr.get_assessment_for_observation("rec-cpu-01")
    assert retrieved is not None
    assert retrieved.score_id == eval1.score_id
    assert retrieved.final_confidence_score == eval1.final_confidence_score
    assert retrieved.scan_proves_safe is False

    # Retrieve by entity urn
    entity_assessments = mgr.get_assessments_for_entity("urn:systemmind:cpu:dev-01:apple-m1", device_id=device_id)
    assert len(entity_assessments) == 1
    assert entity_assessments[0].collector_id == "macos_cpu_detector"

    # Retrieve by tier
    kernel_scores = mgr.get_assessments_by_tier(ConfidenceTier.KERNEL_AUTHORITATIVE, device_id=device_id)
    assert len(kernel_scores) == 1
    subsys_scores = mgr.get_assessments_by_tier(ConfidenceTier.SUBSYSTEM_VERIFIED, device_id=device_id)
    assert len(subsys_scores) == 1

    # Mean confidence
    mean_conf = mgr.get_mean_confidence(device_id)
    expected_mean = round((0.98 + 0.94 + 0.78) / 3.0, 4)
    assert mean_conf == expected_mean

    # Raw database constraint: CHECK (scan_proves_safe = 0)
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO observation_quality_scores (
                score_id, observation_record_id, entity_urn, collector_id, device_id,
                base_source_quality, final_confidence_score, confidence_tier,
                latency_ms, penalties_json, corroborating_sources_json,
                evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            ) VALUES ('bad', 'bad', 'urn:systemmind:host:dev', 'c', 'd', 0.9, 0.9, 'TIER', 1.0, '{}', '[]', 'iso', 1000, 'r', 1)
            """
        )

    # Raw database constraint: CHECK (final_confidence_score >= 0.0 AND final_confidence_score <= 1.0)
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO observation_quality_scores (
                score_id, observation_record_id, entity_urn, collector_id, device_id,
                base_source_quality, final_confidence_score, confidence_tier,
                latency_ms, penalties_json, corroborating_sources_json,
                evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            ) VALUES ('bad', 'bad', 'urn:systemmind:host:dev', 'c', 'd', 0.9, 1.5, 'TIER', 1.0, '{}', '[]', 'iso', 1000, 'r', 0)
            """
        )


def test_ast_safety_and_packaging_audit() -> None:
    """Validates AST safety (zero ambient shell) and runs full packaging audit."""
    # AST analysis of confidence.py and detect_observation_scoring.py
    for rel_path in [
        "src/system_mind/twin/confidence.py",
        "tools/detect_observation_scoring.py",
    ]:
        file_path = ROOT_DIR / rel_path
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in (
                    "system",
                    "popen",
                    "spawn",
                ), f"Prohibited shell call '{node.func.attr}' found in {rel_path}"

    audit_result = ObservationScoringValidator.audit(ROOT_DIR)
    assert audit_result.valid is True
    assert len(audit_result.issues) == 0
    assert audit_result.scan_proves_safe is False
