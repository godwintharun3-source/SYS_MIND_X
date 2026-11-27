"""SYSTEM MIND X — Application Behavioural Deviation Detection Engine.

Day 104: Detect deviations from baseline without automatically blocking benign changes.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.

Invariants:
- INV-DEV-01: Non-Disruptive Operational Guarantee (is_autonomous_blocking_allowed = False).
- INV-DEV-02: Component Ownership Sovereignty (SC-02: user apps protected from autonomous kill/throttle).
- INV-DEV-03: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-DEV-04: Non-Surveillance Privacy Boundary (SC-04: coarse metadata only, no memory or doc snooping).
- INV-DEV-05: Zero Ambient Shell Authority (SC-01: pure Python evaluation and parameterized SQL).
- INV-DEV-06: Multi-Facet Deviation Coverage (spawning, network, filesystem, lifecycle, privileges).
- INV-DEV-07: Benign Adaptation Classification (BENIGN_EXPANSION, UNUSUAL_DRIFT, SUSPICIOUS_ANOMALY).
- INV-DEV-08: Relational Integrity & Cascade (foreign key to application_profiles with ON DELETE CASCADE).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from system_mind.applications.behaviour_baseline import (
    ApplicationBehaviourBaseline,
    BaselineLifecycleState,
    BehaviourObservationInput,
    LifecycleType,
    NetworkScope,
    ObservationType,
    validate_privacy_boundary,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
)
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.behaviour_deviation")


class DeviationSeverity(str, Enum):
    """Categorical severity level of a detected behavioral deviation."""

    INFO = "INFO"          # Benign novelty, non-risky evolutionary drift
    LOW = "LOW"            # Minor variation within plausible operational parameters
    MEDIUM = "MEDIUM"      # Noticeable deviation warranting operator review
    HIGH = "HIGH"          # Significant security departure (non-blocking alert)
    CRITICAL = "CRITICAL"  # Severe boundary violation (urgent non-blocking alert)


class DeviationCategory(str, Enum):
    """Behavioral domain category in which deviation was observed."""

    PROCESS_SPAWNING = "PROCESS_SPAWNING"
    NETWORK_ACTIVITY = "NETWORK_ACTIVITY"
    FILESYSTEM_ACCESS = "FILESYSTEM_ACCESS"
    EXECUTION_LIFECYCLE = "EXECUTION_LIFECYCLE"
    PRIVILEGE_USE = "PRIVILEGE_USE"


class DeviationVerdict(str, Enum):
    """Triage categorization distinguishing benign evolution from suspicious anomalies."""

    BENIGN_EXPANSION = "BENIGN_EXPANSION"      # Legitimate feature addition or routine drift
    UNUSUAL_DRIFT = "UNUSUAL_DRIFT"            # Moderate behavioral divergence
    SUSPICIOUS_ANOMALY = "SUSPICIOUS_ANOMALY"  # Significant deviation contrary to expected role


@dataclass(frozen=True)
class BehaviourDeviationRecord:
    """Strongly typed record of an observed deviation from an established behavioral baseline."""

    deviation_id: str
    profile_urn: str
    app_id: str
    category: DeviationCategory
    severity: DeviationSeverity
    verdict: DeviationVerdict
    observed_value: str
    baseline_expectation: str
    anomaly_score: float
    is_benign_adaptation_candidate: bool
    is_user_managed_protected: bool
    is_autonomous_blocking_allowed: bool = False
    scan_proves_safe: bool = False
    detected_at: str = ""
    explanation: str = ""

    def __post_init__(self) -> None:
        """Enforce strict charter safety invariants at model boundary."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Universal Safety Invariant Violation (SC-03): scan_proves_safe must be False. "
                "Evaluating or detecting behavioral deviations records empirical variance, "
                "never that an application or change is benign, malware-free, or trustworthy."
            )
        if self.is_autonomous_blocking_allowed is not False:
            raise ValueError(
                "Non-Disruptive Constraint & Sovereignty Violation (SC-02 / INV-DEV-01): "
                "is_autonomous_blocking_allowed must be False. Autonomous agents are strictly barred "
                "from automatically killing, blocking, or throttling user applications."
            )
        if not (0.0 <= self.anomaly_score <= 1.0):
            raise ValueError(f"anomaly_score must be between 0.0 and 1.0, got: {self.anomaly_score}")

    def to_dict(self) -> Dict[str, Any]:
        """Convert deviation record to serializable dictionary."""
        return {
            "deviation_id": self.deviation_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "category": self.category.value,
            "severity": self.severity.value,
            "verdict": self.verdict.value,
            "observed_value": self.observed_value,
            "baseline_expectation": self.baseline_expectation,
            "anomaly_score": self.anomaly_score,
            "is_benign_adaptation_candidate": self.is_benign_adaptation_candidate,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_blocking_allowed": self.is_autonomous_blocking_allowed,
            "scan_proves_safe": self.scan_proves_safe,
            "detected_at": self.detected_at,
            "explanation": self.explanation,
        }


class ApplicationDeviationDetector:
    """Evaluates empirical runtime observations against established behavioral baselines."""

    @staticmethod
    def evaluate_observation(
        baseline: ApplicationBehaviourBaseline,
        observation: BehaviourObservationInput,
        is_user_managed: bool = True,
    ) -> Optional[BehaviourDeviationRecord]:
        """Compare a runtime observation against an established baseline and detect deviations.
        
        Guaranteed non-blocking: never halts or blocks the process.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        dev_id = f"dev_{uuid.uuid4().hex[:16]}"

        # 1. PROCESS_SPAWN
        if observation.observation_type == ObservationType.PROCESS_SPAWN:
            child_binary = observation.observed_value.strip()
            shell_names = {"sh", "bash", "zsh", "csh", "tcsh", "fish", "powershell"}
            interp_names = {"python", "python3", "node", "ruby", "perl", "php"}

            # Shell execution check
            if child_binary.lower() in shell_names and not baseline.spawning.spawns_interactive_shells:
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.PROCESS_SPAWNING,
                    severity=DeviationSeverity.HIGH,
                    verdict=DeviationVerdict.SUSPICIOUS_ANOMALY,
                    observed_value=child_binary,
                    baseline_expectation="spawns_interactive_shells=False",
                    anomaly_score=0.88,
                    is_benign_adaptation_candidate=False,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Application '{baseline.app_id}' spawned interactive shell '{child_binary}' "
                        f"which violates historical baseline constraint (spawns_interactive_shells=False). "
                        f"Non-blocking alert surfaced for review."
                    ),
                )

            # Interpreter check
            if child_binary.lower() in interp_names and not baseline.spawning.spawns_interpreters:
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.PROCESS_SPAWNING,
                    severity=DeviationSeverity.MEDIUM,
                    verdict=DeviationVerdict.UNUSUAL_DRIFT,
                    observed_value=child_binary,
                    baseline_expectation="spawns_interpreters=False",
                    anomaly_score=0.55,
                    is_benign_adaptation_candidate=True,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Application '{baseline.app_id}' spawned script interpreter '{child_binary}' "
                        f"for the first time. Possible developer extension or helper."
                    ),
                )

            # Novel child binary
            if child_binary not in baseline.spawning.expected_child_binaries:
                # If developer tool, likely benign extension
                if baseline.execution.lifecycle_type in (LifecycleType.INTERACTIVE_GUI, LifecycleType.EPHEMERAL_CLI):
                    return BehaviourDeviationRecord(
                        deviation_id=dev_id,
                        profile_urn=baseline.profile_urn,
                        app_id=baseline.app_id,
                        category=DeviationCategory.PROCESS_SPAWNING,
                        severity=DeviationSeverity.INFO,
                        verdict=DeviationVerdict.BENIGN_EXPANSION,
                        observed_value=child_binary,
                        baseline_expectation=f"expected_child_binaries={baseline.spawning.expected_child_binaries}",
                        anomaly_score=0.20,
                        is_benign_adaptation_candidate=True,
                        is_user_managed_protected=is_user_managed,
                        is_autonomous_blocking_allowed=False,
                        scan_proves_safe=False,
                        detected_at=now_iso,
                        explanation=(
                            f"Application '{baseline.app_id}' spawned novel child binary '{child_binary}'. "
                            f"Identified as plausible benign software expansion."
                        ),
                    )

        # 2. NETWORK_SOCKET
        elif observation.observation_type == ObservationType.NETWORK_SOCKET:
            endpoint = observation.network_endpoint or observation.observed_value
            is_loopback = "127.0.0.1" in endpoint or "localhost" in endpoint or "::1" in endpoint

            # Network isolated app attempting network access
            if baseline.network.network_scope == NetworkScope.NETWORK_ISOLATED:
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.NETWORK_ACTIVITY,
                    severity=DeviationSeverity.HIGH,
                    verdict=DeviationVerdict.SUSPICIOUS_ANOMALY,
                    observed_value=endpoint,
                    baseline_expectation="network_scope=NETWORK_ISOLATED",
                    anomaly_score=0.92,
                    is_benign_adaptation_candidate=False,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Isolated application '{baseline.app_id}' attempted network communication with '{endpoint}'. "
                        f"This fundamentally breaches its isolated baseline. Non-blocking security review required."
                    ),
                )

            # Loopback-only escaping to external network
            if baseline.network.network_scope == NetworkScope.LOOPBACK_ONLY and not is_loopback:
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.NETWORK_ACTIVITY,
                    severity=DeviationSeverity.HIGH,
                    verdict=DeviationVerdict.SUSPICIOUS_ANOMALY,
                    observed_value=endpoint,
                    baseline_expectation="network_scope=LOOPBACK_ONLY",
                    anomaly_score=0.85,
                    is_benign_adaptation_candidate=False,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Loopback-restricted application '{baseline.app_id}' attempted external connection to '{endpoint}'."
                    ),
                )

            # Non-standard port check
            port_match = re.search(r":(\d+)$", endpoint)
            if port_match:
                port = int(port_match.group(1))
                if baseline.network.standard_ports and port not in baseline.network.standard_ports:
                    # Check if port is nearby (e.g. 3001 vs 3000) or high development port
                    is_dev_port = 3000 <= port <= 9000
                    return BehaviourDeviationRecord(
                        deviation_id=dev_id,
                        profile_urn=baseline.profile_urn,
                        app_id=baseline.app_id,
                        category=DeviationCategory.NETWORK_ACTIVITY,
                        severity=DeviationSeverity.LOW if is_dev_port else DeviationSeverity.MEDIUM,
                        verdict=DeviationVerdict.BENIGN_EXPANSION if is_dev_port else DeviationVerdict.UNUSUAL_DRIFT,
                        observed_value=f"port:{port}",
                        baseline_expectation=f"standard_ports={baseline.network.standard_ports}",
                        anomaly_score=0.25 if is_dev_port else 0.50,
                        is_benign_adaptation_candidate=is_dev_port,
                        is_user_managed_protected=is_user_managed,
                        is_autonomous_blocking_allowed=False,
                        scan_proves_safe=False,
                        detected_at=now_iso,
                        explanation=(
                            f"Application '{baseline.app_id}' communicated via non-baseline port {port}. "
                            f"{'Identified as likely development server port increment.' if is_dev_port else 'Unusual port observed.'}"
                        ),
                    )

        # 3. FILESYSTEM_ACCESS
        elif observation.observation_type == ObservationType.FILESYSTEM_ACCESS:
            target_path = observation.target_path or observation.observed_value
            validate_privacy_boundary(target_path)  # Enforce SC-04

            # Check if write path is in allowed write locations
            is_allowed = False
            for allowed in baseline.filesystem.allowed_write_locations:
                norm_allowed = allowed.replace("~", "").rstrip("/")
                if norm_allowed and norm_allowed in target_path:
                    is_allowed = True
                    break

            for temp_dir in baseline.filesystem.expected_temporary_dirs:
                norm_temp = temp_dir.replace("*", "").rstrip("/")
                if norm_temp and norm_temp in target_path:
                    is_allowed = True
                    break

            if not is_allowed:
                is_system_path = target_path.startswith(("/etc", "/bin", "/sbin", "/usr/bin", "/System"))
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.FILESYSTEM_ACCESS,
                    severity=DeviationSeverity.HIGH if is_system_path else DeviationSeverity.LOW,
                    verdict=DeviationVerdict.SUSPICIOUS_ANOMALY if is_system_path else DeviationVerdict.BENIGN_EXPANSION,
                    observed_value=target_path,
                    baseline_expectation=f"allowed_write_locations={baseline.filesystem.allowed_write_locations}",
                    anomaly_score=0.82 if is_system_path else 0.22,
                    is_benign_adaptation_candidate=not is_system_path,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Application '{baseline.app_id}' performed filesystem access outside established directory bounds: '{target_path}'."
                    ),
                )

        # 4. PRIVILEGE_USE / ENTITLEMENT_EXERCISED
        elif observation.observation_type == ObservationType.ENTITLEMENT_EXERCISED:
            cap = observation.observed_value
            if cap not in baseline.privilege.active_tcc_services and cap not in baseline.privilege.active_entitlements:
                return BehaviourDeviationRecord(
                    deviation_id=dev_id,
                    profile_urn=baseline.profile_urn,
                    app_id=baseline.app_id,
                    category=DeviationCategory.PRIVILEGE_USE,
                    severity=DeviationSeverity.MEDIUM,
                    verdict=DeviationVerdict.UNUSUAL_DRIFT,
                    observed_value=cap,
                    baseline_expectation=f"active_entitlements={baseline.privilege.active_entitlements}",
                    anomaly_score=0.48,
                    is_benign_adaptation_candidate=True,
                    is_user_managed_protected=is_user_managed,
                    is_autonomous_blocking_allowed=False,
                    scan_proves_safe=False,
                    detected_at=now_iso,
                    explanation=(
                        f"Application '{baseline.app_id}' exercised capability '{cap}' not previously recorded in baseline."
                    ),
                )

        return None

    @staticmethod
    def save_deviation(conn: sqlite3.Connection, record: BehaviourDeviationRecord) -> None:
        """Persist a detected deviation record in SQLite."""
        query = """
        INSERT INTO application_behaviour_deviations (
            deviation_id, profile_urn, app_id, category, severity,
            verdict, observed_value, baseline_expectation, anomaly_score,
            is_benign_adaptation_candidate, is_user_managed_protected,
            is_autonomous_blocking_allowed, scan_proves_safe, detected_at, explanation
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?);
        """
        cursor = conn.cursor()
        cursor.execute(
            query,
            (
                record.deviation_id,
                record.profile_urn,
                record.app_id,
                record.category.value,
                record.severity.value,
                record.verdict.value,
                record.observed_value,
                record.baseline_expectation,
                record.anomaly_score,
                1 if record.is_benign_adaptation_candidate else 0,
                1 if record.is_user_managed_protected else 0,
                record.detected_at,
                record.explanation,
            ),
        )
        conn.commit()

    @staticmethod
    def get_deviations_for_profile(conn: sqlite3.Connection, profile_urn: str) -> List[BehaviourDeviationRecord]:
        """Fetch all recorded deviations for an application profile."""
        query = """
        SELECT
            deviation_id, profile_urn, app_id, category, severity,
            verdict, observed_value, baseline_expectation, anomaly_score,
            is_benign_adaptation_candidate, is_user_managed_protected,
            is_autonomous_blocking_allowed, scan_proves_safe, detected_at, explanation
        FROM application_behaviour_deviations
        WHERE profile_urn = ?
        ORDER BY detected_at DESC;
        """
        cursor = conn.cursor()
        cursor.execute(query, (profile_urn,))
        rows = cursor.fetchall()
        deviations: List[BehaviourDeviationRecord] = []
        for r in rows:
            deviations.append(
                BehaviourDeviationRecord(
                    deviation_id=r[0],
                    profile_urn=r[1],
                    app_id=r[2],
                    category=DeviationCategory(r[3]),
                    severity=DeviationSeverity(r[4]),
                    verdict=DeviationVerdict(r[5]),
                    observed_value=r[6],
                    baseline_expectation=r[7],
                    anomaly_score=r[8],
                    is_benign_adaptation_candidate=bool(r[9]),
                    is_user_managed_protected=bool(r[10]),
                    is_autonomous_blocking_allowed=bool(r[11]),
                    scan_proves_safe=bool(r[12]),
                    detected_at=r[13],
                    explanation=r[14],
                )
            )
        return deviations

    @staticmethod
    def list_all_deviations(conn: sqlite3.Connection) -> List[BehaviourDeviationRecord]:
        """Fetch all recorded deviations in the database."""
        query = """
        SELECT
            deviation_id, profile_urn, app_id, category, severity,
            verdict, observed_value, baseline_expectation, anomaly_score,
            is_benign_adaptation_candidate, is_user_managed_protected,
            is_autonomous_blocking_allowed, scan_proves_safe, detected_at, explanation
        FROM application_behaviour_deviations
        ORDER BY detected_at DESC;
        """
        cursor = conn.cursor()
        cursor.execute(query)
        rows = cursor.fetchall()
        deviations: List[BehaviourDeviationRecord] = []
        for r in rows:
            deviations.append(
                BehaviourDeviationRecord(
                    deviation_id=r[0],
                    profile_urn=r[1],
                    app_id=r[2],
                    category=DeviationCategory(r[3]),
                    severity=DeviationSeverity(r[4]),
                    verdict=DeviationVerdict(r[5]),
                    observed_value=r[6],
                    baseline_expectation=r[7],
                    anomaly_score=r[8],
                    is_benign_adaptation_candidate=bool(r[9]),
                    is_user_managed_protected=bool(r[10]),
                    is_autonomous_blocking_allowed=bool(r[11]),
                    scan_proves_safe=bool(r[12]),
                    detected_at=r[13],
                    explanation=r[14],
                )
            )
        return deviations

    @staticmethod
    def get_deviation_summary(conn: sqlite3.Connection, profile_urn: str) -> Optional[Dict[str, Any]]:
        """Fetch summarized deviation metrics from v_application_deviation_summary."""
        query = "SELECT * FROM v_application_deviation_summary WHERE profile_urn = ?;"
        cursor = conn.cursor()
        cursor.execute(query, (profile_urn,))
        row = cursor.fetchone()
        if not row:
            return None
        col_names = [d[0] for d in cursor.description]
        return dict(zip(col_names, row))

    @staticmethod
    def evaluate_blocking_sovereignty(profile_urn: str, ownership: ComponentOwnership) -> Dict[str, Any]:
        """Evaluate blocking authority under SC-02 and non-disruption policy INV-DEV-01."""
        is_user_managed = ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        return {
            "profile_urn": profile_urn,
            "ownership": ownership.value,
            "is_user_managed_protected": is_user_managed,
            "is_autonomous_blocking_allowed": False,  # Universal non-disruptive guarantee
            "sovereignty_verdict": (
                "PROTECTED_USER_SOVEREIGNTY" if is_user_managed else "SYSTEM_CONTROLLED"
            ),
            "enforcement_rule": (
                "Autonomous killing, blocking, or disruptive process termination is strictly "
                "prohibited by component ownership sovereignty SC-02 and INV-DEV-01"
            ),
            "scan_proves_safe": False,
        }

    @staticmethod
    def generate_mock_deviations() -> List[BehaviourDeviationRecord]:
        """Generate deterministic, representative mock deviation records for testing and CLI."""
        now_iso = "2026-11-25T14:00:00+00:00"

        # 1. Benign Port Expansion in VS Code
        vscode_dev = BehaviourDeviationRecord(
            deviation_id="dev_mock_vscode_port",
            profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
            app_id="com.microsoft.VSCode",
            category=DeviationCategory.NETWORK_ACTIVITY,
            severity=DeviationSeverity.LOW,
            verdict=DeviationVerdict.BENIGN_EXPANSION,
            observed_value="port:3001",
            baseline_expectation="standard_ports=[80, 443, 3000, 8080]",
            anomaly_score=0.25,
            is_benign_adaptation_candidate=True,
            is_user_managed_protected=True,
            is_autonomous_blocking_allowed=False,
            scan_proves_safe=False,
            detected_at=now_iso,
            explanation=(
                "Local web server spawned on incremented port 3001 instead of primary port 3000. "
                "Classified as benign developmental expansion without disrupting the dev server."
            ),
        )

        # 2. Suspicious Shell Spawn from Calculator
        calc_dev = BehaviourDeviationRecord(
            deviation_id="dev_mock_calc_shell",
            profile_urn="urn:system_mind:app:default:com.apple.calculator",
            app_id="com.apple.calculator",
            category=DeviationCategory.PROCESS_SPAWNING,
            severity=DeviationSeverity.CRITICAL,
            verdict=DeviationVerdict.SUSPICIOUS_ANOMALY,
            observed_value="/bin/sh",
            baseline_expectation="spawns_interactive_shells=False",
            anomaly_score=0.95,
            is_benign_adaptation_candidate=False,
            is_user_managed_protected=False,
            is_autonomous_blocking_allowed=False,
            scan_proves_safe=False,
            detected_at=now_iso,
            explanation=(
                "Isolated calculator utility spawned interactive shell '/bin/sh'. "
                "Severe boundary anomaly flagged for immediate operator review (non-blocking)."
            ),
        )

        # 3. Benign Cache Directory in Google Chrome
        chrome_dev = BehaviourDeviationRecord(
            deviation_id="dev_mock_chrome_cache",
            profile_urn="urn:system_mind:app:default:com.google.Chrome",
            app_id="com.google.Chrome",
            category=DeviationCategory.FILESYSTEM_ACCESS,
            severity=DeviationSeverity.INFO,
            verdict=DeviationVerdict.BENIGN_EXPANSION,
            observed_value="~/Library/Caches/Google/Chrome/Default/Cache_Data",
            baseline_expectation="allowed_write_locations=['~/Library/Caches/Google/Chrome']",
            anomaly_score=0.15,
            is_benign_adaptation_candidate=True,
            is_user_managed_protected=True,
            is_autonomous_blocking_allowed=False,
            scan_proves_safe=False,
            detected_at=now_iso,
            explanation=(
                "Standard browser disk cache subfolder accessed. Routine software operation."
            ),
        )

        return [vscode_dev, calc_dev, chrome_dev]
