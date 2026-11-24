"""Historical timeline query engine, multi-dimensional filters, and event normalization for the Digital Twin.

Enforces:
- INV-TIMELINE-01: Unified multi-source event normalization across system, process, app, and file lifecycles
- INV-TIMELINE-02: Monotonic chronological ordering and dual-clock anchoring (ISO 8601 UTC + Unix epoch ms)
- INV-TIMELINE-03: Multi-dimensional composable filtering (time, category, type, identity, path, ownership, confidence)
- INV-TIMELINE-04: Forensic window reconstruction (T_center +/- W)
- INV-TIMELINE-05: Universal 'Scan != Safe' Invariant (SC-03)
- INV-TIMELINE-06: Component ownership preservation (SC-02)
- INV-TIMELINE-07: Privacy perimeter protection and secret redaction (SC-04)
- INV-TIMELINE-08: Zero ambient shell authority (SC-01)
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from system_mind.core.types import ComponentOwnership

logger = logging.getLogger(__name__)

# Sensitive key patterns to scrub from timeline details (SC-04)
SENSITIVE_KEY_PATTERNS = [
    re.compile(r"pass(word)?", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"token", re.IGNORECASE),
    re.compile(r"key", re.IGNORECASE),
    re.compile(r"auth", re.IGNORECASE),
    re.compile(r"bearer", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
    re.compile(r"private", re.IGNORECASE),
]

REDACTED_PLACEHOLDER = "[REDACTED_CREDENTIAL]"


def redact_sensitive_dict(data: Any) -> Any:
    """Recursively redacts sensitive keys and values from dictionary/list payloads (SC-04)."""
    if isinstance(data, dict):
        scrubbed: Dict[str, Any] = {}
        for k, v in data.items():
            if any(pattern.search(str(k)) for pattern in SENSITIVE_KEY_PATTERNS):
                scrubbed[k] = REDACTED_PLACEHOLDER
            else:
                scrubbed[k] = redact_sensitive_dict(v)
        return scrubbed
    elif isinstance(data, list):
        return [redact_sensitive_dict(item) for item in data]
    return data


class TimelineCategory(str, Enum):
    """Broad categories for historical timeline events."""

    PROCESS = "PROCESS"
    APPLICATION = "APPLICATION"
    FILESYSTEM = "FILESYSTEM"
    SYSTEM = "SYSTEM"
    HARDWARE = "HARDWARE"
    SECURITY = "SECURITY"


@dataclass(frozen=True)
class TimelineFilter:
    """Multi-dimensional composable filter specification for historical timeline queries.

    All filter constraints are combined conjunctively (AND).
    """

    start_epoch_ms: Optional[int] = None
    end_epoch_ms: Optional[int] = None
    device_id: Optional[str] = None
    categories: Optional[List[TimelineCategory | str]] = None
    event_types: Optional[List[str]] = None
    entity_urn: Optional[str] = None
    entity_urn_prefix: Optional[str] = None
    app_urn: Optional[str] = None
    process_pid: Optional[int] = None
    path_prefix: Optional[str] = None
    ownership: Optional[ComponentOwnership | str] = None
    min_confidence_score: Optional[float] = None
    confidence_tier: Optional[str] = None
    search_term: Optional[str] = None
    limit: int = 100
    offset: int = 0
    ascending: bool = False  # False = DESC (newest first); True = ASC (oldest first)

    def __post_init__(self) -> None:
        """Validates filter parameters and bounds."""
        if self.limit < 1 or self.limit > 10000:
            raise ValueError(f"Limit must be between 1 and 10,000; received {self.limit}")
        if self.offset < 0:
            raise ValueError(f"Offset cannot be negative; received {self.offset}")
        if self.min_confidence_score is not None:
            if not (0.0 <= self.min_confidence_score <= 1.0):
                raise ValueError(
                    f"min_confidence_score must be in [0.0, 1.0]; received {self.min_confidence_score}"
                )
        if (
            self.start_epoch_ms is not None
            and self.end_epoch_ms is not None
            and self.start_epoch_ms > self.end_epoch_ms
        ):
            raise ValueError(
                f"start_epoch_ms ({self.start_epoch_ms}) cannot be greater than end_epoch_ms ({self.end_epoch_ms})"
            )


@dataclass(frozen=True)
class TimelineEvent:
    """Unified strongly-typed historical timeline event entry.

    Normalizes events across system, process, application, and filesystem lifecycle domains.
    """

    timeline_id: str
    source_table: str
    device_id: str
    entity_urn: str
    category: str
    event_type: str
    timestamp_iso: str
    timestamp_epoch_ms: int
    component_ownership: str
    summary: str
    primary_identifier: str = ""
    related_urn: Optional[str] = None
    confidence_score: float = 0.90
    confidence_tier: str = "SUBSYSTEM_VERIFIED"
    details: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        """Enforces schema integrity and non-negotiable charter invariants."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must always be False.")
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"Confidence score {self.confidence_score} must be within [0.0, 1.0]")
        if not self.timeline_id:
            raise ValueError("timeline_id cannot be empty.")
        if not self.entity_urn:
            raise ValueError("entity_urn cannot be empty.")

    def to_dict(self) -> Dict[str, Any]:
        """Serializes timeline event to dictionary with sanitized details."""
        return {
            "timeline_id": self.timeline_id,
            "source_table": self.source_table,
            "device_id": self.device_id,
            "entity_urn": self.entity_urn,
            "category": self.category,
            "event_type": self.event_type,
            "timestamp_iso": self.timestamp_iso,
            "timestamp_epoch_ms": self.timestamp_epoch_ms,
            "component_ownership": self.component_ownership,
            "summary": self.summary,
            "primary_identifier": self.primary_identifier,
            "related_urn": self.related_urn,
            "confidence_score": self.confidence_score,
            "confidence_tier": self.confidence_tier,
            "details": redact_sensitive_dict(self.details),
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_sqlite_row(cls, row: Union[sqlite3.Row, Dict[str, Any], tuple[Any, ...]]) -> TimelineEvent:
        """Constructs a validated TimelineEvent from an SQLite query row or dictionary."""
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            d = dict(row)
            details_raw = d.get("details_json", "{}")
            details: Dict[str, Any] = {}
            if isinstance(details_raw, str):
                try:
                    details = json.loads(details_raw) if details_raw else {}
                except Exception:
                    details = {}
            elif isinstance(details_raw, dict):
                details = details_raw

            return cls(
                timeline_id=str(d.get("timeline_id", "")),
                source_table=str(d.get("source_table", "")),
                device_id=str(d.get("device_id", "")),
                entity_urn=str(d.get("entity_urn", "")),
                category=str(d.get("category", "")),
                event_type=str(d.get("event_type", "")),
                timestamp_iso=str(d.get("timestamp_iso", "")),
                timestamp_epoch_ms=int(d.get("timestamp_epoch_ms", 0)),
                component_ownership=str(d.get("component_ownership", "SYSTEM_MANAGED")),
                summary=str(d.get("summary", "")),
                primary_identifier=str(d.get("primary_identifier", "")),
                related_urn=str(d.get("related_urn", "")) if d.get("related_urn") else None,
                confidence_score=float(d.get("confidence_score", 0.90)),
                confidence_tier=str(d.get("confidence_tier", "SUBSYSTEM_VERIFIED")),
                details=details,
                scan_proves_safe=bool(d.get("scan_proves_safe", False)),
            )
        else:
            # Tuple fallback based on v_historical_timeline column ordering
            details_str = row[14] if len(row) > 14 and row[14] else "{}"
            try:
                details = json.loads(details_str) if isinstance(details_str, str) else details_str
            except Exception:
                details = {}

            return cls(
                timeline_id=str(row[0]),
                source_table=str(row[1]),
                device_id=str(row[2]),
                entity_urn=str(row[3]),
                category=str(row[4]),
                event_type=str(row[5]),
                timestamp_iso=str(row[6]),
                timestamp_epoch_ms=int(row[7]),
                component_ownership=str(row[8]),
                summary=str(row[9]),
                primary_identifier=str(row[10]) if row[10] else "",
                related_urn=str(row[11]) if row[11] else None,
                confidence_score=float(row[12]) if row[12] is not None else 0.90,
                confidence_tier=str(row[13]) if row[13] else "SUBSYSTEM_VERIFIED",
                details=details,
                scan_proves_safe=bool(row[15]) if len(row) > 15 else False,
            )


@dataclass(frozen=True)
class TimelineQueryResult:
    """Result container for historical timeline queries."""

    events: List[TimelineEvent]
    total_count: int
    filter_applied: Dict[str, Any]
    earliest_epoch_ms: Optional[int] = None
    latest_epoch_ms: Optional[int] = None
    category_counts: Dict[str, int] = field(default_factory=dict)
    ownership_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "events": [e.to_dict() for e in self.events],
            "total_count": self.total_count,
            "filter_applied": self.filter_applied,
            "earliest_epoch_ms": self.earliest_epoch_ms,
            "latest_epoch_ms": self.latest_epoch_ms,
            "category_counts": self.category_counts,
            "ownership_counts": self.ownership_counts,
        }


@dataclass(frozen=True)
class TimelineStatistics:
    """Aggregated analytical statistics across a timeline scope."""

    device_id: Optional[str]
    total_events: int
    category_distribution: Dict[str, int]
    event_type_distribution: Dict[str, int]
    ownership_distribution: Dict[str, int]
    earliest_epoch_ms: Optional[int]
    latest_epoch_ms: Optional[int]
    time_span_seconds: float
    events_per_minute: float
    top_active_entities: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "total_events": self.total_events,
            "category_distribution": self.category_distribution,
            "event_type_distribution": self.event_type_distribution,
            "ownership_distribution": self.ownership_distribution,
            "earliest_epoch_ms": self.earliest_epoch_ms,
            "latest_epoch_ms": self.latest_epoch_ms,
            "time_span_seconds": self.time_span_seconds,
            "events_per_minute": self.events_per_minute,
            "top_active_entities": self.top_active_entities,
        }


class TimelineQueryEngine:
    """Historical timeline query engine providing multi-dimensional filtering and forensic windowing.

    Executes parameterized SQL queries against v_historical_timeline without shell invocation (SC-01).
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _build_where_clause(
        self, filter_spec: TimelineFilter
    ) -> Tuple[str, List[Any], Dict[str, Any]]:
        """Constructs parameterized WHERE conditions from a TimelineFilter specification."""
        conditions: List[str] = []
        params: List[Any] = []
        filter_dict: Dict[str, Any] = {}

        if filter_spec.start_epoch_ms is not None:
            conditions.append("timestamp_epoch_ms >= ?")
            params.append(filter_spec.start_epoch_ms)
            filter_dict["start_epoch_ms"] = filter_spec.start_epoch_ms

        if filter_spec.end_epoch_ms is not None:
            conditions.append("timestamp_epoch_ms <= ?")
            params.append(filter_spec.end_epoch_ms)
            filter_dict["end_epoch_ms"] = filter_spec.end_epoch_ms

        if filter_spec.device_id is not None:
            conditions.append("device_id = ?")
            params.append(filter_spec.device_id)
            filter_dict["device_id"] = filter_spec.device_id

        if filter_spec.categories:
            cat_values = [
                c.value if isinstance(c, TimelineCategory) else str(c)
                for c in filter_spec.categories
            ]
            placeholders = ", ".join("?" for _ in cat_values)
            conditions.append(f"category IN ({placeholders})")
            params.extend(cat_values)
            filter_dict["categories"] = cat_values

        if filter_spec.event_types:
            placeholders = ", ".join("?" for _ in filter_spec.event_types)
            conditions.append(f"event_type IN ({placeholders})")
            params.extend(filter_spec.event_types)
            filter_dict["event_types"] = filter_spec.event_types

        if filter_spec.entity_urn is not None:
            conditions.append("(entity_urn = ? OR related_urn = ?)")
            params.extend([filter_spec.entity_urn, filter_spec.entity_urn])
            filter_dict["entity_urn"] = filter_spec.entity_urn

        if filter_spec.entity_urn_prefix is not None:
            conditions.append("entity_urn LIKE ?")
            params.append(f"{filter_spec.entity_urn_prefix}%")
            filter_dict["entity_urn_prefix"] = filter_spec.entity_urn_prefix

        if filter_spec.app_urn is not None:
            conditions.append("(related_urn = ? OR entity_urn = ?)")
            params.extend([filter_spec.app_urn, filter_spec.app_urn])
            filter_dict["app_urn"] = filter_spec.app_urn

        if filter_spec.process_pid is not None:
            conditions.append("(category = 'PROCESS' AND primary_identifier = ?)")
            params.append(str(filter_spec.process_pid))
            filter_dict["process_pid"] = filter_spec.process_pid

        if filter_spec.path_prefix is not None:
            conditions.append("(category = 'FILESYSTEM' AND primary_identifier LIKE ?)")
            params.append(f"{filter_spec.path_prefix}%")
            filter_dict["path_prefix"] = filter_spec.path_prefix

        if filter_spec.ownership is not None:
            own_val = (
                filter_spec.ownership.value
                if isinstance(filter_spec.ownership, ComponentOwnership)
                else str(filter_spec.ownership)
            )
            conditions.append("component_ownership = ?")
            params.append(own_val)
            filter_dict["ownership"] = own_val

        if filter_spec.min_confidence_score is not None:
            conditions.append("confidence_score >= ?")
            params.append(filter_spec.min_confidence_score)
            filter_dict["min_confidence_score"] = filter_spec.min_confidence_score

        if filter_spec.confidence_tier is not None:
            conditions.append("confidence_tier = ?")
            params.append(filter_spec.confidence_tier)
            filter_dict["confidence_tier"] = filter_spec.confidence_tier

        if filter_spec.search_term is not None:
            search_pattern = f"%{filter_spec.search_term}%"
            conditions.append("(summary LIKE ? OR details_json LIKE ?)")
            params.extend([search_pattern, search_pattern])
            filter_dict["search_term"] = filter_spec.search_term

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return where_clause, params, filter_dict

    def query_timeline(
        self, filter_spec: Optional[TimelineFilter] = None
    ) -> TimelineQueryResult:
        """Executes a multi-dimensional filtered query against the historical timeline view."""
        spec = filter_spec or TimelineFilter()
        where_clause, params, applied_filters = self._build_where_clause(spec)

        order_dir = "ASC" if spec.ascending else "DESC"

        # 1. Query matching events with pagination
        query_sql = f"""
            SELECT 
                timeline_id, source_table, device_id, entity_urn, category,
                event_type, timestamp_iso, timestamp_epoch_ms, component_ownership,
                summary, primary_identifier, related_urn, confidence_score,
                confidence_tier, details_json, scan_proves_safe
            FROM v_historical_timeline
            {where_clause}
            ORDER BY timestamp_epoch_ms {order_dir}, timeline_id {order_dir}
            LIMIT ? OFFSET ?;
        """
        exec_params = list(params) + [spec.limit, spec.offset]

        cursor = self.conn.cursor()
        cursor.execute(query_sql, tuple(exec_params))
        rows = cursor.fetchall()
        events = [TimelineEvent.from_sqlite_row(r) for r in rows]

        # 2. Query summary statistics for the filtered dataset
        summary_sql = f"""
            SELECT 
                COUNT(*) AS total_count,
                MIN(timestamp_epoch_ms) AS earliest_ms,
                MAX(timestamp_epoch_ms) AS latest_ms
            FROM v_historical_timeline
            {where_clause};
        """
        cursor.execute(summary_sql, tuple(params))
        sum_row = cursor.fetchone()
        total_count = int(sum_row[0]) if sum_row and sum_row[0] is not None else 0
        earliest_epoch_ms = int(sum_row[1]) if sum_row and sum_row[1] is not None else None
        latest_epoch_ms = int(sum_row[2]) if sum_row and sum_row[2] is not None else None

        # 3. Query category breakdown
        cat_sql = f"""
            SELECT category, COUNT(*) 
            FROM v_historical_timeline
            {where_clause}
            GROUP BY category;
        """
        cursor.execute(cat_sql, tuple(params))
        category_counts = {r[0]: int(r[1]) for r in cursor.fetchall()}

        # 4. Query ownership breakdown
        own_sql = f"""
            SELECT component_ownership, COUNT(*) 
            FROM v_historical_timeline
            {where_clause}
            GROUP BY component_ownership;
        """
        cursor.execute(own_sql, tuple(params))
        ownership_counts = {r[0]: int(r[1]) for r in cursor.fetchall()}

        return TimelineQueryResult(
            events=events,
            total_count=total_count,
            filter_applied=applied_filters,
            earliest_epoch_ms=earliest_epoch_ms,
            latest_epoch_ms=latest_epoch_ms,
            category_counts=category_counts,
            ownership_counts=ownership_counts,
        )

    def get_entity_timeline(
        self,
        entity_urn: str,
        device_id: Optional[str] = None,
        limit: int = 100,
        ascending: bool = False,
    ) -> TimelineQueryResult:
        """Retrieves chronological timeline events where entity_urn is the subject or related object."""
        flt = TimelineFilter(
            entity_urn=entity_urn,
            device_id=device_id,
            limit=limit,
            ascending=ascending,
        )
        return self.query_timeline(flt)

    def get_application_timeline(
        self,
        app_urn_or_bundle: str,
        device_id: Optional[str] = None,
        limit: int = 200,
        ascending: bool = False,
    ) -> TimelineQueryResult:
        """Retrieves complete multi-domain application timeline.

        Aggregates application lifecycle transitions, processes spawned by the app,
        and files created/modified by those processes.
        """
        cursor = self.conn.cursor()

        # Resolve app entity URN and bundle id
        canonical_urn = app_urn_or_bundle
        bundle_id = app_urn_or_bundle
        install_path = ""

        cursor.execute(
            """
            SELECT entity_urn, bundle_id, install_path
            FROM application_entities 
            WHERE entity_urn = ? OR bundle_id = ?
            LIMIT 1;
            """,
            (app_urn_or_bundle, app_urn_or_bundle),
        )
        row = cursor.fetchone()
        if row:
            canonical_urn = row[0]
            bundle_id = row[1]
            install_path = row[2]

        order_dir = "ASC" if ascending else "DESC"

        # Query unified timeline filtering for:
        # 1. category = 'APPLICATION' AND (entity_urn = canonical_urn OR primary_identifier = bundle_id)
        # 2. category = 'PROCESS' AND related_urn = canonical_urn
        # 3. category = 'FILESYSTEM' AND (related_urn IN (SELECT entity_urn FROM process_lifecycle_events WHERE app_entity_urn = canonical_urn) OR (install_path != '' AND primary_identifier LIKE ?))
        conditions = [
            """
            (
                (category = 'APPLICATION' AND (entity_urn = ? OR primary_identifier = ?))
                OR (category = 'PROCESS' AND related_urn = ?)
                OR (category = 'FILESYSTEM' AND related_urn IN (
                    SELECT entity_urn FROM process_lifecycle_events WHERE app_entity_urn = ?
                ))
            """
        ]
        params: List[Any] = [canonical_urn, bundle_id, canonical_urn, canonical_urn]

        if install_path:
            conditions[0] += " OR (category = 'FILESYSTEM' AND primary_identifier LIKE ?)"
            params.append(f"{install_path}/%")

        conditions[0] += ")"

        if device_id:
            conditions.append("device_id = ?")
            params.append(device_id)

        where_clause = f"WHERE {' AND '.join(conditions)}"

        query_sql = f"""
            SELECT 
                timeline_id, source_table, device_id, entity_urn, category,
                event_type, timestamp_iso, timestamp_epoch_ms, component_ownership,
                summary, primary_identifier, related_urn, confidence_score,
                confidence_tier, details_json, scan_proves_safe
            FROM v_historical_timeline
            {where_clause}
            ORDER BY timestamp_epoch_ms {order_dir}, timeline_id {order_dir}
            LIMIT ?;
        """
        cursor.execute(query_sql, tuple(params + [limit]))
        rows = cursor.fetchall()
        events = [TimelineEvent.from_sqlite_row(r) for r in rows]

        # Count total
        count_sql = f"SELECT COUNT(*) FROM v_historical_timeline {where_clause};"
        cursor.execute(count_sql, tuple(params))
        total = int(cursor.fetchone()[0])

        return TimelineQueryResult(
            events=events,
            total_count=total,
            filter_applied={
                "app_urn_or_bundle": app_urn_or_bundle,
                "canonical_urn": canonical_urn,
                "bundle_id": bundle_id,
                "device_id": device_id,
            },
            earliest_epoch_ms=events[-1].timestamp_epoch_ms if events and not ascending else (events[0].timestamp_epoch_ms if events else None),
            latest_epoch_ms=events[0].timestamp_epoch_ms if events and not ascending else (events[-1].timestamp_epoch_ms if events else None),
            category_counts={
                cat: sum(1 for e in events if e.category == cat)
                for cat in {e.category for e in events}
            },
            ownership_counts={
                own: sum(1 for e in events if e.component_ownership == own)
                for own in {e.component_ownership for e in events}
            },
        )

    def get_process_timeline(
        self,
        pid_or_proc_urn: Union[int, str],
        device_id: Optional[str] = None,
        limit: int = 100,
        ascending: bool = False,
    ) -> TimelineQueryResult:
        """Retrieves process lifecycle events and file mutations generated by that process."""
        pid_str = str(pid_or_proc_urn)
        order_dir = "ASC" if ascending else "DESC"

        cursor = self.conn.cursor()

        # Resolve both PID and process URN if available
        proc_urn = pid_str
        resolved_pid = pid_str

        cursor.execute(
            """
            SELECT pid, entity_urn FROM process_lifecycle_events
            WHERE pid = ? OR entity_urn = ?
            LIMIT 1;
            """,
            (pid_str, pid_str),
        )
        p_row = cursor.fetchone()
        if p_row:
            resolved_pid = str(p_row[0])
            proc_urn = str(p_row[1])

        conditions = [
            """
            (
                (category = 'PROCESS' AND (primary_identifier = ? OR entity_urn = ?))
                OR (category = 'FILESYSTEM' AND (
                    related_urn = ? 
                    OR details_json LIKE ? 
                    OR details_json LIKE ?
                ))
            )
            """
        ]
        pattern1 = f'%"originating_pid":{resolved_pid}%'
        pattern2 = f'%"originating_pid": {resolved_pid}%'
        params: List[Any] = [resolved_pid, proc_urn, proc_urn, pattern1, pattern2]

        if device_id:
            conditions.append("device_id = ?")
            params.append(device_id)

        where_clause = f"WHERE {' AND '.join(conditions)}"

        query_sql = f"""
            SELECT 
                timeline_id, source_table, device_id, entity_urn, category,
                event_type, timestamp_iso, timestamp_epoch_ms, component_ownership,
                summary, primary_identifier, related_urn, confidence_score,
                confidence_tier, details_json, scan_proves_safe
            FROM v_historical_timeline
            {where_clause}
            ORDER BY timestamp_epoch_ms {order_dir}, timeline_id {order_dir}
            LIMIT ?;
        """
        cursor.execute(query_sql, tuple(params + [limit]))
        rows = cursor.fetchall()
        events = [TimelineEvent.from_sqlite_row(r) for r in rows]

        count_sql = f"SELECT COUNT(*) FROM v_historical_timeline {where_clause};"
        cursor.execute(count_sql, tuple(params))
        total = int(cursor.fetchone()[0])

        return TimelineQueryResult(
            events=events,
            total_count=total,
            filter_applied={"pid_or_proc_urn": pid_or_proc_urn, "device_id": device_id},
            earliest_epoch_ms=events[-1].timestamp_epoch_ms if events and not ascending else (events[0].timestamp_epoch_ms if events else None),
            latest_epoch_ms=events[0].timestamp_epoch_ms if events and not ascending else (events[-1].timestamp_epoch_ms if events else None),
            category_counts={
                cat: sum(1 for e in events if e.category == cat)
                for cat in {e.category for e in events}
            },
            ownership_counts={
                own: sum(1 for e in events if e.component_ownership == own)
                for own in {e.component_ownership for e in events}
            },
        )

    def get_incident_window(
        self,
        center_epoch_ms: int,
        window_ms: int = 300_000,
        device_id: Optional[str] = None,
        categories: Optional[List[TimelineCategory | str]] = None,
        limit: int = 500,
    ) -> TimelineQueryResult:
        """Reconstructs the symmetric forensic incident window [T_center - W, T_center + W].

        Default window_ms is 300,000 ms (5 minutes before and after).
        Results are returned chronologically (ascending=True) for forensic progression.
        """
        start_ms = max(0, center_epoch_ms - window_ms)
        end_ms = center_epoch_ms + window_ms

        flt = TimelineFilter(
            start_epoch_ms=start_ms,
            end_epoch_ms=end_ms,
            device_id=device_id,
            categories=categories,
            limit=limit,
            ascending=True,  # Chronological order through the incident
        )
        return self.query_timeline(flt)

    def compute_timeline_statistics(
        self, filter_spec: Optional[TimelineFilter] = None
    ) -> TimelineStatistics:
        """Aggregates analytical distribution statistics across a timeline scope."""
        spec = filter_spec or TimelineFilter(limit=10000)
        where_clause, params, _ = self._build_where_clause(spec)
        cursor = self.conn.cursor()

        # Overall counts and span
        cursor.execute(
            f"""
            SELECT 
                COUNT(*) AS total_count,
                MIN(timestamp_epoch_ms) AS earliest_ms,
                MAX(timestamp_epoch_ms) AS latest_ms
            FROM v_historical_timeline
            {where_clause};
            """,
            tuple(params),
        )
        row = cursor.fetchone()
        total_events = int(row[0]) if row and row[0] is not None else 0
        earliest_epoch_ms = int(row[1]) if row and row[1] is not None else None
        latest_epoch_ms = int(row[2]) if row and row[2] is not None else None

        time_span_seconds = 0.0
        events_per_minute = 0.0
        if earliest_epoch_ms is not None and latest_epoch_ms is not None:
            time_span_seconds = max(0.0, (latest_epoch_ms - earliest_epoch_ms) / 1000.0)
            if time_span_seconds > 0.0:
                events_per_minute = round((total_events / time_span_seconds) * 60.0, 2)

        # Category distribution
        cursor.execute(
            f"""
            SELECT category, COUNT(*) 
            FROM v_historical_timeline
            {where_clause}
            GROUP BY category;
            """,
            tuple(params),
        )
        cat_dist = {r[0]: int(r[1]) for r in cursor.fetchall()}

        # Event type distribution
        cursor.execute(
            f"""
            SELECT event_type, COUNT(*) 
            FROM v_historical_timeline
            {where_clause}
            GROUP BY event_type;
            """,
            tuple(params),
        )
        type_dist = {r[0]: int(r[1]) for r in cursor.fetchall()}

        # Ownership distribution
        cursor.execute(
            f"""
            SELECT component_ownership, COUNT(*) 
            FROM v_historical_timeline
            {where_clause}
            GROUP BY component_ownership;
            """,
            tuple(params),
        )
        own_dist = {r[0]: int(r[1]) for r in cursor.fetchall()}

        # Top active entities
        cursor.execute(
            f"""
            SELECT entity_urn, category, COUNT(*) AS cnt
            FROM v_historical_timeline
            {where_clause}
            GROUP BY entity_urn, category
            ORDER BY cnt DESC
            LIMIT 10;
            """,
            tuple(params),
        )
        top_entities = [
            {"entity_urn": r[0], "category": r[1], "event_count": int(r[2])}
            for r in cursor.fetchall()
        ]

        return TimelineStatistics(
            device_id=spec.device_id,
            total_events=total_events,
            category_distribution=cat_dist,
            event_type_distribution=type_dist,
            ownership_distribution=own_dist,
            earliest_epoch_ms=earliest_epoch_ms,
            latest_epoch_ms=latest_epoch_ms,
            time_span_seconds=time_span_seconds,
            events_per_minute=events_per_minute,
            top_active_entities=top_entities,
        )

    def export_timeline(
        self, filter_spec: Optional[TimelineFilter] = None, format: str = "json"
    ) -> str:
        """Exports sanitized timeline entries as JSON or NDJSON (JSON Lines).

        Enforces SC-04 by redacting all sensitive credentials and tokens.
        """
        result = self.query_timeline(filter_spec)
        sanitized_events = [e.to_dict() for e in result.events]

        if format.lower() == "ndjson":
            return "\n".join(
                json.dumps(e, separators=(",", ":"), default=str)
                for e in sanitized_events
            )
        else:
            return json.dumps(
                {
                    "total_count": result.total_count,
                    "filter_applied": result.filter_applied,
                    "events": sanitized_events,
                },
                indent=2,
                default=str,
            )

    def sync_timeline_to_graph(
        self, events: List[TimelineEvent], graph: Any
    ) -> int:
        """Synchronizes timeline entities and causal transitions into a DigitalTwinGraph instance."""
        from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationship, TwinRelationType

        category_to_type = {
            "PROCESS": TwinEntityType.PROCESS,
            "APPLICATION": TwinEntityType.APPLICATION,
            "FILESYSTEM": TwinEntityType.FILESYSTEM_NODE,
            "SYSTEM": TwinEntityType.HOST,
            "HARDWARE": TwinEntityType.HARDWARE_DEVICE,
            "SECURITY": TwinEntityType.SECURITY_POSTURE,
        }

        synced_count = 0

        # 1. Register all entities in the graph
        for evt in events:
            if evt.entity_urn not in graph.entities:
                etype = category_to_type.get(evt.category, TwinEntityType.HOST)
                try:
                    ownership = ComponentOwnership(evt.component_ownership)
                except Exception:
                    ownership = ComponentOwnership.SYSTEM_MANAGED

                entity = TwinEntity(
                    entity_id=evt.entity_urn,
                    entity_type=etype,
                    ownership=ownership,
                    provenance_source=evt.source_table or "historical_timeline",
                    attributes={
                        "summary": evt.summary,
                        "event_type": evt.event_type,
                        "last_observed_epoch_ms": evt.timestamp_epoch_ms,
                    },
                )
                graph.add_entity(entity)

        # 2. Register related entity references and create edges
        for evt in events:
            if not evt.related_urn:
                continue

            rel_urn = evt.related_urn
            # If related entity does not yet exist, add placeholder
            if rel_urn not in graph.entities:
                rel_type = TwinEntityType.APPLICATION if "app:" in rel_urn else (
                    TwinEntityType.PROCESS if "proc:" in rel_urn else TwinEntityType.HOST
                )
                graph.add_entity(
                    TwinEntity(
                        entity_id=rel_urn,
                        entity_type=rel_type,
                        ownership=ComponentOwnership.SYSTEM_MANAGED,
                        provenance_source="timeline_inference",
                        attributes={"inferred": True},
                    )
                )

            # Determine relationship type
            if evt.category == "PROCESS" and "app:" in rel_urn:
                relation_type = TwinRelationType.SPAWNED_BY
                src_id, tgt_id = evt.entity_urn, rel_urn
            elif evt.category == "FILESYSTEM" and "proc:" in rel_urn:
                relation_type = TwinRelationType.WRITES_TO
                src_id, tgt_id = rel_urn, evt.entity_urn
            else:
                relation_type = TwinRelationType.AFFECTS
                src_id, tgt_id = evt.entity_urn, rel_urn

            rel_id = f"rel-tl-{evt.timeline_id}"
            if rel_id not in graph.relationships:
                graph.add_relationship(
                    TwinRelationship(
                        relation_id=rel_id,
                        source_id=src_id,
                        target_id=tgt_id,
                        relation_type=relation_type,
                        confidence=evt.confidence_score,
                        properties={"event_type": evt.event_type, "timestamp_ms": evt.timestamp_epoch_ms},
                    )
                )
                synced_count += 1

        return synced_count


# HistoricalTimelineAPI is a canonical alias for TimelineQueryEngine
HistoricalTimelineAPI = TimelineQueryEngine
