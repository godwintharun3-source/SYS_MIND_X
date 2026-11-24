# DAY 084 — Historical Timeline API and Filters

## 1. Architectural Context & Objective

In SYSTEM MIND X, the Temporal Digital Twin maintains an append-only, tamper-evident epistemic history of system state. Over preceding days, specialized lifecycle engines and relational schemas were established across individual system domains:
- **System Events** (`system_events` via Day 070 / Migration 0006): Append-only SHA-256 hash-chained event storage for discrete state transitions.
- **Application Lifecycle** (`application_lifecycle_events` via Day 076 / Migration 0011): Installation, removal, upgrade, and path transitions for applications.
- **Process Lifecycle** (`process_lifecycle_events` via Day 077 / Migration 0012): Process spawn, exit, tree lineage, and runtime resource consumption.
- **Filesystem Lifecycle** (`file_lifecycle_events` via Day 078 / Migration 0013): File creation, modification, deletion, and rename transitions from monitored roots.
- **Provenance & Confidence** (`digital_twin_facts` & `observation_quality_scores` via Days 079–080 / Migrations 0014–0015): Cryptographic evidence sealing and multi-sensor source quality evaluation.
- **Domain-Specific Query Engines** (Days 081–083): Specialized query engines for hardware/OS state, application-to-process relationships, and file-to-application relationships.

However, prior to Day 084, the digital twin lacked a **unified, cross-domain historical timeline API and filtering engine**. When human operators, incident responders, or autonomous cognitive planners need to investigate system history, they must not be forced to query four separate tables with heterogeneous schemas. They require a single, coherent, chronologically ordered, and strongly filtered timeline view capable of answering questions such as:
1. *What happened on this host between 14:00 and 14:15 UTC?* (Time-bounded window query).
2. *What full sequence of actions did application `Slack` perform?* (Cross-domain timeline: app updates, processes spawned, files written).
3. *What occurred in the 5-minute forensic window surrounding a suspicious alert or crash at $T$?* ($T \pm W$ window reconstruction).
4. *Which user-space processes modified files in `/etc` or `/Library`?* (Path-prefix and ownership-filtered timeline).
5. *What were the high-confidence system state transitions over the last 24 hours?* (Confidence-filtered timeline).

Day 084 delivers the **Historical Timeline API and Query Engine** (`src/system_mind/twin/timeline.py`), schema migration `0019` (`src/system_mind/database/migrations/0019_historical_timeline_views_and_indices.sql`), packaging validator (`src/system_mind/packaging/timeline.py`), developer CLI tool (`tools/detect_historical_timeline.py`), and test suite (`tests/test_historical_timeline.py`).

---

## 2. Invariants & Mathematical Guarantees

- **INV-TIMELINE-01 (Unified Multi-Source Event Normalization):**
  The historical timeline aggregates and normalizes events from `system_events`, `process_lifecycle_events`, `application_lifecycle_events`, and `file_lifecycle_events` into a single, uniform `TimelineEvent` schema with standard category, timestamp, ownership, confidence, and payload structures.
- **INV-TIMELINE-02 (Monotonic Chronological Ordering & Dual-Clock Anchoring):**
  Every timeline event provides both a human-readable UTC ISO 8601 string and an integer Unix epoch millisecond timestamp ($T_{\text{epoch\_ms}}$). Timeline streams support deterministic bidirectional sorting (`DESC` for newest-first, `ASC` for causal progression) with secondary sequence ordering.
- **INV-TIMELINE-03 (Multi-Dimensional Composable Filtering):**
  The query engine supports arbitrary, composable filter criteria:
  - Temporal bounds: $T_{\text{start}} \le T \le T_{\text{end}}$.
  - Domain categories: `PROCESS`, `APPLICATION`, `FILESYSTEM`, `SYSTEM`, `HARDWARE`, `SECURITY`.
  - Specific event types: e.g. `PROCESS_START`, `FILE_MODIFIED`, `APP_INSTALLED`.
  - Identity & Entity bounds: exact `entity_urn`, URN prefix matching, or `device_id`.
  - Causality & Association: parent application URN, process PID, originating URN.
  - Filesystem path prefix: exact path or directory tree matching.
  - Ownership tier: `SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`.
  - Epistemic quality: minimum confidence threshold $C \ge C_{\text{min}}$ or confidence tier.
  - Safe text search: parameterized token matching across event summaries and details.
  - Pagination: bounded `limit` ($1 \le L \le 10,000$) and `offset` ($\ge 0$).
- **INV-TIMELINE-04 (Forensic Window Reconstruction):**
  Given a center incident timestamp $T_{\text{center}}$ and window radius $W$, the timeline engine reconstructs the exact symmetric forensic window $[T_{\text{center}} - W, T_{\text{center}} + W]$ across all domains to enable root-cause and blast-radius analysis.
- **INV-TIMELINE-05 (Universal "Scan != Safe" Invariant — SC-03):**
  The historical timeline reports observed execution telemetry, never software safety or execution trustworthiness. Both the relational view `v_historical_timeline` and the Python dataclass `TimelineEvent` enforce `scan_proves_safe = False` (`CHECK (scan_proves_safe = 0)`).
- **INV-TIMELINE-06 (Component Ownership Attribution — SC-02):**
  Every timeline event explicitly preserves and exposes tripartite component ownership (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`). User-managed applications, user files, and project repositories are prominently demarcated, preventing them from being swept into automatic system-update or administrative maintenance scopes.
- **INV-TIMELINE-07 (Privacy Perimeter Protection & Secret Redaction — SC-04):**
  Timeline queries strictly respect monitored roots and privacy exclusions. Sensitive tokens, credentials, private keys, and passwords matching credential regex patterns are deeply scrubbed from event summaries and details payloads.
- **INV-TIMELINE-08 (Zero Ambient Shell Authority — SC-01):**
  All timeline queries, view definitions, aggregation algorithms, and export routines execute purely in-memory via parameterized SQL statements without invoking external shell processes (`shell=False`).

---

## 3. Relational Schema Architecture (Migration 0019)

Migration `0019_historical_timeline_views_and_indices.sql` introduces an optimized relational view `v_historical_timeline` combining the four core event tables using `UNION ALL`:

```sql
CREATE VIEW IF NOT EXISTS v_historical_timeline AS

-- 1. System Events
SELECT 
    'sys-' || e.event_id AS timeline_id,
    'system_events' AS source_table,
    e.device_id,
    e.entity_urn,
    'SYSTEM' AS category,
    e.event_type,
    e.timestamp_iso,
    e.timestamp_epoch_ms,
    e.component_ownership,
    'System event: ' || e.event_type || ' on ' || e.entity_urn AS summary,
    e.event_id AS primary_identifier,
    e.correlation_id AS related_urn,
    0.95 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    e.payload_json AS details_json,
    e.scan_proves_safe
FROM system_events e

UNION ALL

-- 2. Process Lifecycle Events
SELECT 
    'proc-' || p.event_id AS timeline_id,
    'process_lifecycle_events' AS source_table,
    p.device_id,
    p.entity_urn,
    'PROCESS' AS category,
    p.event_type,
    p.observed_at_iso AS timestamp_iso,
    p.observed_at_epoch_ms AS timestamp_epoch_ms,
    p.ownership AS component_ownership,
    'Process ' || p.process_name || ' (PID ' || p.pid || ') ' || p.event_type AS summary,
    CAST(p.pid AS TEXT) AS primary_identifier,
    COALESCE(p.app_entity_urn, p.parent_entity_urn) AS related_urn,
    0.95 AS confidence_score,
    'KERNEL_AUTHORITATIVE' AS confidence_tier,
    json_object('pid', p.pid, 'ppid', p.ppid, 'binary_path', p.binary_path, 'user_name', p.user_name, 'app_entity_urn', p.app_entity_urn) AS details_json,
    p.scan_proves_safe
FROM process_lifecycle_events p

UNION ALL

-- 3. Application Lifecycle Events
SELECT 
    'app-' || a.event_id AS timeline_id,
    'application_lifecycle_events' AS source_table,
    a.device_id,
    a.entity_urn,
    'APPLICATION' AS category,
    a.event_type,
    a.observed_at_iso AS timestamp_iso,
    a.observed_at_epoch_ms AS timestamp_epoch_ms,
    a.ownership AS component_ownership,
    'Application ' || a.app_name || ' (' || a.version || ') ' || a.event_type AS summary,
    a.bundle_id AS primary_identifier,
    a.entity_urn AS related_urn,
    0.92 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    json_object('bundle_id', a.bundle_id, 'app_name', a.app_name, 'version', a.version, 'bundle_path', a.bundle_path) AS details_json,
    a.scan_proves_safe
FROM application_lifecycle_events a

UNION ALL

-- 4. Filesystem Lifecycle Events
SELECT 
    'file-' || f.event_id AS timeline_id,
    'file_lifecycle_events' AS source_table,
    f.device_id,
    f.entity_urn,
    'FILESYSTEM' AS category,
    f.event_type,
    f.observed_at_iso AS timestamp_iso,
    f.observed_at_epoch_ms AS timestamp_epoch_ms,
    f.ownership AS component_ownership,
    'File ' || f.file_name || ' ' || f.event_type || ' (' || f.canonical_path || ')' AS summary,
    f.canonical_path AS primary_identifier,
    f.originating_proc_urn AS related_urn,
    0.90 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    json_object('canonical_path', f.canonical_path, 'file_name', f.file_name, 'file_size_bytes', f.file_size_bytes, 'trust_state', f.trust_state, 'originating_pid', f.originating_pid) AS details_json,
    f.scan_proves_safe
FROM file_lifecycle_events f;
```

Compound indices across underlying tables guarantee sub-millisecond range evaluations:
- `idx_system_events_device_epoch`: `(device_id, timestamp_epoch_ms DESC)`
- `idx_proc_lifecycle_events_device_epoch`: `(device_id, observed_at_epoch_ms DESC)`
- `idx_proc_lifecycle_events_app_epoch`: `(app_entity_urn, observed_at_epoch_ms DESC)`
- `idx_app_lifecycle_events_device_epoch`: `(device_id, observed_at_epoch_ms DESC)`
- `idx_file_lifecycle_events_device_epoch`: `(device_id, observed_at_epoch_ms DESC)`
- `idx_file_lifecycle_events_proc_epoch`: `(originating_proc_urn, observed_at_epoch_ms DESC)`

---

## 4. Domain Models & Filter Specification

```python
class TimelineCategory(str, Enum):
    PROCESS = "PROCESS"
    APPLICATION = "APPLICATION"
    FILESYSTEM = "FILESYSTEM"
    SYSTEM = "SYSTEM"
    HARDWARE = "HARDWARE"
    SECURITY = "SECURITY"

@dataclass(frozen=True)
class TimelineFilter:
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
    ascending: bool = False

@dataclass(frozen=True)
class TimelineEvent:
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
    scan_proves_safe: bool = False
```

---

## 5. Timeline Query Engine Capabilities

The `TimelineQueryEngine` provides:
1. `query_timeline(filter: TimelineFilter) -> TimelineQueryResult`: Flexible dynamic query builder executing parameterized SQL queries against `v_historical_timeline`.
2. `get_entity_timeline(entity_urn: str, ...) -> TimelineQueryResult`: Resolves all timeline events where the entity is the subject or related object.
3. `get_application_timeline(app_urn_or_bundle: str, ...) -> TimelineQueryResult`: Correlates all events for an application: installation/updates, child processes spawned, and files created or modified by those processes.
4. `get_process_timeline(pid_or_proc_urn: Union[int, str], ...) -> TimelineQueryResult`: Correlates process start/exit events with files modified during its lifetime.
5. `get_incident_window(center_epoch_ms: int, window_ms: int = 300_000, ...) -> TimelineQueryResult`: Slices the timeline into a forensic incident investigation window ($T_{\text{center}} \pm W$).
6. `compute_timeline_statistics(filter: TimelineFilter) -> TimelineStatistics`: Aggregates category distribution, frequency per minute, and ownership breakdown.
7. `export_timeline(filter: TimelineFilter, format: str = "json") -> str`: Sanitized JSON serialization with automated secret scrubbing (`SC-04`).
8. `sync_to_graph(events: List[TimelineEvent], graph: DigitalTwinGraph) -> int`: Projects timeline transitions into graph edges (`TEMPORAL_PRECEDED_BY`, `EMITTED_BY`).
