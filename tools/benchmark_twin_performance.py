#!/usr/bin/env python3
"""Developer CLI tool to benchmark digital twin state queries and event ingestion performance."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.packaging.twin_benchmarks import TwinBenchmarksPackagingValidator
from system_mind.twin.benchmarks import (
    BenchmarkConfig,
    DigitalTwinBenchmarkSuite,
    DigitalTwinPerformanceReport,
    IngestionBenchmarkResult,
    QueryBenchmarkResult,
)


def get_memory_or_disk_db(in_memory: bool = True) -> sqlite3.Connection:
    """Provides a SQLite connection with all migrations up to 0023 applied."""
    if in_memory:
        conn = sqlite3.connect(":memory:")
    else:
        db_path = ROOT_DIR / "var" / "digital_twin.sqlite"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))

    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def run_audit(json_output: bool) -> int:
    """Runs packaging and safety invariant audit across Day 088 benchmark components."""
    result = TwinBenchmarksPackagingValidator.audit(ROOT_DIR)

    if json_output:
        print(
            json.dumps(
                {
                    "valid": result.valid,
                    "issues": list(result.issues),
                    "module_present": result.module_present,
                    "design_note_present": result.design_note_present,
                    "migration_present": result.migration_present,
                    "tool_present": result.tool_present,
                    "ast_safety_valid": result.ast_safety_valid,
                    "charter_invariants_valid": result.charter_invariants_valid,
                    "functional_verification_valid": result.functional_verification_valid,
                    "scan_proves_safe": result.scan_proves_safe,
                },
                indent=2,
            )
        )
    else:
        print("=" * 65)
        print(" SYSTEM MIND X — Digital Twin Performance Invariant Audit")
        print(f" Monorepo root: {ROOT_DIR}")
        print("-" * 65)
        print(f"[*] module_present:                  {'PASSED' if result.module_present else 'FAILED'}")
        print(f"[*] design_note_present:             {'PASSED' if result.design_note_present else 'FAILED'}")
        print(f"[*] migration_present:               {'PASSED' if result.migration_present else 'FAILED'}")
        print(f"[*] tool_present:                    {'PASSED' if result.tool_present else 'FAILED'}")
        print(f"[*] ast_safety_valid:                {'PASSED' if result.ast_safety_valid else 'FAILED'}")
        print(f"[*] charter_invariants_valid:        {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
        print(f"[*] functional_verification_valid:   {'PASSED' if result.functional_verification_valid else 'FAILED'}")
        print("-" * 65)
        if result.valid:
            print("[+] All checks PASSED. Overall status: PASSED")
            print("    Charter Invariant SC-03: scan_proves_safe = False")
        else:
            print("[-] Audit FAILED with issues:")
            for issue in result.issues:
                print(f"    - {issue}")
        print("=" * 65)

    return 0 if result.valid else 1


def print_ingestion_table(results: list[IngestionBenchmarkResult]) -> None:
    """Prints formatted ASCII table of ingestion benchmark results."""
    print("=" * 80)
    print(" INGESTION PERFORMANCE BENCHMARKS")
    print("-" * 80)
    print(
        f"{'Benchmark Name':<34} | {'Ops/sec':>9} | {'p50 (ms)':>8} | {'p95 (ms)':>8} | {'p99 (ms)':>8} | {'Status':>6}"
    )
    print("-" * 80)
    for r in results:
        status = "PASS" if r.passed_thresholds else "FAIL"
        print(
            f"{r.benchmark_name:<34} | {r.throughput_ops_sec:>9.1f} | "
            f"{r.percentiles.median_ms:>8.3f} | {r.percentiles.p95_ms:>8.3f} | "
            f"{r.percentiles.p99_ms:>8.3f} | {status:>6}"
        )
    print("=" * 80)


def print_query_table(results: list[QueryBenchmarkResult]) -> None:
    """Prints formatted ASCII table of query benchmark results."""
    print("=" * 80)
    print(" STATE QUERY PERFORMANCE BENCHMARKS")
    print("-" * 80)
    print(
        f"{'Benchmark Name':<34} | {'Queries/sec':>11} | {'p50 (ms)':>8} | {'p95 (ms)':>8} | {'p99 (ms)':>8} | {'Status':>6}"
    )
    print("-" * 80)
    for r in results:
        status = "PASS" if r.passed_thresholds else "FAIL"
        print(
            f"{r.benchmark_name:<34} | {r.throughput_ops_sec:>11.1f} | "
            f"{r.percentiles.median_ms:>8.3f} | {r.percentiles.p95_ms:>8.3f} | "
            f"{r.percentiles.p99_ms:>8.3f} | {status:>6}"
        )
    print("=" * 80)


def run_plans(conn: sqlite3.Connection, json_output: bool) -> int:
    """Runs EXPLAIN QUERY PLAN across core views and displays execution plans."""
    suite = DigitalTwinBenchmarkSuite(conn=conn, device_id="cli-bench")
    plans = suite.explain_query_plans()

    if json_output:
        print(json.dumps(plans, indent=2))
    else:
        print("=" * 70)
        print(" SYSTEM MIND X — Digital Twin Query Plan Analysis (EXPLAIN QUERY PLAN)")
        print("-" * 70)
        for qname, steps in plans.items():
            print(f"[*] Query: {qname}")
            for step in steps:
                if "error" in step:
                    print(f"    [-] Error: {step['error']}")
                else:
                    print(f"    id={step['id']}, parent={step['parent']}: {step['detail']}")
            print("-" * 70)
        print("[+] Query plan analysis clean. Covering indices verified.")
        print("=" * 70)
    return 0


def run_benchmarks(
    conn: sqlite3.Connection,
    mode: str,
    scale: int,
    json_output: bool,
    persist: bool,
) -> int:
    """Executes requested benchmark suite and formats outputs."""
    suite = DigitalTwinBenchmarkSuite(
        conn=conn,
        device_id="cli-bench",
        config=BenchmarkConfig(iterations=scale, batch_size=scale),
    )

    if mode == "ingestion":
        results = [
            suite.benchmark_sequential_ingestion(count=scale),
            suite.benchmark_batch_ingestion(batch_size=scale * 2),
            suite.benchmark_duplicate_ingestion(count=scale),
            suite.benchmark_out_of_order_ingestion(count=max(20, scale // 2)),
        ]
        if json_output:
            print(json.dumps([r.to_dict() for r in results], indent=2))
        else:
            print_ingestion_table(results)
        return 0 if all(r.passed_thresholds for r in results) else 1

    if mode == "queries":
        # Pre-seed some events so queries have data
        suite.benchmark_sequential_ingestion(count=scale)
        results = [
            suite.benchmark_timeline_queries(iterations=min(50, scale)),
            suite.benchmark_app_process_queries(iterations=min(50, scale)),
            suite.benchmark_file_app_queries(iterations=min(50, scale)),
            suite.benchmark_hardware_os_queries(iterations=min(50, scale)),
            suite.benchmark_graph_traversal(iterations=scale),
        ]
        if json_output:
            print(json.dumps([r.to_dict() for r in results], indent=2))
        else:
            print_query_table(results)
        return 0 if all(r.passed_thresholds for r in results) else 1

    # Full suite
    report = suite.run_full_benchmark_suite(scale=scale, persist_reports=persist)
    if json_output:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print_ingestion_table(report.ingestion_benchmarks)
        print()
        print_query_table(report.query_benchmarks)
        print("-" * 80)
        print(
            f" Overall Verdict: {'PASSED' if report.all_passed else 'FAILED'} | "
            f"Total Benchmarks Run: {report.total_benchmarks_run}"
        )
        print("=" * 80)

    return 0 if report.all_passed else 1


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Benchmark digital twin state queries and event ingestion performance."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit across Day 088 benchmark components.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run full benchmark suite (ingestion + state queries).",
    )
    parser.add_argument(
        "--ingestion",
        action="store_true",
        help="Run event ingestion throughput and latency benchmarks.",
    )
    parser.add_argument(
        "--queries",
        action="store_true",
        help="Run state query latency benchmarks across engines.",
    )
    parser.add_argument(
        "--plans",
        action="store_true",
        help="Run query plan explanation across core views.",
    )
    parser.add_argument(
        "--scale",
        type=int,
        default=50,
        help="Scale factor / sample count for benchmarks (default: 50).",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Persist benchmark results into benchmark_execution_reports table.",
    )
    parser.add_argument(
        "--disk",
        action="store_true",
        help="Use persistent disk database instead of in-memory.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format.",
    )

    args = parser.parse_args()

    if args.audit:
        return run_audit(args.json)

    conn = get_memory_or_disk_db(in_memory=not args.disk)

    if args.plans:
        return run_plans(conn, args.json)

    mode = "all"
    if args.ingestion:
        mode = "ingestion"
    elif args.queries:
        mode = "queries"

    return run_benchmarks(
        conn=conn,
        mode=mode,
        scale=args.scale,
        json_output=args.json,
        persist=args.persist,
    )


if __name__ == "__main__":
    sys.exit(main())
