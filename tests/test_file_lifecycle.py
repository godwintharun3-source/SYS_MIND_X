"""Comprehensive unit, integration, and safety invariant tests for Day 078 File Creation and Modification Tracking from Monitored Roots."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Dict, List
import uuid

import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.files.models import FileCategory, FileTrustState
from system_mind.packaging.file_lifecycle import FileLifecycleValidator
from system_mind.twin.event_store import GENESIS_PREV_HASH, SystemEventStore, SystemEventType
from system_mind.twin.file_lifecycle import (
    DEFAULT_MONITORED_ROOTS,
    DEFAULT_PRIVACY_EXCLUSIONS,
    FileDetectionSource,
    FileLifecycleDiff,
    FileLifecycleEvent,
    FileLifecycleEventType,
    FileLifecycleManager,
    FileLifecycleTracker,
    MonitoredRootConfig,
)
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.identity import StableEntityIdGenerator
from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationType

REPO_ROOT = Path(__file__).resolve().parent.parent


def get_full_schema() -> str:
    """Combines all migrations 0001 through 0013 into a complete UP SQL script."""
    migrations_dir = REPO_ROOT / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    script_parts = []
    for mf in migration_files:
        content = mf.read_text(encoding="utf-8")
        up_script = content.split("-- DOWN")[0].replace("-- UP", "")
        script_parts.append(up_script)
    return "\n;\n".join(script_parts)


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database initialized with all schemas."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(get_full_schema())
    return conn


# --- Test 1: Migration 0013 UP and DOWN Lifecycle & Check Constraint ---

def test_migration_0013_up_and_down():
    """Verifies Migration 0013 schema creation, constraint enforcement, and rollback."""
    conn = sqlite3.connect(":memory:")
    # First apply prior migrations 0001..0012
    migrations_dir = REPO_ROOT / "src/system_mind/database/migrations"
    prior_files = sorted([f for f in migrations_dir.glob("*.sql") if f.name < "0013"])
    for pf in prior_files:
        content = pf.read_text(encoding="utf-8")
        conn.executescript(content.split("-- DOWN")[0].replace("-- UP", ""))

    migration_0013 = migrations_dir / "0013_file_lifecycle_events.sql"
    content = migration_0013.read_text(encoding="utf-8")
    up_sql = content.split("-- DOWN")[0].replace("-- UP", "")
    down_sql = content.split("-- DOWN")[1]

    # 1. Apply UP migration
    conn.executescript(up_sql)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='file_lifecycle_events'")
    assert cur.fetchone() is not None

    # Check indexes exist
    cur.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='file_lifecycle_events'")
    indexes = [row[0] for row in cur.fetchall()]
    assert "idx_file_lifecycle_events_device_id" in indexes
    assert "idx_file_lifecycle_events_entity_urn" in indexes
    assert "idx_file_lifecycle_events_event_type" in indexes
    assert "idx_file_lifecycle_events_canonical_path" in indexes
    assert "idx_file_lifecycle_events_monitored_root" in indexes
    assert "idx_file_lifecycle_events_epoch_ms" in indexes
    assert "idx_file_lifecycle_events_created_deleted" in indexes
    assert "idx_file_lifecycle_events_sha256" in indexes

    # 2. Test SC-03 invariant: CHECK (scan_proves_safe = 0)
    valid_stmt = """
    INSERT INTO file_lifecycle_events (
        event_id, device_id, entity_urn, event_type, canonical_path,
        previous_path, monitored_root, volume_id, file_name, file_size_bytes,
        sha256_hash, mime_type, file_category, trust_state, ownership,
        is_directory, is_symlink, is_quarantined, originating_pid,
        originating_proc_urn, originating_user, detection_source,
        observed_at_iso, observed_at_epoch_ms, created_epoch_ms,
        deleted_epoch_ms, metadata_json, scan_proves_safe
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    cur.execute(
        valid_stmt,
        (
            "fevt-valid", "dev-1", "urn:systemmind:file:dev1:vol:hash", "FILE_CREATED",
            "/Applications/Test.app", None, "/Applications", "disk1", "Test.app",
            1024, "abc123hash", "application/octet-stream", "EXECUTABLE_BINARY",
            "UNTRUSTED_UNKNOWN", "USER_MANAGED", 1, 0, 0, None, None, None,
            "FSEVENTS", "2026-11-19T10:00:00Z", 1000, 1000, None, "{}", 0
        )
    )

    # Attempt inserting scan_proves_safe = 1 -> must fail with IntegrityError
    with pytest.raises(sqlite3.IntegrityError):
        cur.execute(
            valid_stmt,
            (
                "fevt-invalid", "dev-1", "urn:systemmind:file:dev1:vol:hash2", "FILE_CREATED",
                "/Applications/Bad.app", None, "/Applications", "disk1", "Bad.app",
                1024, "abc123hash", "application/octet-stream", "EXECUTABLE_BINARY",
                "UNTRUSTED_UNKNOWN", "USER_MANAGED", 1, 0, 0, None, None, None,
                "FSEVENTS", "2026-11-19T10:00:00Z", 1000, 1000, None, "{}", 1  # VIOLATION
            )
        )

    # 3. Apply DOWN migration and verify complete rollback
    conn.executescript(down_sql)
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='file_lifecycle_events'")
    assert cur.fetchone() is None
    conn.close()


# --- Test 2: FileLifecycleEvent Dataclass & Invariants ---

def test_file_lifecycle_event_dataclass_and_invariants():
    """Verifies FileLifecycleEvent validation, SC-03 invariant, and temporal rules."""
    f_urn = StableEntityIdGenerator.generate_file_urn("dev-1", "vol1", "/Applications/App.app").urn
    ev = FileLifecycleEvent(
        event_id="fevt-1",
        device_id="dev-1",
        entity_urn=f_urn,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/Applications/App.app",
        monitored_root="/Applications",
        file_name="App.app",
        created_epoch_ms=1000,
        scan_proves_safe=False,
    )
    assert ev.scan_proves_safe is False
    assert ev.entity_urn.startswith("urn:systemmind:file:")

    # Enforce SC-03 invariant: scan_proves_safe=True must raise ValueError
    with pytest.raises(ValueError, match="Charter invariant violation"):
        FileLifecycleEvent(
            event_id="fevt-bad",
            device_id="dev-1",
            entity_urn=f_urn,
            event_type=FileLifecycleEventType.FILE_CREATED,
            canonical_path="/Applications/App.app",
            monitored_root="/Applications",
            file_name="App.app",
            scan_proves_safe=True,  # type: ignore[arg-type]
        )

    # Inverted temporal rule: deleted_epoch_ms < created_epoch_ms must raise ValueError
    with pytest.raises(ValueError, match="cannot precede created_epoch_ms"):
        FileLifecycleEvent(
            event_id="fevt-inverted",
            device_id="dev-1",
            entity_urn=f_urn,
            event_type=FileLifecycleEventType.FILE_DELETED,
            canonical_path="/Applications/App.app",
            monitored_root="/Applications",
            file_name="App.app",
            created_epoch_ms=2000,
            deleted_epoch_ms=1000,
            scan_proves_safe=False,
        )


# --- Test 3: Monitored Roots & Privacy Exclusions (SC-04) ---

def test_monitored_roots_and_privacy_exclusions():
    """Verifies strict privacy filtering (SC-04) protecting personal and credential directories."""
    # Personal folders must be excluded
    assert FileLifecycleTracker.is_path_excluded("/Users/user/.ssh/id_rsa") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/.gnupg/secring.gpg") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/Library/Keychains/login.keychain") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/.aws/credentials") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/project/.env") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/cert.pem") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/Documents/secret.txt") is True
    assert FileLifecycleTracker.is_path_excluded("/Users/user/Downloads/setup.pkg") is True

    # Monitored system roots must NOT be excluded
    assert FileLifecycleTracker.is_path_excluded("/Applications/Safari.app") is False
    assert FileLifecycleTracker.is_path_excluded("/System/Applications/Calculator.app") is False
    assert FileLifecycleTracker.is_path_excluded("/Library/LaunchDaemons/com.apple.auditd.plist") is False
    assert FileLifecycleTracker.is_path_excluded("/etc/system-mind.conf") is False
    assert FileLifecycleTracker.is_path_excluded("/tmp/build-artifact.bin") is False

    # MonitoredRootConfig invariant
    root_cfg = MonitoredRootConfig(
        root_path="/Applications",
        description="System Applications",
        scan_proves_safe=False,
    )
    assert root_cfg.scan_proves_safe is False
    with pytest.raises(ValueError, match="Charter invariant violation"):
        MonitoredRootConfig(
            root_path="/Applications",
            description="System Applications",
            scan_proves_safe=True,  # type: ignore[arg-type]
        )


# --- Test 4: Directory Snapshot Diffing (Created, Modified, Deleted, Renamed) ---

def test_directory_snapshot_diffing_and_renames():
    """Verifies diff_directory_snapshots detects additions, deletions, modifications, and renames."""
    device_id = "00000000-0000-4000-8000-000000000078"
    volume_id = "vol-1"
    monitored_root = "/Applications"
    t0 = 1700000000000
    t1 = t0 + 10000

    baseline = [
        {"path": "/Applications/Safari.app", "size_bytes": 1000, "sha256": "h_safari_1", "created_at_epoch_ms": t0 - 5000},
        {"path": "/Applications/Editor.app", "size_bytes": 2000, "sha256": "h_rename_match", "created_at_epoch_ms": t0 - 4000},
        {"path": "/Applications/OldTool.app", "size_bytes": 500, "sha256": "h_old_tool", "created_at_epoch_ms": t0 - 3000},
        {"path": "/Users/user/.ssh/id_rsa", "size_bytes": 100, "sha256": "h_secret"},  # Must be ignored
    ]

    current = [
        # Safari modified: size and sha256 changed
        {"path": "/Applications/Safari.app", "size_bytes": 1500, "sha256": "h_safari_2", "created_at_epoch_ms": t0 - 5000},
        # Editor renamed to NewEditor: sha256 matches baseline Editor.app!
        {"path": "/Applications/NewEditor.app", "size_bytes": 2000, "sha256": "h_rename_match", "created_at_epoch_ms": t0 - 4000},
        # NewTool created
        {"path": "/Applications/NewTool.app", "size_bytes": 800, "sha256": "h_new_tool", "created_at_epoch_ms": t1},
        # OldTool deleted (absent in current)
    ]

    diff = FileLifecycleTracker.diff_directory_snapshots(
        baseline_snapshot=baseline,
        current_snapshot=current,
        monitored_root=monitored_root,
        device_id=device_id,
        volume_id=volume_id,
        observed_at_epoch_ms=t1,
    )

    assert diff.total_transitions == 4
    assert len(diff.created_events) == 1
    assert len(diff.modified_events) == 1
    assert len(diff.deleted_events) == 1
    assert len(diff.renamed_events) == 1

    # Check created event
    created_ev = diff.created_events[0]
    assert created_ev.file_name == "NewTool.app"
    assert created_ev.event_type == FileLifecycleEventType.FILE_CREATED

    # Check modified event
    mod_ev = diff.modified_events[0]
    assert mod_ev.file_name == "Safari.app"
    assert mod_ev.file_size_bytes == 1500
    assert mod_ev.metadata["previous_size"] == 1000

    # Check deleted event
    del_ev = diff.deleted_events[0]
    assert del_ev.file_name == "OldTool.app"
    assert del_ev.event_type == FileLifecycleEventType.FILE_DELETED
    assert del_ev.deleted_epoch_ms == t1

    # Check renamed event
    ren_ev = diff.renamed_events[0]
    assert ren_ev.file_name == "NewEditor.app"
    assert ren_ev.previous_path == "/Applications/Editor.app"
    assert ren_ev.event_type == FileLifecycleEventType.FILE_RENAMED


# --- Test 5: FSEvent Notification Translation ---

def test_fsevent_notification_translation():
    """Verifies translating raw FSEvents into typed FileLifecycleEvents."""
    device_id = "00000000-0000-4000-8000-000000000078"
    monitored_root = "/Library/LaunchDaemons"

    # 1. Valid file creation in monitored root
    fs_created = {
        "path": "/Library/LaunchDaemons/com.systemmind.agent.plist",
        "is_created": True,
        "is_modified": False,
        "is_removed": False,
        "is_renamed": False,
        "is_dir": False,
    }
    ev = FileLifecycleTracker.from_fsevent(
        fsevent=fs_created,
        monitored_root=monitored_root,
        device_id=device_id,
        observed_at_epoch_ms=1700000000000,
        originating_pid=123,
    )
    assert ev is not None
    assert ev.event_type == FileLifecycleEventType.FILE_CREATED
    assert ev.canonical_path == "/Library/LaunchDaemons/com.systemmind.agent.plist"
    assert ev.file_category == FileCategory.SYSTEM_CONFIGURATION
    assert ev.originating_pid == 123

    # 2. Path outside monitored root must be rejected
    fs_outside = {
        "path": "/var/log/system.log",
        "is_created": True,
    }
    assert FileLifecycleTracker.from_fsevent(fs_outside, monitored_root, device_id) is None

    # 3. Path matching privacy exclusion must be rejected
    fs_privacy = {
        "path": "/Library/LaunchDaemons/.env",
        "is_created": True,
    }
    assert FileLifecycleTracker.from_fsevent(fs_privacy, monitored_root, device_id) is None


# --- Test 6: Ownership Classification and Category Inference ---

def test_ownership_and_category_inference():
    """Verifies component ownership isolation (SC-02) and file category taxonomy."""
    # Ownership
    assert FileLifecycleTracker.classify_ownership("/System/Library/CoreServices/SystemVersion.plist") == ComponentOwnership.SYSTEM_MANAGED
    assert FileLifecycleTracker.classify_ownership("/sbin/mount") == ComponentOwnership.SYSTEM_MANAGED
    assert FileLifecycleTracker.classify_ownership("/opt/homebrew/bin/git") == ComponentOwnership.VENDOR_MANAGED
    assert FileLifecycleTracker.classify_ownership("/Library/LaunchDaemons/service.plist") == ComponentOwnership.VENDOR_MANAGED
    assert FileLifecycleTracker.classify_ownership("/Applications/Visual Studio Code.app") == ComponentOwnership.USER_MANAGED

    # Category
    assert FileLifecycleTracker.infer_file_category("/usr/lib/libSystem.B.dylib") == FileCategory.EXECUTABLE_BINARY
    assert FileLifecycleTracker.infer_file_category("/usr/local/bin/deploy.sh") == FileCategory.SCRIPT_OR_INTERPRETER_PAYLOAD
    assert FileLifecycleTracker.infer_file_category("/etc/hosts") == FileCategory.SYSTEM_CONFIGURATION
    assert FileLifecycleTracker.infer_file_category("/Applications/App.app", is_dir=True) == FileCategory.ARCHIVE_CONTAINER
    assert FileLifecycleTracker.infer_file_category("/tmp/readme.txt") == FileCategory.PASSIVE_DOCUMENT_DATA


# --- Test 7: Digital Twin Graph Synchronization ---

def test_digital_twin_graph_synchronization():
    """Verifies synchronizing file lifecycle events into the in-memory DigitalTwinGraph."""
    graph = DigitalTwinGraph()
    device_id = "00000000-0000-4000-8000-000000000078"
    host_urn = f"urn:systemmind:host:{device_id}"

    t0 = 1700000000000
    f_urn = StableEntityIdGenerator.generate_file_urn(device_id, "vol1", "/Applications/Tool.app").urn
    proc_urn = StableEntityIdGenerator.generate_process_urn(device_id, 300, t0 - 2000, "/usr/bin/curl").urn

    # Pre-register originating process
    graph.add_entity(
        TwinEntity(
            entity_id=proc_urn,
            entity_type=TwinEntityType.PROCESS,
            ownership=ComponentOwnership.USER_MANAGED,
            attributes={"pid": 300, "process_name": "curl"},
            provenance_source="test_detector",
        )
    )

    create_ev = FileLifecycleEvent(
        event_id="fevt-c",
        device_id=device_id,
        entity_urn=f_urn,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/Applications/Tool.app",
        monitored_root="/Applications",
        file_name="Tool.app",
        file_size_bytes=4096,
        sha256_hash="hash_tool",
        file_category=FileCategory.ARCHIVE_CONTAINER,
        ownership=ComponentOwnership.USER_MANAGED,
        originating_pid=300,
        originating_proc_urn=proc_urn,
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=t0,
        created_epoch_ms=t0,
    )

    mutations = FileLifecycleTracker.sync_with_digital_twin(graph, [create_ev], host_urn=host_urn)
    assert mutations > 0

    # Verify node in graph
    file_entity = graph.get_entity(f_urn)
    assert file_entity is not None
    assert file_entity.entity_type == TwinEntityType.FILESYSTEM_NODE
    assert file_entity.is_stale is False

    # Verify relations: HOST -> CONTAINS -> FILE, PROCESS -> WRITES_TO -> FILE
    contains_rel = graph.get_relationship(f"rel_{StableEntityIdGenerator.hash_token(f'{host_urn}:CONTAINS:{f_urn}', 16)}")
    assert contains_rel is not None
    assert contains_rel.relation_type == TwinRelationType.CONTAINS

    writes_rel = graph.get_relationship(f"rel_{StableEntityIdGenerator.hash_token(f'{proc_urn}:WRITES_TO:{f_urn}', 16)}")
    assert writes_rel is not None
    assert writes_rel.relation_type == TwinRelationType.WRITES_TO

    # Simulate deletion
    del_ev = FileLifecycleEvent(
        event_id="fevt-d",
        device_id=device_id,
        entity_urn=f_urn,
        event_type=FileLifecycleEventType.FILE_DELETED,
        canonical_path="/Applications/Tool.app",
        monitored_root="/Applications",
        file_name="Tool.app",
        observed_at_iso="2026-11-19T10:00:10Z",
        observed_at_epoch_ms=t0 + 10000,
        created_epoch_ms=t0,
        deleted_epoch_ms=t0 + 10000,
    )
    FileLifecycleTracker.sync_with_digital_twin(graph, [del_ev], host_urn=host_urn)

    # Invariant: Deleted file is marked stale, NEVER deleted from graph history
    updated_file = graph.get_entity(f_urn)
    assert updated_file is not None
    assert updated_file.is_stale is True
    assert updated_file.attributes["stale_reason"] == "FILE_DELETED"


# --- Test 8: Append-Only Event Store Cryptographic Hash Chaining ---

def test_event_store_cryptographic_hash_chaining(memory_db: sqlite3.Connection):
    """Verifies file lifecycle transitions integrate into SystemEventStore with SHA-256 hash chaining."""
    event_store = SystemEventStore(memory_db)
    device_id = "00000000-0000-4000-8000-000000000078"

    t0 = 1700000000000
    f_urn = StableEntityIdGenerator.generate_file_urn(device_id, "vol1", "/tmp/artifact.bin").urn

    create_ev = FileLifecycleEvent(
        event_id="fevt-c",
        device_id=device_id,
        entity_urn=f_urn,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/tmp/artifact.bin",
        monitored_root="/tmp",
        file_name="artifact.bin",
        created_epoch_ms=t0,
        observed_at_epoch_ms=t0,
    )

    del_ev = FileLifecycleEvent(
        event_id="fevt-d",
        device_id=device_id,
        entity_urn=f_urn,
        event_type=FileLifecycleEventType.FILE_DELETED,
        canonical_path="/tmp/artifact.bin",
        monitored_root="/tmp",
        file_name="artifact.bin",
        created_epoch_ms=t0,
        deleted_epoch_ms=t0 + 500,
        observed_at_epoch_ms=t0 + 500,
    )

    recs = FileLifecycleTracker.sync_with_event_store([create_ev, del_ev], event_store)
    assert len(recs) == 2
    assert recs[0].event_type == SystemEventType.FILE_CREATED.value
    assert recs[1].event_type == SystemEventType.FILE_DELETED.value

    # Verify unbroken cryptographic hash chain
    is_valid, count, err = event_store.verify_chain_integrity()
    assert is_valid is True
    assert count == 2
    assert err is None


# --- Test 9: Persistence, Point-in-Time Reconstruction, and Mutation History ---

def test_file_lifecycle_persistence_and_point_in_time(memory_db: sqlite3.Connection):
    """Verifies relational persistence, historical point-in-time file query, and mutation trail."""
    device_id = "00000000-0000-4000-8000-000000000078"
    monitored_root = "/Library/LaunchDaemons"
    t0 = 1700000000000

    # File 1: permanent_daemon (created at t0 - 50,000 ms, never deleted)
    urn_daemon = StableEntityIdGenerator.generate_file_urn(device_id, "vol", "/Library/LaunchDaemons/com.apple.sysmond.plist").urn
    ev_daemon = FileLifecycleEvent(
        event_id="fevt-daemon",
        device_id=device_id,
        entity_urn=urn_daemon,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/Library/LaunchDaemons/com.apple.sysmond.plist",
        monitored_root=monitored_root,
        file_name="com.apple.sysmond.plist",
        file_size_bytes=1200,
        sha256_hash="hash_sysmond_v1",
        created_epoch_ms=t0 - 50000,
        observed_at_epoch_ms=t0 - 50000,
    )

    # File 2: temp_worker (created at t0 + 1,000 ms, deleted at t0 + 4,000 ms)
    urn_worker = StableEntityIdGenerator.generate_file_urn(device_id, "vol", "/Library/LaunchDaemons/temp_worker.plist").urn
    ev_worker_create = FileLifecycleEvent(
        event_id="fevt-w-create",
        device_id=device_id,
        entity_urn=urn_worker,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/Library/LaunchDaemons/temp_worker.plist",
        monitored_root=monitored_root,
        file_name="temp_worker.plist",
        file_size_bytes=600,
        sha256_hash="hash_worker_v1",
        created_epoch_ms=t0 + 1000,
        observed_at_epoch_ms=t0 + 1000,
    )
    ev_worker_delete = FileLifecycleEvent(
        event_id="fevt-w-del",
        device_id=device_id,
        entity_urn=urn_worker,
        event_type=FileLifecycleEventType.FILE_DELETED,
        canonical_path="/Library/LaunchDaemons/temp_worker.plist",
        monitored_root=monitored_root,
        file_name="temp_worker.plist",
        file_size_bytes=600,
        sha256_hash="hash_worker_v1",
        created_epoch_ms=t0 + 1000,
        deleted_epoch_ms=t0 + 4000,
        observed_at_epoch_ms=t0 + 4000,
    )

    # File 3: late_service (created at t0 + 6,000 ms)
    urn_late = StableEntityIdGenerator.generate_file_urn(device_id, "vol", "/Library/LaunchDaemons/late_service.plist").urn
    ev_late = FileLifecycleEvent(
        event_id="fevt-late",
        device_id=device_id,
        entity_urn=urn_late,
        event_type=FileLifecycleEventType.FILE_CREATED,
        canonical_path="/Library/LaunchDaemons/late_service.plist",
        monitored_root=monitored_root,
        file_name="late_service.plist",
        file_size_bytes=900,
        sha256_hash="hash_late_v1",
        created_epoch_ms=t0 + 6000,
        observed_at_epoch_ms=t0 + 6000,
    )

    FileLifecycleManager.record_events(memory_db, [ev_daemon, ev_worker_create, ev_worker_delete, ev_late])

    # Query events
    events = FileLifecycleManager.get_events(memory_db, device_id=device_id)
    assert len(events) == 4

    # Point-in-time check 1: at t = t0 + 2000 ms -> daemon and temp_worker are active
    active_2000 = FileLifecycleManager.get_files_at(memory_db, target_epoch_ms=t0 + 2000, monitored_root=monitored_root, device_id=device_id)
    active_names_2000 = {f["file_name"] for f in active_2000}
    assert active_names_2000 == {"com.apple.sysmond.plist", "temp_worker.plist"}

    # Point-in-time check 2: at t = t0 + 5000 ms -> temp_worker was deleted at 4000 ms, late_service not yet created
    active_5000 = FileLifecycleManager.get_files_at(memory_db, target_epoch_ms=t0 + 5000, monitored_root=monitored_root, device_id=device_id)
    active_names_5000 = {f["file_name"] for f in active_5000}
    assert active_names_5000 == {"com.apple.sysmond.plist"}

    # Point-in-time check 3: at t = t0 + 7000 ms -> daemon and late_service are active
    active_7000 = FileLifecycleManager.get_files_at(memory_db, target_epoch_ms=t0 + 7000, monitored_root=monitored_root, device_id=device_id)
    active_names_7000 = {f["file_name"] for f in active_7000}
    assert active_names_7000 == {"com.apple.sysmond.plist", "late_service.plist"}

    # Mutation history for temp_worker
    history = FileLifecycleManager.get_file_mutation_history(memory_db, urn_worker)
    assert len(history) == 2
    assert history[0].event_type == FileLifecycleEventType.FILE_CREATED
    assert history[1].event_type == FileLifecycleEventType.FILE_DELETED


# --- Test 10: AST Zero-Ambient-Shell Safety and Packaging Audit ---

def test_file_lifecycle_packaging_and_ast_safety():
    """Verifies that FileLifecycleValidator completes with zero issues and verifies SC-01 AST safety."""
    result = FileLifecycleValidator.audit(REPO_ROOT)
    assert result.valid is True
    assert result.issues == ()
    assert result.file_lifecycle_present is True
    assert result.design_note_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_lifecycle_valid is True
    assert result.scan_proves_safe is False
