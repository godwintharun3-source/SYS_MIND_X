# DAY 088 — State-Query and Event-Ingestion Performance Benchmarks

## 1. Architectural Context & Objective

As SYSTEM MIND X approaches the culmination of **Milestone 5: Temporal Digital Twin and Event History (Days 066–090)**, the digital twin has evolved from basic entity identity (Day 066) to a multi-tiered, event-sourced, temporal property graph with append-only ledgering, out-of-order event ingestion, state monotonicity guards, deduplication caching, and unobserved event reconciliation.

The core objective of Day 088 is to **benchmark state-query and event-ingestion performance** against non-functional requirement thresholds (`NFR-PERF-01`, `NFR-PERF-02`, `NFR-PERF-03`). A temporal digital twin must maintain sub-millisecond to low-millisecond query and ingestion performance even as historical event volumes scale, without regressing into unindexed full table scans or high-latency lock contention.

---

## 2. Invariants & Guarantees

```mermaid
graph TD
    subgraph "Ingestion Performance Pipeline"
        IE[Incoming Telemetry Envelope] --> DEDUP[Deduplication Cache Lookup]
        DEDUP --> OOO[State Monotonicity & High-Water Mark]
        OOO --> LEDGER[Append-Only Event Store (SHA-256 Chain)]
        LEDGER --> GRAPH[Digital Twin Graph Update]
        GRAPH --> METRIC1[Ingestion Latency & Throughput Counter]
    end

    subgraph "Query Performance Pipeline"
        QC[Client Query Request] --> QENG[Query Engine (Timeline / AppProcess / FileApp / HardwareOs)]
        QENG --> IDX[Covering & Composite Indexes (Migration 0023)]
        IDX --> PLAN[EXPLAIN QUERY PLAN (Index Seek)]
        PLAN --> RES[Sanitized Query Result]
        RES --> METRIC2[Query Latency p50/p90/p95/p99 Profiler]
    end
```

### Mandatory Invariants

| ID | Name | Architectural Requirement |
|---|---|---|
| `INV-BENCH-01` | **Deterministic Statistical Profiling** | Benchmarks must record sample count, min, max, mean, median, standard deviation, and percentiles ($P_{50}, P_{90}, P_{95}, P_{99}$) with microsecond precision. |
| `INV-BENCH-02` | **Ingestion Throughput & Latency Bounds** | In-order ingestion latency must achieve $P_{95} \le 10.0\text{ ms}$, with batch throughput exceeding $\ge 1,000\text{ events/sec}$ in SQLite WAL / in-memory mode. |
| `INV-BENCH-03` | **State Query Latency Bounds** | Point-in-time and filtered queries across relational views (`v_historical_timeline`, `v_file_application_mutations`, `v_all_application_process_bindings`) must achieve $P_{95} \le 50.0\text{ ms}$ over 1,000+ seeded records. |
| `INV-BENCH-04` | **Query Plan Index Utilization** | Core queries must utilize indexed lookups (`SEARCH TABLE ... USING INDEX`) verified via `EXPLAIN QUERY PLAN`, prohibiting unindexed full table scans (`SCAN TABLE`) on tables exceeding baseline scale. |
| `INV-BENCH-05` | **Non-Destructive Isolated Execution** | Benchmarks must run against isolated test databases or transient in-memory replicas without mutating developer production stores. |
| `INV-BENCH-06` | **Zero Ambient Shell Authority (`SC-01`)** | All timing, telemetry synthesis, and execution profiling execute purely in Python standard library without spawning shell processes (`shell=False`). |
| `INV-BENCH-07` | **Universal "Scan != Safe" Invariant (`SC-03`)** | All benchmark config, result, and report dataclasses enforce `scan_proves_safe = False`. High performance never implies software trustworthiness. |
| `INV-BENCH-08` | **Component Ownership Preservation (`SC-02`)** | Synthetic workloads must faithfully represent tripartite ownership (`SYSTEM_MANAGED`, `VENDOR_MANAGED`, `USER_MANAGED`) to evaluate ownership-filtered query paths. |

---

## 3. Benchmark Architecture & Modules

The benchmarking system is organized into modular components:

1. **`src/system_mind/twin/benchmarks.py`**:
   - `BenchmarkConfig`: Configures iterations, batch sizes, warmup cycles, and target SLAs.
   - `LatencyPercentiles`: Strongly typed statistical summary ($P_{50}, P_{90}, P_{95}, P_{99}$, mean, stddev).
   - `QueryBenchmarkResult`: Measures single and multi-dimensional query latencies across query engines.
   - `IngestionBenchmarkResult`: Measures ingestion throughput, per-event latency, deduplication overhead, and out-of-order penalty.
   - `DigitalTwinPerformanceReport`: Complete polyglot benchmark evaluation report with NFR threshold verdicts.
   - `DigitalTwinBenchmarkSuite`: Unified benchmarking orchestrator exercising:
     - Sequential in-order event ingestion.
     - High-speed batch ingestion.
     - Out-of-order event ingestion with retroactive backfill.
     - Exact and semantic duplicate burst storms.
     - Historical timeline queries across multi-source views.
     - Application-process relationship and hierarchy tree queries.
     - File-to-application reverse attribution and footprint queries.
     - Hardware and OS security posture point-in-time queries.
     - Digital twin graph entity/edge point lookup and neighbor traversal.

2. **`src/system_mind/database/migrations/0023_performance_indices_and_query_optimization.sql`**:
   - Optimizes multi-table joins and range filters with composite covering indices:
     - `idx_sys_events_perf_covering`: covering `(device_id, timestamp_epoch_ms DESC, sequence_number, event_type, entity_urn)` on `system_events`.
     - `idx_proc_lifecycle_perf_covering`: covering `(device_id, start_epoch_ms DESC, exit_epoch_ms, pid, app_entity_urn)` on `process_lifecycle_events`.
     - `idx_file_lifecycle_perf_covering`: covering `(device_id, observed_at_epoch_ms DESC, event_type, originating_proc_urn)` on `file_lifecycle_events`.
     - `idx_missing_detections_perf_covering`: covering `(device_id, inferred_epoch_ms DESC, domain, detection_reason)` on `missing_event_detections`.

3. **`src/system_mind/packaging/twin_benchmarks.py`**:
   - Packaging validator `TwinBenchmarksPackagingValidator` verifying file presence, AST safety, schema checks, and functional benchmarking execution.

4. **`tools/benchmark_twin_performance.py`**:
   - Developer CLI tool providing formatted terminal tables, JSON output, and fine-grained benchmark execution.

---

## 4. Performance Targets & NFR Alignment

| Benchmark Target | Metric | NFR SLA Threshold | Target Goal |
|---|---|---|---|
| Single Event Ingestion | $P_{95}$ Latency | $\le 10.0\text{ ms}$ | $\approx 0.5 - 2.0\text{ ms}$ |
| Batch Event Ingestion | Throughput | $\ge 1,000\text{ evts/sec}$ | $\approx 2,500 - 10,000\text{ evts/sec}$ |
| Duplicate Rejection | $P_{95}$ Latency | $\le 2.0\text{ ms}$ | $\approx 0.1 - 0.5\text{ ms}$ |
| Out-of-Order Backfill | $P_{95}$ Latency | $\le 15.0\text{ ms}$ | $\approx 1.0 - 5.0\text{ ms}$ |
| Historical Timeline Query | $P_{95}$ Latency | $\le 50.0\text{ ms}$ | $\approx 2.0 - 15.0\text{ ms}$ |
| App-Process Tree Resolution | $P_{95}$ Latency | $\le 25.0\text{ ms}$ | $\approx 1.0 - 8.0\text{ ms}$ |
| File-App Footprint Query | $P_{95}$ Latency | $\le 25.0\text{ ms}$ | $\approx 1.0 - 10.0\text{ ms}$ |
| Hardware/OS State Query | $P_{95}$ Latency | $\le 15.0\text{ ms}$ | $\approx 0.5 - 5.0\text{ ms}$ |
| Graph Entity Lookup | $P_{95}$ Latency | $\le 5.0\text{ ms}$ | $\approx 0.05 - 0.5\text{ ms}$ |
| Graph Neighbor Traversal | $P_{95}$ Latency | $\le 10.0\text{ ms}$ | $\approx 0.1 - 1.0\text{ ms}$ |
