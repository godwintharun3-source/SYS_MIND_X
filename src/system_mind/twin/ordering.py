"""Domain models, deduplication, and out-of-order temporal event ingestion for the digital twin."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import sqlite3
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import uuid

from system_mind.core.types import ComponentOwnership
from system_mind.twin.event_store import (
    SystemEventRecord,
    SystemEventStore,
    SystemEventType,
    compute_event_payload_hash,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import TwinEntity, TwinEntityType


class OrderingAnomalyType(str, Enum):
    """Categorical classification of event ingestion anomalies and inversions."""

    EXACT_DUPLICATE_DROPPED = "EXACT_DUPLICATE_DROPPED"
    SEMANTIC_DUPLICATE_CORROBORATED = "SEMANTIC_DUPLICATE_CORROBORATED"
    OUT_OF_ORDER_RETROACTIVE = "OUT_OF_ORDER_RETROACTIVE"
    STATE_INVERSION_PREVENTED = "STATE_INVERSION_PREVENTED"
    COALESCED_BURST = "COALESCED_BURST"
    DANGLING_TERMINATION_RESOLVED = "DANGLING_TERMINATION_RESOLVED"


class IngestionAction(str, Enum):
    """Resolution action performed for an incoming telemetry event."""

    APPLIED_IN_ORDER = "APPLIED_IN_ORDER"
    APPLIED_OUT_OF_ORDER_RETROACTIVE = "APPLIED_OUT_OF_ORDER_RETROACTIVE"
    DROPPED_DUPLICATE = "DROPPED_DUPLICATE"
    CORROBORATED_DUPLICATE = "CORROBORATED_DUPLICATE"
    COALESCED_BURST = "COALESCED_BURST"
    RESOLVED_DANGLING_TERMINATION = "RESOLVED_DANGLING_TERMINATION"


def compute_event_fingerprint(
    entity_urn: str,
    event_type: str,
    event_epoch_ms: int,
    payload_sha256: str,
) -> str:
    """Computes a deterministic SHA-256 fingerprint representing an atomic physical occurrence."""
    raw = f"{entity_urn}:{event_type}:{event_epoch_ms}:{payload_sha256}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IngestionEventEnvelope:
    """Strongly typed input envelope for an observation or system lifecycle event."""

    event_id: str
    device_id: str
    entity_urn: str
    event_type: str
    event_epoch_ms: int
    event_iso: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    component_ownership: ComponentOwnership = ComponentOwnership.SYSTEM_MANAGED
    correlation_id: Optional[str] = None
    causation_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Inviolable charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.entity_urn.startswith("urn:systemmind:"):
            raise ValueError(f"Invalid entity URN: '{self.entity_urn}'. Must start with 'urn:systemmind:'")
        if not self.event_id or not self.event_id.strip():
            raise ValueError("event_id must not be empty")
        if not self.device_id or not self.device_id.strip():
            raise ValueError("device_id must not be empty")
        if self.event_epoch_ms < 0:
            raise ValueError("event_epoch_ms cannot be negative")

    @property
    def payload_sha256(self) -> str:
        """Computes deterministic SHA-256 hash of payload."""
        return compute_event_payload_hash(self.payload)

    @property
    def fingerprint(self) -> str:
        """Derives semantic fingerprint of the event."""
        return compute_event_fingerprint(
            entity_urn=self.entity_urn,
            event_type=self.event_type,
            event_epoch_ms=self.event_epoch_ms,
            payload_sha256=self.payload_sha256,
        )


@dataclass(frozen=True)
class IngestionAnomalyRecord:
    """Record of an out-of-order, duplicate, or state inversion anomaly detected during ingestion."""

    anomaly_id: str
    device_id: str
    event_id: str
    entity_urn: str
    event_type: str
    anomaly_type: OrderingAnomalyType
    event_epoch_ms: int
    high_water_mark_epoch_ms: int
    arrival_epoch_ms: int
    latency_ms: int
    resolution_action: IngestionAction
    details: Dict[str, Any] = field(default_factory=dict)
    detected_at_iso: str = ""
    scan_proves_safe: bool = False  # Inviolable charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.anomaly_id:
            raise ValueError("anomaly_id must not be empty")

    def to_sqlite_params(self) -> tuple[Any, ...]:
        """Serializes record to positional SQLite parameters."""
        return (
            self.anomaly_id,
            self.device_id,
            self.event_id,
            self.entity_urn,
            self.event_type,
            self.anomaly_type.value,
            self.event_epoch_ms,
            self.high_water_mark_epoch_ms,
            self.arrival_epoch_ms,
            self.latency_ms,
            self.resolution_action.value,
            json.dumps(self.details, sort_keys=True),
            self.detected_at_iso,
            0,
        )


@dataclass(frozen=True)
class IngestionResult:
    """Result of an event ingestion operation through the ordering coordinator."""

    event_id: str
    entity_urn: str
    action: IngestionAction
    is_duplicate: bool
    is_out_of_order: bool
    high_water_mark_epoch_ms: int
    sequence_number: Optional[int] = None
    anomaly_record: Optional[IngestionAnomalyRecord] = None
    scan_proves_safe: bool = False  # Inviolable charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")


@dataclass(frozen=True)
class OrderingStatistics:
    """Summary metrics of processed, reordered, and deduplicated event streams."""

    total_events_processed: int
    in_order_count: int
    out_of_order_count: int
    exact_duplicates_count: int
    semantic_duplicates_count: int
    inversions_prevented_count: int
    coalesced_bursts_count: int
    dangling_resolved_count: int
    scan_proves_safe: bool = False  # Inviolable charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")


class TemporalEventIngestionCoordinator:
    """Coordinates event ingestion, ensuring idempotency, deduplication, and monotonicity."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        device_id: str = "default-device",
        graph: Optional[DigitalTwinGraph] = None,
        dedup_jitter_window_ms: int = 500,
        burst_coalesce_window_ms: int = 100,
    ) -> None:
        self.conn = conn
        self.device_id = device_id
        self.graph = graph
        self.event_store = SystemEventStore(conn)
        self.dedup_jitter_window_ms = dedup_jitter_window_ms
        self.burst_coalesce_window_ms = burst_coalesce_window_ms

        # In-memory fast state caches
        self._high_water_marks: Dict[str, int] = {}
        self._seen_event_ids: Set[str] = set()
        self._dedup_cache: Dict[str, Dict[str, Any]] = {}
        self._pending_terminations: Dict[str, Dict[str, Any]] = {}

        # Metric counters
        self._total_processed: int = 0
        self._in_order_count: int = 0
        self._out_of_order_count: int = 0
        self._exact_dups_count: int = 0
        self._semantic_dups_count: int = 0
        self._inversions_prevented: int = 0
        self._coalesced_bursts: int = 0
        self._dangling_resolved: int = 0

        self._warm_caches_from_db()

    def _warm_caches_from_db(self) -> None:
        """Initializes high-water marks and seen event IDs from existing SQLite database state."""
        try:
            # Warm seen event IDs
            cursor = self.conn.execute("SELECT event_id FROM system_events LIMIT 50000;")
            for (eid,) in cursor.fetchall():
                self._seen_event_ids.add(eid)

            # Warm high-water marks per entity
            cursor = self.conn.execute(
                """
                SELECT entity_urn, MAX(timestamp_epoch_ms)
                FROM system_events
                GROUP BY entity_urn;
                """
            )
            for urn, max_epoch in cursor.fetchall():
                if urn and max_epoch is not None:
                    self._high_water_marks[urn] = int(max_epoch)

            # Warm deduplication cache
            cursor = self.conn.execute(
                """
                SELECT fingerprint_sha256, event_id, entity_urn, event_type,
                       event_epoch_ms, first_seen_epoch_ms, last_seen_epoch_ms, occurrence_count
                FROM event_deduplication_cache
                LIMIT 50000;
                """
            )
            for row in cursor.fetchall():
                fp, eid, urn, etype, evt_ms, first_ms, last_ms, cnt = row
                self._dedup_cache[fp] = {
                    "event_id": eid,
                    "entity_urn": urn,
                    "event_type": etype,
                    "event_epoch_ms": evt_ms,
                    "first_seen_epoch_ms": first_ms,
                    "last_seen_epoch_ms": last_ms,
                    "occurrence_count": cnt,
                }
        except sqlite3.OperationalError:
            # Tables might not be initialized yet in memory
            pass

    def get_high_water_mark(self, entity_urn: str) -> int:
        """Returns the highest observed event timestamp for the given entity URN, or 0 if unseen."""
        return self._high_water_marks.get(entity_urn, 0)

    def ingest_event(self, envelope: IngestionEventEnvelope) -> IngestionResult:
        """Processes an incoming telemetry event through deduplication and ordering pipelines."""
        self._total_processed += 1
        now_epoch = int(time.time() * 1000)
        now_iso = datetime.now(timezone.utc).isoformat()
        latency_ms = now_epoch - envelope.event_epoch_ms

        fp = envelope.fingerprint
        hwm = self.get_high_water_mark(envelope.entity_urn)

        # -------------------------------------------------------------
        # 1. EXACT DUPLICATE CHECK (Same event_id)
        # -------------------------------------------------------------
        if envelope.event_id in self._seen_event_ids:
            self._exact_dups_count += 1
            anomaly = IngestionAnomalyRecord(
                anomaly_id=f"anom-{uuid.uuid4().hex[:12]}",
                device_id=envelope.device_id,
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                event_type=envelope.event_type,
                anomaly_type=OrderingAnomalyType.EXACT_DUPLICATE_DROPPED,
                event_epoch_ms=envelope.event_epoch_ms,
                high_water_mark_epoch_ms=hwm,
                arrival_epoch_ms=now_epoch,
                latency_ms=latency_ms,
                resolution_action=IngestionAction.DROPPED_DUPLICATE,
                details={"reason": "Exact event_id already ingested", "fingerprint": fp},
                detected_at_iso=now_iso,
                scan_proves_safe=False,
            )
            self._persist_anomaly(anomaly)
            return IngestionResult(
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                action=IngestionAction.DROPPED_DUPLICATE,
                is_duplicate=True,
                is_out_of_order=False,
                high_water_mark_epoch_ms=hwm,
                sequence_number=None,
                anomaly_record=anomaly,
                scan_proves_safe=False,
            )

        # -------------------------------------------------------------
        # 2. SEMANTIC DUPLICATE CHECK (Same entity, type, timestamp, payload)
        # -------------------------------------------------------------
        if fp in self._dedup_cache:
            entry = self._dedup_cache[fp]
            entry["occurrence_count"] += 1
            entry["last_seen_epoch_ms"] = now_epoch
            self._semantic_dups_count += 1
            self._update_dedup_cache_in_db(fp, now_epoch, entry["occurrence_count"])

            anomaly = IngestionAnomalyRecord(
                anomaly_id=f"anom-{uuid.uuid4().hex[:12]}",
                device_id=envelope.device_id,
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                event_type=envelope.event_type,
                anomaly_type=OrderingAnomalyType.SEMANTIC_DUPLICATE_CORROBORATED,
                event_epoch_ms=envelope.event_epoch_ms,
                high_water_mark_epoch_ms=hwm,
                arrival_epoch_ms=now_epoch,
                latency_ms=latency_ms,
                resolution_action=IngestionAction.CORROBORATED_DUPLICATE,
                details={
                    "original_event_id": entry["event_id"],
                    "occurrence_count": entry["occurrence_count"],
                    "fingerprint": fp,
                },
                detected_at_iso=now_iso,
                scan_proves_safe=False,
            )
            self._persist_anomaly(anomaly)
            return IngestionResult(
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                action=IngestionAction.CORROBORATED_DUPLICATE,
                is_duplicate=True,
                is_out_of_order=False,
                high_water_mark_epoch_ms=hwm,
                sequence_number=None,
                anomaly_record=anomaly,
                scan_proves_safe=False,
            )

        # -------------------------------------------------------------
        # 3. BURST COALESCING CHECK (Rapid consecutive identical mutations)
        # -------------------------------------------------------------
        is_burst = False
        if envelope.event_type in ("FILE_MODIFIED", "SERVICE_STATE_CHANGED", "NETWORK_INTERFACE_STATE"):
            for existing_fp, item in self._dedup_cache.items():
                if (
                    item["entity_urn"] == envelope.entity_urn
                    and item["event_type"] == envelope.event_type
                    and abs(envelope.event_epoch_ms - item["event_epoch_ms"]) <= self.burst_coalesce_window_ms
                ):
                    is_burst = True
                    break

        if is_burst:
            self._coalesced_bursts += 1
            anomaly = IngestionAnomalyRecord(
                anomaly_id=f"anom-{uuid.uuid4().hex[:12]}",
                device_id=envelope.device_id,
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                event_type=envelope.event_type,
                anomaly_type=OrderingAnomalyType.COALESCED_BURST,
                event_epoch_ms=envelope.event_epoch_ms,
                high_water_mark_epoch_ms=hwm,
                arrival_epoch_ms=now_epoch,
                latency_ms=latency_ms,
                resolution_action=IngestionAction.COALESCED_BURST,
                details={"window_ms": self.burst_coalesce_window_ms},
                detected_at_iso=now_iso,
                scan_proves_safe=False,
            )
            self._persist_anomaly(anomaly)
            # Append to ledger for forensic completeness but mark coalesced
            rec = self._append_to_ledger(envelope)
            self._record_seen_and_cache(envelope, fp, now_epoch)
            return IngestionResult(
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                action=IngestionAction.COALESCED_BURST,
                is_duplicate=True,
                is_out_of_order=False,
                high_water_mark_epoch_ms=hwm,
                sequence_number=rec.sequence_number,
                anomaly_record=anomaly,
                scan_proves_safe=False,
            )

        # -------------------------------------------------------------
        # 4. ORDERING CHECK AGAINST HIGH-WATER MARK
        # -------------------------------------------------------------
        is_out_of_order = hwm > 0 and envelope.event_epoch_ms < hwm

        if not is_out_of_order:
            # ---------------------------------------------------------
            # IN-ORDER ARRIVAL (or First Event Seen)
            # ---------------------------------------------------------
            self._in_order_count += 1
            self._high_water_marks[envelope.entity_urn] = max(hwm, envelope.event_epoch_ms)
            rec = self._append_to_ledger(envelope)
            self._record_seen_and_cache(envelope, fp, now_epoch)

            # Apply mutation to in-memory graph
            self._apply_in_order_to_graph(envelope)

            # If this is a termination event, track in pending terminations
            if self._is_termination_event(envelope.event_type):
                self._pending_terminations[envelope.entity_urn] = {
                    "termination_event_id": envelope.event_id,
                    "event_type": envelope.event_type,
                    "exit_epoch_ms": envelope.event_epoch_ms,
                    "exit_payload": envelope.payload,
                }

            return IngestionResult(
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                action=IngestionAction.APPLIED_IN_ORDER,
                is_duplicate=False,
                is_out_of_order=False,
                high_water_mark_epoch_ms=self._high_water_marks[envelope.entity_urn],
                sequence_number=rec.sequence_number,
                anomaly_record=None,
                scan_proves_safe=False,
            )

        else:
            # ---------------------------------------------------------
            # OUT-OF-ORDER (OOO) ARRIVAL
            # ---------------------------------------------------------
            self._out_of_order_count += 1

            # Append to append-only ledger so history is mathematically preserved
            rec = self._append_to_ledger(envelope)
            self._record_seen_and_cache(envelope, fp, now_epoch)

            # Check if this resolves a dangling inception for an already-terminated entity
            is_dangling_inception = False
            if self._is_inception_event(envelope.event_type):
                if envelope.entity_urn in self._pending_terminations:
                    is_dangling_inception = True
                elif self.graph and self.graph.get_entity(envelope.entity_urn):
                    node = self.graph.get_entity(envelope.entity_urn)
                    if node and node.is_stale:
                        is_dangling_inception = True

            if is_dangling_inception:
                # RETROACTIVE BACKFILL: Merge inception attributes into terminated entity
                self._dangling_resolved += 1
                self._apply_retroactive_inception(envelope)
                action = IngestionAction.RESOLVED_DANGLING_TERMINATION
                anom_type = OrderingAnomalyType.DANGLING_TERMINATION_RESOLVED
            else:
                # STATE INVERSION PREVENTED: Do NOT let older event regress current active graph node!
                self._inversions_prevented += 1
                action = IngestionAction.APPLIED_OUT_OF_ORDER_RETROACTIVE
                anom_type = OrderingAnomalyType.STATE_INVERSION_PREVENTED

            anomaly = IngestionAnomalyRecord(
                anomaly_id=f"anom-{uuid.uuid4().hex[:12]}",
                device_id=envelope.device_id,
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                event_type=envelope.event_type,
                anomaly_type=anom_type,
                event_epoch_ms=envelope.event_epoch_ms,
                high_water_mark_epoch_ms=hwm,
                arrival_epoch_ms=now_epoch,
                latency_ms=latency_ms,
                resolution_action=action,
                details={
                    "delta_ms_behind_hwm": hwm - envelope.event_epoch_ms,
                    "resolution": "State inversion prevented; active graph state protected",
                },
                detected_at_iso=now_iso,
                scan_proves_safe=False,
            )
            self._persist_anomaly(anomaly)

            return IngestionResult(
                event_id=envelope.event_id,
                entity_urn=envelope.entity_urn,
                action=action,
                is_duplicate=False,
                is_out_of_order=True,
                high_water_mark_epoch_ms=hwm,
                sequence_number=rec.sequence_number,
                anomaly_record=anomaly,
                scan_proves_safe=False,
            )

    def ingest_batch(self, envelopes: Sequence[IngestionEventEnvelope]) -> List[IngestionResult]:
        """Ingests a sequence of event envelopes."""
        return [self.ingest_event(env) for env in envelopes]

    # -----------------------------------------------------------------
    # Private Helper Routines
    # -----------------------------------------------------------------

    @staticmethod
    def _is_inception_event(event_type: str) -> bool:
        """Determines if the event represents an entity inception / creation / spawn."""
        et = event_type.upper()
        return "SPAWN" in et or "START" in et or "CREATE" in et or "INSTALL" in et or "LAUNCH" in et

    @staticmethod
    def _is_termination_event(event_type: str) -> bool:
        """Determines if the event represents an entity exit / deletion / termination."""
        et = event_type.upper()
        return "EXIT" in et or "DELETE" in et or "UNINSTALL" in et or "TERMINAT" in et or "CRASH" in et

    def _append_to_ledger(self, envelope: IngestionEventEnvelope) -> SystemEventRecord:
        """Appends the event to the cryptographically chained append-only ledger."""
        iso = envelope.event_iso or datetime.fromtimestamp(
            envelope.event_epoch_ms / 1000.0, timezone.utc
        ).isoformat()
        return self.event_store.append_event(
            device_id=envelope.device_id,
            entity_urn=envelope.entity_urn,
            event_type=envelope.event_type,
            payload=envelope.payload,
            component_ownership=envelope.component_ownership,
            correlation_id=envelope.correlation_id,
            causation_id=envelope.causation_id,
            metadata=envelope.metadata,
            timestamp_iso=iso,
            timestamp_epoch_ms=envelope.event_epoch_ms,
            event_id=envelope.event_id,
        )

    def _record_seen_and_cache(
        self,
        envelope: IngestionEventEnvelope,
        fingerprint: str,
        now_epoch: int,
    ) -> None:
        """Records the event in in-memory sets and persistent deduplication cache."""
        self._seen_event_ids.add(envelope.event_id)
        self._dedup_cache[fingerprint] = {
            "event_id": envelope.event_id,
            "entity_urn": envelope.entity_urn,
            "event_type": envelope.event_type,
            "event_epoch_ms": envelope.event_epoch_ms,
            "first_seen_epoch_ms": now_epoch,
            "last_seen_epoch_ms": now_epoch,
            "occurrence_count": 1,
        }
        try:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO event_deduplication_cache (
                    fingerprint_sha256, event_id, entity_urn, event_type,
                    event_epoch_ms, first_seen_epoch_ms, last_seen_epoch_ms,
                    occurrence_count, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0);
                """,
                (
                    fingerprint,
                    envelope.event_id,
                    envelope.entity_urn,
                    envelope.event_type,
                    envelope.event_epoch_ms,
                    now_epoch,
                    now_epoch,
                ),
            )
            self.conn.commit()
        except sqlite3.OperationalError:
            pass

    def _update_dedup_cache_in_db(self, fingerprint: str, now_epoch: int, count: int) -> None:
        """Updates occurrence count and last seen epoch in SQLite deduplication cache."""
        try:
            self.conn.execute(
                """
                UPDATE event_deduplication_cache
                SET last_seen_epoch_ms = ?, occurrence_count = ?
                WHERE fingerprint_sha256 = ?;
                """,
                (now_epoch, count, fingerprint),
            )
            self.conn.commit()
        except sqlite3.OperationalError:
            pass

    def _persist_anomaly(self, anomaly: IngestionAnomalyRecord) -> None:
        """Persists detected anomaly record into SQLite event_ingestion_anomalies."""
        try:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO event_ingestion_anomalies (
                    anomaly_id, device_id, event_id, entity_urn, event_type,
                    anomaly_type, event_epoch_ms, high_water_mark_epoch_ms,
                    arrival_epoch_ms, latency_ms, resolution_action,
                    details_json, detected_at_iso, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                anomaly.to_sqlite_params(),
            )
            self.conn.commit()
        except sqlite3.OperationalError:
            pass

    def _apply_in_order_to_graph(self, envelope: IngestionEventEnvelope) -> None:
        """Applies an in-order state mutation to the digital twin graph."""
        if not self.graph:
            return

        is_term = self._is_termination_event(envelope.event_type)
        existing = self.graph.get_entity(envelope.entity_urn)

        attrs = dict(envelope.payload)
        if is_term:
            attrs["exit_epoch_ms"] = envelope.event_epoch_ms
            attrs["stale_reason"] = envelope.event_type

        if existing:
            updated_attrs = dict(existing.attributes)
            updated_attrs.update(attrs)
            node = TwinEntity(
                entity_id=existing.entity_id,
                entity_type=existing.entity_type,
                ownership=envelope.component_ownership,
                attributes=updated_attrs,
                created_at=existing.created_at,
                updated_at=envelope.event_iso or datetime.now(timezone.utc).isoformat(),
                provenance_source=f"ordering:{envelope.event_type.lower()}",
                is_stale=is_term,
            )
            self.graph.add_entity(node)
        else:
            # Map URN domain to entity type
            etype = TwinEntityType.PROCESS if ":proc:" in envelope.entity_urn else (
                TwinEntityType.APPLICATION if ":app:" in envelope.entity_urn else (
                    TwinEntityType.FILESYSTEM_NODE if ":file:" in envelope.entity_urn else TwinEntityType.HOST
                )
            )
            node = TwinEntity(
                entity_id=envelope.entity_urn,
                entity_type=etype,
                ownership=envelope.component_ownership,
                attributes=attrs,
                created_at=envelope.event_iso or datetime.now(timezone.utc).isoformat(),
                updated_at=envelope.event_iso or datetime.now(timezone.utc).isoformat(),
                provenance_source=f"ordering:{envelope.event_type.lower()}",
                is_stale=is_term,
            )
            self.graph.add_entity(node)

    def _apply_retroactive_inception(self, envelope: IngestionEventEnvelope) -> None:
        """Retroactively merges inception metadata into an already terminated entity."""
        if not self.graph:
            return

        existing = self.graph.get_entity(envelope.entity_urn)
        if existing:
            # Keep terminal state! Do NOT set is_stale=False
            updated_attrs = dict(existing.attributes)
            # Add inception details that were missing
            for k, v in envelope.payload.items():
                if k not in updated_attrs or updated_attrs[k] is None:
                    updated_attrs[k] = v

            updated_attrs["start_epoch_ms"] = envelope.event_epoch_ms
            if "exit_epoch_ms" in updated_attrs and updated_attrs["exit_epoch_ms"] is not None:
                updated_attrs["runtime_ms"] = max(
                    0, updated_attrs["exit_epoch_ms"] - envelope.event_epoch_ms
                )

            updated_node = TwinEntity(
                entity_id=existing.entity_id,
                entity_type=existing.entity_type,
                ownership=existing.ownership,
                attributes=updated_attrs,
                created_at=envelope.event_iso or existing.created_at,
                updated_at=existing.updated_at,
                provenance_source=f"{existing.provenance_source}+retro_inception",
                is_stale=True,  # STRICT INVARIANT: Node remains terminal
            )
            self.graph.add_entity(updated_node)

    # -----------------------------------------------------------------
    # Query & Maintenance Methods
    # -----------------------------------------------------------------

    def get_anomalies(
        self,
        device_id: Optional[str] = None,
        entity_urn: Optional[str] = None,
        anomaly_type: Optional[OrderingAnomalyType | str] = None,
        limit: int = 100,
    ) -> List[IngestionAnomalyRecord]:
        """Queries detected ordering, duplicate, and state inversion anomalies."""
        clauses = []
        params: List[Any] = []

        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        if entity_urn:
            clauses.append("entity_urn = ?")
            params.append(entity_urn)
        if anomaly_type:
            at_val = anomaly_type.value if isinstance(anomaly_type, OrderingAnomalyType) else str(anomaly_type)
            clauses.append("anomaly_type = ?")
            params.append(at_val)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT anomaly_id, device_id, event_id, entity_urn, event_type,
                   anomaly_type, event_epoch_ms, high_water_mark_epoch_ms,
                   arrival_epoch_ms, latency_ms, resolution_action, details_json,
                   detected_at_iso, scan_proves_safe
            FROM event_ingestion_anomalies
            {where_sql}
            ORDER BY arrival_epoch_ms DESC
            LIMIT ?;
        """
        params.append(limit)

        records: List[IngestionAnomalyRecord] = []
        try:
            cursor = self.conn.execute(sql, params)
            for row in cursor.fetchall():
                records.append(
                    IngestionAnomalyRecord(
                        anomaly_id=row[0],
                        device_id=row[1],
                        event_id=row[2],
                        entity_urn=row[3],
                        event_type=row[4],
                        anomaly_type=OrderingAnomalyType(row[5]),
                        event_epoch_ms=row[6],
                        high_water_mark_epoch_ms=row[7],
                        arrival_epoch_ms=row[8],
                        latency_ms=row[9],
                        resolution_action=IngestionAction(row[10]),
                        details=json.loads(row[11]),
                        detected_at_iso=row[12],
                        scan_proves_safe=bool(row[13]),
                    )
                )
        except sqlite3.OperationalError:
            pass

        return records

    def get_statistics(self) -> OrderingStatistics:
        """Returns aggregated telemetry processing and anomaly metrics."""
        return OrderingStatistics(
            total_events_processed=self._total_processed,
            in_order_count=self._in_order_count,
            out_of_order_count=self._out_of_order_count,
            exact_duplicates_count=self._exact_dups_count,
            semantic_duplicates_count=self._semantic_dups_count,
            inversions_prevented_count=self._inversions_prevented,
            coalesced_bursts_count=self._coalesced_bursts,
            dangling_resolved_count=self._dangling_resolved,
            scan_proves_safe=False,
        )

    def purge_dedup_cache(self, older_than_epoch_ms: int) -> int:
        """Removes entries from the deduplication cache older than the specified epoch millisecond."""
        to_del = [
            fp for fp, item in self._dedup_cache.items()
            if item["last_seen_epoch_ms"] < older_than_epoch_ms
        ]
        for fp in to_del:
            del self._dedup_cache[fp]

        try:
            cursor = self.conn.execute(
                "DELETE FROM event_deduplication_cache WHERE last_seen_epoch_ms < ?;",
                (older_than_epoch_ms,),
            )
            self.conn.commit()
            return cursor.rowcount
        except sqlite3.OperationalError:
            return len(to_del)
