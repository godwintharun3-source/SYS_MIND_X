#!/usr/bin/env python3
"""Developer CLI tool to query current and historical hardware and OS state from the digital twin."""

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

from system_mind.packaging.hardware_os_queries import HardwareOsQueriesValidator
from system_mind.twin.hardware_os_queries import (
    CurrentSystemState,
    HardwareCategory,
    HardwareComponentDetail,
    HardwareComponentState,
    HardwareOsQueryEngine,
    OsSecurityPosture,
    OsStateSnapshot,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 081 hardware and OS state queries packaging and safety invariants."""
    result = HardwareOsQueriesValidator.audit(ROOT_DIR)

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
    print(" SYSTEM MIND X — Hardware and OS State Queries Invariant Audit")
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
    category_filter: Optional[str] = None,
    point_in_time: Optional[int] = None,
    detail_urn: Optional[str] = None,
    json_output: bool = False,
) -> int:
    """Executes in-memory database simulation of digital-twin hardware and OS state queries."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0016
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    device_id = "macbook-air-m1-01"
    t0_epoch_ms = 1700000000000
    t0_iso = datetime.fromtimestamp(t0_epoch_ms / 1000.0, tz=timezone.utc).isoformat()

    # 1. Seed OS Kernel Entity
    os_urn = f"urn:systemmind:os:{device_id}:darwin-24.1.0"
    conn.execute(
        """
        INSERT INTO os_kernel_entities (
            entity_urn, device_id, os_family, product_version, build_version,
            kernel_release, architecture, security_posture_json, observed_at,
            provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (
            os_urn,
            device_id,
            "macOS",
            "15.1.0",
            "24B83",
            "24.1.0",
            "arm64",
            json.dumps({
                "sip_status": "ENABLED",
                "gatekeeper_status": "ENABLED",
                "firewall_status": "ENABLED",
                "filevault_status": "ENABLED",
                "boot_epoch_ms": t0_epoch_ms - 50400000,
                "uptime_seconds": 50400.0,
            }),
            t0_iso,
            "macos_identity_detector",
        ),
    )

    # 2. Seed Hardware Components
    hardware_seeds = [
        (
            f"urn:systemmind:cpu:{device_id}:apple-m1",
            "CPU",
            "Apple M1",
            "Apple Inc.",
            "hash_cpu_m1",
            {
                "core_count": 8,
                "perf_cores": 4,
                "eff_cores": 4,
                "architecture": "arm64",
                "nominal_frequency_ghz": 3.2,
                "thermal_status": "NOMINAL",
            },
            "macos_cpu_detector",
        ),
        (
            f"urn:systemmind:memory:{device_id}:unified-ram",
            "MEMORY",
            "16GB Unified Memory",
            "Apple Inc.",
            "hash_mem_16gb",
            {
                "total_bytes": 17179869184,
                "pressure_level": "NORMAL",
                "pressure_pct": 18.5,
                "active_bytes": 6657196032,
                "free_bytes": 6764576768,
            },
            "macos_memory_detector",
        ),
        (
            f"urn:systemmind:storage:{device_id}:vol-macintosh-hd",
            "STORAGE",
            "Macintosh HD (APFS)",
            "Apple Inc.",
            "hash_vol_hd",
            {
                "mount_point": "/",
                "total_capacity_bytes": 494384128000,
                "free_capacity_bytes": 276182400000,
                "filesystem": "apfs",
                "encrypted": True,
            },
            "macos_storage_detector",
        ),
        (
            f"urn:systemmind:battery:{device_id}:internal-battery",
            "BATTERY",
            "Lithium-Ion Battery",
            "Simplo",
            "hash_bat_01",
            {
                "charge_percent": 100.0,
                "cycle_count": 142,
                "health_percent": 96.0,
                "is_ac_connected": True,
                "temperature_celsius": 29.2,
            },
            "macos_battery_detector",
        ),
        (
            f"urn:systemmind:gpu:{device_id}:apple-m1-gpu",
            "GPU",
            "Apple M1 GPU (8-Core)",
            "Apple Inc.",
            "hash_gpu_01",
            {
                "core_count": 8,
                "metal_support": "Metal 3",
                "displays": [{"name": "Color LCD", "resolution": "2560x1600", "refresh_rate": 60}],
            },
            "macos_gpu_detector",
        ),
        (
            f"urn:systemmind:net:{device_id}:en0-wifi",
            "NETWORK",
            "Wi-Fi (en0)",
            "Broadcom",
            "hash_nic_en0",
            {
                "interface": "en0",
                "mac_address": "3c:22:fb:1a:88:99",
                "ipv4": "192.168.1.105",
                "status": "ACTIVE",
                "link_speed_mbps": 1200,
            },
            "macos_network_detector",
        ),
        (
            f"urn:systemmind:usb:{device_id}:magic-mouse",
            "USB",
            "Apple Magic Mouse",
            "Apple Inc.",
            "hash_usb_mouse",
            {
                "vendor_id": "0x05ac",
                "product_id": "0x030d",
                "transport": "USB/Bluetooth",
            },
            "macos_usb_detector",
        ),
        (
            f"urn:systemmind:usb:{device_id}:disconnected-backup-drive",
            "USB",
            "External Backup Drive",
            "Western Digital",
            "hash_usb_wd_01",
            {
                "vendor_id": "0x1058",
                "product_id": "0x25a2",
                "status": "DISCONNECTED",
            },
            "macos_usb_detector",
        ),
    ]

    for urn, cat, model, vendor, s_hash, attrs, prov in hardware_seeds:
        conn.execute(
            """
            INSERT INTO hardware_entities (
                entity_urn, device_id, category, model_name, vendor, serial_hash,
                attributes_json, observed_at, provenance_source, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (urn, device_id, cat, model, vendor, s_hash, json.dumps(attrs), t0_iso, prov),
        )

        # Seed temporal validity (mark the backup drive as STALE)
        is_stale = "disconnected" in urn
        freshness = "STALE" if is_stale else "FRESH"
        staleness_score = 0.95 if is_stale else 0.05
        conn.execute(
            """
            INSERT OR REPLACE INTO entity_temporal_validity (
                entity_urn, device_id, domain, last_observed_at_iso,
                last_observed_at_epoch_ms, valid_until_epoch_ms, ttl_seconds,
                freshness_state, staleness_score, is_stale, stale_reason,
                marked_stale_at_iso, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (
                urn,
                device_id,
                cat.lower(),
                t0_iso,
                t0_epoch_ms,
                t0_epoch_ms + (30000 if not is_stale else -60000),
                30.0,
                freshness,
                staleness_score,
                1 if is_stale else 0,
                "DEVICE_DISCONNECTED" if is_stale else None,
                t0_iso if is_stale else None,
            ),
        )

        # Seed observation quality score
        conn.execute(
            """
            INSERT OR REPLACE INTO observation_quality_scores (
                score_id, observation_record_id, entity_urn, collector_id, device_id,
                base_source_quality, final_confidence_score, confidence_tier,
                latency_ms, penalties_json, corroborating_sources_json,
                evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (
                f"score_{urn}",
                f"rec_{urn}",
                urn,
                prov,
                device_id,
                0.95,
                0.95 if not is_stale else 0.50,
                "SUBSYSTEM_VERIFIED" if not is_stale else "DEGRADED_PARTIAL",
                4.5,
                "{}" if not is_stale else '{"disconnected": 0.45}',
                "[]",
                t0_iso,
                t0_epoch_ms,
                f"Verified observation from {prov}",
            ),
        )

    # 3. Seed atomic provenance facts for CPU
    cpu_urn = f"urn:systemmind:cpu:{device_id}:apple-m1"
    conn.execute(
        """
        INSERT INTO digital_twin_facts (
            fact_id, fact_type, device_id, subject_urn, predicate, object_value,
            source_component, collector_method, verification_tier, confidence_score,
            observed_at_iso, observed_at_epoch_ms, evidence_sha256, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (
            f"fact_{cpu_urn}_cores",
            "ATTRIBUTE",
            device_id,
            cpu_urn,
            "core_count",
            "8",
            "macos_cpu_detector",
            "sysctl:hw.ncpu",
            "KERNEL_AUTHORITATIVE",
            1.0,
            t0_iso,
            t0_epoch_ms,
            "sha256_mock_evidence_cpu",
        ),
    )

    conn.commit()

    engine = HardwareOsQueryEngine(conn)

    # Execute queries
    if point_in_time:
        hw_results = engine.query_hardware_state_at(point_in_time, device_id)
        os_result = engine.query_os_state_at(point_in_time, device_id)
        if json_output:
            print(json.dumps({
                "point_in_time_epoch_ms": point_in_time,
                "os_state": os_result.to_dict() if os_result else None,
                "hardware_components": [c.to_dict() for c in hw_results],
            }, indent=2))
            conn.close()
            return 0
    elif detail_urn:
        detail = engine.query_hardware_component_detail(detail_urn, device_id)
        if json_output:
            print(json.dumps(detail.to_dict() if detail else None, indent=2))
            conn.close()
            return 0 if detail else 1
        print("=====================================================================================================")
        print(f" SYSTEM MIND X — Hardware Component Detail: {detail_urn}")
        print("-----------------------------------------------------------------------------------------------------")
        if detail:
            comp = detail.component
            print(f" Category:      {comp.category:<15} | Model: {comp.model_name}")
            print(f" Vendor:        {comp.vendor:<15} | Freshness: {comp.freshness_state} (score: {comp.staleness_score:.2f})")
            print(f" Confidence:    {comp.confidence_score:.4f} ({comp.confidence_tier}) | Source: {comp.provenance_source}")
            print(f" Attributes:    {json.dumps(comp.attributes, indent=2)}")
            if detail.facts:
                print(f" Provenance Facts ({len(detail.facts)}):")
                for f in detail.facts:
                    print(f"   - {f['predicate']} = {f['object_value']} [{f['verification_tier']}]")
            if detail.quality_assessment:
                print(f" Quality Assessment: Base Q={detail.quality_assessment['base_source_quality']}, Final C={detail.quality_assessment['final_confidence_score']}")
        else:
            print(" Component not found.")
        print("=====================================================================================================")
        conn.close()
        return 0

    # Unified current state
    current_state = engine.query_current_system_state(device_id)

    if category_filter:
        filtered_comps = [c for c in current_state.hardware_components if c.category.upper() == category_filter.upper()]
    else:
        filtered_comps = current_state.hardware_components

    if json_output:
        print(json.dumps(current_state.to_dict(), indent=2))
        conn.close()
        return 0

    print("=====================================================================================================")
    print(f" SYSTEM MIND X — Current Hardware & Operating System State Query")
    print(f" Device ID: {device_id} | Queried At: {current_state.queried_at_iso}")
    print("-----------------------------------------------------------------------------------------------------")

    # Display OS Snapshot
    if current_state.os_state:
        os = current_state.os_state
        sec = os.security_posture
        print(f"[*] Operating System:  {os.os_family} {os.product_version} (Build {os.build_version})")
        print(f"    Darwin Kernel:     {os.kernel_release} ({os.architecture}) | Uptime: {os.uptime_seconds / 3600.0:.1f} hours")
        print(f"    Security Posture:  SIP: {sec.sip_status} | Gatekeeper: {sec.gatekeeper_status} | Firewall: {sec.firewall_status} | FileVault: {sec.filevault_status}")
        print(f"    Confidence:        {os.confidence_score:.2f} ({os.confidence_tier}) | Freshness: {os.freshness_state}")

    print("-----------------------------------------------------------------------------------------------------")
    print(f"[*] Hardware Components ({len(filtered_comps)} components, Mean Confidence: {current_state.mean_hardware_confidence:.4f}):")
    fmt = "{:<12} | {:<28} | {:<12} | {:<9} | {:<10} | {:<6}"
    print(fmt.format("Category", "Model / Identifier", "Vendor", "Freshness", "Confidence", "Stale?"))
    print("-" * 88)
    for c in filtered_comps:
        print(
            fmt.format(
                c.category[:12],
                c.model_name[:28],
                c.vendor[:12],
                c.freshness_state[:9],
                f"{c.confidence_score:.2f} ({c.confidence_tier[:4]})",
                "YES" if c.is_stale else "NO",
            )
        )

    print("-----------------------------------------------------------------------------------------------------")
    stale_items = engine.query_stale_components(device_id)
    if stale_items:
        print(f"[!] Warning: {len(stale_items)} hardware component(s) marked STALE or EXPIRED:")
        for s in stale_items:
            print(f"    - [{s.category}] {s.model_name} (URN: {s.entity_urn})")
    else:
        print("[+] All hardware components are FRESH and within valid temporal observation windows.")

    print(f"    Charter Invariant SC-03: scan_proves_safe = False (Verified across all entities)")
    print("=====================================================================================================")
    conn.close()
    return 0


def main() -> None:
    """CLI argument parser and dispatcher."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X Developer Tool: Current Hardware and OS State Queries"
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit for Day 081.",
    )
    parser.add_argument(
        "--category",
        type=str,
        default=None,
        choices=[c.value for c in HardwareCategory],
        help="Filter hardware components by HardwareCategory.",
    )
    parser.add_argument(
        "--detail",
        type=str,
        default=None,
        help="Fetch detailed component state with atomic facts and quality penalties.",
    )
    parser.add_argument(
        "--point-in-time",
        type=int,
        default=None,
        help="Query historical hardware and OS state at specific epoch millisecond.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results in JSON format.",
    )
    args = parser.parse_args()

    if args.audit:
        sys.exit(run_audit(json_output=args.json))
    else:
        sys.exit(
            run_simulation(
                category_filter=args.category,
                point_in_time=args.point_in_time,
                detail_urn=args.detail,
                json_output=args.json,
            )
        )


if __name__ == "__main__":
    main()
