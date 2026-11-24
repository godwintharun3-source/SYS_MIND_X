# DAY 089 — Digital-Twin Consistency Report Architecture

## 1. Architectural Context & Objective

As SYSTEM MIND X approaches the release of **Milestone 5: Persistent macOS Digital-Twin Milestone (Days 066–090)**, the digital twin operates as a multi-tier, event-sourced, temporal property graph with append-only ledgering, out-of-order event ingestion, state monotonicity guards, deduplication caching, unobserved event reconciliation, and database retention/compaction policies.

Over prolonged runtimes, asynchronous telemetry arrival, collector gaps, process restarts, or unexpected operating system crashes can introduce subtle state divergence:
1. **Dangling Graph Relationships**: Directed edges pointing to pruned, deleted, or unrecorded entity identifiers.
2. **Process Hierarchy Cycles & Inversions**: Ancestry loops (e.g. A spawned B spawned A) or PID reuse collisions with overlapping active lifespans.
3. **Temporal Freshness Misalignments**: Entities marked as active in `DigitalTwinGraph` whose lifecycle records indicate termination or deletion (or vice versa).
4. **Attributive Binding Breaches**: Unlinked process-to-application or file-to-process foreign references that prevent accurate forensic reconstruction.
5. **Event Ledger Hash Chain Tampering or Sequence Gaps**: Broken cryptographic links ($H_i \ne \text{SHA256}(H_{i-1} \parallel E_i)$) or unrecorded sequence drops in the append-only event store.
6. **Component Ownership Violations**: Inadvertent cross-boundary mutations across tripartite ownership boundaries (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`).

The objective of Day 089 is to create the **Digital-Twin Consistency Report Engine** (`src/system_mind/twin/consistency.py`) and schema migration `0024` (`src/system_mind/database/migrations/0024_digital_twin_consistency_reports.sql`). The engine systematically evaluates the structural, relational, temporal, and cryptographic integrity of the digital twin, classifying detected anomalies into deterministic severity tiers, proposing actionable non-destructive remediations, and persisting structured audit reports.

---

## 2. Invariants & Guarantees

```mermaid
flowchart TD
    subgraph "Digital Twin In-Memory & Database State"
        DTG[DigitalTwinGraph (Entities & Directed Edges)]
        LEDGER[system_events (Append-Only Hash Chain)]
        LIFECYCLE[process / file / app lifecycle tables]
        VALIDITY[entity_temporal_validity & freshness]
        ANOMALIES[event_ingestion_anomalies & missing_events]
    end

    subgraph "DigitalTwinConsistencyEngine"
        R1[Rule 1: Graph Referential Integrity]
        R2[Rule 2: Process Lineage & Acyclicity]
        R3[Rule 3: Temporal Validity & Lifecycle Alignment]
        R4[Rule 4: Attributive Binding & Foreign Keys]
        R5[Rule 5: Cryptographic Hash Chain & Sequence Gaps]
        R6[Rule 6: Tripartite Ownership Preservation]
    end

    DTG --> R1
    DTG --> R2
    LIFECYCLE --> R2
    VALIDITY --> R3
    LIFECYCLE --> R3
    DTG --> R4
    LIFECYCLE --> R4
    LEDGER --> R5
    ANOMALIES --> R5
    DTG --> R6
    LIFECYCLE --> R6

    subgraph "Consistency Report & Audit Records"
        REPORT[DigitalTwinConsistencyReport]
        ISSUES[ConsistencyIssue Records (Severity Tiers)]
        REMEDY[Non-Destructive Actionable Remediations]
        DB_REPORT[(consistency_check_reports)]
        DB_ISSUES[(consistency_issue_records)]
    end

    R1 --> REPORT
    R2 --> REPORT
    R3 --> REPORT
    R4 --> REPORT
    R5 --> REPORT
    R6 --> REPORT

    REPORT --> ISSUES
    ISSUES --> REMEDY
    REPORT --> DB_REPORT
    ISSUES --> DB_ISSUES
```

### Mandatory Invariants

| ID | Name | Architectural Requirement |
|---|---|---|
| `INV-CONS-01` | **Graph Referential Integrity** | Every directed relationship in `DigitalTwinGraph` and the `relationships` table must link valid, existing source and target entities. Dangling edges must be flagged as `CRITICAL` or `HIGH` integrity issues. |
| `INV-CONS-02` | **Process Lineage Acyclicity & Disambiguation** | Process ancestry chains (`SPAWNED_BY` edges and `ppid` parent-child references) must be strictly acyclic (DAG). Multiple processes sharing a PID must have non-overlapping temporal lifespans. |
| `INV-CONS-03` | **Temporal Validity & Freshness Alignment** | An entity's in-memory freshness status (`is_stale`) and its `entity_temporal_validity` state (`FRESH`, `STALE`, `EXPIRED`) must strictly align with lifecycle terminal events (`exit_epoch_ms`, `deleted_epoch_ms`). |
| `INV-CONS-04` | **Attributive Binding Consistency** | Application-to-process and file-to-application foreign links must resolve to valid target entities, preventing orphan file mutations or unparented process bindings. |
| `INV-CONS-05` | **Cryptographic Hash Chain & Sequence Continuity** | The `system_events` ledger must verify an unbroken SHA-256 hash chain ($H_i = \text{SHA256}(H_{i-1} \parallel \text{payload})$) and continuous monotonic sequence numbering ($S_i = S_{i-1} + 1$). |
| `INV-CONS-06` | **Component Ownership Boundary Preservation (`SC-02`)** | All digital twin entities and relationships must strictly adhere to valid tripartite ownership (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`). Illegal transitions or mutations across ownership domains are flagged. |
| `INV-CONS-07` | **Universal "Scan != Safe" Invariant (`SC-03`)** | Consistency reports and issue records persistently enforce `scan_proves_safe = False` and `CHECK (scan_proves_safe = 0)`. Structural consistency and database integrity verify coherence, never software safety or trustworthiness. |
| `INV-CONS-08` | **Deterministic Severity Classification & Actionable Remediation** | Inconsistencies must be categorized into standard severities (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFORMATIONAL`) accompanied by concrete, non-destructive remediation directives (e.g. `PURGE_ORPHAN_EDGE`, `TRIGGER_RECONCILIATION`, `SYNTHESIZE_TERMINATION`). |

---

## 3. Severity Tiers & Categories

### Consistency Categories
1. `REFERENTIAL_INTEGRITY`: Graph edges and table foreign keys linking non-existent nodes.
2. `PROCESS_LINEAGE`: Cycles in process ancestry, invalid PPID, or PID reuse collisions.
3. `TEMPORAL_VALIDITY`: Mismatches between exit/deletion events and active graph freshness.
4. `ATTRIBUTIVE_BINDING`: Broken links between files, processes, and applications.
5. `LEDGER_AUDIT`: Hash chain corruptions, sequence jumps, or unresolved missing event gaps.
6. `OWNERSHIP_PRESERVATION`: Ownership domain violations or cross-domain contamination.

### Severity Tiers
- **`CRITICAL`**: Fundamental database or ledger corruption (e.g. broken SHA-256 hash chain, cyclical process tree). Demands immediate attention; overall health is marked unhealthy.
- **`HIGH`**: Severe state desynchronization (e.g. orphan graph edge, dead process marked active and fresh). Overall health is marked unhealthy.
- **`MEDIUM`**: Unreconciled gap or unassociated entity (e.g. file modified by unknown PID, unobserved sequence gap awaiting reconciliation).
- **`LOW`**: Minor telemetry anomaly (e.g. delayed observation quality score, mild timestamp jitter).
- **`INFORMATIONAL`**: Telemetry advisory (e.g. unobserved inception successfully backfilled, synthetic midpoint applied).

---

## 4. Database Schema Specification (Migration 0024)

```sql
-- Consistency check execution report summary
CREATE TABLE IF NOT EXISTS consistency_check_reports (
    report_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    executed_at_iso TEXT NOT NULL,
    executed_at_epoch_ms INTEGER NOT NULL,
    overall_healthy INTEGER NOT NULL, -- 1 if 0 critical/high issues, 0 otherwise
    total_checks INTEGER NOT NULL,
    passed_checks INTEGER NOT NULL,
    failed_checks INTEGER NOT NULL,
    critical_issues_count INTEGER NOT NULL,
    high_issues_count INTEGER NOT NULL,
    medium_issues_count INTEGER NOT NULL,
    low_issues_count INTEGER NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

-- Detailed inconsistency issue records
CREATE TABLE IF NOT EXISTS consistency_issue_records (
    issue_id TEXT PRIMARY KEY,
    report_id TEXT NOT NULL,
    rule_code TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFORMATIONAL')),
    entity_urn TEXT,
    description TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    suggested_action TEXT NOT NULL,
    detected_at_epoch_ms INTEGER NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (report_id) REFERENCES consistency_check_reports (report_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_consistency_reports_device_time 
ON consistency_check_reports (device_id, executed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_consistency_issues_report_severity 
ON consistency_issue_records (report_id, severity);

CREATE INDEX IF NOT EXISTS idx_consistency_issues_entity 
ON consistency_issue_records (entity_urn);
```

---

## 5. Non-Destructive Remediation Directives

The consistency report identifies issues without automatically mutating production state unless explicitly invoked through narrow broker actions. Recommended action codes:
- `PURGE_ORPHAN_EDGE`: Remove dangling edge whose target entity has been pruned.
- `SYNTHESIZE_TERMINATION`: Reconcile dead process via midpoint temporal interpolation.
- `SYNTHESIZE_INCEPTION`: Backfill missing parent node into digital twin graph.
- `BREAK_ANCESTRY_CYCLE`: Sever circular `SPAWNED_BY` edge reparenting to root `launchd`.
- `RECALCULATE_VALIDITY`: Synchronize `entity_temporal_validity` with lifecycle exit epoch.
- `INVESTIGATE_HASH_CHAIN`: Security alert for potential ledger tampering or storage fault.

---

## 6. Zero Ambient Shell Authority (`SC-01`)

All graph traversal, foreign key joins, cycle detection (DFS/Tarjan), hash chain verification (standard library `hashlib.sha256`), and database persistence execute purely in Python standard library and SQLite without invoking host shell processes (`shell=False`, zero `os.system` / `subprocess`).
