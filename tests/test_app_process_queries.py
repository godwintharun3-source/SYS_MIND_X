"""Unit, integration, and safety tests for Day 082 Application-to-Process Relationship Queries."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.packaging.app_process_queries import AppProcessQueriesValidator
from system_mind.twin.app_process_queries import (
    AppProcessQueryEngine,
    ApplicationProcessBinding,
    ApplicationProcessTree,
    ApplicationResourceSummary,
    ProcessTreeNode,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import (
    TwinEntity,
    TwinEntityType,
    TwinRelationship,
    TwinRelationType,
)
from system_mind.core.types import ComponentOwnership

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0017 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0017_up_and_down_lifecycle():
    """Validates that migration 0017 applies UP cleanly and reverses DOWN completely."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"

    # Apply 0001 to 0016
    for i in range(1, 17):
        mig = list(mig_dir.glob(f"{i:04d}_*.sql"))[0]
        up_sql = mig.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    # Apply 0017 UP
    mig_17 = list(mig_dir.glob("0017_*.sql"))[0]
    content_17 = mig_17.read_text(encoding="utf-8")
    up_17, down_17 = content_17.split("-- DOWN")
    conn.executescript(up_17.replace("-- UP", ""))

    # Verify views and indexes exist
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views = {r[0] for r in cursor.fetchall()}
    assert "v_active_application_processes" in views
    assert "v_all_application_process_bindings" in views

    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = {r[0] for r in cursor.fetchall()}
    assert "idx_proc_lifecycle_app_active" in indexes
    assert "idx_proc_lifecycle_device_app_start" in indexes
    assert "idx_proc_lifecycle_pid_active" in indexes

    # Apply 0017 DOWN
    conn.executescript(down_17)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views_down = {r[0] for r in cursor.fetchall()}
    assert "v_active_application_processes" not in views_down
    assert "v_all_application_process_bindings" not in views_down

    conn.close()


def test_application_process_binding_dataclass_invariants():
    """Validates charter invariants SC-03 and confidence/staleness bounds on models."""
    # SC-03 check on ApplicationProcessBinding
    with pytest.raises(ValueError, match="SC-03 violation"):
        ApplicationProcessBinding(
            process_event_id="ev-1",
            device_id="dev-1",
            process_urn="urn:proc:1",
            pid=100,
            ppid=1,
            process_name="test",
            binary_path="/bin/test",
            scan_proves_safe=True,
        )

    # Invalid confidence score
    with pytest.raises(ValueError, match="Confidence score"):
        ApplicationProcessBinding(
            process_event_id="ev-1",
            device_id="dev-1",
            process_urn="urn:proc:1",
            pid=100,
            ppid=1,
            process_name="test",
            binary_path="/bin/test",
            confidence_score=1.5,
        )

    # Invalid staleness score
    with pytest.raises(ValueError, match="Staleness score"):
        ApplicationProcessBinding(
            process_event_id="ev-1",
            device_id="dev-1",
            process_urn="urn:proc:1",
            pid=100,
            ppid=1,
            process_name="test",
            binary_path="/bin/test",
            staleness_score=-0.1,
        )

    # SC-03 check on ApplicationProcessTree
    with pytest.raises(ValueError, match="SC-03 violation"):
        ApplicationProcessTree(
            app_entity_urn="urn:app:1",
            bundle_id="com.test",
            app_name="Test",
            app_version="1.0",
            install_path="/app",
            ownership="USER_MANAGED",
            scan_proves_safe=True,
        )

    # SC-03 check on ApplicationResourceSummary
    with pytest.raises(ValueError, match="SC-03 violation"):
        ApplicationResourceSummary(
            app_entity_urn="urn:app:1",
            bundle_id="com.test",
            app_name="Test",
            ownership="USER_MANAGED",
            total_processes=1,
            active_processes=1,
            exited_processes=0,
            cumulative_runtime_ms=100,
            earliest_start_epoch_ms=100,
            latest_activity_epoch_ms=200,
            scan_proves_safe=True,
        )


def test_resolve_app_for_binary_path():
    """Validates deterministic bundle path resolution for applications and nested helpers."""
    # Standard app
    urn1 = AppProcessQueryEngine.resolve_app_for_binary_path("/Applications/Slack.app/Contents/MacOS/Slack")
    assert urn1 == "urn:systemmind:app:slack"

    # Nested helper within app
    urn2 = AppProcessQueryEngine.resolve_app_for_binary_path(
        "/Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper.app/Contents/MacOS/Code Helper"
    )
    assert urn2 == "urn:systemmind:app:visual-studio-code"

    # System Utilities App
    urn3 = AppProcessQueryEngine.resolve_app_for_binary_path(
        "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"
    )
    assert urn3 == "urn:systemmind:app:terminal"

    # Standalone CLI tools and system daemons
    assert AppProcessQueryEngine.resolve_app_for_binary_path("/usr/bin/python3") is None
    assert AppProcessQueryEngine.resolve_app_for_binary_path("/sbin/launchd") is None
    assert AppProcessQueryEngine.resolve_app_for_binary_path("") is None


def test_query_processes_for_application(memory_db: sqlite3.Connection):
    """Validates querying processes associated with an application (active and historical)."""
    conn = memory_db
    device_id = "dev-test-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:slack', ?, 'com.slack', 'Slack', '4.36', '/Applications/Slack.app', 'USER_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )

    # Seed 1 active process and 1 exited worker
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        ('ev-1', ?, 'urn:proc:1', 'PROCESS_SPAWNED', 2001, 1, 'Slack', '/Applications/Slack.app/Contents/MacOS/Slack', '', 'user', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0),
        ('ev-2', ?, 'urn:proc:2', 'PROCESS_EXITED', 2002, 2001, 'Slack Helper', '/Applications/Slack.app/Contents/Frameworks/Helper', '', 'user', 501, ?, ?, 0, 'NORMAL_EXIT', 5000, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0 + 1000, t0 + 6000, t0 + 1000),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)

    # Query active only
    active = engine.query_processes_for_application("urn:app:slack", device_id, include_exited=False)
    assert len(active) == 1
    assert active[0].pid == 2001
    assert active[0].is_active is True
    assert active[0].app_name == "Slack"
    assert active[0].bundle_id == "com.slack"

    # Query all (including exited)
    all_procs = engine.query_processes_for_application("urn:app:slack", device_id, include_exited=True)
    assert len(all_procs) == 2
    pids = {p.pid for p in all_procs}
    assert pids == {2001, 2002}
    exited = next(p for p in all_procs if p.pid == 2002)
    assert exited.is_active is False
    assert exited.runtime_ms == 5000


def test_query_application_for_process(memory_db: sqlite3.Connection):
    """Validates forward and reverse lookup of owning application by PID and process URN."""
    conn = memory_db
    device_id = "dev-lookup-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:code', ?, 'com.microsoft.VSCode', 'VS Code', '1.95', '/Applications/VSCode.app', 'USER_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES ('ev-code-1', ?, 'urn:proc:code:3001', 'PROCESS_SPAWNED', 3001, 1, 'Code', '/Applications/VSCode.app/Contents/MacOS/Electron', '', 'user', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:code', '{}', 0)
        """,
        (device_id, t0, t0),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)

    # Lookup by PID
    binding_pid = engine.query_application_for_process(3001, device_id)
    assert binding_pid is not None
    assert binding_pid.app_name == "VS Code"
    assert binding_pid.bundle_id == "com.microsoft.VSCode"
    assert binding_pid.process_urn == "urn:proc:code:3001"

    # Lookup by URN
    binding_urn = engine.query_application_for_process("urn:proc:code:3001", device_id)
    assert binding_urn is not None
    assert binding_urn.pid == 3001

    # Non-existent
    assert engine.query_application_for_process(99999, device_id) is None
    assert engine.query_application_for_process("urn:proc:nonexistent", device_id) is None


def test_query_unassociated_processes(memory_db: sqlite3.Connection):
    """Validates segregation of standalone system and user processes not tied to applications."""
    conn = memory_db
    device_id = "dev-unassoc-01"
    t0 = 1700000000000

    # 1 app process, 1 standalone daemon
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        ('ev-app', ?, 'urn:proc:app:1', 'PROCESS_SPAWNED', 100, 1, 'AppProc', '/bin/app', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:someapp', '{}', 0),
        ('ev-daemon', ?, 'urn:proc:daemon:1', 'PROCESS_SPAWNED', 1, 0, 'launchd', '/sbin/launchd', '', 'root', 0, ?, NULL, NULL, 'UNKNOWN', NULL, 'SYSTEM_MANAGED', 's', 'iso', ?, NULL, NULL, '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0, t0),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)
    unassoc = engine.query_unassociated_processes(device_id, only_active=True)

    assert len(unassoc) == 1
    assert unassoc[0].pid == 1
    assert unassoc[0].process_name == "launchd"
    assert unassoc[0].app_entity_urn is None
    assert unassoc[0].bundle_id == "UNASSOCIATED"


def test_point_in_time_historical_reconstruction(memory_db: sqlite3.Connection):
    """Validates historical reconstruction of active application-process bindings at T_hist."""
    conn = memory_db
    device_id = "dev-hist-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:safari', ?, 'com.apple.Safari', 'Safari', '18.0', '/Applications/Safari.app', 'SYSTEM_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )

    # Process 1: started at t0, still running
    # Process 2: started at t0 + 2000, exited at t0 + 8000
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        ('ev-p1', ?, 'urn:proc:p1', 'PROCESS_SPAWNED', 101, 1, 'Safari', '/Applications/Safari.app/Contents/MacOS/Safari', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'SYSTEM_MANAGED', 's', 'iso', ?, NULL, 'urn:app:safari', '{}', 0),
        ('ev-p2', ?, 'urn:proc:p2', 'PROCESS_EXITED', 102, 101, 'WebContent', '/Applications/Safari.app/Contents/XPCServices/wc', '', 'u', 501, ?, ?, 0, 'NORMAL_EXIT', 6000, 'SYSTEM_MANAGED', 's', 'iso', ?, NULL, 'urn:app:safari', '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0 + 2000, t0 + 8000, t0 + 2000),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)

    # At t0 + 1000: only process 101 is alive
    state_t1 = engine.query_app_process_state_at(t0 + 1000, device_id)
    assert len(state_t1) == 1
    assert state_t1[0].pid == 101

    # At t0 + 5000: both process 101 and 102 are alive
    state_t2 = engine.query_app_process_state_at(t0 + 5000, device_id)
    assert len(state_t2) == 2
    assert {p.pid for p in state_t2} == {101, 102}

    # At t0 + 10000: process 102 has exited; only 101 remains active
    state_t3 = engine.query_app_process_state_at(t0 + 10000, device_id)
    assert len(state_t3) == 1
    assert state_t3[0].pid == 101


def test_query_all_application_process_trees(memory_db: sqlite3.Connection):
    """Validates construction of multi-process hierarchical trees rooted at applications."""
    conn = memory_db
    device_id = "dev-tree-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:slack', ?, 'com.slack', 'Slack', '4.36', '/Applications/Slack.app', 'USER_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )

    # Slack main process (PID 2000, PPID 1)
    # Child 1: Renderer (PID 2001, PPID 2000)
    # Child 2: GPU (PID 2002, PPID 2000)
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        ('ev-s1', ?, 'urn:proc:2000', 'PROCESS_SPAWNED', 2000, 1, 'Slack', '/Applications/Slack.app/Contents/MacOS/Slack', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0),
        ('ev-s2', ?, 'urn:proc:2001', 'PROCESS_SPAWNED', 2001, 2000, 'Slack Renderer', '/Applications/Slack.app/Contents/MacOS/Renderer', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0),
        ('ev-s3', ?, 'urn:proc:2002', 'PROCESS_SPAWNED', 2002, 2000, 'Slack GPU', '/Applications/Slack.app/Contents/MacOS/GPU', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0 + 100, t0 + 100, device_id, t0 + 200, t0 + 200),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)
    trees = engine.query_all_application_process_trees(device_id, only_active=True)

    assert len(trees) == 1
    tree = trees[0]
    assert tree.app_name == "Slack"
    assert tree.total_processes == 3
    assert tree.active_processes == 3
    assert len(tree.root_processes) == 1

    root = tree.root_processes[0]
    assert root.pid == 2000
    assert len(root.children) == 2
    child_pids = {c.pid for c in root.children}
    assert child_pids == {2001, 2002}


def test_query_application_resource_aggregation(memory_db: sqlite3.Connection):
    """Validates process count and runtime aggregation per application."""
    conn = memory_db
    device_id = "dev-res-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:app1', ?, 'com.app1', 'App One', '1.0', '/Applications/App1.app', 'USER_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )

    # 1 active process (runtime 0), 1 exited process (runtime 15000)
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        ('ev-r1', ?, 'urn:proc:r1', 'PROCESS_SPAWNED', 501, 1, 'App1Main', '/path/1', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:app1', '{}', 0),
        ('ev-r2', ?, 'urn:proc:r2', 'PROCESS_EXITED', 502, 501, 'App1Worker', '/path/2', '', 'u', 501, ?, ?, 0, 'NORMAL_EXIT', 15000, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:app1', '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0, t0 + 15000, t0),
    )
    conn.commit()

    engine = AppProcessQueryEngine(conn)
    summaries = engine.query_application_resource_aggregation(device_id)

    assert len(summaries) == 1
    s = summaries[0]
    assert s.app_name == "App One"
    assert s.total_processes == 2
    assert s.active_processes == 1
    assert s.exited_processes == 1
    assert s.cumulative_runtime_ms == 15000
    assert s.scan_proves_safe is False


def test_sync_from_graph(memory_db: sqlite3.Connection):
    """Validates synchronization of application-to-process edges from in-memory DigitalTwinGraph."""
    conn = memory_db
    device_id = "dev-sync-01"
    t0 = 1700000000000

    # Unlinked process in database
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES ('ev-sync-1', ?, 'urn:systemmind:proc:sync:8001', 'PROCESS_SPAWNED', 8001, 1, 'SyncProc', '/path', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, NULL, '{}', 0)
        """,
        (device_id, t0, t0),
    )
    conn.commit()

    graph = DigitalTwinGraph()
    app_entity = TwinEntity(
        entity_id="urn:systemmind:app:synced-app",
        entity_type=TwinEntityType.APPLICATION,
        ownership=ComponentOwnership.USER_MANAGED,
        provenance_source="graph_test",
    )
    proc_entity = TwinEntity(
        entity_id="urn:systemmind:proc:sync:8001",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        provenance_source="graph_test",
    )
    graph.add_entity(app_entity)
    graph.add_entity(proc_entity)

    edge = TwinRelationship(
        relation_id="rel_owns_8001",
        source_id="urn:systemmind:app:synced-app",
        target_id="urn:systemmind:proc:sync:8001",
        relation_type=TwinRelationType.OWNS,
    )
    graph.add_relationship(edge)

    engine = AppProcessQueryEngine(conn)
    synced = engine.sync_from_graph(graph)
    assert synced == 1

    # Verify updated row
    binding = engine.query_application_for_process(8001, device_id)
    assert binding is not None
    assert binding.app_entity_urn == "urn:systemmind:app:synced-app"


def test_ast_safety_zero_ambient_shell():
    """Validates that query modules and CLI tools contain zero ambient shell execution calls (SC-01)."""
    targets = [
        ROOT_DIR / "src/system_mind/twin/app_process_queries.py",
        ROOT_DIR / "src/system_mind/packaging/app_process_queries.py",
        ROOT_DIR / "tools/detect_app_process_queries.py",
    ]

    prohibited = {"system", "popen", "spawn"}
    for target in targets:
        assert target.is_file(), f"Target file missing: {target}"
        tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in prohibited, (
                    f"Prohibited shell call '{node.func.attr}' found in {target.name}"
                )


def test_validator_audit_clean():
    """Validates that AppProcessQueriesValidator returns valid=True and 0 packaging issues."""
    audit = AppProcessQueriesValidator.audit(ROOT_DIR)
    assert audit.valid is True, f"Audit failed with issues: {audit.issues}"
    assert len(audit.issues) == 0
    assert audit.scan_proves_safe is False
