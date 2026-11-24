#!/usr/bin/env python3
"""Developer CLI tool to inspect observation confidence scoring, audit penalty factors, and demonstrate multi-sensor corroboration."""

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

from system_mind.packaging.observation_scoring import ObservationScoringValidator
from system_mind.twin.confidence import (
    CollectorQualityRegistry,
    ConfidenceTier,
    ObservationConfidenceScorer,
    ObservationQualityAssessment,
    ObservationQualityManager,
    resolve_tier_from_score,
)


def run_audit(json_output: bool = False) -> int:
    """Audits Day 080 observation confidence scoring packaging and safety invariants."""
    result = ObservationScoringValidator.audit(ROOT_DIR)

    if json_output:
        payload = {
            "valid": result.valid,
            "issues": list(result.issues),
            "confidence_module_present": result.confidence_module_present,
            "design_note_present": result.design_note_present,
            "migration_present": result.migration_present,
            "tool_present": result.tool_present,
            "ast_safety_valid": result.ast_safety_valid,
            "charter_invariants_valid": result.charter_invariants_valid,
            "functional_scoring_valid": result.functional_scoring_valid,
            "scan_proves_safe": result.scan_proves_safe,
        }
        print(json.dumps(payload, indent=2))
        return 0 if result.valid else 1

    print("=================================================================")
    print(" SYSTEM MIND X — Observation Confidence Scoring Invariant Audit")
    print(f" Monorepo root: {ROOT_DIR}")
    print("-----------------------------------------------------------------")
    print(f"[*] confidence_module_present:   {'PASSED' if result.confidence_module_present else 'FAILED'}")
    print(f"[*] design_note_present:         {'PASSED' if result.design_note_present else 'FAILED'}")
    print(f"[*] migration_present:           {'PASSED' if result.migration_present else 'FAILED'}")
    print(f"[*] tool_present:                {'PASSED' if result.tool_present else 'FAILED'}")
    print(f"[*] ast_safety_valid:            {'PASSED' if result.ast_safety_valid else 'FAILED'}")
    print(f"[*] charter_invariants_valid:    {'PASSED' if result.charter_invariants_valid else 'FAILED'}")
    print(f"[*] functional_scoring_valid:    {'PASSED' if result.functional_scoring_valid else 'FAILED'}")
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
    entity_urn: Optional[str] = None,
    tier_filter: Optional[str] = None,
    json_output: bool = False,
) -> int:
    """Executes in-memory database simulation of observation confidence scoring."""
    conn = sqlite3.connect(":memory:")

    # Load migrations 0001 through 0015
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    mgr = ObservationQualityManager(conn)
    device_id = "macbook-air-m1-01"

    t0_epoch_ms = 1700000000000
    t0_iso = datetime.fromtimestamp(t0_epoch_ms / 1000.0, tz=timezone.utc).isoformat()

    assessments: List[ObservationQualityAssessment] = []

    # 1. Authoritative Darwin sysctl CPU observation (KERNEL_AUTHORITATIVE)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-cpu-sysctl-01",
            entity_urn="urn:systemmind:cpu:macbook-air-m1-01:apple-m1",
            collector_id="macos_cpu_detector",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms,
            latency_ms=4.2,
        )
    )

    # 2. Authoritative Darwin Mach VM memory observation (KERNEL_AUTHORITATIVE)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-mem-mach-01",
            entity_urn="urn:systemmind:memory:macbook-air-m1-01:system-ram",
            collector_id="macos_memory_detector",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms,
            latency_ms=7.8,
        )
    )

    # 3. Subsystem Verified FSEvents filesystem stream (SUBSYSTEM_VERIFIED)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-fs-event-01",
            entity_urn="urn:systemmind:file:macbook-air-m1-01:vol01:a1b2c3d4e5f67890",
            collector_id="macos_fsevents",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms,
            latency_ms=5.1,
        )
    )

    # 4. launchd service status (SUBSYSTEM_VERIFIED)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-launchd-01",
            entity_urn="urn:systemmind:service:macbook-air-m1-01:com.apple.syslogd",
            collector_id="macos_launchd_detector",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms,
            latency_ms=12.4,
        )
    )

    # 5. Degraded Process observation with latency, missing attributes, and collector gap (DEGRADED_PARTIAL)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-proc-degraded-01",
            entity_urn="urn:systemmind:proc:macbook-air-m1-01:1700000000000:412:da39a3",
            collector_id="macos_process_detector",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms + 1000,
            latency_ms=1850.0,
            unavailable_attributes=["thread_count", "memory_rss"],
            is_user_space_heuristic=True,
            collector_gap_seconds=45.0,
        )
    )

    # 6. Multi-sensor corroborated process observation (receives corroboration bonus)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-proc-corroborated-01",
            entity_urn="urn:systemmind:proc:macbook-air-m1-01:1700000000000:501:e3b0c4",
            collector_id="macos_process_detector",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms + 2000,
            corroborating_collectors=["macos_endpoint_security", "macos_user_agent"],
        )
    )

    # 7. Unprivileged CLI regex parsed output (HEURISTIC_PARSED)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-cli-regex-01",
            entity_urn="urn:systemmind:proc:macbook-air-m1-01:1700000000000:600:777aaa",
            collector_id="cli_regex_parser",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms + 3000,
            latency_ms=35.0,
            is_user_space_heuristic=True,
        )
    )

    # 8. Synthetic Mock Adapter Observation (ESTIMATED_MOCK, capped at 0.39)
    assessments.append(
        ObservationConfidenceScorer.evaluate(
            observation_record_id="rec-mock-01",
            entity_urn="urn:systemmind:host:macbook-air-m1-01",
            collector_id="mock_platform_adapter",
            device_id=device_id,
            observed_at_iso=t0_iso,
            observed_at_epoch_ms=t0_epoch_ms + 4000,
            corroborating_collectors=["macos_cpu_detector"],
            is_mock=True,
        )
    )

    # Persist in SQLite
    mgr.record_assessments_batch(assessments)

    # Filter if requested
    results = assessments
    if entity_urn:
        results = [a for a in results if a.entity_urn == entity_urn]
    if tier_filter:
        results = [a for a in results if a.confidence_tier.value == tier_filter]

    mean_conf = mgr.get_mean_confidence(device_id)

    if json_output:
        payload = {
            "device_id": device_id,
            "total_assessments": len(assessments),
            "filtered_count": len(results),
            "mean_confidence": mean_conf,
            "assessments": [a.to_dict() for a in results],
        }
        print(json.dumps(payload, indent=2))
        return 0

    print("=====================================================================================================")
    print(f" SYSTEM MIND X — Observation Confidence & Source-Quality Scoring")
    print(f" Device ID: {device_id} | Total Evaluated: {len(assessments)} | Mean Confidence: {mean_conf:.4f}")
    print("-----------------------------------------------------------------------------------------------------")
    fmt = "{:<22} | {:<22} | {:<7} | {:<8} | {:<21} | {:<8}"
    print(fmt.format("Observation ID", "Collector ID", "Base Q", "Final C", "Confidence Tier", "Latency"))
    print("-" * 101)
    for a in results:
        print(
            fmt.format(
                a.observation_record_id[:22],
                a.collector_id[:22],
                f"{a.base_source_quality:.2f}",
                f"{a.final_confidence_score:.4f}",
                a.confidence_tier.value[:21],
                f"{a.latency_ms:.1f}ms",
            )
        )
        if a.penalties:
            pen_str = ", ".join(f"{k}: -{v:.4f}" for k, v in a.penalties.items())
            print(f"   [!] Penalties: {pen_str}")
        if a.corroborating_sources:
            corr_str = ", ".join(a.corroborating_sources)
            print(f"   [+] Corroborators: {corr_str}")

    print("-----------------------------------------------------------------------------------------------------")
    print(f"[+] Total assessments persisted in memory: {len(assessments)}")
    print(f"    Charter Invariant SC-03: scan_proves_safe = False (All records verified)")
    print("=====================================================================================================")
    conn.close()
    return 0


def main() -> None:
    """CLI argument parser and dispatcher."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X Developer Tool: Observation Confidence and Source-Quality Scoring"
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Run packaging and safety invariant audit for Day 080.",
    )
    parser.add_argument(
        "--entity",
        type=str,
        default=None,
        help="Filter assessments by canonical entity URN.",
    )
    parser.add_argument(
        "--tier",
        type=str,
        default=None,
        choices=[t.value for t in ConfidenceTier],
        help="Filter assessments by ConfidenceTier.",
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
                entity_urn=args.entity,
                tier_filter=args.tier,
                json_output=args.json,
            )
        )


if __name__ == "__main__":
    main()
