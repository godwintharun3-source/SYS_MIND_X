"""SYSTEM MIND X — Application Behaviour Baseline Records Engine.

Day 103: Create application behaviour baseline records.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.

Invariants:
- INV-BEHAV-01: Comprehensive Multi-Facet Behavioral Modeling (spawning, network, filesystem, lifecycle, privileges).
- INV-BEHAV-02: Baseline Lifecycle State Machine (LEARNING, ESTABLISHED, FROZEN, DRIFTING, RETIRED).
- INV-BEHAV-03: Component Ownership Sovereignty Protection (SC-02: user baselines protected from autonomous mutation).
- INV-BEHAV-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-BEHAV-05: Non-Surveillance Privacy Boundary (SC-04: coarse metadata only, no memory, document, or packet inspection).
- INV-BEHAV-06: Zero Ambient Shell Authority (SC-01: pure Python telemetry ingestion and statistics).
- INV-BEHAV-07: Deterministic Behavioral Fingerprinting (reproducible SHA-256 digest over normalized facets).
- INV-BEHAV-08: Relational Referential Integrity & Cascade (foreign key to application_profiles with ON DELETE CASCADE).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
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
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.behaviour_baseline")


class BaselineLifecycleState(str, Enum):
    """Lifecycle progression states for an application behavior baseline."""

    LEARNING = "LEARNING"          # Initial sampling window gathering observations
    ESTABLISHED = "ESTABLISHED"    # Statistically confident baseline representing steady-state
    FROZEN = "FROZEN"              # Explicitly locked and sealed by user or policy
    DRIFTING = "DRIFTING"          # Significant observed deviation flagged for review
    RETIRED = "RETIRED"            # Application decommissioned or overhauled


class NetworkScope(str, Enum):
    """Categorical classification of application network communication scope."""

    NETWORK_ISOLATED = "NETWORK_ISOLATED"  # No socket communication observed or expected
    LOOPBACK_ONLY = "LOOPBACK_ONLY"        # Communication strictly restricted to 127.0.0.1 / ::1
    OUTBOUND_CLIENT = "OUTBOUND_CLIENT"    # Standard client-side outbound HTTP/HTTPS/SSH connections
    LISTEN_INBOUND = "LISTEN_INBOUND"      # Binds to non-loopback ports accepting inbound connections
    HYBRID = "HYBRID"                      # Both inbound server listener and outbound client sockets


class LifecycleType(str, Enum):
    """Categorical operational execution pattern."""

    INTERACTIVE_GUI = "INTERACTIVE_GUI"    # User-facing windowed desktop application
    DAEMON_BACKGROUND = "DAEMON_BACKGROUND" # Persistent background service managed by supervisor
    EPHEMERAL_CLI = "EPHEMERAL_CLI"        # Short-lived command-line tool or compiler run
    SCHEDULED_TASK = "SCHEDULED_TASK"      # Periodic cron or launchd timer task
    HELPER_UTILITY = "HELPER_UTILITY"      # Subordinate renderer or worker process


class ObservationType(str, Enum):
    """Types of empirical runtime behavior observations."""

    PROCESS_SPAWN = "PROCESS_SPAWN"
    NETWORK_SOCKET = "NETWORK_SOCKET"
    FILESYSTEM_ACCESS = "FILESYSTEM_ACCESS"
    LIFECYCLE_EVENT = "LIFECYCLE_EVENT"
    ENTITLEMENT_EXERCISED = "ENTITLEMENT_EXERCISED"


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
                f"Privacy Boundary Violation (SC-04): Behavioral telemetry targeting "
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
                f"Privacy Boundary Violation (SC-04): Behavioral telemetry targeting "
                f"private credentials or keys is strictly prohibited: '{path}'"
            )

    # Reject document file extensions
    doc_extensions = (".docx", ".pdf", ".pages", ".xlsx", ".pptx", ".key", ".txt", ".rtf")
    if norm_path.endswith(doc_extensions):
        raise ValueError(
            f"Privacy Boundary Violation (SC-04): Behavioral telemetry targeting "
            f"user document formats is strictly prohibited: '{path}'"
        )


@dataclass(frozen=True)
class ProcessSpawningBaseline:
    """Empirical process hierarchy and child spawning baseline facet."""

    typical_process_roles: List[str] = field(default_factory=list)
    max_process_depth: int = 1
    expected_child_binaries: List[str] = field(default_factory=list)
    spawns_interactive_shells: bool = False
    spawns_interpreters: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert facet to serializable dictionary."""
        return {
            "typical_process_roles": list(self.typical_process_roles),
            "max_process_depth": self.max_process_depth,
            "expected_child_binaries": list(self.expected_child_binaries),
            "spawns_interactive_shells": self.spawns_interactive_shells,
            "spawns_interpreters": self.spawns_interpreters,
        }


@dataclass(frozen=True)
class NetworkActivityBaseline:
    """Empirical network activity baseline facet."""

    network_scope: NetworkScope = NetworkScope.NETWORK_ISOLATED
    standard_ports: List[int] = field(default_factory=list)
    uses_dns: bool = False
    transfers_data: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert facet to serializable dictionary."""
        return {
            "network_scope": self.network_scope.value,
            "standard_ports": list(self.standard_ports),
            "uses_dns": self.uses_dns,
            "transfers_data": self.transfers_data,
        }


@dataclass(frozen=True)
class FilesystemInteractionBaseline:
    """Empirical structural filesystem interaction baseline facet."""

    allowed_write_locations: List[str] = field(default_factory=list)
    expected_temporary_dirs: List[str] = field(default_factory=list)
    monitors_filesystem: bool = False

    def __post_init__(self) -> None:
        """Validate paths against privacy boundary."""
        for path in self.allowed_write_locations:
            validate_privacy_boundary(path)
        for path in self.expected_temporary_dirs:
            validate_privacy_boundary(path)

    def to_dict(self) -> Dict[str, Any]:
        """Convert facet to serializable dictionary."""
        return {
            "allowed_write_locations": list(self.allowed_write_locations),
            "expected_temporary_dirs": list(self.expected_temporary_dirs),
            "monitors_filesystem": self.monitors_filesystem,
        }


@dataclass(frozen=True)
class ExecutionLifecycleBaseline:
    """Empirical execution lifecycle baseline facet."""

    lifecycle_type: LifecycleType = LifecycleType.INTERACTIVE_GUI
    typical_session_duration_sec: float = 0.0
    clean_exit_rate: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        """Convert facet to serializable dictionary."""
        return {
            "lifecycle_type": self.lifecycle_type.value,
            "typical_session_duration_sec": self.typical_session_duration_sec,
            "clean_exit_rate": self.clean_exit_rate,
        }


@dataclass(frozen=True)
class PrivilegeBaseline:
    """Empirical entitlement and TCC privilege baseline facet."""

    active_entitlements: List[str] = field(default_factory=list)
    active_tcc_services: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert facet to serializable dictionary."""
        return {
            "active_entitlements": list(self.active_entitlements),
            "active_tcc_services": list(self.active_tcc_services),
        }


def compute_behavior_fingerprint(
    spawning: ProcessSpawningBaseline,
    network: NetworkActivityBaseline,
    filesystem: FilesystemInteractionBaseline,
    execution: ExecutionLifecycleBaseline,
    privilege: PrivilegeBaseline,
) -> str:
    """Compute deterministic SHA-256 fingerprint over normalized behavioral facets."""
    normalized = {
        "spawning": {
            "typical_process_roles": sorted(spawning.typical_process_roles),
            "max_process_depth": spawning.max_process_depth,
            "expected_child_binaries": sorted(spawning.expected_child_binaries),
            "spawns_interactive_shells": spawning.spawns_interactive_shells,
            "spawns_interpreters": spawning.spawns_interpreters,
        },
        "network": {
            "network_scope": network.network_scope.value,
            "standard_ports": sorted(network.standard_ports),
            "uses_dns": network.uses_dns,
            "transfers_data": network.transfers_data,
        },
        "filesystem": {
            "allowed_write_locations": sorted(filesystem.allowed_write_locations),
            "expected_temporary_dirs": sorted(filesystem.expected_temporary_dirs),
            "monitors_filesystem": filesystem.monitors_filesystem,
        },
        "execution": {
            "lifecycle_type": execution.lifecycle_type.value,
            "typical_session_duration_sec": round(execution.typical_session_duration_sec, 2),
            "clean_exit_rate": round(execution.clean_exit_rate, 4),
        },
        "privilege": {
            "active_entitlements": sorted(privilege.active_entitlements),
            "active_tcc_services": sorted(privilege.active_tcc_services),
        },
    }
    raw = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class ApplicationBehaviourBaseline:
    """Strongly typed multi-facet empirical behavior baseline record."""

    baseline_id: str
    device_id: str
    profile_urn: str
    app_id: str
    lifecycle_state: BaselineLifecycleState
    sample_count: int
    observation_window_seconds: float
    confidence_score: float
    spawning: ProcessSpawningBaseline
    network: NetworkActivityBaseline
    filesystem: FilesystemInteractionBaseline
    execution: ExecutionLifecycleBaseline
    privilege: PrivilegeBaseline
    behavior_fingerprint: str
    is_user_managed_protected: bool
    is_autonomous_mutation_allowed: bool = False
    scan_proves_safe: bool = False
    created_at: str = ""
    updated_at: str = ""
    provenance_source: str = "empirical_observation"

    def __post_init__(self) -> None:
        """Enforce safety invariants at model boundary."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Universal Safety Invariant Violation (SC-03): scan_proves_safe must be False. "
                "Establishing an application behavior baseline records empirical operational characteristics, "
                "never code safety, benign execution, or immunity from vulnerability."
            )
        if self.is_autonomous_mutation_allowed is not False:
            raise ValueError(
                "Component Ownership Violation (SC-02): is_autonomous_mutation_allowed must be False. "
                "Autonomous agents are strictly barred from modifying, mutating, or bypassing user baselines."
            )

    def to_dict(self) -> Dict[str, Any]:
        """Convert baseline record to dictionary."""
        return {
            "baseline_id": self.baseline_id,
            "device_id": self.device_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "lifecycle_state": self.lifecycle_state.value,
            "sample_count": self.sample_count,
            "observation_window_seconds": self.observation_window_seconds,
            "confidence_score": self.confidence_score,
            "spawning": self.spawning.to_dict(),
            "network": self.network.to_dict(),
            "filesystem": self.filesystem.to_dict(),
            "execution": self.execution.to_dict(),
            "privilege": self.privilege.to_dict(),
            "behavior_fingerprint": self.behavior_fingerprint,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": self.is_autonomous_mutation_allowed,
            "scan_proves_safe": self.scan_proves_safe,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance_source": self.provenance_source,
        }


@dataclass(frozen=True)
class BehaviourObservationInput:
    """Telemetry observation event representing an instantaneous empirical behavior sample."""

    profile_urn: str
    app_id: str
    observation_type: ObservationType
    observed_value: str
    process_role: Optional[str] = None
    target_path: Optional[str] = None
    network_endpoint: Optional[str] = None
    timestamp: Optional[str] = None

    def __post_init__(self) -> None:
        """Validate paths if target_path is specified."""
        if self.target_path:
            validate_privacy_boundary(self.target_path)

    def to_dict(self) -> Dict[str, Any]:
        """Convert observation to dictionary."""
        return {
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "observation_type": self.observation_type.value,
            "observed_value": self.observed_value,
            "process_role": self.process_role,
            "target_path": self.target_path,
            "network_endpoint": self.network_endpoint,
            "timestamp": self.timestamp or datetime.now(timezone.utc).isoformat(),
        }


class ApplicationBehaviourBaselineManager:
    """Manager for application behavior baseline records and empirical observation ingestion."""

    @staticmethod
    def save_baseline(conn: sqlite3.Connection, baseline: ApplicationBehaviourBaseline) -> None:
        """Persist or update an application behavior baseline in the database."""
        query = """
        INSERT INTO application_behaviour_baselines (
            baseline_id, device_id, profile_urn, app_id, lifecycle_state,
            sample_count, observation_window_seconds, confidence_score,
            typical_process_roles, max_process_depth, expected_child_binaries,
            spawns_interactive_shells, spawns_interpreters, network_scope,
            standard_ports, allowed_write_locations, expected_temporary_dirs,
            monitors_filesystem, lifecycle_type, typical_session_duration_sec,
            clean_exit_rate, active_entitlements, active_tcc_services,
            behavior_fingerprint, is_user_managed_protected, is_autonomous_mutation_allowed,
            scan_proves_safe, created_at, updated_at, provenance_source
        ) VALUES (
            ?, ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?
        )
        ON CONFLICT(profile_urn) DO UPDATE SET
            lifecycle_state = excluded.lifecycle_state,
            sample_count = excluded.sample_count,
            observation_window_seconds = excluded.observation_window_seconds,
            confidence_score = excluded.confidence_score,
            typical_process_roles = excluded.typical_process_roles,
            max_process_depth = excluded.max_process_depth,
            expected_child_binaries = excluded.expected_child_binaries,
            spawns_interactive_shells = excluded.spawns_interactive_shells,
            spawns_interpreters = excluded.spawns_interpreters,
            network_scope = excluded.network_scope,
            standard_ports = excluded.standard_ports,
            allowed_write_locations = excluded.allowed_write_locations,
            expected_temporary_dirs = excluded.expected_temporary_dirs,
            monitors_filesystem = excluded.monitors_filesystem,
            lifecycle_type = excluded.lifecycle_type,
            typical_session_duration_sec = excluded.typical_session_duration_sec,
            clean_exit_rate = excluded.clean_exit_rate,
            active_entitlements = excluded.active_entitlements,
            active_tcc_services = excluded.active_tcc_services,
            behavior_fingerprint = excluded.behavior_fingerprint,
            updated_at = excluded.updated_at
        WHERE application_behaviour_baselines.is_user_managed_protected = 0 
           OR application_behaviour_baselines.lifecycle_state != 'FROZEN';
        """
        cursor = conn.cursor()
        cursor.execute(
            query,
            (
                baseline.baseline_id,
                baseline.device_id,
                baseline.profile_urn,
                baseline.app_id,
                baseline.lifecycle_state.value,
                baseline.sample_count,
                baseline.observation_window_seconds,
                baseline.confidence_score,
                json.dumps(baseline.spawning.typical_process_roles),
                baseline.spawning.max_process_depth,
                json.dumps(baseline.spawning.expected_child_binaries),
                1 if baseline.spawning.spawns_interactive_shells else 0,
                1 if baseline.spawning.spawns_interpreters else 0,
                baseline.network.network_scope.value,
                json.dumps(baseline.network.standard_ports),
                json.dumps(baseline.filesystem.allowed_write_locations),
                json.dumps(baseline.filesystem.expected_temporary_dirs),
                1 if baseline.filesystem.monitors_filesystem else 0,
                baseline.execution.lifecycle_type.value,
                baseline.execution.typical_session_duration_sec,
                baseline.execution.clean_exit_rate,
                json.dumps(baseline.privilege.active_entitlements),
                json.dumps(baseline.privilege.active_tcc_services),
                baseline.behavior_fingerprint,
                1 if baseline.is_user_managed_protected else 0,
                0,  # is_autonomous_mutation_allowed = 0
                0,  # scan_proves_safe = 0
                baseline.created_at,
                baseline.updated_at,
                baseline.provenance_source,
            ),
        )
        conn.commit()

    @staticmethod
    def get_baseline(conn: sqlite3.Connection, profile_urn: str) -> Optional[ApplicationBehaviourBaseline]:
        """Fetch an application behavior baseline by profile URN."""
        query = """
        SELECT
            baseline_id, device_id, profile_urn, app_id, lifecycle_state,
            sample_count, observation_window_seconds, confidence_score,
            typical_process_roles, max_process_depth, expected_child_binaries,
            spawns_interactive_shells, spawns_interpreters, network_scope,
            standard_ports, allowed_write_locations, expected_temporary_dirs,
            monitors_filesystem, lifecycle_type, typical_session_duration_sec,
            clean_exit_rate, active_entitlements, active_tcc_services,
            behavior_fingerprint, is_user_managed_protected, is_autonomous_mutation_allowed,
            scan_proves_safe, created_at, updated_at, provenance_source
        FROM application_behaviour_baselines
        WHERE profile_urn = ?;
        """
        cursor = conn.cursor()
        cursor.execute(query, (profile_urn,))
        row = cursor.fetchone()
        if not row:
            return None

        spawning = ProcessSpawningBaseline(
            typical_process_roles=json.loads(row[8]),
            max_process_depth=row[9],
            expected_child_binaries=json.loads(row[10]),
            spawns_interactive_shells=bool(row[11]),
            spawns_interpreters=bool(row[12]),
        )
        network = NetworkActivityBaseline(
            network_scope=NetworkScope(row[13]),
            standard_ports=json.loads(row[14]),
            uses_dns=bool(row[14] and len(json.loads(row[14])) > 0),
            transfers_data=row[13] in ("OUTBOUND_CLIENT", "LISTEN_INBOUND", "HYBRID"),
        )
        filesystem = FilesystemInteractionBaseline(
            allowed_write_locations=json.loads(row[15]),
            expected_temporary_dirs=json.loads(row[16]),
            monitors_filesystem=bool(row[17]),
        )
        execution = ExecutionLifecycleBaseline(
            lifecycle_type=LifecycleType(row[18]),
            typical_session_duration_sec=row[19],
            clean_exit_rate=row[20],
        )
        privilege = PrivilegeBaseline(
            active_entitlements=json.loads(row[21]),
            active_tcc_services=json.loads(row[22]),
        )

        return ApplicationBehaviourBaseline(
            baseline_id=row[0],
            device_id=row[1],
            profile_urn=row[2],
            app_id=row[3],
            lifecycle_state=BaselineLifecycleState(row[4]),
            sample_count=row[5],
            observation_window_seconds=row[6],
            confidence_score=row[7],
            spawning=spawning,
            network=network,
            filesystem=filesystem,
            execution=execution,
            privilege=privilege,
            behavior_fingerprint=row[23],
            is_user_managed_protected=bool(row[24]),
            is_autonomous_mutation_allowed=bool(row[25]),
            scan_proves_safe=bool(row[26]),
            created_at=row[27],
            updated_at=row[28],
            provenance_source=row[29],
        )

    @staticmethod
    def list_baselines(conn: sqlite3.Connection) -> List[ApplicationBehaviourBaseline]:
        """Fetch all application behavior baselines."""
        query = "SELECT profile_urn FROM application_behaviour_baselines ORDER BY app_id;"
        cursor = conn.cursor()
        cursor.execute(query)
        rows = cursor.fetchall()
        result: List[ApplicationBehaviourBaseline] = []
        for r in rows:
            base = ApplicationBehaviourBaselineManager.get_baseline(conn, r[0])
            if base:
                result.append(base)
        return result

    @staticmethod
    def record_observation(
        conn: sqlite3.Connection,
        obs: BehaviourObservationInput,
        is_user_managed: bool = True,
    ) -> str:
        """Record an empirical behavioral observation for an application."""
        obs_id = f"obs_{uuid.uuid4().hex[:16]}"
        now_iso = obs.timestamp or datetime.now(timezone.utc).isoformat()

        query = """
        INSERT INTO application_behaviour_observations (
            observation_id, profile_urn, app_id, observation_type,
            observed_value, process_role, target_path, network_endpoint,
            timestamp, is_user_managed_protected, is_autonomous_mutation_allowed,
            scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0);
        """
        cursor = conn.cursor()
        cursor.execute(
            query,
            (
                obs_id,
                obs.profile_urn,
                obs.app_id,
                obs.observation_type.value,
                obs.observed_value,
                obs.process_role,
                obs.target_path,
                obs.network_endpoint,
                now_iso,
                1 if is_user_managed else 0,
            ),
        )
        conn.commit()
        return obs_id

    @staticmethod
    def get_observations(
        conn: sqlite3.Connection,
        profile_urn: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Retrieve recent empirical observations for an application."""
        query = """
        SELECT
            observation_id, profile_urn, app_id, observation_type,
            observed_value, process_role, target_path, network_endpoint,
            timestamp
        FROM application_behaviour_observations
        WHERE profile_urn = ?
        ORDER BY timestamp DESC
        LIMIT ?;
        """
        cursor = conn.cursor()
        cursor.execute(query, (profile_urn, limit))
        rows = cursor.fetchall()
        observations: List[Dict[str, Any]] = []
        for r in rows:
            observations.append({
                "observation_id": r[0],
                "profile_urn": r[1],
                "app_id": r[2],
                "observation_type": r[3],
                "observed_value": r[4],
                "process_role": r[5],
                "target_path": r[6],
                "network_endpoint": r[7],
                "timestamp": r[8],
                "scan_proves_safe": False,
            })
        return observations

    @staticmethod
    def get_behaviour_summary(conn: sqlite3.Connection, profile_urn: str) -> Optional[Dict[str, Any]]:
        """Get summarized behavioral metrics from the view v_application_behaviour_summary."""
        query = "SELECT * FROM v_application_behaviour_summary WHERE profile_urn = ?;"
        cursor = conn.cursor()
        cursor.execute(query, (profile_urn,))
        row = cursor.fetchone()
        if not row:
            return None

        col_names = [d[0] for d in cursor.description]
        return dict(zip(col_names, row))

    @staticmethod
    def freeze_baseline(conn: sqlite3.Connection, profile_urn: str) -> Optional[ApplicationBehaviourBaseline]:
        """Freeze a baseline to prevent any further autonomous mutations."""
        query = """
        UPDATE application_behaviour_baselines
        SET lifecycle_state = 'FROZEN',
            updated_at = ?
        WHERE profile_urn = ?;
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        cursor = conn.cursor()
        cursor.execute(query, (now_iso, profile_urn))
        conn.commit()
        return ApplicationBehaviourBaselineManager.get_baseline(conn, profile_urn)

    @staticmethod
    def transition_lifecycle_state(
        conn: sqlite3.Connection,
        profile_urn: str,
        new_state: BaselineLifecycleState,
    ) -> Optional[ApplicationBehaviourBaseline]:
        """Transition baseline lifecycle state (e.g. LEARNING -> ESTABLISHED)."""
        query = """
        UPDATE application_behaviour_baselines
        SET lifecycle_state = ?,
            updated_at = ?
        WHERE profile_urn = ?;
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        cursor = conn.cursor()
        cursor.execute(query, (new_state.value, now_iso, profile_urn))
        conn.commit()
        return ApplicationBehaviourBaselineManager.get_baseline(conn, profile_urn)

    @staticmethod
    def evaluate_baseline_protection(
        profile_urn: str,
        ownership: ComponentOwnership,
    ) -> Dict[str, Any]:
        """Evaluate baseline modification protection under SC-02 sovereignty rules."""
        is_user_managed = ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        return {
            "profile_urn": profile_urn,
            "ownership": ownership.value,
            "is_user_managed_protected": is_user_managed,
            "is_autonomous_mutation_allowed": False,
            "sovereignty_verdict": (
                "PROTECTED_USER_SOVEREIGNTY" if is_user_managed else "SYSTEM_CONTROLLED"
            ),
            "enforcement_rule": (
                "Autonomous behavioral baseline deletion, relaxation, or unauthorized mutation "
                "is strictly barred by component ownership policy SC-02"
            ),
            "scan_proves_safe": False,
        }

    @staticmethod
    def generate_mock_baselines() -> List[ApplicationBehaviourBaseline]:
        """Generate deterministic, representative mock behavior baselines for testing."""
        now_iso = "2026-11-25T13:00:00+00:00"

        # 1. VS Code (Developer IDE)
        vscode_spawning = ProcessSpawningBaseline(
            typical_process_roles=["MAIN_EXECUTABLE", "HELPER", "RENDERER", "WORKER"],
            max_process_depth=3,
            expected_child_binaries=["git", "node", "rg", "zsh", "bash"],
            spawns_interactive_shells=True,
            spawns_interpreters=True,
        )
        vscode_net = NetworkActivityBaseline(
            network_scope=NetworkScope.HYBRID,
            standard_ports=[80, 443, 3000, 8080],
            uses_dns=True,
            transfers_data=True,
        )
        vscode_fs = FilesystemInteractionBaseline(
            allowed_write_locations=[
                "~/Library/Application Support/Code",
                "~/Library/Caches/com.microsoft.VSCode",
                "/tmp",
            ],
            expected_temporary_dirs=["/var/folders/*"],
            monitors_filesystem=True,
        )
        vscode_exec = ExecutionLifecycleBaseline(
            lifecycle_type=LifecycleType.INTERACTIVE_GUI,
            typical_session_duration_sec=14400.0,
            clean_exit_rate=0.99,
        )
        vscode_priv = PrivilegeBaseline(
            active_entitlements=["com.apple.security.cs.allow-jit"],
            active_tcc_services=["kTCCServiceAccessibility"],
        )
        vscode_fp = compute_behavior_fingerprint(
            vscode_spawning, vscode_net, vscode_fs, vscode_exec, vscode_priv
        )
        vscode_base = ApplicationBehaviourBaseline(
            baseline_id="base_behav_vscode",
            device_id="dev_m1_local",
            profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
            app_id="com.microsoft.VSCode",
            lifecycle_state=BaselineLifecycleState.ESTABLISHED,
            sample_count=250,
            observation_window_seconds=864000.0,
            confidence_score=0.95,
            spawning=vscode_spawning,
            network=vscode_net,
            filesystem=vscode_fs,
            execution=vscode_exec,
            privilege=vscode_priv,
            behavior_fingerprint=vscode_fp,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now_iso,
            updated_at=now_iso,
            provenance_source="mock_telemetry_generator",
        )

        # 2. Google Chrome (Web Browser)
        chrome_spawning = ProcessSpawningBaseline(
            typical_process_roles=["MAIN_EXECUTABLE", "RENDERER", "HELPER", "GPU_PROCESS"],
            max_process_depth=2,
            expected_child_binaries=["Google Chrome Helper"],
            spawns_interactive_shells=False,
            spawns_interpreters=False,
        )
        chrome_net = NetworkActivityBaseline(
            network_scope=NetworkScope.OUTBOUND_CLIENT,
            standard_ports=[80, 443, 8080],
            uses_dns=True,
            transfers_data=True,
        )
        chrome_fs = FilesystemInteractionBaseline(
            allowed_write_locations=[
                "~/Library/Application Support/Google/Chrome",
                "~/Library/Caches/Google/Chrome",
            ],
            expected_temporary_dirs=["/var/folders/*"],
            monitors_filesystem=False,
        )
        chrome_exec = ExecutionLifecycleBaseline(
            lifecycle_type=LifecycleType.INTERACTIVE_GUI,
            typical_session_duration_sec=18000.0,
            clean_exit_rate=0.98,
        )
        chrome_priv = PrivilegeBaseline(
            active_entitlements=["com.apple.security.cs.allow-jit"],
            active_tcc_services=["kTCCServiceCamera", "kTCCServiceMicrophone"],
        )
        chrome_fp = compute_behavior_fingerprint(
            chrome_spawning, chrome_net, chrome_fs, chrome_exec, chrome_priv
        )
        chrome_base = ApplicationBehaviourBaseline(
            baseline_id="base_behav_chrome",
            device_id="dev_m1_local",
            profile_urn="urn:system_mind:app:default:com.google.Chrome",
            app_id="com.google.Chrome",
            lifecycle_state=BaselineLifecycleState.ESTABLISHED,
            sample_count=420,
            observation_window_seconds=1200000.0,
            confidence_score=0.98,
            spawning=chrome_spawning,
            network=chrome_net,
            filesystem=chrome_fs,
            execution=chrome_exec,
            privilege=chrome_priv,
            behavior_fingerprint=chrome_fp,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now_iso,
            updated_at=now_iso,
            provenance_source="mock_telemetry_generator",
        )

        # 3. Apple Calculator (Isolated Utility)
        calc_spawning = ProcessSpawningBaseline(
            typical_process_roles=["MAIN_EXECUTABLE"],
            max_process_depth=1,
            expected_child_binaries=[],
            spawns_interactive_shells=False,
            spawns_interpreters=False,
        )
        calc_net = NetworkActivityBaseline(
            network_scope=NetworkScope.NETWORK_ISOLATED,
            standard_ports=[],
            uses_dns=False,
            transfers_data=False,
        )
        calc_fs = FilesystemInteractionBaseline(
            allowed_write_locations=["~/Library/Containers/com.apple.calculator"],
            expected_temporary_dirs=[],
            monitors_filesystem=False,
        )
        calc_exec = ExecutionLifecycleBaseline(
            lifecycle_type=LifecycleType.INTERACTIVE_GUI,
            typical_session_duration_sec=120.0,
            clean_exit_rate=1.0,
        )
        calc_priv = PrivilegeBaseline(
            active_entitlements=["com.apple.security.app-sandbox"],
            active_tcc_services=[],
        )
        calc_fp = compute_behavior_fingerprint(
            calc_spawning, calc_net, calc_fs, calc_exec, calc_priv
        )
        calc_base = ApplicationBehaviourBaseline(
            baseline_id="base_behav_calc",
            device_id="dev_m1_local",
            profile_urn="urn:system_mind:app:default:com.apple.calculator",
            app_id="com.apple.calculator",
            lifecycle_state=BaselineLifecycleState.FROZEN,
            sample_count=85,
            observation_window_seconds=432000.0,
            confidence_score=0.99,
            spawning=calc_spawning,
            network=calc_net,
            filesystem=calc_fs,
            execution=calc_exec,
            privilege=calc_priv,
            behavior_fingerprint=calc_fp,
            is_user_managed_protected=False,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now_iso,
            updated_at=now_iso,
            provenance_source="mock_telemetry_generator",
        )

        # 4. Cargo CLI (Developer Build Tool)
        cargo_spawning = ProcessSpawningBaseline(
            typical_process_roles=["MAIN_EXECUTABLE", "WORKER"],
            max_process_depth=2,
            expected_child_binaries=["rustc", "git", "sh"],
            spawns_interactive_shells=False,
            spawns_interpreters=False,
        )
        cargo_net = NetworkActivityBaseline(
            network_scope=NetworkScope.OUTBOUND_CLIENT,
            standard_ports=[80, 443],
            uses_dns=True,
            transfers_data=True,
        )
        cargo_fs = FilesystemInteractionBaseline(
            allowed_write_locations=["~/.cargo", "/tmp"],
            expected_temporary_dirs=["/tmp/*"],
            monitors_filesystem=False,
        )
        cargo_exec = ExecutionLifecycleBaseline(
            lifecycle_type=LifecycleType.EPHEMERAL_CLI,
            typical_session_duration_sec=15.0,
            clean_exit_rate=0.96,
        )
        cargo_priv = PrivilegeBaseline(
            active_entitlements=[],
            active_tcc_services=[],
        )
        cargo_fp = compute_behavior_fingerprint(
            cargo_spawning, cargo_net, cargo_fs, cargo_exec, cargo_priv
        )
        cargo_base = ApplicationBehaviourBaseline(
            baseline_id="base_behav_cargo",
            device_id="dev_m1_local",
            profile_urn="urn:system_mind:app:default:cargo",
            app_id="cargo",
            lifecycle_state=BaselineLifecycleState.ESTABLISHED,
            sample_count=180,
            observation_window_seconds=600000.0,
            confidence_score=0.92,
            spawning=cargo_spawning,
            network=cargo_net,
            filesystem=cargo_fs,
            execution=cargo_exec,
            privilege=cargo_priv,
            behavior_fingerprint=cargo_fp,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            created_at=now_iso,
            updated_at=now_iso,
            provenance_source="mock_telemetry_generator",
        )

        return [vscode_base, chrome_base, calc_base, cargo_base]
