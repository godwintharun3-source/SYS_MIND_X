"""Process-to-Application Profile Association Engine.

Associates active running processes with known application profiles, classifies
process roles within multi-process application trees, enforces component ownership
isolation at runtime (SC-02), preserves the non-surveillance boundary (SC-04),
and enforces the universal 'Scan != Safe' invariant (SC-03).

Invariants Enforced:
- INV-PROC-ASSOC-01: Deterministic Matching Strategy (explicit strategy & confidence score).
- INV-PROC-ASSOC-02: Bundle Containment & Helper Role Classification (processes in .app trees mapped to parent).
- INV-PROC-ASSOC-03: Component Ownership Protection (SC-02: user-managed processes protected from autonomous termination).
- INV-PROC-ASSOC-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe must always be False/0).
- INV-PROC-ASSOC-05: Non-Surveillance & Sensitive Argument Scrubbing (SC-04: tokens, passwords, and personal paths redacted).
- INV-PROC-ASSOC-06: Zero Ambient Shell Authority (SC-01: pure Python without shell pipelines).
- INV-PROC-ASSOC-07: Relational Persistence & Cascade (foreign key to application_profiles with ON DELETE SET NULL).
- INV-PROC-ASSOC-08: Aggregated Process Tree Summarization (view v_application_active_processes).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
)
from system_mind.database.connection import DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.process_associator")


class ProcessAssociationRole(str, Enum):
    """Functional role of a process within an application context."""

    MAIN_EXECUTABLE = "MAIN_EXECUTABLE"
    HELPER_PROCESS = "HELPER_PROCESS"
    CHILD_WORKER = "CHILD_WORKER"
    BACKGROUND_DAEMON = "BACKGROUND_DAEMON"
    UNASSOCIATED = "UNASSOCIATED"


class AssociationMatchStrategy(str, Enum):
    """Heuristic or deterministic matching strategy used for association."""

    EXACT_EXECUTABLE_PATH = "EXACT_EXECUTABLE_PATH"
    BUNDLE_CONTAINMENT = "BUNDLE_CONTAINMENT"
    SIGNING_ID_MATCH = "SIGNING_ID_MATCH"
    CANONICAL_SYMLINK_MATCH = "CANONICAL_SYMLINK_MATCH"
    ANCESTRY_HEURISTIC = "ANCESTRY_HEURISTIC"
    UNASSOCIATED = "UNASSOCIATED"


@dataclass(frozen=True)
class ProcessTelemetryInput:
    """Input telemetry observation describing a currently executing process."""

    pid: int
    ppid: int
    name: str
    executable_path: str
    command_line: str = ""
    user_name: str = ""
    uid: int = 0
    start_epoch_ms: int = 0
    signing_id: Optional[str] = None
    bundle_id: Optional[str] = None
    memory_rss_bytes: int = 0
    cpu_percent: float = 0.0
    device_id: str = "default"


@dataclass(frozen=True)
class ProcessAssociationRecord:
    """Strongly typed record associating a running process with an application profile."""

    association_id: str
    device_id: str
    pid: int
    ppid: int
    process_urn: str
    process_name: str
    executable_path: str
    command_line_sanitized: str = ""
    profile_urn: Optional[str] = None
    app_id: Optional[str] = None
    process_role: ProcessAssociationRole = ProcessAssociationRole.UNASSOCIATED
    match_strategy: AssociationMatchStrategy = AssociationMatchStrategy.UNASSOCIATED
    confidence_score: float = 0.0
    ownership: str = "UNKNOWN"
    is_user_managed_protected: bool = True
    is_active: bool = True
    memory_rss_bytes: int = 0
    cpu_percent: float = 0.0
    associated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter safety invariants upon instantiation."""
        # Non-negotiable charter invariant SC-03: Scan != Safe
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

        # Confidence boundary check
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"Confidence score {self.confidence_score} must be within [0.0, 1.0].")

    def to_dict(self) -> Dict[str, Any]:
        """Convert association record to dictionary representation."""
        return {
            "association_id": self.association_id,
            "device_id": self.device_id,
            "pid": self.pid,
            "ppid": self.ppid,
            "process_urn": self.process_urn,
            "process_name": self.process_name,
            "executable_path": self.executable_path,
            "command_line_sanitized": self.command_line_sanitized,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "process_role": self.process_role.value,
            "match_strategy": self.match_strategy.value,
            "confidence_score": self.confidence_score,
            "ownership": self.ownership,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_active": self.is_active,
            "memory_rss_bytes": self.memory_rss_bytes,
            "cpu_percent": self.cpu_percent,
            "associated_at": self.associated_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self) -> Dict[str, Any]:
        """Convert record to SQLite parameter mapping for migration 0028 insertion."""
        return {
            "association_id": self.association_id,
            "device_id": self.device_id,
            "pid": self.pid,
            "ppid": self.ppid,
            "process_urn": self.process_urn,
            "process_name": self.process_name,
            "executable_path": self.executable_path,
            "command_line_sanitized": self.command_line_sanitized,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "process_role": self.process_role.value,
            "match_strategy": self.match_strategy.value,
            "confidence_score": float(self.confidence_score),
            "ownership": self.ownership,
            "is_user_managed_protected": 1 if self.is_user_managed_protected else 0,
            "is_active": 1 if self.is_active else 0,
            "memory_rss_bytes": int(self.memory_rss_bytes),
            "cpu_percent": float(self.cpu_percent),
            "associated_at": self.associated_at,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ProcessAssociationRecord:
        """Construct record from dictionary representation."""
        return cls(
            association_id=str(data["association_id"]),
            device_id=str(data["device_id"]),
            pid=int(data["pid"]),
            ppid=int(data["ppid"]),
            process_urn=str(data["process_urn"]),
            process_name=str(data["process_name"]),
            executable_path=str(data["executable_path"]),
            command_line_sanitized=str(data.get("command_line_sanitized", "")),
            profile_urn=data.get("profile_urn"),
            app_id=data.get("app_id"),
            process_role=ProcessAssociationRole(data["process_role"]),
            match_strategy=AssociationMatchStrategy(data["match_strategy"]),
            confidence_score=float(data["confidence_score"]),
            ownership=str(data.get("ownership", "UNKNOWN")),
            is_user_managed_protected=bool(data.get("is_user_managed_protected", True)),
            is_active=bool(data.get("is_active", True)),
            memory_rss_bytes=int(data.get("memory_rss_bytes", 0)),
            cpu_percent=float(data.get("cpu_percent", 0.0)),
            associated_at=str(data.get("associated_at", datetime.now(timezone.utc).isoformat())),
            scan_proves_safe=False,
        )

    @classmethod
    def from_db_row(cls, row: Any) -> ProcessAssociationRecord:
        """Construct record from SQLite row representation."""
        return cls(
            association_id=row["association_id"],
            device_id=row["device_id"],
            pid=int(row["pid"]),
            ppid=int(row["ppid"]),
            process_urn=row["process_urn"],
            process_name=row["process_name"],
            executable_path=row["executable_path"],
            command_line_sanitized=row["command_line_sanitized"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            process_role=ProcessAssociationRole(row["process_role"]),
            match_strategy=AssociationMatchStrategy(row["match_strategy"]),
            confidence_score=float(row["confidence_score"]),
            ownership=row["ownership"],
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            is_active=bool(row["is_active"]),
            memory_rss_bytes=int(row["memory_rss_bytes"]),
            cpu_percent=float(row["cpu_percent"]),
            associated_at=row["associated_at"],
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ApplicationProcessSummary:
    """Aggregated process footprint summary for an application profile."""

    profile_urn: str
    app_id: str
    ownership: str
    is_user_managed_protected: bool
    total_process_count: int
    main_process_count: int
    helper_process_count: int
    worker_process_count: int
    total_memory_rss_bytes: int
    total_cpu_percent: float
    main_pid: Optional[int]
    last_associated_at: str
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter invariants."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert summary to dictionary representation."""
        return {
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "ownership": self.ownership,
            "is_user_managed_protected": self.is_user_managed_protected,
            "total_process_count": self.total_process_count,
            "main_process_count": self.main_process_count,
            "helper_process_count": self.helper_process_count,
            "worker_process_count": self.worker_process_count,
            "total_memory_rss_bytes": self.total_memory_rss_bytes,
            "total_cpu_percent": self.total_cpu_percent,
            "main_pid": self.main_pid,
            "last_associated_at": self.last_associated_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_db_row(cls, row: Any) -> ApplicationProcessSummary:
        """Construct summary from SQLite row representation."""
        return cls(
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            ownership=row["ownership"],
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            total_process_count=int(row["total_process_count"]),
            main_process_count=int(row["main_process_count"]),
            helper_process_count=int(row["helper_process_count"]),
            worker_process_count=int(row["worker_process_count"]),
            total_memory_rss_bytes=int(row["total_memory_rss_bytes"] or 0),
            total_cpu_percent=float(row["total_cpu_percent"] or 0.0),
            main_pid=row["main_pid"],
            last_associated_at=str(row["last_associated_at"] or datetime.now(timezone.utc).isoformat()),
            scan_proves_safe=False,
        )


def sanitize_command_line(cmdline: str) -> str:
    """Sanitize command line arguments to redact tokens, passwords, and personal files (SC-04)."""
    if not cmdline:
        return ""

    sanitized = cmdline

    # Redact common credentials and tokens
    secret_patterns = [
        r"(?i)(--?(?:token|password|passwd|secret|api[_-]?key|auth|bearer)\s*=\s*)\S+",
        r"(?i)(--?(?:token|password|passwd|secret|api[_-]?key|auth|bearer)\s+)\S+",
        r"(?i)(bearer\s+)[a-zA-Z0-9_\-\.]+",
    ]
    for pattern in secret_patterns:
        sanitized = re.sub(pattern, r"\1[REDACTED_SECRET]", sanitized)

    # Redact paths under personal user folders (Documents, Desktop, Downloads, ~/.ssh)
    personal_patterns = [
        r"(?i)(/Users/[^/\s]+/(?:Documents|Desktop|Downloads|Pictures|Movies|Music)/[^\s]+)",
        r"(?i)(/home/[^/\s]+/(?:Documents|Desktop|Downloads|Pictures|Movies|Music)/[^\s]+)",
        r"(?i)(/Users/[^/\s]+/\.(?:ssh|aws|gnupg|kube)/[^\s]+)",
    ]
    for pattern in personal_patterns:
        sanitized = re.sub(pattern, r"[REDACTED_USER_PATH]", sanitized)

    return sanitized


class ProcessApplicationAssociator:
    """Associates running processes with known application profiles and classifies roles."""

    def __init__(
        self,
        conn: Optional[sqlite3.Connection] = None,
        database_manager: Optional[DatabaseConnectionManager] = None,
        device_id: str = "default",
    ) -> None:
        self._conn = conn
        self._database_manager = database_manager
        self._device_id = device_id

    @property
    def connection(self) -> Optional[sqlite3.Connection]:
        """Return the active SQLite connection."""
        return self._conn

    def _ensure_db_initialized(self, conn: sqlite3.Connection) -> None:
        """Ensure migration 0028 is applied to connection."""
        conn.row_factory = sqlite3.Row
        migrations_dir = Path(__file__).resolve().parent.parent / "database" / "migrations"
        if migrations_dir.exists():
            migrator = DatabaseMigrator(migrations_dir=migrations_dir)
            migrator.apply_all(conn)

    def associate_process(
        self,
        process: ProcessTelemetryInput,
        profiles: List[ApplicationProfile],
        known_associations: Optional[Dict[int, ProcessAssociationRecord]] = None,
    ) -> ProcessAssociationRecord:
        """Associate a single running process with the best matching application profile."""
        proc_path = process.executable_path.strip()
        proc_name = process.name.strip()
        cmd_sanitized = sanitize_command_line(process.command_line)
        now_iso = datetime.now(timezone.utc).isoformat()
        proc_urn = f"urn:system_mind:proc:{process.device_id}:{process.pid}:{process.start_epoch_ms}"

        # Canonical path resolution if file exists
        canonical_proc_path = ""
        if proc_path:
            try:
                p_obj = Path(proc_path)
                if p_obj.exists():
                    canonical_proc_path = str(p_obj.resolve())
            except (OSError, RuntimeError):
                pass

        # Strategy 1: Exact Executable Path
        for profile in profiles:
            if not profile.executable_path:
                continue
            if proc_path == profile.executable_path or (canonical_proc_path and canonical_proc_path == profile.executable_path):
                return self._create_record(
                    process=process,
                    profile=profile,
                    role=ProcessAssociationRole.MAIN_EXECUTABLE,
                    strategy=AssociationMatchStrategy.EXACT_EXECUTABLE_PATH,
                    confidence=1.0,
                    cmd_sanitized=cmd_sanitized,
                    now_iso=now_iso,
                    proc_urn=proc_urn,
                )

        # Strategy 2: macOS .app Bundle Containment
        for profile in profiles:
            if not profile.install_path.endswith(".app"):
                continue

            app_root = profile.install_path.rstrip("/") + "/"
            if proc_path.startswith(app_root) or (canonical_proc_path and canonical_proc_path.startswith(app_root)):
                # Determine if it's the main binary or helper
                rel_path = proc_path[len(app_root):] if proc_path.startswith(app_root) else canonical_proc_path[len(app_root):]
                is_main = rel_path.startswith("Contents/MacOS/") and Path(proc_path).name == Path(profile.executable_path).name
                
                if is_main:
                    role = ProcessAssociationRole.MAIN_EXECUTABLE
                    confidence = 1.0
                elif "Helper" in proc_name or "Renderer" in proc_name or "Contents/Frameworks/" in rel_path or "Contents/PlugIns/" in rel_path:
                    role = ProcessAssociationRole.HELPER_PROCESS
                    confidence = 0.95
                else:
                    role = ProcessAssociationRole.CHILD_WORKER
                    confidence = 0.90

                return self._create_record(
                    process=process,
                    profile=profile,
                    role=role,
                    strategy=AssociationMatchStrategy.BUNDLE_CONTAINMENT,
                    confidence=confidence,
                    cmd_sanitized=cmd_sanitized,
                    now_iso=now_iso,
                    proc_urn=proc_urn,
                )

        # Strategy 3: Signing Identifier Match
        proc_sig = process.signing_id or process.bundle_id
        if proc_sig:
            for profile in profiles:
                if profile.bundle_id and proc_sig == profile.bundle_id:
                    role = ProcessAssociationRole.MAIN_EXECUTABLE if proc_name.lower() in profile.display_name.lower() else ProcessAssociationRole.HELPER_PROCESS
                    return self._create_record(
                        process=process,
                        profile=profile,
                        role=role,
                        strategy=AssociationMatchStrategy.SIGNING_ID_MATCH,
                        confidence=0.90,
                        cmd_sanitized=cmd_sanitized,
                        now_iso=now_iso,
                        proc_urn=proc_urn,
                    )

        # Strategy 4: Canonical Symlink Match for CLI Tools
        if canonical_proc_path:
            for profile in profiles:
                if profile.executable_path:
                    try:
                        p_canonical = str(Path(profile.executable_path).resolve())
                        if canonical_proc_path == p_canonical:
                            return self._create_record(
                                process=process,
                                profile=profile,
                                role=ProcessAssociationRole.MAIN_EXECUTABLE,
                                strategy=AssociationMatchStrategy.CANONICAL_SYMLINK_MATCH,
                                confidence=0.90,
                                cmd_sanitized=cmd_sanitized,
                                now_iso=now_iso,
                                proc_urn=proc_urn,
                            )
                    except (OSError, RuntimeError):
                        pass

        # Strategy 5: Ancestry Heuristic (PPID match)
        if known_associations and process.ppid in known_associations:
            parent_record = known_associations[process.ppid]
            if parent_record.profile_urn and parent_record.app_id:
                # Find matching profile
                matching_profile = next((p for p in profiles if p.app_id == parent_record.app_id), None)
                if matching_profile:
                    return self._create_record(
                        process=process,
                        profile=matching_profile,
                        role=ProcessAssociationRole.CHILD_WORKER,
                        strategy=AssociationMatchStrategy.ANCESTRY_HEURISTIC,
                        confidence=0.75,
                        cmd_sanitized=cmd_sanitized,
                        now_iso=now_iso,
                        proc_urn=proc_urn,
                    )

        # Strategy 6: Unassociated Standalone Process
        return ProcessAssociationRecord(
            association_id=str(uuid.uuid4()),
            device_id=process.device_id,
            pid=process.pid,
            ppid=process.ppid,
            process_urn=proc_urn,
            process_name=process.name,
            executable_path=process.executable_path,
            command_line_sanitized=cmd_sanitized,
            profile_urn=None,
            app_id=None,
            process_role=ProcessAssociationRole.UNASSOCIATED,
            match_strategy=AssociationMatchStrategy.UNASSOCIATED,
            confidence_score=0.0,
            ownership="UNKNOWN",
            is_user_managed_protected=True,  # Default to protected for safety
            is_active=True,
            memory_rss_bytes=process.memory_rss_bytes,
            cpu_percent=process.cpu_percent,
            associated_at=now_iso,
            scan_proves_safe=False,
        )

    def _create_record(
        self,
        process: ProcessTelemetryInput,
        profile: ApplicationProfile,
        role: ProcessAssociationRole,
        strategy: AssociationMatchStrategy,
        confidence: float,
        cmd_sanitized: str,
        now_iso: str,
        proc_urn: str,
    ) -> ProcessAssociationRecord:
        """Helper to create an associated record with derived ownership protections."""
        profile_urn = f"urn:system_mind:app:{process.device_id}:{profile.app_id}"
        ownership_val = profile.ownership.value
        is_user_protected = profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)

        return ProcessAssociationRecord(
            association_id=str(uuid.uuid4()),
            device_id=process.device_id,
            pid=process.pid,
            ppid=process.ppid,
            process_urn=proc_urn,
            process_name=process.name,
            executable_path=process.executable_path,
            command_line_sanitized=cmd_sanitized,
            profile_urn=profile_urn,
            app_id=profile.app_id,
            process_role=role,
            match_strategy=strategy,
            confidence_score=confidence,
            ownership=ownership_val,
            is_user_managed_protected=is_user_protected,
            is_active=True,
            memory_rss_bytes=process.memory_rss_bytes,
            cpu_percent=process.cpu_percent,
            associated_at=now_iso,
            scan_proves_safe=False,
        )

    def associate_batch(
        self,
        processes: List[ProcessTelemetryInput],
        profiles: List[ApplicationProfile],
    ) -> List[ProcessAssociationRecord]:
        """Associate a batch of running processes, resolving parents before child workers."""
        known_associations: Dict[int, ProcessAssociationRecord] = {}
        records: List[ProcessAssociationRecord] = []

        # Sort by PID ascending so parents (generally lower PIDs) are associated before children
        sorted_procs = sorted(processes, key=lambda p: p.pid)

        for proc in sorted_procs:
            rec = self.associate_process(
                process=proc,
                profiles=profiles,
                known_associations=known_associations,
            )
            known_associations[proc.pid] = rec
            records.append(rec)

        return records

    def associate_processes(
        self,
        processes: List[ProcessTelemetryInput],
        conn: Optional[sqlite3.Connection] = None,
        save: bool = True,
    ) -> List[ProcessAssociationRecord]:
        """Associate a batch of running processes, resolving against profiles in DB or cache, and optionally persist."""
        active_conn = conn or self._conn
        profiles: List[ApplicationProfile] = []
        if active_conn is not None:
            self._ensure_db_initialized(active_conn)
            from system_mind.applications.profile import ApplicationProfileEngine
            engine = ApplicationProfileEngine(conn=active_conn)
            profiles = engine.list_profiles()

        records = self.associate_batch(processes, profiles)

        if save and active_conn is not None:
            # Mark previously active processes not in current batch as inactive
            current_pids = {p.pid for p in processes}
            if current_pids:
                placeholders = ",".join("?" for _ in current_pids)
                active_conn.execute(
                    f"UPDATE process_profile_associations SET is_active = 0 WHERE is_active = 1 AND pid NOT IN ({placeholders});",
                    list(current_pids),
                )
            else:
                active_conn.execute("UPDATE process_profile_associations SET is_active = 0 WHERE is_active = 1;")
            self.save_associations(records, conn=active_conn)
        return records

    def save_associations(
        self,
        records: List[ProcessAssociationRecord],
        conn: Optional[sqlite3.Connection] = None,
    ) -> int:
        """Persist process-to-profile associations into migration 0028 schema."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        saved = 0
        for rec in records:
            row = rec.to_db_row()
            cursor.execute(
                """
                INSERT OR REPLACE INTO process_profile_associations (
                    association_id, device_id, pid, ppid, process_urn, process_name,
                    executable_path, command_line_sanitized, profile_urn, app_id,
                    process_role, match_strategy, confidence_score, ownership,
                    is_user_managed_protected, is_active, memory_rss_bytes,
                    cpu_percent, associated_at, scan_proves_safe
                ) VALUES (
                    :association_id, :device_id, :pid, :ppid, :process_urn, :process_name,
                    :executable_path, :command_line_sanitized, :profile_urn, :app_id,
                    :process_role, :match_strategy, :confidence_score, :ownership,
                    :is_user_managed_protected, :is_active, :memory_rss_bytes,
                    :cpu_percent, :associated_at, :scan_proves_safe
                )
                """,
                row,
            )
            saved += 1

        active_conn.commit()
        return saved

    def get_associations(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        pid: Optional[int] = None,
        only_active: bool = True,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ProcessAssociationRecord]:
        """Retrieve stored process associations matching query filters."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM process_profile_associations WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
            if not profile_urn.startswith("urn:"):
                query += " AND (app_id = ? OR profile_urn = ?)"
                params.extend([profile_urn, profile_urn])
            else:
                query += " AND profile_urn = ?"
                params.append(profile_urn)
        elif app_id:
            query += " AND app_id = ?"
            params.append(app_id)

        if pid is not None:
            query += " AND pid = ?"
            params.append(pid)

        if only_active:
            query += " AND is_active = 1"

        query += " ORDER BY pid ASC"

        cursor = active_conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()

        return [ProcessAssociationRecord.from_db_row(r) for r in rows]

    def get_application_process_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationProcessSummary]:
        """Retrieve aggregated active process summary from view v_application_active_processes."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM v_application_active_processes WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
            if not profile_urn.startswith("urn:"):
                query += " AND (app_id = ? OR profile_urn = ?)"
                params.extend([profile_urn, profile_urn])
            else:
                query += " AND profile_urn = ?"
                params.append(profile_urn)
        elif app_id:
            query += " AND app_id = ?"
            params.append(app_id)

        cursor = active_conn.cursor()
        cursor.execute(query, params)
        row = cursor.fetchone()

        if not row:
            return None

        return ApplicationProcessSummary.from_db_row(row)

    def list_active_application_summaries(
        self,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationProcessSummary]:
        """List all active application process tree summaries from view."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        cursor.execute("SELECT * FROM v_application_active_processes ORDER BY total_memory_rss_bytes DESC;")
        rows = cursor.fetchall()

        return [ApplicationProcessSummary.from_db_row(r) for r in rows]

    def evaluate_process_action_permission(
        self,
        record: ProcessAssociationRecord,
    ) -> Dict[str, Any]:
        """Evaluate whether an autonomous system maintenance agent can modify or terminate a process (SC-02)."""
        if record.is_user_managed_protected:
            reason_str = (
                f"Process (PID {record.pid}) is associated with {record.ownership} component; "
                "autonomous modification or termination is strictly prohibited under charter invariant SC-02."
            )
            return {
                "pid": record.pid,
                "process_name": record.process_name,
                "ownership": record.ownership,
                "is_autonomous_action_allowed": False,
                "is_autonomous_termination_allowed": False,
                "reason": reason_str,
                "rationale": reason_str,
                "scan_proves_safe": False,
            }

        sys_reason = (
            f"Process (PID {record.pid}) is SYSTEM_MANAGED; maintenance actions are subject to OS policy."
        )
        return {
            "pid": record.pid,
            "process_name": record.process_name,
            "ownership": record.ownership,
            "is_autonomous_action_allowed": True,
            "is_autonomous_termination_allowed": False,  # Even system processes require policy governance
            "reason": sys_reason,
            "rationale": sys_reason,
            "scan_proves_safe": False,
        }

    def generate_mock_process_associations(
        self,
        device_id: str = "default",
    ) -> Tuple[List[ProcessAssociationRecord], List[ApplicationProcessSummary]]:
        """Generate a deterministic set of mock process associations for testing and audits."""
        now_iso = datetime.now(timezone.utc).isoformat()

        # Mock Chrome application tree (1 main + 3 helpers)
        chrome_urn = f"urn:system_mind:app:{device_id}:com.google.Chrome"
        chrome_records = [
            ProcessAssociationRecord(
                association_id=str(uuid.uuid4()),
                device_id=device_id,
                pid=4102,
                ppid=1,
                process_urn=f"urn:system_mind:proc:{device_id}:4102:1700000000",
                process_name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                command_line_sanitized="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                profile_urn=chrome_urn,
                app_id="com.google.Chrome",
                process_role=ProcessAssociationRole.MAIN_EXECUTABLE,
                match_strategy=AssociationMatchStrategy.EXACT_EXECUTABLE_PATH,
                confidence_score=1.0,
                ownership="USER_MANAGED",
                is_user_managed_protected=True,
                is_active=True,
                memory_rss_bytes=142000000,
                cpu_percent=2.4,
                associated_at=now_iso,
                scan_proves_safe=False,
            ),
            ProcessAssociationRecord(
                association_id=str(uuid.uuid4()),
                device_id=device_id,
                pid=4108,
                ppid=4102,
                process_urn=f"urn:system_mind:proc:{device_id}:4108:1700000005",
                process_name="Google Chrome Helper (Renderer)",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)",
                command_line_sanitized="--type=renderer --site-per-process",
                profile_urn=chrome_urn,
                app_id="com.google.Chrome",
                process_role=ProcessAssociationRole.HELPER_PROCESS,
                match_strategy=AssociationMatchStrategy.BUNDLE_CONTAINMENT,
                confidence_score=0.95,
                ownership="USER_MANAGED",
                is_user_managed_protected=True,
                is_active=True,
                memory_rss_bytes=210000000,
                cpu_percent=4.1,
                associated_at=now_iso,
                scan_proves_safe=False,
            ),
            ProcessAssociationRecord(
                association_id=str(uuid.uuid4()),
                device_id=device_id,
                pid=4110,
                ppid=4102,
                process_urn=f"urn:system_mind:proc:{device_id}:4110:1700000006",
                process_name="Google Chrome Helper (GPU)",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper (GPU).app/Contents/MacOS/Google Chrome Helper (GPU)",
                command_line_sanitized="--type=gpu-process",
                profile_urn=chrome_urn,
                app_id="com.google.Chrome",
                process_role=ProcessAssociationRole.HELPER_PROCESS,
                match_strategy=AssociationMatchStrategy.BUNDLE_CONTAINMENT,
                confidence_score=0.95,
                ownership="USER_MANAGED",
                is_user_managed_protected=True,
                is_active=True,
                memory_rss_bytes=98000000,
                cpu_percent=1.2,
                associated_at=now_iso,
                scan_proves_safe=False,
            ),
        ]

        # Mock unassociated process
        unassociated_record = ProcessAssociationRecord(
            association_id=str(uuid.uuid4()),
            device_id=device_id,
            pid=9821,
            ppid=1,
            process_urn=f"urn:system_mind:proc:{device_id}:9821:1700001000",
            process_name="custom_worker.sh",
            executable_path="/usr/local/bin/bash",
            command_line_sanitized="/bin/bash /tmp/worker.sh --flag",
            profile_urn=None,
            app_id=None,
            process_role=ProcessAssociationRole.UNASSOCIATED,
            match_strategy=AssociationMatchStrategy.UNASSOCIATED,
            confidence_score=0.0,
            ownership="UNKNOWN",
            is_user_managed_protected=True,
            is_active=True,
            memory_rss_bytes=12000000,
            cpu_percent=0.1,
            associated_at=now_iso,
            scan_proves_safe=False,
        )

        all_records = chrome_records + [unassociated_record]

        summary = ApplicationProcessSummary(
            profile_urn=chrome_urn,
            app_id="com.google.Chrome",
            ownership="USER_MANAGED",
            is_user_managed_protected=True,
            total_process_count=3,
            main_process_count=1,
            helper_process_count=2,
            worker_process_count=0,
            total_memory_rss_bytes=450000000,
            total_cpu_percent=7.7,
            main_pid=4102,
            last_associated_at=now_iso,
            scan_proves_safe=False,
        )

        return all_records, [summary]

    # Backward-compatible and convenience alias
    generate_mock_associations = generate_mock_process_associations
