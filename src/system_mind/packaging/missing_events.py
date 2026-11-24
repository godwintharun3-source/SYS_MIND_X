"""Packaging and safety invariant validator for Day 087 Missing Events and Reconciliation."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class MissingEventsAuditResult:
    """Outcome of auditing Day 087 missing events and reconciliation behavior."""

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


class MissingEventsPackagingValidator:
    """Audits completeness, safety, and packaging of Day 087 missing events and reconciliation components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0022_missing_events_and_reconciliation.sql"),
        Path("src/system_mind/twin/missing_events.py"),
        Path("docs/design/DAY_087_MISSING_EVENTS_AND_RECONCILIATION.md"),
        Path("tools/detect_missing_events.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> MissingEventsAuditResult:
        """Executes comprehensive packaging audit across missing events and reconciliation components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0022_missing_events_and_reconciliation.sql"
        )
        module_file = base / "src/system_mind/twin/missing_events.py"
        design_file = (
            base / "docs/design/DAY_087_MISSING_EVENTS_AND_RECONCILIATION.md"
        )
        tool_file = base / "tools/detect_missing_events.py"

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
                                if (
                                    func.attr == "system"
                                    and isinstance(func.value, ast.Name)
                                    and func.value.id == "os"
                                ):
                                    ast_valid = False
                                    issues.append(f"Prohibited os.system call detected in {f.name}")
                            for kw in node.keywords:
                                if (
                                    kw.arg == "shell"
                                    and isinstance(kw.value, ast.Constant)
                                    and kw.value.value is True
                                ):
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
                issues.append("Migration 0022 missing strict scan_proves_safe check constraint")
            if "missing_event_detections" not in sql:
                charter_valid = False
                issues.append("Migration 0022 missing required missing_event_detections table")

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

                from system_mind.core.types import ComponentOwnership
                from system_mind.twin.graph import DigitalTwinGraph
                from system_mind.twin.missing_events import (
                    MissingEventReason,
                    MissingEventReconciliationEngine,
                    MissingEventStatus,
                )
                from system_mind.twin.models import TwinEntity, TwinEntityType

                graph = DigitalTwinGraph()
                engine = MissingEventReconciliationEngine(conn=conn, device_id="audit-device", graph=graph)

                # 1. Test sequence continuity
                r1 = engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=1)
                assert r1 is None

                r2 = engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=2)
                assert r2 is None

                r3 = engine.track_sequence_continuity(source_stream_id="stream-1", sequence_number=5)
                assert r3 is not None
                assert r3.missing_count == 2
                assert r3.reason == MissingEventReason.SEQUENCE_GAP

                # 2. Test unobserved termination
                proc_urn = "urn:systemmind:proc:audit-device:999:1000"
                entity = TwinEntity(
                    entity_id=proc_urn,
                    entity_type=TwinEntityType.PROCESS,
                    ownership=ComponentOwnership.USER_MANAGED,
                    attributes={"pid": 999, "name": "worker", "spawn_epoch_ms": 1000},
                    provenance_source="collector.macos_process",
                )
                graph.add_entity(entity)

                term_rec, _ = engine.reconcile_unobserved_termination(
                    entity_urn=proc_urn,
                    domain="process",
                    last_observed_epoch_ms=2000,
                    sweep_completed_epoch_ms=4000,
                )
                assert term_rec.reason == MissingEventReason.UNOBSERVED_TERMINATION
                assert term_rec.status == MissingEventStatus.RECONCILED
                assert graph.get_entity(proc_urn).is_stale is True

                # 3. Test unobserved inception
                incept_rec, _ = engine.reconcile_unobserved_inception(
                    entity_urn="urn:systemmind:proc:audit-device:1001:3000",
                    domain="process",
                    observed_epoch_ms=3000,
                    first_observation_event_type="PROCESS_EXITED",
                    collector_sweep_start_epoch_ms=1000,
                    details={"pid": 1001, "name": "orphan_proc"},
                )
                assert incept_rec.reason == MissingEventReason.UNOBSERVED_INCEPTION
                assert incept_rec.status == MissingEventStatus.RECONCILED
                assert graph.get_entity("urn:systemmind:proc:audit-device:1001:3000") is not None

                # 4. Summary metrics
                summary = engine.get_reconciliation_summary(device_id="audit-device")
                assert summary.total_detections >= 3
                assert summary.sequence_gaps_count >= 1
                assert summary.unobserved_terminations_count >= 1
                assert summary.unobserved_inceptions_count >= 1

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

        return MissingEventsAuditResult(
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
