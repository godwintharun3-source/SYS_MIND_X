#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Resource-Use Baseline Inspector.

Day 099: Collect resource-use baselines for selected applications.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional
import uuid

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.resource_baseline import (
    ApplicationResourceBaseline,
    ApplicationResourceBaselineCollector,
    ExecutionState,
    ResourceDeviationResult,
    ResourceSampleInput,
    validate_privacy_boundary,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.resource_baseline import ApplicationResourceBaselineValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 099 Application Resource Baseline Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Resource-Use Baseline Inspector (Day 099)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 099 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application resource baselines")
    parser.add_argument("--app", type=str, metavar="APP_ID", help="Retrieve resource baseline for an application")
    parser.add_argument("--state", type=str, choices=["IDLE", "ACTIVE", "BACKGROUND", "PEAK", "AGGREGATE"], default="ACTIVE", help="Execution state (default: ACTIVE)")
    parser.add_argument("--list-all", action="store_true", help="List all application resource baselines in database")
    parser.add_argument("--record-sample", type=str, metavar="APP_ID", help="Record an empirical telemetry sample for an application")
    parser.add_argument("--evaluate-deviation", type=str, metavar="APP_ID", help="Evaluate telemetry sample against historical baseline (SC-02 protected)")
    parser.add_argument("--rss-mb", type=float, default=100.0, help="Memory RSS in megabytes (for sample/evaluation)")
    parser.add_argument("--cpu", type=float, default=5.0, help="CPU utilization percent (for sample/evaluation)")
    parser.add_argument("--procs", type=int, default=1, help="Process count (for sample/evaluation)")
    parser.add_argument("--threads", type=int, default=4, help="Thread count (for sample)")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.app, args.list_all, args.record_sample, args.evaluate_deviation]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationResourceBaselineValidator.audit(ROOT_DIR)
        if args.json:
            print(json.dumps({
                "valid": result.valid,
                "issues": list(result.issues),
                "module_present": result.module_present,
                "migration_present": result.migration_present,
                "design_note_present": result.design_note_present,
                "tool_present": result.tool_present,
                "ast_safety_valid": result.ast_safety_valid,
                "charter_invariants_valid": result.charter_invariants_valid,
                "functional_verification_valid": result.functional_verification_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Day 099 Resource Baseline Packaging & Invariants Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0030 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03/04): {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nIssues Identified:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 75)
        return 0 if result.valid else 1

    if args.mock:
        collector = ApplicationResourceBaselineCollector()
        baselines, deviations = collector.generate_mock_baselines()
        if args.json:
            print(json.dumps({
                "baselines": [b.to_dict() for b in baselines],
                "deviations": [d.to_dict() for d in deviations],
            }, indent=2))
        else:
            print("=" * 85)
            print("SYSTEM MIND X — Mock Application Resource-Use Baselines")
            print("=" * 85)
            for b in baselines:
                avg_mb = b.avg_memory_rss_bytes / (1024 * 1024)
                peak_mb = b.peak_memory_rss_bytes / (1024 * 1024)
                print(f"Application:            {b.app_id} [{b.execution_state.value}]")
                print(f"Profile URN:            {b.profile_urn}")
                print(f"User Protected (SC-02): {b.is_user_managed_protected}")
                print(f"Samples Recorded:       {b.sample_count} (Window: {b.observation_window_seconds:.1f}s)")
                print(f"Memory RSS Footprint:   Avg: {avg_mb:.1f} MB | Peak: {peak_mb:.1f} MB")
                print(f"CPU Utilization:        Avg: {b.avg_cpu_percent:.1f}% | Peak: {b.peak_cpu_percent:.1f}%")
                print(f"Process / Threads:      Procs: {b.avg_process_count:.1f} (Peak: {b.peak_process_count}) | Threads: {b.avg_thread_count:.1f}")
                print(f"Scan != Safe (SC-03):   {b.scan_proves_safe}")
                print("-" * 85)
            print("Sample Deviation Evaluation:")
            for d in deviations:
                print(f"  App: {d.app_id} | Anomalous: {d.is_anomalous} | Mem Ratio: {d.memory_deviation_factor}x | CPU Ratio: {d.cpu_deviation_factor}x")
                print(f"  Throttling Allowed: {d.is_autonomous_throttling_allowed} | Termination Allowed: {d.is_autonomous_termination_allowed}")
                print(f"  Rationale: {d.rationale}")
            print("=" * 85)
        return 0

    conn = get_database_connection(args.db_path)
    collector = ApplicationResourceBaselineCollector(conn=conn)
    engine = ApplicationProfileEngine(conn=conn)

    state_enum = ExecutionState(args.state)

    if args.record_sample:
        app_id = args.record_sample
        rss_bytes = int(args.rss_mb * 1024 * 1024)
        sample = ResourceSampleInput(
            app_id=app_id,
            execution_state=state_enum,
            memory_rss_bytes=rss_bytes,
            cpu_percent=args.cpu,
            process_count=args.procs,
            thread_count=args.threads,
        )
        profile = engine.get_profile(app_id=app_id)
        baseline = collector.record_sample(sample, profile=profile, conn=conn, save=True)
        if args.json:
            print(json.dumps(baseline.to_dict(), indent=2))
        else:
            avg_mb = baseline.avg_memory_rss_bytes / (1024 * 1024)
            peak_mb = baseline.peak_memory_rss_bytes / (1024 * 1024)
            print(f"Updated Resource Baseline for '{app_id}' [{state_enum.value}]:")
            print(f"  Total Samples:            {baseline.sample_count}")
            print(f"  Avg Memory RSS:           {avg_mb:.2f} MB")
            print(f"  Peak Memory RSS:          {peak_mb:.2f} MB")
            print(f"  Avg CPU:                  {baseline.avg_cpu_percent:.1f}%")
            print(f"  Avg Processes:            {baseline.avg_process_count:.1f}")
            print(f"  User Protected (SC-02):   {baseline.is_user_managed_protected}")
        return 0

    if args.evaluate_deviation:
        app_id = args.evaluate_deviation
        rss_bytes = int(args.rss_mb * 1024 * 1024)
        sample = ResourceSampleInput(
            app_id=app_id,
            execution_state=state_enum,
            memory_rss_bytes=rss_bytes,
            cpu_percent=args.cpu,
            process_count=args.procs,
        )
        result = collector.evaluate_resource_deviation(sample, conn=conn)
        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print(f"Resource Baseline Deviation Evaluation for '{app_id}':")
            print(f"  State:                            {result.execution_state.value}")
            print(f"  Is Anomalous:                     {result.is_anomalous}")
            print(f"  Memory Deviation Factor:          {result.memory_deviation_factor:.2f}x")
            print(f"  CPU Deviation Factor:             {result.cpu_deviation_factor:.2f}x")
            print(f"  Process Deviation Factor:         {result.process_deviation_factor:.2f}x")
            print(f"  User Protected (SC-02):           {result.is_user_managed_protected}")
            print(f"  Autonomous Throttling Allowed:    {result.is_autonomous_throttling_allowed}")
            print(f"  Autonomous Termination Allowed:   {result.is_autonomous_termination_allowed}")
            print(f"  Rationale:                        {result.rationale}")
            print(f"  Scan != Safe (SC-03):             {result.scan_proves_safe}")
        return 0

    if args.app:
        app_id = args.app
        baseline = collector.get_baseline(app_id, execution_state=state_enum, conn=conn)
        if not baseline:
            print(f"No baseline recorded for application '{app_id}' in state '{state_enum.value}'.", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(baseline.to_dict(), indent=2))
        else:
            avg_mb = baseline.avg_memory_rss_bytes / (1024 * 1024)
            peak_mb = baseline.peak_memory_rss_bytes / (1024 * 1024)
            min_mb = baseline.min_memory_rss_bytes / (1024 * 1024)
            print(f"Resource Baseline for '{app_id}' [{state_enum.value}]:")
            print(f"  Profile URN:              {baseline.profile_urn}")
            print(f"  Sample Count:             {baseline.sample_count}")
            print(f"  Observation Window:       {baseline.observation_window_seconds:.1f}s")
            print(f"  Avg Memory RSS:           {avg_mb:.2f} MB")
            print(f"  Peak Memory RSS:          {peak_mb:.2f} MB")
            print(f"  Min Memory RSS:           {min_mb:.2f} MB")
            print(f"  Avg CPU:                  {baseline.avg_cpu_percent:.1f}%")
            print(f"  Peak CPU:                 {baseline.peak_cpu_percent:.1f}%")
            print(f"  Avg Process Count:        {baseline.avg_process_count:.1f}")
            print(f"  Peak Process Count:       {baseline.peak_process_count}")
            print(f"  Avg Thread Count:         {baseline.avg_thread_count:.1f}")
            print(f"  User Protected (SC-02):   {baseline.is_user_managed_protected}")
            print(f"  First Sampled At:         {baseline.first_sampled_at}")
            print(f"  Last Sampled At:          {baseline.last_sampled_at}")
            print(f"  Scan != Safe (SC-03):     {baseline.scan_proves_safe}")
        return 0

    if args.list_all:
        baselines = collector.list_baselines(conn=conn)
        if not baselines:
            print("No application resource baselines currently stored in database.", file=sys.stderr)
            return 0
        if args.json:
            print(json.dumps([b.to_dict() for b in baselines], indent=2))
        else:
            print("=" * 85)
            print("Application Resource-Use Baselines in Database")
            print("=" * 85)
            for b in baselines:
                avg_mb = b.avg_memory_rss_bytes / (1024 * 1024)
                print(f"{b.app_id:<30} [{b.execution_state.value:<10}] Samples: {b.sample_count:<4} RSS: {avg_mb:<6.1f} MB CPU: {b.avg_cpu_percent:<4.1f}% Procs: {b.avg_process_count:<4.1f}")
            print("=" * 85)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
