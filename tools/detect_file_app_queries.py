#!/usr/bin/env python3
"""Developer CLI tool to inspect file-to-application relationships and footprints in the digital twin."""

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

from system_mind.packaging.file_app_queries import FileAppQueriesValidator
from system_mind.twin.file_app_queries import (
    ApplicationFileFootprintSummary,
    FileAppQueryEngine,
    FileApplicationBinding,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 083 file-to-application relationship queries packaging and safety invariants."""
    result = FileAppQueriesValidator.audit(ROOT_DIR)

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
    print(" SYSTEM MIND X — File-to-Application Queries Invariant Audit")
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
    package_app: Optional[str] = None,
    file_path: Optional[str] = None,
    point_in_time: Optional[int] = None,
    show_unassociated: bool = False,
    show_footprint: bool = False,
    json_output: bool = False,
) -> int:
    """Executes in-memory database simulation of digital-twin file-to-application queries."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0018
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    device_id = "macbook-air-m1-01"
    t0_ms = 1700000000000

    # 1. Seed Applications
    apps = [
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

    for app_urn, dev, bundle, name, ver, path, own in apps:
        conn.execute(
            """
            INSERT INTO application_entities (
                entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
                code_signature_json, observed_at, provenance_source, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '{}', '2026-11-19T00:00:00Z', 'macos_apps', 0)
            """,
            (app_urn, dev, bundle, name, ver, path, own),
        )

    # 2. Seed Processes
    procs = [
        ("proc-1", device_id, "urn:systemmind:proc:safari:101", 101, 1, "Safari", "urn:systemmind:app:safari"),
        ("proc-2", device_id, "urn:systemmind:proc:slack:201", 201, 1, "Slack", "urn:systemmind:app:slack"),
        ("proc-3", device_id, "urn:systemmind:proc:code:301", 301, 1, "Code", "urn:systemmind:app:visual-studio-code"),
        ("proc-4", device_id, "urn:systemmind:proc:backup:501", 501, 1, "backup_daemon", None),
    ]

    for p_id, dev, urn, pid, ppid, name, app_urn in procs:
        conn.execute(
            """
            INSERT INTO process_lifecycle_events (
                event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
                command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
                runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
                parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
            ) VALUES (?, ?, ?, 'PROCESS_SPAWNED', ?, ?, ?, '/bin/proc', '', 'user', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, ?, '{}', 0)
            """,
            (p_id, dev, urn, pid, ppid, name, t0_ms, t0_ms, app_urn),
        )

    # 3. Seed File Lifecycle Events
    files = [
        # Slack runtime created file: active PDF download
        (
            "file-ev-01",
            device_id,
            "urn:systemmind:file:slack:pdf",
            "FILE_CREATED",
            "/Users/Shared/SlackDownloads/q3_financial_report.pdf",
            "/Users/Shared",
            "q3_financial_report.pdf",
            524288,
            "11" * 32,
            "application/pdf",
            "PASSIVE_DOCUMENT_DATA",
            "USER_ATTESTED",
            "USER_MANAGED",
            0,
            201,
            "urn:systemmind:proc:slack:201",
            t0_ms + 1000,
            t0_ms + 1000,
            None,
        ),
        # Slack runtime created file: temporary cache file (deleted at t0 + 20000)
        (
            "file-ev-02",
            device_id,
            "urn:systemmind:file:slack:cache",
            "FILE_DELETED",
            "/Users/Shared/SlackCache/temp_audio_buffer.dat",
            "/Users/Shared",
            "temp_audio_buffer.dat",
            1048576,
            "22" * 32,
            "application/octet-stream",
            "PASSIVE_DOCUMENT_DATA",
            "UNTRUSTED_UNKNOWN",
            "USER_MANAGED",
            0,
            201,
            "urn:systemmind:proc:slack:201",
            t0_ms + 2000,
            t0_ms + 2000,
            t0_ms + 20000,
        ),
        # VS Code runtime created file: workspace python source
        (
            "file-ev-03",
            device_id,
            "urn:systemmind:file:vscode:code",
            "FILE_MODIFIED",
            "/Users/Shared/Projects/system_mind/main.py",
            "/Users/Shared",
            "main.py",
            4096,
            "33" * 32,
            "text/x-python",
            "SCRIPT_OR_INTERPRETER_PAYLOAD",
            "USER_ATTESTED",
            "USER_MANAGED",
            0,
            301,
            "urn:systemmind:proc:code:301",
            t0_ms + 5000,
            t0_ms + 5000,
            None,
        ),
        # Safari runtime created file: downloaded quarantined archive
        (
            "file-ev-04",
            device_id,
            "urn:systemmind:file:safari:pkg",
            "FILE_CREATED",
            "/Users/Shared/Downloads/update_patch.pkg",
            "/Users/Shared",
            "update_patch.pkg",
            15728640,
            "44" * 32,
            "application/x-xar",
            "ARCHIVE_CONTAINER",
            "QUARANTINED",
            "SYSTEM_MANAGED",
            1,
            101,
            "urn:systemmind:proc:safari:101",
            t0_ms + 8000,
            t0_ms + 8000,
            None,
        ),
        # Unassociated daemon file: system backup
        (
            "file-ev-05",
            device_id,
            "urn:systemmind:file:backup:archive",
            "FILE_CREATED",
            "/Users/Shared/Backups/system_backup_daily.tar.gz",
            "/Users/Shared",
            "system_backup_daily.tar.gz",
            104857600,
            "55" * 32,
            "application/gzip",
            "ARCHIVE_CONTAINER",
            "SYSTEM_CORE_IMMUTABLE",
            "SYSTEM_MANAGED",
            0,
            501,
            "urn:systemmind:proc:backup:501",
            t0_ms + 12000,
            t0_ms + 12000,
            None,
        ),
        # Constituent package files inside Slack.app
        (
            "file-ev-06",
            device_id,
            "urn:systemmind:file:slack:pkg:info",
            "FILE_CREATED",
            "/Applications/Slack.app/Contents/Info.plist",
            "/Applications",
            "Info.plist",
            2048,
            "66" * 32,
            "application/xml",
            "SYSTEM_CONFIGURATION",
            "VENDOR_SIGNED_VERIFIED",
            "USER_MANAGED",
            0,
            None,
            None,
            t0_ms,
            t0_ms,
            None,
        ),
        (
            "file-ev-07",
            device_id,
            "urn:systemmind:file:slack:pkg:bin",
            "FILE_CREATED",
            "/Applications/Slack.app/Contents/MacOS/Slack",
            "/Applications",
            "Slack",
            125829120,
            "77" * 32,
            "application/x-mach-binary",
            "EXECUTABLE_BINARY",
            "VENDOR_SIGNED_VERIFIED",
            "USER_MANAGED",
            0,
            None,
            None,
            t0_ms,
            t0_ms,
            None,
        ),
    ]

    for (
        f_id,
        dev,
        urn,
        ev_type,
        path,
        root,
        name,
        size,
        sha,
        mime,
        cat,
        trust,
        own,
        quar,
        pid,
        proc_urn,
        obs_ms,
        create_ms,
        del_ms,
    ) in files:
        conn.execute(
            """
            INSERT INTO file_lifecycle_events (
                event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
                monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
                file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
                originating_pid, originating_proc_urn, originating_user, detection_source,
                observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
                metadata_json, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, NULL, ?, 'vol-1', ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, 'user', 'fsevents', '2026-11-19T00:00:00Z', ?, ?, ?, '{}', 0)
            """,
            (
                f_id,
                dev,
                urn,
                ev_type,
                path,
                root,
                name,
                size,
                sha,
                mime,
                cat,
                trust,
                own,
                quar,
                pid,
                proc_urn,
                obs_ms,
                create_ms,
                del_ms,
            ),
        )

    conn.commit()

    engine = FileAppQueryEngine(conn)

    # 1. Reverse Lookup by File Path
    if file_path:
        binding = engine.query_application_for_file(file_path, device_id)
        if json_output:
            print(json.dumps(binding.to_dict() if binding else None, indent=2))
        else:
            if not binding:
                print(f"[-] No application binding found for file: {file_path}")
            else:
                print(f"[+] File: {binding.canonical_path}")
                print(f"    Application:  {binding.app_name} [{binding.app_bundle_id}]")
                print(f"    App URN:      {binding.app_entity_urn}")
                print(f"    Binding Type: {binding.binding_type}")
                print(f"    Trust State:  {binding.trust_state}")
                print(f"    Ownership:    {binding.app_ownership}")
                print(f"    Active File:  {binding.is_active_file}")
                print(f"    Confidence:   {binding.confidence_score:.2f} ({binding.confidence_tier})")
        conn.close()
        return 0

    # 2. Package Constituent Files
    if package_app:
        pkg_files = engine.query_application_package_files(package_app, device_id)
        if json_output:
            print(json.dumps([f.to_dict() for f in pkg_files], indent=2))
        else:
            print("=================================================================")
            print(f" SYSTEM MIND X — Package Constituent Files: {package_app}")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'FILE NAME':<24} {'CATEGORY':<22} {'SIZE (BYTES)':<14} {'TRUST STATE':<18}")
            print("-" * 80)
            for f in pkg_files:
                size_str = str(f.file_size_bytes or 0)
                print(f"{f.file_name:<24} {f.file_category:<22} {size_str:<14} {f.trust_state:<18}")
            print("=================================================================")
        conn.close()
        return 0

    # 3. Point-in-time Historical Query
    if point_in_time is not None:
        hist_bindings = engine.query_file_app_state_at(point_in_time, device_id)
        if json_output:
            print(json.dumps([b.to_dict() for b in hist_bindings], indent=2))
        else:
            print("=================================================================")
            print(f" SYSTEM MIND X — File-App Mutation State at Epoch: {point_in_time}")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'FILE NAME':<26} {'APP NAME':<20} {'ACTIVE':<7} {'TRUST STATE':<18}")
            print("-" * 75)
            for b in hist_bindings:
                print(f"{b.file_name:<26} {b.app_name:<20} {str(b.is_active_file):<7} {b.trust_state:<18}")
            print("=================================================================")
        conn.close()
        return 0

    # 4. Unassociated File Mutations
    if show_unassociated:
        unassoc = engine.query_unassociated_file_mutations(device_id, only_active=True)
        if json_output:
            print(json.dumps([u.to_dict() for u in unassoc], indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Standalone / Unassociated File Mutations")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'FILE NAME':<30} {'PROCESS':<18} {'SIZE (BYTES)':<14} {'TRUST STATE':<18}")
            print("-" * 80)
            for u in unassoc:
                size_str = str(u.file_size_bytes or 0)
                print(f"{u.file_name:<30} {u.originating_process_name:<18} {size_str:<14} {u.trust_state:<18}")
            print("=================================================================")
        conn.close()
        return 0

    # 5. File Footprint Aggregation
    if show_footprint:
        footprints = engine.query_application_file_footprint(device_id)
        if json_output:
            print(json.dumps([f.to_dict() for f in footprints], indent=2))
        else:
            print("=================================================================")
            print(" SYSTEM MIND X — Application File Footprint & Impact Summary")
            print(f" Device: {device_id}")
            print("-----------------------------------------------------------------")
            print(f"{'APP NAME':<20} {'TOTAL':<7} {'ACTIVE':<7} {'DEL':<5} {'BYTES WRITTEN':<14} {'QUAR':<5} {'OWNERSHIP':<14}")
            print("-" * 75)
            for f in footprints:
                print(f"{f.app_name:<20} {f.total_files_mutated:<7} {f.active_files_count:<7} {f.deleted_files_count:<5} {f.total_bytes_written:<14} {f.quarantined_files_count:<5} {f.app_ownership:<14}")
            print("=================================================================")
        conn.close()
        return 0

    # 6. Default Table View (Files Modified by App or All)
    target_app = app_filter or "urn:systemmind:app:slack"
    bindings = engine.query_files_modified_by_application(target_app, device_id, include_deleted=True)

    if json_output:
        print(json.dumps([b.to_dict() for b in bindings], indent=2))
    else:
        print("=================================================================")
        print(f" SYSTEM MIND X — Files Modified by Application: {target_app}")
        print(f" Device: {device_id}")
        print("-----------------------------------------------------------------")
        print(f"{'FILE NAME':<30} {'EVENT':<14} {'SIZE (BYTES)':<14} {'ACTIVE':<7} {'TRUST STATE':<18}")
        print("-" * 85)
        for b in bindings:
            size_str = str(b.file_size_bytes or 0)
            print(f"{b.file_name:<30} {b.file_event_type:<14} {size_str:<14} {str(b.is_active_file):<7} {b.trust_state:<18}")
        print("-----------------------------------------------------------------")
        print(f"[+] Total Files Modified: {len(bindings)}")
        print(f"    Universal Invariant SC-03: scan_proves_safe = False")
        print("=================================================================")

    conn.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect and query file-to-application relationships in the SYSTEM MIND X digital twin."
    )
    parser.add_argument("--audit", action="store_true", help="Audit packaging, schema, and safety invariants.")
    parser.add_argument("--app", type=str, help="Filter files modified by application canonical URN.")
    parser.add_argument("--package", type=str, help="List package constituent files for an application URN.")
    parser.add_argument("--file", type=str, help="Resolve owning application for a specific file path or URN.")
    parser.add_argument("--unassociated", action="store_true", help="Display standalone / unassociated file mutations.")
    parser.add_argument("--footprint", action="store_true", help="Display application file footprint aggregation summary.")
    parser.add_argument("--at-epoch", type=int, help="Reconstruct file-app state at historical epoch millisecond.")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format.")

    args = parser.parse_args()

    if args.audit:
        sys.exit(run_audit(json_output=args.json))

    sys.exit(
        run_simulation(
            app_filter=args.app,
            package_app=args.package,
            file_path=args.file,
            point_in_time=args.at_epoch,
            show_unassociated=args.unassociated,
            show_footprint=args.footprint,
            json_output=args.json,
        )
    )


if __name__ == "__main__":
    main()
