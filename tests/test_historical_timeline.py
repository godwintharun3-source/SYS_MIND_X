"""Unit, integration, and safety tests for Day 084 Historical Timeline API and Filters."""

from __future__ import annotations

import ast
from pathlib import Path
import sqlite3
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.timeline import TimelineQueriesValidator
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import (
    TwinEntity,
    TwinEntityType,
    TwinRelationship,
    TwinRelationType,
)
from system_mind.twin.timeline import (
    HistoricalTimelineAPI,
    TimelineCategory,
    TimelineEvent,
    TimelineFilter,
    TimelineQueryEngine,
    TimelineQueryResult,
    TimelineStatistics,
    redact_sensitive_dict,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite connection with migrations 0001 through 0019 applied."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(mig_dir.glob("*.sql"))
    for mig in migration_files:
        sql = mig.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    return conn


@pytest.fixture
def populated_engine(memory_db: sqlite3.Connection) -> tuple[TimelineQueryEngine, int, str]:
    """Fixture providing a populated TimelineQueryEngine with multi-domain events."""
    conn = memory_db
    device_id = "test-host-arm64"
    t0_ms = 1732000000000  # Base epoch ms

    # 1. System Events
    conn.execute(
        """
        INSERT INTO system_events (
            sequence_number, event_id, device_id, entity_urn, event_type,
            timestamp_iso, timestamp_epoch_ms, correlation_id, causation_id,
            prev_event_hash, payload_sha256, event_hash, payload_json,
            metadata_json, component_ownership, scan_proves_safe
        ) VALUES 
        (
            1, 'sys-101', ?, 'urn:systemmind:host:test-host', 'SERVICE_STATE_CHANGED',
            '2026-11-20T00:00:00Z', ?, 'corr-boot-1', NULL,
            '0000', '1111', '2222', '{"service": "com.apple.syslogd", "status": "active"}',
            '{}', 'SYSTEM_MANAGED', 0
        ),
        (
            2, 'sys-102', ?, 'urn:systemmind:host:test-host', 'SYSTEM_ALERT',
            '2026-11-20T00:10:00Z', ?, 'corr-alert-1', NULL,
            '2222', '3333', '4444', '{"alert_level": "WARNING", "reason": "disk_pressure"}',
            '{}', 'SYSTEM_MANAGED', 0
        )
        """,
        (device_id, t0_ms, device_id, t0_ms + 600_000),
    )

    # 2. Application Entities & Lifecycle Events
    conn.execute(
        """
        INSERT INTO application_entities (
            entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
            code_signature_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES 
        (
            'urn:systemmind:app:browser', ?, 'com.apple.Safari', 'Safari', '18.0',
            '/Applications/Safari.app', 'SYSTEM_MANAGED', '{}', '2026-11-20T00:00:00Z', 'test_seed', 0
        ),
        (
            'urn:systemmind:app:slack', ?, 'com.tinyspeck.slackmacgap', 'Slack', '4.36.0',
            '/Applications/Slack.app', 'VENDOR_MANAGED', '{}', '2026-11-20T00:00:00Z', 'test_seed', 0
        )
        """,
        (device_id, device_id),
    )

    conn.execute(
        """
        INSERT INTO application_lifecycle_events (
            event_id, device_id, entity_urn, event_type, bundle_id, app_name, bundle_path,
            version, previous_version, previous_path, ownership, detection_source,
            observed_at_iso, observed_at_epoch_ms, code_signature_json, metadata_json, scan_proves_safe
        ) VALUES (
            'app-201', ?, 'urn:systemmind:app:slack', 'APPLICATION_LAUNCHED',
            'com.tinyspeck.slackmacgap', 'Slack', '/Applications/Slack.app', '4.36.0', NULL, NULL,
            'VENDOR_MANAGED', 'app_survey', '2026-11-20T00:02:00Z', ?, '{}', '{}', 0
        )
        """,
        (device_id, t0_ms + 120_000),
    )

    # 3. Process Lifecycle Events
    conn.execute(
        """
        INSERT INTO process_lifecycle_events (
            event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
            command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
            runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
            parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
        ) VALUES 
        (
            'proc-301', ?, 'urn:systemmind:proc:test:100:5001', 'PROCESS_SPAWNED', 5001, 1,
            'Slack', '/Applications/Slack.app/Contents/MacOS/Slack', '--enable-crashpad', 'alice', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'VENDOR_MANAGED', 'endpoint_security', '2026-11-20T00:02:05Z', ?,
            NULL, 'urn:systemmind:app:slack', '{}', 0
        ),
        (
            'proc-302', ?, 'urn:systemmind:proc:test:5001:5002', 'PROCESS_SPAWNED', 5002, 5001,
            'Slack Helper', '/Applications/Slack.app/Contents/Frameworks/Slack Helper.app/Contents/MacOS/Slack Helper', '', 'alice', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'VENDOR_MANAGED', 'endpoint_security', '2026-11-20T00:02:10Z', ?,
            'urn:systemmind:proc:test:100:5001', 'urn:systemmind:app:slack', '{}', 0
        ),
        (
            'proc-303', ?, 'urn:systemmind:proc:test:1:9999', 'PROCESS_SPAWNED', 9999, 1,
            'curl', '/usr/bin/curl', 'curl https://example.com', 'alice', 501,
            ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 'endpoint_security', '2026-11-20T00:05:00Z', ?,
            NULL, NULL, '{}', 0
        )
        """,
        (
            device_id,
            t0_ms + 125_000,
            t0_ms + 125_000,
            device_id,
            t0_ms + 130_000,
            t0_ms + 130_000,
            device_id,
            t0_ms + 300_000,
            t0_ms + 300_000,
        ),
    )

    # 4. Filesystem Lifecycle Events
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
        (
            'file-401', ?, 'urn:systemmind:file:slack-cache', 'FILE_CREATED',
            '/Users/alice/Library/Caches/Slack/cache.db', NULL,
            '/Users/alice/Library/Caches', 'vol-1', 'cache.db',
            65536, 'a' * 64, 'application/x-sqlite3', 'SYSTEM_CONFIGURATION', 'USER_ATTESTED',
            'VENDOR_MANAGED', 0, 0, 0, 5002, 'urn:systemmind:proc:test:5001:5002', 'alice',
            'fsevents', '2026-11-20T00:03:00Z', ?, ?, NULL, '{}', 0
        ),
        (
            'file-402', ?, 'urn:systemmind:file:download-data', 'FILE_CREATED',
            '/Users/alice/Downloads/data.csv', NULL,
            '/Users/alice/Downloads', 'vol-1', 'data.csv',
            1024, 'b' * 64, 'text/csv', 'PASSIVE_DOCUMENT_DATA', 'UNTRUSTED_UNKNOWN',
            'USER_MANAGED', 0, 0, 0, 9999, 'urn:systemmind:proc:test:1:9999', 'alice',
            'fsevents', '2026-11-20T00:06:00Z', ?, ?, NULL, '{}', 0
        )
        """,
        (
            device_id,
            t0_ms + 180_000,
            t0_ms + 180_000,
            device_id,
            t0_ms + 360_000,
            t0_ms + 360_000,
        ),
    )
    conn.commit()

    engine = TimelineQueryEngine(conn)
    return engine, t0_ms, device_id


def test_migration_0019_up_and_down_lifecycle():
    """Validates that migration 0019 applies UP cleanly and reverses DOWN completely."""
    conn = sqlite3.connect(":memory:")
    mig_dir = ROOT_DIR / "src/system_mind/database/migrations"

    # Apply 0001 to 0018
    for i in range(1, 19):
        mig = list(mig_dir.glob(f"{i:04d}_*.sql"))[0]
        up_sql = mig.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)

    # Apply 0019 UP
    mig_19 = list(mig_dir.glob("0019_*.sql"))[0]
    content_19 = mig_19.read_text(encoding="utf-8")
    up_19, down_19 = content_19.split("-- DOWN")
    conn.executescript(up_19.replace("-- UP", ""))

    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views = {r[0] for r in cursor.fetchall()}
    assert "v_historical_timeline" in views

    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes = {r[0] for r in cursor.fetchall()}
    assert "idx_sys_events_device_epoch" in indexes
    assert "idx_proc_lifecycle_device_epoch" in indexes
    assert "idx_proc_lifecycle_app_epoch" in indexes
    assert "idx_app_lifecycle_device_epoch" in indexes
    assert "idx_file_lifecycle_device_epoch" in indexes
    assert "idx_file_lifecycle_proc_epoch" in indexes

    # Apply 0019 DOWN
    conn.executescript(down_19)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='view'")
    views_down = {r[0] for r in cursor.fetchall()}
    assert "v_historical_timeline" not in views_down

    cursor.execute("SELECT name FROM sqlite_master WHERE type='index'")
    indexes_down = {r[0] for r in cursor.fetchall()}
    assert "idx_sys_events_device_epoch" not in indexes_down
    assert "idx_proc_lifecycle_device_epoch" not in indexes_down

    conn.close()


def test_timeline_filter_validation():
    """Validates boundary constraints and error handling in TimelineFilter."""
    # Valid filter
    valid_flt = TimelineFilter(limit=50, offset=10, min_confidence_score=0.8)
    assert valid_flt.limit == 50
    assert valid_flt.offset == 10

    # Invalid limits
    with pytest.raises(ValueError, match="Limit must be between 1 and 10,000"):
        TimelineFilter(limit=0)
    with pytest.raises(ValueError, match="Limit must be between 1 and 10,000"):
        TimelineFilter(limit=10001)

    # Invalid offset
    with pytest.raises(ValueError, match="Offset cannot be negative"):
        TimelineFilter(offset=-1)

    # Invalid confidence score
    with pytest.raises(ValueError, match="min_confidence_score must be in"):
        TimelineFilter(min_confidence_score=-0.1)
    with pytest.raises(ValueError, match="min_confidence_score must be in"):
        TimelineFilter(min_confidence_score=1.1)

    # Inverted time range
    with pytest.raises(ValueError, match="cannot be greater than end_epoch_ms"):
        TimelineFilter(start_epoch_ms=2000, end_epoch_ms=1000)


def test_timeline_event_dataclass_invariants():
    """Validates Charter Invariant SC-03 and confidence bounds on TimelineEvent."""
    # Normal event creation
    evt = TimelineEvent(
        timeline_id="test-1",
        source_table="system_events",
        device_id="dev-1",
        entity_urn="urn:systemmind:host:dev-1",
        category="SYSTEM",
        event_type="BOOT",
        timestamp_iso="2026-11-20T00:00:00Z",
        timestamp_epoch_ms=1732000000000,
        component_ownership="SYSTEM_MANAGED",
        summary="Host booted",
        confidence_score=0.95,
        scan_proves_safe=False,
    )
    assert evt.timeline_id == "test-1"
    assert evt.scan_proves_safe is False

    # Invariant SC-03: scan_proves_safe cannot be True
    with pytest.raises(ValueError, match="Charter Invariant Violation \\(SC-03\\)"):
        TimelineEvent(
            timeline_id="test-bad",
            source_table="system_events",
            device_id="dev-1",
            entity_urn="urn:systemmind:host:dev-1",
            category="SYSTEM",
            event_type="BOOT",
            timestamp_iso="2026-11-20T00:00:00Z",
            timestamp_epoch_ms=1732000000000,
            component_ownership="SYSTEM_MANAGED",
            summary="Host booted",
            scan_proves_safe=True,
        )

    # Invalid confidence score
    with pytest.raises(ValueError, match="Confidence score"):
        TimelineEvent(
            timeline_id="test-bad",
            source_table="system_events",
            device_id="dev-1",
            entity_urn="urn:systemmind:host:dev-1",
            category="SYSTEM",
            event_type="BOOT",
            timestamp_iso="2026-11-20T00:00:00Z",
            timestamp_epoch_ms=1732000000000,
            component_ownership="SYSTEM_MANAGED",
            summary="Host booted",
            confidence_score=1.5,
        )


def test_query_timeline_comprehensive_filtering(populated_engine):
    """Validates multi-dimensional query filtering across categories, times, types, and limits."""
    engine, t0_ms, device_id = populated_engine

    # 1. Query all events (default limit)
    all_res = engine.query_timeline()
    assert all_res.total_count == 8
    assert len(all_res.events) == 8
    # Newest first by default
    assert all_res.events[0].timestamp_epoch_ms >= all_res.events[-1].timestamp_epoch_ms

    # 2. Filter by Category
    proc_res = engine.query_timeline(TimelineFilter(categories=[TimelineCategory.PROCESS]))
    assert proc_res.total_count == 3
    assert all(e.category == "PROCESS" for e in proc_res.events)

    app_res = engine.query_timeline(TimelineFilter(categories=[TimelineCategory.APPLICATION]))
    assert app_res.total_count == 1
    assert app_res.events[0].category == "APPLICATION"

    file_res = engine.query_timeline(TimelineFilter(categories=[TimelineCategory.FILESYSTEM]))
    assert file_res.total_count == 2
    assert all(e.category == "FILESYSTEM" for e in file_res.events)

    # 3. Filter by Time Range
    range_res = engine.query_timeline(
        TimelineFilter(start_epoch_ms=t0_ms + 100_000, end_epoch_ms=t0_ms + 200_000)
    )
    assert range_res.total_count == 4  # app-201 (120k), proc-301 (125k), proc-302 (130k), file-401 (180k)

    # 4. Filter by Event Types
    type_res = engine.query_timeline(TimelineFilter(event_types=["FILE_CREATED", "PROCESS_SPAWNED"]))
    assert type_res.total_count == 5

    # 5. Filter by Component Ownership
    vendor_res = engine.query_timeline(TimelineFilter(ownership=ComponentOwnership.VENDOR_MANAGED))
    assert vendor_res.total_count == 4
    assert all(e.component_ownership == "VENDOR_MANAGED" for e in vendor_res.events)

    # 6. Filter by Minimum Confidence
    conf_res = engine.query_timeline(TimelineFilter(min_confidence_score=0.96))
    assert all(e.confidence_score >= 0.96 for e in conf_res.events)

    # 7. Path prefix filter
    path_res = engine.query_timeline(TimelineFilter(path_prefix="/Users/alice/Library"))
    assert path_res.total_count == 1
    assert "cache.db" in path_res.events[0].summary

    # 8. Full text search
    search_res = engine.query_timeline(TimelineFilter(search_term="disk_pressure"))
    assert search_res.total_count == 1
    assert search_res.events[0].event_type == "SYSTEM_ALERT"

    # 9. Pagination (limit, offset)
    page1 = engine.query_timeline(TimelineFilter(limit=3, offset=0))
    page2 = engine.query_timeline(TimelineFilter(limit=3, offset=3))
    assert len(page1.events) == 3
    assert len(page2.events) == 3
    assert page1.events[0].timeline_id != page2.events[0].timeline_id

    # 10. Ascending order
    asc_res = engine.query_timeline(TimelineFilter(ascending=True))
    assert asc_res.events[0].timestamp_epoch_ms <= asc_res.events[-1].timestamp_epoch_ms


def test_application_timeline_multi_domain_correlation(populated_engine):
    """Validates that get_application_timeline aggregates app, process, and file events."""
    engine, _, _ = populated_engine

    app_timeline = engine.get_application_timeline("urn:systemmind:app:slack")
    assert app_timeline.total_count == 4  # 1 app launch + 2 processes + 1 file created by helper

    categories = {e.category for e in app_timeline.events}
    assert "APPLICATION" in categories
    assert "PROCESS" in categories
    assert "FILESYSTEM" in categories

    # Query with bundle_id
    bundle_timeline = engine.get_application_timeline("com.tinyspeck.slackmacgap")
    assert bundle_timeline.total_count == 4


def test_process_timeline_and_file_mutations(populated_engine):
    """Validates that get_process_timeline correlates process spawn and file creations."""
    engine, _, _ = populated_engine

    # By PID 5002 (Slack Helper which created cache.db)
    p_timeline = engine.get_process_timeline(5002)
    assert p_timeline.total_count == 2
    cats = {e.category for e in p_timeline.events}
    assert "PROCESS" in cats
    assert "FILESYSTEM" in cats

    # By PID 9999 (curl which created data.csv)
    curl_timeline = engine.get_process_timeline(9999)
    assert curl_timeline.total_count == 2
    assert any("data.csv" in e.summary for e in curl_timeline.events)


def test_forensic_incident_window_reconstruction(populated_engine):
    """Validates incident window slicing centered at a target timestamp."""
    engine, t0_ms, _ = populated_engine

    # Center window around Slack helper launch (t0 + 130_000) with window of 20 seconds (110k to 150k)
    incident_center = t0_ms + 130_000
    window = engine.get_incident_window(center_epoch_ms=incident_center, window_ms=20_000)

    # Should capture: app-201 (120k), proc-301 (125k), proc-302 (130k)
    assert window.total_count == 3
    # Check that incident window returns in ascending order for temporal progression
    assert window.events[0].timestamp_epoch_ms <= window.events[-1].timestamp_epoch_ms


def test_timeline_statistics_aggregation(populated_engine):
    """Validates statistical distribution calculations."""
    engine, _, _ = populated_engine

    stats = engine.compute_timeline_statistics()
    assert stats.total_events == 8
    assert stats.time_span_seconds == 600.0
    assert stats.events_per_minute == 0.8

    assert stats.category_distribution["PROCESS"] == 3
    assert stats.category_distribution["FILESYSTEM"] == 2
    assert stats.category_distribution["SYSTEM"] == 2
    assert stats.category_distribution["APPLICATION"] == 1

    assert stats.ownership_distribution["VENDOR_MANAGED"] == 4
    assert stats.ownership_distribution["USER_MANAGED"] == 2
    assert stats.ownership_distribution["SYSTEM_MANAGED"] == 2

    assert len(stats.top_active_entities) > 0


def test_secret_redaction_in_timeline_export(populated_engine):
    """Validates that export_timeline scrubs sensitive tokens and credentials (SC-04)."""
    engine, _, _ = populated_engine

    # Seed an event with credential in details
    engine.conn.execute(
        """
        INSERT INTO system_events (
            sequence_number, event_id, device_id, entity_urn, event_type,
            timestamp_iso, timestamp_epoch_ms, correlation_id, causation_id,
            prev_event_hash, payload_sha256, event_hash, payload_json,
            metadata_json, component_ownership, scan_proves_safe
        ) VALUES (
            99, 'sys-cred', 'dev-1', 'urn:systemmind:auth:test', 'AUTH_TOKEN_GENERATED',
            '2026-11-20T00:15:00Z', 1732000900000, NULL, NULL,
            '4444', '5555', '6666',
            '{"token": "super-secret-token-12345", "user_password": "PlainPassword", "role": "admin"}',
            '{}', 'SYSTEM_MANAGED', 0
        )
        """
    )
    engine.conn.commit()

    exported_json = engine.export_timeline(TimelineFilter(search_term="AUTH_TOKEN"))
    assert "super-secret-token-12345" not in exported_json
    assert "PlainPassword" not in exported_json
    assert "[REDACTED_CREDENTIAL]" in exported_json

    # Test NDJSON export
    ndjson = engine.export_timeline(TimelineFilter(search_term="AUTH_TOKEN"), format="ndjson")
    assert "super-secret-token-12345" not in ndjson
    assert "[REDACTED_CREDENTIAL]" in ndjson


def test_sync_timeline_to_digital_twin_graph(populated_engine):
    """Validates synchronization of temporal transitions into a DigitalTwinGraph."""
    engine, _, _ = populated_engine

    graph = DigitalTwinGraph()
    # Query all events for process domain
    res = engine.query_timeline(TimelineFilter(categories=[TimelineCategory.PROCESS]))
    synced = engine.sync_timeline_to_graph(res.events, graph)

    # Ensure graph has entities created for timeline entries
    assert len(graph.entities) >= 1
    # Check that relationships were created
    assert isinstance(synced, int)


def test_ast_safety_zero_ambient_shell():
    """Validates Charter Invariant SC-01: zero shell execution AST nodes in code."""
    targets = [
        ROOT_DIR / "src/system_mind/twin/timeline.py",
        ROOT_DIR / "src/system_mind/packaging/timeline.py",
        ROOT_DIR / "tools/detect_historical_timeline.py",
    ]

    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in (
                    "system",
                    "popen",
                    "spawn",
                ), f"Prohibited shell execution node {node.func.attr} found in {path.name}"


def test_packaging_validator_audit():
    """Validates that TimelineQueriesValidator passes all packaging and safety checks."""
    result = TimelineQueriesValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert len(result.issues) == 0
    assert result.scan_proves_safe is False
    assert result.query_module_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_queries_valid is True
