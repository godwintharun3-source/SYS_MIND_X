"""Domain models and reconciliation engine for missing events and sequence gaps in the digital twin."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import sqlite3
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from system_mind.core.types import ComponentOwnership
from system_mind.twin.event_store import (
    SystemEventRecord,
    SystemEventStore,
    SystemEventType,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import TwinEntity, TwinEntityType
from system_mind.twin.reconciliation import CollectorGap


class MissingEventReason(str, Enum):
    """Semantic reason why an event was missed and required reconciliation."""

    UNOBSERVED_TERMINATION = "UNOBSERVED_TERMINATION"
    UNOBSERVED_INCEPTION = "UNOBSERVED_INCEPTION"
    SEQUENCE_GAP = "SEQUENCE_GAP"
    BUFFER_OVERFLOW_RECOVERY = "BUFFER_OVERFLOW_RECOVERY"
    UNOBSERVED_MUTATION = "UNOBSERVED_MUTATION"


class MissingEventStatus(str, Enum):
    """Resolution status of an identified missing event."""

    DETECTED = "DETECTED"
    RECONCILED = "RECONCILED"
    UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True)
class MissingEventDetectionRecord:
    """Strongly typed record of an identified missing event or sequence gap."""

    detection_id: str
    device_id: str
    entity_urn: str
    domain: str
    detection_reason: MissingEventReason
    inferred_event_type: str
    inferred_epoch_ms: int
    gap_id: Optional[str] = None
    expected_seq_number: Optional[int] = None
    actual_seq_number: Optional[int] = None
    missing_count: int = 1
    confidence_score: float = 0.5
    status: MissingEventStatus = MissingEventStatus.RECONCILED
    details: Dict[str, Any] = field(default_factory=dict)
    detected_at_iso: str = ""
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.detection_id:
            raise ValueError("detection_id must not be empty")
        if not self.device_id:
            raise ValueError("device_id must not be empty")
        if self.confidence_score < 0.0 or self.confidence_score > 1.0:
            raise ValueError("confidence_score must be between 0.0 and 1.0")
        if self.missing_count < 1:
            raise ValueError("missing_count must be at least 1")

    @property
    def reason(self) -> MissingEventReason:
        """Alias for detection_reason."""
        return self.detection_reason

    def to_sqlite_params(self) -> tuple[Any, ...]:
        """Serializes record to positional SQLite parameters."""
        return (
            self.detection_id,
            self.device_id,
            self.entity_urn,
            self.domain,
            self.detection_reason.value,
            self.inferred_event_type,
            self.inferred_epoch_ms,
            self.gap_id,
            self.expected_seq_number,
            self.actual_seq_number,
            self.missing_count,
            round(self.confidence_score, 4),
            self.status.value,
            json.dumps(self.details, sort_keys=True),
            self.detected_at_iso,
            0,
        )

    @classmethod
    def from_sqlite_row(cls, row: tuple[Any, ...] | sqlite3.Row) -> MissingEventDetectionRecord:
        """Constructs a MissingEventDetectionRecord from an SQLite row."""
        return cls(
            detection_id=row[0],
            device_id=row[1],
            entity_urn=row[2],
            domain=row[3],
            detection_reason=MissingEventReason(row[4]),
            inferred_event_type=row[5],
            inferred_epoch_ms=int(row[6]),
            gap_id=row[7],
            expected_seq_number=row[8],
            actual_seq_number=row[9],
            missing_count=int(row[10]),
            confidence_score=float(row[11]),
            status=MissingEventStatus(row[12]),
            details=json.loads(row[13]) if row[13] else {},
            detected_at_iso=row[14],
            scan_proves_safe=bool(row[15]),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes record to dictionary."""
        return {
            "detection_id": self.detection_id,
            "device_id": self.device_id,
            "entity_urn": self.entity_urn,
            "domain": self.domain,
            "detection_reason": self.detection_reason.value,
            "inferred_event_type": self.inferred_event_type,
            "inferred_epoch_ms": self.inferred_epoch_ms,
            "gap_id": self.gap_id,
            "expected_seq_number": self.expected_seq_number,
            "actual_seq_number": self.actual_seq_number,
            "missing_count": self.missing_count,
            "confidence_score": self.confidence_score,
            "status": self.status.value,
            "details": self.details,
            "detected_at_iso": self.detected_at_iso,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class SyntheticEventRecord:
    """Strongly typed representation of a synthesized event generated during temporal healing."""

    event_id: str
    device_id: str
    entity_urn: str
    event_type: str
    timestamp_epoch_ms: int
    timestamp_iso: str
    payload: Dict[str, Any]
    confidence_score: float
    is_synthetic: bool = True
    reconciliation_reason: str = ""
    component_ownership: ComponentOwnership = ComponentOwnership.SYSTEM_MANAGED
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.event_id:
            raise ValueError("event_id must not be empty")


@dataclass(frozen=True)
class MissingEventReconciliationSummary:
    """Aggregated metrics of missing event detections and synthetic healing actions."""

    total_detections: int
    unobserved_terminations_count: int
    unobserved_inceptions_count: int
    sequence_gaps_count: int
    total_missing_events_inferred: int
    average_confidence_discount: float
    reconciled_count: int = 0
    synthetic_events_emitted_count: int = 0
    mean_confidence_score: float = 0.85
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")


class MissingEventReconciliationEngine:
    """Detects missing events in telemetry streams, tracks sequence continuity, and heals state."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        device_id: str = "default-device",
        graph: Optional[DigitalTwinGraph] = None,
        event_store: Optional[SystemEventStore] = None,
        base_confidence: float = 0.90,
    ) -> None:
        self.conn = conn
        self.device_id = device_id
        self.graph = graph
        self.event_store = event_store or SystemEventStore(conn)
        self.base_confidence = base_confidence

        # In-memory tracking structures
        self._source_sequences: Dict[str, int] = {}
        self._active_entities: Dict[str, Dict[str, Any]] = {}

        # Counters
        self._total_detections: int = 0
        self._unobserved_terms: int = 0
        self._unobserved_inceps: int = 0
        self._sequence_gaps: int = 0
        self._total_missing_inferred: int = 0
        self._total_discount_accumulated: float = 0.0

        self._warm_tracking()

    def _warm_tracking(self) -> None:
        """Initializes tracking state from database if available."""
        try:
            cursor = self.conn.execute("SELECT COUNT(*) FROM missing_event_detections;")
            self._total_detections = cursor.fetchone()[0]
        except sqlite3.OperationalError:
            pass

    def calculate_discount_pct(self, gap_duration_ms: int) -> float:
        """Calculates confidence discount percentage based on gap duration."""
        seconds = gap_duration_ms / 1000.0
        # 5% base + 5% per 30 seconds of outage, max 50% discount
        calculated = 0.05 + (seconds / 30.0) * 0.05
        return round(min(0.50, max(0.05, calculated)), 4)

    def track_sequence_continuity(
        self,
        source_id: str = "",
        sequence_number: int = 0,
        entity_urn: str = "",
        domain: str = "collector",
        observed_epoch_ms: Optional[int] = None,
        source_stream_id: Optional[str] = None,
    ) -> Optional[MissingEventDetectionRecord]:
        """Evaluates source monotonic sequence continuity, logging a gap if numbers skip."""
        sid = source_stream_id or source_id or "default_source"
        now_ms = observed_epoch_ms or int(time.time() * 1000)
        now_iso = datetime.now(timezone.utc).isoformat()
        urn = entity_urn or f"urn:systemmind:stream:{sid}"

        if sid in self._source_sequences:
            prev_seq = self._source_sequences[sid]
            expected_seq = prev_seq + 1
            if sequence_number > expected_seq:
                missing_count = sequence_number - expected_seq
                self._sequence_gaps += 1
                self._total_detections += 1
                self._total_missing_inferred += missing_count

                detection_id = f"medet-seq-{uuid.uuid4().hex[:12]}"
                rec = MissingEventDetectionRecord(
                    detection_id=detection_id,
                    device_id=self.device_id,
                    entity_urn=urn,
                    domain=domain,
                    detection_reason=MissingEventReason.SEQUENCE_GAP,
                    inferred_event_type="TELEMETRY_DROPPED",
                    inferred_epoch_ms=now_ms,
                    expected_seq_number=expected_seq,
                    actual_seq_number=sequence_number,
                    missing_count=missing_count,
                    confidence_score=0.40,
                    status=MissingEventStatus.DETECTED,
                    details={
                        "source_id": sid,
                        "prev_sequence": prev_seq,
                        "skipped_range": f"{expected_seq}..{sequence_number - 1}",
                    },
                    detected_at_iso=now_iso,
                    scan_proves_safe=False,
                )
                self._persist_detection(rec)
                self._source_sequences[sid] = sequence_number
                return rec

        self._source_sequences[sid] = sequence_number
        return None

    def reconcile_unobserved_termination(
        self,
        entity_urn: str,
        domain: str = "process",
        gap_start_epoch_ms: Optional[int] = None,
        gap_end_epoch_ms: Optional[int] = None,
        gap_id: Optional[str] = None,
        spawn_epoch_ms: Optional[int] = None,
        attributes: Optional[Dict[str, Any]] = None,
        last_observed_epoch_ms: Optional[int] = None,
        sweep_completed_epoch_ms: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
        ownership: Optional[ComponentOwnership] = None,
    ) -> Tuple[MissingEventDetectionRecord, SyntheticEventRecord]:
        """Synthesizes an exit event for an entity that terminated unobserved across a collector gap."""
        start_ms = (
            last_observed_epoch_ms
            if last_observed_epoch_ms is not None
            else (gap_start_epoch_ms if gap_start_epoch_ms is not None else 0)
        )
        end_ms = (
            sweep_completed_epoch_ms
            if sweep_completed_epoch_ms is not None
            else (gap_end_epoch_ms if gap_end_epoch_ms is not None else start_ms + 1000)
        )
        eff_ownership = ownership or ComponentOwnership.SYSTEM_MANAGED
        eff_attrs = dict(attributes or {})
        if details:
            eff_attrs.update(details)

        gap_duration = max(1, end_ms - start_ms)
        discount_pct = self.calculate_discount_pct(gap_duration)
        discounted_conf = max(0.1, round(self.base_confidence * (1.0 - discount_pct), 3))

        inferred_exit_epoch = start_ms + (gap_duration // 2)
        inferred_iso = datetime.fromtimestamp(inferred_exit_epoch / 1000.0, timezone.utc).isoformat()
        now_iso = datetime.now(timezone.utc).isoformat()

        # Determine inferred event type from domain
        if domain.lower() in ("proc", "process") or ":proc:" in entity_urn:
            inferred_type = "PROCESS_EXITED"
            sys_type = SystemEventType.PROCESS_EXITED
        elif domain.lower() in ("file", "fs") or ":file:" in entity_urn:
            inferred_type = "FILE_DELETED"
            sys_type = SystemEventType.FILE_DELETED
        elif domain.lower() in ("app", "application") or ":app:" in entity_urn:
            inferred_type = "APPLICATION_REMOVED"
            sys_type = SystemEventType.APPLICATION_UNINSTALLED
        else:
            inferred_type = "ENTITY_TERMINATED"
            sys_type = SystemEventType.CONFIG_MUTATED

        runtime_ms = None
        if spawn_epoch_ms is not None:
            runtime_ms = max(0, inferred_exit_epoch - spawn_epoch_ms)

        payload: Dict[str, Any] = {
            "entity_urn": entity_urn,
            "inferred_reconciliation": True,
            "gap_start_epoch_ms": start_ms,
            "gap_end_epoch_ms": end_ms,
            "exit_epoch_ms": inferred_exit_epoch,
            "confidence_discount_pct": discount_pct,
        }
        if runtime_ms is not None:
            payload["runtime_ms"] = runtime_ms
        if eff_attrs:
            payload.update(eff_attrs)

        detection_id = f"medet-term-{uuid.uuid4().hex[:12]}"
        synthetic_event_id = f"synevt-term-{uuid.uuid4().hex[:12]}"

        detection = MissingEventDetectionRecord(
            detection_id=detection_id,
            device_id=self.device_id,
            entity_urn=entity_urn,
            domain=domain,
            detection_reason=MissingEventReason.UNOBSERVED_TERMINATION,
            inferred_event_type=inferred_type,
            inferred_epoch_ms=inferred_exit_epoch,
            gap_id=gap_id,
            missing_count=1,
            confidence_score=discounted_conf,
            status=MissingEventStatus.RECONCILED,
            details={
                "gap_duration_ms": gap_duration,
                "discount_pct": discount_pct,
                "runtime_ms": runtime_ms,
                "synthetic_event_id": synthetic_event_id,
                **eff_attrs,
            },
            detected_at_iso=now_iso,
            scan_proves_safe=False,
        )

        synthetic_event = SyntheticEventRecord(
            event_id=synthetic_event_id,
            device_id=self.device_id,
            entity_urn=entity_urn,
            event_type=inferred_type,
            timestamp_epoch_ms=inferred_exit_epoch,
            timestamp_iso=inferred_iso,
            payload=payload,
            confidence_score=discounted_conf,
            is_synthetic=True,
            reconciliation_reason=f"Unobserved disappearance during {gap_duration}ms gap",
            component_ownership=eff_ownership,
            scan_proves_safe=False,
        )

        # 1. Commit to append-only ledger
        self.event_store.append_event(
            device_id=self.device_id,
            entity_urn=entity_urn,
            event_type=sys_type,
            payload=payload,
            component_ownership=eff_ownership,
            metadata={"reconciliation": "unobserved_termination", "gap_id": gap_id},
            timestamp_iso=inferred_iso,
            timestamp_epoch_ms=inferred_exit_epoch,
            event_id=synthetic_event_id,
        )

        # 2. Update DigitalTwinGraph: Mark entity stale/terminated
        if self.graph:
            existing = self.graph.get_entity(entity_urn)
            if existing:
                updated_attrs = dict(existing.attributes)
                updated_attrs["is_stale"] = True
                updated_attrs["stale_reason"] = "UNOBSERVED_TERMINATION"
                updated_attrs["exit_epoch_ms"] = inferred_exit_epoch
                if runtime_ms is not None:
                    updated_attrs["runtime_ms"] = runtime_ms
                updated_attrs["confidence_score"] = discounted_conf

                staled_node = TwinEntity(
                    entity_id=existing.entity_id,
                    entity_type=existing.entity_type,
                    ownership=existing.ownership,
                    attributes=updated_attrs,
                    created_at=existing.created_at,
                    updated_at=inferred_iso,
                    provenance_source=f"{existing.provenance_source}+synthetic_reconciliation",
                    is_stale=True,  # STRICT INVARIANT: Must be marked stale
                )
                self.graph.add_entity(staled_node)
            else:
                etype = TwinEntityType.PROCESS if ":proc:" in entity_urn else (
                    TwinEntityType.APPLICATION if ":app:" in entity_urn else TwinEntityType.FILESYSTEM_NODE
                )
                staled_node = TwinEntity(
                    entity_id=entity_urn,
                    entity_type=etype,
                    ownership=eff_ownership,
                    attributes=payload,
                    created_at=inferred_iso,
                    updated_at=inferred_iso,
                    provenance_source="synthetic_reconciliation",
                    is_stale=True,
                )
                self.graph.add_entity(staled_node)

        # 3. Update process lifecycle table if applicable
        if ":proc:" in entity_urn:
            try:
                self.conn.execute(
                    """
                    UPDATE process_lifecycle_events
                    SET exit_epoch_ms = ?, exit_status = 'TERMINATED_INFERRED', runtime_ms = ?
                    WHERE entity_urn = ? AND exit_epoch_ms IS NULL;
                    """,
                    (inferred_exit_epoch, runtime_ms, entity_urn),
                )
                self.conn.commit()
            except sqlite3.OperationalError:
                pass

        # 4. Persist detection record
        self._persist_detection(detection)

        self._unobserved_terms += 1
        self._total_detections += 1
        self._total_missing_inferred += 1
        self._total_discount_accumulated += discount_pct

        return detection, synthetic_event

    def reconcile_unobserved_inception(
        self,
        entity_urn: str,
        domain: str = "process",
        observed_epoch_ms: int = 0,
        event_type: str = "PROCESS_SPAWNED",
        attributes: Optional[Dict[str, Any]] = None,
        gap_id: Optional[str] = None,
        first_observation_event_type: Optional[str] = None,
        collector_sweep_start_epoch_ms: Optional[int] = None,
        details: Optional[Dict[str, Any]] = None,
        ownership: Optional[ComponentOwnership] = None,
    ) -> Tuple[MissingEventDetectionRecord, SyntheticEventRecord]:
        """Synthesizes an inception event for an entity observed alive without prior start event."""
        now_iso = datetime.now(timezone.utc).isoformat()
        inferred_start_epoch = (
            collector_sweep_start_epoch_ms
            if collector_sweep_start_epoch_ms is not None
            else (observed_epoch_ms - 1000)
        )
        inferred_iso = datetime.fromtimestamp(inferred_start_epoch / 1000.0, timezone.utc).isoformat()

        discounted_conf = round(self.base_confidence * 0.80, 3)
        detection_id = f"medet-inc-{uuid.uuid4().hex[:12]}"
        synthetic_event_id = f"synevt-inc-{uuid.uuid4().hex[:12]}"

        eff_ownership = ownership or ComponentOwnership.SYSTEM_MANAGED
        eff_attrs = dict(attributes or {})
        if details:
            eff_attrs.update(details)

        payload: Dict[str, Any] = {
            "entity_urn": entity_urn,
            "inferred_reconciliation": True,
            "inferred_inception": True,
            "start_epoch_ms": inferred_start_epoch,
            "confidence_score": discounted_conf,
        }
        if first_observation_event_type:
            payload["first_observation_event_type"] = first_observation_event_type
        if eff_attrs:
            payload.update(eff_attrs)

        detection = MissingEventDetectionRecord(
            detection_id=detection_id,
            device_id=self.device_id,
            entity_urn=entity_urn,
            domain=domain,
            detection_reason=MissingEventReason.UNOBSERVED_INCEPTION,
            inferred_event_type=event_type,
            inferred_epoch_ms=inferred_start_epoch,
            gap_id=gap_id,
            missing_count=1,
            confidence_score=discounted_conf,
            status=MissingEventStatus.RECONCILED,
            details={
                "reason": "Entity observed active without recorded spawn event",
                "synthetic_event_id": synthetic_event_id,
                **eff_attrs,
            },
            detected_at_iso=now_iso,
            scan_proves_safe=False,
        )

        synthetic_event = SyntheticEventRecord(
            event_id=synthetic_event_id,
            device_id=self.device_id,
            entity_urn=entity_urn,
            event_type=event_type,
            timestamp_epoch_ms=inferred_start_epoch,
            timestamp_iso=inferred_iso,
            payload=payload,
            confidence_score=discounted_conf,
            is_synthetic=True,
            reconciliation_reason="Entity active without prior spawn notification",
            component_ownership=eff_ownership,
            scan_proves_safe=False,
        )

        # 1. Commit to append-only ledger
        sys_type = SystemEventType.PROCESS_SPAWNED if ":proc:" in entity_urn else (
            SystemEventType.FILE_CREATED if ":file:" in entity_urn else SystemEventType.APPLICATION_INSTALLED
        )
        self.event_store.append_event(
            device_id=self.device_id,
            entity_urn=entity_urn,
            event_type=sys_type,
            payload=payload,
            component_ownership=eff_ownership,
            metadata={"reconciliation": "unobserved_inception", "gap_id": gap_id},
            timestamp_iso=inferred_iso,
            timestamp_epoch_ms=inferred_start_epoch,
            event_id=synthetic_event_id,
        )

        # 2. Register in graph if not already present
        if self.graph:
            existing = self.graph.get_entity(entity_urn)
            if not existing:
                etype = TwinEntityType.PROCESS if ":proc:" in entity_urn else (
                    TwinEntityType.APPLICATION if ":app:" in entity_urn else TwinEntityType.FILESYSTEM_NODE
                )
                node = TwinEntity(
                    entity_id=entity_urn,
                    entity_type=etype,
                    ownership=eff_ownership,
                    attributes=payload,
                    created_at=inferred_iso,
                    updated_at=inferred_iso,
                    provenance_source="synthetic_reconciliation",
                    is_stale=False,
                )
                self.graph.add_entity(node)

        # 3. If process, update process_lifecycle_events table
        if ":proc:" in entity_urn:
            try:
                pid = eff_attrs.get("pid", 0)
                ppid = eff_attrs.get("ppid", 1)
                proc_name = eff_attrs.get("name", "inferred_process")
                bin_path = eff_attrs.get("binary_path", "")
                user_name = eff_attrs.get("user_name", "unknown")
                uid = eff_attrs.get("uid", 501)
                self.conn.execute(
                    """
                    INSERT OR IGNORE INTO process_lifecycle_events (
                        event_id, device_id, entity_urn, pid, ppid, process_name,
                        binary_path, user_name, uid, event_type, start_epoch_ms,
                        observed_at_iso, observed_at_epoch_ms, ownership, detection_source, scan_proves_safe
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'SPAWNED_INFERRED', ?, ?, ?, ?, 'SYNTHETIC_RECONCILIATION', 0);
                    """,
                    (
                        synthetic_event_id,
                        self.device_id,
                        entity_urn,
                        pid,
                        ppid,
                        proc_name,
                        bin_path,
                        user_name,
                        uid,
                        inferred_start_epoch,
                        now_iso,
                        inferred_start_epoch,
                        eff_ownership.value,
                    ),
                )
                self.conn.commit()
            except sqlite3.OperationalError:
                pass

        # 4. Persist detection record
        self._persist_detection(detection)

        self._unobserved_inceps += 1
        self._total_detections += 1
        self._total_missing_inferred += 1
        self._total_discount_accumulated += 0.20

        return detection, synthetic_event

    def reconcile_collector_sweep_gap(
        self,
        gap: CollectorGap,
        pre_entities: Sequence[TwinEntity] | Dict[str, TwinEntity],
        post_entities: Sequence[TwinEntity] | Dict[str, TwinEntity],
    ) -> List[Tuple[MissingEventDetectionRecord, SyntheticEventRecord]]:
        """Reconciles entity population changes across a detected collector gap."""
        pre_map: Dict[str, TwinEntity] = (
            {e.entity_id: e for e in pre_entities}
            if isinstance(pre_entities, (list, tuple))
            else dict(pre_entities)
        )
        post_map: Dict[str, TwinEntity] = (
            {e.entity_id: e for e in post_entities}
            if isinstance(post_entities, (list, tuple))
            else dict(post_entities)
        )

        missing_urns = set(pre_map.keys()) - set(post_map.keys())
        spawned_urns = set(post_map.keys()) - set(pre_map.keys())

        results: List[Tuple[MissingEventDetectionRecord, SyntheticEventRecord]] = []

        # 1. Disappeared entities -> unobserved termination
        for urn in sorted(missing_urns):
            pre_e = pre_map[urn]
            spawn_ms = (
                pre_e.attributes.get("start_epoch_ms")
                or pre_e.attributes.get("spawn_epoch_ms")
                or pre_e.attributes.get("created_epoch_ms")
            )
            det, syn = self.reconcile_unobserved_termination(
                entity_urn=urn,
                domain=gap.domain,
                gap_start_epoch_ms=gap.gap_start_epoch_ms,
                gap_end_epoch_ms=gap.gap_end_epoch_ms,
                gap_id=gap.gap_id,
                spawn_epoch_ms=spawn_ms,
                attributes=pre_e.attributes,
                ownership=pre_e.ownership,
            )
            results.append((det, syn))

        # 2. Newly appeared entities across significant gap -> unobserved inception
        for urn in sorted(spawned_urns):
            post_e = post_map[urn]
            det, syn = self.reconcile_unobserved_inception(
                entity_urn=urn,
                domain=gap.domain,
                observed_epoch_ms=gap.gap_end_epoch_ms,
                attributes=post_e.attributes,
                gap_id=gap.gap_id,
                ownership=post_e.ownership,
            )
            results.append((det, syn))

        return results

    def _persist_detection(self, rec: MissingEventDetectionRecord) -> None:
        """Persists detection record to SQLite database."""
        try:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO missing_event_detections (
                    detection_id, device_id, entity_urn, domain, detection_reason,
                    inferred_event_type, inferred_epoch_ms, gap_id, expected_seq_number,
                    actual_seq_number, missing_count, confidence_score, status,
                    details_json, detected_at_iso, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                rec.to_sqlite_params(),
            )
            self.conn.commit()
        except sqlite3.OperationalError:
            pass

    def get_detections(
        self,
        entity_urn: Optional[str] = None,
        domain: Optional[str] = None,
        reason: Optional[MissingEventReason | str] = None,
        limit: int = 100,
    ) -> List[MissingEventDetectionRecord]:
        """Queries detected missing event records."""
        clauses = []
        params: List[Any] = []

        if entity_urn:
            clauses.append("entity_urn = ?")
            params.append(entity_urn)
        if domain:
            clauses.append("domain = ?")
            params.append(domain)
        if reason:
            r_val = reason.value if isinstance(reason, MissingEventReason) else str(reason)
            clauses.append("detection_reason = ?")
            params.append(r_val)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT detection_id, device_id, entity_urn, domain, detection_reason,
                   inferred_event_type, inferred_epoch_ms, gap_id, expected_seq_number,
                   actual_seq_number, missing_count, confidence_score, status,
                   details_json, detected_at_iso, scan_proves_safe
            FROM missing_event_detections
            {where_sql}
            ORDER BY inferred_epoch_ms DESC
            LIMIT ?;
        """
        params.append(limit)

        records: List[MissingEventDetectionRecord] = []
        try:
            cursor = self.conn.execute(sql, params)
            for row in cursor.fetchall():
                records.append(MissingEventDetectionRecord.from_sqlite_row(row))
        except sqlite3.OperationalError:
            pass
        return records

    def get_summary(self) -> MissingEventReconciliationSummary:
        """Returns aggregated summary metrics of missing event detection and reconciliation."""
        avg_discount = (
            round(self._total_discount_accumulated / self._total_detections, 4)
            if self._total_detections > 0
            else 0.0
        )
        mean_conf = round(max(0.1, self.base_confidence * (1.0 - avg_discount)), 4)
        reconciled = self._unobserved_terms + self._unobserved_inceps
        return MissingEventReconciliationSummary(
            total_detections=self._total_detections,
            unobserved_terminations_count=self._unobserved_terms,
            unobserved_inceptions_count=self._unobserved_inceps,
            sequence_gaps_count=self._sequence_gaps,
            total_missing_events_inferred=self._total_missing_inferred,
            average_confidence_discount=avg_discount,
            reconciled_count=reconciled,
            synthetic_events_emitted_count=reconciled,
            mean_confidence_score=mean_conf,
            scan_proves_safe=False,
        )

    def get_reconciliation_summary(self, device_id: Optional[str] = None) -> MissingEventReconciliationSummary:
        """Alias for get_summary for backward and forward compatibility."""
        return self.get_summary()
