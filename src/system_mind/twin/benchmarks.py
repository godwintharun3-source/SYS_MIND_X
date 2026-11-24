"""Performance benchmarking engine for Digital Twin state queries and event ingestion.

Validates latency, throughput, and index efficiency against NFR performance targets:
- NFR-PERF-01: Low-latency deterministic evaluation
- NFR-PERF-02: Sub-50ms digital twin state convergence
- NFR-PERF-03: Bounded memory and compute overhead
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import uuid

from system_mind.core.types import ComponentOwnership
from system_mind.twin.app_process_queries import AppProcessQueryEngine
from system_mind.twin.event_store import SystemEventStore, SystemEventType
from system_mind.twin.file_app_queries import FileAppQueryEngine
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.hardware_os_queries import HardwareOsQueryEngine
from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationship, TwinRelationType
from system_mind.twin.ordering import (
    IngestionAction,
    IngestionEventEnvelope,
    TemporalEventIngestionCoordinator,
)
from system_mind.twin.timeline import TimelineFilter, TimelineQueryEngine


@dataclass(frozen=True)
class LatencyPercentiles:
    """Strongly typed statistical breakdown of latency samples in milliseconds."""

    min_ms: float
    max_ms: float
    mean_ms: float
    median_ms: float
    p90_ms: float
    p95_ms: float
    p99_ms: float
    stddev_ms: float

    def to_dict(self) -> Dict[str, float]:
        """Serializes percentiles to dictionary."""
        return {
            "min_ms": round(self.min_ms, 3),
            "max_ms": round(self.max_ms, 3),
            "mean_ms": round(self.mean_ms, 3),
            "median_ms": round(self.median_ms, 3),
            "p90_ms": round(self.p90_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "p99_ms": round(self.p99_ms, 3),
            "stddev_ms": round(self.stddev_ms, 3),
        }


def compute_percentiles(samples_ms: Sequence[float]) -> LatencyPercentiles:
    """Computes statistical distribution over latency samples in milliseconds."""
    if not samples_ms:
        return LatencyPercentiles(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    sorted_s = sorted(samples_ms)
    n = len(sorted_s)
    min_val = sorted_s[0]
    max_val = sorted_s[-1]
    mean_val = sum(sorted_s) / n

    def p(pct: float) -> float:
        idx = int(math.ceil(pct / 100.0 * n)) - 1
        return sorted_s[max(0, min(n - 1, idx))]

    median_val = p(50.0)
    p90_val = p(90.0)
    p95_val = p(95.0)
    p99_val = p(99.0)

    variance = sum((x - mean_val) ** 2 for x in sorted_s) / n if n > 1 else 0.0
    stddev_val = math.sqrt(variance)

    return LatencyPercentiles(
        min_ms=round(min_val, 4),
        max_ms=round(max_val, 4),
        mean_ms=round(mean_val, 4),
        median_ms=round(median_val, 4),
        p90_ms=round(p90_val, 4),
        p95_ms=round(p95_val, 4),
        p99_ms=round(p99_val, 4),
        stddev_ms=round(stddev_val, 4),
    )


@dataclass(frozen=True)
class BenchmarkConfig:
    """Configuration parameters and target thresholds for digital twin benchmarks."""

    iterations: int = 100
    batch_size: int = 100
    warmup_cycles: int = 5
    target_ingestion_p95_ms: float = 10.0
    target_query_p95_ms: float = 50.0
    target_throughput_ops_sec: float = 500.0
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if self.iterations < 1:
            raise ValueError("iterations must be at least 1")
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")


@dataclass(frozen=True)
class QueryBenchmarkResult:
    """Outcome and statistical metrics of a state-query benchmark."""

    benchmark_name: str
    sample_count: int
    total_duration_ms: float
    throughput_ops_sec: float
    percentiles: LatencyPercentiles
    passed_thresholds: bool
    target_p95_ms: float
    details: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.benchmark_name:
            raise ValueError("benchmark_name must not be empty")

    def to_sqlite_params(self, device_id: str, report_id: str) -> tuple[Any, ...]:
        """Positional parameters for benchmark_execution_reports."""
        return (
            report_id,
            device_id,
            self.benchmark_name,
            self.sample_count,
            round(self.total_duration_ms, 3),
            round(self.throughput_ops_sec, 2),
            self.percentiles.median_ms,
            self.percentiles.p90_ms,
            self.percentiles.p95_ms,
            self.percentiles.p99_ms,
            1 if self.passed_thresholds else 0,
            json.dumps(self.details, sort_keys=True),
            datetime.now(timezone.utc).isoformat(),
            0,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes result to dictionary."""
        return {
            "benchmark_name": self.benchmark_name,
            "sample_count": self.sample_count,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "throughput_ops_sec": round(self.throughput_ops_sec, 2),
            "percentiles": self.percentiles.to_dict(),
            "passed_thresholds": self.passed_thresholds,
            "target_p95_ms": self.target_p95_ms,
            "details": self.details,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class IngestionBenchmarkResult:
    """Outcome and statistical metrics of an event-ingestion benchmark."""

    benchmark_name: str
    sample_count: int
    total_duration_ms: float
    throughput_ops_sec: float
    percentiles: LatencyPercentiles
    dedup_overhead_ms: float = 0.0
    passed_thresholds: bool = True
    target_p95_ms: float = 10.0
    target_throughput: float = 500.0
    details: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.benchmark_name:
            raise ValueError("benchmark_name must not be empty")

    def to_sqlite_params(self, device_id: str, report_id: str) -> tuple[Any, ...]:
        """Positional parameters for benchmark_execution_reports."""
        return (
            report_id,
            device_id,
            self.benchmark_name,
            self.sample_count,
            round(self.total_duration_ms, 3),
            round(self.throughput_ops_sec, 2),
            self.percentiles.median_ms,
            self.percentiles.p90_ms,
            self.percentiles.p95_ms,
            self.percentiles.p99_ms,
            1 if self.passed_thresholds else 0,
            json.dumps(self.details, sort_keys=True),
            datetime.now(timezone.utc).isoformat(),
            0,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes result to dictionary."""
        return {
            "benchmark_name": self.benchmark_name,
            "sample_count": self.sample_count,
            "total_duration_ms": round(self.total_duration_ms, 3),
            "throughput_ops_sec": round(self.throughput_ops_sec, 2),
            "percentiles": self.percentiles.to_dict(),
            "dedup_overhead_ms": round(self.dedup_overhead_ms, 3),
            "passed_thresholds": self.passed_thresholds,
            "target_p95_ms": self.target_p95_ms,
            "target_throughput": self.target_throughput,
            "details": self.details,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class DigitalTwinPerformanceReport:
    """Comprehensive performance evaluation report for digital twin state queries and ingestion."""

    report_id: str
    device_id: str
    all_passed: bool
    total_benchmarks_run: int
    ingestion_benchmarks: List[IngestionBenchmarkResult]
    query_benchmarks: List[QueryBenchmarkResult]
    executed_at_iso: str
    summary: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation (SC-03): scan_proves_safe must always be False")
        if not self.report_id:
            raise ValueError("report_id must not be empty")

    def to_dict(self) -> Dict[str, Any]:
        """Serializes report to dictionary."""
        return {
            "report_id": self.report_id,
            "device_id": self.device_id,
            "all_passed": self.all_passed,
            "total_benchmarks_run": self.total_benchmarks_run,
            "ingestion_benchmarks": [b.to_dict() for b in self.ingestion_benchmarks],
            "query_benchmarks": [b.to_dict() for b in self.query_benchmarks],
            "executed_at_iso": self.executed_at_iso,
            "summary": self.summary,
            "scan_proves_safe": self.scan_proves_safe,
        }


class DigitalTwinBenchmarkSuite:
    """Executes deterministic performance benchmarking across state queries and event ingestion."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        device_id: str = "benchmark-device",
        config: Optional[BenchmarkConfig] = None,
    ) -> None:
        self.conn = conn
        self.device_id = device_id
        self.config = config or BenchmarkConfig()
        self.graph = DigitalTwinGraph()
        self.coordinator = TemporalEventIngestionCoordinator(conn=self.conn, device_id=self.device_id, graph=self.graph)
        self.timeline_engine = TimelineQueryEngine(conn=self.conn)
        self.app_proc_engine = AppProcessQueryEngine(conn=self.conn)
        self.file_app_engine = FileAppQueryEngine(conn=self.conn)
        self.hardware_os_engine = HardwareOsQueryEngine(conn=self.conn, graph=self.graph)

    # -------------------------------------------------------------------------
    # Ingestion Benchmarking
    # -------------------------------------------------------------------------

    def benchmark_sequential_ingestion(self, count: int = 100) -> IngestionBenchmarkResult:
        """Benchmarks per-event ingestion latency and sequential throughput."""
        samples_ms: List[float] = []
        base_epoch = int(time.time() * 1000)

        t_start_total = time.perf_counter()
        for i in range(count):
            urn = f"urn:systemmind:proc:{self.device_id}:{1000 + i}:{base_epoch + i}"
            env = IngestionEventEnvelope(
                event_id=f"evt-seq-bench-{i}-{uuid.uuid4().hex[:6]}",
                device_id=self.device_id,
                entity_urn=urn,
                event_type="PROCESS_SPAWNED",
                event_epoch_ms=base_epoch + i,
                payload={"pid": 1000 + i, "name": f"worker_{i}", "path": f"/usr/bin/proc_{i}"},
            )
            t0 = time.perf_counter()
            res = self.coordinator.ingest_event(env)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (count / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= self.config.target_ingestion_p95_ms
        return IngestionBenchmarkResult(
            benchmark_name="sequential_event_ingestion",
            sample_count=count,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_ingestion_p95_ms,
            target_throughput=self.config.target_throughput_ops_sec,
            details={"samples_count": len(samples_ms), "first_sample_ms": samples_ms[0]},
            scan_proves_safe=False,
        )

    def benchmark_batch_ingestion(self, batch_size: int = 200) -> IngestionBenchmarkResult:
        """Benchmarks transaction-batched ingestion throughput."""
        base_epoch = int(time.time() * 1000)
        envelopes: List[IngestionEventEnvelope] = []

        for i in range(batch_size):
            urn = f"urn:systemmind:proc:{self.device_id}:{5000 + i}:{base_epoch + i}"
            envelopes.append(
                IngestionEventEnvelope(
                    event_id=f"evt-batch-bench-{i}-{uuid.uuid4().hex[:6]}",
                    device_id=self.device_id,
                    entity_urn=urn,
                    event_type="PROCESS_SPAWNED",
                    event_epoch_ms=base_epoch + i,
                    payload={"pid": 5000 + i, "batch": True},
                )
            )

        samples_ms: List[float] = []
        t_start_total = time.perf_counter()

        # Ingest in one explicit SQLite transaction block
        self.conn.execute("BEGIN TRANSACTION;")
        for env in envelopes:
            t0 = time.perf_counter()
            self.coordinator.ingest_event(env)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)
        self.conn.commit()

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (batch_size / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = throughput >= self.config.target_throughput_ops_sec
        return IngestionBenchmarkResult(
            benchmark_name="batched_event_ingestion",
            sample_count=batch_size,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_ingestion_p95_ms,
            target_throughput=self.config.target_throughput_ops_sec,
            details={"batch_size": batch_size, "transaction_committed": True},
            scan_proves_safe=False,
        )

    def benchmark_duplicate_ingestion(self, count: int = 100) -> IngestionBenchmarkResult:
        """Benchmarks deduplication cache hit lookup and suppression speed."""
        urn = f"urn:systemmind:app:{self.device_id}:com.apple.finder"
        base_env = IngestionEventEnvelope(
            event_id="evt-dedup-seed-01",
            device_id=self.device_id,
            entity_urn=urn,
            event_type="APPLICATION_LAUNCHED",
            event_epoch_ms=1700000000000,
            payload={"bundle_id": "com.apple.finder"},
        )
        self.coordinator.ingest_event(base_env)

        samples_ms: List[float] = []
        t_start_total = time.perf_counter()

        for _ in range(count):
            t0 = time.perf_counter()
            res = self.coordinator.ingest_event(base_env)
            t1 = time.perf_counter()
            assert res.is_duplicate is True
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (count / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        # Rejection should be sub-millisecond
        passed = pcts.p95_ms <= 2.0
        return IngestionBenchmarkResult(
            benchmark_name="duplicate_rejection_ingestion",
            sample_count=count,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=2.0,
            target_throughput=1000.0,
            details={"exact_duplicates_rejected": count},
            scan_proves_safe=False,
        )

    def benchmark_out_of_order_ingestion(self, count: int = 50) -> IngestionBenchmarkResult:
        """Benchmarks retroactive inception backfill and anomaly recording overhead."""
        samples_ms: List[float] = []
        base_epoch = 1700000000000

        t_start_total = time.perf_counter()
        for i in range(count):
            urn = f"urn:systemmind:proc:{self.device_id}:{9000 + i}:{base_epoch + i * 1000}"

            # Step 1: Send EXIT first
            exit_env = IngestionEventEnvelope(
                event_id=f"evt-ooo-exit-{i}",
                device_id=self.device_id,
                entity_urn=urn,
                event_type="PROCESS_EXITED",
                event_epoch_ms=base_epoch + i * 1000 + 5000,
                payload={"pid": 9000 + i, "exit_code": 0},
            )
            self.coordinator.ingest_event(exit_env)

            # Step 2: Measure retroactive START arrival
            start_env = IngestionEventEnvelope(
                event_id=f"evt-ooo-start-{i}",
                device_id=self.device_id,
                entity_urn=urn,
                event_type="PROCESS_SPAWNED",
                event_epoch_ms=base_epoch + i * 1000,
                payload={"pid": 9000 + i, "name": f"delayed_proc_{i}"},
            )
            t0 = time.perf_counter()
            res = self.coordinator.ingest_event(start_env)
            t1 = time.perf_counter()
            assert res.is_out_of_order is True
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (count / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= self.config.target_ingestion_p95_ms * 1.5
        return IngestionBenchmarkResult(
            benchmark_name="out_of_order_retroactive_ingestion",
            sample_count=count,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_ingestion_p95_ms * 1.5,
            target_throughput=self.config.target_throughput_ops_sec / 2.0,
            details={"retroactive_resolutions": count},
            scan_proves_safe=False,
        )

    # -------------------------------------------------------------------------
    # State Query Benchmarking
    # -------------------------------------------------------------------------

    def benchmark_timeline_queries(self, iterations: int = 50) -> QueryBenchmarkResult:
        """Benchmarks multi-source timeline querying across relational view v_historical_timeline."""
        samples_ms: List[float] = []

        flt = TimelineFilter(
            device_id=self.device_id,
            limit=50,
            categories=["PROCESS", "APPLICATION", "SYSTEM"],
        )

        # Warmup
        for _ in range(self.config.warmup_cycles):
            self.timeline_engine.query_timeline(filter_spec=flt)

        t_start_total = time.perf_counter()
        for _ in range(iterations):
            t0 = time.perf_counter()
            res = self.timeline_engine.query_timeline(filter_spec=flt)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (iterations / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= self.config.target_query_p95_ms
        return QueryBenchmarkResult(
            benchmark_name="historical_timeline_multi_source_query",
            sample_count=iterations,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_query_p95_ms,
            details={"categories": ["PROCESS", "APPLICATION", "SYSTEM"], "limit": 50},
            scan_proves_safe=False,
        )

    def benchmark_app_process_queries(self, iterations: int = 50) -> QueryBenchmarkResult:
        """Benchmarks application-process tree resolution and active bindings querying."""
        samples_ms: List[float] = []

        # Warmup
        for _ in range(self.config.warmup_cycles):
            self.app_proc_engine.query_all_application_process_trees(device_id=self.device_id)

        t_start_total = time.perf_counter()
        for _ in range(iterations):
            t0 = time.perf_counter()
            self.app_proc_engine.query_all_application_process_trees(device_id=self.device_id)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (iterations / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= (self.config.target_query_p95_ms / 2.0)
        return QueryBenchmarkResult(
            benchmark_name="app_process_bindings_query",
            sample_count=iterations,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_query_p95_ms / 2.0,
            details={"query_type": "query_all_application_process_trees"},
            scan_proves_safe=False,
        )

    def benchmark_file_app_queries(self, iterations: int = 50) -> QueryBenchmarkResult:
        """Benchmarks file-to-application reverse attribution and footprint queries."""
        samples_ms: List[float] = []
        app_urn = f"urn:systemmind:app:{self.device_id}:com.apple.safari"

        # Warmup
        for _ in range(self.config.warmup_cycles):
            self.file_app_engine.query_files_modified_by_application(app_urn=app_urn, device_id=self.device_id)

        t_start_total = time.perf_counter()
        for _ in range(iterations):
            t0 = time.perf_counter()
            self.file_app_engine.query_files_modified_by_application(app_urn=app_urn, device_id=self.device_id)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (iterations / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= self.config.target_query_p95_ms
        return QueryBenchmarkResult(
            benchmark_name="file_application_mutations_query",
            sample_count=iterations,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_query_p95_ms,
            details={"query_type": "query_files_modified_by_application", "app_urn": app_urn},
            scan_proves_safe=False,
        )

    def benchmark_hardware_os_queries(self, iterations: int = 50) -> QueryBenchmarkResult:
        """Benchmarks current hardware and OS security posture aggregation query."""
        samples_ms: List[float] = []

        # Warmup
        for _ in range(self.config.warmup_cycles):
            self.hardware_os_engine.query_current_system_state(device_id=self.device_id)

        t_start_total = time.perf_counter()
        for _ in range(iterations):
            t0 = time.perf_counter()
            self.hardware_os_engine.query_current_system_state(device_id=self.device_id)
            t1 = time.perf_counter()
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (iterations / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= self.config.target_query_p95_ms
        return QueryBenchmarkResult(
            benchmark_name="hardware_os_current_state_query",
            sample_count=iterations,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=self.config.target_query_p95_ms,
            details={"query_type": "query_current_system_state"},
            scan_proves_safe=False,
        )

    def benchmark_graph_traversal(self, iterations: int = 100) -> QueryBenchmarkResult:
        """Benchmarks in-memory digital twin graph node lookups and relationship traversals."""
        # Seed graph with node and relationships if empty
        root_urn = f"urn:systemmind:host:{self.device_id}"
        if not self.graph.get_entity(root_urn):
            root_node = TwinEntity(
                entity_id=root_urn,
                entity_type=TwinEntityType.HOST,
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                attributes={"hostname": "bench-host"},
                provenance_source="benchmark",
            )
            self.graph.add_entity(root_node)

            for i in range(20):
                child_urn = f"urn:systemmind:proc:{self.device_id}:{i}:1000"
                child_node = TwinEntity(
                    entity_id=child_urn,
                    entity_type=TwinEntityType.PROCESS,
                    ownership=ComponentOwnership.USER_MANAGED,
                    attributes={"pid": i},
                    provenance_source="benchmark",
                )
                self.graph.add_entity(child_node)
                self.graph.add_relationship(
                    TwinRelationship(
                        relation_id=f"rel-{i}",
                        source_id=root_urn,
                        target_id=child_urn,
                        relation_type=TwinRelationType.CONTAINS,
                    )
                )

        samples_ms: List[float] = []
        t_start_total = time.perf_counter()

        for _ in range(iterations):
            t0 = time.perf_counter()
            entity = self.graph.get_entity(root_urn)
            edges = self.graph.get_outgoing_relationships(root_urn)
            t1 = time.perf_counter()
            assert entity is not None
            assert len(edges) >= 20
            samples_ms.append((t1 - t0) * 1000.0)

        total_duration_ms = (time.perf_counter() - t_start_total) * 1000.0
        throughput = (iterations / (total_duration_ms / 1000.0)) if total_duration_ms > 0 else 0.0
        pcts = compute_percentiles(samples_ms)

        passed = pcts.p95_ms <= 5.0
        return QueryBenchmarkResult(
            benchmark_name="in_memory_graph_traversal",
            sample_count=iterations,
            total_duration_ms=total_duration_ms,
            throughput_ops_sec=throughput,
            percentiles=pcts,
            passed_thresholds=passed,
            target_p95_ms=5.0,
            details={"root_urn": root_urn, "outgoing_edges": len(self.graph.get_outgoing_relationships(root_urn))},
            scan_proves_safe=False,
        )

    # -------------------------------------------------------------------------
    # Index Optimization & Query Plan Verification
    # -------------------------------------------------------------------------

    def explain_query_plans(self) -> Dict[str, List[Dict[str, Any]]]:
        """Runs EXPLAIN QUERY PLAN across core views to verify index utilization (INV-BENCH-04)."""
        queries = {
            "historical_timeline": (
                "SELECT timeline_id, category, event_type, timestamp_epoch_ms "
                "FROM v_historical_timeline "
                "WHERE device_id = ? "
                "ORDER BY timestamp_epoch_ms DESC LIMIT 50;"
            ),
            "file_application_mutations": (
                "SELECT file_event_id, app_bundle_id, canonical_path "
                "FROM v_file_application_mutations "
                "WHERE device_id = ? LIMIT 50;"
            ),
            "system_events_seek": (
                "SELECT sequence_number, event_id, event_hash "
                "FROM system_events "
                "WHERE device_id = ? AND event_type = 'PROCESS_SPAWNED' "
                "ORDER BY timestamp_epoch_ms DESC LIMIT 50;"
            ),
            "process_lifecycle_seek": (
                "SELECT event_id, pid, process_name "
                "FROM process_lifecycle_events "
                "WHERE device_id = ? AND event_type = 'PROCESS_SPAWNED' "
                "ORDER BY start_epoch_ms DESC LIMIT 50;"
            ),
        }

        plans: Dict[str, List[Dict[str, Any]]] = {}
        for qname, qsql in queries.items():
            explain_sql = f"EXPLAIN QUERY PLAN {qsql}"
            try:
                cursor = self.conn.execute(explain_sql, (self.device_id,))
                rows = cursor.fetchall()
                plans[qname] = [
                    {"id": r[0], "parent": r[1], "notused": r[2], "detail": r[3]}
                    for r in rows
                ]
            except sqlite3.OperationalError as e:
                plans[qname] = [{"error": str(e)}]
        return plans

    # -------------------------------------------------------------------------
    # Full Orchestration
    # -------------------------------------------------------------------------

    def run_full_benchmark_suite(
        self, scale: int = 100, persist_reports: bool = False
    ) -> DigitalTwinPerformanceReport:
        """Executes all ingestion and state-query benchmarks and returns performance report."""
        report_id = f"rpt-bench-{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        # Ingestion benchmarks
        ing_seq = self.benchmark_sequential_ingestion(count=scale)
        ing_bat = self.benchmark_batch_ingestion(batch_size=scale * 2)
        ing_dup = self.benchmark_duplicate_ingestion(count=scale)
        ing_ooo = self.benchmark_out_of_order_ingestion(count=max(20, scale // 2))

        ing_results = [ing_seq, ing_bat, ing_dup, ing_ooo]

        # Query benchmarks
        qry_tml = self.benchmark_timeline_queries(iterations=min(50, scale))
        qry_app = self.benchmark_app_process_queries(iterations=min(50, scale))
        qry_fil = self.benchmark_file_app_queries(iterations=min(50, scale))
        qry_hos = self.benchmark_hardware_os_queries(iterations=min(50, scale))
        qry_grp = self.benchmark_graph_traversal(iterations=scale)

        qry_results = [qry_tml, qry_app, qry_fil, qry_hos, qry_grp]

        all_passed = all(r.passed_thresholds for r in ing_results) and all(
            r.passed_thresholds for r in qry_results
        )

        if persist_reports:
            for b in ing_results:
                try:
                    self.conn.execute(
                        """
                        INSERT OR REPLACE INTO benchmark_execution_reports (
                            report_id, device_id, benchmark_name, sample_count, total_duration_ms,
                            throughput_ops_sec, p50_latency_ms, p90_latency_ms, p95_latency_ms,
                            p99_latency_ms, passed_thresholds, details_json, executed_at_iso, scan_proves_safe
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        b.to_sqlite_params(self.device_id, f"{report_id}-{b.benchmark_name}"),
                    )
                except sqlite3.OperationalError:
                    pass

            for q in qry_results:
                try:
                    self.conn.execute(
                        """
                        INSERT OR REPLACE INTO benchmark_execution_reports (
                            report_id, device_id, benchmark_name, sample_count, total_duration_ms,
                            throughput_ops_sec, p50_latency_ms, p90_latency_ms, p95_latency_ms,
                            p99_latency_ms, passed_thresholds, details_json, executed_at_iso, scan_proves_safe
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        q.to_sqlite_params(self.device_id, f"{report_id}-{q.benchmark_name}"),
                    )
                except sqlite3.OperationalError:
                    pass
            self.conn.commit()

        summary = {
            "scale": scale,
            "ingestion_benchmarks_count": len(ing_results),
            "query_benchmarks_count": len(qry_results),
            "ingestion_sequential_p95_ms": ing_seq.percentiles.p95_ms,
            "ingestion_batch_throughput_evts_sec": ing_bat.throughput_ops_sec,
            "timeline_query_p95_ms": qry_tml.percentiles.p95_ms,
            "graph_traversal_p95_ms": qry_grp.percentiles.p95_ms,
        }

        return DigitalTwinPerformanceReport(
            report_id=report_id,
            device_id=self.device_id,
            all_passed=all_passed,
            total_benchmarks_run=len(ing_results) + len(qry_results),
            ingestion_benchmarks=ing_results,
            query_benchmarks=qry_results,
            executed_at_iso=now_iso,
            summary=summary,
            scan_proves_safe=False,
        )
