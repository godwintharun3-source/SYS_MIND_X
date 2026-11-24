#!/usr/bin/env python3
"""Developer CLI tool to inspect missing event detection and reconciliation in the digital twin."""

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
from system_mind.packaging.missing_events import MissingEventsPackagingValidator
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.missing_events import (
    MissingEventDetectionRecord,
    MissingEventReason,
    MissingEventReconciliationEngine,
    MissingEventStatus,
    SyntheticEventRecord,
)
from system_mind.twin.models import TwinEntity, TwinEntityType


def get_memory_or_disk_db(in_memory: bool = False) -> sqlite3.Connection:
    """Provides a SQLite connection with all migrations up to 0022 applied."""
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
    """Runs packaging and safety invariant audit across Day 087 components."""
    result = MissingEventsPackagingValidator.audit(ROOT_DIR)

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
        print(" SYSTEM MIND X — Missing Events & Reconciliation Audit")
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
    """Displays current missing event reconciliation summary and recent detections."""
    engine = MissingEventReconciliationEngine(conn=conn, device_id="local-host")
    summary = engine.get_reconciliation_summary()
    detections = engine.get_detections(limit=10)

    if json_output:
        print(
            json.dumps(
                {
                    "total_detections": summary.total_detections,
                    "reconciled_count": summary.reconciled_count,
                    "unobserved_terminations_count": summary.unobserved_terminations_count,
                    "unobserved_inceptions_count": summary.unobserved_inceptions_count,
                    "sequence_gaps_count": summary.sequence_gaps_count,
                    "synthetic_events_emitted_count": summary.synthetic_events_emitted_count,
                    "mean_confidence_score": summary.mean_confidence_score,
                    "recent_detections": [
                        {
                            "detection_id": d.detection_id,
                            "entity_urn": d.entity_urn,
                            "domain": d.domain,
                            "reason": d.reason.value,
                            "inferred_event_type": d.inferred_event_type,
                            "inferred_epoch_ms": d.inferred_epoch_ms,
                            "confidence_score": d.confidence_score,
                            "status": d.status.value,
                            "detected_at_iso": d.detected_at_iso,
                        }
                        for d in detections
                    ],
                },
                indent=2,
            )
        )
    else:
        print("=" * 65)
        print(" SYSTEM MIND X — Missing Events & Reconciliation Status")
        print("-" * 65)
        print(f" Total Detections:           {summary.total_detections}")
        print(f" Reconciled Detections:      {summary.reconciled_count}")
        print(f" Unobserved Terminations:    {summary.unobserved_terminations_count}")
        print(f" Unobserved Inceptions:      {summary.unobserved_inceptions_count}")
        print(f" Sequence Gaps:              {summary.sequence_gaps_count}")
        print(f" Synthetic Events Emitted:   {summary.synthetic_events_emitted_count}")
        print(f" Mean Inferred Confidence:   {summary.mean_confidence_score:.3f}")
        print("-" * 65)
        print(f"Recent Missing Event Detections ({len(detections)}):")
        if not detections:
            print("  (None recorded yet)")
        for d in detections:
            print(
                f"  - [{d.reason.value:<26}] {d.entity_urn} -> {d.inferred_event_type} (conf: {d.confidence_score:.2f})"
            )
        print("=" * 65)

    return 0


def simulate_missing_exit(conn: sqlite3.Connection, json_output: bool) -> int:
    """Simulates an unobserved process termination across a collector outage gap."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=conn, device_id="sim-device", graph=graph)

    urn = "urn:systemmind:proc:sim-device:8888:1700000000000"
    t_start = 1700000000000
    t_last_seen = 1700000030000  # 30 seconds after start
    t_sweep_done = 1700000090000  # 60 second gap after last seen

    print("=" * 65)
    print(" SYSTEM MIND X — Unobserved Process Termination Simulation")
    print(" Scenario: Process vanishes during 60s collector outage gap")
    print("-" * 65)

    # 1. Add active entity to digital twin graph
    proc_entity = TwinEntity(
        entity_id=urn,
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 8888, "name": "worker_daemon", "spawn_epoch_ms": t_start},
        provenance_source="collector.macos_process",
    )
    graph.add_entity(proc_entity)
    print(f"[*] Step 1: Active entity initialized in graph (PID=8888, T_start={t_start})")

    # 2. Reconcile unobserved termination
    detection, _ = engine.reconcile_unobserved_termination(
        entity_urn=urn,
        domain="process",
        last_observed_epoch_ms=t_last_seen,
        sweep_completed_epoch_ms=t_sweep_done,
        gap_id="gap-sim-01",
        ownership=ComponentOwnership.USER_MANAGED,
        details={"pid": 8888, "reason": "missing_from_sweep"},
    )

    print(f"[*] Step 2: Termination reconciled across [{t_last_seen} -> {t_sweep_done}]")
    print(f"    Detection ID:          {detection.detection_id}")
    print(f"    Inferred Event:        {detection.inferred_event_type}")
    print(f"    Inferred Exit Time:    {detection.inferred_epoch_ms} (Midpoint: +30s)")
    print(f"    Confidence Discount:   {detection.confidence_score:.2f} (Epistemic discounting)")
    print(f"    Status:                {detection.status.value}")

    # 3. Verify digital twin graph stale state
    entity_after = graph.get_entity(urn)
    print(f"[*] Step 3: Graph entity stale state: is_stale={entity_after.is_stale if entity_after else 'None'}")
    print(f"    Attributes: {entity_after.attributes if entity_after else 'None'}")
    print("-" * 65)
    print("[+] Synthetic exit applied and graph reconciled cleanly.")
    print("=" * 65)
    return 0


def simulate_missing_start(conn: sqlite3.Connection, json_output: bool) -> int:
    """Simulates an unobserved process inception (observed mid-flight or upon exit)."""
    graph = DigitalTwinGraph()
    engine = MissingEventReconciliationEngine(conn=conn, device_id="sim-device", graph=graph)

    urn = "urn:systemmind:proc:sim-device:9999:1700000060000"
    t_observed = 1700000060000
    t_sweep_start = 1700000000000

    print("=" * 65)
    print(" SYSTEM MIND X — Unobserved Process Inception Simulation")
    print(" Scenario: Process exit observed for un-tracked entity")
    print("-" * 65)

    detection, _ = engine.reconcile_unobserved_inception(
        entity_urn=urn,
        domain="process",
        observed_epoch_ms=t_observed,
        first_observation_event_type="PROCESS_EXITED",
        collector_sweep_start_epoch_ms=t_sweep_start,
        gap_id="gap-sim-02",
        ownership=ComponentOwnership.USER_MANAGED,
        details={"pid": 9999, "name": "transient_tool", "exit_code": 0},
    )

    print(f"[*] Reconciled Inception for {urn}")
    print(f"    Detection ID:          {detection.detection_id}")
    print(f"    Inferred Event:        {detection.inferred_event_type}")
    print(f"    Inferred Spawn Time:   {detection.inferred_epoch_ms}")
    print(f"    Confidence Discount:   {detection.confidence_score:.2f}")

    entity = graph.get_entity(urn)
    print(f"[*] Synthetic Node in Graph: {entity.urn if entity else 'None'}")
    print("-" * 65)
    print("[+] Synthetic spawn synthesized and lineage backfilled cleanly.")
    print("=" * 65)
    return 0


def simulate_sequence_gap(conn: sqlite3.Connection, json_output: bool) -> int:
    """Simulates dropped telemetry frames causing monotonic sequence jumps."""
    engine = MissingEventReconciliationEngine(conn=conn, device_id="sim-device")

    print("=" * 65)
    print(" SYSTEM MIND X — Monotonic Telemetry Sequence Gap Simulation")
    print(" Scenario: Stream sequence advances from 2 directly to 6")
    print("-" * 65)

    # 1. Continuous events
    r1 = engine.track_sequence_continuity(source_stream_id="es-stream-01", sequence_number=1)
    r2 = engine.track_sequence_continuity(source_stream_id="es-stream-01", sequence_number=2)
    print(f"[*] Ingest Seq 1: Gap detected = {r1 is not None}")
    print(f"[*] Ingest Seq 2: Gap detected = {r2 is not None}")

    # 2. Jump in sequence
    r3 = engine.track_sequence_continuity(source_stream_id="es-stream-01", sequence_number=6)
    print(f"[*] Ingest Seq 6 (Expected 3): Gap detected = {r3 is not None}")
    if r3:
        print(f"    Detection ID:          {r3.detection_id}")
        print(f"    Expected Seq:          {r3.expected_seq_number}")
        print(f"    Actual Seq:            {r3.actual_seq_number}")
        print(f"    Missing Count:         {r3.missing_count}")
        print(f"    Confidence:            {r3.confidence_score:.2f}")

    print("-" * 65)
    print("[+] Sequence discontinuity recorded without crashing telemetry ingestion.")
    print("=" * 65)
    return 0


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Inspect missing event detection and reconciliation in the digital twin."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit across Day 087 components.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Display missing event reconciliation summary and recent detections.",
    )
    parser.add_argument(
        "--simulate-missing-exit",
        action="store_true",
        help="Simulate unobserved process termination across a collector gap.",
    )
    parser.add_argument(
        "--simulate-missing-start",
        action="store_true",
        help="Simulate unobserved process inception backfill.",
    )
    parser.add_argument(
        "--simulate-sequence-gap",
        action="store_true",
        help="Simulate monotonic telemetry sequence counter gap.",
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

    if args.simulate_missing_exit:
        return simulate_missing_exit(conn, args.json)

    if args.simulate_missing_start:
        return simulate_missing_start(conn, args.json)

    if args.simulate_sequence_gap:
        return simulate_sequence_gap(conn, args.json)

    return show_status(conn, args.json)


if __name__ == "__main__":
    sys.exit(main())
