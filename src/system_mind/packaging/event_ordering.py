"""Packaging and safety invariant validator for Day 086 Out-of-Order and Duplicate Event Handling."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class EventOrderingAuditResult:
    """Outcome of auditing Day 086 out-of-order and duplicate event handling."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class EventOrderingPackagingValidator:
    """Audits completeness, safety, and packaging of Day 086 event ordering and deduplication components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0021_out_of_order_and_duplicate_events.sql"),
        Path("src/system_mind/twin/ordering.py"),
        Path("docs/design/DAY_086_OUT_OF_ORDER_AND_DUPLICATE_EVENTS.md"),
        Path("tools/detect_out_of_order_events.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> EventOrderingAuditResult:
        """Executes comprehensive packaging audit across event ordering components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0021_out_of_order_and_duplicate_events.sql"
        )
        module_file = base / "src/system_mind/twin/ordering.py"
        design_file = (
            base / "docs/design/DAY_086_OUT_OF_ORDER_AND_DUPLICATE_EVENTS.md"
        )
        tool_file = base / "tools/detect_out_of_order_events.py"

        mig_present = migration_file.is_file()
        mod_present = module_file.is_file()
        des_present = design_file.is_file()
        tool_present = tool_file.is_file()

        if not mig_present:
            issues.append(f"Missing migration file: {migration_file}")
        if not mod_present:
            issues.append(f"Missing domain module file: {module_file}")
        if not des_present:
            issues.append(f"Missing design note: {design_file}")
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file}")

        # AST Safety analysis on module and tool
        ast_valid = True
        for f in (module_file, tool_file):
            if f.is_file():
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            func = node.func
                            if isinstance(func, ast.Attribute):
                                if func.attr == "system" and isinstance(func.value, ast.Name) and func.value.id == "os":
                                    ast_valid = False
                                    issues.append(f"Prohibited os.system call detected in {f.name}")
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    ast_valid = False
                                    issues.append(f"Prohibited shell=True detected in {f.name}")
                except Exception as e:
                    ast_valid = False
                    issues.append(f"AST parsing error in {f.name}: {e}")

        # Charter invariant checks in migration and code
        charter_valid = True
        if mig_present:
            sql = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" not in sql:
                charter_valid = False
                issues.append("Migration 0021 missing strict scan_proves_safe check constraint")
            if "event_ingestion_anomalies" not in sql or "event_deduplication_cache" not in sql:
                charter_valid = False
                issues.append("Migration 0021 missing required anomaly or deduplication tables")

        # Functional verification
        func_valid = False
        if mig_present and mod_present:
            try:
                conn = sqlite3.connect(":memory:")
                mig_dir = base / "src/system_mind/database/migrations"
                for mig in sorted(mig_dir.glob("*.sql")):
                    raw_sql = mig.read_text(encoding="utf-8")
                    up_sql = raw_sql.split("-- DOWN")[0].replace("-- UP", "")
                    conn.executescript(up_sql)

                from system_mind.twin.graph import DigitalTwinGraph
                from system_mind.twin.ordering import (
                    IngestionAction,
                    IngestionEventEnvelope,
                    OrderingAnomalyType,
                    TemporalEventIngestionCoordinator,
                )

                graph = DigitalTwinGraph()
                coord = TemporalEventIngestionCoordinator(conn=conn, device_id="audit-device", graph=graph)

                # Ingestion 1: In-order spawn
                e1 = IngestionEventEnvelope(
                    event_id="evt-aud-1",
                    device_id="audit-device",
                    entity_urn="urn:systemmind:proc:audit-device:100:1000",
                    event_type="PROCESS_SPAWNED",
                    event_epoch_ms=1000,
                    payload={"pid": 100, "name": "audit_proc"},
                )
                r1 = coord.ingest_event(e1)
                assert r1.action == IngestionAction.APPLIED_IN_ORDER
                assert r1.is_duplicate is False
                assert r1.is_out_of_order is False

                # Ingestion 2: Exact duplicate
                r2 = coord.ingest_event(e1)
                assert r2.action == IngestionAction.DROPPED_DUPLICATE
                assert r2.is_duplicate is True

                # Ingestion 3: Newer event (exit)
                e3 = IngestionEventEnvelope(
                    event_id="evt-aud-3",
                    device_id="audit-device",
                    entity_urn="urn:systemmind:proc:audit-device:100:1000",
                    event_type="PROCESS_EXITED",
                    event_epoch_ms=2000,
                    payload={"pid": 100, "exit_code": 0},
                )
                r3 = coord.ingest_event(e3)
                assert r3.action == IngestionAction.APPLIED_IN_ORDER
                assert coord.get_high_water_mark("urn:systemmind:proc:audit-device:100:1000") == 2000

                # Ingestion 4: Out-of-order past observation
                e4 = IngestionEventEnvelope(
                    event_id="evt-aud-4",
                    device_id="audit-device",
                    entity_urn="urn:systemmind:proc:audit-device:100:1000",
                    event_type="PROCESS_METRICS",
                    event_epoch_ms=1500,
                    payload={"pid": 100, "cpu_usage": 12.5},
                )
                r4 = coord.ingest_event(e4)
                assert r4.is_out_of_order is True
                assert r4.action == IngestionAction.APPLIED_OUT_OF_ORDER_RETROACTIVE

                stats = coord.get_statistics()
                assert stats.total_events_processed == 4
                assert stats.exact_duplicates_count == 1
                assert stats.out_of_order_count == 1
                assert stats.inversions_prevented_count == 1

                anomalies = coord.get_anomalies(device_id="audit-device")
                assert len(anomalies) >= 2

                func_valid = True
                conn.close()
            except Exception as e:
                issues.append(f"Functional verification failed: {e}")

        is_valid = bool(
            mig_present
            and mod_present
            and des_present
            and tool_present
            and ast_valid
            and charter_valid
            and func_valid
            and not issues
        )

        return EventOrderingAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            module_present=mod_present,
            design_note_present=des_present,
            migration_present=mig_present,
            tool_present=tool_present,
            ast_safety_valid=ast_valid,
            charter_invariants_valid=charter_valid,
            functional_verification_valid=func_valid,
            scan_proves_safe=False,
        )
