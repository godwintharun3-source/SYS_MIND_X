"""Cryptographic provenance metadata, verification tiering, and atomic fact persistence for the Digital Twin."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from system_mind.core.types import ComponentOwnership
from system_mind.twin.identity import validate_entity_urn
from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationship, TwinRelationType


class FactType(str, Enum):
    """Categorization of discrete digital twin facts."""

    ENTITY_EXISTENCE = "ENTITY_EXISTENCE"
    ENTITY_ATTRIBUTE = "ENTITY_ATTRIBUTE"
    ENTITY_RELATIONSHIP = "ENTITY_RELATIONSHIP"
    SYSTEM_CONFIGURATION_STATE = "SYSTEM_CONFIGURATION_STATE"
    SECURITY_POSTURE_STATE = "SECURITY_POSTURE_STATE"


class ProvenanceTier(str, Enum):
    """Hierarchical epistemic authority and verification tiers for facts."""

    KERNEL_AUTHORITATIVE = "KERNEL_AUTHORITATIVE"
    SUBSYSTEM_VERIFIED = "SUBSYSTEM_VERIFIED"
    USER_SPACE_OBSERVED = "USER_SPACE_OBSERVED"
    INFERRED_DERIVED = "INFERRED_DERIVED"
    SYNTHETIC_MOCK = "SYNTHETIC_MOCK"


# Prohibited sensitive keys that violate privacy perimeter SC-04
PROHIBITED_SENSITIVE_PREDICATES = {
    "password",
    "secret",
    "token",
    "private_key",
    "api_key",
    "credential",
    "keychain_item",
    "ssh_private_key",
}


def compute_fact_evidence_sha256(
    subject_urn: str,
    predicate: str,
    object_value: Any,
    source_component: str,
    collector_method: str,
    observed_at_epoch_ms: int,
) -> str:
    """Computes a deterministic SHA-256 evidence digest over canonical fact components.

    Invariant INV-PROV-02: Cryptographic Evidence Sealing.
    """
    canonical_obj = (
        object_value
        if isinstance(object_value, str)
        else json.dumps(object_value, sort_keys=True, separators=(",", ":"), default=str)
    )
    payload_tuple = {
        "subject_urn": str(subject_urn),
        "predicate": str(predicate),
        "object_value": canonical_obj,
        "source_component": str(source_component),
        "collector_method": str(collector_method),
        "observed_at_epoch_ms": int(observed_at_epoch_ms),
    }
    canonical_json = json.dumps(payload_tuple, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def compute_deterministic_fact_id(
    subject_urn: str,
    predicate: str,
    observed_at_epoch_ms: int,
) -> str:
    """Derives a deterministic, collision-resistant fact ID."""
    token = f"{subject_urn}:{predicate}:{observed_at_epoch_ms}"
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    return f"fact_{digest}"


@dataclass(frozen=True)
class DigitalTwinFact:
    """An atomic, provenance-grounded, cryptographically sealed claim in the digital twin."""

    fact_id: str
    fact_type: FactType
    subject_urn: str
    predicate: str
    object_value: str
    source_component: str
    collector_method: str
    verification_tier: ProvenanceTier
    device_id: str
    observed_at_iso: str
    observed_at_epoch_ms: int
    evidence_sha256: str
    parent_event_id: Optional[str] = None
    confidence_score: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce strict charter, security, and verification invariants."""
        # 1. Charter Invariant: Universal Scan != Safe (SC-03 / INV-PROV-04)
        if self.scan_proves_safe:
            raise ValueError(
                "Violation of Charter Invariant SC-03: scan_proves_safe must be False. "
                "Digital twin facts capture factual telemetry observations, never software safety."
            )

        # 2. URN validation (INV-PROV-01)
        if not self.subject_urn or not self.subject_urn.strip():
            raise ValueError("subject_urn must not be empty.")
        if not self.subject_urn.startswith("urn:systemmind:"):
            raise ValueError(f"subject_urn must start with 'urn:systemmind:': {self.subject_urn}")

        # 3. Predicate validation & privacy perimeters (SC-04 / INV-PROV-08)
        if not self.predicate or not self.predicate.strip():
            raise ValueError("predicate must not be empty.")
        pred_lower = self.predicate.lower()
        if any(sens in pred_lower for sens in PROHIBITED_SENSITIVE_PREDICATES):
            raise ValueError(
                f"Violation of Privacy Perimeter SC-04: prohibited sensitive predicate '{self.predicate}'"
            )

        # 4. Provenance grounding (INV-PROV-01)
        if not self.source_component or not self.source_component.strip():
            raise ValueError("source_component must not be empty (unattributed facts are prohibited).")
        if not self.collector_method or not self.collector_method.strip():
            raise ValueError("collector_method must not be empty (unattributed facts are prohibited).")

        # 5. Verification tier hierarchy (INV-PROV-03)
        if not isinstance(self.verification_tier, ProvenanceTier):
            raise ValueError(f"Invalid verification_tier: {self.verification_tier}")
        if (
            self.verification_tier == ProvenanceTier.SYNTHETIC_MOCK
            and "sysctl" in self.collector_method.lower()
            and "mock" not in self.source_component.lower()
        ):
            # Synthetic mock cannot forge kernel status
            raise ValueError("Synthetic mock cannot claim kernel origin without mock source tag.")

        # 6. Epistemic confidence bounds (INV-PROV-05)
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(
                f"confidence_score must be between 0.0 and 1.0 inclusive, got {self.confidence_score}"
            )

        # 7. Dual-clock timestamps (INV-PROV-06)
        if not self.observed_at_iso or not self.observed_at_iso.strip():
            raise ValueError("observed_at_iso must not be empty.")
        if self.observed_at_epoch_ms <= 0:
            raise ValueError(
                f"observed_at_epoch_ms must be positive integer timestamp, got {self.observed_at_epoch_ms}"
            )

        # 8. Evidence SHA-256 validation (INV-PROV-02)
        if not self.evidence_sha256 or len(self.evidence_sha256) != 64:
            raise ValueError("evidence_sha256 must be a valid 64-character hexadecimal SHA-256 digest.")

    def to_dict(self) -> Dict[str, Any]:
        """Serializes fact record to JSON-compatible dictionary."""
        return {
            "fact_id": self.fact_id,
            "fact_type": self.fact_type.value,
            "subject_urn": self.subject_urn,
            "predicate": self.predicate,
            "object_value": self.object_value,
            "source_component": self.source_component,
            "collector_method": self.collector_method,
            "verification_tier": self.verification_tier.value,
            "device_id": self.device_id,
            "observed_at_iso": self.observed_at_iso,
            "observed_at_epoch_ms": self.observed_at_epoch_ms,
            "evidence_sha256": self.evidence_sha256,
            "parent_event_id": self.parent_event_id,
            "confidence_score": self.confidence_score,
            "metadata": self.metadata,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> DigitalTwinFact:
        """Reconstructs fact record from dictionary."""
        return cls(
            fact_id=data["fact_id"],
            fact_type=FactType(data["fact_type"]),
            subject_urn=data["subject_urn"],
            predicate=data["predicate"],
            object_value=str(data["object_value"]),
            source_component=data["source_component"],
            collector_method=data["collector_method"],
            verification_tier=ProvenanceTier(data["verification_tier"]),
            device_id=data["device_id"],
            observed_at_iso=data["observed_at_iso"],
            observed_at_epoch_ms=int(data["observed_at_epoch_ms"]),
            evidence_sha256=data["evidence_sha256"],
            parent_event_id=data.get("parent_event_id"),
            confidence_score=float(data.get("confidence_score", 1.0)),
            metadata=data.get("metadata", {}),
            scan_proves_safe=bool(data.get("scan_proves_safe", False)),
        )


class FactExtractionEngine:
    """Decomposes digital twin entities, attributes, and relationships into atomic facts."""

    @classmethod
    def extract_from_entity(
        cls,
        entity: TwinEntity,
        device_id: str,
        source_component: str,
        collector_method: str,
        verification_tier: ProvenanceTier,
        observed_at_iso: str,
        observed_at_epoch_ms: int,
        confidence: float = 1.0,
        parent_event_id: Optional[str] = None,
    ) -> List[DigitalTwinFact]:
        """Extracts atomic existence and attribute facts from a TwinEntity."""
        facts: List[DigitalTwinFact] = []

        # 1. Entity Existence Fact
        exist_val = json.dumps(
            {
                "entity_type": entity.entity_type.value,
                "ownership": entity.ownership.value,
                "is_stale": entity.is_stale,
            },
            sort_keys=True,
        )
        exist_evidence = compute_fact_evidence_sha256(
            subject_urn=entity.entity_id,
            predicate="exists",
            object_value=exist_val,
            source_component=source_component,
            collector_method=collector_method,
            observed_at_epoch_ms=observed_at_epoch_ms,
        )
        facts.append(
            DigitalTwinFact(
                fact_id=compute_deterministic_fact_id(entity.entity_id, "exists", observed_at_epoch_ms),
                fact_type=FactType.ENTITY_EXISTENCE,
                subject_urn=entity.entity_id,
                predicate="exists",
                object_value=exist_val,
                source_component=source_component,
                collector_method=collector_method,
                verification_tier=verification_tier,
                device_id=device_id,
                observed_at_iso=observed_at_iso,
                observed_at_epoch_ms=observed_at_epoch_ms,
                evidence_sha256=exist_evidence,
                parent_event_id=parent_event_id,
                confidence_score=confidence,
                metadata={"ownership": entity.ownership.value},
                scan_proves_safe=False,
            )
        )

        # 2. Entity Attribute Facts (scrubbing sensitive keys)
        for attr_key, attr_val in entity.attributes.items():
            attr_key_lower = attr_key.lower()
            if any(sens in attr_key_lower for sens in PROHIBITED_SENSITIVE_PREDICATES):
                continue  # Privacy perimeter SC-04: do not record sensitive facts

            val_str = (
                attr_val
                if isinstance(attr_val, str)
                else json.dumps(attr_val, sort_keys=True, separators=(",", ":"), default=str)
            )
            evidence = compute_fact_evidence_sha256(
                subject_urn=entity.entity_id,
                predicate=attr_key,
                object_value=val_str,
                source_component=source_component,
                collector_method=collector_method,
                observed_at_epoch_ms=observed_at_epoch_ms,
            )
            facts.append(
                DigitalTwinFact(
                    fact_id=compute_deterministic_fact_id(entity.entity_id, attr_key, observed_at_epoch_ms),
                    fact_type=FactType.ENTITY_ATTRIBUTE,
                    subject_urn=entity.entity_id,
                    predicate=attr_key,
                    object_value=val_str,
                    source_component=source_component,
                    collector_method=collector_method,
                    verification_tier=verification_tier,
                    device_id=device_id,
                    observed_at_iso=observed_at_iso,
                    observed_at_epoch_ms=observed_at_epoch_ms,
                    evidence_sha256=evidence,
                    parent_event_id=parent_event_id,
                    confidence_score=confidence,
                    metadata={"ownership": entity.ownership.value},
                    scan_proves_safe=False,
                )
            )

        return facts

    @classmethod
    def extract_from_relationship(
        cls,
        relationship: TwinRelationship,
        device_id: str,
        source_component: str,
        collector_method: str,
        verification_tier: ProvenanceTier,
        observed_at_iso: str,
        observed_at_epoch_ms: int,
        confidence: Optional[float] = None,
        parent_event_id: Optional[str] = None,
    ) -> DigitalTwinFact:
        """Extracts an atomic relationship fact from a TwinRelationship."""
        score = confidence if confidence is not None else relationship.confidence
        evidence = compute_fact_evidence_sha256(
            subject_urn=relationship.source_id,
            predicate=relationship.relation_type.value,
            object_value=relationship.target_id,
            source_component=source_component,
            collector_method=collector_method,
            observed_at_epoch_ms=observed_at_epoch_ms,
        )
        return DigitalTwinFact(
            fact_id=compute_deterministic_fact_id(
                relationship.source_id,
                relationship.relation_type.value,
                observed_at_epoch_ms,
            ),
            fact_type=FactType.ENTITY_RELATIONSHIP,
            subject_urn=relationship.source_id,
            predicate=relationship.relation_type.value,
            object_value=relationship.target_id,
            source_component=source_component,
            collector_method=collector_method,
            verification_tier=verification_tier,
            device_id=device_id,
            observed_at_iso=observed_at_iso,
            observed_at_epoch_ms=observed_at_epoch_ms,
            evidence_sha256=evidence,
            parent_event_id=parent_event_id,
            confidence_score=score,
            metadata={"relation_id": relationship.relation_id, **relationship.properties},
            scan_proves_safe=False,
        )


class FactProvenanceManager:
    """Relational repository and verification manager for digital twin facts."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def record_fact(self, fact: DigitalTwinFact) -> None:
        """Inserts or replaces a single atomic fact record."""
        # Enforce inviolable invariant SC-03
        if fact.scan_proves_safe:
            raise ValueError("Charter Invariant SC-03 violated: scan_proves_safe must be False.")

        sql = """
        INSERT OR REPLACE INTO digital_twin_facts (
            fact_id, fact_type, subject_urn, predicate, object_value,
            source_component, collector_method, verification_tier, device_id,
            observed_at_iso, observed_at_epoch_ms, evidence_sha256,
            parent_event_id, confidence_score, metadata_json, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        self.conn.execute(
            sql,
            (
                fact.fact_id,
                fact.fact_type.value,
                fact.subject_urn,
                fact.predicate,
                fact.object_value,
                fact.source_component,
                fact.collector_method,
                fact.verification_tier.value,
                fact.device_id,
                fact.observed_at_iso,
                fact.observed_at_epoch_ms,
                fact.evidence_sha256,
                fact.parent_event_id,
                fact.confidence_score,
                json.dumps(fact.metadata, sort_keys=True),
                0,
            ),
        )
        self.conn.commit()

    def record_facts_batch(self, facts: Sequence[DigitalTwinFact]) -> int:
        """Persists a batch of atomic facts in a single database transaction."""
        if not facts:
            return 0

        for f in facts:
            if f.scan_proves_safe:
                raise ValueError("Charter Invariant SC-03 violated: scan_proves_safe must be False.")

        sql = """
        INSERT OR REPLACE INTO digital_twin_facts (
            fact_id, fact_type, subject_urn, predicate, object_value,
            source_component, collector_method, verification_tier, device_id,
            observed_at_iso, observed_at_epoch_ms, evidence_sha256,
            parent_event_id, confidence_score, metadata_json, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = [
            (
                f.fact_id,
                f.fact_type.value,
                f.subject_urn,
                f.predicate,
                f.object_value,
                f.source_component,
                f.collector_method,
                f.verification_tier.value,
                f.device_id,
                f.observed_at_iso,
                f.observed_at_epoch_ms,
                f.evidence_sha256,
                f.parent_event_id,
                f.confidence_score,
                json.dumps(f.metadata, sort_keys=True),
                0,
            )
            for f in facts
        ]
        self.conn.executemany(sql, params)
        self.conn.commit()
        return len(facts)

    def get_facts_for_entity(
        self,
        subject_urn: str,
        device_id: Optional[str] = None,
    ) -> List[DigitalTwinFact]:
        """Retrieves all historical facts recorded for an entity URN."""
        if device_id:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE subject_urn = ? AND device_id = ?
            ORDER BY observed_at_epoch_ms ASC, predicate ASC
            """
            cursor = self.conn.execute(sql, (subject_urn, device_id))
        else:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE subject_urn = ?
            ORDER BY observed_at_epoch_ms ASC, predicate ASC
            """
            cursor = self.conn.execute(sql, (subject_urn,))

        return [self._row_to_fact(row) for row in cursor.fetchall()]

    def get_latest_fact(
        self,
        subject_urn: str,
        predicate: str,
        device_id: Optional[str] = None,
    ) -> Optional[DigitalTwinFact]:
        """Retrieves the most recent fact assertion for an entity URN and predicate."""
        if device_id:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE subject_urn = ? AND predicate = ? AND device_id = ?
            ORDER BY observed_at_epoch_ms DESC
            LIMIT 1
            """
            cursor = self.conn.execute(sql, (subject_urn, predicate, device_id))
        else:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE subject_urn = ? AND predicate = ?
            ORDER BY observed_at_epoch_ms DESC
            LIMIT 1
            """
            cursor = self.conn.execute(sql, (subject_urn, predicate))

        row = cursor.fetchone()
        return self._row_to_fact(row) if row else None

    def get_facts_by_tier(
        self,
        tier: ProvenanceTier,
        device_id: Optional[str] = None,
    ) -> List[DigitalTwinFact]:
        """Retrieves all facts matching a specific verification authority tier."""
        if device_id:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE verification_tier = ? AND device_id = ?
            ORDER BY observed_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (tier.value, device_id))
        else:
            sql = """
            SELECT fact_id, fact_type, subject_urn, predicate, object_value,
                   source_component, collector_method, verification_tier, device_id,
                   observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                   parent_event_id, confidence_score, metadata_json, scan_proves_safe
            FROM digital_twin_facts
            WHERE verification_tier = ?
            ORDER BY observed_at_epoch_ms ASC
            """
            cursor = self.conn.execute(sql, (tier.value,))

        return [self._row_to_fact(row) for row in cursor.fetchall()]

    def get_facts_at(
        self,
        target_epoch_ms: int,
        device_id: str,
        subject_urn: Optional[str] = None,
    ) -> List[DigitalTwinFact]:
        """Reconstructs the active point-in-time fact state at a historical timestamp.

        For each (subject_urn, predicate) pair, selects the latest assertion observed at or before target_epoch_ms.
        """
        if subject_urn:
            sql = """
            SELECT f.fact_id, f.fact_type, f.subject_urn, f.predicate, f.object_value,
                   f.source_component, f.collector_method, f.verification_tier, f.device_id,
                   f.observed_at_iso, f.observed_at_epoch_ms, f.evidence_sha256,
                   f.parent_event_id, f.confidence_score, f.metadata_json, f.scan_proves_safe
            FROM digital_twin_facts f
            INNER JOIN (
                SELECT subject_urn, predicate, MAX(observed_at_epoch_ms) AS max_epoch
                FROM digital_twin_facts
                WHERE device_id = ? AND subject_urn = ? AND observed_at_epoch_ms <= ?
                GROUP BY subject_urn, predicate
            ) latest ON f.subject_urn = latest.subject_urn
                    AND f.predicate = latest.predicate
                    AND f.observed_at_epoch_ms = latest.max_epoch
            WHERE f.device_id = ?
            ORDER BY f.predicate ASC
            """
            cursor = self.conn.execute(sql, (device_id, subject_urn, target_epoch_ms, device_id))
        else:
            sql = """
            SELECT f.fact_id, f.fact_type, f.subject_urn, f.predicate, f.object_value,
                   f.source_component, f.collector_method, f.verification_tier, f.device_id,
                   f.observed_at_iso, f.observed_at_epoch_ms, f.evidence_sha256,
                   f.parent_event_id, f.confidence_score, f.metadata_json, f.scan_proves_safe
            FROM digital_twin_facts f
            INNER JOIN (
                SELECT subject_urn, predicate, MAX(observed_at_epoch_ms) AS max_epoch
                FROM digital_twin_facts
                WHERE device_id = ? AND observed_at_epoch_ms <= ?
                GROUP BY subject_urn, predicate
            ) latest ON f.subject_urn = latest.subject_urn
                    AND f.predicate = latest.predicate
                    AND f.observed_at_epoch_ms = latest.max_epoch
            WHERE f.device_id = ?
            ORDER BY f.subject_urn ASC, f.predicate ASC
            """
            cursor = self.conn.execute(sql, (device_id, target_epoch_ms, device_id))

        return [self._row_to_fact(row) for row in cursor.fetchall()]

    @classmethod
    def verify_fact_integrity(cls, fact: DigitalTwinFact) -> bool:
        """Verifies that the fact's evidence_sha256 matches its canonical components."""
        expected = compute_fact_evidence_sha256(
            subject_urn=fact.subject_urn,
            predicate=fact.predicate,
            object_value=fact.object_value,
            source_component=fact.source_component,
            collector_method=fact.collector_method,
            observed_at_epoch_ms=fact.observed_at_epoch_ms,
        )
        return expected == fact.evidence_sha256

    def verify_entity_provenance_chain(
        self,
        subject_urn: str,
        device_id: Optional[str] = None,
    ) -> Tuple[bool, int, List[str]]:
        """Verifies cryptographic evidence integrity for all facts associated with an entity."""
        facts = self.get_facts_for_entity(subject_urn, device_id)
        if not facts:
            return True, 0, []

        errors: List[str] = []
        for f in facts:
            if not self.verify_fact_integrity(f):
                errors.append(
                    f"Evidence mismatch on fact {f.fact_id} ({f.predicate}): "
                    f"recorded {f.evidence_sha256}"
                )

        return len(errors) == 0, len(facts), errors

    @staticmethod
    def _row_to_fact(row: Tuple[Any, ...]) -> DigitalTwinFact:
        """Converts a SQLite result tuple to DigitalTwinFact."""
        meta_json = row[14] if len(row) > 14 and row[14] else "{}"
        try:
            metadata = json.loads(meta_json)
        except Exception:
            metadata = {}

        return DigitalTwinFact(
            fact_id=row[0],
            fact_type=FactType(row[1]),
            subject_urn=row[2],
            predicate=row[3],
            object_value=row[4],
            source_component=row[5],
            collector_method=row[6],
            verification_tier=ProvenanceTier(row[7]),
            device_id=row[8],
            observed_at_iso=row[9],
            observed_at_epoch_ms=row[10],
            evidence_sha256=row[11],
            parent_event_id=row[12],
            confidence_score=float(row[13]),
            metadata=metadata,
            scan_proves_safe=bool(row[15]),
        )
