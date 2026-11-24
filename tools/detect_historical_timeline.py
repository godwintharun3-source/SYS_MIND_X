#!/usr/bin/env python3
"""Developer CLI tool to inspect historical timeline events, multi-dimensional filters, and incident windows."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from system_mind.packaging.timeline import TimelineQueriesValidator
from system_mind.twin.timeline import (
    HistoricalTimelineAPI,
    TimelineCategory,
    TimelineEvent,
    TimelineFilter,
    TimelineQueryEngine,
    TimelineQueryResult,
    TimelineStatistics,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 084 historical timeline packaging and safety invariants."""
    result = TimelineQueriesValidator.audit(ROOT_DIR)

    if json_output:
        payload = {
            "valid": result.valid,
            "issues": list(result.issues),
            "query_module_present": result.query_module_present,
            "design_note_present": result.design_note_present,
            "migration_present": result.migration_present,
            "tool_present": result.tool_present,
            "ast_safety_valid": result.ast_safety_valid,
            "charter_invariants_valid": result.charter_invariants_valid,
            "functional_queries_valid": result.functional_queries_valid,
            "scan_proves_safe": result.scan_proves_safe,
        }
        print(json.dumps(payload, indent=2))
        return 0 if result.valid else 1

    print("=================================================================")
    print(" SYSTEM MIND X — Historical Timeline Invariant Audit")
    print(f" Monorepo root: {ROOT_DIR}")
    print("-----------------------------------------------------------------")
    print(f"[*] query_module_present:        {'PASSED' if result.query_module_present else 'FAILED'}")
    print(f"[*] design_note_present:         {'PASSED' if result.design_note_present else 'FAILED'}")
    print(f"[*] migration_present:           {'PASSED' if result.migration_present else 'FAILED'}")
    print(f"[*] tool_present:                {'PASSED' if result.tool_present else 'FAILED'}")
    print(f"[*] ast_safety_valid:            {'PASSED' if result.ast_safety_valid else 'FAILED'}")
    print(f"[*] charter_invariants_valid:    {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
    print(f"[*] functional_queries_valid:    {'PASSED' if result.functional_queries_valid else 'FAILED'}")
    print("-----------------------------------------------------------------")
    if result.issues:
        print("[!] Issues identified:")
        for issue in result.issues:
            print(f"    - {issue}")
    status_str = "PASSED" if result.valid else "FAILED"
    print(f"[+] All checks {status_str}. Overall status: {status_str}")
    print(f"    Charter Invariant SC-03: scan_proves_safe = {result.scan_proves_safe}")
    print("=================================================================")
    return 0 if result.valid else 1


def seed_simulation_data(conn: sqlite3.Connection, device_id: str, t0_ms: int) -> None:
    """Populates in-memory database with representative multi-domain lifecycle events."""
    # 1. System Events
    conn.execute(
        """
        INSERT INTO system_events (
            sequence_number, event_id, device_id, entity_urn, event_type,
            timestamp_iso, timestamp_epoch_ms, correlation_id, causation_id,
            prev_event_hash, payload_sha256, event_hash, payload_json,
            metadata_json, component_ownership, scan_proves_safe
        ) VALUES (
            1, 'sys-001', ?, 'urn:systemmind:host:mac-01', 'SERVICE_STATE_CHANGED',
            '2026-11-20T10:00:00Z', ?, NULL, NULL,
            '0000', '1111', '2222', '{"service": "com.apple.metadata.mds", "state": "RUNNING"}',
            '{}', 'SYSTEM_MANAGED', 0
        )
        """,
        (device_id, t0_ms),
    )

    # 2. Application Entities & Lifecycle Events
    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES 
        (
            'urn:systemmind:app:slack', ?, 'com.tinyspeck.slackmacgap', 'Slack', '4.36.0',
            '/Applications/Slack.app', 'VENDOR_MANAGED', '{}', '2026-11-20T10:01:00Z', 'app_survey', 0
        ),
        (
            'urn:systemmind:app:vscode', ?, 'com.microsoft.VSCode', 'Visual Studio Code', '1.92.0',
            '/Applications/Visual Studio Code.app', 'USER_MANAGED', '{}', '2026-11-20T10:01:00Z', 'app_survey', 0
        )
        """,
        (device_id, device_id),
    )

    conn.execute(
        """
        INSERT INTO application_lifecycle_events (
            event_id, device_id, entity_urn, event_type, bundle_id, app_name, bundle_path,
            version, previous_version, previous_path, ownership, detection_source,
            observed_at_iso, observed_at_epoch_ms, code_signature_json, metadata_json, scan_proves_safe
        ) VALUES (
            'app-001', ?, 'urn:systemmind:app:slack', 'APPLICATION_LAUNCHED',
            'com.tinyspeck.slackmacgap', 'Slack', '/Applications/Slack.app', '4.36.0', NULL, NULL,
            'VENDOR_MANAGED', 'launchd_collector', '2026-11-20T10:02:00Z', ?, '{}', '{}', 0
        )
        """,
        (device_id, t0_ms + 120_000),
    )

    # 3. Process Lifecycle Events
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        (
            'proc-001', ?, 'urn:systemmind:proc:mac-01:100:4500', 'PROCESS_SPAWNED', 4500, 1,
            'Slack', '/Applications/Slack.app/Contents/MacOS/Slack', '--enable-crashpad', 'developer', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'VENDOR_MANAGED', 'bsm_audit', '2026-11-20T10:02:05Z', ?,
            NULL, 'urn:systemmind:app:slack', '{}', 0
        ),
        (
            'proc-002', ?, 'urn:systemmind:proc:mac-01:4500:4502', 'PROCESS_SPAWNED', 4502, 4500,
            'Slack Helper (Renderer)', '/Applications/Slack.app/Contents/Frameworks/Slack Helper.app/Contents/MacOS/Slack Helper', '', 'developer', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'VENDOR_MANAGED', 'bsm_audit', '2026-11-20T10:02:10Z', ?,
            'urn:systemmind:proc:mac-01:100:4500', 'urn:systemmind:app:slack', '{}', 0
        ),
        (
            'proc-003', ?, 'urn:systemmind:proc:mac-01:1:8820', 'PROCESS_SPAWNED', 8820, 1,
            'zsh', '/bin/zsh', '-l', 'developer', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 'bsm_audit', '2026-11-20T10:05:00Z', ?,
            NULL, NULL, '{}', 0
        )
        """,
        (
            device_id,
            t0_ms + 125_000,
            t0_ms + 125_000,
            device_id,
            t0_ms + 130_000,
            t0_ms + 130_000,
            device_id,
            t0_ms + 300_000,
            t0_ms + 300_000,
        ),
    )

    # 4. Filesystem Lifecycle Events
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES 
        (
            'file-001', ?, 'urn:systemmind:file:slack-cache', 'FILE_CREATED',
            '/Users/developer/Library/Application Support/Slack/Cache/data_0', NULL,
            '/Users/developer/Library/Application Support', 'vol-root', 'data_0',
            1048576, 'abcdef123456' || '0' * 52, 'application/octet-stream',
            'SYSTEM_CONFIGURATION', 'USER_ATTESTED', 'VENDOR_MANAGED', 0, 0, 0,
            4502, 'urn:systemmind:proc:mac-01:4500:4502', 'developer', 'fsevents',
            '2026-11-20T10:03:00Z', ?, ?, NULL, '{}', 0
        ),
        (
            'file-002', ?, 'urn:systemmind:file:user-notes', 'FILE_CREATED',
            '/Users/developer/Projects/notes.txt', NULL,
            '/Users/developer/Projects', 'vol-root', 'notes.txt',
            2048, 'fedcba654321' || '0' * 52, 'text/plain',
            'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0,
            8820, 'urn:systemmind:proc:mac-01:1:8820', 'developer', 'fsevents',
            '2026-11-20T10:06:00Z', ?, ?, NULL, '{}', 0
        )
        """,
        (
            device_id,
            t0_ms + 180_000,
            t0_ms + 180_000,
            device_id,
            t0_ms + 360_000,
            t0_ms + 360_000,
        ),
    )
    conn.commit()


def run_simulation(
    category: Optional[str] = None,
    app_target: Optional[str] = None,
    process_target: Optional[str] = None,
    window_center: Optional[int] = None,
    search_term: Optional[str] = None,
    show_stats: bool = False,
    limit: int = 50,
    ascending: bool = False,
    json_output: bool = False,
) -> int:
    """Runs timeline simulation in memory."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0019
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    device_id = "macbook-air-m1-01"
    t0_ms = 1732096800000  # 2026-11-20T10:00:00Z

    seed_simulation_data(conn, device_id, t0_ms)
    engine = TimelineQueryEngine(conn)

    if show_stats:
        stats = engine.compute_timeline_statistics()
        if json_output:
            print(json.dumps(stats.to_dict(), indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Historical Timeline Analytical Statistics")
            print(f" Device ID: {stats.device_id or 'All Devices'}")
            print(f" Total Events: {stats.total_events}")
            print(f" Time Span: {stats.time_span_seconds}s ({stats.events_per_minute} events/min)")
            print("-----------------------------------------------------------------")
            print("Category Distribution:")
            for cat, count in stats.category_distribution.items():
                print(f"  - {cat:<16}: {count}")
            print("\nEvent Type Distribution:")
            for etype, count in stats.event_type_distribution.items():
                print(f"  - {etype:<24}: {count}")
            print("\nComponent Ownership Distribution:")
            for own, count in stats.ownership_distribution.items():
                print(f"  - {own:<16}: {count}")
            print("=================================================================")
        return 0

    if app_target:
        result = engine.get_application_timeline(app_target, limit=limit, ascending=ascending)
    elif process_target:
        result = engine.get_process_timeline(process_target, limit=limit, ascending=ascending)
    elif window_center is not None:
        result = engine.get_incident_window(center_epoch_ms=window_center, limit=limit)
    else:
        cat_enum = TimelineCategory(category) if category else None
        flt = TimelineFilter(
            categories=[cat_enum] if cat_enum else None,
            search_term=search_term,
            limit=limit,
            ascending=ascending,
        )
        result = engine.query_timeline(flt)

    if json_output:
        print(json.dumps(result.to_dict(), indent=2))
        return 0

    print("=================================================================")
    print(" SYSTEM MIND X — Historical Timeline Query Results")
    print(f" Total Matching Events: {result.total_count} (Showing {len(result.events)})")
    if result.earliest_epoch_ms and result.latest_epoch_ms:
        span_s = (result.latest_epoch_ms - result.earliest_epoch_ms) / 1000.0
        print(f" Range: {result.earliest_epoch_ms} .. {result.latest_epoch_ms} (span: {span_s:.1f}s)")
    print("-----------------------------------------------------------------")
    for i, evt in enumerate(result.events, 1):
        print(
            f"[{i:02d}] {evt.timestamp_iso} | {evt.category:<11} | {evt.event_type:<22} | "
            f"[{evt.component_ownership}] (conf: {evt.confidence_score:.2f})"
        )
        print(f"     Summary: {evt.summary}")
        print(f"     Entity:  {evt.entity_urn}")
        if evt.related_urn:
            print(f"     Related: {evt.related_urn}")
        print()
    print(f"Category counts:  {dict(result.category_counts)}")
    print(f"Ownership counts: {dict(result.ownership_counts)}")
    print("=================================================================")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect historical timeline events, multi-dimensional filters, and incident windows."
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit across Day 084 timeline components.",
    )
    parser.add_argument(
        "--category",
        type=str,
        choices=["PROCESS", "APPLICATION", "FILESYSTEM", "SYSTEM", "HARDWARE", "SECURITY"],
        help="Filter timeline events by category.",
    )
    parser.add_argument(
        "--app",
        type=str,
        help="Query complete multi-domain application timeline (app + procs + files).",
    )
    parser.add_argument(
        "--process",
        type=str,
        help="Query process lifecycle events and file mutations by PID or URN.",
    )
    parser.add_argument(
        "--window",
        type=int,
        help="Reconstruct forensic incident window centered at epoch ms (T_center +/- 5m).",
    )
    parser.add_argument(
        "--search",
        type=str,
        help="Full text search across event summaries and details.",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Compute and display timeline analytical statistics.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum events to return (1-10000).",
    )
    parser.add_argument(
        "--ascending",
        action="store_true",
        help="Sort events in ascending chronological order (oldest first).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format.",
    )

    args = parser.parse_args()

    if args.audit:
        return run_audit(json_output=args.json)

    return run_simulation(
        category=args.category,
        app_target=args.app,
        process_target=args.process,
        window_center=args.window,
        search_term=args.search,
        show_stats=args.stats,
        limit=args.limit,
        ascending=args.ascending,
        json_output=args.json,
    )


if __name__ == "__main__":
    sys.exit(main())
