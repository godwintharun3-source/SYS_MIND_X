"""Query engine and relational models for Application-to-Process bindings and hierarchies in the Digital Twin.

Enforces:
- INV-APP-PROC-01: Deterministic bundle path binding
- INV-APP-PROC-02: Component ownership preservation (SC-02)
- INV-APP-PROC-03: Universal 'Scan != Safe' Invariant (SC-03)
- INV-APP-PROC-04: Hierarchical process tree integrity
- INV-APP-PROC-05: Point-in-time historical reconstruction
- INV-APP-PROC-06: Unassociated / standalone process categorization
- INV-APP-PROC-07: Epistemic confidence & freshness integration
- INV-APP-PROC-08: Zero ambient shell authority (SC-01)
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Union

from system_mind.core.types import ComponentOwnership

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ApplicationProcessBinding:
    """Strongly typed representation of an application-to-process relational binding."""

    process_event_id: str
    device_id: str
    process_urn: str
    pid: int
    ppid: int
    process_name: str
    binary_path: str
    command_line: str = ""
    user_name: str = ""
    uid: int = 0
    start_epoch_ms: int = 0
    exit_epoch_ms: Optional[int] = None
    runtime_ms: int = 0
    is_active: bool = True
    process_ownership: str = "USER_MANAGED"
    detection_source: str = "process_lifecycle"
    app_entity_urn: Optional[str] = None
    bundle_id: str = "UNASSOCIATED"
    app_name: str = ""
    app_version: str = "UNKNOWN"
    app_install_path: str = ""
    app_ownership: str = "USER_MANAGED"
    freshness_state: str = "FRESH"
    staleness_score: float = 0.0
    confidence_score: float = 0.90
    confidence_tier: str = "SUBSYSTEM_VERIFIED"
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 violation: scan_proves_safe must always be False")
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"Confidence score {self.confidence_score} must be within [0.0, 1.0]")
        if not (0.0 <= self.staleness_score <= 1.0):
            raise ValueError(f"Staleness score {self.staleness_score} must be within [0.0, 1.0]")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "process_event_id": self.process_event_id,
            "device_id": self.device_id,
            "process_urn": self.process_urn,
            "pid": self.pid,
            "ppid": self.ppid,
            "process_name": self.process_name,
            "binary_path": self.binary_path,
            "command_line": self.command_line,
            "user_name": self.user_name,
            "uid": self.uid,
            "start_epoch_ms": self.start_epoch_ms,
            "exit_epoch_ms": self.exit_epoch_ms,
            "runtime_ms": self.runtime_ms,
            "is_active": self.is_active,
            "process_ownership": self.process_ownership,
            "detection_source": self.detection_source,
            "app_entity_urn": self.app_entity_urn,
            "bundle_id": self.bundle_id,
            "app_name": self.app_name,
            "app_version": self.app_version,
            "app_install_path": self.app_install_path,
            "app_ownership": self.app_ownership,
            "freshness_state": self.freshness_state,
            "staleness_score": self.staleness_score,
            "confidence_score": self.confidence_score,
            "confidence_tier": self.confidence_tier,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass
class ProcessTreeNode:
    """Node in a hierarchical application process tree."""

    process_urn: str
    pid: int
    ppid: int
    process_name: str
    binary_path: str
    start_epoch_ms: int
    is_active: bool
    confidence_score: float
    children: List[ProcessTreeNode] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "process_urn": self.process_urn,
            "pid": self.pid,
            "ppid": self.ppid,
            "process_name": self.process_name,
            "binary_path": self.binary_path,
            "start_epoch_ms": self.start_epoch_ms,
            "is_active": self.is_active,
            "confidence_score": self.confidence_score,
            "children": [c.to_dict() for c in self.children],
        }


@dataclass(frozen=True)
class ApplicationProcessTree:
    """Hierarchical process tree rooted at an application entity."""

    app_entity_urn: str
    bundle_id: str
    app_name: str
    app_version: str
    install_path: str
    ownership: str
    root_processes: List[ProcessTreeNode] = field(default_factory=list)
    total_processes: int = 0
    active_processes: int = 0
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 violation: scan_proves_safe must always be False")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_entity_urn": self.app_entity_urn,
            "bundle_id": self.bundle_id,
            "app_name": self.app_name,
            "app_version": self.app_version,
            "install_path": self.install_path,
            "ownership": self.ownership,
            "root_processes": [r.to_dict() for r in self.root_processes],
            "total_processes": self.total_processes,
            "active_processes": self.active_processes,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class ApplicationResourceSummary:
    """Aggregated process runtime and resource statistics per application."""

    app_entity_urn: str
    bundle_id: str
    app_name: str
    ownership: str
    total_processes: int
    active_processes: int
    exited_processes: int
    cumulative_runtime_ms: int
    earliest_start_epoch_ms: int
    latest_activity_epoch_ms: int
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 violation: scan_proves_safe must always be False")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_entity_urn": self.app_entity_urn,
            "bundle_id": self.bundle_id,
            "app_name": self.app_name,
            "ownership": self.ownership,
            "total_processes": self.total_processes,
            "active_processes": self.active_processes,
            "exited_processes": self.exited_processes,
            "cumulative_runtime_ms": self.cumulative_runtime_ms,
            "earliest_start_epoch_ms": self.earliest_start_epoch_ms,
            "latest_activity_epoch_ms": self.latest_activity_epoch_ms,
            "scan_proves_safe": self.scan_proves_safe,
        }


class AppProcessQueryEngine:
    """Relational query engine for querying application-to-process relationships."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def resolve_app_for_binary_path(binary_path: str) -> Optional[str]:
        """Resolves application bundle canonical URN if binary path resides inside a .app package."""
        if not binary_path:
            return None
        norm = os.path.normpath(binary_path)
        m = re.search(r"(/[^/]+\.app)(?:/|$)", norm)
        if m:
            app_bundle_path = m.group(1)
            bundle_name = os.path.basename(app_bundle_path)
            slug = bundle_name.replace(".app", "").lower().replace(" ", "-")
            return f"urn:systemmind:app:{slug}"
        return None

    def query_processes_for_application(
        self,
        app_urn: str,
        device_id: Optional[str] = None,
        include_exited: bool = False,
    ) -> List[ApplicationProcessBinding]:
        """Retrieves all process bindings associated with a specific application."""
        view_name = "v_all_application_process_bindings" if include_exited else "v_active_application_processes"
        query = f"SELECT * FROM {view_name} WHERE app_entity_urn = ?"
        params: List[Any] = [app_urn]

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY start_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

        col_names = [d[0] for d in cursor.description]
        results: List[ApplicationProcessBinding] = []
        for r in rows:
            row_dict = dict(zip(col_names, r))
            results.append(self._row_to_binding(row_dict))
        return results

    def query_application_for_process(
        self,
        proc_urn_or_pid: Union[str, int],
        device_id: Optional[str] = None,
    ) -> Optional[ApplicationProcessBinding]:
        """Resolves the owning application binding for a process by PID or URN."""
        cursor = self.conn.cursor()
        if isinstance(proc_urn_or_pid, int):
            query = "SELECT * FROM v_all_application_process_bindings WHERE pid = ?"
            params: List[Any] = [proc_urn_or_pid]
        else:
            query = "SELECT * FROM v_all_application_process_bindings WHERE process_urn = ?"
            params = [proc_urn_or_pid]

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY start_epoch_ms DESC LIMIT 1"
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        if not row:
            return None

        col_names = [d[0] for d in cursor.description]
        return self._row_to_binding(dict(zip(col_names, row)))

    def query_unassociated_processes(
        self,
        device_id: Optional[str] = None,
        only_active: bool = True,
    ) -> List[ApplicationProcessBinding]:
        """Identifies standalone or unassociated processes not originating from any application bundle."""
        view_name = "v_active_application_processes" if only_active else "v_all_application_process_bindings"
        query = f"SELECT * FROM {view_name} WHERE (app_entity_urn IS NULL OR app_entity_urn = '')"
        params: List[Any] = []

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY start_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

        col_names = [d[0] for d in cursor.description]
        return [self._row_to_binding(dict(zip(col_names, r))) for r in rows]

    def query_app_process_state_at(
        self,
        target_epoch_ms: int,
        device_id: Optional[str] = None,
    ) -> List[ApplicationProcessBinding]:
        """Point-in-time historical reconstruction of application-process bindings at target_epoch_ms."""
        query = """
            SELECT 
                p.event_id AS process_event_id,
                p.device_id,
                p.entity_urn AS process_urn,
                p.pid,
                p.ppid,
                p.process_name,
                p.binary_path,
                p.command_line,
                p.user_name,
                p.uid,
                p.start_epoch_ms,
                p.exit_epoch_ms,
                COALESCE(p.runtime_ms, 0) AS runtime_ms,
                p.exit_status,
                p.ownership AS process_ownership,
                p.detection_source,
                p.app_entity_urn,
                COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
                COALESCE(a.app_name, p.process_name) AS app_name,
                COALESCE(a.version, 'UNKNOWN') AS app_version,
                COALESCE(a.install_path, '') AS app_install_path,
                COALESCE(a.ownership, p.ownership) AS app_ownership,
                COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
                COALESCE(v.staleness_score, 0.0) AS staleness_score,
                COALESCE(q.final_confidence_score, 0.90) AS confidence_score,
                COALESCE(q.confidence_tier, 'SUBSYSTEM_VERIFIED') AS confidence_tier,
                p.scan_proves_safe
            FROM process_lifecycle_events p
            LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
            LEFT JOIN entity_temporal_validity v ON p.entity_urn = v.entity_urn
            LEFT JOIN observation_quality_scores q ON p.entity_urn = q.entity_urn
            WHERE p.start_epoch_ms <= ?
              AND (p.exit_epoch_ms IS NULL OR p.exit_epoch_ms > ?)
        """
        params: List[Any] = [target_epoch_ms, target_epoch_ms]
        if device_id:
            query += " AND p.device_id = ?"
            params.append(device_id)

        query += " ORDER BY p.start_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        results: List[ApplicationProcessBinding] = []
        for r in rows:
            d = dict(zip(col_names, r))
            d["is_active"] = (d.get("exit_epoch_ms") is None or d["exit_epoch_ms"] > target_epoch_ms)
            results.append(self._row_to_binding(d))
        return results

    def query_all_application_process_trees(
        self,
        device_id: Optional[str] = None,
        only_active: bool = True,
    ) -> List[ApplicationProcessTree]:
        """Constructs hierarchical multi-process trees rooted at application entities."""
        view_name = "v_active_application_processes" if only_active else "v_all_application_process_bindings"
        query = f"SELECT * FROM {view_name} WHERE app_entity_urn IS NOT NULL AND app_entity_urn != ''"
        params: List[Any] = []
        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY start_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        bindings = [self._row_to_binding(dict(zip(col_names, r))) for r in rows]

        # Group bindings by app_entity_urn
        app_groups: Dict[str, List[ApplicationProcessBinding]] = {}
        for b in bindings:
            if b.app_entity_urn:
                app_groups.setdefault(b.app_entity_urn, []).append(b)

        trees: List[ApplicationProcessTree] = []
        for app_urn, app_bindings in app_groups.items():
            first = app_bindings[0]
            root_nodes = self._build_process_forest(app_bindings)
            total_count = len(app_bindings)
            active_count = sum(1 for b in app_bindings if b.is_active)

            trees.append(
                ApplicationProcessTree(
                    app_entity_urn=app_urn,
                    bundle_id=first.bundle_id,
                    app_name=first.app_name,
                    app_version=first.app_version,
                    install_path=first.app_install_path,
                    ownership=first.app_ownership,
                    root_processes=root_nodes,
                    total_processes=total_count,
                    active_processes=active_count,
                    scan_proves_safe=False,
                )
            )

        return trees

    def query_application_resource_aggregation(
        self,
        device_id: Optional[str] = None,
    ) -> List[ApplicationResourceSummary]:
        """Aggregates process counts and runtime per application."""
        query = """
            SELECT 
                p.app_entity_urn,
                COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
                COALESCE(a.app_name, 'UNASSOCIATED') AS app_name,
                COALESCE(a.ownership, 'USER_MANAGED') AS ownership,
                COUNT(p.event_id) AS total_processes,
                SUM(CASE WHEN p.exit_epoch_ms IS NULL THEN 1 ELSE 0 END) AS active_processes,
                SUM(CASE WHEN p.exit_epoch_ms IS NOT NULL THEN 1 ELSE 0 END) AS exited_processes,
                SUM(COALESCE(p.runtime_ms, 0)) AS cumulative_runtime_ms,
                MIN(p.start_epoch_ms) AS earliest_start_epoch_ms,
                MAX(COALESCE(p.exit_epoch_ms, p.start_epoch_ms)) AS latest_activity_epoch_ms
            FROM process_lifecycle_events p
            LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
            WHERE p.app_entity_urn IS NOT NULL AND p.app_entity_urn != ''
        """
        params: List[Any] = []
        if device_id:
            query += " AND p.device_id = ?"
            params.append(device_id)

        query += " GROUP BY p.app_entity_urn, a.bundle_id, a.app_name, a.ownership ORDER BY active_processes DESC, total_processes DESC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

        summaries: List[ApplicationResourceSummary] = []
        for r in rows:
            summaries.append(
                ApplicationResourceSummary(
                    app_entity_urn=r[0],
                    bundle_id=r[1],
                    app_name=r[2],
                    ownership=r[3],
                    total_processes=r[4],
                    active_processes=r[5],
                    exited_processes=r[6],
                    cumulative_runtime_ms=r[7] or 0,
                    earliest_start_epoch_ms=r[8] or 0,
                    latest_activity_epoch_ms=r[9] or 0,
                    scan_proves_safe=False,
                )
            )
        return summaries

    def sync_from_graph(self, graph: Any) -> int:
        """Synchronizes application-to-process bindings from an in-memory DigitalTwinGraph."""
        synced_count = 0
        raw_edges = getattr(graph, "relationships", getattr(graph, "edges", []))
        if isinstance(raw_edges, dict):
            edges = list(raw_edges.values())
        else:
            edges = list(raw_edges)

        entities = getattr(graph, "entities", getattr(graph, "nodes", {}))

        cursor = self.conn.cursor()

        for edge in edges:
            rel_type = getattr(edge, "relation_type", "")
            if hasattr(rel_type, "value"):
                rel_type = rel_type.value
            if rel_type in ("OWNS", "TwinRelationType.OWNS"):
                source_id = getattr(edge, "source_id", "")
                target_id = getattr(edge, "target_id", "")

                source_entity = entities.get(source_id)
                target_entity = entities.get(target_id)

                is_source_app = False
                if source_entity:
                    e_type = getattr(source_entity, "entity_type", "")
                    if hasattr(e_type, "value"):
                        e_type = e_type.value
                    if e_type in ("APPLICATION", "TwinEntityType.APPLICATION"):
                        is_source_app = True
                elif "urn:systemmind:app:" in source_id:
                    is_source_app = True

                is_target_proc = False
                if target_entity:
                    t_type = getattr(target_entity, "entity_type", "")
                    if hasattr(t_type, "value"):
                        t_type = t_type.value
                    if t_type in ("PROCESS", "TwinEntityType.PROCESS"):
                        is_target_proc = True
                elif "urn:systemmind:proc:" in target_id:
                    is_target_proc = True

                if is_source_app and is_target_proc:
                    # Update process_lifecycle_events app_entity_urn if unlinked
                    cursor.execute(
                        """
                        UPDATE process_lifecycle_events 
                        SET app_entity_urn = ? 
                        WHERE entity_urn = ? AND (app_entity_urn IS NULL OR app_entity_urn = '')
                        """,
                        (source_id, target_id),
                    )
                    synced_count += cursor.rowcount

        self.conn.commit()
        return synced_count

    def _build_process_forest(
        self, bindings: List[ApplicationProcessBinding]
    ) -> List[ProcessTreeNode]:
        """Constructs a tree or forest of processes based on PID and PPID relationships."""
        nodes_by_pid: Dict[int, ProcessTreeNode] = {}
        for b in bindings:
            nodes_by_pid[b.pid] = ProcessTreeNode(
                process_urn=b.process_urn,
                pid=b.pid,
                ppid=b.ppid,
                process_name=b.process_name,
                binary_path=b.binary_path,
                start_epoch_ms=b.start_epoch_ms,
                is_active=b.is_active,
                confidence_score=b.confidence_score,
                children=[],
            )

        root_nodes: List[ProcessTreeNode] = []

        for pid, node in nodes_by_pid.items():
            parent = nodes_by_pid.get(node.ppid)
            # Cycle detection: check if node is in ancestor chain of parent
            is_ancestor = False
            curr = parent
            seen: Set[int] = set()
            while curr and curr.pid not in seen:
                if curr.pid == pid:
                    is_ancestor = True
                    break
                seen.add(curr.pid)
                curr = nodes_by_pid.get(curr.ppid)

            if parent and parent.pid != pid and not is_ancestor:
                parent.children.append(node)
            else:
                root_nodes.append(node)

        return root_nodes

    def _row_to_binding(self, d: Dict[str, Any]) -> ApplicationProcessBinding:
        """Constructs an ApplicationProcessBinding instance from a relational row dictionary."""
        exit_epoch = d.get("exit_epoch_ms")
        is_active = (exit_epoch is None) if "is_active" not in d else bool(d["is_active"])

        return ApplicationProcessBinding(
            process_event_id=str(d.get("process_event_id") or ""),
            device_id=str(d.get("device_id") or ""),
            process_urn=str(d.get("process_urn") or ""),
            pid=int(d.get("pid") or 0),
            ppid=int(d.get("ppid") or 0),
            process_name=str(d.get("process_name") or ""),
            binary_path=str(d.get("binary_path") or ""),
            command_line=str(d.get("command_line") or ""),
            user_name=str(d.get("user_name") or ""),
            uid=int(d.get("uid") or 0),
            start_epoch_ms=int(d.get("start_epoch_ms") or 0),
            exit_epoch_ms=int(exit_epoch) if exit_epoch is not None else None,
            runtime_ms=int(d.get("runtime_ms") or 0),
            is_active=is_active,
            process_ownership=str(d.get("process_ownership") or "USER_MANAGED"),
            detection_source=str(d.get("detection_source") or "process_lifecycle"),
            app_entity_urn=d.get("app_entity_urn"),
            bundle_id=str(d.get("bundle_id") or "UNASSOCIATED"),
            app_name=str(d.get("app_name") or d.get("process_name") or ""),
            app_version=str(d.get("app_version") or "UNKNOWN"),
            app_install_path=str(d.get("app_install_path") or ""),
            app_ownership=str(d.get("app_ownership") or d.get("process_ownership") or "USER_MANAGED"),
            freshness_state=str(d.get("freshness_state") or "FRESH"),
            staleness_score=float(d.get("staleness_score") or 0.0),
            confidence_score=float(d.get("confidence_score") if d.get("confidence_score") is not None else 0.90),
            confidence_tier=str(d.get("confidence_tier") or "SUBSYSTEM_VERIFIED"),
            scan_proves_safe=False,
        )
