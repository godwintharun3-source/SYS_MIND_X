"""Unit, integration, performance, and safety tests for Day 088 Digital Twin Performance Benchmarking."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.packaging.twin_benchmarks import (
    TwinBenchmarksAuditResult,
    TwinBenchmarksPackagingValidator,
)
from system_mind.twin.benchmarks import (
    BenchmarkConfig,
    DigitalTwinBenchmarkSuite,
    DigitalTwinPerformanceReport,
    IngestionBenchmarkResult,
    LatencyPercentiles,
    QueryBenchmarkResult,
    compute_percentiles,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0023 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0023_up_and_down_lifecycle(memory_db: sqlite3.Connection):
    """Validates that migration 0023 UP creates schema/indices and DOWN cleanly drops them."""
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='benchmark_execution_reports';"
    )
    assert cursor.fetchone() is not None

    # Check indices exist
    for idx_name in [
        "idx_sys_events_composite_seek",
        "idx_proc_lifecycle_composite_seek",
        "idx_file_lifecycle_composite_seek",
        "idx_missing_detections_composite_seek",
    ]:
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?;",
            (idx_name,),
        )
        assert cursor.fetchone() is not None, f"Index {idx_name} missing"

    # Verify check constraint for scan_proves_safe = 0
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO benchmark_execution_reports (
                report_id, device_id, benchmark_name, sample_count, total_duration_ms,
                throughput_ops_sec, p50_latency_ms, p90_latency_ms, p95_latency_ms,
                p99_latency_ms, passed_thresholds, details_json, executed_at_iso, scan_proves_safe
            ) VALUES ('r-bad', 'dev-1', 'bench_1', 10, 5.0, 2000.0, 0.5, 0.8, 0.9, 1.0, 1, '{}', '2026-11-23T00:00:00Z', 1);
            """
        )

    # Test DOWN migration
    mig_file = (
        ROOT_DIR
        / "src/system_mind/database/migrations/0023_performance_indices_and_query_optimization.sql"
    )
    sql = mig_file.read_text(encoding="utf-8")
    down_sql = sql.split("-- DOWN")[1]
    memory_db.executescript(down_sql)

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='benchmark_execution_reports';"
    )
    assert cursor.fetchone() is None

    # Re-apply UP migration
    up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
    memory_db.executescript(up_sql)


def test_dataclass_invariants_and_charter_contracts():
    """Enforces non-negotiable Charter invariant SC-03: scan_proves_safe is NEVER True."""
    # BenchmarkConfig validation
    cfg = BenchmarkConfig(iterations=100, warmup_cycles=5)
    assert cfg.iterations == 100

    with pytest.raises(ValueError, match="iterations must be at least 1"):
        BenchmarkConfig(iterations=0)

    with pytest.raises(ValueError, match="Charter invariant violation"):
        BenchmarkConfig(scan_proves_safe=True)

    pcts = LatencyPercentiles(
        min_ms=0.1,
        max_ms=1.5,
        mean_ms=0.5,
        median_ms=0.4,
        p90_ms=0.8,
        p95_ms=1.0,
        p99_ms=1.4,
        stddev_ms=0.2,
    )
    assert pcts.to_dict()["median_ms"] == 0.4

    # IngestionBenchmarkResult invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        IngestionBenchmarkResult(
            benchmark_name="test_ingestion",
            sample_count=100,
            total_duration_ms=50.0,
            throughput_ops_sec=2000.0,
            percentiles=pcts,
            passed_thresholds=True,
            target_p95_ms=10.0,
            scan_proves_safe=True,  # VIOLATION!
        )

    # QueryBenchmarkResult invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        QueryBenchmarkResult(
            benchmark_name="test_query",
            sample_count=100,
            total_duration_ms=50.0,
            throughput_ops_sec=2000.0,
            percentiles=pcts,
            passed_thresholds=True,
            target_p95_ms=50.0,
            scan_proves_safe=True,  # VIOLATION!
        )

    # DigitalTwinPerformanceReport invariant SC-03
    with pytest.raises(ValueError, match="Charter invariant violation"):
        DigitalTwinPerformanceReport(
            report_id="rep-1",
            device_id="dev-1",
            all_passed=True,
            total_benchmarks_run=2,
            ingestion_benchmarks=[],
            query_benchmarks=[],
            executed_at_iso="2026-11-23T00:00:00Z",
            scan_proves_safe=True,  # VIOLATION!
        )


def test_statistical_percentile_calculation():
    """Validates compute_percentiles statistical correctness across samples."""
    # Test empty or single sample
    empty_pct = compute_percentiles([])
    assert empty_pct.median_ms == 0.0

    single_pct = compute_percentiles([10.0])
    assert single_pct.min_ms == 10.0
    assert single_pct.max_ms == 10.0
    assert single_pct.mean_ms == 10.0
    assert single_pct.median_ms == 10.0
    assert single_pct.p95_ms == 10.0

    # Test 100 uniform samples from 1.0 to 100.0 ms
    samples = [float(i) for i in range(1, 101)]
    pcts = compute_percentiles(samples)
    assert pcts.min_ms == 1.0
    assert pcts.max_ms == 100.0
    assert pcts.median_ms == 50.0
    assert abs(pcts.mean_ms - 50.5) < 0.01
    assert pcts.p90_ms == 90.0
    assert pcts.p95_ms == 95.0
    assert pcts.p99_ms == 99.0


def test_sequential_event_ingestion_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks sequential event ingestion against NFR-PERF-01 (p95 <= 10.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=30, warmup_cycles=3),
    )
    result = suite.benchmark_sequential_ingestion(count=30)
    assert result.benchmark_name == "sequential_event_ingestion"
    assert result.sample_count == 30
    assert result.throughput_ops_sec > 100.0
    assert result.percentiles.p95_ms <= 10.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_batch_event_ingestion_throughput(memory_db: sqlite3.Connection):
    """Benchmarks batch ingestion against NFR-PERF-01 (throughput >= 1000 ops/sec)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=5, warmup_cycles=2),
    )
    result = suite.benchmark_batch_ingestion(batch_size=100)
    assert result.benchmark_name == "batched_event_ingestion"
    assert result.sample_count == 100
    assert result.throughput_ops_sec >= 1000.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_duplicate_rejection_latency(memory_db: sqlite3.Connection):
    """Benchmarks duplicate rejection latency against NFR-PERF-01 (p95 <= 2.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=30, warmup_cycles=3),
    )
    result = suite.benchmark_duplicate_ingestion(count=30)
    assert result.benchmark_name == "duplicate_rejection_ingestion"
    assert result.sample_count == 30
    assert result.percentiles.p95_ms <= 2.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_out_of_order_retroactive_ingestion_overhead(memory_db: sqlite3.Connection):
    """Benchmarks out-of-order retroactive ingestion overhead (p95 <= 15.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=20, warmup_cycles=2),
    )
    result = suite.benchmark_out_of_order_ingestion(count=20)
    assert result.benchmark_name == "out_of_order_retroactive_ingestion"
    assert result.percentiles.p95_ms <= 15.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_timeline_query_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks historical timeline query latency against NFR-PERF-02 (p95 <= 50.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=15, warmup_cycles=2),
    )
    result = suite.benchmark_timeline_queries(iterations=15)
    assert result.benchmark_name == "historical_timeline_multi_source_query"
    assert result.sample_count == 15
    assert result.percentiles.p95_ms <= 50.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_app_process_query_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks app-process bindings query latency against NFR-PERF-02 (p95 <= 50.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=15, warmup_cycles=2),
    )
    result = suite.benchmark_app_process_queries(iterations=15)
    assert result.benchmark_name == "app_process_bindings_query"
    assert result.percentiles.p95_ms <= 50.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_file_app_query_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks file-to-application queries against NFR-PERF-02 (p95 <= 50.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=15, warmup_cycles=2),
    )
    result = suite.benchmark_file_app_queries(iterations=15)
    assert result.benchmark_name == "file_application_mutations_query"
    assert result.percentiles.p95_ms <= 50.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_hardware_os_query_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks hardware & OS state queries against NFR-PERF-02 (p95 <= 50.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=15, warmup_cycles=2),
    )
    result = suite.benchmark_hardware_os_queries(iterations=15)
    assert result.benchmark_name == "hardware_os_current_state_query"
    assert result.percentiles.p95_ms <= 50.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_graph_traversal_benchmark(memory_db: sqlite3.Connection):
    """Benchmarks in-memory graph entity and relationship traversal (p95 <= 5.0ms)."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-test-bench",
        config=BenchmarkConfig(iterations=20, warmup_cycles=2),
    )
    result = suite.benchmark_graph_traversal(iterations=20)
    assert result.benchmark_name == "in_memory_graph_traversal"
    assert result.percentiles.p95_ms <= 5.0
    assert result.passed_thresholds is True
    assert result.scan_proves_safe is False


def test_explain_query_plans_index_utilization(memory_db: sqlite3.Connection):
    """Verifies that query execution plans utilize indexes without unindexed scans."""
    suite = DigitalTwinBenchmarkSuite(conn=memory_db, device_id="dev-test-bench")
    plans = suite.explain_query_plans()

    assert "historical_timeline" in plans
    assert "file_application_mutations" in plans
    assert "system_events_seek" in plans
    assert "process_lifecycle_seek" in plans

    # Verify no errors in query plan evaluation
    for qname, plan_rows in plans.items():
        for step in plan_rows:
            assert "error" not in step, f"Query plan error in {qname}: {step.get('error')}"

    # Verify composite index seeks
    sys_plan = " ".join(r["detail"] for r in plans["system_events_seek"])
    assert "idx_sys_events_composite_seek" in sys_plan

    proc_plan = " ".join(r["detail"] for r in plans["process_lifecycle_seek"])
    assert "idx_proc_lifecycle_composite_seek" in proc_plan


def test_full_benchmark_suite_report_and_persistence(memory_db: sqlite3.Connection):
    """Executes full benchmark suite, generates report, and persists audit record."""
    suite = DigitalTwinBenchmarkSuite(
        conn=memory_db,
        device_id="dev-full-bench",
        config=BenchmarkConfig(iterations=10, warmup_cycles=2),
    )
    report = suite.run_full_benchmark_suite(scale=10, persist_reports=True)

    assert report.all_passed is True
    assert report.total_benchmarks_run == 9
    assert len(report.ingestion_benchmarks) == 4
    assert len(report.query_benchmarks) == 5
    assert report.scan_proves_safe is False

    # Verify persistence in benchmark_execution_reports
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT COUNT(*), SUM(passed_thresholds), SUM(scan_proves_safe) FROM benchmark_execution_reports WHERE device_id = ?;",
        (suite.device_id,),
    )
    row = cursor.fetchone()
    assert row is not None
    assert row[0] == 9  # 9 records persisted
    assert row[1] == 9  # all passed
    assert row[2] == 0  # scan_proves_safe = 0 across all


def test_ast_safety_zero_ambient_shell():
    """Inspects AST of Day 088 implementation files to ensure zero shell invocation."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/twin/benchmarks.py",
        ROOT_DIR / "src/system_mind/packaging/twin_benchmarks.py",
        ROOT_DIR / "tools/benchmark_twin_performance.py",
    ]

    forbidden_calls = {"system", "popen", "spawn"}

    for fpath in files_to_check:
        tree = ast.parse(fpath.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    assert node.func.attr not in forbidden_calls, (
                        f"Forbidden call {node.func.attr} found in {fpath}"
                    )
                elif isinstance(node.func, ast.Name):
                    assert node.func.id not in forbidden_calls, (
                        f"Forbidden call {node.func.id} found in {fpath}"
                    )


def test_packaging_validator_audit():
    """Runs packaging validator audit and checks that all 7 checks pass."""
    audit = TwinBenchmarksPackagingValidator.audit(ROOT_DIR)
    assert audit.valid is True
    assert audit.scan_proves_safe is False
    assert len(audit.issues) == 0
    assert audit.module_present is True
    assert audit.migration_present is True
    assert audit.design_note_present is True
    assert audit.tool_present is True
    assert audit.ast_safety_valid is True
    assert audit.charter_invariants_valid is True
    assert audit.functional_verification_valid is True
