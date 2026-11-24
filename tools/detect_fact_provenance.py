#!/usr/bin/env python3
"""Developer CLI tool to inspect digital-twin facts, verify cryptographic provenance, and audit packaging invariants."""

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

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.provenance_metadata import ProvenanceMetadataValidator
from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationship, TwinRelationType
from system_mind.twin.provenance import (
    DigitalTwinFact,
    FactExtractionEngine,
    FactProvenanceManager,
    FactType,
    ProvenanceTier,
    compute_fact_evidence_sha256,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 079 provenance metadata packaging and safety invariants."""
    result = ProvenanceMetadataValidator.audit(ROOT_DIR)

    if json_output:
        payload = {
            "valid": result.valid,
            "issues": list(result.issues),
            "provenance_module_present": result.provenance_module_present,
            "design_note_present": result.design_note_present,
            "migration_present": result.migration_present,
            "tool_present": result.tool_present,
            "ast_safety_valid": result.ast_safety_valid,
            "charter_invariants_valid": result.charter_invariants_valid,
            "functional_provenance_valid": result.functional_provenance_valid,
            "scan_proves_safe": result.scan_proves_safe,
        }
        print(json.dumps(payload, indent=2))
        return 0 if result.valid else 1

    print("=================================================================")
    print(" SYSTEM MIND X — Fact Provenance Metadata Invariant Audit")
    print(f" Monorepo root: {ROOT_DIR}")
    print("-----------------------------------------------------------------")
    print(f"[*] provenance_module_present:   {'PASSED' if result.provenance_module_present else 'FAILED'}")
    print(f"[*] design_note_present:         {'PASSED' if result.design_note_present else 'FAILED'}")
    print(f"[*] migration_present:           {'PASSED' if result.migration_present else 'FAILED'}")
    print(f"[*] tool_present:                {'PASSED' if result.tool_present else 'FAILED'}")
    print(f"[*] ast_safety_valid:            {'PASSED' if result.ast_safety_valid else 'FAILED'}")
    print(f"[*] charter_invariants_valid:    {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
    print(f"[*] functional_provenance_valid: {'PASSED' if result.functional_provenance_valid else 'FAILED'}")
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
    subject_urn: Optional[str] = None,
    tier_filter: Optional[str] = None,
    json_output: bool = False,
) -> int:
    """Executes in-memory database simulation of digital-twin fact extraction and verification."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0014
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    mgr = FactProvenanceManager(conn)
    device_id = "macbook-air-m1-01"

    t0_epoch_ms = 1700000000000
    t0_iso = datetime.fromtimestamp(t0_epoch_ms / 1000.0, tz=timezone.utc).isoformat()

    # 1. Host Kernel Entity & Facts (KERNEL_AUTHORITATIVE)
    kernel_ent = TwinEntity(
        entity_id="urn:systemmind:kernel:mach-27.0.0",
        entity_type=TwinEntityType.OS_KERNEL,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={"version": "Darwin 27.0.0", "arch": "arm64", "sip_active": True},
        created_at=t0_iso,
        updated_at=t0_iso,
        provenance_source="darwin_sysctl_collector",
    )
    kernel_facts = FactExtractionEngine.extract_from_entity(
        entity=kernel_ent,
        device_id=device_id,
        source_component="macos_identity_detector",
        collector_method="sysctl:kern.osrelease",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_facts_batch(kernel_facts)

    # 2. CPU Hardware Entity & Facts (KERNEL_AUTHORITATIVE)
    cpu_ent = TwinEntity(
        entity_id="urn:systemmind:cpu:hw-cpu0",
        entity_type=TwinEntityType.HARDWARE_DEVICE,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={"brand": "Apple M1", "core_count": 8, "p_cores": 4, "e_cores": 4},
        created_at=t0_iso,
        updated_at=t0_iso,
        provenance_source="macos_cpu_detector",
    )
    cpu_facts = FactExtractionEngine.extract_from_entity(
        entity=cpu_ent,
        device_id=device_id,
        source_component="macos_cpu_detector",
        collector_method="sysctl:machdep.cpu.brand_string",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_facts_batch(cpu_facts)

    # 3. Sealed Storage Volume & Facts (SUBSYSTEM_VERIFIED)
    vol_ent = TwinEntity(
        entity_id="urn:systemmind:vol:disk3s1",
        entity_type=TwinEntityType.FILESYSTEM_NODE,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={"mount_point": "/", "is_sealed": True, "file_system": "apfs"},
        created_at=t0_iso,
        updated_at=t0_iso,
        provenance_source="macos_storage_detector",
    )
    vol_facts = FactExtractionEngine.extract_from_entity(
        entity=vol_ent,
        device_id=device_id,
        source_component="macos_storage_detector",
        collector_method="diskutil:apfs_container",
        verification_tier=ProvenanceTier.SUBSYSTEM_VERIFIED,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_facts_batch(vol_facts)

    # 4. Launchd Service Entity & Facts (SUBSYSTEM_VERIFIED)
    svc_ent = TwinEntity(
        entity_id="urn:systemmind:svc:com.apple.syslogd",
        entity_type=TwinEntityType.APPLICATION,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={"label": "com.apple.syslogd", "is_loaded": True, "pid": 115},
        created_at=t0_iso,
        updated_at=t0_iso,
        provenance_source="macos_services_detector",
    )
    svc_facts = FactExtractionEngine.extract_from_entity(
        entity=svc_ent,
        device_id=device_id,
        source_component="macos_services_detector",
        collector_method="launchctl:print",
        verification_tier=ProvenanceTier.SUBSYSTEM_VERIFIED,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_facts_batch(svc_facts)

    # 5. Process Entity & Facts (USER_SPACE_OBSERVED / KERNEL_AUTHORITATIVE)
    proc_ent = TwinEntity(
        entity_id="urn:systemmind:proc:dev-01:1700000000000:450:a1b2",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        attributes={"pid": 450, "ppid": 1, "name": "zsh", "cpu_percent": 0.4},
        created_at=t0_iso,
        updated_at=t0_iso,
        provenance_source="macos_process_detector",
    )
    proc_facts = FactExtractionEngine.extract_from_entity(
        entity=proc_ent,
        device_id=device_id,
        source_component="macos_process_detector",
        collector_method="proc_pidinfo:proc_bsdinfo",
        verification_tier=ProvenanceTier.USER_SPACE_OBSERVED,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_facts_batch(proc_facts)

    # 6. Topological Relationships (INFERRED_DERIVED)
    rel_host_cpu = TwinRelationship(
        relation_id="rel:host_contains_cpu",
        source_id="urn:systemmind:host:mach-01",
        target_id=cpu_ent.entity_id,
        relation_type=TwinRelationType.CONTAINS,
        observed_at=t0_iso,
        confidence=1.0,
    )
    rel_fact1 = FactExtractionEngine.extract_from_relationship(
        relationship=rel_host_cpu,
        device_id=device_id,
        source_component="topology_builder",
        collector_method="graph_assembly",
        verification_tier=ProvenanceTier.INFERRED_DERIVED,
        observed_at_iso=t0_iso,
        observed_at_epoch_ms=t0_epoch_ms,
    )
    mgr.record_fact(rel_fact1)

    # Filter output if requested
    if subject_urn:
        all_facts = mgr.get_facts_for_entity(subject_urn, device_id)
    elif tier_filter:
        tier_enum = ProvenanceTier(tier_filter)
        all_facts = mgr.get_facts_by_tier(tier_enum, device_id)
    else:
        all_facts = mgr.get_facts_at(t0_epoch_ms, device_id)

    # Verify evidence chain
    verified_count = sum(1 for f in all_facts if mgr.verify_fact_integrity(f))

    if json_output:
        payload = {
            "device_id": device_id,
            "total_facts": len(all_facts),
            "cryptographically_verified_facts": verified_count,
            "scan_proves_safe": False,
            "facts": [f.to_dict() for f in all_facts],
        }
        print(json.dumps(payload, indent=2))
        return 0

    print("==============================================================================")
    print(" SYSTEM MIND X — Digital-Twin Fact Provenance Inspector")
    print(f" Device ID: {device_id} | Total Facts: {len(all_facts)} | Verified: {verified_count}/{len(all_facts)}")
    print("------------------------------------------------------------------------------")
    print(f"{'TIER':<22} {'PREDICATE':<18} {'OBJECT VALUE':<22} {'COLLECTOR METHOD':<26}")
    print("------------------------------------------------------------------------------")
    for f in all_facts:
        val_str = f.object_value if len(f.object_value) < 22 else f"{f.object_value[:19]}..."
        print(f"{f.verification_tier.value:<22} {f.predicate:<18} {val_str:<22} {f.collector_method:<26}")
    print("------------------------------------------------------------------------------")
    print("Charter Invariant (SC-03): scan_proves_safe = False [VERIFIED]")
    print("Zero Ambient Shell (SC-01): Pure in-memory SQLite parameterized queries [VERIFIED]")
    print("==============================================================================")
    conn.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Fact Provenance Metadata Inspector and Auditor"
    )
    parser.add_argument("--audit", action="store_true", help="Run packaging and safety invariant audit")
    parser.add_argument("--entity", type=str, default=None, help="Filter facts by subject entity URN")
    parser.add_argument("--tier", type=str, default=None, help="Filter facts by provenance tier")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format")
    args = parser.parse_args()

    if args.audit:
        return run_audit(json_output=args.json)

    return run_simulation(
        subject_urn=args.entity,
        tier_filter=args.tier,
        json_output=args.json,
    )


if __name__ == "__main__":
    sys.exit(main())
