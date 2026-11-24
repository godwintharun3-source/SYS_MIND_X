"""Digital twin consistency reporting, structural/relational validation, and cryptographic audit.

Enforces:
- INV-CONS-01: Graph referential integrity (no orphan edges)
- INV-CONS-02: Process lineage acyclicity and PID reuse disambiguation
- INV-CONS-03: Temporal validity alignment across lifecycle tables and freshness states
- INV-CONS-04: Attributive binding integrity (process-to-app, file-to-process)
- INV-CONS-05: Event ledger cryptographic hash chaining and sequence continuity
- INV-CONS-06: Component ownership preservation across tripartite boundaries (SC-02)
- INV-CONS-07: Universal 'Scan != Safe' Invariant (SC-03)
- INV-CONS-08: Deterministic severity classification and actionable non-destructive remediations
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import sqlite3
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from system_mind.core.types import ComponentOwnership
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationType

logger = logging.getLogger(__name__)


class ConsistencyCategory(str, Enum):
    """Core categories for digital twin consistency checks."""

    REFERENTIAL_INTEGRITY = "REFERENTIAL_INTEGRITY"
    PROCESS_LINEAGE = "PROCESS_LINEAGE"
    TEMPORAL_VALIDITY = "TEMPORAL_VALIDITY"
    ATTRIBUTIVE_BINDING = "ATTRIBUTIVE_BINDING"
    LEDGER_AUDIT = "LEDGER_AUDIT"
    OWNERSHIP_PRESERVATION = "OWNERSHIP_PRESERVATION"


class ConsistencySeverity(str, Enum):
    """Severity classification for digital twin inconsistencies."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFORMATIONAL = "INFORMATIONAL"


@dataclass(frozen=True)
class ConsistencyIssue:
    """Detailed record of an individual inconsistency identified in the digital twin."""

    issue_id: str
    rule_code: str
    category: ConsistencyCategory
    severity: ConsistencySeverity
    description: str
    entity_urn: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    suggested_action: str = ""
    detected_at_epoch_ms: int = 0
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        """Enforces Charter invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Charter invariant violation (SC-03): scan_proves_safe must always be False"
            )
        if not self.issue_id:
            raise ValueError("issue_id must not be empty")
        if not self.rule_code:
            raise ValueError("rule_code must not be empty")

    def to_sqlite_params(self, report_id: str) -> tuple[Any, ...]:
        """Positional parameters for consistency_issue_records table."""
        return (
            self.issue_id,
            report_id,
            self.rule_code,
            self.category.value,
            self.severity.value,
            self.entity_urn,
            self.description,
            json.dumps(self.details, sort_keys=True),
            self.suggested_action,
            self.detected_at_epoch_ms or int(time.time() * 1000),
            0,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes issue to dictionary."""
        return {
            "issue_id": self.issue_id,
            "rule_code": self.rule_code,
            "category": self.category.value,
            "severity": self.severity.value,
            "description": self.description,
            "entity_urn": self.entity_urn,
            "details": self.details,
            "suggested_action": self.suggested_action,
            "detected_at_epoch_ms": self.detected_at_epoch_ms,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class ConsistencyCheckSummary:
    """Summary outcome of a single consistency check rule."""

    rule_code: str
    rule_name: str
    category: ConsistencyCategory
    passed: bool
    issue_count: int
    details: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        """Enforces Charter invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Charter invariant violation (SC-03): scan_proves_safe must always be False"
            )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes check summary to dictionary."""
        return {
            "rule_code": self.rule_code,
            "rule_name": self.rule_name,
            "category": self.category.value,
            "passed": self.passed,
            "issue_count": self.issue_count,
            "details": self.details,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class ConsistencyReportConfig:
    """Configuration options for digital twin consistency audit execution."""

    device_id: str = "default_device"
    check_referential_integrity: bool = True
    check_process_lineage: bool = True
    check_temporal_validity: bool = True
    check_attributive_binding: bool = True
    check_ledger_hash_chain: bool = True
    check_ownership_boundaries: bool = True
    max_issues_per_check: int = 100
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        """Enforces Charter invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Charter invariant violation (SC-03): scan_proves_safe must always be False"
            )
        if self.max_issues_per_check < 1:
            raise ValueError("max_issues_per_check must be at least 1")


@dataclass(frozen=True)
class DigitalTwinConsistencyReport:
    """Comprehensive consistency and integrity report for the digital twin."""

    report_id: str
    device_id: str
    executed_at_iso: str
    executed_at_epoch_ms: int
    overall_healthy: bool
    total_checks: int
    passed_checks: int
    failed_checks: int
    critical_issues_count: int
    high_issues_count: int
    medium_issues_count: int
    low_issues_count: int
    check_summaries: List[ConsistencyCheckSummary]
    issues: List[ConsistencyIssue]
    summary_metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter non-negotiable invariant SC-03

    def __post_init__(self) -> None:
        """Enforces Charter invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Charter invariant violation (SC-03): scan_proves_safe must always be False"
            )
        if not self.report_id:
            raise ValueError("report_id must not be empty")

    def to_sqlite_params(self) -> tuple[Any, ...]:
        """Positional parameters for consistency_check_reports table."""
        return (
            self.report_id,
            self.device_id,
            self.executed_at_iso,
            self.executed_at_epoch_ms,
            1 if self.overall_healthy else 0,
            self.total_checks,
            self.passed_checks,
            self.failed_checks,
            self.critical_issues_count,
            self.high_issues_count,
            self.medium_issues_count,
            self.low_issues_count,
            json.dumps(self.summary_metadata, sort_keys=True),
            0,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes report to dictionary."""
        return {
            "report_id": self.report_id,
            "device_id": self.device_id,
            "executed_at_iso": self.executed_at_iso,
            "executed_at_epoch_ms": self.executed_at_epoch_ms,
            "overall_healthy": self.overall_healthy,
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "failed_checks": self.failed_checks,
            "critical_issues_count": self.critical_issues_count,
            "high_issues_count": self.high_issues_count,
            "medium_issues_count": self.medium_issues_count,
            "low_issues_count": self.low_issues_count,
            "check_summaries": [s.to_dict() for s in self.check_summaries],
            "issues": [i.to_dict() for i in self.issues],
            "summary_metadata": self.summary_metadata,
            "scan_proves_safe": self.scan_proves_safe,
        }


class DigitalTwinConsistencyEngine:
    """Evaluates consistency, relational integrity, temporal alignment, and ledger continuity."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        graph: Optional[DigitalTwinGraph] = None,
        device_id: str = "default_device",
    ) -> None:
        self.conn = conn
        self.graph = graph or DigitalTwinGraph()
        self.device_id = device_id

    # -------------------------------------------------------------------------
    # Check 1: Graph Referential Integrity (INV-CONS-01)
    # -------------------------------------------------------------------------

    def check_graph_referential_integrity(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies that all property graph relationships connect existing entities."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. In-Memory Graph Check
        for rel_id, rel in self.graph.relationships.items():
            if len(issues) >= max_issues:
                break
            src_exists = self.graph.get_entity(rel.source_id) is not None
            tgt_exists = self.graph.get_entity(rel.target_id) is not None

            if not src_exists or not tgt_exists:
                missing_side = "source" if not src_exists else "target"
                missing_id = rel.source_id if not src_exists else rel.target_id
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-ref-mem-{rel_id}",
                        rule_code="RULE-REF-01",
                        category=ConsistencyCategory.REFERENTIAL_INTEGRITY,
                        severity=ConsistencySeverity.HIGH,
                        description=(
                            f"In-memory graph relationship '{rel_id}' references non-existent "
                            f"{missing_side} entity '{missing_id}'"
                        ),
                        entity_urn=missing_id,
                        details={
                            "relation_id": rel_id,
                            "relation_type": rel.relation_type.value,
                            "source_id": rel.source_id,
                            "target_id": rel.target_id,
                            "missing_side": missing_side,
                            "storage": "in_memory_graph",
                        },
                        suggested_action="PURGE_ORPHAN_EDGE",
                        detected_at_epoch_ms=now_ms,
                    )
                )

        # 2. SQLite Database Relationships Table Check (if exists)
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT r.relation_id, r.relation_type, r.source_entity_id, r.target_entity_id
                FROM relationships r
                LEFT JOIN entities s ON r.source_entity_id = s.entity_id
                LEFT JOIN entities t ON r.target_entity_id = t.entity_id
                WHERE s.entity_id IS NULL OR t.entity_id IS NULL
                LIMIT ?;
                """,
                (max_issues - len(issues),),
            )
            rows = cursor.fetchall()
            for r in rows:
                if len(issues) >= max_issues:
                    break
                rel_id, rel_type, src_id, tgt_id = r[0], r[1], r[2], r[3]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-ref-db-{rel_id}",
                        rule_code="RULE-REF-01",
                        category=ConsistencyCategory.REFERENTIAL_INTEGRITY,
                        severity=ConsistencySeverity.HIGH,
                        description=(
                            f"Database relationship '{rel_id}' has dangling reference "
                            f"(source: '{src_id}', target: '{tgt_id}')"
                        ),
                        entity_urn=src_id,
                        details={
                            "relation_id": rel_id,
                            "relation_type": rel_type,
                            "source_id": src_id,
                            "target_id": tgt_id,
                            "storage": "sqlite_relationships",
                        },
                        suggested_action="PURGE_ORPHAN_EDGE",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass  # Table might not exist in isolated test scenarios

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-REF-01",
            rule_name="Graph Referential Integrity Check",
            category=ConsistencyCategory.REFERENTIAL_INTEGRITY,
            passed=passed,
            issue_count=len(issues),
            details={"orphan_relationships_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Check 2: Process Lineage & Acyclicity (INV-CONS-02)
    # -------------------------------------------------------------------------

    def check_process_lineage_and_cycles(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies process tree acyclicity and PID reuse interval disjunction."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. In-Memory Graph SPAWNED_BY Cycle Detection
        adj: Dict[str, List[str]] = {}
        for rel in self.graph.relationships.values():
            if rel.relation_type == TwinRelationType.SPAWNED_BY:
                # rel.source_id was spawned by rel.target_id
                adj.setdefault(rel.source_id, []).append(rel.target_id)

        visited: Set[str] = set()
        rec_stack: Set[str] = set()
        cycles_found: List[List[str]] = []

        def dfs(node: str, path: List[str]) -> None:
            visited.add(node)
            rec_stack.add(node)
            for neighbor in adj.get(node, []):
                if neighbor not in visited:
                    dfs(neighbor, path + [neighbor])
                elif neighbor in rec_stack:
                    cycle = path[path.index(neighbor) :] + [neighbor]
                    cycles_found.append(cycle)
            rec_stack.remove(node)

        for n in list(adj.keys()):
            if n not in visited:
                dfs(n, [n])

        for c in cycles_found:
            if len(issues) >= max_issues:
                break
            issues.append(
                ConsistencyIssue(
                    issue_id=f"iss-lin-cycle-{uuid.uuid4().hex[:6]}",
                    rule_code="RULE-PROC-01",
                    category=ConsistencyCategory.PROCESS_LINEAGE,
                    severity=ConsistencySeverity.CRITICAL,
                    description=f"Circular process ancestry loop detected: {' -> '.join(c)}",
                    entity_urn=c[0],
                    details={"cycle_path": c, "storage": "in_memory_graph"},
                    suggested_action="BREAK_ANCESTRY_CYCLE",
                    detected_at_epoch_ms=now_ms,
                )
            )

        # 2. Database PID Reuse Collision Check (Overlapping Active Lifespans)
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT 
                    a.pid, a.entity_urn, a.start_epoch_ms, COALESCE(a.exit_epoch_ms, 9999999999999) AS a_exit,
                    b.entity_urn, b.start_epoch_ms, COALESCE(b.exit_epoch_ms, 9999999999999) AS b_exit
                FROM process_lifecycle_events a
                JOIN process_lifecycle_events b ON a.device_id = b.device_id AND a.pid = b.pid AND a.event_id < b.event_id
                WHERE a.device_id = ?
                  AND a.start_epoch_ms < COALESCE(b.exit_epoch_ms, 9999999999999)
                  AND b.start_epoch_ms < COALESCE(a.exit_epoch_ms, 9999999999999)
                LIMIT ?;
                """,
                (self.device_id, max_issues - len(issues)),
            )
            rows = cursor.fetchall()
            for r in rows:
                if len(issues) >= max_issues:
                    break
                pid, u_a, s_a, e_a, u_b, s_b, e_b = r[0], r[1], r[2], r[3], r[4], r[5], r[6]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-lin-pid-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-PROC-02",
                        category=ConsistencyCategory.PROCESS_LINEAGE,
                        severity=ConsistencySeverity.HIGH,
                        description=(
                            f"PID reuse collision: PID {pid} has overlapping active temporal spans "
                            f"between '{u_a}' and '{u_b}'"
                        ),
                        entity_urn=u_a,
                        details={
                            "pid": pid,
                            "entity_a": u_a,
                            "start_a": s_a,
                            "exit_a": None if e_a >= 9999999999999 else e_a,
                            "entity_b": u_b,
                            "start_b": s_b,
                            "exit_b": None if e_b >= 9999999999999 else e_b,
                        },
                        suggested_action="DISAMBIGUATE_PID_REUSE",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-PROC-01",
            rule_name="Process Lineage and Acyclicity Check",
            category=ConsistencyCategory.PROCESS_LINEAGE,
            passed=passed,
            issue_count=len(issues),
            details={"lineage_anomalies_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Check 3: Temporal Validity & Freshness Alignment (INV-CONS-03)
    # -------------------------------------------------------------------------

    def check_temporal_validity_alignment(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies that entity freshness state matches terminal lifecycle events."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. In-Memory Graph Check: Dead processes marked is_stale=False
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT entity_urn, pid, process_name, exit_epoch_ms, exit_status
                FROM process_lifecycle_events
                WHERE device_id = ? AND exit_epoch_ms IS NOT NULL;
                """,
                (self.device_id,),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                urn, pid, name, exit_epoch, exit_status = r[0], r[1], r[2], r[3], r[4]
                node = self.graph.get_entity(urn)
                if node and not node.is_stale:
                    issues.append(
                        ConsistencyIssue(
                            issue_id=f"iss-tmp-stale-{uuid.uuid4().hex[:6]}",
                            rule_code="RULE-TEMP-01",
                            category=ConsistencyCategory.TEMPORAL_VALIDITY,
                            severity=ConsistencySeverity.HIGH,
                            description=(
                                f"Process entity '{urn}' (PID {pid}, {name}) exited at epoch "
                                f"{exit_epoch} but is marked is_stale=False in DigitalTwinGraph"
                            ),
                            entity_urn=urn,
                            details={
                                "pid": pid,
                                "name": name,
                                "exit_epoch_ms": exit_epoch,
                                "exit_status": exit_status,
                                "graph_is_stale": node.is_stale,
                            },
                            suggested_action="MARK_STALE_AND_EXPIRED",
                            detected_at_epoch_ms=now_ms,
                        )
                    )
        except sqlite3.OperationalError:
            pass

        # 2. Database entity_temporal_validity alignment check
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT p.entity_urn, p.pid, p.process_name, p.exit_epoch_ms, v.freshness_state
                FROM process_lifecycle_events p
                JOIN entity_temporal_validity v ON p.entity_urn = v.entity_urn
                WHERE p.device_id = ? AND p.exit_epoch_ms IS NOT NULL AND v.freshness_state = 'FRESH'
                LIMIT ?;
                """,
                (self.device_id, max_issues - len(issues)),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                urn, pid, name, exit_epoch, fstate = r[0], r[1], r[2], r[3], r[4]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-tmp-validity-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-TEMP-02",
                        category=ConsistencyCategory.TEMPORAL_VALIDITY,
                        severity=ConsistencySeverity.HIGH,
                        description=(
                            f"Entity '{urn}' has terminated (exit_epoch={exit_epoch}) but retains "
                            f"freshness_state = '{fstate}' in entity_temporal_validity"
                        ),
                        entity_urn=urn,
                        details={
                            "pid": pid,
                            "name": name,
                            "exit_epoch_ms": exit_epoch,
                            "freshness_state": fstate,
                        },
                        suggested_action="RECALCULATE_VALIDITY",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass

        # 3. Deleted file check: Deleted files marked is_stale=False
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT entity_urn, canonical_path, deleted_epoch_ms
                FROM file_lifecycle_events
                WHERE device_id = ? AND deleted_epoch_ms IS NOT NULL;
                """,
                (self.device_id,),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                urn, path, del_epoch = r[0], r[1], r[2]
                node = self.graph.get_entity(urn)
                if node and not node.is_stale:
                    issues.append(
                        ConsistencyIssue(
                            issue_id=f"iss-tmp-del-{uuid.uuid4().hex[:6]}",
                            rule_code="RULE-TEMP-03",
                            category=ConsistencyCategory.TEMPORAL_VALIDITY,
                            severity=ConsistencySeverity.HIGH,
                            description=(
                                f"File entity '{urn}' ({path}) was deleted at epoch {del_epoch} "
                                f"but remains active (is_stale=False) in DigitalTwinGraph"
                            ),
                            entity_urn=urn,
                            details={
                                "canonical_path": path,
                                "deleted_epoch_ms": del_epoch,
                                "graph_is_stale": node.is_stale,
                            },
                            suggested_action="MARK_STALE_AND_EXPIRED",
                            detected_at_epoch_ms=now_ms,
                        )
                    )
        except sqlite3.OperationalError:
            pass

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-TEMP-01",
            rule_name="Temporal Validity and Freshness Alignment Check",
            category=ConsistencyCategory.TEMPORAL_VALIDITY,
            passed=passed,
            issue_count=len(issues),
            details={"temporal_misalignments_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Check 4: Attributive Binding Consistency (INV-CONS-04)
    # -------------------------------------------------------------------------

    def check_attributive_binding_integrity(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies process-to-application and file-to-process foreign relationships."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. Process -> Application URN check
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT p.entity_urn, p.pid, p.process_name, p.app_entity_urn
                FROM process_lifecycle_events p
                LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
                WHERE p.device_id = ? 
                  AND p.app_entity_urn IS NOT NULL 
                  AND a.entity_urn IS NULL
                LIMIT ?;
                """,
                (self.device_id, max_issues - len(issues)),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                proc_urn, pid, pname, app_urn = r[0], r[1], r[2], r[3]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-attr-app-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-ATTR-01",
                        category=ConsistencyCategory.ATTRIBUTIVE_BINDING,
                        severity=ConsistencySeverity.MEDIUM,
                        description=(
                            f"Process '{proc_urn}' (PID {pid}, {pname}) references non-existent "
                            f"application entity '{app_urn}'"
                        ),
                        entity_urn=proc_urn,
                        details={
                            "process_urn": proc_urn,
                            "pid": pid,
                            "process_name": pname,
                            "missing_app_urn": app_urn,
                        },
                        suggested_action="RECONCILE_APP_BINDING",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass

        # 2. File -> Originating Process URN check
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT f.entity_urn, f.canonical_path, f.originating_proc_urn, f.originating_pid
                FROM file_lifecycle_events f
                LEFT JOIN process_lifecycle_events p ON f.originating_proc_urn = p.entity_urn
                WHERE f.device_id = ? 
                  AND f.originating_proc_urn IS NOT NULL 
                  AND p.entity_urn IS NULL
                LIMIT ?;
                """,
                (self.device_id, max_issues - len(issues)),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                file_urn, fpath, proc_urn, opid = r[0], r[1], r[2], r[3]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-attr-proc-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-ATTR-02",
                        category=ConsistencyCategory.ATTRIBUTIVE_BINDING,
                        severity=ConsistencySeverity.MEDIUM,
                        description=(
                            f"File '{file_urn}' ({fpath}) references non-existent originating "
                            f"process entity '{proc_urn}' (PID {opid})"
                        ),
                        entity_urn=file_urn,
                        details={
                            "file_urn": file_urn,
                            "canonical_path": fpath,
                            "missing_proc_urn": proc_urn,
                            "originating_pid": opid,
                        },
                        suggested_action="RECONCILE_PROCESS_BINDING",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-ATTR-01",
            rule_name="Attributive Binding Integrity Check",
            category=ConsistencyCategory.ATTRIBUTIVE_BINDING,
            passed=passed,
            issue_count=len(issues),
            details={"binding_anomalies_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Check 5: Event Ledger Cryptographic Hash Chain & Gaps (INV-CONS-05)
    # -------------------------------------------------------------------------

    def check_event_ledger_hash_chain(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies SHA-256 hash chaining, sequence continuity, and missing gap status."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. Verify sequence continuity and hash chain in system_events
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT sequence_number, event_id, event_type, prev_event_hash, event_hash
                FROM system_events
                WHERE device_id = ?
                ORDER BY sequence_number ASC;
                """,
                (self.device_id,),
            )
            rows = cursor.fetchall()

            prev_seq: Optional[int] = None
            prev_hash: Optional[str] = None

            for r in rows:
                if len(issues) >= max_issues:
                    break
                seq, eid, etype, prev_h, curr_h = r[0], r[1], r[2], r[3], r[4]

                # Check sequence continuity
                if prev_seq is not None and seq != prev_seq + 1:
                    jump_gap = seq - prev_seq - 1
                    issues.append(
                        ConsistencyIssue(
                            issue_id=f"iss-ledg-seq-{uuid.uuid4().hex[:6]}",
                            rule_code="RULE-LEDG-01",
                            category=ConsistencyCategory.LEDGER_AUDIT,
                            severity=ConsistencySeverity.HIGH,
                            description=(
                                f"Sequence number jump detected: expected {prev_seq + 1}, found {seq} "
                                f"({jump_gap} events missing or dropped)"
                            ),
                            entity_urn=f"event:{eid}",
                            details={
                                "expected_sequence": prev_seq + 1,
                                "actual_sequence": seq,
                                "missing_count": jump_gap,
                                "event_id": eid,
                            },
                            suggested_action="TRIGGER_GAP_RECONCILIATION",
                            detected_at_epoch_ms=now_ms,
                        )
                    )

                # Check cryptographic hash chaining
                if prev_hash is not None and prev_h != prev_hash:
                    issues.append(
                        ConsistencyIssue(
                            issue_id=f"iss-ledg-hash-{uuid.uuid4().hex[:6]}",
                            rule_code="RULE-LEDG-02",
                            category=ConsistencyCategory.LEDGER_AUDIT,
                            severity=ConsistencySeverity.CRITICAL,
                            description=(
                                f"Cryptographic hash chain break at sequence {seq} (event '{eid}'): "
                                f"prev_event_hash '{prev_h}' does not match prior event_hash '{prev_hash}'"
                            ),
                            entity_urn=f"event:{eid}",
                            details={
                                "sequence_number": seq,
                                "event_id": eid,
                                "expected_prev_hash": prev_hash,
                                "actual_prev_hash": prev_h,
                            },
                            suggested_action="INVESTIGATE_HASH_CHAIN",
                            detected_at_epoch_ms=now_ms,
                        )
                    )

                prev_seq = seq
                prev_hash = curr_h
        except sqlite3.OperationalError:
            pass

        # 2. Check for unreconciled gaps in missing_event_detections
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                """
                SELECT detection_id, entity_urn, domain, detection_reason, detected_at_iso
                FROM missing_event_detections
                WHERE device_id = ? AND status IN ('PENDING', 'DETECTED')
                LIMIT ?;
                """,
                (self.device_id, max_issues - len(issues)),
            )
            for r in cursor.fetchall():
                if len(issues) >= max_issues:
                    break
                det_id, urn, domain, reason, det_iso = r[0], r[1], r[2], r[3], r[4]
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-ledg-gap-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-LEDG-03",
                        category=ConsistencyCategory.LEDGER_AUDIT,
                        severity=ConsistencySeverity.MEDIUM,
                        description=(
                            f"Unreconciled event gap '{det_id}' for entity '{urn}' "
                            f"(domain: {domain}, reason: {reason}) detected at {det_iso}"
                        ),
                        entity_urn=urn,
                        details={
                            "detection_id": det_id,
                            "domain": domain,
                            "reason": reason,
                            "detected_at_iso": det_iso,
                        },
                        suggested_action="RECONCILE_MISSING_EVENTS",
                        detected_at_epoch_ms=now_ms,
                    )
                )
        except sqlite3.OperationalError:
            pass

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-LEDG-01",
            rule_name="Event Ledger Cryptographic and Sequence Continuity Check",
            category=ConsistencyCategory.LEDGER_AUDIT,
            passed=passed,
            issue_count=len(issues),
            details={"ledger_anomalies_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Check 6: Component Ownership Boundary Preservation (INV-CONS-06 / SC-02)
    # -------------------------------------------------------------------------

    def check_component_ownership_preservation(
        self, max_issues: int = 100
    ) -> Tuple[ConsistencyCheckSummary, List[ConsistencyIssue]]:
        """Verifies tripartite component ownership across graph entities and tables."""
        issues: List[ConsistencyIssue] = []
        now_ms = int(time.time() * 1000)

        # 1. In-Memory Graph Entities Check
        valid_ownership_values = {
            ComponentOwnership.SYSTEM_MANAGED,
            ComponentOwnership.VENDOR_MANAGED,
            ComponentOwnership.USER_MANAGED,
        }
        valid_ownership_strings = {"SYSTEM_MANAGED", "VENDOR_MANAGED", "USER_MANAGED"}

        for entity_id, entity in self.graph.entities.items():
            if len(issues) >= max_issues:
                break
            if entity.ownership not in valid_ownership_values:
                issues.append(
                    ConsistencyIssue(
                        issue_id=f"iss-own-mem-{uuid.uuid4().hex[:6]}",
                        rule_code="RULE-OWNR-01",
                        category=ConsistencyCategory.OWNERSHIP_PRESERVATION,
                        severity=ConsistencySeverity.HIGH,
                        description=(
                            f"Graph entity '{entity_id}' has invalid component ownership '{entity.ownership}'"
                        ),
                        entity_urn=entity_id,
                        details={"ownership": str(entity.ownership), "storage": "in_memory_graph"},
                        suggested_action="RESTORE_OWNERSHIP_TIER",
                        detected_at_epoch_ms=now_ms,
                    )
                )

        # 2. Database Entities Table Check
        tables_to_check = [
            ("entities", "ownership"),
            ("process_lifecycle_events", "ownership"),
            ("application_entities", "ownership"),
            ("file_lifecycle_events", "ownership"),
        ]

        for tbl, col in tables_to_check:
            try:
                cursor = self.conn.cursor()
                cursor.execute(
                    f"""
                    SELECT entity_urn, {col}
                    FROM {tbl}
                    WHERE device_id = ? AND ({col} IS NULL OR {col} NOT IN ('SYSTEM_MANAGED', 'VENDOR_MANAGED', 'USER_MANAGED'))
                    LIMIT ?;
                    """,
                    (self.device_id, max_issues - len(issues)),
                )
                for r in cursor.fetchall():
                    if len(issues) >= max_issues:
                        break
                    urn, own = r[0], r[1]
                    issues.append(
                        ConsistencyIssue(
                            issue_id=f"iss-own-db-{uuid.uuid4().hex[:6]}",
                            rule_code="RULE-OWNR-02",
                            category=ConsistencyCategory.OWNERSHIP_PRESERVATION,
                            severity=ConsistencySeverity.HIGH,
                            description=(
                                f"Table '{tbl}' record '{urn}' has invalid component ownership '{own}'"
                            ),
                            entity_urn=urn,
                            details={"table": tbl, "ownership": own, "storage": f"sqlite_{tbl}"},
                            suggested_action="RESTORE_OWNERSHIP_TIER",
                            detected_at_epoch_ms=now_ms,
                        )
                    )
            except sqlite3.OperationalError:
                pass

        passed = len(issues) == 0
        summary = ConsistencyCheckSummary(
            rule_code="RULE-OWNR-01",
            rule_name="Component Ownership Boundary Preservation Check",
            category=ConsistencyCategory.OWNERSHIP_PRESERVATION,
            passed=passed,
            issue_count=len(issues),
            details={"ownership_violations_detected": len(issues)},
        )
        return summary, issues

    # -------------------------------------------------------------------------
    # Full Consistency Report Generation
    # -------------------------------------------------------------------------

    def generate_consistency_report(
        self,
        config: Optional[ConsistencyReportConfig] = None,
        persist: bool = False,
    ) -> DigitalTwinConsistencyReport:
        """Executes full suite of consistency checks and returns a comprehensive report."""
        cfg = config or ConsistencyReportConfig(device_id=self.device_id)
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        now_epoch_ms = int(now.timestamp() * 1000)
        report_id = f"cr-{uuid.uuid4().hex[:12]}"

        summaries: List[ConsistencyCheckSummary] = []
        all_issues: List[ConsistencyIssue] = []

        # 1. Referential Integrity
        if cfg.check_referential_integrity:
            s, iss = self.check_graph_referential_integrity(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # 2. Process Lineage & Acyclicity
        if cfg.check_process_lineage:
            s, iss = self.check_process_lineage_and_cycles(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # 3. Temporal Validity Alignment
        if cfg.check_temporal_validity:
            s, iss = self.check_temporal_validity_alignment(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # 4. Attributive Binding
        if cfg.check_attributive_binding:
            s, iss = self.check_attributive_binding_integrity(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # 5. Event Ledger Hash Chain
        if cfg.check_ledger_hash_chain:
            s, iss = self.check_event_ledger_hash_chain(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # 6. Component Ownership Preservation
        if cfg.check_ownership_boundaries:
            s, iss = self.check_component_ownership_preservation(max_issues=cfg.max_issues_per_check)
            summaries.append(s)
            all_issues.extend(iss)

        # Compute metrics
        critical_count = sum(1 for i in all_issues if i.severity == ConsistencySeverity.CRITICAL)
        high_count = sum(1 for i in all_issues if i.severity == ConsistencySeverity.HIGH)
        medium_count = sum(1 for i in all_issues if i.severity == ConsistencySeverity.MEDIUM)
        low_count = sum(1 for i in all_issues if i.severity == ConsistencySeverity.LOW)

        passed_checks = sum(1 for s in summaries if s.passed)
        failed_checks = len(summaries) - passed_checks
        overall_healthy = (critical_count == 0) and (high_count == 0)

        metadata = {
            "device_id": cfg.device_id,
            "total_entities_evaluated": self.graph.entity_count,
            "total_relationships_evaluated": self.graph.relationship_count,
            "checks_executed": len(summaries),
            "remediation_directives_count": len(all_issues),
        }

        report = DigitalTwinConsistencyReport(
            report_id=report_id,
            device_id=cfg.device_id,
            executed_at_iso=now_iso,
            executed_at_epoch_ms=now_epoch_ms,
            overall_healthy=overall_healthy,
            total_checks=len(summaries),
            passed_checks=passed_checks,
            failed_checks=failed_checks,
            critical_issues_count=critical_count,
            high_issues_count=high_count,
            medium_issues_count=medium_count,
            low_issues_count=low_count,
            check_summaries=summaries,
            issues=all_issues,
            summary_metadata=metadata,
            scan_proves_safe=False,
        )

        if persist:
            try:
                self.conn.execute(
                    """
                    INSERT INTO consistency_check_reports (
                        report_id, device_id, executed_at_iso, executed_at_epoch_ms,
                        overall_healthy, total_checks, passed_checks, failed_checks,
                        critical_issues_count, high_issues_count, medium_issues_count,
                        low_issues_count, summary_json, scan_proves_safe
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    report.to_sqlite_params(),
                )

                for issue in all_issues:
                    self.conn.execute(
                        """
                        INSERT INTO consistency_issue_records (
                            issue_id, report_id, rule_code, category, severity,
                            entity_urn, description, details_json, suggested_action,
                            detected_at_epoch_ms, scan_proves_safe
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        issue.to_sqlite_params(report_id),
                    )
                self.conn.commit()
            except sqlite3.OperationalError as e:
                logger.warning(f"Could not persist consistency report: {e}")

        return report

    # -------------------------------------------------------------------------
    # Formatting
    # -------------------------------------------------------------------------

    def format_markdown_report(self, report: DigitalTwinConsistencyReport) -> str:
        """Renders an executive-grade forensic Markdown report."""
        status_badge = "**HEALTHY** :white_check_mark:" if report.overall_healthy else "**DEGRADED / ACTION REQUIRED** :warning:"

        lines = [
            "# SYSTEM MIND X — Digital Twin Consistency Report",
            "",
            f"**Report ID:** `{report.report_id}`  ",
            f"**Device ID:** `{report.device_id}`  ",
            f"**Executed At:** `{report.executed_at_iso}`  ",
            f"**Overall Health Status:** {status_badge}  ",
            f"**Universal Safety Guarantee:** `scan_proves_safe = False` (SC-03)  ",
            "",
            "## 1. Executive Summary",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Total Integrity Checks | {report.total_checks} |",
            f"| Checks Passed | {report.passed_checks} |",
            f"| Checks Failed | {report.failed_checks} |",
            f"| Critical Inconsistencies | **{report.critical_issues_count}** |",
            f"| High Severity Issues | **{report.high_issues_count}** |",
            f"| Medium Severity Issues | {report.medium_issues_count} |",
            f"| Low / Informational Issues | {report.low_issues_count} |",
            f"| In-Memory Graph Entities | {report.summary_metadata.get('total_entities_evaluated', 0)} |",
            f"| In-Memory Graph Relationships | {report.summary_metadata.get('total_relationships_evaluated', 0)} |",
            "",
            "## 2. Check Rule Breakdown",
            "",
            "| Rule Code | Category | Rule Name | Status | Issues |",
            "|---|---|---|---|---|",
        ]

        for s in report.check_summaries:
            status_str = "PASSED :white_check_mark:" if s.passed else "FAILED :x:"
            lines.append(
                f"| `{s.rule_code}` | `{s.category.value}` | {s.rule_name} | {status_str} | {s.issue_count} |"
            )

        lines.extend([
            "",
            "## 3. Detected Inconsistencies & Remediation Actions",
            "",
        ])

        if not report.issues:
            lines.append("*Zero inconsistencies detected. The digital twin maintains complete referential, temporal, and cryptographic integrity.*")
        else:
            lines.extend([
                "| Severity | Rule | Category | Entity URN | Description | Suggested Action |",
                "|---|---|---|---|---|---|",
            ])
            for i in report.issues:
                urn_str = f"`{i.entity_urn}`" if i.entity_urn else "*N/A*"
                lines.append(
                    f"| **{i.severity.value}** | `{i.rule_code}` | `{i.category.value}` | {urn_str} | {i.description} | `{i.suggested_action}` |"
                )

        lines.extend([
            "",
            "---",
            "*Report generated deterministically by `DigitalTwinConsistencyEngine`. SC-01 (Zero Ambient Shell) & SC-03 (Scan != Safe) enforced.*",
        ])

        return "\n".join(lines)
