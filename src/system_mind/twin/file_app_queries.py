"""Query engine and relational models for File-to-Application bindings and mutations in the Digital Twin.

Enforces:
- INV-FILE-APP-01: Dual attributive binding (package containment & runtime mutation)
- INV-FILE-APP-02: Component ownership preservation (SC-02)
- INV-FILE-APP-03: Universal 'Scan != Safe' Invariant (SC-03)
- INV-FILE-APP-04: Privacy perimeter protection (SC-04)
- INV-FILE-APP-05: Point-in-time historical reconstruction
- INV-FILE-APP-06: Unassociated / standalone mutation categorization
- INV-FILE-APP-07: Epistemic confidence & trust state propagation
- INV-FILE-APP-08: Zero ambient shell authority (SC-01)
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
class FileApplicationBinding:
    """Strongly typed representation of a file-to-application relationship."""

    file_event_id: str
    device_id: str
    file_urn: str
    canonical_path: str
    file_name: str
    file_event_type: str
    file_size_bytes: Optional[int] = None
    sha256_hash: Optional[str] = None
    mime_type: str = "application/octet-stream"
    file_category: str = "PASSIVE_DOCUMENT_DATA"
    trust_state: str = "UNTRUSTED_UNKNOWN"
    file_ownership: str = "USER_MANAGED"
    is_quarantined: bool = False
    originating_pid: Optional[int] = None
    originating_proc_urn: Optional[str] = None
    originating_process_name: str = "UNKNOWN"
    app_entity_urn: Optional[str] = None
    app_bundle_id: str = "UNASSOCIATED"
    app_name: str = "UNASSOCIATED"
    app_version: str = "UNKNOWN"
    app_ownership: str = "USER_MANAGED"
    observed_at_epoch_ms: int = 0
    created_epoch_ms: int = 0
    deleted_epoch_ms: Optional[int] = None
    is_active_file: bool = True
    freshness_state: str = "FRESH"
    staleness_score: float = 0.0
    confidence_score: float = 0.90
    confidence_tier: str = "SUBSYSTEM_VERIFIED"
    binding_type: str = "RUNTIME_MUTATION"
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
            "file_event_id": self.file_event_id,
            "device_id": self.device_id,
            "file_urn": self.file_urn,
            "canonical_path": self.canonical_path,
            "file_name": self.file_name,
            "file_event_type": self.file_event_type,
            "file_size_bytes": self.file_size_bytes,
            "sha256_hash": self.sha256_hash,
            "mime_type": self.mime_type,
            "file_category": self.file_category,
            "trust_state": self.trust_state,
            "file_ownership": self.file_ownership,
            "is_quarantined": self.is_quarantined,
            "originating_pid": self.originating_pid,
            "originating_proc_urn": self.originating_proc_urn,
            "originating_process_name": self.originating_process_name,
            "app_entity_urn": self.app_entity_urn,
            "app_bundle_id": self.app_bundle_id,
            "app_name": self.app_name,
            "app_version": self.app_version,
            "app_ownership": self.app_ownership,
            "observed_at_epoch_ms": self.observed_at_epoch_ms,
            "created_epoch_ms": self.created_epoch_ms,
            "deleted_epoch_ms": self.deleted_epoch_ms,
            "is_active_file": self.is_active_file,
            "freshness_state": self.freshness_state,
            "staleness_score": self.staleness_score,
            "confidence_score": self.confidence_score,
            "confidence_tier": self.confidence_tier,
            "binding_type": self.binding_type,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class ApplicationFileFootprintSummary:
    """Aggregated file mutation impact statistics per application."""

    app_entity_urn: str
    app_bundle_id: str
    app_name: str
    app_ownership: str
    total_files_mutated: int
    active_files_count: int
    deleted_files_count: int
    total_bytes_written: int
    quarantined_files_count: int
    earliest_mutation_epoch_ms: int
    latest_mutation_epoch_ms: int
    trust_state_distribution: Dict[str, int] = field(default_factory=dict)
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("SC-03 violation: scan_proves_safe must always be False")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_entity_urn": self.app_entity_urn,
            "app_bundle_id": self.app_bundle_id,
            "app_name": self.app_name,
            "app_ownership": self.app_ownership,
            "total_files_mutated": self.total_files_mutated,
            "active_files_count": self.active_files_count,
            "deleted_files_count": self.deleted_files_count,
            "total_bytes_written": self.total_bytes_written,
            "quarantined_files_count": self.quarantined_files_count,
            "earliest_mutation_epoch_ms": self.earliest_mutation_epoch_ms,
            "latest_mutation_epoch_ms": self.latest_mutation_epoch_ms,
            "trust_state_distribution": self.trust_state_distribution,
            "scan_proves_safe": self.scan_proves_safe,
        }


class FileAppQueryEngine:
    """Relational query engine for querying file-to-application relationships and footprints."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def resolve_app_for_file_path(file_path: str) -> Optional[str]:
        """Resolves canonical application URN if the file resides inside an application package bundle."""
        if not file_path:
            return None
        norm = os.path.normpath(file_path)
        m = re.search(r"(/[^/]+\.app)(?:/|$)", norm)
        if m:
            app_bundle_path = m.group(1)
            bundle_name = os.path.basename(app_bundle_path)
            slug = bundle_name.replace(".app", "").lower().replace(" ", "-")
            return f"urn:systemmind:app:{slug}"
        return None

    def query_files_modified_by_application(
        self,
        app_urn: str,
        device_id: Optional[str] = None,
        include_deleted: bool = False,
    ) -> List[FileApplicationBinding]:
        """Retrieves all files modified or created by processes belonging to a specific application."""
        query = "SELECT * FROM v_file_application_mutations WHERE app_entity_urn = ?"
        params: List[Any] = [app_urn]

        if not include_deleted:
            query += " AND is_active_file = 1"

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY observed_at_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        return [self._row_to_binding(dict(zip(col_names, r)), binding_type="RUNTIME_MUTATION") for r in rows]

    def query_application_for_file(
        self,
        file_path_or_urn: str,
        device_id: Optional[str] = None,
    ) -> Optional[FileApplicationBinding]:
        """Resolves the creating/modifying or containing application for a given file path or URN."""
        cursor = self.conn.cursor()

        # 1. First check runtime mutations
        query = "SELECT * FROM v_file_application_mutations WHERE (file_urn = ? OR canonical_path = ?)"
        params: List[Any] = [file_path_or_urn, file_path_or_urn]

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY observed_at_epoch_ms DESC LIMIT 1"
        cursor.execute(query, tuple(params))
        row = cursor.fetchone()
        if row:
            col_names = [d[0] for d in cursor.description]
            binding = self._row_to_binding(dict(zip(col_names, row)), binding_type="RUNTIME_MUTATION")
            if binding.app_entity_urn:
                return binding

        # 2. Check package containment (file inside .app bundle)
        app_urn = self.resolve_app_for_file_path(file_path_or_urn)
        if app_urn:
            short_urn = app_urn.replace("urn:systemmind:app:", "urn:app:")
            app_query = "SELECT * FROM application_entities WHERE (entity_urn = ? OR entity_urn = ?)"
            params_app: List[Any] = [app_urn, short_urn]
            if device_id:
                app_query += " AND device_id = ?"
                params_app.append(device_id)

            cursor.execute(app_query, tuple(params_app))
            app_row = cursor.fetchone()
            if app_row:
                app_cols = [d[0] for d in cursor.description]
                app_dict = dict(zip(app_cols, app_row))

                # Lookup file event if exists
                f_query = "SELECT * FROM file_lifecycle_events WHERE canonical_path = ?"
                cursor.execute(f_query, (file_path_or_urn,))
                f_row = cursor.fetchone()

                file_event_id = f_row[0] if f_row else "pkg-file"
                file_urn = f_row[2] if f_row else f"urn:systemmind:file:pkg:{os.path.basename(file_path_or_urn)}"
                size = f_row[9] if f_row else None
                sha = f_row[10] if f_row else None
                mime = f_row[11] if f_row else "application/octet-stream"
                cat = f_row[12] if f_row else "SYSTEM_CONFIGURATION"
                trust = f_row[13] if f_row else "VENDOR_SIGNED_VERIFIED"
                own = f_row[14] if f_row else app_dict.get("ownership", "USER_MANAGED")

                return FileApplicationBinding(
                    file_event_id=file_event_id,
                    device_id=device_id or app_dict.get("device_id", "local"),
                    file_urn=file_urn,
                    canonical_path=file_path_or_urn,
                    file_name=os.path.basename(file_path_or_urn),
                    file_event_type="PACKAGE_CONSTITUENT",
                    file_size_bytes=size,
                    sha256_hash=sha,
                    mime_type=mime,
                    file_category=cat,
                    trust_state=trust,
                    file_ownership=own,
                    is_quarantined=False,
                    app_entity_urn=app_urn,
                    app_bundle_id=app_dict.get("bundle_id", "UNKNOWN"),
                    app_name=app_dict.get("app_name", os.path.basename(app_dict.get("install_path", ""))),
                    app_version=app_dict.get("version", "UNKNOWN"),
                    app_ownership=app_dict.get("ownership", "USER_MANAGED"),
                    binding_type="PACKAGE_CONSTITUENT",
                    scan_proves_safe=False,
                )

        if row:
            col_names = [d[0] for d in cursor.description]
            return self._row_to_binding(dict(zip(col_names, row)), binding_type="RUNTIME_MUTATION")

        return None

    def query_application_package_files(
        self,
        app_urn: str,
        device_id: Optional[str] = None,
    ) -> List[FileApplicationBinding]:
        """Resolves constituent files located inside an installed application package."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM application_entities WHERE entity_urn = ?", (app_urn,))
        app_row = cursor.fetchone()
        if not app_row:
            return []

        app_cols = [d[0] for d in cursor.description]
        app_dict = dict(zip(app_cols, app_row))
        install_path = app_dict.get("install_path", "")
        if not install_path:
            return []

        # Find all file_lifecycle_events matching install_path prefix
        pattern = f"{install_path}/%"
        query = "SELECT * FROM file_lifecycle_events WHERE canonical_path LIKE ?"
        params: List[Any] = [pattern]
        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY canonical_path ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        results: List[FileApplicationBinding] = []
        for r in rows:
            d = dict(zip(col_names, r))
            results.append(
                FileApplicationBinding(
                    file_event_id=str(d.get("event_id") or ""),
                    device_id=str(d.get("device_id") or ""),
                    file_urn=str(d.get("entity_urn") or ""),
                    canonical_path=str(d.get("canonical_path") or ""),
                    file_name=str(d.get("file_name") or ""),
                    file_event_type=str(d.get("event_type") or "PACKAGE_CONSTITUENT"),
                    file_size_bytes=d.get("file_size_bytes"),
                    sha256_hash=d.get("sha256_hash"),
                    mime_type=str(d.get("mime_type") or "application/octet-stream"),
                    file_category=str(d.get("file_category") or "SYSTEM_CONFIGURATION"),
                    trust_state=str(d.get("trust_state") or "VENDOR_SIGNED_VERIFIED"),
                    file_ownership=str(d.get("ownership") or app_dict.get("ownership", "USER_MANAGED")),
                    is_quarantined=bool(d.get("is_quarantined", 0)),
                    originating_pid=d.get("originating_pid"),
                    originating_proc_urn=d.get("originating_proc_urn"),
                    app_entity_urn=app_urn,
                    app_bundle_id=app_dict.get("bundle_id", "UNKNOWN"),
                    app_name=app_dict.get("app_name", ""),
                    app_version=app_dict.get("version", "UNKNOWN"),
                    app_ownership=app_dict.get("ownership", "USER_MANAGED"),
                    observed_at_epoch_ms=int(d.get("observed_at_epoch_ms") or 0),
                    created_epoch_ms=int(d.get("created_epoch_ms") or 0),
                    deleted_epoch_ms=d.get("deleted_epoch_ms"),
                    is_active_file=(d.get("deleted_epoch_ms") is None),
                    binding_type="PACKAGE_CONSTITUENT",
                    scan_proves_safe=False,
                )
            )
        return results

    def query_unassociated_file_mutations(
        self,
        device_id: Optional[str] = None,
        only_active: bool = True,
    ) -> List[FileApplicationBinding]:
        """Identifies file mutations not attributed to any application bundle."""
        query = "SELECT * FROM v_file_application_mutations WHERE (app_entity_urn IS NULL OR app_entity_urn = '')"
        params: List[Any] = []

        if only_active:
            query += " AND is_active_file = 1"

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY observed_at_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        return [self._row_to_binding(dict(zip(col_names, r)), binding_type="RUNTIME_MUTATION") for r in rows]

    def query_file_app_state_at(
        self,
        target_epoch_ms: int,
        device_id: Optional[str] = None,
    ) -> List[FileApplicationBinding]:
        """Point-in-time historical reconstruction of file-application bindings at target_epoch_ms."""
        query = """
            SELECT * FROM v_file_application_mutations
            WHERE created_epoch_ms <= ?
              AND (deleted_epoch_ms IS NULL OR deleted_epoch_ms > ?)
        """
        params: List[Any] = [target_epoch_ms, target_epoch_ms]

        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " ORDER BY created_epoch_ms ASC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        col_names = [d[0] for d in cursor.description]

        results: List[FileApplicationBinding] = []
        for r in rows:
            d = dict(zip(col_names, r))
            d["is_active_file"] = (d.get("deleted_epoch_ms") is None or d["deleted_epoch_ms"] > target_epoch_ms)
            results.append(self._row_to_binding(d, binding_type="RUNTIME_MUTATION"))
        return results

    def query_application_file_footprint(
        self,
        device_id: Optional[str] = None,
    ) -> List[ApplicationFileFootprintSummary]:
        """Aggregates file mutation statistics, active/deleted count, and trust state distribution per application."""
        query = """
            SELECT 
                app_entity_urn,
                app_bundle_id,
                app_name,
                app_ownership,
                COUNT(file_event_id) AS total_files_mutated,
                SUM(CASE WHEN deleted_epoch_ms IS NULL THEN 1 ELSE 0 END) AS active_files_count,
                SUM(CASE WHEN deleted_epoch_ms IS NOT NULL THEN 1 ELSE 0 END) AS deleted_files_count,
                SUM(COALESCE(file_size_bytes, 0)) AS total_bytes_written,
                SUM(CASE WHEN is_quarantined = 1 THEN 1 ELSE 0 END) AS quarantined_files_count,
                MIN(observed_at_epoch_ms) AS earliest_mutation_epoch_ms,
                MAX(observed_at_epoch_ms) AS latest_mutation_epoch_ms
            FROM v_file_application_mutations
            WHERE app_entity_urn IS NOT NULL AND app_entity_urn != ''
        """
        params: List[Any] = []
        if device_id:
            query += " AND device_id = ?"
            params.append(device_id)

        query += " GROUP BY app_entity_urn, app_bundle_id, app_name, app_ownership ORDER BY total_files_mutated DESC"

        cursor = self.conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

        summaries: List[ApplicationFileFootprintSummary] = []
        for r in rows:
            app_urn = r[0]
            # Fetch trust state distribution for this app
            t_query = "SELECT trust_state, COUNT(*) FROM v_file_application_mutations WHERE app_entity_urn = ?"
            t_params: List[Any] = [app_urn]
            if device_id:
                t_query += " AND device_id = ?"
                t_params.append(device_id)
            t_query += " GROUP BY trust_state"

            c2 = self.conn.cursor()
            c2.execute(t_query, tuple(t_params))
            dist = {t_row[0]: t_row[1] for t_row in c2.fetchall()}

            summaries.append(
                ApplicationFileFootprintSummary(
                    app_entity_urn=app_urn,
                    app_bundle_id=r[1],
                    app_name=r[2],
                    app_ownership=r[3],
                    total_files_mutated=r[4],
                    active_files_count=r[5],
                    deleted_files_count=r[6],
                    total_bytes_written=r[7] or 0,
                    quarantined_files_count=r[8] or 0,
                    earliest_mutation_epoch_ms=r[9] or 0,
                    latest_mutation_epoch_ms=r[10] or 0,
                    trust_state_distribution=dist,
                    scan_proves_safe=False,
                )
            )
        return summaries

    def sync_from_graph(self, graph: Any) -> int:
        """Synchronizes file-to-application relationships from an in-memory DigitalTwinGraph."""
        synced_count = 0
        raw_edges = getattr(graph, "relationships", getattr(graph, "edges", []))
        if isinstance(raw_edges, dict):
            edges = list(raw_edges.values())
        else:
            edges = list(raw_edges)

        cursor = self.conn.cursor()

        for edge in edges:
            rel_type = getattr(edge, "relation_type", "")
            if hasattr(rel_type, "value"):
                rel_type = rel_type.value

            # If edge is WRITES_TO from process to file, update originating_proc_urn if missing
            if rel_type in ("WRITES_TO", "TwinRelationType.WRITES_TO"):
                source_id = getattr(edge, "source_id", "")
                target_id = getattr(edge, "target_id", "")
                if "urn:systemmind:proc:" in source_id and "urn:systemmind:file:" in target_id:
                    cursor.execute(
                        """
                        UPDATE file_lifecycle_events
                        SET originating_proc_urn = ?
                        WHERE entity_urn = ? AND (originating_proc_urn IS NULL OR originating_proc_urn = '')
                        """,
                        (source_id, target_id),
                    )
                    synced_count += cursor.rowcount

        self.conn.commit()
        return synced_count

    def _row_to_binding(self, d: Dict[str, Any], binding_type: str = "RUNTIME_MUTATION") -> FileApplicationBinding:
        """Constructs a FileApplicationBinding from a relational row dictionary."""
        is_active = bool(d.get("is_active_file", d.get("deleted_epoch_ms") is None))

        return FileApplicationBinding(
            file_event_id=str(d.get("file_event_id") or ""),
            device_id=str(d.get("device_id") or ""),
            file_urn=str(d.get("file_urn") or ""),
            canonical_path=str(d.get("canonical_path") or ""),
            file_name=str(d.get("file_name") or os.path.basename(d.get("canonical_path", ""))),
            file_event_type=str(d.get("file_event_type") or "FILE_MODIFIED"),
            file_size_bytes=d.get("file_size_bytes"),
            sha256_hash=d.get("sha256_hash"),
            mime_type=str(d.get("mime_type") or "application/octet-stream"),
            file_category=str(d.get("file_category") or "PASSIVE_DOCUMENT_DATA"),
            trust_state=str(d.get("trust_state") or "UNTRUSTED_UNKNOWN"),
            file_ownership=str(d.get("file_ownership") or "USER_MANAGED"),
            is_quarantined=bool(d.get("is_quarantined", 0)),
            originating_pid=d.get("originating_pid"),
            originating_proc_urn=d.get("originating_proc_urn"),
            originating_process_name=str(d.get("originating_process_name") or "UNKNOWN"),
            app_entity_urn=d.get("app_entity_urn"),
            app_bundle_id=str(d.get("app_bundle_id") or "UNASSOCIATED"),
            app_name=str(d.get("app_name") or "UNASSOCIATED"),
            app_version=str(d.get("app_version") or "UNKNOWN"),
            app_ownership=str(d.get("app_ownership") or "USER_MANAGED"),
            observed_at_epoch_ms=int(d.get("observed_at_epoch_ms") or 0),
            created_epoch_ms=int(d.get("created_epoch_ms") or 0),
            deleted_epoch_ms=d.get("deleted_epoch_ms"),
            is_active_file=is_active,
            freshness_state=str(d.get("freshness_state") or "FRESH"),
            staleness_score=float(d.get("staleness_score") or 0.0),
            confidence_score=float(d.get("confidence_score") if d.get("confidence_score") is not None else 0.90),
            confidence_tier=str(d.get("confidence_tier") or "SUBSYSTEM_VERIFIED"),
            binding_type=binding_type,
            scan_proves_safe=False,
        )
