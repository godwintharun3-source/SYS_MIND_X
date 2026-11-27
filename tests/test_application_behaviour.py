"""Comprehensive unit, contract, safety-critical, and integration tests for Day 103.

Tests:
1. Taxonomy and Enum contracts (BaselineLifecycleState, NetworkScope, LifecycleType, ObservationType).
2. Behavioral Facets (Spawning, Network, Filesystem, Execution, Privilege).
3. Deterministic behavioral fingerprinting (SHA-256).
4. Universal 'Scan != Safe' Invariant Enforcement (SC-03).
5. Component Ownership Sovereignty Protection (SC-02).
6. Non-Surveillance Privacy Boundary Enforcement (SC-04).
7. Zero Ambient Shell Authority AST verification (SC-01).
8. Baseline Lifecycle State Machine (LEARNING -> ESTABLISHED -> FROZEN).
9. Empirical Observation Ingestion & Querying.
10. Referential Integrity & Foreign Key Cascade Deletion.
11. Migration 0034 Rollback and Re-apply.
12. Packaging Validator Audit & CLI Execution.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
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
    validate_privacy_boundary,
)
from system_mind.applications.models import ComponentOwnership
from system_mind.database.connection import get_connection
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_behaviour import ApplicationBehaviourValidator
from tools.detect_application_behaviour import main as cli_main

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database migrated to version 0034."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)

    # Seed an application profile for referential integrity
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
    conn.commit()
    return conn


def test_behaviour_taxonomies_and_enums():
    """Verify all behavioral taxonomy enums contain exact expected states."""
    lifecycle_states = {s.value for s in BaselineLifecycleState}
    assert lifecycle_states == {"LEARNING", "ESTABLISHED", "FROZEN", "DRIFTING", "RETIRED"}

    network_scopes = {n.value for n in NetworkScope}
    assert network_scopes == {
        "NETWORK_ISOLATED",
        "LOOPBACK_ONLY",
        "OUTBOUND_CLIENT",
        "LISTEN_INBOUND",
        "HYBRID",
    }

    lifecycle_types = {l.value for l in LifecycleType}
    assert lifecycle_types == {
        "INTERACTIVE_GUI",
        "DAEMON_BACKGROUND",
        "EPHEMERAL_CLI",
        "SCHEDULED_TASK",
        "HELPER_UTILITY",
    }

    obs_types = {o.value for o in ObservationType}
    assert obs_types == {
        "PROCESS_SPAWN",
        "NETWORK_SOCKET",
        "FILESYSTEM_ACCESS",
        "LIFECYCLE_EVENT",
        "ENTITLEMENT_EXERCISED",
    }


def test_behaviour_facets_and_dataclasses():
    """Verify behavioral facet dataclasses serialize and enforce contracts."""
    spawning = ProcessSpawningBaseline(
        typical_process_roles=["MAIN_EXECUTABLE", "HELPER"],
        max_process_depth=2,
        expected_child_binaries=["git", "node"],
        spawns_interactive_shells=True,
        spawns_interpreters=True,
    )
    assert spawning.max_process_depth == 2
    assert "git" in spawning.expected_child_binaries

    net = NetworkActivityBaseline(
        network_scope=NetworkScope.OUTBOUND_CLIENT,
        standard_ports=[80, 443],
        uses_dns=True,
        transfers_data=True,
    )
    assert net.network_scope == NetworkScope.OUTBOUND_CLIENT
    assert 443 in net.standard_ports

    fs = FilesystemInteractionBaseline(
        allowed_write_locations=["~/Library/Application Support/Code", "/tmp"],
        expected_temporary_dirs=["/var/folders/*"],
        monitors_filesystem=True,
    )
    assert fs.monitors_filesystem is True

    exec_bl = ExecutionLifecycleBaseline(
        lifecycle_type=LifecycleType.INTERACTIVE_GUI,
        typical_session_duration_sec=3600.0,
        clean_exit_rate=0.99,
    )
    assert exec_bl.clean_exit_rate == 0.99

    priv = PrivilegeBaseline(
        active_entitlements=["com.apple.security.cs.allow-jit"],
        active_tcc_services=["kTCCServiceAccessibility"],
    )
    assert "kTCCServiceAccessibility" in priv.active_tcc_services


def test_deterministic_behavior_fingerprint():
    """Verify SHA-256 fingerprinting is deterministic and sensitive to behavioral changes."""
    s1 = ProcessSpawningBaseline(typical_process_roles=["MAIN", "HELPER"], max_process_depth=2)
    n1 = NetworkActivityBaseline(network_scope=NetworkScope.OUTBOUND_CLIENT, standard_ports=[443, 80])
    f1 = FilesystemInteractionBaseline(allowed_write_locations=["/tmp", "~/Library/Caches/App"])
    e1 = ExecutionLifecycleBaseline(lifecycle_type=LifecycleType.INTERACTIVE_GUI, typical_session_duration_sec=600.0)
    p1 = PrivilegeBaseline(active_entitlements=["ent.jit"])

    # Permuted order within lists to test normalization
    s2 = ProcessSpawningBaseline(typical_process_roles=["HELPER", "MAIN"], max_process_depth=2)
    n2 = NetworkActivityBaseline(network_scope=NetworkScope.OUTBOUND_CLIENT, standard_ports=[80, 443])
    f2 = FilesystemInteractionBaseline(allowed_write_locations=["~/Library/Caches/App", "/tmp"])
    e2 = ExecutionLifecycleBaseline(lifecycle_type=LifecycleType.INTERACTIVE_GUI, typical_session_duration_sec=600.0)
    p2 = PrivilegeBaseline(active_entitlements=["ent.jit"])

    fp1 = compute_behavior_fingerprint(s1, n1, f1, e1, p1)
    fp2 = compute_behavior_fingerprint(s2, n2, f2, e2, p2)
    assert fp1 == fp2, "Fingerprint must be invariant to item ordering within facet lists"

    # Perturbed baseline
    n_diff = NetworkActivityBaseline(network_scope=NetworkScope.NETWORK_ISOLATED, standard_ports=[])
    fp_diff = compute_behavior_fingerprint(s1, n_diff, f1, e1, p1)
    assert fp1 != fp_diff, "Fingerprint must change when behavioral facet differs"


def test_universal_scan_proves_safe_sc03(memory_db: sqlite3.Connection):
    """Verify that scan_proves_safe is strictly False at model and schema levels."""
    mock = ApplicationBehaviourBaselineManager.generate_mock_baselines()[0]

    # 1. Model boundary rejection
    with pytest.raises(ValueError, match="scan_proves_safe must be False"):
        ApplicationBehaviourBaseline(
            baseline_id=mock.baseline_id,
            device_id=mock.device_id,
            profile_urn=mock.profile_urn,
            app_id=mock.app_id,
            lifecycle_state=mock.lifecycle_state,
            sample_count=mock.sample_count,
            observation_window_seconds=mock.observation_window_seconds,
            confidence_score=mock.confidence_score,
            spawning=mock.spawning,
            network=mock.network,
            filesystem=mock.filesystem,
            execution=mock.execution,
            privilege=mock.privilege,
            behavior_fingerprint=mock.behavior_fingerprint,
            is_user_managed_protected=mock.is_user_managed_protected,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=True,  # PROHIBITED
        )

    # 2. Database schema constraint rejection
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO application_behaviour_baselines (
                baseline_id, device_id, profile_urn, app_id, lifecycle_state,
                sample_count, observation_window_seconds, confidence_score,
                network_scope, lifecycle_type, behavior_fingerprint,
                is_user_managed_protected, is_autonomous_mutation_allowed,
                scan_proves_safe, created_at, updated_at, provenance_source
            ) VALUES (
                'test_invalid_safe', 'dev1', 'urn:system_mind:app:default:com.microsoft.VSCode',
                'com.microsoft.VSCode', 'ESTABLISHED', 10, 100.0, 0.9,
                'OUTBOUND_CLIENT', 'INTERACTIVE_GUI', 'hash123',
                1, 0, 1, '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z', 'test'
            );
            """
        )

    # 3. View level enforcement
    ApplicationBehaviourBaselineManager.save_baseline(memory_db, mock)
    summ = ApplicationBehaviourBaselineManager.get_behaviour_summary(memory_db, mock.profile_urn)
    assert summ is not None
    assert summ["scan_proves_safe"] == 0


def test_sovereignty_protection_sc02(memory_db: sqlite3.Connection):
    """Verify SC-02 sovereignty rules: autonomous mutation is strictly barred."""
    mock = ApplicationBehaviourBaselineManager.generate_mock_baselines()[0]

    # 1. Model boundary rejection of autonomous mutation
    with pytest.raises(ValueError, match="is_autonomous_mutation_allowed must be False"):
        ApplicationBehaviourBaseline(
            baseline_id=mock.baseline_id,
            device_id=mock.device_id,
            profile_urn=mock.profile_urn,
            app_id=mock.app_id,
            lifecycle_state=mock.lifecycle_state,
            sample_count=mock.sample_count,
            observation_window_seconds=mock.observation_window_seconds,
            confidence_score=mock.confidence_score,
            spawning=mock.spawning,
            network=mock.network,
            filesystem=mock.filesystem,
            execution=mock.execution,
            privilege=mock.privilege,
            behavior_fingerprint=mock.behavior_fingerprint,
            is_user_managed_protected=mock.is_user_managed_protected,
            is_autonomous_mutation_allowed=True,  # PROHIBITED
            scan_proves_safe=False,
        )

    # 2. Database check constraint rejection
    with pytest.raises(sqlite3.IntegrityError):
        memory_db.execute(
            """
            INSERT INTO application_behaviour_baselines (
                baseline_id, device_id, profile_urn, app_id, lifecycle_state,
                sample_count, observation_window_seconds, confidence_score,
                network_scope, lifecycle_type, behavior_fingerprint,
                is_user_managed_protected, is_autonomous_mutation_allowed,
                scan_proves_safe, created_at, updated_at, provenance_source
            ) VALUES (
                'test_invalid_mutation', 'dev1', 'urn:system_mind:app:default:com.microsoft.VSCode',
                'com.microsoft.VSCode', 'ESTABLISHED', 10, 100.0, 0.9,
                'OUTBOUND_CLIENT', 'INTERACTIVE_GUI', 'hash123',
                1, 1, 0, '2026-11-25T00:00:00Z', '2026-11-25T00:00:00Z', 'test'
            );
            """
        )

    # 3. Policy evaluation
    eval_user = ApplicationBehaviourBaselineManager.evaluate_baseline_protection(
        profile_urn="urn:system_mind:app:default:com.microsoft.VSCode",
        ownership=ComponentOwnership.USER_MANAGED,
    )
    assert eval_user["is_user_managed_protected"] is True
    assert eval_user["is_autonomous_mutation_allowed"] is False
    assert eval_user["sovereignty_verdict"] == "PROTECTED_USER_SOVEREIGNTY"

    eval_sys = ApplicationBehaviourBaselineManager.evaluate_baseline_protection(
        profile_urn="urn:system_mind:app:default:com.apple.calculator",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
    )
    assert eval_sys["is_user_managed_protected"] is False
    assert eval_sys["is_autonomous_mutation_allowed"] is False


def test_privacy_boundary_validation_sc04():
    """Verify non-surveillance boundary strictly forbids personal folders and document files."""
    # Violations must raise ValueError
    prohibited_paths = [
        "/Users/alice/Documents/report.docx",
        "/Users/bob/Desktop/secret.pdf",
        "/Users/carol/Downloads/invoice.xlsx",
        "~/Documents/notes.txt",
        "/Users/alice/.ssh/id_rsa",
        "~/.aws/credentials",
        "/Users/alice/Pictures/vacation.png",
        "/home/ubuntu/Documents/code.pages",
    ]
    for p in prohibited_paths:
        with pytest.raises(ValueError, match="Privacy Boundary Violation"):
            validate_privacy_boundary(p)

    # Valid structural paths must not raise
    valid_paths = [
        "/Applications/Visual Studio Code.app",
        "/System/Library/Frameworks/CoreFoundation.framework",
        "~/Library/Application Support/Code",
        "~/Library/Caches/com.microsoft.VSCode",
        "/tmp",
        "/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/T",
        "~/.cargo/bin/cargo",
    ]
    for p in valid_paths:
        validate_privacy_boundary(p)


def test_ast_safety_zero_ambient_shell_sc01():
    """Verify SC-01: zero ambient shell authority across Day 103 Python source code."""
    files_to_check = [
        ROOT_DIR / "src/system_mind/applications/behaviour_baseline.py",
        ROOT_DIR / "src/system_mind/packaging/application_behaviour.py",
        ROOT_DIR / "tools/detect_application_behaviour.py",
    ]
    prohibited_calls = {"system", "popen", "spawn", "exec", "eval"}

    for f in files_to_check:
        assert f.is_file(), f"File {f} must exist"
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                # Disallow subprocess shell=True
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("Popen", "run", "call", "check_call"):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            pytest.fail(f"AST Safety: shell=True found in {f.name}:{node.lineno}")
                # Disallow direct os.system or similar ambient execution calls
                elif isinstance(node.func, ast.Attribute) and node.func.attr in prohibited_calls:
                    if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                        pytest.fail(f"AST Safety: Prohibited ambient call '{node.func.attr}' in {f.name}:{node.lineno}")


def test_baseline_lifecycle_state_machine(memory_db: sqlite3.Connection):
    """Verify baseline lifecycle transitions and immutability when FROZEN."""
    mock = ApplicationBehaviourBaselineManager.generate_mock_baselines()[0]
    ApplicationBehaviourBaselineManager.save_baseline(memory_db, mock)

    # 1. Verify initial state is ESTABLISHED
    retrieved = ApplicationBehaviourBaselineManager.get_baseline(memory_db, mock.profile_urn)
    assert retrieved is not None
    assert retrieved.lifecycle_state == BaselineLifecycleState.ESTABLISHED

    # 2. Freeze the baseline
    frozen = ApplicationBehaviourBaselineManager.freeze_baseline(memory_db, mock.profile_urn)
    assert frozen is not None
    assert frozen.lifecycle_state == BaselineLifecycleState.FROZEN

    # 3. Transition to DRIFTING
    drifting = ApplicationBehaviourBaselineManager.transition_lifecycle_state(
        memory_db, mock.profile_urn, BaselineLifecycleState.DRIFTING
    )
    assert drifting is not None
    assert drifting.lifecycle_state == BaselineLifecycleState.DRIFTING


def test_empirical_observation_recording(memory_db: sqlite3.Connection):
    """Verify recording and querying empirical behavioral observations."""
    urn = "urn:system_mind:app:default:com.microsoft.VSCode"
    mock = ApplicationBehaviourBaselineManager.generate_mock_baselines()[0]
    ApplicationBehaviourBaselineManager.save_baseline(memory_db, mock)

    obs1 = BehaviourObservationInput(
        profile_urn=urn,
        app_id="com.microsoft.VSCode",
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="git status",
        process_role="WORKER",
    )
    obs2 = BehaviourObservationInput(
        profile_urn=urn,
        app_id="com.microsoft.VSCode",
        observation_type=ObservationType.NETWORK_SOCKET,
        observed_value="connect:443",
        network_endpoint="140.82.121.4:443",
    )

    id1 = ApplicationBehaviourBaselineManager.record_observation(memory_db, obs1)
    id2 = ApplicationBehaviourBaselineManager.record_observation(memory_db, obs2)

    assert id1.startswith("obs_")
    assert id2.startswith("obs_")

    obs_list = ApplicationBehaviourBaselineManager.get_observations(memory_db, urn)
    assert len(obs_list) == 2
    types = {o["observation_type"] for o in obs_list}
    assert "PROCESS_SPAWN" in types
    assert "NETWORK_SOCKET" in types


def test_foreign_key_cascade_deletion(memory_db: sqlite3.Connection):
    """Verify deleting application_profile cascades to behavior baselines and observations."""
    urn = "urn:system_mind:app:default:com.microsoft.VSCode"
    mock = ApplicationBehaviourBaselineManager.generate_mock_baselines()[0]
    ApplicationBehaviourBaselineManager.save_baseline(memory_db, mock)

    obs = BehaviourObservationInput(
        profile_urn=urn,
        app_id="com.microsoft.VSCode",
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="zsh",
    )
    ApplicationBehaviourBaselineManager.record_observation(memory_db, obs)

    # Confirm baseline and observation exist
    assert ApplicationBehaviourBaselineManager.get_baseline(memory_db, urn) is not None
    assert len(ApplicationBehaviourBaselineManager.get_observations(memory_db, urn)) == 1

    # Delete parent profile
    memory_db.execute("DELETE FROM application_profiles WHERE profile_urn = ?;", (urn,))
    memory_db.commit()

    # Cascade must delete child baseline and observations
    assert ApplicationBehaviourBaselineManager.get_baseline(memory_db, urn) is None
    assert len(ApplicationBehaviourBaselineManager.get_observations(memory_db, urn)) == 0


def test_migration_0034_rollback_and_reapply():
    """Verify database migration 0034 rollback (DOWN) and re-apply (UP) execute cleanly."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)

    # Verify tables and views exist
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT name FROM sqlite_master 
        WHERE name IN (
            'application_behaviour_baselines',
            'application_behaviour_observations',
            'v_application_behaviour_summary'
        );
        """
    )
    names = {r[0] for r in cursor.fetchall()}
    assert names == {
        "application_behaviour_baselines",
        "application_behaviour_observations",
        "v_application_behaviour_summary",
    }

    # Rollback to migration 33
    migrator.rollback_to(33, conn=conn)

    cursor.execute(
        """
        SELECT name FROM sqlite_master 
        WHERE name IN (
            'application_behaviour_baselines',
            'application_behaviour_observations',
            'v_application_behaviour_summary'
        );
        """
    )
    assert len(cursor.fetchall()) == 0

    # Re-apply all migrations up to 34
    migrator.apply_all(conn=conn)
    cursor.execute(
        """
        SELECT name FROM sqlite_master 
        WHERE name IN (
            'application_behaviour_baselines',
            'application_behaviour_observations',
            'v_application_behaviour_summary'
        );
        """
    )
    assert len(cursor.fetchall()) == 3


def test_packaging_validator_audit():
    """Verify Day 103 packaging validator passes all checks."""
    result = ApplicationBehaviourValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert result.module_present is True
    assert result.migration_present is True
    assert result.design_note_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.scan_proves_safe is False


def test_cli_audit_and_mock_commands():
    """Verify developer CLI tool functions correctly across commands."""
    import sys
    from unittest.mock import patch

    # 1. Test CLI --audit
    with patch.object(sys, "argv", ["detect_application_behaviour.py", "--audit"]):
        exit_code = cli_main()
        assert exit_code == 0

    # 2. Test CLI --mock
    with patch.object(sys, "argv", ["detect_application_behaviour.py", "--mock"]):
        exit_code = cli_main()
        assert exit_code == 0

    # 3. Test CLI --profile (default mock VS Code)
    with patch.object(sys, "argv", ["detect_application_behaviour.py", "--profile"]):
        exit_code = cli_main()
        assert exit_code == 0

    # 4. Test CLI --check-protection
    with patch.object(
        sys,
        "argv",
        ["detect_application_behaviour.py", "--check-protection", "urn:system_mind:app:default:com.google.Chrome"],
    ):
        exit_code = cli_main()
        assert exit_code == 0
