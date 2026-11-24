"""Comprehensive unit, integration, and safety invariant tests for Day 081 Current Hardware and OS State Queries."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.hardware_os_queries import HardwareOsQueriesValidator
from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.hardware_os_queries import (
    CurrentSystemState,
    HardwareCategory,
    HardwareComponentDetail,
    HardwareComponentState,
    HardwareOsQueryEngine,
    OsSecurityPosture,
    OsStateSnapshot,
)
from system_mind.twin.models import TwinEntity, TwinEntityType

ROOT_DIR = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT_DIR / "src/system_mind/database/migrations"


@pytest.fixture
def memory_db() -> sqlite3.Connection:
    """Provides an in-memory SQLite connection with migrations 0001 through 0016 applied."""
    conn = sqlite3.connect(":memory:")
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    yield conn
    conn.close()


def test_migration_0016_up_and_down_lifecycle() -> None:
    """Validates that migration 0016 applies views and compound indexes cleanly and rolls down cleanly."""
    mig_path = MIGRATIONS_DIR / "0016_hardware_os_state_views_and_indices.sql"
    assert mig_path.is_file(), "Migration 0016 file must exist."
    content = mig_path.read_text(encoding="utf-8")
    parts = content.split("-- DOWN")
    up_sql = parts[0].replace("-- UP", "")
    down_sql = parts[1]

    conn = sqlite3.connect(":memory:")
    # First apply prior migrations 0001-0015 so views have dependent tables
    for mig_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if mig_file.name == "0016_hardware_os_state_views_and_indices.sql":
            continue
        sql = mig_file.read_text(encoding="utf-8")
        conn.executescript(sql.split("-- DOWN")[0].replace("-- UP", ""))

    # Apply UP
    conn.executescript(up_sql)
    views = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='view'").fetchall()]
    assert "v_current_hardware_entities" in views
    assert "v_current_os_kernel_entities" in views

    indexes = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()]
    assert "idx_obs_records_device_type_epoch" in indexes
    assert "idx_obs_records_entity_epoch" in indexes

    # Apply DOWN
    conn.executescript(down_sql)
    views_after = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='view'").fetchall()]
    assert "v_current_hardware_entities" not in views_after
    assert "v_current_os_kernel_entities" not in views_after
    conn.close()


def test_dataclass_invariants_and_sc03() -> None:
    """Validates dataclass validation rules, charter invariant SC-03, and serialization."""
    # Valid HardwareComponentState construction
    hw = HardwareComponentState(
        entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
        device_id="dev-01",
        category="CPU",
        model_name="Apple M1",
        vendor="Apple Inc.",
        serial_hash="hash_01",
        attributes={"cores": 8},
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        freshness_state="FRESH",
        staleness_score=0.0,
        is_stale=False,
        confidence_score=0.98,
        confidence_tier="KERNEL_AUTHORITATIVE",
        provenance_source="macos_cpu_detector",
        scan_proves_safe=False,
    )
    assert hw.confidence_score == 0.98
    assert hw.scan_proves_safe is False

    # Inviolable SC-03 invariant: scan_proves_safe cannot be True
    with pytest.raises(ValueError, match="Charter Invariant SC-03"):
        HardwareComponentState(
            entity_urn="urn:systemmind:cpu:dev-01:apple-m1",
            device_id="dev-01",
            category="CPU",
            model_name="Apple M1",
            vendor="Apple Inc.",
            serial_hash="hash_01",
            attributes={},
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            freshness_state="FRESH",
            staleness_score=0.0,
            is_stale=False,
            confidence_score=0.98,
            confidence_tier="KERNEL_AUTHORITATIVE",
            provenance_source="macos_cpu_detector",
            scan_proves_safe=True,
        )

    # Inviolable SC-03 in OsStateSnapshot
    with pytest.raises(ValueError, match="Charter Invariant SC-03"):
        OsStateSnapshot(
            entity_urn="urn:systemmind:os:dev-01:darwin",
            device_id="dev-01",
            os_family="macOS",
            product_version="15.1",
            build_version="24B83",
            kernel_release="24.1.0",
            architecture="arm64",
            security_posture=OsSecurityPosture(),
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            freshness_state="FRESH",
            staleness_score=0.0,
            is_stale=False,
            confidence_score=0.98,
            confidence_tier="KERNEL_AUTHORITATIVE",
            provenance_source="macos_identity_detector",
            scan_proves_safe=True,
        )

    # Inviolable SC-03 in CurrentSystemState
    with pytest.raises(ValueError, match="Charter Invariant Violation"):
        CurrentSystemState(
            device_id="dev-01",
            queried_at_iso="2026-11-19T10:00:00Z",
            queried_at_epoch_ms=1700000000000,
            os_state=None,
            hardware_components=[],
            scan_proves_safe=True,
        )


def test_query_current_os_state(memory_db: sqlite3.Connection) -> None:
    """Validates querying current operating system version, Darwin kernel release, and security status."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"

    # Seed OS entity
    memory_db.execute(
        """
        INSERT INTO os_kernel_entities (
            entity_urn, device_id, os_family, product_version, build_version,
            kernel_release, architecture, security_posture_json, observed_at,
            provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (
            f"urn:systemmind:os:{device_id}:darwin-24.1.0",
            device_id,
            "macOS",
            "15.1.0",
            "24B83",
            "24.1.0",
            "arm64",
            json.dumps({
                "sip_status": "ENABLED",
                "gatekeeper_status": "ENABLED",
                "firewall_status": "ENABLED",
                "filevault_status": "ENABLED",
                "boot_epoch_ms": 1700000000000,
                "uptime_seconds": 7200.0,
            }),
            "2026-11-19T10:00:00Z",
            "macos_identity_detector",
        ),
    )
    memory_db.commit()

    os_snapshot = engine.query_current_os_state(device_id)
    assert os_snapshot is not None
    assert os_snapshot.os_family == "macOS"
    assert os_snapshot.product_version == "15.1.0"
    assert os_snapshot.build_version == "24B83"
    assert os_snapshot.kernel_release == "24.1.0"
    assert os_snapshot.architecture == "arm64"
    assert os_snapshot.uptime_seconds == 7200.0

    sec = os_snapshot.security_posture
    assert sec.sip_status == "ENABLED"
    assert sec.gatekeeper_status == "ENABLED"
    assert sec.firewall_status == "ENABLED"
    assert sec.filevault_status == "ENABLED"
    assert os_snapshot.confidence_score >= 0.95
    assert os_snapshot.confidence_tier == "KERNEL_AUTHORITATIVE"
    assert os_snapshot.scan_proves_safe is False


def test_query_current_hardware_components_and_filtering(memory_db: sqlite3.Connection) -> None:
    """Validates querying hardware components with category filtering."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"

    seeds = [
        ("urn:systemmind:cpu:m1:cpu0", "CPU", "Apple M1", "Apple Inc.", {"cores": 8}),
        ("urn:systemmind:memory:m1:ram0", "MEMORY", "16GB RAM", "Apple Inc.", {"total_bytes": 17179869184}),
        ("urn:systemmind:storage:m1:vol0", "STORAGE", "Macintosh HD", "Apple Inc.", {"mount": "/"}),
        ("urn:systemmind:storage:m1:vol1", "STORAGE", "Data Volume", "Apple Inc.", {"mount": "/Volumes/Data"}),
        ("urn:systemmind:battery:m1:bat0", "BATTERY", "Internal Battery", "Simplo", {"charge_pct": 100}),
    ]

    for urn, cat, model, vendor, attrs in seeds:
        memory_db.execute(
            """
            INSERT INTO hardware_entities (
                entity_urn, device_id, category, model_name, vendor, serial_hash,
                attributes_json, observed_at, provenance_source, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (urn, device_id, cat, model, vendor, "serial_hash", json.dumps(attrs), "2026-11-19T10:00:00Z", "detector"),
        )
    memory_db.commit()

    # Query all components
    all_comps = engine.query_current_hardware_components(device_id)
    assert len(all_comps) == 5

    # Query category filtered
    storage_comps = engine.query_current_hardware_components(device_id, category="STORAGE")
    assert len(storage_comps) == 2
    assert all(c.category == "STORAGE" for c in storage_comps)

    cpu_comps = engine.query_current_hardware_components(device_id, category="CPU")
    assert len(cpu_comps) == 1
    assert cpu_comps[0].model_name == "Apple M1"


def test_query_current_system_state_unified_aggregation(memory_db: sqlite3.Connection) -> None:
    """Validates unified aggregation of hardware inventory and OS posture."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"

    # Seed OS
    memory_db.execute(
        """
        INSERT INTO os_kernel_entities (
            entity_urn, device_id, os_family, product_version, build_version,
            kernel_release, architecture, security_posture_json, observed_at,
            provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (
            f"urn:systemmind:os:{device_id}:darwin",
            device_id,
            "macOS",
            "15.1",
            "24B83",
            "24.1.0",
            "arm64",
            '{"sip_status": "ENABLED"}',
            "2026-11-19T10:00:00Z",
            "detector",
        ),
    )

    # Seed CPU, Memory, Storage, Battery, GPU, Network, USB
    components_data = [
        (f"urn:systemmind:cpu:{device_id}:0", "CPU", "Apple M1"),
        (f"urn:systemmind:memory:{device_id}:0", "MEMORY", "16GB RAM"),
        (f"urn:systemmind:storage:{device_id}:0", "STORAGE", "Macintosh HD"),
        (f"urn:systemmind:battery:{device_id}:0", "BATTERY", "Battery"),
        (f"urn:systemmind:gpu:{device_id}:0", "GPU", "M1 GPU"),
        (f"urn:systemmind:net:{device_id}:0", "NETWORK", "en0 Wi-Fi"),
        (f"urn:systemmind:usb:{device_id}:0", "USB", "Magic Mouse"),
    ]

    for urn, cat, name in components_data:
        memory_db.execute(
            """
            INSERT INTO hardware_entities (
                entity_urn, device_id, category, model_name, vendor, serial_hash,
                attributes_json, observed_at, provenance_source, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (urn, device_id, cat, name, "Apple", "", "{}", "2026-11-19T10:00:00Z", "detector"),
        )
    memory_db.commit()

    sys_state = engine.query_current_system_state(device_id)
    assert sys_state.device_id == device_id
    assert sys_state.os_state is not None
    assert sys_state.cpu is not None
    assert sys_state.cpu.model_name == "Apple M1"
    assert sys_state.memory is not None
    assert len(sys_state.storage_volumes) == 1
    assert sys_state.battery is not None
    assert len(sys_state.gpus) == 1
    assert len(sys_state.network_interfaces) == 1
    assert len(sys_state.usb_devices) == 1
    assert sys_state.all_fresh is True
    assert sys_state.stale_count == 0
    assert sys_state.mean_hardware_confidence > 0.90


def test_staleness_and_decay_tracking(memory_db: sqlite3.Connection) -> None:
    """Validates detection and filtering of stale or expired hardware observations."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"

    # Seed fresh CPU and stale external drive
    cpu_urn = f"urn:systemmind:cpu:{device_id}:0"
    drive_urn = f"urn:systemmind:storage:{device_id}:ext_drive"

    memory_db.execute(
        """
        INSERT INTO hardware_entities (
            entity_urn, device_id, category, model_name, vendor, serial_hash,
            attributes_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (cpu_urn, device_id, "CPU", "M1", "Apple", "", "{}", "2026-11-19T10:00:00Z", "detector"),
    )
    memory_db.execute(
        """
        INSERT INTO hardware_entities (
            entity_urn, device_id, category, model_name, vendor, serial_hash,
            attributes_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (drive_urn, device_id, "STORAGE", "Ext Drive", "WD", "", "{}", "2026-11-19T10:00:00Z", "detector"),
    )

    # Seed validity markers: CPU is fresh, Drive is stale
    memory_db.execute(
        """
        INSERT INTO entity_temporal_validity (
            entity_urn, device_id, domain, last_observed_at_iso, last_observed_at_epoch_ms,
            valid_until_epoch_ms, ttl_seconds, freshness_state, staleness_score, is_stale,
            stale_reason, scan_proves_safe
        ) VALUES (?, ?, 'cpu', '2026-11-19T10:00:00Z', 1700000000000, 1700000030000, 30.0, 'FRESH', 0.0, 0, NULL, 0);
        """,
        (cpu_urn, device_id),
    )
    memory_db.execute(
        """
        INSERT INTO entity_temporal_validity (
            entity_urn, device_id, domain, last_observed_at_iso, last_observed_at_epoch_ms,
            valid_until_epoch_ms, ttl_seconds, freshness_state, staleness_score, is_stale,
            stale_reason, scan_proves_safe
        ) VALUES (?, ?, 'storage', '2026-11-19T10:00:00Z', 1700000000000, 1699999900000, 30.0, 'STALE', 0.90, 1, 'VOLUME_UNMOUNTED', 0);
        """,
        (drive_urn, device_id),
    )
    memory_db.commit()

    stale_comps = engine.query_stale_components(device_id)
    assert len(stale_comps) == 1
    assert stale_comps[0].entity_urn == drive_urn
    assert stale_comps[0].is_stale is True
    assert stale_comps[0].freshness_state == "STALE"

    sys_state = engine.query_current_system_state(device_id)
    assert sys_state.all_fresh is False
    assert sys_state.stale_count == 1


def test_hardware_component_detail_with_facts_and_quality(memory_db: sqlite3.Connection) -> None:
    """Validates detailed component queries binding atomic provenance facts and quality penalties."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"
    cpu_urn = f"urn:systemmind:cpu:{device_id}:apple-m1"

    # Seed hardware entity
    memory_db.execute(
        """
        INSERT INTO hardware_entities (
            entity_urn, device_id, category, model_name, vendor, serial_hash,
            attributes_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (cpu_urn, device_id, "CPU", "Apple M1", "Apple Inc.", "", '{"core_count": 8}', "2026-11-19T10:00:00Z", "macos_cpu_detector"),
    )

    # Seed atomic facts
    memory_db.execute(
        """
        INSERT INTO digital_twin_facts (
            fact_id, fact_type, device_id, subject_urn, predicate, object_value,
            source_component, collector_method, verification_tier, confidence_score,
            observed_at_iso, observed_at_epoch_ms, evidence_sha256, scan_proves_safe
        ) VALUES (?, 'ATTRIBUTE', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
        """,
        (
            "fact-01",
            device_id,
            cpu_urn,
            "core_count",
            "8",
            "macos_cpu_detector",
            "sysctl:hw.ncpu",
            "KERNEL_AUTHORITATIVE",
            1.0,
            "2026-11-19T10:00:00Z",
            1700000000000,
            "hash_evid_cpu",
        ),
    )

    # Seed quality assessment
    memory_db.execute(
        """
        INSERT INTO observation_quality_scores (
            score_id, observation_record_id, entity_urn, collector_id, device_id,
            base_source_quality, final_confidence_score, confidence_tier,
            latency_ms, penalties_json, corroborating_sources_json,
            evaluated_at_iso, evaluated_at_epoch_ms, rationale, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, 0.98, 0.98, 'KERNEL_AUTHORITATIVE', 4.2, '{}', '[]', '2026-11-19T10:00:00Z', 1700000000000, 'Kernel sysctl', 0);
        """,
        ("score-01", "rec-01", cpu_urn, "macos_cpu_detector", device_id),
    )
    memory_db.commit()

    detail = engine.query_hardware_component_detail(cpu_urn, device_id)
    assert detail is not None
    assert detail.component.entity_urn == cpu_urn
    assert len(detail.facts) == 1
    assert detail.facts[0]["predicate"] == "core_count"
    assert detail.facts[0]["verification_tier"] == "KERNEL_AUTHORITATIVE"
    assert detail.quality_assessment is not None
    assert detail.quality_assessment["final_confidence_score"] == 0.98
    assert detail.scan_proves_safe is False


def test_point_in_time_historical_reconstruction(memory_db: sqlite3.Connection) -> None:
    """Validates historical hardware and OS state reconstruction at target epoch ms."""
    engine = HardwareOsQueryEngine(memory_db)
    device_id = "macbook-air-m1"

    t1 = 1700000000000
    t2 = 1700000050000

    # Insert historical observation records at t1
    memory_db.execute(
        """
        INSERT INTO system_observation_records (
            record_id, device_id, entity_urn, collector_id, observation_type,
            observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
            provenance_status, sequence_number, payload_sha256, payload_json, ttl_seconds, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED_KERNEL', 1, 'hash_cpu', ?, ?, 0);
        """,
        (
            "rec-cpu-t1",
            device_id,
            "urn:systemmind:cpu:m1",
            "macos_cpu_detector",
            "cpu",
            "2026-11-19T10:00:00Z",
            t1,
            0.98,
            "KERNEL_AUTHORITATIVE",
            json.dumps({"model": "Apple M1", "cores": 8}),
            60.0,
        ),
    )

    # Insert OS observation at t1
    memory_db.execute(
        """
        INSERT INTO system_observation_records (
            record_id, device_id, entity_urn, collector_id, observation_type,
            observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
            provenance_status, sequence_number, payload_sha256, payload_json, ttl_seconds, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED_KERNEL', 1, 'hash_os_t1', ?, ?, 0);
        """,
        (
            "rec-os-t1",
            device_id,
            "urn:systemmind:os:darwin",
            "macos_identity_detector",
            "identity",
            "2026-11-19T10:00:00Z",
            t1,
            0.99,
            "KERNEL_AUTHORITATIVE",
            json.dumps({"os_family": "macOS", "os_version": "15.0", "kernel_release": "24.0.0", "security_posture": {"sip_status": "ENABLED"}}),
            86400.0,
        ),
    )

    # Insert later OS observation at t2 (upgraded version)
    memory_db.execute(
        """
        INSERT INTO system_observation_records (
            record_id, device_id, entity_urn, collector_id, observation_type,
            observed_at_iso, observed_at_epoch_ms, confidence_score, confidence_tier,
            provenance_status, sequence_number, payload_sha256, payload_json, ttl_seconds, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'VERIFIED_KERNEL', 2, 'hash_os_t2', ?, ?, 0);
        """,
        (
            "rec-os-t2",
            device_id,
            "urn:systemmind:os:darwin",
            "macos_identity_detector",
            "identity",
            "2026-11-19T10:00:50Z",
            t2,
            0.99,
            "KERNEL_AUTHORITATIVE",
            json.dumps({"os_family": "macOS", "os_version": "15.1", "kernel_release": "24.1.0", "security_posture": {"sip_status": "ENABLED"}}),
            86400.0,
        ),
    )
    memory_db.commit()

    # Reconstruct at t1 (should return 15.0, not 15.1)
    os_at_t1 = engine.query_os_state_at(t1, device_id)
    assert os_at_t1 is not None
    assert os_at_t1.product_version == "15.0"
    assert os_at_t1.kernel_release == "24.0.0"

    # Reconstruct at t2 (should return 15.1)
    os_at_t2 = engine.query_os_state_at(t2, device_id)
    assert os_at_t2 is not None
    assert os_at_t2.product_version == "15.1"
    assert os_at_t2.kernel_release == "24.1.0"

    # Reconstruct hardware at t1
    hw_at_t1 = engine.query_hardware_state_at(t1, device_id)
    assert len(hw_at_t1) == 1
    assert hw_at_t1[0].model_name == "Apple M1"


def test_sync_from_graph(memory_db: sqlite3.Connection) -> None:
    """Validates synchronizing in-memory DigitalTwinGraph hardware and OS nodes into persistent tables."""
    graph = DigitalTwinGraph()
    device_id = "test-device"

    os_node = TwinEntity(
        entity_id="urn:systemmind:os:test-device:darwin",
        entity_type=TwinEntityType.OS_KERNEL,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={
            "os_family": "macOS",
            "product_version": "15.1",
            "build_version": "24B83",
            "kernel_release": "24.1.0",
            "architecture": "arm64",
            "sip_status": "ENABLED",
        },
        created_at="2026-11-19T10:00:00Z",
        updated_at="2026-11-19T10:00:00Z",
        provenance_source="macos_identity_detector",
    )
    cpu_node = TwinEntity(
        entity_id="urn:systemmind:cpu:test-device:m1",
        entity_type=TwinEntityType.HARDWARE_DEVICE,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={"category": "CPU", "model": "Apple M1", "vendor": "Apple Inc."},
        created_at="2026-11-19T10:00:00Z",
        updated_at="2026-11-19T10:00:00Z",
        provenance_source="macos_cpu_detector",
    )
    graph.add_entity(os_node)
    graph.add_entity(cpu_node)

    engine = HardwareOsQueryEngine(memory_db, graph=graph)
    synced = engine.sync_from_graph(graph, device_id)
    assert synced == 2

    # Verify query returns synced entities
    os_state = engine.query_current_os_state(device_id)
    assert os_state is not None
    assert os_state.product_version == "15.1"

    hw_comps = engine.query_current_hardware_components(device_id)
    assert len(hw_comps) == 1
    assert hw_comps[0].model_name == "Apple M1"


def test_ast_safety_and_packaging_audit() -> None:
    """Validates AST safety (zero ambient shell) and runs full packaging audit."""
    for rel_path in [
        "src/system_mind/twin/hardware_os_queries.py",
        "tools/detect_hardware_os_queries.py",
    ]:
        file_path = ROOT_DIR / rel_path
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in (
                    "system",
                    "popen",
                    "spawn",
                ), f"Prohibited shell call '{node.func.attr}' found in {rel_path}"

    audit_result = HardwareOsQueriesValidator.audit(ROOT_DIR)
    assert audit_result.valid is True
    assert len(audit_result.issues) == 0
    assert audit_result.scan_proves_safe is False
