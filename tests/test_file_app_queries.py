"""Unit, integration, and safety tests for Day 083 File-to-Application Relationship Queries."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.packaging.file_app_queries import FileAppQueriesValidator
from system_mind.twin.file_app_queries import (
    ApplicationFileFootprintSummary,
    FileAppQueryEngine,
    FileApplicationBinding,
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
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0018 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


def test_migration_0018_up_and_down_lifecycle():
    """Validates that migration 0018 applies UP cleanly and reverses DOWN completely."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"

    # Apply 0001 to 0017
    for i in range(1, 18):
        mig = list(mig_dir.glob(f"{i:04d}_*.sql"))[0]
        up_sql = mig.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    # Apply 0018 UP
    mig_18 = list(mig_dir.glob("0018_*.sql"))[0]
    content_18 = mig_18.read_text(encoding="utf-8")
    up_18, down_18 = content_18.split("-- DOWN")
    conn.executescript(up_18.replace("-- UP", ""))

    # Verify view and indexes exist
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views = {r[0] for r in cursor.fetchall()}
    assert "v_file_application_mutations" in views

    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = {r[0] for r in cursor.fetchall()}
    assert "idx_file_lifecycle_proc_urn" in indexes
    assert "idx_file_lifecycle_pid_epoch" in indexes
    assert "idx_file_lifecycle_path_prefix" in indexes

    # Apply 0018 DOWN
    conn.executescript(down_18)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views_down = {r[0] for r in cursor.fetchall()}
    assert "v_file_application_mutations" not in views_down

    conn.close()


def test_file_application_binding_dataclass_invariants():
    """Validates charter invariants SC-03 and confidence/staleness bounds on models."""
    # SC-03 check on FileApplicationBinding
    with pytest.raises(ValueError, match="SC-03 violation"):
        FileApplicationBinding(
            file_event_id="fe-1",
            device_id="dev-1",
            file_urn="urn:file:1",
            canonical_path="/path/test",
            file_name="test",
            file_event_type="FILE_CREATED",
            scan_proves_safe=True,
        )

    # Invalid confidence score
    with pytest.raises(ValueError, match="Confidence score"):
        FileApplicationBinding(
            file_event_id="fe-1",
            device_id="dev-1",
            file_urn="urn:file:1",
            canonical_path="/path/test",
            file_name="test",
            file_event_type="FILE_CREATED",
            confidence_score=1.2,
        )

    # Invalid staleness score
    with pytest.raises(ValueError, match="Staleness score"):
        FileApplicationBinding(
            file_event_id="fe-1",
            device_id="dev-1",
            file_urn="urn:file:1",
            canonical_path="/path/test",
            file_name="test",
            file_event_type="FILE_CREATED",
            staleness_score=-0.5,
        )

    # SC-03 check on ApplicationFileFootprintSummary
    with pytest.raises(ValueError, match="SC-03 violation"):
        ApplicationFileFootprintSummary(
            app_entity_urn="urn:app:1",
            app_bundle_id="com.test",
            app_name="Test",
            app_ownership="USER_MANAGED",
            total_files_mutated=1,
            active_files_count=1,
            deleted_files_count=0,
            total_bytes_written=100,
            quarantined_files_count=0,
            earliest_mutation_epoch_ms=100,
            latest_mutation_epoch_ms=200,
            scan_proves_safe=True,
        )


def test_resolve_app_for_file_path():
    """Validates deterministic bundle path resolution for application constituent files."""
    # File inside standard app bundle
    urn1 = FileAppQueryEngine.resolve_app_for_file_path("/Applications/Slack.app/Contents/Info.plist")
    assert urn1 == "urn:systemmind:app:slack"

    # File inside helper or nested framework
    urn2 = FileAppQueryEngine.resolve_app_for_file_path(
        "/Applications/Visual Studio Code.app/Contents/Frameworks/Electron Framework.framework/Versions/A/Resources/en.lproj/locale.pak"
    )
    assert urn2 == "urn:systemmind:app:visual-studio-code"

    # Non-app files
    assert FileAppQueryEngine.resolve_app_for_file_path("/Users/Shared/Documents/report.pdf") is None
    assert FileAppQueryEngine.resolve_app_for_file_path("/tmp/test.tmp") is None
    assert FileAppQueryEngine.resolve_app_for_file_path("") is None


def test_query_files_modified_by_application(memory_db: sqlite3.Connection):
    """Validates querying files modified by an application (active and deleted)."""
    conn = memory_db
    device_id = "dev-file-app-01"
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
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES ('p-slack-1', ?, 'urn:proc:slack:1', 'PROCESS_SPAWNED', 2001, 1, 'Slack', '/bin/slack', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:slack', '{}', 0)
        """,
        (device_id, t0, t0),
    )

    # 1 active file, 1 deleted file
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES 
        ('f-1', ?, 'urn:file:1', 'FILE_CREATED', '/Users/Shared/doc.pdf', NULL, '/Users/Shared', 'vol-1', 'doc.pdf', 5000, 'h1', 'application/pdf', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0, 2001, 'urn:proc:slack:1', 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0),
        ('f-2', ?, 'urn:file:2', 'FILE_DELETED', '/Users/Shared/cache.tmp', NULL, '/Users/Shared', 'vol-1', 'cache.tmp', 1000, 'h2', 'application/octet-stream', 'PASSIVE_DOCUMENT_DATA', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 0, 0, 0, 2001, 'urn:proc:slack:1', 'u', 'fsevents', 'iso', ?, ?, ?, '{}', 0)
        """,
        (device_id, t0 + 1000, t0 + 1000, device_id, t0 + 2000, t0 + 2000, t0 + 8000),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)

    # Query active only
    active_files = engine.query_files_modified_by_application("urn:app:slack", device_id, include_deleted=False)
    assert len(active_files) == 1
    assert active_files[0].canonical_path == "/Users/Shared/doc.pdf"
    assert active_files[0].is_active_file is True
    assert active_files[0].app_name == "Slack"

    # Query all (including deleted)
    all_files = engine.query_files_modified_by_application("urn:app:slack", device_id, include_deleted=True)
    assert len(all_files) == 2
    paths = {f.canonical_path for f in all_files}
    assert paths == {"/Users/Shared/doc.pdf", "/Users/Shared/cache.tmp"}


def test_query_application_for_file(memory_db: sqlite3.Connection):
    """Validates reverse resolution of owning application for runtime created and package files."""
    conn = memory_db
    device_id = "dev-rev-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:editor', ?, 'com.editor', 'Editor', '2.0', '/Applications/Editor.app', 'USER_MANAGED', '{}', 't', 'p', 0)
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
        ) VALUES ('p-ed-1', ?, 'urn:proc:ed:1', 'PROCESS_SPAWNED', 3001, 1, 'Editor', '/bin/ed', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:editor', '{}', 0)
        """,
        (device_id, t0, t0),
    )
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES ('f-ed-1', ?, 'urn:file:work', 'FILE_CREATED', '/Users/Shared/project.txt', NULL, '/Users/Shared', 'vol-1', 'project.txt', 256, 'h1', 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0, 3001, 'urn:proc:ed:1', 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0)
        """,
        (device_id, t0 + 500, t0 + 500),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)

    # 1. Reverse lookup by file path (runtime created)
    binding = engine.query_application_for_file("/Users/Shared/project.txt", device_id)
    assert binding is not None
    assert binding.app_name == "Editor"
    assert binding.app_entity_urn == "urn:app:editor"
    assert binding.binding_type == "RUNTIME_MUTATION"

    # 2. Reverse lookup by file URN
    binding_urn = engine.query_application_for_file("urn:file:work", device_id)
    assert binding_urn is not None
    assert binding_urn.app_name == "Editor"

    # 3. Lookup for constituent package file inside Editor.app
    binding_pkg = engine.query_application_for_file("/Applications/Editor.app/Contents/Info.plist", device_id)
    assert binding_pkg is not None
    assert binding_pkg.app_name == "Editor"
    assert binding_pkg.binding_type == "PACKAGE_CONSTITUENT"

    # 4. Non-existent file
    assert engine.query_application_for_file("/nonexistent/file.xyz", device_id) is None


def test_query_application_package_files(memory_db: sqlite3.Connection):
    """Validates querying constituent files located inside an application package bundle."""
    conn = memory_db
    device_id = "dev-pkg-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:terminal', ?, 'com.apple.Terminal', 'Terminal', '2.14', '/System/Applications/Utilities/Terminal.app', 'SYSTEM_MANAGED', '{}', 't', 'p', 0)
        """,
        (device_id,),
    )

    # Seed 2 constituent package files inside Terminal.app
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES 
        ('f-pkg-1', ?, 'urn:file:term:plist', 'FILE_CREATED', '/System/Applications/Utilities/Terminal.app/Contents/Info.plist', NULL, '/System', 'vol-1', 'Info.plist', 2048, 'h1', 'application/xml', 'SYSTEM_CONFIGURATION', 'VENDOR_SIGNED_VERIFIED', 'SYSTEM_MANAGED', 0, 0, 0, NULL, NULL, 'root', 'inventory', 'iso', ?, ?, NULL, '{}', 0),
        ('f-pkg-2', ?, 'urn:file:term:bin', 'FILE_CREATED', '/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal', NULL, '/System', 'vol-1', 'Terminal', 500000, 'h2', 'application/x-mach-binary', 'EXECUTABLE_BINARY', 'VENDOR_SIGNED_VERIFIED', 'SYSTEM_MANAGED', 0, 0, 0, NULL, NULL, 'root', 'inventory', 'iso', ?, ?, NULL, '{}', 0)
        """,
        (device_id, t0, t0, device_id, t0, t0),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)
    pkg_files = engine.query_application_package_files("urn:app:terminal", device_id)

    assert len(pkg_files) == 2
    names = {f.file_name for f in pkg_files}
    assert names == {"Info.plist", "Terminal"}
    assert all(f.binding_type == "PACKAGE_CONSTITUENT" for f in pkg_files)
    assert all(f.app_ownership == "SYSTEM_MANAGED" for f in pkg_files)


def test_query_unassociated_file_mutations(memory_db: sqlite3.Connection):
    """Validates segregation of standalone system file mutations not attributed to applications."""
    conn = memory_db
    device_id = "dev-unassoc-01"
    t0 = 1700000000000

    # 1 unassociated file (created by launchd PID 1 with no app_entity_urn)
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES ('p-daemon', ?, 'urn:proc:daemon:1', 'PROCESS_SPAWNED', 1, 0, 'launchd', '/sbin/launchd', '', 'root', 0, ?, NULL, NULL, 'UNKNOWN', NULL, 'SYSTEM_MANAGED', 's', 'iso', ?, NULL, NULL, '{}', 0)
        """,
        (device_id, t0, t0),
    )
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES ('f-sys-1', ?, 'urn:file:sys:log', 'FILE_CREATED', '/var/log/system.log', NULL, '/var', 'vol-1', 'system.log', 10240, 'h1', 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'SYSTEM_CORE_IMMUTABLE', 'SYSTEM_MANAGED', 0, 0, 0, 1, 'urn:proc:daemon:1', 'root', 'fsevents', 'iso', ?, ?, NULL, '{}', 0)
        """,
        (device_id, t0 + 100, t0 + 100),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)
    unassoc = engine.query_unassociated_file_mutations(device_id, only_active=True)

    assert len(unassoc) == 1
    assert unassoc[0].file_name == "system.log"
    assert unassoc[0].app_entity_urn is None
    assert unassoc[0].app_bundle_id == "UNASSOCIATED"
    assert unassoc[0].originating_process_name == "launchd"


def test_point_in_time_historical_reconstruction(memory_db: sqlite3.Connection):
    """Validates historical reconstruction of active file-to-application mutations at T_hist."""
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
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES ('p-safari-1', ?, 'urn:proc:safari:1', 'PROCESS_SPAWNED', 1001, 1, 'Safari', '/bin/safari', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'SYSTEM_MANAGED', 's', 'iso', ?, NULL, 'urn:app:safari', '{}', 0)
        """,
        (device_id, t0, t0),
    )

    # File 1 created at t0 + 1000, never deleted
    # File 2 created at t0 + 2000, deleted at t0 + 5000
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES 
        ('f-h1', ?, 'urn:file:h1', 'FILE_CREATED', '/Users/Shared/perm.txt', NULL, '/Users/Shared', 'vol-1', 'perm.txt', 100, 'h1', 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0, 1001, 'urn:proc:safari:1', 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0),
        ('f-h2', ?, 'urn:file:h2', 'FILE_DELETED', '/Users/Shared/temp.txt', NULL, '/Users/Shared', 'vol-1', 'temp.txt', 200, 'h2', 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 0, 0, 0, 1001, 'urn:proc:safari:1', 'u', 'fsevents', 'iso', ?, ?, ?, '{}', 0)
        """,
        (device_id, t0 + 1000, t0 + 1000, device_id, t0 + 2000, t0 + 2000, t0 + 5000),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)

    # At t0 + 1500: only file 1 exists
    state_t1 = engine.query_file_app_state_at(t0 + 1500, device_id)
    assert len(state_t1) == 1
    assert state_t1[0].file_name == "perm.txt"

    # At t0 + 3000: both file 1 and file 2 exist
    state_t2 = engine.query_file_app_state_at(t0 + 3000, device_id)
    assert len(state_t2) == 2
    assert {f.file_name for f in state_t2} == {"perm.txt", "temp.txt"}

    # At t0 + 6000: file 2 deleted; only file 1 exists
    state_t3 = engine.query_file_app_state_at(t0 + 6000, device_id)
    assert len(state_t3) == 1
    assert state_t3[0].file_name == "perm.txt"


def test_query_application_file_footprint(memory_db: sqlite3.Connection):
    """Validates application file footprint and impact metrics aggregation."""
    conn = memory_db
    device_id = "dev-footprint-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES ('urn:app:builder', ?, 'com.builder', 'Builder', '1.0', '/Applications/Builder.app', 'USER_MANAGED', '{}', 't', 'p', 0)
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
        ) VALUES ('p-b-1', ?, 'urn:proc:b:1', 'PROCESS_SPAWNED', 901, 1, 'Builder', '/bin/b', '', 'u', 501, ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 's', 'iso', ?, NULL, 'urn:app:builder', '{}', 0)
        """,
        (device_id, t0, t0),
    )

    # 1 active file (1000 bytes, USER_ATTESTED), 1 quarantined file (2000 bytes, QUARANTINED), 1 deleted file (500 bytes, UNTRUSTED_UNKNOWN)
    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES 
        ('f-fp-1', ?, 'urn:file:fp:1', 'FILE_CREATED', '/Users/Shared/a.dat', NULL, '/Users/Shared', 'vol-1', 'a.dat', 1000, 'h1', 'app/octet', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0, 901, 'urn:proc:b:1', 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0),
        ('f-fp-2', ?, 'urn:file:fp:2', 'FILE_CREATED', '/Users/Shared/b.pkg', NULL, '/Users/Shared', 'vol-1', 'b.pkg', 2000, 'h2', 'app/pkg', 'ARCHIVE_CONTAINER', 'QUARANTINED', 'USER_MANAGED', 0, 0, 1, 901, 'urn:proc:b:1', 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0),
        ('f-fp-3', ?, 'urn:file:fp:3', 'FILE_DELETED', '/Users/Shared/c.tmp', NULL, '/Users/Shared', 'vol-1', 'c.tmp', 500, 'h3', 'app/tmp', 'PASSIVE_DOCUMENT_DATA', 'UNTRUSTED_UNKNOWN', 'USER_MANAGED', 0, 0, 0, 901, 'urn:proc:b:1', 'u', 'fsevents', 'iso', ?, ?, ?, '{}', 0)
        """,
        (device_id, t0 + 100, t0 + 100, device_id, t0 + 200, t0 + 200, device_id, t0 + 300, t0 + 300, t0 + 400),
    )
    conn.commit()

    engine = FileAppQueryEngine(conn)
    footprints = engine.query_application_file_footprint(device_id)

    assert len(footprints) == 1
    fp = footprints[0]
    assert fp.app_name == "Builder"
    assert fp.total_files_mutated == 3
    assert fp.active_files_count == 2
    assert fp.deleted_files_count == 1
    assert fp.total_bytes_written == 3500
    assert fp.quarantined_files_count == 1
    assert fp.trust_state_distribution == {
        "USER_ATTESTED": 1,
        "QUARANTINED": 1,
        "UNTRUSTED_UNKNOWN": 1,
    }
    assert fp.scan_proves_safe is False


def test_sync_from_graph(memory_db: sqlite3.Connection):
    """Validates synchronization of process-to-file WRITES_TO edges from in-memory DigitalTwinGraph."""
    conn = memory_db
    device_id = "dev-sync-01"
    t0 = 1700000000000

    conn.execute(
        """
        INSERT INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
            monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
            originating_pid, originating_proc_urn, originating_user, detection_source,
            observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
            metadata_json, scan_proves_safe
        ) VALUES ('f-unlinked', ?, 'urn:systemmind:file:sync:doc1', 'FILE_CREATED', '/Users/Shared/sync.txt', NULL, '/Users/Shared', 'vol-1', 'sync.txt', 100, 'h', 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED', 'USER_MANAGED', 0, 0, 0, NULL, NULL, 'u', 'fsevents', 'iso', ?, ?, NULL, '{}', 0)
        """,
        (device_id, t0, t0),
    )
    conn.commit()

    graph = DigitalTwinGraph()
    proc_entity = TwinEntity(
        entity_id="urn:systemmind:proc:sync:5555",
        entity_type=TwinEntityType.PROCESS,
        ownership=ComponentOwnership.USER_MANAGED,
        provenance_source="graph_test",
    )
    file_entity = TwinEntity(
        entity_id="urn:systemmind:file:sync:doc1",
        entity_type=TwinEntityType.FILESYSTEM_NODE,
        ownership=ComponentOwnership.USER_MANAGED,
        provenance_source="graph_test",
    )
    graph.add_entity(proc_entity)
    graph.add_entity(file_entity)

    edge = TwinRelationship(
        relation_id="rel_writes_5555",
        source_id="urn:systemmind:proc:sync:5555",
        target_id="urn:systemmind:file:sync:doc1",
        relation_type=TwinRelationType.WRITES_TO,
    )
    graph.add_relationship(edge)

    engine = FileAppQueryEngine(conn)
    synced = engine.sync_from_graph(graph)
    assert synced == 1

    # Verify originating_proc_urn was updated
    cursor = conn.cursor()
    cursor.execute("SELECT originating_proc_urn FROM file_lifecycle_events WHERE entity_urn = 'urn:systemmind:file:sync:doc1'")
    row = cursor.fetchone()
    assert row is not None
    assert row[0] == "urn:systemmind:proc:sync:5555"


def test_ast_safety_zero_ambient_shell():
    """Validates that query modules and CLI tools contain zero ambient shell execution calls (SC-01)."""
    targets = [
        ROOT_DIR / "src/system_mind/twin/file_app_queries.py",
        ROOT_DIR / "src/system_mind/packaging/file_app_queries.py",
        ROOT_DIR / "tools/detect_file_app_queries.py",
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
    """Validates that FileAppQueriesValidator returns valid=True and 0 packaging issues."""
    audit = FileAppQueriesValidator.audit(ROOT_DIR)
    assert audit.valid is True, f"Audit failed with issues: {audit.issues}"
    assert len(audit.issues) == 0
    assert audit.scan_proves_safe is False
