"""Comprehensive unit, contract, safety-critical, and integration tests for Day 104.

Tests:
1. Behavioral deviation taxonomies and Enum contracts (DeviationSeverity, DeviationCategory, DeviationVerdict).
2. Universal 'Scan != Safe' Invariant Enforcement (SC-03).
3. Non-Disruptive Operational Guarantee & Sovereignty Protection (SC-02 / INV-DEV-01).
4. Multi-Facet Deviation Detection (Spawning, Network, Filesystem, Privilege).
5. Benign Evolutionary Expansion vs Suspicious Anomaly Classification (INV-DEV-07).
6. Non-Surveillance Privacy Boundary Enforcement (SC-04).
7. Zero Ambient Shell Authority AST Verification (SC-01).
8. Deterministic Mock Deviations Generation.
9. SQLite Migration 0035 Schema, Check Constraints, and Summary View.
10. Foreign Key Cascade Deletion Integrity.
11. Migration 0035 Rollback and Re-apply.
12. ApplicationProfileEngine Deviation Integration.
13. Packaging Validator Audit & AuditResult Invariant.
14. Developer CLI Tool Subprocess Execution.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest

from system_mind.applications.behaviour_baseline import (
    ApplicationBehaviourBaseline,
    ApplicationBehaviourBaselineManager,
    BaselineLifecycleState,
    BehaviourObservationInput,
    ExecutionLifecycleBaseline,
    FilesystemInteractionBaseline,
    LifecycleType,
    NetworkActivityBaseline,
    NetworkScope,
    ObservationType,
    PrivilegeBaseline,
    ProcessSpawningBaseline,
    compute_behavior_fingerprint,
)
from system_mind.applications.behaviour_deviation import (
    ApplicationDeviationDetector,
    BehaviourDeviationRecord,
    DeviationCategory,
    DeviationSeverity,
    DeviationVerdict,
)
from system_mind.applications.models import ComponentOwnership
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_deviations import (
    ApplicationDeviationAuditResult,
    ApplicationDeviationValidator,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database migrated to version 0035."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)

    # Seed application profiles for referential integrity
    conn.execute(
        """
        INSERT INTO application_profiles (
            profile_urn, device_id, app_id, display_name, architecture,
            ownership, app_category, install_scope, install_path, executable_path,
            is_excluded_from_autonomous_updates, observed_at,
            provenance_source, scan_proves_safe
        ) VALUES (
            'urn:system_mind:app:default:com.microsoft.VSCode',
            'dev_m1_local',
            'com.microsoft.VSCode',
            'Visual Studio Code',
            'arm64',
            'USER_MANAGED',
            'DEVELOPER_RUNTIME',
            'SYSTEM_WIDE',
            '/Applications/Visual Studio Code.app',
            '/Applications/Visual Studio Code.app/Contents/MacOS/Electron',
            1,
            '2026-11-25T00:00:00Z',
            'seed_test',
            0
        );
        """
    )
    conn.execute(
        """
        INSERT INTO application_profiles (
            profile_urn, device_id, app_id, display_name, architecture,
            ownership, app_category, install_scope, install_path, executable_path,
            is_excluded_from_autonomous_updates, observed_at,
            provenance_source, scan_proves_safe
        ) VALUES (
            'urn:system_mind:app:default:com.apple.calculator',
            'dev_m1_local',
            'com.apple.calculator',
            'Calculator',
            'arm64',
            'SYSTEM_MANAGED',
            'SYSTEM_BUNDLED',
            'SYSTEM_WIDE',
            '/System/Applications/Calculator.app',
            '/System/Applications/Calculator.app/Contents/MacOS/Calculator',
            1,
            '2026-11-25T00:00:00Z',
            'seed_test',
            0
        );
        """
    )
    conn.commit()
    return conn


@pytest.fixture
def sample_baseline() -> ApplicationBehaviourBaseline:
    """Fixture providing a standard baseline for testing."""
    spawning = ProcessSpawningBaseline(
        max_process_depth=4,
        spawns_interactive_shells=False,
        spawns_interpreters=False,
        expected_child_binaries=("git", "node", "rg"),
    )
    network = NetworkActivityBaseline(
        network_scope=NetworkScope.HYBRID,
        standard_ports=(80, 443, 3000, 8080),
    )
    filesystem = FilesystemInteractionBaseline(
        allowed_write_locations=("~/Library/Application Support/Code", "~/Library/Caches/com.microsoft.VSCode"),
        expected_temporary_dirs=("/var/folders/*", "/tmp/*"),
    )
    execution = ExecutionLifecycleBaseline(
        lifecycle_type=LifecycleType.INTERACTIVE_GUI,
        typical_session_duration_sec=7200.0,
        clean_exit_rate=0.99,
    )
    privilege = PrivilegeBaseline(
        active_tcc_services=(),
        active_entitlements=("com.apple.security.network.client",),
    )
    return ApplicationBehaviourBaseline(
        baseline_id="base_test_vscode",
        device_id="dev_m1_local",
        profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
        app_id="com.microsoft.VSCode",
        lifecycle_state=BaselineLifecycleState.ESTABLISHED,
        sample_count=200,
        observation_window_seconds=86400.0,
        confidence_score=0.95,
        spawning=spawning,
        network=network,
        filesystem=filesystem,
        execution=execution,
        privilege=privilege,
        behavior_fingerprint="sha256:dummy_test_fingerprint",
        is_user_managed_protected=True,
        is_autonomous_mutation_allowed=False,
        scan_proves_safe=False,
    )


def test_deviation_taxonomies_and_enums():
    """Verify all deviation taxonomy enums contain exact expected values."""
    severities = {s.value for s in DeviationSeverity}
    assert severities == {"INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"}

    categories = {c.value for c in DeviationCategory}
    assert categories == {
        "PROCESS_SPAWNING",
        "NETWORK_ACTIVITY",
        "FILESYSTEM_ACCESS",
        "EXECUTION_LIFECYCLE",
        "PRIVILEGE_USE",
    }

    verdicts = {v.value for v in DeviationVerdict}
    assert verdicts == {"BENIGN_EXPANSION", "UNUSUAL_DRIFT", "SUSPICIOUS_ANOMALY"}


def test_behaviour_deviation_record_invariants():
    """Enforce strict charter safety invariants on BehaviourDeviationRecord instantiation."""
    # 1. SC-03: scan_proves_safe must be False
    with pytest.raises(ValueError, match="Universal Safety Invariant Violation.*SC-03"):
        BehaviourDeviationRecord(
            deviation_id="dev_inv_01",
            profile_urn="urn:system_mind:app:default:test",
            app_id="com.test.app",
            category=DeviationCategory.PROCESS_SPAWNING,
            severity=DeviationSeverity.INFO,
            verdict=DeviationVerdict.BENIGN_EXPANSION,
            observed_value="cmd",
            baseline_expectation="cmd",
            anomaly_score=0.1,
            is_benign_adaptation_candidate=True,
            is_user_managed_protected=True,
            scan_proves_safe=True,  # VIOLATION
        )

    # 2. SC-02 / INV-DEV-01: is_autonomous_blocking_allowed must be False
    with pytest.raises(ValueError, match="Non-Disruptive Constraint.*INV-DEV-01"):
        BehaviourDeviationRecord(
            deviation_id="dev_inv_02",
            profile_urn="urn:system_mind:app:default:test",
            app_id="com.test.app",
            category=DeviationCategory.NETWORK_ACTIVITY,
            severity=DeviationSeverity.CRITICAL,
            verdict=DeviationVerdict.SUSPICIOUS_ANOMALY,
            observed_value="10.0.0.1",
            baseline_expectation="isolated",
            anomaly_score=0.9,
            is_benign_adaptation_candidate=False,
            is_user_managed_protected=True,
            is_autonomous_blocking_allowed=True,  # VIOLATION
            scan_proves_safe=False,
        )

    # 3. Anomaly score bounds [0.0, 1.0]
    with pytest.raises(ValueError, match="anomaly_score must be between 0.0 and 1.0"):
        BehaviourDeviationRecord(
            deviation_id="dev_inv_03",
            profile_urn="urn:system_mind:app:default:test",
            app_id="com.test.app",
            category=DeviationCategory.PRIVILEGE_USE,
            severity=DeviationSeverity.MEDIUM,
            verdict=DeviationVerdict.UNUSUAL_DRIFT,
            observed_value="root",
            baseline_expectation="user",
            anomaly_score=1.5,  # VIOLATION
            is_benign_adaptation_candidate=False,
            is_user_managed_protected=True,
            scan_proves_safe=False,
        )

    # 4. Valid record serialization
    record = BehaviourDeviationRecord(
        deviation_id="dev_valid_01",
        profile_urn="urn:system_mind:app:default:test",
        app_id="com.test.app",
        category=DeviationCategory.FILESYSTEM_ACCESS,
        severity=DeviationSeverity.LOW,
        verdict=DeviationVerdict.BENIGN_EXPANSION,
        observed_value="~/cache",
        baseline_expectation="~/cache",
        anomaly_score=0.2,
        is_benign_adaptation_candidate=True,
        is_user_managed_protected=True,
        scan_proves_safe=False,
        detected_at="2026-11-25T14:00:00Z",
        explanation="Routine cache access",
    )
    d = record.to_dict()
    assert d["deviation_id"] == "dev_valid_01"
    assert d["category"] == "FILESYSTEM_ACCESS"
    assert d["scan_proves_safe"] is False
    assert d["is_autonomous_blocking_allowed"] is False


def test_process_spawn_deviation_evaluation(sample_baseline: ApplicationBehaviourBaseline):
    """Test process spawning deviation detection across shell, interpreter, and novel child binaries."""
    # 1. Shell spawn violation -> SUSPICIOUS_ANOMALY, HIGH severity
    shell_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="bash",
    )
    dev_shell = ApplicationDeviationDetector.evaluate_observation(sample_baseline, shell_obs)
    assert dev_shell is not None
    assert dev_shell.category == DeviationCategory.PROCESS_SPAWNING
    assert dev_shell.severity == DeviationSeverity.HIGH
    assert dev_shell.verdict == DeviationVerdict.SUSPICIOUS_ANOMALY
    assert dev_shell.anomaly_score >= 0.8
    assert dev_shell.is_benign_adaptation_candidate is False
    assert dev_shell.is_autonomous_blocking_allowed is False

    # 2. Interpreter spawn -> UNUSUAL_DRIFT, MEDIUM severity
    interp_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="python3",
    )
    dev_interp = ApplicationDeviationDetector.evaluate_observation(sample_baseline, interp_obs)
    assert dev_interp is not None
    assert dev_interp.severity == DeviationSeverity.MEDIUM
    assert dev_interp.verdict == DeviationVerdict.UNUSUAL_DRIFT
    assert dev_interp.is_benign_adaptation_candidate is True

    # 3. Novel child binary -> BENIGN_EXPANSION, INFO severity
    novel_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="rustc",
    )
    dev_novel = ApplicationDeviationDetector.evaluate_observation(sample_baseline, novel_obs)
    assert dev_novel is not None
    assert dev_novel.severity == DeviationSeverity.INFO
    assert dev_novel.verdict == DeviationVerdict.BENIGN_EXPANSION
    assert dev_novel.is_benign_adaptation_candidate is True
    assert dev_novel.anomaly_score == 0.20

    # 4. Known expected child -> No deviation
    known_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="git",
    )
    dev_known = ApplicationDeviationDetector.evaluate_observation(sample_baseline, known_obs)
    assert dev_known is None


def test_network_activity_deviation_evaluation():
    """Test network activity deviation detection for isolated, loopback, and dev-port behaviors."""
    # 1. Network-isolated app attempting connection
    iso_spawning = ProcessSpawningBaseline(
        max_process_depth=1,
        spawns_interactive_shells=False,
        spawns_interpreters=False,
        expected_child_binaries=(),
    )
    iso_net = NetworkActivityBaseline(
        network_scope=NetworkScope.NETWORK_ISOLATED,
        standard_ports=(),
    )
    iso_fs = FilesystemInteractionBaseline(
        allowed_write_locations=("~/Library/Caches/com.apple.calculator",),
        expected_temporary_dirs=(),
    )
    iso_exec = ExecutionLifecycleBaseline(
        lifecycle_type=LifecycleType.INTERACTIVE_GUI,
        typical_session_duration_sec=300.0,
        clean_exit_rate=1.0,
    )
    iso_priv = PrivilegeBaseline(active_tcc_services=(), active_entitlements=())

    isolated_baseline = ApplicationBehaviourBaseline(
        baseline_id="base_test_isolated",
        device_id="dev_m1_local",
        profile_urn="urn:system_mind:app:default:com.apple.calculator",
        app_id="com.apple.calculator",
        lifecycle_state=BaselineLifecycleState.ESTABLISHED,
        sample_count=100,
        observation_window_seconds=3600.0,
        confidence_score=0.98,
        spawning=iso_spawning,
        network=iso_net,
        filesystem=iso_fs,
        execution=iso_exec,
        privilege=iso_priv,
        behavior_fingerprint="sha256:calculator_fingerprint",
        is_user_managed_protected=False,
        is_autonomous_mutation_allowed=False,
        scan_proves_safe=False,
    )

    net_obs = BehaviourObservationInput(
        profile_urn="urn:system_mind:app:default:com.apple.calculator",
        app_id="com.apple.calculator",
        observation_type=ObservationType.NETWORK_SOCKET,
        observed_value="192.168.1.100:443",
    )
    dev_isolated = ApplicationDeviationDetector.evaluate_observation(isolated_baseline, net_obs, is_user_managed=False)
    assert dev_isolated is not None
    assert dev_isolated.category == DeviationCategory.NETWORK_ACTIVITY
    assert dev_isolated.severity == DeviationSeverity.HIGH
    assert dev_isolated.verdict == DeviationVerdict.SUSPICIOUS_ANOMALY
    assert dev_isolated.anomaly_score >= 0.90
    assert dev_isolated.is_autonomous_blocking_allowed is False

    # 2. Dev server port variation (port 3001 vs 3000) -> BENIGN_EXPANSION
    dev_spawning = ProcessSpawningBaseline(
        max_process_depth=2,
        spawns_interactive_shells=False,
        spawns_interpreters=False,
        expected_child_binaries=(),
    )
    dev_net = NetworkActivityBaseline(
        network_scope=NetworkScope.HYBRID,
        standard_ports=(80, 443, 3000),
    )
    dev_fs = FilesystemInteractionBaseline(allowed_write_locations=(), expected_temporary_dirs=())
    dev_exec = ExecutionLifecycleBaseline(
        lifecycle_type=LifecycleType.INTERACTIVE_GUI,
        typical_session_duration_sec=1000.0,
        clean_exit_rate=0.99,
    )
    dev_priv = PrivilegeBaseline(active_tcc_services=(), active_entitlements=())

    dev_baseline = ApplicationBehaviourBaseline(
        baseline_id="base_test_dev",
        device_id="dev_m1_local",
        profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
        app_id="com.microsoft.VSCode",
        lifecycle_state=BaselineLifecycleState.ESTABLISHED,
        sample_count=50,
        observation_window_seconds=1000.0,
        confidence_score=0.90,
        spawning=dev_spawning,
        network=dev_net,
        filesystem=dev_fs,
        execution=dev_exec,
        privilege=dev_priv,
        behavior_fingerprint="sha256:dev_fingerprint",
        is_user_managed_protected=True,
        is_autonomous_mutation_allowed=False,
        scan_proves_safe=False,
    )

    port_obs = BehaviourObservationInput(
        profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
        app_id="com.microsoft.VSCode",
        observation_type=ObservationType.NETWORK_SOCKET,
        observed_value="127.0.0.1:3001",
    )
    dev_port = ApplicationDeviationDetector.evaluate_observation(dev_baseline, port_obs, is_user_managed=True)
    assert dev_port is not None
    assert dev_port.severity == DeviationSeverity.LOW
    assert dev_port.verdict == DeviationVerdict.BENIGN_EXPANSION
    assert dev_port.is_benign_adaptation_candidate is True


def test_filesystem_deviation_evaluation_and_privacy_boundary(sample_baseline: ApplicationBehaviourBaseline):
    """Verify non-surveillance boundary rejection (SC-04) and filesystem deviation evaluation."""
    # 1. SC-04 Non-Surveillance Privacy Boundary Violation raises ValueError
    private_paths = [
        "/Users/alice/Documents/confidential.docx",
        "/Users/alice/Desktop/passwords.txt",
        "/Users/alice/Downloads/tax_return.pdf",
        "/Users/alice/.ssh/id_rsa",
    ]
    for p in private_paths:
        obs = BehaviourObservationInput(
            profile_urn=sample_baseline.profile_urn,
            app_id=sample_baseline.app_id,
            observation_type=ObservationType.FILESYSTEM_ACCESS,
            observed_value=p,
        )
        with pytest.raises(ValueError, match="Privacy Boundary Violation.*SC-04"):
            ApplicationDeviationDetector.evaluate_observation(sample_baseline, obs)

    # 2. System path write outside baseline -> SUSPICIOUS_ANOMALY, HIGH severity
    sys_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.FILESYSTEM_ACCESS,
        observed_value="/etc/hosts",
    )
    dev_sys = ApplicationDeviationDetector.evaluate_observation(sample_baseline, sys_obs)
    assert dev_sys is not None
    assert dev_sys.severity == DeviationSeverity.HIGH
    assert dev_sys.verdict == DeviationVerdict.SUSPICIOUS_ANOMALY
    assert dev_sys.is_benign_adaptation_candidate is False

    # 3. Novel cache subfolder -> BENIGN_EXPANSION, LOW severity
    cache_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.FILESYSTEM_ACCESS,
        observed_value="/Users/alice/Library/Caches/NewExtensionCache/index.bin",
    )
    dev_cache = ApplicationDeviationDetector.evaluate_observation(sample_baseline, cache_obs)
    assert dev_cache is not None
    assert dev_cache.severity == DeviationSeverity.LOW
    assert dev_cache.verdict == DeviationVerdict.BENIGN_EXPANSION
    assert dev_cache.is_benign_adaptation_candidate is True


def test_privilege_deviation_evaluation(sample_baseline: ApplicationBehaviourBaseline):
    """Test capability and entitlement exercise deviation evaluation."""
    ent_obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.ENTITLEMENT_EXERCISED,
        observed_value="com.apple.security.camera",
    )
    dev_ent = ApplicationDeviationDetector.evaluate_observation(sample_baseline, ent_obs)
    assert dev_ent is not None
    assert dev_ent.category == DeviationCategory.PRIVILEGE_USE
    assert dev_ent.severity == DeviationSeverity.MEDIUM
    assert dev_ent.verdict == DeviationVerdict.UNUSUAL_DRIFT
    assert dev_ent.is_benign_adaptation_candidate is True


def test_non_blocking_guarantee_and_sovereignty():
    """Verify non-blocking guarantee and SC-02 sovereignty evaluation."""
    # User-managed application
    user_sovereignty = ApplicationDeviationDetector.evaluate_blocking_sovereignty(
        profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
        ownership=ComponentOwnership.USER_MANAGED,
    )
    assert user_sovereignty["is_user_managed_protected"] is True
    assert user_sovereignty["is_autonomous_blocking_allowed"] is False
    assert user_sovereignty["sovereignty_verdict"] == "PROTECTED_USER_SOVEREIGNTY"
    assert user_sovereignty["scan_proves_safe"] is False

    # System-managed application
    sys_sovereignty = ApplicationDeviationDetector.evaluate_blocking_sovereignty(
        profile_urn="urn:system_mind:app:default:com.apple.calculator",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
    )
    assert sys_sovereignty["is_user_managed_protected"] is False
    assert sys_sovereignty["is_autonomous_blocking_allowed"] is False  # Universal non-blocking guarantee
    assert sys_sovereignty["sovereignty_verdict"] == "SYSTEM_CONTROLLED"
    assert sys_sovereignty["scan_proves_safe"] is False


def test_deterministic_mock_deviations():
    """Verify deterministic mock deviation records satisfy all charter invariants."""
    mocks = ApplicationDeviationDetector.generate_mock_deviations()
    assert len(mocks) >= 3

    categories = {m.category for m in mocks}
    assert DeviationCategory.NETWORK_ACTIVITY in categories
    assert DeviationCategory.PROCESS_SPAWNING in categories
    assert DeviationCategory.FILESYSTEM_ACCESS in categories

    for m in mocks:
        assert m.scan_proves_safe is False
        assert m.is_autonomous_blocking_allowed is False
        assert 0.0 <= m.anomaly_score <= 1.0
        assert m.deviation_id.startswith("dev_")


def test_sqlite_migration_check_constraints_and_summary_view(memory_db: sqlite3.Connection):
    """Verify database schema check constraints and summary view aggregation."""
    # 1. Check constraint: scan_proves_safe = 0
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed: scan_proves_safe = 0"):
        memory_db.execute(
            """
            INSERT INTO application_behaviour_deviations (
                deviation_id, profile_urn, app_id, category, severity, verdict,
                observed_value, baseline_expectation, anomaly_score, is_benign_adaptation_candidate,
                is_user_managed_protected, is_autonomous_blocking_allowed, scan_proves_safe,
                detected_at, explanation
            ) VALUES (
                'dev_bad_safe', 'urn:system_mind:app:default:com.microsoft.VSCode', 'com.microsoft.VSCode',
                'PROCESS_SPAWNING', 'INFO', 'BENIGN_EXPANSION', 'git', 'git', 0.1, 1, 1, 0,
                1, '2026-11-25T00:00:00Z', 'Invalid safe scan'
            );
            """
        )

    # 2. Check constraint: is_autonomous_blocking_allowed = 0
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed: is_autonomous_blocking_allowed = 0"):
        memory_db.execute(
            """
            INSERT INTO application_behaviour_deviations (
                deviation_id, profile_urn, app_id, category, severity, verdict,
                observed_value, baseline_expectation, anomaly_score, is_benign_adaptation_candidate,
                is_user_managed_protected, is_autonomous_blocking_allowed, scan_proves_safe,
                detected_at, explanation
            ) VALUES (
                'dev_bad_block', 'urn:system_mind:app:default:com.microsoft.VSCode', 'com.microsoft.VSCode',
                'PROCESS_SPAWNING', 'CRITICAL', 'SUSPICIOUS_ANOMALY', 'sh', 'no_sh', 0.9, 0, 1,
                1, 0, '2026-11-25T00:00:00Z', 'Invalid autonomous block'
            );
            """
        )

    # 3. Insert valid mock deviation and query summary view
    mock = ApplicationDeviationDetector.generate_mock_deviations()[0]
    ApplicationDeviationDetector.save_deviation(memory_db, mock)

    devs = ApplicationDeviationDetector.get_deviations_for_profile(memory_db, mock.profile_urn)
    assert len(devs) == 1
    assert devs[0].deviation_id == mock.deviation_id

    summ = ApplicationDeviationDetector.get_deviation_summary(memory_db, mock.profile_urn)
    assert summ is not None
    assert summ["total_deviations"] == 1
    assert summ["is_autonomous_blocking_allowed"] == 0
    assert summ["scan_proves_safe"] == 0


def test_foreign_key_cascade_deletion(memory_db: sqlite3.Connection):
    """Verify that deleting an application profile cascades to delete its deviations."""
    profile_urn = "urn:system_mind:app:default:com.microsoft.VSCode"
    mock = ApplicationDeviationDetector.generate_mock_deviations()[0]
    ApplicationDeviationDetector.save_deviation(memory_db, mock)

    assert len(ApplicationDeviationDetector.get_deviations_for_profile(memory_db, profile_urn)) == 1

    # Delete parent application profile
    memory_db.execute("DELETE FROM application_profiles WHERE profile_urn = ?;", (profile_urn,))
    memory_db.commit()

    # Verify deviation is automatically removed via CASCADE
    assert len(ApplicationDeviationDetector.get_deviations_for_profile(memory_db, profile_urn)) == 0


def test_migration_0035_rollback_and_reapply(memory_db: sqlite3.Connection):
    """Verify clean migration 0035 rollback and re-apply cycle."""
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")

    # Roll back migration 35 to version 34
    migrator.rollback_to(target_version=34, conn=memory_db)

    # Verify table and view are dropped
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name IN ('application_behaviour_deviations', 'v_application_deviation_summary');"
    )
    assert len(cursor.fetchall()) == 0

    # Re-apply migration 35
    migrator.apply_all(conn=memory_db)

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name IN ('application_behaviour_deviations', 'v_application_deviation_summary');"
    )
    assert len(cursor.fetchall()) == 2


def test_profile_engine_deviation_integration(memory_db: sqlite3.Connection, sample_baseline: ApplicationBehaviourBaseline):
    """Verify integration of behavioral deviation methods in ApplicationProfileEngine."""
    engine = ApplicationProfileEngine(conn=memory_db)

    # Save baseline
    engine.save_behaviour_baseline(sample_baseline)

    # Evaluate observation that creates deviation
    obs = BehaviourObservationInput(
        profile_urn=sample_baseline.profile_urn,
        app_id=sample_baseline.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="bash",
    )
    dev = engine.evaluate_behaviour_deviation(obs)
    assert dev is not None
    assert dev.verdict == DeviationVerdict.SUSPICIOUS_ANOMALY

    # Retrieve deviations via engine
    devs = engine.get_application_deviations(sample_baseline.profile_urn)
    assert len(devs) == 1
    assert devs[0].deviation_id == dev.deviation_id

    # Retrieve deviation summary
    summ = engine.get_deviation_summary(sample_baseline.profile_urn)
    assert summ is not None
    assert summ["total_deviations"] == 1
    assert summ["high_critical_count"] == 1

    # Evaluate blocking sovereignty
    prot = engine.evaluate_blocking_sovereignty(sample_baseline.profile_urn)
    assert prot["is_user_managed_protected"] is True
    assert prot["is_autonomous_blocking_allowed"] is False


def test_ast_safety_zero_ambient_shell():
    """Verify SC-01: Zero ambient shell authority across all Day 104 files."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/applications/behaviour_deviation.py",
        ROOT_DIR / "src/system_mind/packaging/application_deviations.py",
        ROOT_DIR / "tools/detect_application_deviations.py",
    ]

    for py_file in files_to_check:
        assert py_file.is_file(), f"File not found: {py_file}"
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                # Ensure no shell=True
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                        assert kw.value.value is not True, f"shell=True found in {py_file.name}:{node.lineno}"
                # Ensure no prohibited system calls
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("system", "popen", "spawn"):
                    if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                        pytest.fail(f"Prohibited call {node.func.attr} found in {py_file.name}:{node.lineno}")


def test_packaging_validator_audit():
    """Verify Day 104 packaging validator and audit result properties."""
    result = ApplicationDeviationValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert len(result.issues) == 0
    assert result.module_present is True
    assert result.migration_present is True
    assert result.design_note_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.scan_proves_safe is False

    # Verify post-init assertion rejects scan_proves_safe = True
    with pytest.raises(ValueError, match="Charter Invariant Violation.*SC-03"):
        ApplicationDeviationAuditResult(
            valid=True,
            issues=(),
            module_present=True,
            migration_present=True,
            design_note_present=True,
            tool_present=True,
            ast_safety_valid=True,
            charter_invariants_valid=True,
            functional_verification_valid=True,
            scan_proves_safe=True,  # VIOLATION
        )


def test_cli_tool_subprocesses():
    """Execute Developer CLI tool across audit, mock, summary, and check-protection subcommands."""
    cli_path = ROOT_DIR / "tools/detect_application_deviations.py"
    assert cli_path.is_file()

    # 1. Audit
    proc_audit = subprocess.run([sys.executable, str(cli_path), "--audit"], capture_output=True, text=True, check=True)
    assert "Overall Valid:                  True" in proc_audit.stdout

    # 2. Mock JSON
    proc_mock = subprocess.run([sys.executable, str(cli_path), "--mock", "--json"], capture_output=True, text=True, check=True)
    mock_data = json.loads(proc_mock.stdout)
    assert len(mock_data) >= 3
    assert mock_data[0]["scan_proves_safe"] is False
    assert mock_data[0]["is_autonomous_blocking_allowed"] is False

    # 3. Check protection
    proc_prot = subprocess.run(
        [sys.executable, str(cli_path), "--check-protection", "urn:system_mind:app:default:com.microsoft.VSCode", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    prot_data = json.loads(proc_prot.stdout)
    assert prot_data["is_user_managed_protected"] is True
    assert prot_data["is_autonomous_blocking_allowed"] is False

    # 4. Summary JSON
    proc_sum = subprocess.run(
        [sys.executable, str(cli_path), "--summary", "urn:system_mind:app:default:com.microsoft.VSCode", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    sum_data = json.loads(proc_sum.stdout)
    assert sum_data["is_autonomous_blocking_allowed"] == 0
    assert sum_data["scan_proves_safe"] == 0
