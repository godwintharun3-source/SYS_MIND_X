# Day 086 Design Note: Out-of-Order and Duplicate Event Handling in the Digital Twin

## Architectural Context
- **Milestone:** Milestone 5: Temporal digital twin and event history (Days 066–090).
- **Workday:** Day 086.
- **Objective:** Test out-of-order and duplicate events. Build a persistent, temporal, provenance-aware computer digital twin from collected events.
- **Invariants:**
  - `SC-01`: Zero ambient shell authority (`shell=False`, parameterized SQL, pure in-memory execution).
  - `SC-02`: Component ownership preservation (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`).
  - `SC-03`: Universal "Scan != Safe" invariant (`scan_proves_safe = False` at DB schema and Python dataclass levels).
  - `SC-04`: Privacy perimeter protection (sensitive credentials redacted, privacy exclusions enforced).
  - `INV-ORD-01`: State Monotonicity (No Backward Time Travel for Active State).
  - `INV-ORD-02`: Append-Only Ledger Immutability & Chronological Dual-Clocking.
  - `INV-ORD-03`: Retroactive Lifecycle Resolution (Retro-Merge).
  - `INV-ORD-04`: Idempotent Ingestion & Duplicate Deduplication.
  - `INV-ORD-05`: Ingestion Anomaly & Inversion Logging.
  - `INV-ORD-06`: Zero Ambient Shell Authority.
  - `INV-ORD-07`: Universal "Scan != Safe" Invariant.
  - `INV-ORD-08`: Component Ownership Preservation.

---

## 1. Problem Definition & Operational Reality

In an operating system observability architecture, telemetry streams arrive from heterogeneous collector channels exhibiting divergent latencies, buffering strategies, and scheduling intervals:
1. **Apple Endpoint Security (ES):** Real-time kernel event notifications (`NOTIFY_EXEC`, `NOTIFY_EXIT`, `NOTIFY_FORK`).
2. **Periodic Process Table Diffing:** Sweeps process lists every 5,000 ms.
3. **Apple FSEvents:** Batched filesystem change notifications with coalescing intervals (1,000–2,000 ms).
4. **launchd Service Inventory:** Periodic polling every 30,000 ms.
5. **Periodic System Inventory APIs:** MacOsInventory sweeps every 60,000 ms.

Because collectors operate asynchronously in worker threads and subprocesses, two critical anomalies inevitably occur:

### A. Duplicate Telemetry Arrival
- **Exact Duplicates:** A network retry, consumer restart, or buffer flush delivers an event with an already processed `event_id`.
- **Semantic Duplicates (Multi-Sensor Corroboration):** Two distinct sensors observe the same physical event. For instance, Endpoint Security emits `NOTIFY_EXEC` for PID 4200 at $T = 1,000$, and the periodic process table collector observes the same PID 4200 at $T = 1,005$. Ingesting both naively creates duplicate entities, duplicate start rows, or primary key collisions.
- **Burst Coalescing:** High-frequency filesystem writers emitting dozens of `FILE_MODIFIED` events per second for the same file path.

### B. Out-of-Order (OOO) Telemetry Arrival
- **Reverse Lifecycle (Exit before Start):** A short-lived CLI command executes and exits within 50 ms. The `PROCESS_EXITED` event arrives at ingestion time $A_1 = 200$. The delayed `PROCESS_STARTED` event from a slower background queue arrives at $A_2 = 250$.
  *Failure Mode:* If the twin applies `PROCESS_STARTED` at $A_2$, the process is resurrected as `ACTIVE`/`RUNNING` in the digital twin graph, creating a ghost process that permanently pollutes active queries.
- **Retroactive File Modification:** A `FILE_DELETED` event arrives at $T = 2,000$, and a delayed `FILE_MODIFIED` event from $T = 1,500$ arrives later.
  *Failure Mode:* The file is resurrected in the active graph as an existing node.
- **State Inversion on Metric Telemetry:** An observation with hardware/OS metrics from $T = 1,000$ arrives after a newer observation from $T = 1,050$ has already established current state.

---

## 2. Invariant Architecture & Formal Specifications

```mermaid
flowchart TD
    subgraph Ingestion["Temporal Event Ingestion Coordinator"]
        E["Incoming Telemetry Event<br/>(event_id, entity_urn, type, T_evt, payload)"] --> DEDUP{"Deduplication Check<br/>(Cache & Fingerprint)"}
        
        DEDUP -->|"Exact Duplicate (event_id)"| DROP["Drop / Acknowledge<br/>(EXACT_DUPLICATE_DROPPED)"]
        DEDUP -->|"Semantic Duplicate (URN, type, T, hash)"| CORR["Corroborate Provenance<br/>(SEMANTIC_DUPLICATE_CORROBORATED)"]
        DEDUP -->|"Unique Event"| TIME{"Ordering Check vs<br/>High-Water Mark T_hwm(E)"}
        
        TIME -->|"T_evt >= T_hwm(E)<br/>(In-Order)"| IN_ORDER["Update T_hwm(E)<br/>Apply Mutating Graph State<br/>Append to SystemEventStore"]
        TIME -->|"T_evt < T_hwm(E)<br/>(Out-of-Order)"| OOO{"Lifecycle Check"}
        
        OOO -->|"Dangling Inception<br/>(Exit already seen)"| RETRO["Retroactive Backfill<br/>(Merge start attrs into exit record)<br/>Keep Graph Node Terminal (is_stale=True)<br/>Append to SystemEventStore"]
        OOO -->|"State Inversion Risk<br/>(Newer state active)"| PREVENT["Prevent State Inversion<br/>Keep Active Graph Node Untouched<br/>Append to SystemEventStore<br/>Log Ingestion Anomaly"]
    end
    
    IN_ORDER --> LEDGER[("system_events (Append-Only)")]
    RETRO --> LEDGER
    PREVENT --> LEDGER
    DROP --> ANOM[("event_ingestion_anomalies")]
    CORR --> ANOM
    RETRO --> ANOM
    PREVENT --> ANOM
```

### Invariant Formulations

1. **`INV-ORD-01`: State Monotonicity (No Backward Time Travel)**
   $$\forall E \in \text{Entities}, \quad \text{State}_{\text{active}}(E, T_{\text{wall}}) = f\left(\arg\max_{e \in \text{Events}(E)} T_{\text{event}}(e)\right)$$
   Active state in `DigitalTwinGraph` reflects the event with the highest event timestamp $T_{\text{event}}$, strictly independent of arrival sequence $A_{\text{ingest}}$.

2. **`INV-ORD-02`: Append-Only Historical Completeness**
   $$\text{Ledger} \leftarrow \text{Ledger} \cup \{e\}$$
   Out-of-order events are preserved in `system_events` with monotonic sequence numbers $S_{\text{seq}}$, enabling point-in-time historical reconstruction without loss of evidence.

3. **`INV-ORD-03`: Retroactive Lifecycle Resolution (Retro-Merge)**
   If $e_{\text{exit}}$ arrives at $A_1$ with timestamp $T_2$, and $e_{\text{start}}$ arrives at $A_2 > A_1$ with timestamp $T_1 < T_2$:
   - `exit_epoch_ms` is preserved ($T_2$).
   - `start_epoch_ms` is backfilled ($T_1$).
   - $\text{runtime\_ms} = T_2 - T_1$.
   - Entity in `DigitalTwinGraph` remains terminal (`is_stale = True`).

4. **`INV-ORD-04`: Idempotent Ingestion & Deduplication**
   $$\text{Ingest}(e) = \text{Ingest}(e) \implies \text{No duplicate state mutation or unhandled IntegrityError}.$$

5. **`INV-ORD-05`: Anomaly & Inversion Auditability**
   All out-of-order arrivals, semantic corroborations, duplicate drops, and inversion preventions are recorded in `event_ingestion_anomalies`.

---

## 3. Database Schema Design (Migration 0021)

```sql
CREATE TABLE IF NOT EXISTS event_ingestion_anomalies (
    anomaly_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    event_type TEXT NOT NULL,
    anomaly_type TEXT NOT NULL,
    event_epoch_ms INTEGER NOT NULL,
    high_water_mark_epoch_ms INTEGER NOT NULL,
    arrival_epoch_ms INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL,
    resolution_action TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    detected_at_iso TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS event_deduplication_cache (
    fingerprint_sha256 TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_epoch_ms INTEGER NOT NULL,
    first_seen_epoch_ms INTEGER NOT NULL,
    last_seen_epoch_ms INTEGER NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);
```

---

## 4. Test Strategy

1. **Exact Duplicate Ingestion:** Identical `event_id` submitted multiple times; returns `DROPPED_DUPLICATE` without throwing `sqlite3.IntegrityError`.
2. **Semantic Duplicate Ingestion:** Same entity, event type, timestamp, and payload with different `event_id`; recognized as `SEMANTIC_DUPLICATE_CORROBORATED`.
3. **Out-of-Order Lifecycle Inversion:** `PROCESS_EXITED` ingested before `PROCESS_STARTED`; validates that process remains terminal and attributes are retroactively merged.
4. **Out-of-Order File Deletion:** `FILE_DELETED` ingested before `FILE_MODIFIED`; validates that file node in `DigitalTwinGraph` remains deleted/stale.
5. **High-Water Mark Monotonicity:** Multiple out-of-order observation records ingested in random order; validates that active entity properties always equal the latest timestamp's state.
6. **Burst Coalescing:** 100 rapid events arriving within a 50ms window; validates deduplication and burst tracking.
7. **Append-Only Ledger Ordering:** Verifies that `system_events` retains all events and that sequence numbers and timestamps allow both arrival-order and causal-order replay.
8. **Charter Invariants & AST Safety:** Zero ambient shell execution (`shell=False`) and `scan_proves_safe = False`.
