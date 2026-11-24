#!/usr/bin/env python3
"""Developer CLI tool to detect file creation, modification, and deletion events from monitored roots, audit invariants, and simulate lifecycle transitions."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List

# Add src to pythonpath
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from system_mind.core.types import ComponentOwnership
from system_mind.files.models import FileCategory, FileTrustState
from system_mind.packaging.file_lifecycle import FileLifecycleValidator
from system_mind.twin.event_store import SystemEventStore
from system_mind.twin.file_lifecycle import (
    DEFAULT_MONITORED_ROOTS,
    DEFAULT_PRIVACY_EXCLUSIONS,
    FileDetectionSource,
    FileLifecycleDiff,
    FileLifecycleEvent,
    FileLifecycleEventType,
    FileLifecycleManager,
    FileLifecycleTracker,
    MonitoredRootConfig,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.identity import StableEntityIdGenerator
from system_mind.twin.models import TwinEntity, TwinEntityType


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Applies all SQLite schema migrations from 0001 to 0013 in memory."""
    migrations_dir = REPO_ROOT / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mf in migration_files:
        content = mf.read_text(encoding="utf-8")
        up_script = content.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_script)


def run_audit() -> int:
    """Runs packaging, AST safety, and invariant audit for Day 078."""
    print("[*] SYSTEM MIND X — File Lifecycle Tracking Invariant Audit")
    print(f"[*] Monorepo root: {REPO_ROOT}")
    print("-" * 65)

    result = FileLifecycleValidator.audit(REPO_ROOT)
    print(f"[*] file_lifecycle_present:    {'PASSED' if result.file_lifecycle_present else 'FAILED'}")
    print(f"[*] design_note_present:        {'PASSED' if result.design_note_present else 'FAILED'}")
    print(f"[*] migration_present:          {'PASSED' if result.migration_present else 'FAILED'}")
    print(f"[*] tool_present:               {'PASSED' if result.tool_present else 'FAILED'}")
    print(f"[*] ast_safety_valid:           {'PASSED' if result.ast_safety_valid else 'FAILED'}")
    print(f"[*] charter_invariants_valid:   {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
    print(f"[*] functional_valid:           {'PASSED' if result.functional_lifecycle_valid else 'FAILED'}")
    print("-" * 65)

    if result.issues:
        print("[!] Audit issues detected:")
        for issue in result.issues:
            print(f"    - {issue}")
        print("\n[FAILED] Audit failed.")
        return 1
    else:
        print(f"[+] All 7 audit checks PASSED. Overall status: {'PASSED' if result.valid else 'FAILED'}")
        return 0


def run_simulation() -> int:
    """Simulates multi-channel file lifecycle tracking (directory diff + FSEvents)."""
    print("[*] SYSTEM MIND X — File Creation & Modification Tracking Simulation")
    print("-" * 65)

    device_id = "00000000-0000-4000-8000-000000000078"
    volume_id = "disk1s1"
    host_urn = f"urn:systemmind:host:{device_id}"
    monitored_root = "/Applications"

    # 1. Initialize in-memory SQLite database with migrations 0001..0013
    print("[1] Initializing in-memory SQLite database and applying migrations 0001..0013...")
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)

    event_store = SystemEventStore(conn)
    graph = DigitalTwinGraph()

    # Seed host entity in graph
    graph.add_entity(
        TwinEntity(
            entity_id=host_urn,
            entity_type=TwinEntityType.HOST,
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            attributes={"hostname": "systemmind-dev", "platform": "darwin"},
            provenance_source="host_inspector",
            is_stale=False,
        )
    )

    t0_epoch_ms = 1700000000000

    # 2. Baseline Filesystem Snapshot (t = 0)
    print("\n[2] Setting baseline filesystem state for root '/Applications' (t = 0)...")
    baseline_files = [
        {"path": "/Applications/Safari.app/Contents/Info.plist", "size_bytes": 4500, "sha256": "hash_safari_v1", "created_at_epoch_ms": t0_epoch_ms - 50000},
        {"path": "/Applications/Terminal.app/Contents/Info.plist", "size_bytes": 3200, "sha256": "hash_term_v1", "created_at_epoch_ms": t0_epoch_ms - 40000},
        {"path": "/Applications/OldEditor.app/Contents/Info.plist", "size_bytes": 8000, "sha256": "hash_editor_rename", "created_at_epoch_ms": t0_epoch_ms - 30000},
        # Sensitive file that must be skipped by privacy perimeter
        {"path": "/Users/tharun/.ssh/id_rsa", "size_bytes": 1675, "sha256": "secret_key_hash", "created_at_epoch_ms": t0_epoch_ms - 20000},
    ]
    print(f"    Baseline entries: {len(baseline_files)} items.")
    for f in baseline_files:
        is_exc = FileLifecycleTracker.is_path_excluded(f["path"], DEFAULT_PRIVACY_EXCLUSIONS)
        print(f"      - {f['path']} ({f['size_bytes']} bytes) -> Privacy Excluded: {is_exc}")

    # 3. Observation T1 Snapshot (t = +10s)
    # - /Applications/Safari.app/Contents/Info.plist was MODIFIED (size: 4500 -> 4800, hash changed)
    # - /Applications/Terminal.app/Contents/Info.plist was DELETED
    # - /Applications/OldEditor.app was RENAMED to /Applications/NewEditor.app (matching sha256)
    # - /Applications/SecurityTool.app was CREATED
    t1_epoch_ms = t0_epoch_ms + 10000
    print(f"\n[3] Observing filesystem at t = +10s ({t1_epoch_ms})...")
    current_files = [
        {"path": "/Applications/Safari.app/Contents/Info.plist", "size_bytes": 4800, "sha256": "hash_safari_v2", "created_at_epoch_ms": t0_epoch_ms - 50000},
        {"path": "/Applications/NewEditor.app/Contents/Info.plist", "size_bytes": 8000, "sha256": "hash_editor_rename", "created_at_epoch_ms": t0_epoch_ms - 30000},
        {"path": "/Applications/SecurityTool.app/Contents/Info.plist", "size_bytes": 12500, "sha256": "hash_sectool_v1", "created_at_epoch_ms": t1_epoch_ms - 1000},
        {"path": "/Users/tharun/.ssh/id_rsa", "size_bytes": 1675, "sha256": "secret_key_hash", "created_at_epoch_ms": t0_epoch_ms - 20000},
    ]

    diff = FileLifecycleTracker.diff_directory_snapshots(
        baseline_snapshot=baseline_files,
        current_snapshot=current_files,
        monitored_root=monitored_root,
        device_id=device_id,
        volume_id=volume_id,
        observed_at_epoch_ms=t1_epoch_ms,
    )

    print(f"    [+] Diff detected {diff.total_transitions} lifecycle events:")
    print(f"        - Created:  {len(diff.created_events)}")
    print(f"        - Modified: {len(diff.modified_events)}")
    print(f"        - Deleted:  {len(diff.deleted_events)}")
    print(f"        - Renamed:  {len(diff.renamed_events)}")

    for ev in diff.all_events:
        print(f"        * [{ev.event_type.value}] {ev.canonical_path} -> URN: {ev.entity_urn} (Category: {ev.file_category.value})")

    # 4. Real-Time FSEvents Stream Notification Simulation (Channel B)
    print("\n[4] Simulating real-time FSEvents ITEM_CREATED notification...")
    fsevent = {
        "path": "/Applications/CompanionDaemon.plist",
        "is_created": True,
        "is_modified": False,
        "is_removed": False,
        "is_renamed": False,
        "is_dir": False,
        "is_symlink": False,
    }
    fs_ev = FileLifecycleTracker.from_fsevent(
        fsevent=fsevent,
        monitored_root=monitored_root,
        device_id=device_id,
        volume_id=volume_id,
        observed_at_epoch_ms=t1_epoch_ms + 500,
        originating_pid=500,
    )
    assert fs_ev is not None
    print(f"    [+] Translated FSEvent -> [{fs_ev.event_type.value}] {fs_ev.canonical_path} (Originating PID: {fs_ev.originating_pid})")

    all_events = [*diff.all_events, fs_ev]

    # 5. Persist Lifecycle Events
    print(f"\n[5] Persisting {len(all_events)} events to SQLite schema (file_lifecycle_events)...")
    FileLifecycleManager.record_events(conn, all_events)
    persisted = FileLifecycleManager.get_events(conn, device_id=device_id)
    print(f"    [+] Successfully persisted and queried {len(persisted)} file lifecycle events.")

    # 6. Synchronize Digital Twin Graph
    print("\n[6] Synchronizing events into in-memory DigitalTwinGraph...")
    mutations = FileLifecycleTracker.sync_with_digital_twin(graph, all_events, host_urn=host_urn)
    print(f"    [+] Graph updated with {mutations} entity/relationship mutations.")
    print(f"    [+] Total entities in graph: {len(graph.entities)}")
    print(f"    [+] Total relationships in graph: {len(graph.relationships)}")

    # 7. Bridge to Append-Only SystemEventStore
    print("\n[7] Bridging events to append-only SystemEventStore with SHA-256 hash chaining...")
    event_records = FileLifecycleTracker.sync_with_event_store(all_events, event_store, correlation_id="corr-day-078")
    print(f"    [+] Appended {len(event_records)} records to event store.")
    is_valid, count, err = event_store.verify_chain_integrity()
    print(f"    [+] Cryptographic hash-chain integrity verification: {'VERIFIED' if is_valid else 'FAILED'} ({count} blocks)")

    # 8. Point-in-Time Reconstruction Verification
    print("\n[8] Exercising point-in-time filesystem reconstruction...")
    files_at_t0 = FileLifecycleManager.get_files_at(conn, target_epoch_ms=t0_epoch_ms - 1000, monitored_root=monitored_root, device_id=device_id)
    paths_at_t0 = [f["canonical_path"] for f in files_at_t0]
    print(f"    Active files at t0-1s: {len(paths_at_t0)} files.")

    files_at_t1 = FileLifecycleManager.get_files_at(conn, target_epoch_ms=t1_epoch_ms + 1000, monitored_root=monitored_root, device_id=device_id)
    paths_at_t1 = [f["canonical_path"] for f in files_at_t1]
    print(f"    Active files at t1+1s: {len(paths_at_t1)} files.")
    for p in paths_at_t1:
        print(f"      - {p}")

    # 9. File Mutation History Traversal
    print("\n[9] Inspecting mutation history for Safari.app...")
    safari_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, "/Applications/Safari.app/Contents/Info.plist").urn
    history = FileLifecycleManager.get_file_mutation_history(conn, safari_urn)
    print(f"    [+] Mutation history frames for Safari: {len(history)} events.")
    for idx, ev in enumerate(history):
        print(f"        Step {idx}: [{ev.event_type.value}] hash: {ev.sha256_hash} size: {ev.file_size_bytes}b at {ev.observed_at_iso}")

    print("\n" + "=" * 65)
    print("[+] DAY 078 FILE LIFECYCLE SIMULATION COMPLETED CLEANLY.")
    print("=" * 65)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Day 078 File Lifecycle Tracking CLI")
    parser.add_argument("--audit", action="store_true", help="Run packaging and invariant audit")
    args = parser.parse_args()

    if args.audit:
        return run_audit()
    return run_simulation()


if __name__ == "__main__":
    sys.exit(main())
