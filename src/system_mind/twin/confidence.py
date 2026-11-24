"""Observation confidence and source-quality scoring engine for the Temporal Digital Twin."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from system_mind.twin.identity import validate_entity_urn


class ConfidenceTier(str, Enum):
    """Categorization of observation confidence reflecting measurement authority."""

    KERNEL_AUTHORITATIVE = "KERNEL_AUTHORITATIVE"  # 0.95 - 1.00: Direct kernel syscall, sysctl, Mach VM, Endpoint Security
    SUBSYSTEM_VERIFIED = "SUBSYSTEM_VERIFIED"      # 0.80 - 0.94: System services (launchd, diskutil, FSEvents, codesign)
    HEURISTIC_PARSED = "HEURISTIC_PARSED"          # 0.60 - 0.79: Parsed CLI text with heuristics (ps, unprivileged regex)
    DEGRADED_PARTIAL = "DEGRADED_PARTIAL"          # 0.40 - 0.59: Incomplete attributes, sensor errors, or timeout
    ESTIMATED_MOCK = "ESTIMATED_MOCK"              # 0.00 - 0.39: Synthetic simulation fixtures and unverified mocks


def resolve_tier_from_score(score: float, is_mock: bool = False) -> ConfidenceTier:
    """Deterministically maps a continuous confidence score in [0.0, 1.0] to a ConfidenceTier."""
    if is_mock or score < 0.40:
        return ConfidenceTier.ESTIMATED_MOCK
    if score >= 0.95:
        return ConfidenceTier.KERNEL_AUTHORITATIVE
    if score >= 0.80:
        return ConfidenceTier.SUBSYSTEM_VERIFIED
    if score >= 0.60:
        return ConfidenceTier.HEURISTIC_PARSED
    return ConfidenceTier.DEGRADED_PARTIAL


@dataclass(frozen=True)
class SourceQualityProfile:
    """Pre-calibrated quality and reliability metadata for a telemetry collector."""

    collector_id: str
    base_quality: float
    expected_latency_ms: float
    default_tier: ConfidenceTier
    is_mock: bool = False
    supports_corroboration: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        if not (0.0 <= self.base_quality <= 1.0):
            raise ValueError(f"base_quality must be in [0.0, 1.0], got {self.base_quality}")
        if self.is_mock and self.base_quality > 0.40:
            raise ValueError(f"Mock collector base_quality cannot exceed 0.40, got {self.base_quality}")


class CollectorQualityRegistry:
    """Catalog of verified telemetry collectors and their baseline quality ratings."""

    _PROFILES: Dict[str, SourceQualityProfile] = {
        # Tier 1: Kernel Authoritative (0.95 - 1.00)
        "macos_cpu_detector": SourceQualityProfile(
            collector_id="macos_cpu_detector",
            base_quality=0.98,
            expected_latency_ms=5.0,
            default_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            description="Darwin kernel sysctl hardware tree",
        ),
        "macos_memory_detector": SourceQualityProfile(
            collector_id="macos_memory_detector",
            base_quality=0.97,
            expected_latency_ms=8.0,
            default_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            description="Darwin Mach VM statistics and kernel pressure",
        ),
        "macos_identity_detector": SourceQualityProfile(
            collector_id="macos_identity_detector",
            base_quality=0.99,
            expected_latency_ms=5.0,
            default_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            description="Darwin sysctl kernel release and hardware model",
        ),
        "macos_endpoint_security": SourceQualityProfile(
            collector_id="macos_endpoint_security",
            base_quality=0.98,
            expected_latency_ms=2.0,
            default_tier=ConfidenceTier.KERNEL_AUTHORITATIVE,
            description="Apple Endpoint Security kernel client events",
        ),
        # Tier 2: Subsystem Verified (0.80 - 0.94)
        "macos_fsevents": SourceQualityProfile(
            collector_id="macos_fsevents",
            base_quality=0.94,
            expected_latency_ms=5.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="Darwin FSEvents kernel-to-daemon filesystem stream",
        ),
        "macos_storage_detector": SourceQualityProfile(
            collector_id="macos_storage_detector",
            base_quality=0.92,
            expected_latency_ms=25.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="CoreStorage, APFS container, and POSIX statvfs",
        ),
        "macos_battery_detector": SourceQualityProfile(
            collector_id="macos_battery_detector",
            base_quality=0.91,
            expected_latency_ms=15.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="IOPowerSources subsystem and pmset",
        ),
        "macos_launchd_detector": SourceQualityProfile(
            collector_id="macos_launchd_detector",
            base_quality=0.92,
            expected_latency_ms=15.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="launchd job manager daemon IPC",
        ),
        "macos_services_detector": SourceQualityProfile(
            collector_id="macos_services_detector",
            base_quality=0.92,
            expected_latency_ms=15.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="launchd daemon IPC inspection",
        ),
        "macos_network_detector": SourceQualityProfile(
            collector_id="macos_network_detector",
            base_quality=0.89,
            expected_latency_ms=20.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="SystemConfiguration framework and BSD ifconfig",
        ),
        "macos_gpu_detector": SourceQualityProfile(
            collector_id="macos_gpu_detector",
            base_quality=0.90,
            expected_latency_ms=30.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="Metal framework and system_profiler SPDisplaysDataType",
        ),
        "macos_usb_detector": SourceQualityProfile(
            collector_id="macos_usb_detector",
            base_quality=0.88,
            expected_latency_ms=25.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="IOUSBHost and system_profiler SPUSBDataType",
        ),
        "macos_app_detector": SourceQualityProfile(
            collector_id="macos_app_detector",
            base_quality=0.86,
            expected_latency_ms=45.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="Metadata spotlight search and application bundles",
        ),
        "macos_signatures": SourceQualityProfile(
            collector_id="macos_signatures",
            base_quality=0.88,
            expected_latency_ms=35.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="Security framework SecStaticCode and codesign",
        ),
        "macos_swift_bridge": SourceQualityProfile(
            collector_id="macos_swift_bridge",
            base_quality=0.89,
            expected_latency_ms=20.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="Native Swift companion bridge IPC",
        ),
        "macos_user_agent": SourceQualityProfile(
            collector_id="macos_user_agent",
            base_quality=0.82,
            expected_latency_ms=15.0,
            default_tier=ConfidenceTier.SUBSYSTEM_VERIFIED,
            description="User session launchd agent status",
        ),
        # Tier 3: Heuristic Parsed (0.60 - 0.79)
        "macos_process_detector": SourceQualityProfile(
            collector_id="macos_process_detector",
            base_quality=0.78,
            expected_latency_ms=40.0,
            default_tier=ConfidenceTier.HEURISTIC_PARSED,
            description="Periodic process table polling and libproc heuristics",
        ),
        "cli_regex_parser": SourceQualityProfile(
            collector_id="cli_regex_parser",
            base_quality=0.68,
            expected_latency_ms=30.0,
            default_tier=ConfidenceTier.HEURISTIC_PARSED,
            description="Unprivileged CLI command line output regex parsing",
        ),
        # Tier 5: Estimated Mock (0.00 - 0.39)
        "mock_platform_adapter": SourceQualityProfile(
            collector_id="mock_platform_adapter",
            base_quality=0.30,
            expected_latency_ms=1.0,
            default_tier=ConfidenceTier.ESTIMATED_MOCK,
            is_mock=True,
            description="Synthetic test simulation adapter",
        ),
        "synthetic_test_collector": SourceQualityProfile(
            collector_id="synthetic_test_collector",
            base_quality=0.25,
            expected_latency_ms=1.0,
            default_tier=ConfidenceTier.ESTIMATED_MOCK,
            is_mock=True,
            description="In-memory synthetic fixture",
        ),
    }

    @classmethod
    def get_profile(cls, collector_id: str) -> SourceQualityProfile:
        """Retrieves profile for collector_id or returns a conservative default."""
        if collector_id in cls._PROFILES:
            return cls._PROFILES[collector_id]

        if "mock" in collector_id.lower() or "synthetic" in collector_id.lower():
            return SourceQualityProfile(
                collector_id=collector_id,
                base_quality=0.30,
                expected_latency_ms=1.0,
                default_tier=ConfidenceTier.ESTIMATED_MOCK,
                is_mock=True,
                description="Inferred synthetic mock collector",
            )

        # Conservative uncalibrated collector default
        return SourceQualityProfile(
            collector_id=collector_id,
            base_quality=0.70,
            expected_latency_ms=50.0,
            default_tier=ConfidenceTier.HEURISTIC_PARSED,
            description="Uncalibrated collector default",
        )

    @classmethod
    def register_profile(cls, profile: SourceQualityProfile) -> None:
        """Registers or overrides a source quality profile."""
        cls._PROFILES[profile.collector_id] = profile


@dataclass(frozen=True)
class ObservationQualityAssessment:
    """Comprehensive, auditable confidence and source-quality evaluation for an observation."""

    score_id: str
    observation_record_id: str
    entity_urn: str
    collector_id: str
    device_id: str
    base_source_quality: float
    final_confidence_score: float
    confidence_tier: ConfidenceTier
    latency_ms: float
    penalties: Dict[str, float]
    corroborating_sources: List[str]
    evaluated_at_iso: str
    evaluated_at_epoch_ms: int
    rationale: str
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces schema constraints and inviolable charter invariants."""
        # Charter Invariant: Universal Scan != Safe (SC-03 / INV-CONF-05)
        if self.scan_proves_safe:
            raise ValueError(
                "Violation of Charter Invariant SC-03: scan_proves_safe must be False. "
                "Confidence scoring quantifies telemetry fidelity, never software safety."
            )

        # Bounded confidence invariant (INV-CONF-01)
        if not (0.0 <= self.base_source_quality <= 1.0):
            raise ValueError(f"base_source_quality must be in [0.0, 1.0], got {self.base_source_quality}")
        if not (0.0 <= self.final_confidence_score <= 1.0):
            raise ValueError(f"final_confidence_score must be in [0.0, 1.0], got {self.final_confidence_score}")

        # Entity URN invariant
        if not self.entity_urn or not self.entity_urn.startswith("urn:systemmind:"):
            raise ValueError(f"entity_urn must start with 'urn:systemmind:': {self.entity_urn}")

        # Device ID invariant
        if not self.device_id or not self.device_id.strip():
            raise ValueError("device_id cannot be empty.")

    def to_dict(self) -> Dict[str, Any]:
        """Serializes quality assessment to JSON-compatible dictionary."""
        return {
            "score_id": self.score_id,
            "observation_record_id": self.observation_record_id,
            "entity_urn": self.entity_urn,
            "collector_id": self.collector_id,
            "device_id": self.device_id,
            "base_source_quality": round(self.base_source_quality, 4),
            "final_confidence_score": round(self.final_confidence_score, 4),
            "confidence_tier": self.confidence_tier.value,
            "latency_ms": round(self.latency_ms, 2),
            "penalties": {k: round(v, 4) for k, v in self.penalties.items()},
            "corroborating_sources": list(self.corroborating_sources),
            "evaluated_at_iso": self.evaluated_at_iso,
            "evaluated_at_epoch_ms": self.evaluated_at_epoch_ms,
            "rationale": self.rationale,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ObservationQualityAssessment:
        """Reconstructs assessment from dictionary representation."""
        return cls(
            score_id=data["score_id"],
            observation_record_id=data["observation_record_id"],
            entity_urn=data["entity_urn"],
            collector_id=data["collector_id"],
            device_id=data["device_id"],
            base_source_quality=float(data["base_source_quality"]),
            final_confidence_score=float(data["final_confidence_score"]),
            confidence_tier=ConfidenceTier(data["confidence_tier"]),
            latency_ms=float(data.get("latency_ms", 0.0)),
            penalties=data.get("penalties", {}),
            corroborating_sources=data.get("corroborating_sources", []),
            evaluated_at_iso=data["evaluated_at_iso"],
            evaluated_at_epoch_ms=int(data["evaluated_at_epoch_ms"]),
            rationale=data.get("rationale", ""),
            scan_proves_safe=bool(data.get("scan_proves_safe", False)),
        )


class ObservationConfidenceScorer:
    """Deterministic mathematical scoring engine evaluating observation quality, penalties, and corroboration."""

    @classmethod
    def evaluate(
        cls,
        observation_record_id: str,
        entity_urn: str,
        collector_id: str,
        device_id: str,
        observed_at_iso: str,
        observed_at_epoch_ms: int,
        latency_ms: float = 0.0,
        unavailable_attributes: Sequence[str] = (),
        is_user_space_heuristic: bool = False,
        collector_gap_seconds: float = 0.0,
        corroborating_collectors: Sequence[str] = (),
        is_mock: bool = False,
    ) -> ObservationQualityAssessment:
        """Evaluates source quality and computes composite confidence score.

        Formula: C_final = clamp(Q_base * product(1 - P_i) + B_corroborate, 0.0, 1.0)
        """
        profile = CollectorQualityRegistry.get_profile(collector_id)
        effective_mock = is_mock or profile.is_mock

        base_q = min(0.35, profile.base_quality) if effective_mock else profile.base_quality
        penalties: Dict[str, float] = {}

        # 1. Latency Penalty: delay exceeding expected latency
        expected = profile.expected_latency_ms
        if latency_ms > (expected * 2.0):
            excess = latency_ms - expected
            p_lat = min(0.30, (excess / 1000.0) * 0.05)
            if p_lat > 0.001:
                penalties["latency_delay"] = round(p_lat, 4)

        # 2. Completeness / Partial-Data Penalty
        if unavailable_attributes:
            p_partial = min(0.50, len(unavailable_attributes) * 0.10)
            penalties["partial_attributes"] = round(p_partial, 4)

        # 3. User-space Heuristic Parsing Penalty
        if is_user_space_heuristic and not effective_mock:
            penalties["heuristic_parsing"] = 0.15

        # 4. Collector Gap / Outage Penalty
        if collector_gap_seconds > 0.0:
            # Matches Day 075 epistemic gap discounting model
            p_gap = min(0.50, max(0.05, 0.05 + (collector_gap_seconds / 30.0) * 0.05))
            penalties["collector_gap"] = round(p_gap, 4)

        # Multiply penalty factors: product(1 - P_i)
        penalty_multiplier = 1.0
        for p_val in penalties.values():
            penalty_multiplier *= max(0.0, 1.0 - p_val)

        penalized_score = base_q * penalty_multiplier

        # 5. Corroboration Bonus: multi-sensor cross-validation (INV-CONF-04)
        distinct_corroborators = [
            c for c in corroborating_collectors if c != collector_id and c.strip()
        ]
        corroboration_bonus = 0.0
        if distinct_corroborators and not effective_mock:
            corroboration_bonus = min(0.15, len(distinct_corroborators) * 0.05)

        # Composite score clamped to [0.0, 1.0]
        final_score = max(0.0, min(1.0, penalized_score + corroboration_bonus))
        if effective_mock:
            final_score = min(0.39, final_score)

        final_score = round(final_score, 4)
        tier = resolve_tier_from_score(final_score, is_mock=effective_mock)

        # Construct audit rationale
        rationale_parts = [f"Base quality {base_q:.2f} from {collector_id}"]
        if penalties:
            rationale_parts.append(f"Penalties applied: {', '.join(penalties.keys())}")
        if corroboration_bonus > 0:
            rationale_parts.append(
                f"Corroboration bonus +{corroboration_bonus:.2f} ({len(distinct_corroborators)} sources)"
            )
        rationale_str = "; ".join(rationale_parts)

        score_id = f"score_{observation_record_id}_{observed_at_epoch_ms}"

        return ObservationQualityAssessment(
            score_id=score_id,
            observation_record_id=observation_record_id,
            entity_urn=entity_urn,
            collector_id=collector_id,
            device_id=device_id,
            base_source_quality=base_q,
            final_confidence_score=final_score,
            confidence_tier=tier,
            latency_ms=latency_ms,
            penalties=penalties,
            corroborating_sources=distinct_corroborators,
            evaluated_at_iso=observed_at_iso,
            evaluated_at_epoch_ms=observed_at_epoch_ms,
            rationale=rationale_str,
            scan_proves_safe=False,
        )


class ObservationQualityManager:
    """Relational repository for persisting and querying observation quality assessments."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def record_assessment(self, assessment: ObservationQualityAssessment) -> None:
        """Persists a single observation quality assessment."""
        if assessment.scan_proves_safe:
            raise ValueError("Charter Invariant SC-03 violated: scan_proves_safe must be False.")

        sql = """
        INSERT OR REPLACE INTO observation_quality_scores (
            score_id, observation_record_id, entity_urn, collector_id, device_id,
            base_source_quality, final_confidence_score, confidence_tier,
            latency_ms, penalties_json, corroborating_sources_json,
            evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        self.conn.execute(
            sql,
            (
                assessment.score_id,
                assessment.observation_record_id,
                assessment.entity_urn,
                assessment.collector_id,
                assessment.device_id,
                assessment.base_source_quality,
                assessment.final_confidence_score,
                assessment.confidence_tier.value,
                assessment.latency_ms,
                json.dumps(assessment.penalties, sort_keys=True),
                json.dumps(assessment.corroborating_sources, sort_keys=True),
                assessment.evaluated_at_iso,
                assessment.evaluated_at_epoch_ms,
                assessment.rationale,
                0,
            ),
        )
        self.conn.commit()

    def record_assessments_batch(
        self, assessments: Sequence[ObservationQualityAssessment]
    ) -> int:
        """Persists a batch of assessments in a single transaction."""
        if not assessments:
            return 0

        for a in assessments:
            if a.scan_proves_safe:
                raise ValueError("Charter Invariant SC-03 violated: scan_proves_safe must be False.")

        sql = """
        INSERT OR REPLACE INTO observation_quality_scores (
            score_id, observation_record_id, entity_urn, collector_id, device_id,
            base_source_quality, final_confidence_score, confidence_tier,
            latency_ms, penalties_json, corroborating_sources_json,
            evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = [
            (
                a.score_id,
                a.observation_record_id,
                a.entity_urn,
                a.collector_id,
                a.device_id,
                a.base_source_quality,
                a.final_confidence_score,
                a.confidence_tier.value,
                a.latency_ms,
                json.dumps(a.penalties, sort_keys=True),
                json.dumps(a.corroborating_sources, sort_keys=True),
                a.evaluated_at_iso,
                a.evaluated_at_epoch_ms,
                a.rationale,
                0,
            )
            for a in assessments
        ]
        self.conn.executemany(sql, params)
        self.conn.commit()
        return len(assessments)

    def get_assessment_for_observation(
        self, observation_record_id: str
    ) -> Optional[ObservationQualityAssessment]:
        """Retrieves quality assessment for a specific observation record."""
        sql = """
        SELECT score_id, observation_record_id, entity_urn, collector_id, device_id,
               base_source_quality, final_confidence_score, confidence_tier,
               latency_ms, penalties_json, corroborating_sources_json,
               evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
        FROM observation_quality_scores
        WHERE observation_record_id = ?
        LIMIT 1
        """
        cursor = self.conn.execute(sql, (observation_record_id,))
        row = cursor.fetchone()
        return self._row_to_assessment(row) if row else None

    def get_assessments_for_entity(
        self, entity_urn: str, device_id: Optional[str] = None
    ) -> List[ObservationQualityAssessment]:
        """Retrieves historical quality assessments for an entity URN."""
        if device_id:
            sql = """
            SELECT score_id, observation_record_id, entity_urn, collector_id, device_id,
                   base_source_quality, final_confidence_score, confidence_tier,
                   latency_ms, penalties_json, corroborating_sources_json,
                   evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            FROM observation_quality_scores
            WHERE entity_urn = ? AND device_id = ?
            ORDER BY evaluated_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (entity_urn, device_id))
        else:
            sql = """
            SELECT score_id, observation_record_id, entity_urn, collector_id, device_id,
                   base_source_quality, final_confidence_score, confidence_tier,
                   latency_ms, penalties_json, corroborating_sources_json,
                   evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            FROM observation_quality_scores
            WHERE entity_urn = ?
            ORDER BY evaluated_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (entity_urn,))

        return [self._row_to_assessment(row) for row in cursor.fetchall()]

    def get_assessments_by_tier(
        self, tier: ConfidenceTier, device_id: Optional[str] = None
    ) -> List[ObservationQualityAssessment]:
        """Retrieves all assessments belonging to a specific confidence tier."""
        if device_id:
            sql = """
            SELECT score_id, observation_record_id, entity_urn, collector_id, device_id,
                   base_source_quality, final_confidence_score, confidence_tier,
                   latency_ms, penalties_json, corroborating_sources_json,
                   evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            FROM observation_quality_scores
            WHERE confidence_tier = ? AND device_id = ?
            ORDER BY evaluated_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (tier.value, device_id))
        else:
            sql = """
            SELECT score_id, observation_record_id, entity_urn, collector_id, device_id,
                   base_source_quality, final_confidence_score, confidence_tier,
                   latency_ms, penalties_json, corroborating_sources_json,
                   evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            FROM observation_quality_scores
            WHERE confidence_tier = ?
            ORDER BY evaluated_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (tier.value,))

        return [self._row_to_assessment(row) for row in cursor.fetchall()]

    def get_mean_confidence(self, device_id: Optional[str] = None) -> float:
        """Calculates the mean confidence score across recorded observations."""
        if device_id:
            sql = """
            SELECT AVG(final_confidence_score) FROM observation_quality_scores
            WHERE device_id = ?
            """
            cursor = self.conn.execute(sql, (device_id,))
        else:
            sql = "SELECT AVG(final_confidence_score) FROM observation_quality_scores"
            cursor = self.conn.execute(sql)

        val = cursor.fetchone()[0]
        return round(float(val), 4) if val is not None else 0.0

    @staticmethod
    def _row_to_assessment(row: Tuple[Any, ...]) -> ObservationQualityAssessment:
        penalties = json.loads(row[9]) if row[9] else {}
        corroborators = json.loads(row[10]) if row[10] else []

        return ObservationQualityAssessment(
            score_id=row[0],
            observation_record_id=row[1],
            entity_urn=row[2],
            collector_id=row[3],
            device_id=row[4],
            base_source_quality=float(row[5]),
            final_confidence_score=float(row[6]),
            confidence_tier=ConfidenceTier(row[7]),
            latency_ms=float(row[8]),
            penalties=penalties,
            corroborating_sources=corroborators,
            evaluated_at_iso=row[11],
            evaluated_at_epoch_ms=int(row[12]),
            rationale=row[13],
            scan_proves_safe=bool(row[14]),
        )
