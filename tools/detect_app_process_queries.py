#!/usr/bin/env python3
"""Developer CLI tool to inspect application-to-process bindings and trees from the digital twin."""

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

from system_mind.packaging.app_process_queries import AppProcessQueriesValidator
from system_mind.twin.app_process_queries import (
    AppProcessQueryEngine,
    ApplicationProcessBinding,
    ApplicationProcessTree,
    ApplicationResourceSummary,
    ProcessTreeNode,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 082 application-to-process relationship queries packaging and safety invariants."""
    result = AppProcessQueriesValidator.audit(ROOT_DIR)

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
    print(" SYSTEM MIND X — Application-to-Process Queries Invariant Audit")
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


def run_simulation(
    app_filter: Optional[str] = None,
    pid_filter: Optional[int] = None,
    point_in_time: Optional[int] = None,
    show_trees: bool = False,
    show_unassociated: bool = False,
    show_resources: bool = False,
    json_output: bool = False,
) -> int:
    """Executes in-memory database simulation of digital-twin application-to-process queries."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0017
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    device_id = "macbook-air-m1-01"
    t0_ms = 1700000000000

    # 1. Seed Application Entities
    apps_data = [
        (
            "urn:systemmind:app:safari",
            device_id,
            "com.apple.Safari",
            "Safari",
            "18.1",
            "/Applications/Safari.app",
            "SYSTEM_MANAGED",
        ),
        (
            "urn:systemmind:app:slack",
            device_id,
            "com.tinyspeck.slackmacgap",
            "Slack",
            "4.36.0",
            "/Applications/Slack.app",
            "USER_MANAGED",
        ),
        (
            "urn:systemmind:app:visual-studio-code",
            device_id,
            "com.microsoft.VSCode",
            "Visual Studio Code",
            "1.95.0",
            "/Applications/Visual Studio Code.app",
            "USER_MANAGED",
        ),
    ]

    for app_urn, dev, bundle, name, ver, path, own in apps_data:
        conn.execute(
            """
            INSERT INTO application_entities (
                entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
                code_signature_json, observed_at, provenance_source, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '{}', '2026-11-19T00:00:00Z', 'macos_apps', 0)
            """,
            (app_urn, dev, bundle, name, ver, path, own),
        )

    # 2. Seed Process Lifecycle Events
    processes_data = [
        # Safari Browser & Helpers (Active)
        (
            "proc-ev-001",
            device_id,
            "urn:systemmind:proc:dev-01:t0:1001",
            "PROCESS_SPAWNED",
            1001,
            1,
            "Safari",
            "/Applications/Safari.app/Contents/MacOS/Safari",
            "user",
            501,
            t0_ms + 1000,
            None,
            "SYSTEM_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:safari",
        ),
        (
            "proc-ev-002",
            device_id,
            "urn:systemmind:proc:dev-01:t0:1002",
            "PROCESS_SPAWNED",
            1002,
            1001,
            "com.apple.WebKit.WebContent",
            "/Applications/Safari.app/Contents/XPCServices/com.apple.WebKit.WebContent.xpc/Contents/MacOS/com.apple.WebKit.WebContent",
            "user",
            501,
            t0_ms + 2000,
            None,
            "SYSTEM_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:safari",
        ),
        (
            "proc-ev-003",
            device_id,
            "urn:systemmind:proc:dev-01:t0:1003",
            "PROCESS_SPAWNED",
            1003,
            1001,
            "com.apple.WebKit.Networking",
            "/Applications/Safari.app/Contents/XPCServices/com.apple.WebKit.Networking.xpc/Contents/MacOS/com.apple.WebKit.Networking",
            "user",
            501,
            t0_ms + 2500,
            None,
            "SYSTEM_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:safari",
        ),
        # Slack Main & Electron Workers (Active)
        (
            "proc-ev-004",
            device_id,
            "urn:systemmind:proc:dev-01:t0:2001",
            "PROCESS_SPAWNED",
            2001,
            1,
            "Slack",
            "/Applications/Slack.app/Contents/MacOS/Slack",
            "user",
            501,
            t0_ms + 5000,
            None,
            "USER_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:slack",
        ),
        (
            "proc-ev-005",
            device_id,
            "urn:systemmind:proc:dev-01:t0:2002",
            "PROCESS_SPAWNED",
            2002,
            2001,
            "Slack Helper (Renderer)",
            "/Applications/Slack.app/Contents/Frameworks/Slack Helper (Renderer).app/Contents/MacOS/Slack Helper (Renderer)",
            "user",
            501,
            t0_ms + 6000,
            None,
            "USER_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:slack",
        ),
        (
            "proc-ev-006",
            device_id,
            "urn:systemmind:proc:dev-01:t0:2003",
            "PROCESS_SPAWNED",
            2003,
            2001,
            "Slack Helper (GPU)",
            "/Applications/Slack.app/Contents/Frameworks/Slack Helper (GPU).app/Contents/MacOS/Slack Helper (GPU)",
            "user",
            501,
            t0_ms + 6500,
            None,
            "USER_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:slack",
        ),
        # VS Code (One active, one exited worker)
        (
            "proc-ev-007",
            device_id,
            "urn:systemmind:proc:dev-01:t0:3001",
            "PROCESS_SPAWNED",
            3001,
            1,
            "Code",
            "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
            "user",
            501,
            t0_ms + 10000,
            None,
            "USER_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:visual-studio-code",
        ),
        (
            "proc-ev-008",
            device_id,
            "urn:systemmind:proc:dev-01:t0:3002",
            "PROCESS_EXITED",
            3002,
            3001,
            "Code Helper (Plugin)",
            "/Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper.app/Contents/MacOS/Code Helper",
            "user",
            501,
            t0_ms + 11000,
            t0_ms + 25000,
            "USER_MANAGED",
            "endpoint_security",
            "urn:systemmind:app:visual-studio-code",
        ),
        # Standalone / Unassociated Processes (Daemons & Scripts)
        (
            "proc-ev-009",
            device_id,
            "urn:systemmind:proc:dev-01:t0:1",
            "PROCESS_SPAWNED",
            1,
            0,
            "launchd",
            "/sbin/launchd",
            "root",
            0,
            t0_ms,
            None,
            "SYSTEM_MANAGED",
            "process_table",
            None,
        ),
        (
            "proc-ev-010",
            device_id,
            "urn:systemmind:proc:dev-01:t0:5001",
            "PROCESS_SPAWNED",
            5001,
            1,
            "backup_sync.sh",
            "/usr/local/bin/backup_sync.sh",
            "user",
            501,
            t0_ms + 20000,
            None,
            "USER_MANAGED",
            "process_table",
            None,
        ),
    ]

    for (
        ev_id,
        dev,
        urn,
        ev_type,
        pid,
        ppid,
        name,
        path,
        user,
        uid,
        start_ms,
        exit_ms,
        own,
        source,
        app_urn,
    ) in processes_data:
        runtime = (exit_ms - start_ms) if exit_ms else None
        exit_status = "NORMAL_EXIT" if exit_ms else "UNKNOWN"
        conn.execute(
            """
            INSERT INTO process_lifecycle_events (
                event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
                command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
                runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
                parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, 0, ?, ?, ?, ?, '2026-11-19T00:00:00Z', ?, NULL, ?, '{}', 0)
            """,
            (
                ev_id,
                dev,
                urn,
                ev_type,
                pid,
                ppid,
                name,
                path,
                user,
                uid,
                start_ms,
                exit_ms,
                exit_status,
                runtime,
                own,
                source,
                start_ms,
                app_urn,
            ),
        )

    conn.commit()

    engine = AppProcessQueryEngine(conn)

    # 1. PID Filter Query
    if pid_filter is not None:
        binding = engine.query_application_for_process(pid_filter, device_id)
        if json_output:
            print(json.dumps(binding.to_dict() if binding else None, indent=2))
        else:
            if not binding:
                print(f"[-] No process found with PID: {pid_filter}")
            else:
                print(f"[+] Process PID {binding.pid} -> Application '{binding.app_name}' ({binding.bundle_id})")
                print(f"    URN:        {binding.process_urn}")
                print(f"    Binary:     {binding.binary_path}")
                print(f"    App URN:    {binding.app_entity_urn}")
                print(f"    Ownership:  {binding.app_ownership}")
                print(f"    Confidence: {binding.confidence_score:.2f} ({binding.confidence_tier})")
                print(f"    Active:     {binding.is_active}")
        conn.close()
        return 0

    # 2. Point-in-time Historical Query
    if point_in_time is not None:
        hist_bindings = engine.query_app_process_state_at(point_in_time, device_id)
        if json_output:
            print(json.dumps([b.to_dict() for b in hist_bindings], indent=2))
        else:
            print(f"=================================================================")
            print(f" SYSTEM MIND X — App-Process State at Epoch: {point_in_time}")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'PID':<7} {'PROCESS NAME':<24} {'APP NAME':<22} {'ACTIVE':<7} {'OWNERSHIP':<14}")
            print("-" * 75)
            for b in hist_bindings:
                print(f"{b.pid:<7} {b.process_name:<24} {b.app_name:<22} {str(b.is_active):<7} {b.app_ownership:<14}")
            print("=================================================================")
        conn.close()
        return 0

    # 3. Application Process Trees
    if show_trees:
        trees = engine.query_all_application_process_trees(device_id, only_active=True)
        if json_output:
            print(json.dumps([t.to_dict() for t in trees], indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Active Application Multi-Process Trees")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            for t in trees:
                print(f"\n📦 App: {t.app_name} [{t.bundle_id}] (Version: {t.app_version})")
                print(f"   URN: {t.app_entity_urn} | Ownership: {t.ownership}")
                print(f"   Processes: {t.active_processes} active / {t.total_processes} total")

                def _print_node(node: ProcessTreeNode, depth: int = 1) -> None:
                    indent = "   " + "  " * depth
                    branch = "└─ " if depth > 1 else "├─ "
                    print(f"{indent}{branch}[PID {node.pid}] {node.process_name} (PPID {node.ppid})")
                    for child in node.children:
                        _print_node(child, depth + 1)

                for r in t.root_processes:
                    _print_node(r)
            print("=================================================================")
        conn.close()
        return 0

    # 4. Unassociated / Standalone Processes
    if show_unassociated:
        unassoc = engine.query_unassociated_processes(device_id, only_active=True)
        if json_output:
            print(json.dumps([u.to_dict() for u in unassoc], indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Standalone / Unassociated Active Processes")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'PID':<7} {'PPID':<7} {'PROCESS NAME':<24} {'USER':<10} {'OWNERSHIP':<14}")
            print("-" * 65)
            for u in unassoc:
                print(f"{u.pid:<7} {u.ppid:<7} {u.process_name:<24} {u.user_name:<10} {u.process_ownership:<14}")
            print("=================================================================")
        conn.close()
        return 0

    # 5. Resource Aggregation
    if show_resources:
        summaries = engine.query_application_resource_aggregation(device_id)
        if json_output:
            print(json.dumps([s.to_dict() for s in summaries], indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Application Process Resource Aggregation")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'APP NAME':<22} {'TOTAL':<7} {'ACTIVE':<7} {'EXITED':<7} {'RUNTIME (MS)':<14} {'OWNERSHIP':<14}")
            print("-" * 75)
            for s in summaries:
                print(f"{s.app_name:<22} {s.total_processes:<7} {s.active_processes:<7} {s.exited_processes:<7} {s.cumulative_runtime_ms:<14} {s.ownership:<14}")
            print("=================================================================")
        conn.close()
        return 0

    # 6. Default Table View (Active Bindings)
    bindings = (
        engine.query_processes_for_application(app_filter, device_id, include_exited=True)
        if app_filter
        else [
            b
            for tree in engine.query_all_application_process_trees(device_id, only_active=True)
            for b in engine.query_processes_for_application(tree.app_entity_urn, device_id)
        ]
    )

    if json_output:
        print(json.dumps([b.to_dict() for b in bindings], indent=2))
    else:
        print("=================================================================")
        print(" SYSTEM MIND X — Active Application-to-Process Bindings")
        print(f" Device: {device_id}")
        print("-----------------------------------------------------------------")
        print(f"{'PID':<7} {'PROCESS NAME':<24} {'APP NAME':<22} {'OWNERSHIP':<14} {'CONF':<6}")
        print("-" * 75)
        for b in bindings:
            print(f"{b.pid:<7} {b.process_name:<24} {b.app_name:<22} {b.app_ownership:<14} {b.confidence_score:<6.2f}")
        print("-----------------------------------------------------------------")
        print(f"[+] Total Active Application Processes: {len(bindings)}")
        print(f"    Universal Invariant SC-03: scan_proves_safe = False")
        print("=================================================================")

    conn.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect and query application-to-process relationships in the SYSTEM MIND X digital twin."
    )
    parser.add_argument("--audit", action="store_true", help="Audit packaging, schema, and safety invariants.")
    parser.add_argument("--app", type=str, help="Filter processes by application canonical URN.")
    parser.add_argument("--pid", type=int, help="Resolve owning application for a specific process PID.")
    parser.add_argument("--tree", action="store_true", help="Display hierarchical multi-process application trees.")
    parser.add_argument("--unassociated", action="store_true", help="Display standalone unassociated processes.")
    parser.add_argument("--resources", action="store_true", help="Display process resource aggregation per application.")
    parser.add_argument("--at-epoch", type=int, help="Reconstruct application-process bindings at epoch millisecond.")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format.")

    args = parser.parse_args()

    if args.audit:
        sys.exit(run_audit(json_output=args.json))

    sys.exit(
        run_simulation(
            app_filter=args.app,
            pid_filter=args.pid,
            point_in_time=args.at_epoch,
            show_trees=args.tree,
            show_unassociated=args.unassociated,
            show_resources=args.resources,
            json_output=args.json,
        )
    )


if __name__ == "__main__":
    main()
