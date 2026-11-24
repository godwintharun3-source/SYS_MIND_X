# DAY 082 — Application-to-Process Relationship Queries

## 1. Architectural Context & Objective

In SYSTEM MIND X, the Temporal Digital Twin maintains an authoritative, tamper-evident epistemic model of the managed host computer. Applications (`TwinEntityType.APPLICATION`) and processes (`TwinEntityType.PROCESS`) are distinct but intimately coupled entities:
- An **application** represents installed software packaging, bundle identity (e.g. `com.apple.Safari`, `com.google.Chrome`), code signatures, version metadata, and tripartite component ownership (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`).
- A **process** represents an active or historical execution instance on the host OS kernel, identified by PID, start/exit epoch timestamps, binary path, execution arguments, user identity, and parent PID (`PPID`).

Prior to Day 082, the digital twin tracked application lifecycle events (Day 076) and process execution lifecycle events (Day 077), but lacked a unified, high-performance query engine for resolving:
1. Which running processes belong to a specific installed application.
2. Which application bundle owns a given running or historical process (forward and reverse resolution).
3. Hierarchical multi-process application trees (e.g., Chromium multi-process architecture: browser main process, GPU process, renderer workers, utility extensions).
4. Unassociated / standalone processes (system daemons, launchd agents, interactive shells, cron jobs) that do not originate from application bundles.
5. Historical point-in-time application-to-process state reconstruction at any arbitrary epoch timestamp $T_{\text{hist}}$.
6. Subsystem resource aggregation (active process count, total process count, cumulative runtime) per application.

Day 082 establishes the **Application-to-Process Relationship Query Engine** (`src/system_mind/twin/app_process_queries.py`), schema migration `0017` (`src/system_mind/database/migrations/0017_application_process_relationship_views_and_indices.sql`), packaging validator (`src/system_mind/packaging/app_process_queries.py`), and developer CLI tool (`tools/detect_app_process_queries.py`).

---

## 2. Invariants & Mathematical Guarantees

- **INV-APP-PROC-01 (Deterministic Bundle Binding):**
  Every process whose binary path resides within an application bundle (e.g. `/Applications/Slack.app/Contents/MacOS/Slack` or nested helpers `/Applications/Slack.app/Contents/Frameworks/Slack Helper.app/...`) deterministically resolves to the canonical parent application URN (`urn:systemmind:app:<slug>`), guaranteeing 100% reproducible parent-app mapping.
- **INV-APP-PROC-02 (Component Ownership Inheritance — SC-02):**
  A process bound to an application inherits the application's component ownership tier (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`). User-managed applications and their child processes are strictly protected from automatic modification, updating, or termination.
- **INV-APP-PROC-03 (Universal "Scan != Safe" Invariant — SC-03):**
  Querying application-to-process relationships returns observational binding and runtime state. It NEVER asserts that any process or application is benign, malware-free, or trustworthy (`CHECK (scan_proves_safe = 0)`).
- **INV-APP-PROC-04 (Hierarchical Process Tree Integrity):**
  Application process trees accurately reflect parent-child lineage (`PPID` to `PID`) and application ownership (`APP -> OWNS -> PROCESS`). Cycles are prevented by cycle-detecting topological traversal, and processes whose parent exited are preserved as active children of the application.
- **INV-APP-PROC-05 (Point-in-Time Historical Reconstruction):**
  For any epoch millisecond $T_{\text{hist}} \le T_{\text{now}}$, the query engine reconstructs the exact active application-to-process bindings at $T_{\text{hist}}$ via $T_{\text{start}} \le T_{\text{hist}} \land (T_{\text{exit}} \text{ IS NULL} \lor T_{\text{exit}} > T_{\text{hist}})$.
- **INV-APP-PROC-06 (Unassociated & Standalone Process Identification):**
  Processes that do not originate from any application bundle (system daemons, launchd agents, CLI utilities, kernel threads) are classified as `UNASSOCIATED_STANDALONE` rather than fabricated into non-existent applications.
- **INV-APP-PROC-07 (Epistemic Confidence & Freshness Integration):**
  Every returned binding carries the source quality confidence score ($C \in [0.0, 1.0]$) and tier from Day 080, and temporal freshness status (`FRESH`, `AGING`, `STALE`, `EXPIRED`) from Day 072.
- **INV-APP-PROC-08 (Zero Ambient Shell Authority — SC-01):**
  All queries execute purely in-memory via parameterized SQL statements and SQLite relational views without invoking shell subprocesses (`shell=False`).

---

## 3. Relational Schema Architecture (Migration 0017)

Migration `0017_application_process_relationship_views_and_indices.sql` introduces optimized relational views and compound indexes:

```sql
-- View: Active Application Processes with App Details, Freshness & Quality
CREATE VIEW IF NOT EXISTS v_active_application_processes AS
SELECT 
    p.event_id AS process_event_id,
    p.device_id,
    p.entity_urn AS process_urn,
    p.pid,
    p.ppid,
    p.process_name,
    p.binary_path,
    p.command_line,
    p.user_name,
    p.uid,
    p.start_epoch_ms,
    p.exit_epoch_ms,
    p.ownership AS process_ownership,
    p.detection_source,
    p.app_entity_urn,
    COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
    COALESCE(a.app_name, p.process_name) AS app_name,
    COALESCE(a.version, 'UNKNOWN') AS app_version,
    COALESCE(a.install_path, '') AS app_install_path,
    COALESCE(a.ownership, p.ownership) AS app_ownership,
    COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
    COALESCE(v.staleness_score, 0.0) AS staleness_score,
    COALESCE(q.final_confidence_score, 0.90) AS confidence_score,
    COALESCE(q.confidence_tier, 'SUBSYSTEM_VERIFIED') AS confidence_tier,
    p.scan_proves_safe
FROM process_lifecycle_events p
LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
LEFT JOIN entity_temporal_validity v ON p.entity_urn = v.entity_urn
LEFT JOIN observation_quality_scores q ON p.entity_urn = q.entity_urn
WHERE p.exit_epoch_ms IS NULL;

-- View: Complete Application-Process Binding History
CREATE VIEW IF NOT EXISTS v_all_application_process_bindings AS
SELECT 
    p.event_id AS process_event_id,
    p.device_id,
    p.entity_urn AS process_urn,
    p.pid,
    p.ppid,
    p.process_name,
    p.binary_path,
    p.command_line,
    p.user_name,
    p.uid,
    p.start_epoch_ms,
    p.exit_epoch_ms,
    COALESCE(p.runtime_ms, 0) AS runtime_ms,
    p.exit_status,
    p.ownership AS process_ownership,
    p.detection_source,
    p.app_entity_urn,
    COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
    COALESCE(a.app_name, p.process_name) AS app_name,
    COALESCE(a.version, 'UNKNOWN') AS app_version,
    COALESCE(a.install_path, '') AS app_install_path,
    COALESCE(a.ownership, p.ownership) AS app_ownership,
    CASE WHEN p.exit_epoch_ms IS NULL THEN 1 ELSE 0 END AS is_active,
    p.scan_proves_safe
FROM process_lifecycle_events p
LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn;

-- Compound indexes for rapid relational lookups
CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_app_active 
ON process_lifecycle_events (app_entity_urn, exit_epoch_ms);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_device_app_start 
ON process_lifecycle_events (device_id, app_entity_urn, start_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_pid_active 
ON process_lifecycle_events (pid, exit_epoch_ms);
```

---

## 4. Query Engine Interfaces

The query engine exposes clean, strongly typed methods:

1. `query_processes_for_application(app_urn, device_id=None, include_exited=False) -> List[ApplicationProcessBinding]`:
   Retrieves all processes associated with a given application.
2. `query_application_for_process(proc_urn_or_pid, device_id=None) -> Optional[ApplicationProcessBinding]`:
   Resolves the owning application for a running or past process by PID or URN.
3. `query_all_application_process_trees(device_id=None, only_active=True) -> List[ApplicationProcessTree]`:
   Constructs hierarchical trees of applications and their tree of descendant processes.
4. `query_unassociated_processes(device_id=None, only_active=True) -> List[ApplicationProcessBinding]`:
   Filters processes not associated with any application bundle.
5. `query_app_process_state_at(target_epoch_ms, device_id=None) -> List[ApplicationProcessBinding]`:
   Point-in-time historical reconstruction of application-process bindings.
6. `query_application_resource_aggregation(device_id=None) -> List[ApplicationResourceSummary]`:
   Aggregates process count, active process count, and runtime per application.
7. `sync_from_graph(graph: DigitalTwinGraph) -> None`:
   Synchronizes in-memory property graph nodes and edges (`TwinRelationType.OWNS`).
