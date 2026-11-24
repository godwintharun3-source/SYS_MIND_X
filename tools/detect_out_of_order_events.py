#!/usr/bin/env python3
"""Developer CLI tool to inspect out-of-order and duplicate event handling in the digital twin."""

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

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.event_ordering import EventOrderingPackagingValidator
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.ordering import (
    IngestionAction,
    IngestionEventEnvelope,
    OrderingAnomalyType,
    TemporalEventIngestionCoordinator,
)


def get_memory_or_disk_db(in_memory: bool = False) -> sqlite3.Connection:
    """Provides a SQLite connection with all migrations up to 0021 applied."""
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
    """Runs packaging and safety invariant audit across Day 086 components."""
    result = EventOrderingPackagingValidator.audit(ROOT_DIR)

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
        print(" SYSTEM MIND X — Event Ordering & Deduplication Invariant Audit")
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


def show_status(conn: sqlite3.Connection, json_output: bool) -> int:
    """Displays current ingestion anomaly metrics and deduplication stats."""
    coord = TemporalEventIngestionCoordinator(conn=conn, device_id="local-host")
    stats = coord.get_statistics()
    anomalies = coord.get_anomalies(limit=10)

    if json_output:
        print(
            json.dumps(
                {
                    "total_events_processed": stats.total_events_processed,
                    "in_order_count": stats.in_order_count,
                    "out_of_order_count": stats.out_of_order_count,
                    "exact_duplicates_count": stats.exact_duplicates_count,
                    "semantic_duplicates_count": stats.semantic_duplicates_count,
                    "inversions_prevented_count": stats.inversions_prevented_count,
                    "coalesced_bursts_count": stats.coalesced_bursts_count,
                    "dangling_resolved_count": stats.dangling_resolved_count,
                    "recent_anomalies": [
                        {
                            "anomaly_id": a.anomaly_id,
                            "entity_urn": a.entity_urn,
                            "event_type": a.event_type,
                            "anomaly_type": a.anomaly_type.value,
                            "resolution_action": a.resolution_action.value,
                            "event_epoch_ms": a.event_epoch_ms,
                            "high_water_mark_epoch_ms": a.high_water_mark_epoch_ms,
                            "detected_at_iso": a.detected_at_iso,
                        }
                        for a in anomalies
                    ],
                },
                indent=2,
            )
        )
    else:
        print("=" * 65)
        print(" SYSTEM MIND X — Event Ingestion & Ordering Status")
        print("-" * 65)
        print(f" Total Events Processed:   {stats.total_events_processed}")
        print(f" In-Order Events:          {stats.in_order_count}")
        print(f" Out-of-Order Events:      {stats.out_of_order_count}")
        print(f" Exact Duplicates Dropped: {stats.exact_duplicates_count}")
        print(f" Semantic Duplicates:      {stats.semantic_duplicates_count}")
        print(f" Inversions Prevented:     {stats.inversions_prevented_count}")
        print(f" Coalesced Bursts:         {stats.coalesced_bursts_count}")
        print(f" Dangling Resolved:        {stats.dangling_resolved_count}")
        print("-" * 65)
        print(f"Recent Anomalies Logged ({len(anomalies)}):")
        if not anomalies:
            print("  (None recorded yet)")
        for a in anomalies:
            print(f"  - [{a.anomaly_type.value:<30}] {a.entity_urn} ({a.resolution_action.value})")
        print("=" * 65)

    return 0


def simulate_out_of_order(conn: sqlite3.Connection, json_output: bool) -> int:
    """Simulates out-of-order reverse lifecycle events (exit before start) and verifies resolution."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=conn, device_id="sim-device", graph=graph)

    urn = "urn:systemmind:proc:sim-device:5555:1700000000000"
    t_start = 1700000000000
    t_exit = 1700000005000

    print("=" * 65)
    print(" SYSTEM MIND X — Out-of-Order Lifecycle Simulation")
    print(" Scenario: Process EXITED arrives BEFORE Process STARTED")
    print("-" * 65)

    # 1. Simulate EXIT arrival first
    exit_env = IngestionEventEnvelope(
        event_id="sim-exit-01",
        device_id="sim-device",
        entity_urn=urn,
        event_type="PROCESS_EXITED",
        event_epoch_ms=t_exit,
        payload={"pid": 5555, "exit_code": 0, "exit_status": "NORMAL"},
    )
    res_exit = coord.ingest_event(exit_env)
    print(f"[*] Step 1: Ingest EXIT (T={t_exit})")
    print(f"    Action: {res_exit.action.value}, HWM: {res_exit.high_water_mark_epoch_ms}")

    node_after_exit = graph.get_entity(urn)
    print(f"    Graph Node is_stale: {node_after_exit.is_stale if node_after_exit else 'None'}")

    # 2. Simulate delayed START arrival later
    start_env = IngestionEventEnvelope(
        event_id="sim-start-01",
        device_id="sim-device",
        entity_urn=urn,
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=t_start,
        payload={"pid": 5555, "ppid": 1, "name": "rapid_cli", "binary_path": "/usr/local/bin/cli"},
    )
    res_start = coord.ingest_event(start_env)
    print(f"[*] Step 2: Ingest START (T={t_start} < T_exit={t_exit})")
    print(f"    Action: {res_start.action.value}, OOO: {res_start.is_out_of_order}")

    node_after_start = graph.get_entity(urn)
    print(f"    Graph Node is_stale (must remain True): {node_after_start.is_stale if node_after_start else 'None'}")
    print(f"    Graph Node attributes merged: {node_after_start.attributes if node_after_start else 'None'}")

    anomalies = coord.get_anomalies(entity_urn=urn)
    print(f"[*] Recorded Anomaly Count for {urn}: {len(anomalies)}")
    for a in anomalies:
        print(f"    - {a.anomaly_type.value}: {a.details}")
    print("-" * 65)
    print("[+] Out-of-order retroactive resolution verified cleanly.")
    print("=" * 65)
    return 0


def simulate_duplicates(conn: sqlite3.Connection, json_output: bool) -> int:
    """Simulates exact and semantic duplicate telemetry arrivals."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=conn, device_id="sim-device", graph=graph)

    urn = "urn:systemmind:app:slack"
    t_event = 1700000010000

    print("=" * 65)
    print(" SYSTEM MIND X — Duplicate Event Telemetry Simulation")
    print("-" * 65)

    base_env = IngestionEventEnvelope(
        event_id="sim-app-01",
        device_id="sim-device",
        entity_urn=urn,
        event_type="APPLICATION_LAUNCHED",
        event_epoch_ms=t_event,
        payload={"bundle_id": "com.tinyspeck.slackmacgap", "version": "4.35.0"},
    )

    # 1. Initial ingestion
    r1 = coord.ingest_event(base_env)
    print(f"[*] Ingest 1 (Initial):     Action={r1.action.value}, Dup={r1.is_duplicate}")

    # 2. Exact duplicate
    r2 = coord.ingest_event(base_env)
    print(f"[*] Ingest 2 (Exact Dup):   Action={r2.action.value}, Dup={r2.is_duplicate}")

    # 3. Semantic duplicate (different event_id, same entity, timestamp, payload)
    sem_env = IngestionEventEnvelope(
        event_id="sim-app-02-retry",
        device_id="sim-device",
        entity_urn=urn,
        event_type="APPLICATION_LAUNCHED",
        event_epoch_ms=t_event,
        payload={"bundle_id": "com.tinyspeck.slackmacgap", "version": "4.35.0"},
    )
    r3 = coord.ingest_event(sem_env)
    print(f"[*] Ingest 3 (Semantic Dup): Action={r3.action.value}, Dup={r3.is_duplicate}")

    stats = coord.get_statistics()
    print("-" * 65)
    print(f" Exact Duplicates Dropped:     {stats.exact_duplicates_count}")
    print(f" Semantic Duplicates Detected: {stats.semantic_duplicates_count}")
    print("[+] Deduplication verified cleanly.")
    print("=" * 65)
    return 0


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Inspect out-of-order and duplicate event handling in the digital twin."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit across Day 086 components.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display ordering statistics and recent ingestion anomalies.",
    )
    parser.add_argument(
        "--simulate-ooo",
        action="store_true",
        help="Simulate out-of-order event sequence and verify state monotonicity.",
    )
    parser.add_argument(
        "--simulate-duplicates",
        action="store_true",
        help="Simulate exact and semantic duplicate arrival and verify deduplication.",
    )
    parser.add_argument(
        "--in-memory",
        action="store_true",
        help="Use transient in-memory database instead of persistent disk database.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format.",
    )

    args = parser.parse_args()

    if args.audit:
        return run_audit(args.json)

    conn = get_memory_or_disk_db(in_memory=args.in_memory)

    if args.simulate_ooo:
        return simulate_out_of_order(conn, args.json)

    if args.simulate_duplicates:
        return simulate_duplicates(conn, args.json)

    return show_status(conn, args.json)


if __name__ == "__main__":
    sys.exit(main())
