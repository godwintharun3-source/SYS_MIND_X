"""Unit, integration, and safety tests for Day 086 Out-of-Order and Duplicate Event Handling."""

from __future__ import annotations

import ast
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.event_ordering import EventOrderingPackagingValidator
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import TwinEntity, TwinEntityType
from system_mind.twin.ordering import (
    IngestionAction,
    IngestionAnomalyRecord,
    IngestionEventEnvelope,
    OrderingAnomalyType,
    OrderingStatistics,
    TemporalEventIngestionCoordinator,
    compute_event_fingerprint,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0021 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0021_up_and_down_lifecycle(memory_db: sqlite3.Connection):
    """Validates that migration 0021 UP creates expected schema and DOWN cleanly drops tables and indexes."""
    cursor = memory_db.cursor()
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('event_ingestion_anomalies', 'event_deduplication_cache');"
    )
    tables = {row[0] for row in cursor.fetchall()}
    assert "event_ingestion_anomalies" in tables
    assert "event_deduplication_cache" in tables

    # Test DOWN migration
    mig_file = ROOT_DIR / "src/system_mind/database/migrations/0021_out_of_order_and_duplicate_events.sql"
    sql = mig_file.read_text(encoding="utf-8")
    down_sql = sql.split("-- DOWN")[1]
    memory_db.executescript(down_sql)

    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('event_ingestion_anomalies', 'event_deduplication_cache');"
    )
    down_tables = {row[0] for row in cursor.fetchall()}
    assert len(down_tables) == 0

    # Re-apply UP
    up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
    memory_db.executescript(up_sql)


def test_dataclass_invariants_and_charter_contracts():
    """Validates domain dataclass constructor checks and non-negotiable SC-03 invariant."""
    # SC-03: scan_proves_safe must be False
    with pytest.raises(ValueError, match="Charter invariant violation"):
        IngestionEventEnvelope(
            event_id="e1",
            device_id="d1",
            entity_urn="urn:systemmind:proc:d1:100:1000",
            event_type="PROCESS_SPAWNED",
            event_epoch_ms=1000,
            scan_proves_safe=True,  # type: ignore
        )

    with pytest.raises(ValueError, match="Charter invariant violation"):
        IngestionAnomalyRecord(
            anomaly_id="a1",
            device_id="d1",
            event_id="e1",
            entity_urn="urn:systemmind:proc:d1:100:1000",
            event_type="PROCESS_SPAWNED",
            anomaly_type=OrderingAnomalyType.OUT_OF_ORDER_RETROACTIVE,
            event_epoch_ms=1000,
            high_water_mark_epoch_ms=2000,
            arrival_epoch_ms=2100,
            latency_ms=1100,
            resolution_action=IngestionAction.APPLIED_OUT_OF_ORDER_RETROACTIVE,
            scan_proves_safe=True,  # type: ignore
        )

    # Invalid entity URN
    with pytest.raises(ValueError, match="Invalid entity URN"):
        IngestionEventEnvelope(
            event_id="e1",
            device_id="d1",
            entity_urn="invalid_urn",
            event_type="PROCESS_SPAWNED",
            event_epoch_ms=1000,
        )

    # Empty event_id or device_id
    with pytest.raises(ValueError, match="event_id must not be empty"):
        IngestionEventEnvelope(
            event_id="",
            device_id="d1",
            entity_urn="urn:systemmind:proc:d1:100:1000",
            event_type="PROCESS_SPAWNED",
            event_epoch_ms=1000,
        )


def test_exact_duplicate_event_handling(memory_db: sqlite3.Connection):
    """Validates that resending the exact same event_id is idempotently dropped without crashing."""
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host")

    env = IngestionEventEnvelope(
        event_id="evt-dup-01",
        device_id="test-host",
        entity_urn="urn:systemmind:proc:test-host:101:1000",
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=1000,
        payload={"pid": 101, "binary": "/bin/bash"},
    )

    # First ingestion
    r1 = coord.ingest_event(env)
    assert r1.action == IngestionAction.APPLIED_IN_ORDER
    assert r1.is_duplicate is False

    # Second ingestion (Exact duplicate)
    r2 = coord.ingest_event(env)
    assert r2.action == IngestionAction.DROPPED_DUPLICATE
    assert r2.is_duplicate is True
    assert r2.sequence_number is None
    assert r2.anomaly_record is not None
    assert r2.anomaly_record.anomaly_type == OrderingAnomalyType.EXACT_DUPLICATE_DROPPED

    # Ensure system_events table contains exactly one row
    cursor = memory_db.execute("SELECT COUNT(*) FROM system_events WHERE event_id = 'evt-dup-01';")
    assert cursor.fetchone()[0] == 1


def test_semantic_duplicate_event_handling(memory_db: sqlite3.Connection):
    """Validates multi-sensor corroboration where distinct event_ids report identical semantic events."""
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host")

    # Sensor A (e.g. Endpoint Security)
    env_a = IngestionEventEnvelope(
        event_id="evt-es-100",
        device_id="test-host",
        entity_urn="urn:systemmind:proc:test-host:200:1000",
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=1000,
        payload={"pid": 200, "name": "daemon_x"},
    )
    # Sensor B (e.g. Periodic Process Table diff) reporting the same occurrence
    env_b = IngestionEventEnvelope(
        event_id="evt-proc-diff-200",
        device_id="test-host",
        entity_urn="urn:systemmind:proc:test-host:200:1000",
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=1000,
        payload={"pid": 200, "name": "daemon_x"},
    )

    r1 = coord.ingest_event(env_a)
    assert r1.action == IngestionAction.APPLIED_IN_ORDER

    r2 = coord.ingest_event(env_b)
    assert r2.action == IngestionAction.CORROBORATED_DUPLICATE
    assert r2.is_duplicate is True
    assert r2.anomaly_record is not None
    assert r2.anomaly_record.anomaly_type == OrderingAnomalyType.SEMANTIC_DUPLICATE_CORROBORATED

    stats = coord.get_statistics()
    assert stats.semantic_duplicates_count == 1


def test_burst_coalescing_rapid_file_events(memory_db: sqlite3.Connection):
    """Validates windowed burst coalescing for rapid repetitive mutations within coalesce window."""
    coord = TemporalEventIngestionCoordinator(
        conn=memory_db, device_id="test-host", burst_coalesce_window_ms=100
    )

    file_urn = "urn:systemmind:file:test-host:tmp:rapid.log"
    # Event 1: Initial modify
    e1 = IngestionEventEnvelope(
        event_id="fevt-01",
        device_id="test-host",
        entity_urn=file_urn,
        event_type="FILE_MODIFIED",
        event_epoch_ms=1000,
        payload={"path": "/tmp/rapid.log", "bytes": 100},
    )
    r1 = coord.ingest_event(e1)
    assert r1.action == IngestionAction.APPLIED_IN_ORDER

    # Event 2: Rapid modify 20ms later
    e2 = IngestionEventEnvelope(
        event_id="fevt-02",
        device_id="test-host",
        entity_urn=file_urn,
        event_type="FILE_MODIFIED",
        event_epoch_ms=1020,
        payload={"path": "/tmp/rapid.log", "bytes": 120},
    )
    r2 = coord.ingest_event(e2)
    assert r2.action == IngestionAction.COALESCED_BURST
    assert r2.is_duplicate is True


def test_in_order_causal_lifecycle(memory_db: sqlite3.Connection):
    """Validates normal monotonic in-order process lifecycle from start to exit."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host", graph=graph)

    urn = "urn:systemmind:proc:test-host:501:1000"

    # 1. Spawn at T=1000
    spawn_env = IngestionEventEnvelope(
        event_id="proc-sp-01",
        device_id="test-host",
        entity_urn=urn,
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=1000,
        payload={"pid": 501, "binary": "/usr/bin/curl"},
    )
    r_spawn = coord.ingest_event(spawn_env)
    assert r_spawn.action == IngestionAction.APPLIED_IN_ORDER
    assert coord.get_high_water_mark(urn) == 1000

    node1 = graph.get_entity(urn)
    assert node1 is not None
    assert node1.is_stale is False

    # 2. Exit at T=2000
    exit_env = IngestionEventEnvelope(
        event_id="proc-ex-01",
        device_id="test-host",
        entity_urn=urn,
        event_type="PROCESS_EXITED",
        event_epoch_ms=2000,
        payload={"pid": 501, "exit_code": 0},
    )
    r_exit = coord.ingest_event(exit_env)
    assert r_exit.action == IngestionAction.APPLIED_IN_ORDER
    assert coord.get_high_water_mark(urn) == 2000

    node2 = graph.get_entity(urn)
    assert node2 is not None
    assert node2.is_stale is True
    assert node2.attributes.get("exit_epoch_ms") == 2000


def test_out_of_order_lifecycle_exit_before_start(memory_db: sqlite3.Connection):
    """Validates that receiving an EXIT before a START preserves terminal status and retroactively backfills."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host", graph=graph)

    urn = "urn:systemmind:proc:test-host:777:1000"

    # Step 1: EXIT arrives first at T=3000
    exit_env = IngestionEventEnvelope(
        event_id="ooo-exit",
        device_id="test-host",
        entity_urn=urn,
        event_type="PROCESS_EXITED",
        event_epoch_ms=3000,
        payload={"pid": 777, "exit_code": 1, "exit_status": "SIGNALED"},
    )
    r1 = coord.ingest_event(exit_env)
    assert r1.action == IngestionAction.APPLIED_IN_ORDER
    assert coord.get_high_water_mark(urn) == 3000

    node_exit = graph.get_entity(urn)
    assert node_exit is not None
    assert node_exit.is_stale is True

    # Step 2: START arrives late at T=1000 (< 3000)
    start_env = IngestionEventEnvelope(
        event_id="ooo-start",
        device_id="test-host",
        entity_urn=urn,
        event_type="PROCESS_SPAWNED",
        event_epoch_ms=1000,
        payload={"pid": 777, "ppid": 1, "binary": "/usr/bin/short_task"},
    )
    r2 = coord.ingest_event(start_env)
    assert r2.is_out_of_order is True
    assert r2.action == IngestionAction.RESOLVED_DANGLING_TERMINATION

    # Critical invariant: Node must NEVER be revived as active (is_stale must remain True)
    node_resolved = graph.get_entity(urn)
    assert node_resolved is not None
    assert node_resolved.is_stale is True
    assert node_resolved.attributes["start_epoch_ms"] == 1000
    assert node_resolved.attributes["exit_epoch_ms"] == 3000
    assert node_resolved.attributes["runtime_ms"] == 2000
    assert node_resolved.attributes["binary"] == "/usr/bin/short_task"


def test_out_of_order_state_inversion_prevention(memory_db: sqlite3.Connection):
    """Validates that a delayed older observation cannot overwrite newer state in the active graph."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host", graph=graph)

    urn = "urn:systemmind:host:test-host"

    # Observation at T=2000: Memory usage is 80%
    o_newer = IngestionEventEnvelope(
        event_id="mem-newer",
        device_id="test-host",
        entity_urn=urn,
        event_type="MEMORY_PRESSURE",
        event_epoch_ms=2000,
        payload={"used_percent": 80.0, "status": "WARN"},
    )
    coord.ingest_event(o_newer)
    assert coord.get_high_water_mark(urn) == 2000
    node = graph.get_entity(urn)
    assert node.attributes["used_percent"] == 80.0

    # Delayed observation from T=1000 arrives: Memory usage was 40%
    o_older = IngestionEventEnvelope(
        event_id="mem-older",
        device_id="test-host",
        entity_urn=urn,
        event_type="MEMORY_PRESSURE",
        event_epoch_ms=1000,
        payload={"used_percent": 40.0, "status": "NOMINAL"},
    )
    r_older = coord.ingest_event(o_older)
    assert r_older.is_out_of_order is True
    assert r_older.action == IngestionAction.APPLIED_OUT_OF_ORDER_RETROACTIVE

    # Active graph node must NOT regress to 40.0!
    node_current = graph.get_entity(urn)
    assert node_current.attributes["used_percent"] == 80.0
    assert node_current.attributes["status"] == "WARN"

    # Append-only ledger must contain BOTH events
    events = coord.event_store.query_events(entity_urn=urn)
    assert len(events) == 2


def test_out_of_order_file_deletion_and_modification(memory_db: sqlite3.Connection):
    """Validates that delayed file modification arriving after file deletion keeps the file node deleted/stale."""
    graph = DigitalTwinGraph()
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host", graph=graph)

    file_urn = "urn:systemmind:file:test-host:etc:config.json"

    # 1. FILE_DELETED at T=3000
    del_env = IngestionEventEnvelope(
        event_id="f-del",
        device_id="test-host",
        entity_urn=file_urn,
        event_type="FILE_DELETED",
        event_epoch_ms=3000,
        payload={"path": "/etc/config.json"},
    )
    coord.ingest_event(del_env)
    assert graph.get_entity(file_urn).is_stale is True

    # 2. Delayed FILE_MODIFIED at T=2500
    mod_env = IngestionEventEnvelope(
        event_id="f-mod",
        device_id="test-host",
        entity_urn=file_urn,
        event_type="FILE_MODIFIED",
        event_epoch_ms=2500,
        payload={"path": "/etc/config.json", "sha256": "abc"},
    )
    r_mod = coord.ingest_event(mod_env)
    assert r_mod.is_out_of_order is True
    assert r_mod.action == IngestionAction.APPLIED_OUT_OF_ORDER_RETROACTIVE

    # File node must remain stale (deleted)
    assert graph.get_entity(file_urn).is_stale is True


def test_ledger_append_order_vs_chronological_replay(memory_db: sqlite3.Connection):
    """Validates that ledger sequence numbers reflect ingestion order while timestamps support chronological replay."""
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host")

    urn = "urn:systemmind:app:vscode"
    timestamps = [4000, 1000, 3000, 2000]

    for idx, ts in enumerate(timestamps):
        env = IngestionEventEnvelope(
            event_id=f"seq-evt-{idx}",
            device_id="test-host",
            entity_urn=urn,
            event_type="CONFIG_MUTATED",
            event_epoch_ms=ts,
            payload={"version": f"1.{ts}"},
        )
        coord.ingest_event(env)

    # 1. Query by sequence number (arrival order: 4000, 1000, 3000, 2000)
    cursor = memory_db.execute(
        "SELECT sequence_number, timestamp_epoch_ms FROM system_events WHERE entity_urn = ? ORDER BY sequence_number ASC;",
        (urn,),
    )
    arrival_order = [row[1] for row in cursor.fetchall()]
    assert arrival_order == [4000, 1000, 3000, 2000]

    # 2. Query by timestamp_epoch_ms (chronological order: 1000, 2000, 3000, 4000)
    cursor = memory_db.execute(
        "SELECT sequence_number, timestamp_epoch_ms FROM system_events WHERE entity_urn = ? ORDER BY timestamp_epoch_ms ASC;",
        (urn,),
    )
    chronological_order = [row[1] for row in cursor.fetchall()]
    assert chronological_order == [1000, 2000, 3000, 4000]


def test_deduplication_cache_purge(memory_db: sqlite3.Connection):
    """Validates cleanup of expired deduplication cache records."""
    coord = TemporalEventIngestionCoordinator(conn=memory_db, device_id="test-host")

    now = int(time.time() * 1000)
    old_time = now - 100000

    env = IngestionEventEnvelope(
        event_id="old-evt",
        device_id="test-host",
        entity_urn="urn:systemmind:host:test-host",
        event_type="HEARTBEAT",
        event_epoch_ms=old_time,
    )
    coord.ingest_event(env)

    # Force last_seen_epoch_ms in DB to old_time
    memory_db.execute("UPDATE event_deduplication_cache SET last_seen_epoch_ms = ?;", (old_time,))
    memory_db.commit()

    coord._dedup_cache[env.fingerprint]["last_seen_epoch_ms"] = old_time

    purged = coord.purge_dedup_cache(older_than_epoch_ms=now - 50000)
    assert purged >= 1


def test_ast_safety_zero_ambient_shell():
    """Validates that Day 086 modules execute zero ambient shell commands."""
    files = [
        ROOT_DIR / "src/system_mind/twin/ordering.py",
        ROOT_DIR / "src/system_mind/packaging/event_ordering.py",
        ROOT_DIR / "tools/detect_out_of_order_events.py",
    ]
    for file_path in files:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    assert not (
                        func.attr == "system" and isinstance(func.value, ast.Name) and func.value.id == "os"
                    ), f"Prohibited os.system in {file_path}"
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                        assert kw.value.value is not True, f"Prohibited shell=True in {file_path}"


def test_packaging_validator_audit():
    """Validates that Day 086 packaging validator passes cleanly."""
    result = EventOrderingPackagingValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert len(result.issues) == 0
    assert result.scan_proves_safe is False
