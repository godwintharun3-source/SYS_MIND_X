"""Packaging and safety invariant validator for Day 081 Current Hardware and OS State Queries."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class HardwareOsQueriesAuditResult:
    """Outcome of auditing Day 081 hardware and OS state query components and invariants."""

    valid: bool
    issues: tuple[str, ...]
    query_module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_queries_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class HardwareOsQueriesValidator:
    """Audits the completeness, safety, and packaging of Day 081 hardware and OS state queries."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0016_hardware_os_state_views_and_indices.sql"),
        Path("src/system_mind/twin/hardware_os_queries.py"),
        Path("docs/design/DAY_081_CURRENT_HARDWARE_AND_OS_STATE_QUERIES.md"),
        Path("tools/detect_hardware_os_queries.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> HardwareOsQueriesAuditResult:
        """Executes comprehensive packaging audit across hardware/OS query components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0016_hardware_os_state_views_and_indices.sql"
        )
        module_file = base / "src/system_mind/twin/hardware_os_queries.py"
        design_file = (
            base / "docs/design/DAY_081_CURRENT_HARDWARE_AND_OS_STATE_QUERIES.md"
        )
        tool_file = base / "tools/detect_hardware_os_queries.py"

        migration_present = migration_file.is_file()
        if not migration_present:
            issues.append(f"Missing migration file: {migration_file.relative_to(base)}")

        query_module_present = module_file.is_file()
        if not query_module_present:
            issues.append(f"Missing query module: {module_file.relative_to(base)}")

        design_note_present = design_file.is_file()
        if not design_note_present:
            issues.append(f"Missing design note: {design_file.relative_to(base)}")

        tool_present = tool_file.is_file()
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file.relative_to(base)}")

        # AST Safety Check (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        for target in [module_file, tool_file]:
            if target.is_file():
                try:
                    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if node.func.attr in ("system", "popen", "spawn"):
                                    ast_safety_valid = False
                                    issues.append(
                                        f"Prohibited shell execution AST node '{node.func.attr}' in {target.name}"
                                    )
                except Exception as exc:
                    ast_safety_valid = False
                    issues.append(f"AST parse error in {target.name}: {exc}")

        # Charter Invariant Checks (SC-03 & reversible views)
        charter_invariants_valid = True
        if migration_present:
            sql_text = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0016 missing scan_proves_safe in relational views.")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0016 missing reversible -- UP or -- DOWN markers.")

        # Functional Queries Test
        functional_queries_valid = True
        if migration_present and query_module_present:
            try:
                from system_mind.twin.hardware_os_queries import (
                    HardwareCategory,
                    HardwareComponentState,
                    HardwareOsQueryEngine,
                    OsSecurityPosture,
                    OsStateSnapshot,
                )

                conn = sqlite3.connect(":memory:")

                # Apply migrations 0001 through 0016
                migrations_dir = base / "src/system_mind/database/migrations"
                for mig_file in sorted(migrations_dir.glob("*.sql")):
                    sql = mig_file.read_text(encoding="utf-8")
                    up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
                    conn.executescript(up_sql)

                engine = HardwareOsQueryEngine(conn)
                device_id = "test-device-01"

                # Seed OS entity
                conn.execute(
                    """
                    INSERT INTO os_kernel_entities (
                        entity_urn, device_id, os_family, product_version, build_version,
                        kernel_release, architecture, security_posture_json, observed_at,
                        provenance_source, scan_proves_safe
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                    """,
                    (
                        "urn:systemmind:os:test-device-01:darwin",
                        device_id,
                        "macOS",
                        "15.1",
                        "24B83",
                        "24.1.0",
                        "arm64",
                        '{"sip_status": "ENABLED", "gatekeeper_status": "ENABLED", "firewall_status": "ENABLED", "filevault_status": "ENABLED", "boot_epoch_ms": 1700000000000, "uptime_seconds": 3600.0}',
                        "2026-11-19T10:00:00Z",
                        "macos_identity_detector",
                    ),
                )

                # Seed Hardware entities
                conn.execute(
                    """
                    INSERT INTO hardware_entities (
                        entity_urn, device_id, category, model_name, vendor, serial_hash,
                        attributes_json, observed_at, provenance_source, scan_proves_safe
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                    """,
                    (
                        "urn:systemmind:cpu:test-device-01:apple-m1",
                        device_id,
                        "CPU",
                        "Apple M1",
                        "Apple Inc.",
                        "hash_cpu_01",
                        '{"core_count": 8, "perf_cores": 4, "eff_cores": 4}',
                        "2026-11-19T10:00:00Z",
                        "macos_cpu_detector",
                    ),
                )
                conn.commit()

                # Test OS state query
                os_snap = engine.query_current_os_state(device_id)
                if not os_snap:
                    functional_queries_valid = False
                    issues.append("Failed to query current OS state.")
                elif os_snap.security_posture.sip_status != "ENABLED":
                    functional_queries_valid = False
                    issues.append(f"Expected SIP ENABLED, got {os_snap.security_posture.sip_status}")

                # Test Hardware state query
                hw_comps = engine.query_current_hardware_components(device_id)
                if len(hw_comps) != 1:
                    functional_queries_valid = False
                    issues.append(f"Expected 1 hardware component, got {len(hw_comps)}")

                # Test Unified state query
                sys_state = engine.query_current_system_state(device_id)
                if not sys_state.cpu or sys_state.cpu.model_name != "Apple M1":
                    functional_queries_valid = False
                    issues.append("Unified state query failed to resolve CPU component.")

                # Test SC-03 invariant enforcement
                try:
                    HardwareComponentState(
                        entity_urn="urn:systemmind:cpu:test:cpu0",
                        device_id=device_id,
                        category="CPU",
                        model_name="M1",
                        vendor="Apple",
                        serial_hash="",
                        attributes={},
                        observed_at_iso="2026-11-19T10:00:00Z",
                        observed_at_epoch_ms=1700000000000,
                        freshness_state="FRESH",
                        staleness_score=0.0,
                        is_stale=False,
                        confidence_score=1.0,
                        confidence_tier="KERNEL_AUTHORITATIVE",
                        provenance_source="detector",
                        scan_proves_safe=True,  # Prohibited!
                    )
                    functional_queries_valid = False
                    issues.append("HardwareComponentState failed to reject scan_proves_safe=True.")
                except ValueError:
                    pass  # Correctly rejected

                conn.close()
            except Exception as e:
                functional_queries_valid = False
                issues.append(f"Functional queries validation error: {e}")

        all_valid = (
            migration_present
            and query_module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_queries_valid
            and len(issues) == 0
        )

        return HardwareOsQueriesAuditResult(
            valid=all_valid,
            issues=tuple(issues),
            query_module_present=query_module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_queries_valid=functional_queries_valid,
            scan_proves_safe=False,
        )
