"""SYSTEM MIND X — Application Resource-Use Baseline Engine.

Day 099: Collect resource-use baselines for selected applications.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.

Invariants:
- INV-BASE-01: Multi-State Baseline Taxonomy (IDLE, ACTIVE, BACKGROUND, PEAK, AGGREGATE).
- INV-BASE-02: Multi-Facet Statistical Baseline Metrics (RSS, VMS, CPU %, process count, thread count).
- INV-BASE-03: Component Ownership & Sovereignty Protection (SC-02: user applications protected from autonomous kill/throttle).
- INV-BASE-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-BASE-05: Non-Surveillance Privacy Boundary (SC-04: coarse metrics only, no memory or document inspection).
- INV-BASE-06: Zero Ambient Shell Authority (SC-01: pure Python telemetry ingestion and statistics).
- INV-BASE-07: Incremental Baseline Accumulation (sample counts, running averages, peaks, time windows).
- INV-BASE-08: Non-Blocking Forensic Deviation Analysis (deviation ratios without automated blocking).
- INV-BASE-09: Relational Persistence & Aggregation (migration 0030 & view v_application_resource_baselines).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
)
from system_mind.database.connection import DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.resource_baseline")


class ExecutionState(str, Enum):
    """Discrete execution operational state for baseline classification."""

    IDLE = "IDLE"              # Quiescent state, background or idle foreground
    ACTIVE = "ACTIVE"          # Normal interactive user foreground execution
    BACKGROUND = "BACKGROUND"  # Minimized or running without user interaction
    PEAK = "PEAK"              # Heavy burst computation or high load
    AGGREGATE = "AGGREGATE"    # Multi-state composite average


def validate_privacy_boundary(path: str) -> None:
    """Validate that path does not violate non-surveillance boundary (SC-04)."""
    norm_path = path.lower().replace("\\", "/")

    # Reject personal user folders
    personal_patterns = [
        r"^/users/[^/]+/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
        r"^/home/[^/]+/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
        r"^~/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
    ]
    for pattern in personal_patterns:
        if re.match(pattern, norm_path):
            raise ValueError(
                f"Privacy Boundary Violation (SC-04): Telemetry inspection targeting "
                f"personal user directories is strictly prohibited: '{path}'"
            )

    # Reject private credentials
    cred_patterns = [
        r"^/users/[^/]+/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
        r"^/home/[^/]+/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
        r"^~/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
    ]
    for pattern in cred_patterns:
        if re.match(pattern, norm_path):
            raise ValueError(
                f"Privacy Boundary Violation (SC-04): Telemetry inspection targeting "
                f"private credentials or keys is strictly prohibited: '{path}'"
            )

    # Reject document file extensions
    doc_extensions = (".docx", ".pdf", ".pages", ".xlsx", ".pptx", ".key", ".txt", ".rtf")
    if norm_path.endswith(doc_extensions):
        raise ValueError(
            f"Privacy Boundary Violation (SC-04): Telemetry inspection targeting "
            f"user document formats is strictly prohibited: '{path}'"
        )


@dataclass(frozen=True)
class ResourceSampleInput:
    """Telemetry sample input representing an instantaneous application resource observation."""

    app_id: str
    execution_state: ExecutionState = ExecutionState.ACTIVE
    memory_rss_bytes: int = 0
    memory_vms_bytes: int = 0
    cpu_percent: float = 0.0
    process_count: int = 1
    thread_count: int = 1
    sampled_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert sample to dictionary."""
        return {
            "app_id": self.app_id,
            "execution_state": self.execution_state.value,
            "memory_rss_bytes": self.memory_rss_bytes,
            "memory_vms_bytes": self.memory_vms_bytes,
            "cpu_percent": self.cpu_percent,
            "process_count": self.process_count,
            "thread_count": self.thread_count,
            "sampled_at": self.sampled_at,
        }


@dataclass(frozen=True)
class ApplicationResourceBaseline:
    """Strongly typed resource-use baseline for an application in a specific execution state."""

    baseline_id: str
    device_id: str
    profile_urn: str
    app_id: str
    execution_state: ExecutionState
    sample_count: int
    observation_window_seconds: float
    avg_memory_rss_bytes: int
    peak_memory_rss_bytes: int
    min_memory_rss_bytes: int
    avg_memory_vms_bytes: int
    avg_cpu_percent: float
    peak_cpu_percent: float
    avg_process_count: float
    peak_process_count: int
    avg_thread_count: float
    is_user_managed_protected: bool
    first_sampled_at: str
    last_sampled_at: str
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforce charter invariants."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert baseline record to dictionary representation."""
        return {
            "baseline_id": self.baseline_id,
            "device_id": self.device_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "execution_state": self.execution_state.value,
            "sample_count": self.sample_count,
            "observation_window_seconds": round(self.observation_window_seconds, 2),
            "avg_memory_rss_bytes": self.avg_memory_rss_bytes,
            "peak_memory_rss_bytes": self.peak_memory_rss_bytes,
            "min_memory_rss_bytes": self.min_memory_rss_bytes,
            "avg_memory_vms_bytes": self.avg_memory_vms_bytes,
            "avg_cpu_percent": round(self.avg_cpu_percent, 2),
            "peak_cpu_percent": round(self.peak_cpu_percent, 2),
            "avg_process_count": round(self.avg_process_count, 2),
            "peak_process_count": self.peak_process_count,
            "avg_thread_count": round(self.avg_thread_count, 2),
            "is_user_managed_protected": self.is_user_managed_protected,
            "first_sampled_at": self.first_sampled_at,
            "last_sampled_at": self.last_sampled_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self) -> Dict[str, Any]:
        """Convert baseline record to SQLite parameter dictionary."""
        return {
            "baseline_id": self.baseline_id,
            "device_id": self.device_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "execution_state": self.execution_state.value,
            "sample_count": self.sample_count,
            "observation_window_seconds": self.observation_window_seconds,
            "avg_memory_rss_bytes": self.avg_memory_rss_bytes,
            "peak_memory_rss_bytes": self.peak_memory_rss_bytes,
            "min_memory_rss_bytes": self.min_memory_rss_bytes,
            "avg_memory_vms_bytes": self.avg_memory_vms_bytes,
            "avg_cpu_percent": self.avg_cpu_percent,
            "peak_cpu_percent": self.peak_cpu_percent,
            "avg_process_count": self.avg_process_count,
            "peak_process_count": self.peak_process_count,
            "avg_thread_count": self.avg_thread_count,
            "is_user_managed_protected": 1 if self.is_user_managed_protected else 0,
            "first_sampled_at": self.first_sampled_at,
            "last_sampled_at": self.last_sampled_at,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_db_row(cls, row: sqlite3.Row) -> ApplicationResourceBaseline:
        """Hydrate baseline record from SQLite row."""
        return cls(
            baseline_id=row["baseline_id"],
            device_id=row["device_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            execution_state=ExecutionState(row["execution_state"]),
            sample_count=int(row["sample_count"]),
            observation_window_seconds=float(row["observation_window_seconds"]),
            avg_memory_rss_bytes=int(row["avg_memory_rss_bytes"]),
            peak_memory_rss_bytes=int(row["peak_memory_rss_bytes"]),
            min_memory_rss_bytes=int(row["min_memory_rss_bytes"]),
            avg_memory_vms_bytes=int(row["avg_memory_vms_bytes"]),
            avg_cpu_percent=float(row["avg_cpu_percent"]),
            peak_cpu_percent=float(row["peak_cpu_percent"]),
            avg_process_count=float(row["avg_process_count"]),
            peak_process_count=int(row["peak_process_count"]),
            avg_thread_count=float(row["avg_thread_count"]),
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            first_sampled_at=row["first_sampled_at"],
            last_sampled_at=row["last_sampled_at"],
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ResourceDeviationResult:
    """Outcome of evaluating current resource usage against established baseline."""

    app_id: str
    execution_state: ExecutionState
    is_anomalous: bool
    memory_deviation_factor: float
    cpu_deviation_factor: float
    process_deviation_factor: float
    is_user_managed_protected: bool
    is_autonomous_throttling_allowed: bool  # Strictly False for USER_MANAGED (SC-02)
    is_autonomous_termination_allowed: bool # Strictly False for USER_MANAGED (SC-02)
    rationale: str
    scan_proves_safe: bool = False          # Charter Invariant SC-03

    def __post_init__(self) -> None:
        """Enforce charter invariants."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert deviation evaluation to dictionary."""
        return {
            "app_id": self.app_id,
            "execution_state": self.execution_state.value,
            "is_anomalous": self.is_anomalous,
            "memory_deviation_factor": round(self.memory_deviation_factor, 2),
            "cpu_deviation_factor": round(self.cpu_deviation_factor, 2),
            "process_deviation_factor": round(self.process_deviation_factor, 2),
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_throttling_allowed": self.is_autonomous_throttling_allowed,
            "is_autonomous_termination_allowed": self.is_autonomous_termination_allowed,
            "rationale": self.rationale,
            "scan_proves_safe": self.scan_proves_safe,
        }


class ApplicationResourceBaselineCollector:
    """Collects, aggregates, persists, and analyzes resource-use baselines for applications."""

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
        """Ensure migration 0030 is applied to connection."""
        conn.row_factory = sqlite3.Row
        migrations_dir = Path(__file__).resolve().parent.parent / "database" / "migrations"
        if migrations_dir.exists():
            migrator = DatabaseMigrator(migrations_dir=migrations_dir)
            migrator.apply_all(conn)

    def record_sample(
        self,
        sample: ResourceSampleInput,
        profile: Optional[ApplicationProfile] = None,
        conn: Optional[sqlite3.Connection] = None,
        save: bool = True,
    ) -> ApplicationResourceBaseline:
        """Incorporate an instantaneous resource sample into the application's statistical baseline."""
        active_conn = conn or self._conn
        if active_conn is not None:
            self._ensure_db_initialized(active_conn)

        app_id = sample.app_id
        state = sample.execution_state
        profile_urn = f"urn:system_mind:app:{self._device_id}:{app_id}"
        sample_time = sample.sampled_at or datetime.now(timezone.utc).isoformat()

        # Derive user protection from profile if available, else default to True for safety
        if profile is not None:
            is_user_protected = profile.ownership in (
                ComponentOwnership.USER_MANAGED,
                ComponentOwnership.VENDOR_MANAGED,
            )
        else:
            is_user_protected = True

        existing = self.get_baseline(app_id, execution_state=state, conn=active_conn)

        if existing is None:
            # First sample creates initial baseline
            baseline = ApplicationResourceBaseline(
                baseline_id=str(uuid.uuid4()),
                device_id=self._device_id,
                profile_urn=profile_urn,
                app_id=app_id,
                execution_state=state,
                sample_count=1,
                observation_window_seconds=0.0,
                avg_memory_rss_bytes=sample.memory_rss_bytes,
                peak_memory_rss_bytes=sample.memory_rss_bytes,
                min_memory_rss_bytes=sample.memory_rss_bytes,
                avg_memory_vms_bytes=sample.memory_vms_bytes,
                avg_cpu_percent=sample.cpu_percent,
                peak_cpu_percent=sample.cpu_percent,
                avg_process_count=float(sample.process_count),
                peak_process_count=sample.process_count,
                avg_thread_count=float(sample.thread_count),
                is_user_managed_protected=is_user_protected,
                first_sampled_at=sample_time,
                last_sampled_at=sample_time,
                scan_proves_safe=False,
            )
        else:
            # Incremental statistical update
            new_count = existing.sample_count + 1

            # Running means
            new_avg_rss = int(
                ((existing.avg_memory_rss_bytes * existing.sample_count) + sample.memory_rss_bytes) / new_count
            )
            new_avg_vms = int(
                ((existing.avg_memory_vms_bytes * existing.sample_count) + sample.memory_vms_bytes) / new_count
            )
            new_avg_cpu = float(
                ((existing.avg_cpu_percent * existing.sample_count) + sample.cpu_percent) / new_count
            )
            new_avg_proc = float(
                ((existing.avg_process_count * existing.sample_count) + sample.process_count) / new_count
            )
            new_avg_thread = float(
                ((existing.avg_thread_count * existing.sample_count) + sample.thread_count) / new_count
            )

            # Peaks and minimums
            new_peak_rss = max(existing.peak_memory_rss_bytes, sample.memory_rss_bytes)
            new_min_rss = min(existing.min_memory_rss_bytes, sample.memory_rss_bytes) if existing.min_memory_rss_bytes > 0 else sample.memory_rss_bytes
            new_peak_cpu = max(existing.peak_cpu_percent, sample.cpu_percent)
            new_peak_proc = max(existing.peak_process_count, sample.process_count)

            # Window calculation
            try:
                first_dt = datetime.fromisoformat(existing.first_sampled_at.replace("Z", "+00:00"))
                curr_dt = datetime.fromisoformat(sample_time.replace("Z", "+00:00"))
                window_sec = max(0.0, (curr_dt - first_dt).total_seconds())
            except Exception:
                window_sec = existing.observation_window_seconds + 1.0

            baseline = ApplicationResourceBaseline(
                baseline_id=existing.baseline_id,
                device_id=existing.device_id,
                profile_urn=existing.profile_urn,
                app_id=existing.app_id,
                execution_state=state,
                sample_count=new_count,
                observation_window_seconds=window_sec,
                avg_memory_rss_bytes=new_avg_rss,
                peak_memory_rss_bytes=new_peak_rss,
                min_memory_rss_bytes=new_min_rss,
                avg_memory_vms_bytes=new_avg_vms,
                avg_cpu_percent=new_avg_cpu,
                peak_cpu_percent=new_peak_cpu,
                avg_process_count=new_avg_proc,
                peak_process_count=new_peak_proc,
                avg_thread_count=new_avg_thread,
                is_user_managed_protected=existing.is_user_managed_protected or is_user_protected,
                first_sampled_at=existing.first_sampled_at,
                last_sampled_at=sample_time,
                scan_proves_safe=False,
            )

        if save and active_conn is not None:
            self.save_baseline(baseline, conn=active_conn)

        return baseline

    def save_baseline(
        self,
        baseline: ApplicationResourceBaseline,
        conn: Optional[sqlite3.Connection] = None,
    ) -> bool:
        """Persist application resource baseline into migration 0030 schema."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        cursor.execute(
            """
            INSERT OR REPLACE INTO application_resource_baselines (
                baseline_id, device_id, profile_urn, app_id, execution_state,
                sample_count, observation_window_seconds, avg_memory_rss_bytes,
                peak_memory_rss_bytes, min_memory_rss_bytes, avg_memory_vms_bytes,
                avg_cpu_percent, peak_cpu_percent, avg_process_count, peak_process_count,
                avg_thread_count, is_user_managed_protected, first_sampled_at,
                last_sampled_at, scan_proves_safe
            ) VALUES (
                :baseline_id, :device_id, :profile_urn, :app_id, :execution_state,
                :sample_count, :observation_window_seconds, :avg_memory_rss_bytes,
                :peak_memory_rss_bytes, :min_memory_rss_bytes, :avg_memory_vms_bytes,
                :avg_cpu_percent, :peak_cpu_percent, :avg_process_count, :peak_process_count,
                :avg_thread_count, :is_user_managed_protected, :first_sampled_at,
                :last_sampled_at, :scan_proves_safe
            )
            """,
            baseline.to_db_row(),
        )
        active_conn.commit()
        return True

    def get_baseline(
        self,
        app_id: str,
        execution_state: ExecutionState = ExecutionState.ACTIVE,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationResourceBaseline]:
        """Retrieve stored resource baseline for an application and execution state."""
        active_conn = conn or self._conn
        if active_conn is None:
            return None

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        cursor.execute(
            """
            SELECT * FROM application_resource_baselines
            WHERE app_id = ? AND execution_state = ?;
            """,
            (app_id, execution_state.value),
        )
        row = cursor.fetchone()
        if not row:
            return None

        return ApplicationResourceBaseline.from_db_row(row)

    def list_baselines(
        self,
        app_id: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationResourceBaseline]:
        """List stored resource baselines, optionally filtered by application."""
        active_conn = conn or self._conn
        if active_conn is None:
            return []

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        if app_id:
            cursor.execute(
                "SELECT * FROM application_resource_baselines WHERE app_id = ? ORDER BY execution_state ASC;",
                (app_id,),
            )
        else:
            cursor.execute(
                "SELECT * FROM application_resource_baselines ORDER BY app_id ASC, execution_state ASC;"
            )
        rows = cursor.fetchall()

        return [ApplicationResourceBaseline.from_db_row(r) for r in rows]

    def evaluate_resource_deviation(
        self,
        sample: ResourceSampleInput,
        conn: Optional[sqlite3.Connection] = None,
        memory_threshold_factor: float = 2.5,
        cpu_threshold_factor: float = 3.0,
    ) -> ResourceDeviationResult:
        """Evaluate an instantaneous resource sample against historical baseline (SC-02 protected)."""
        baseline = self.get_baseline(sample.app_id, execution_state=sample.execution_state, conn=conn)

        if baseline is None or baseline.sample_count < 2:
            # Insufficient baseline history to determine anomaly
            return ResourceDeviationResult(
                app_id=sample.app_id,
                execution_state=sample.execution_state,
                is_anomalous=False,
                memory_deviation_factor=1.0,
                cpu_deviation_factor=1.0,
                process_deviation_factor=1.0,
                is_user_managed_protected=True,
                is_autonomous_throttling_allowed=False,
                is_autonomous_termination_allowed=False,
                rationale="Insufficient baseline history (sample count < 2); anomaly evaluation skipped.",
                scan_proves_safe=False,
            )

        # Compute deviation factors
        mem_factor = (
            sample.memory_rss_bytes / baseline.avg_memory_rss_bytes
            if baseline.avg_memory_rss_bytes > 0
            else 1.0
        )
        cpu_factor = (
            sample.cpu_percent / baseline.avg_cpu_percent
            if baseline.avg_cpu_percent > 0.0
            else 1.0
        )
        proc_factor = (
            sample.process_count / baseline.avg_process_count
            if baseline.avg_process_count > 0.0
            else 1.0
        )

        is_anomalous = (
            mem_factor >= memory_threshold_factor
            or cpu_factor >= cpu_threshold_factor
        )

        is_protected = baseline.is_user_managed_protected

        if is_anomalous:
            reasons = []
            if mem_factor >= memory_threshold_factor:
                reasons.append(f"Memory RSS ({sample.memory_rss_bytes / (1024*1024):.1f} MB) is {mem_factor:.1f}x baseline ({baseline.avg_memory_rss_bytes / (1024*1024):.1f} MB)")
            if cpu_factor >= cpu_threshold_factor:
                reasons.append(f"CPU utilization ({sample.cpu_percent:.1f}%) is {cpu_factor:.1f}x baseline ({baseline.avg_cpu_percent:.1f}%)")

            joined_reasons = "; ".join(reasons)
            if is_protected:
                rationale = (
                    f"Resource anomaly detected for USER_MANAGED application '{sample.app_id}': {joined_reasons}. "
                    "In accordance with charter invariant SC-02, autonomous throttling or process termination is strictly "
                    "prohibited without explicit human authorization."
                )
            else:
                rationale = (
                    f"Resource anomaly detected for SYSTEM_MANAGED application '{sample.app_id}': {joined_reasons}. "
                    "System policy governance applies."
                )
        else:
            rationale = (
                f"Application '{sample.app_id}' resource consumption is within normal operating envelope "
                f"(Mem: {mem_factor:.2f}x, CPU: {cpu_factor:.2f}x)."
            )

        return ResourceDeviationResult(
            app_id=sample.app_id,
            execution_state=sample.execution_state,
            is_anomalous=is_anomalous,
            memory_deviation_factor=mem_factor,
            cpu_deviation_factor=cpu_factor,
            process_deviation_factor=proc_factor,
            is_user_managed_protected=is_protected,
            is_autonomous_throttling_allowed=False if is_protected else is_anomalous,
            is_autonomous_termination_allowed=False,  # Autonomous termination is always prohibited for safety
            rationale=rationale,
            scan_proves_safe=False,
        )

    def generate_mock_baselines(
        self,
        device_id: str = "default",
    ) -> Tuple[List[ApplicationResourceBaseline], List[ResourceDeviationResult]]:
        """Generate deterministic mock application resource baselines for testing and demonstration."""
        now_iso = datetime.now(timezone.utc).isoformat()
        first_iso = "2026-11-20T00:00:00Z"

        chrome_urn = f"urn:system_mind:app:{device_id}:com.google.Chrome"
        safari_urn = f"urn:system_mind:app:{device_id}:com.apple.Safari"
        rg_urn = f"urn:system_mind:app:{device_id}:com.homebrew.ripgrep"

        baselines = [
            # Google Chrome (Active)
            ApplicationResourceBaseline(
                baseline_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=chrome_urn,
                app_id="com.google.Chrome",
                execution_state=ExecutionState.ACTIVE,
                sample_count=120,
                observation_window_seconds=86400.0,
                avg_memory_rss_bytes=480000000,      # 480 MB
                peak_memory_rss_bytes=1450000000,    # 1.45 GB
                min_memory_rss_bytes=180000000,      # 180 MB
                avg_memory_vms_bytes=3800000000,     # 3.8 GB
                avg_cpu_percent=8.5,
                peak_cpu_percent=45.2,
                avg_process_count=8.4,
                peak_process_count=18,
                avg_thread_count=32.0,
                is_user_managed_protected=True,
                first_sampled_at=first_iso,
                last_sampled_at=now_iso,
                scan_proves_safe=False,
            ),
            # Google Chrome (Idle)
            ApplicationResourceBaseline(
                baseline_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=chrome_urn,
                app_id="com.google.Chrome",
                execution_state=ExecutionState.IDLE,
                sample_count=240,
                observation_window_seconds=86400.0,
                avg_memory_rss_bytes=220000000,      # 220 MB
                peak_memory_rss_bytes=350000000,     # 350 MB
                min_memory_rss_bytes=150000000,      # 150 MB
                avg_memory_vms_bytes=2500000000,
                avg_cpu_percent=0.8,
                peak_cpu_percent=4.5,
                avg_process_count=6.0,
                peak_process_count=10,
                avg_thread_count=24.0,
                is_user_managed_protected=True,
                first_sampled_at=first_iso,
                last_sampled_at=now_iso,
                scan_proves_safe=False,
            ),
            # Apple Safari (Active)
            ApplicationResourceBaseline(
                baseline_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=safari_urn,
                app_id="com.apple.Safari",
                execution_state=ExecutionState.ACTIVE,
                sample_count=95,
                observation_window_seconds=86400.0,
                avg_memory_rss_bytes=280000000,      # 280 MB
                peak_memory_rss_bytes=890000000,     # 890 MB
                min_memory_rss_bytes=120000000,      # 120 MB
                avg_memory_vms_bytes=2200000000,
                avg_cpu_percent=4.2,
                peak_cpu_percent=28.0,
                avg_process_count=4.1,
                peak_process_count=8,
                avg_thread_count=18.5,
                is_user_managed_protected=False,     # System core
                first_sampled_at=first_iso,
                last_sampled_at=now_iso,
                scan_proves_safe=False,
            ),
            # Ripgrep CLI (Peak)
            ApplicationResourceBaseline(
                baseline_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=rg_urn,
                app_id="com.homebrew.ripgrep",
                execution_state=ExecutionState.PEAK,
                sample_count=45,
                observation_window_seconds=3600.0,
                avg_memory_rss_bytes=35000000,       # 35 MB
                peak_memory_rss_bytes=78000000,      # 78 MB
                min_memory_rss_bytes=12000000,       # 12 MB
                avg_memory_vms_bytes=120000000,
                avg_cpu_percent=92.0,
                peak_cpu_percent=99.5,
                avg_process_count=1.0,
                peak_process_count=1,
                avg_thread_count=8.0,
                is_user_managed_protected=True,      # User developer tool
                first_sampled_at=first_iso,
                last_sampled_at=now_iso,
                scan_proves_safe=False,
            ),
        ]

        # Mock deviation evaluation
        deviation = ResourceDeviationResult(
            app_id="com.google.Chrome",
            execution_state=ExecutionState.ACTIVE,
            is_anomalous=True,
            memory_deviation_factor=3.1,
            cpu_deviation_factor=1.2,
            process_deviation_factor=2.0,
            is_user_managed_protected=True,
            is_autonomous_throttling_allowed=False,
            is_autonomous_termination_allowed=False,
            rationale=(
                "Resource anomaly detected for USER_MANAGED application 'com.google.Chrome': "
                "Memory RSS (1488.0 MB) is 3.1x baseline (480.0 MB). In accordance with charter invariant "
                "SC-02, autonomous throttling or process termination is strictly prohibited without explicit human authorization."
            ),
            scan_proves_safe=False,
        )

        return baselines, [deviation]
