# Day 087 Design Note: Missing Events and Reconciliation Behaviour in the Digital Twin

## Architectural Context
- **Milestone:** Milestone 5: Temporal digital twin and event history (Days 066–090).
- **Workday:** Day 087.
- **Objective:** Test missing events and reconciliation behaviour. Build a persistent, temporal, provenance-aware computer digital twin from collected events.
- **Invariants:**
  - `SC-01`: Zero ambient shell authority (`shell=False`, parameterized SQL, pure in-memory execution).
  - `SC-02`: Component ownership preservation (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`).
  - `SC-03`: Universal "Scan != Safe" invariant (`scan_proves_safe = False` at DB schema and Python dataclass levels).
  - `SC-04`: Privacy perimeter protection (sensitive credentials redacted, privacy exclusions enforced).
  - `INV-MISS-01`: Unobserved Termination Detection & Synthetic Exit.
  - `INV-MISS-02`: Unobserved Inception Detection & Retroactive Synthetic Spawn.
  - `INV-MISS-03`: Source Monotonic Sequence Gap Tracking.
  - `INV-MISS-04`: Epistemic Confidence Discounting for Inferred Events.
  - `INV-MISS-05`: Append-Only Ledger Reconciliation Tagging.
  - `INV-MISS-06`: Zero Ambient Shell Authority.
  - `INV-MISS-07`: Universal "Scan != Safe" Invariant.
  - `INV-MISS-08`: Component Ownership Preservation.

---

## 1. Problem Definition & Operational Reality

In production operating system observability, event streams are inherently lossy under real-world conditions:
1. **Kernel/Subsystem Buffer Overflow:** Under extreme process spawning or rapid disk writes (e.g. `npm install` or compilation storms), Apple Endpoint Security or Linux eBPF/auditd ring buffers overflow, dropping raw events before user space can dequeue them.
2. **Collector Downtime & Sleep/Wake Cycles:** When the host sleeps or the companion daemon restarts, active telemetry collection ceases. During this gap, processes spawn, files are mutated, and daemons terminate unobserved.
3. **Short-Lived Ephemeral Lifecycles:** Many processes (CLI tools, shell forks, git hooks) run and terminate within 10–20 ms, entirely between periodic process table sweep intervals (e.g., 5,000 ms), leaving zero trace in snapshot diffs unless caught by event collectors.

If an observability engine assumes perfect event delivery, missing events lead to three fatal digital twin failures:
- **Zombie State Accumulation:** Running processes whose exit events were dropped remain forever "active" in the digital twin graph.
- **Dangling Disappearances:** Entities suddenly vanish without any exit, deletion, or uninstall record, leaving corrupted provenance graphs and broken parent-child lineages.
- **Unattributable Operations:** Actions taken by unobserved processes cannot be attributed, causing orphan mutations.

---

## 2. Invariant Architecture & Formal Specifications

```mermaid
flowchart TD
    subgraph Detection["Missing Event & Gap Reconciliation Engine"]
        SWEEP["Periodic Collector Sweep<br/>or Gap Boundary T_gap"] --> COMP{"Compare Pre-Gap & Post-Gap<br/>Active Entity Population"}
        
        COMP -->|"Entity in Pre-Gap<br/>Missing in Post-Gap"| TERM["Unobserved Termination<br/>(INV-MISS-01)"]
        COMP -->|"Entity in Post-Gap<br/>Missing in Pre-Gap"| SPAWN["Unobserved Inception<br/>(INV-MISS-02)"]
        
        STREAM["Streaming Event Collector"] --> SEQ{"Sequence Number Check<br/>S_actual vs S_expected"}
        SEQ -->|"S_actual > S_expected + 1"| GAP["Source Sequence Gap<br/>(INV-MISS-03)"]
    end
    
    TERM --> SYN_TERM["Synthesize Exit Event<br/>- Infer T_exit in [T_start, T_end]<br/>- Discount Confidence (INV-MISS-04)<br/>- Update Graph is_stale=True<br/>- Tag INFERRED_RECONCILIATION"]
    
    SPAWN --> SYN_SPAWN["Synthesize Spawn Event<br/>- Infer T_start <= T_gap<br/>- Discount Confidence (INV-MISS-04)<br/>- Register Entity in Graph<br/>- Tag INFERRED_RECONCILIATION"]
    
    GAP --> LOG_GAP["Log Missing Count & Sequence Gap<br/>- Record in missing_event_detections<br/>- Flag Subsystem Telemetry Degraded"]
    
    SYN_TERM --> LEDGER[("system_events (Append-Only)")]
    SYN_SPAWN --> LEDGER
    SYN_TERM --> AUDIT[("missing_event_detections")]
    SYN_SPAWN --> AUDIT
    LOG_GAP --> AUDIT
```

### Invariant Formulations

1. **`INV-MISS-01`: Unobserved Termination Detection & Synthetic Exit**
   When an active entity $E \in \text{Entities}_{\text{pre}}$ is absent in $\text{Entities}_{\text{post}}$ across gap interval $[T_{\text{start}}, T_{\text{end}}]$:
   - Infer termination timestamp $T_{\text{inferred}} = T_{\text{start}} + \frac{T_{\text{end}} - T_{\text{start}}}{2}$.
   - Synthesize a termination event (`PROCESS_EXITED`, `FILE_DELETED`, `APPLICATION_REMOVED`).
   - Mark entity in `DigitalTwinGraph` as terminal (`is_stale = True`).
   - Recompute bounded runtime $\Delta T = T_{\text{inferred}} - T_{\text{spawn}}$.

2. **`INV-MISS-02`: Unobserved Inception Detection & Retroactive Synthetic Spawn**
   When an entity $E$ is observed in post-gap state or when a termination event arrives for an entity with no prior inception record:
   - Synthesize an inferred inception event with $T_{\text{inferred}} \le T_{\text{obs}}$.
   - Ensure the entity graph node is registered with `provenance_source = "synthetic_reconciliation"`.
   - Preserve causal continuity in entity lineage.

3. **`INV-MISS-03`: Source Monotonic Sequence Gap Tracking**
   For collectors with sequential sequence numbering $S_1, S_2, \dots$:
   If $S_{i+1} > S_i + 1$, identify a missing sequence gap of length $N = S_{i+1} - S_i - 1$. Record anomaly and flag collector state.

4. **`INV-MISS-04`: Epistemic Confidence Discounting for Inferred Events**
   Synthesized events must reflect uncertainty by discounting base confidence:
   $$C_{\text{inferred}} = \max(0.1, C_{\text{base}} \times (1 - \text{discount\_pct}))$$
   where discount percentage scales monotonically with gap duration.

5. **`INV-MISS-05`: Append-Only Ledger Reconciliation Tagging**
   Synthesized events are sealed in `system_events` with payload flag `"inferred_reconciliation": true` and non-negotiable invariant `scan_proves_safe = False`.

---

## 3. Database Schema Design (Migration 0022)

```sql
CREATE TABLE IF NOT EXISTS missing_event_detections (
    detection_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    domain TEXT NOT NULL,
    detection_reason TEXT NOT NULL,
    inferred_event_type TEXT NOT NULL,
    inferred_epoch_ms INTEGER NOT NULL,
    gap_id TEXT REFERENCES collector_gaps(gap_id),
    expected_seq_number INTEGER,
    actual_seq_number INTEGER,
    missing_count INTEGER NOT NULL DEFAULT 1,
    confidence_score REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    status TEXT NOT NULL DEFAULT 'RECONCILED',
    details_json TEXT NOT NULL DEFAULT '{}',
    detected_at_iso TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_missing_events_device_epoch ON missing_event_detections (device_id, inferred_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_missing_events_entity_domain ON missing_event_detections (entity_urn, domain);
CREATE INDEX IF NOT EXISTS idx_missing_events_reason ON missing_event_detections (detection_reason);
CREATE INDEX IF NOT EXISTS idx_missing_events_status ON missing_event_detections (status);
```

---

## 4. Test Strategy

1. **Unobserved Process Termination:** Simulate process spawned before gap; post-gap process is gone. Validates that synthetic `PROCESS_EXITED` is created, exit time is bounded within gap, node becomes `is_stale=True`, and runtime is computed.
2. **Unobserved Process Inception:** Simulate exit event arriving for an unobserved process. Validates synthetic inception generation, parent registration, and discounted confidence.
3. **Source Sequence Gap Tracking:** Stream events with missing sequence numbers ($S=1, 2, 5$). Validates detection of 2 missing events and proper gap logging.
4. **Unobserved File Deletion During Gap:** Monitored file disappears across gap. Validates synthetic `FILE_DELETED` and graph node state transition.
5. **Confidence Discounting Across Outage Durations:** Tests confidence decay across minor jitter, collector timeout, sleep/wake, and prolonged outages.
6. **Append-Only Ledger Integrity:** Verifies that synthetic reconciliation events preserve SHA-256 hash chaining and trigger-enforced immutability in `system_events`.
7. **Zero Ambient Shell Authority (`SC-01`):** AST safety check verifies no `shell=True` or `os.system` calls.
8. **Universal "Scan != Safe" Invariant (`SC-03`):** Verified at DB schema level and Python dataclass level.
