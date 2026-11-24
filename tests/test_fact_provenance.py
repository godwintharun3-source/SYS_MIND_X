"""Tests for Day 079 Provenance Metadata for Digital-Twin Facts."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.packaging.provenance_metadata import (
    ProvenanceMetadataAuditResult,
    ProvenanceMetadataValidator,
)
from system_mind.twin.models import (
    TwinEntity,
    TwinEntityType,
    TwinRelationship,
    TwinRelationType,
)
from system_mind.twin.provenance import (
    DigitalTwinFact,
    FactExtractionEngine,
    FactProvenanceManager,
    FactType,
    ProvenanceTier,
    compute_deterministic_fact_id,
    compute_fact_evidence_sha256,
)

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def memory_db():
    """Provides an in-memory SQLite database initialized through migration 0014."""
    conn = sqlite3.connect(":memory:")
    # Run migrations 0001 through 0014
    migrations_dir = ROOT_DIR / "src/system_mind/database/migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    for mig_file in migration_files:
        sql = mig_file.read_text(encoding="utf-8")
        up_sql = sql.split("-- DOWN")[0].replace("-- UP", "")
        conn.executescript(up_sql)
    yield conn
    conn.close()


def test_migration_0014_up_and_down():
    """Verifies bidirectional migration lifecycle and check constraint for migration 0014."""
    mig_file = ROOT_DIR / "src/system_mind/database/migrations/0014_fact_provenance_metadata.sql"
    sql = mig_file.read_text(encoding="utf-8")

    assert "-- UP" in sql
    assert "-- DOWN" in sql
    assert "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" in sql

    conn = sqlite3.connect(":memory:")
    parts = sql.split("-- DOWN")
    up_sql = parts[0].replace("-- UP", "")
    down_sql = parts[1]

    # UP
    conn.executescript(up_sql)
    cursor = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='digital_twin_facts'"
    )
    assert cursor.fetchone()[0] == 1

    # Verify check constraint aborts scan_proves_safe = 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO digital_twin_facts (
                fact_id, fact_type, subject_urn, predicate, object_value,
                source_component, collector_method, verification_tier, device_id,
                observed_at_iso, observed_at_epoch_ms, evidence_sha256,
                confidence_score, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "fact_bad",
                "ENTITY_EXISTENCE",
                "urn:systemmind:host:mach-01",
                "exists",
                "true",
                "collector",
                "sysctl",
                "KERNEL_AUTHORITATIVE",
                "dev-01",
                "2026-11-19T10:00:00Z",
                1700000000000,
                "0" * 64,
                1.0,
                1,  # Violates CHECK (scan_proves_safe = 0)
            ),
        )

    # DOWN
    conn.executescript(down_sql)
    cursor = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='digital_twin_facts'"
    )
    assert cursor.fetchone()[0] == 0
    conn.close()


def test_fact_dataclass_validation_and_invariants():
    """Verifies DigitalTwinFact post-init validation, privacy perimeters, and serialization."""
    valid_evidence = "a" * 64

    # 1. Charter Invariant SC-03: scan_proves_safe must be False
    with pytest.raises(ValueError, match="Violation of Charter Invariant SC-03"):
        DigitalTwinFact(
            fact_id="f1",
            fact_type=FactType.ENTITY_EXISTENCE,
            subject_urn="urn:systemmind:host:mach-01",
            predicate="exists",
            object_value="true",
            source_component="detector",
            collector_method="api",
            verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
            device_id="dev-01",
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            evidence_sha256=valid_evidence,
            scan_proves_safe=True,  # Prohibited!
        )

    # 2. Privacy Perimeter SC-04: Prohibited sensitive predicates
    for sensitive_pred in ["user_password", "auth_token", "api_key_secret", "ssh_private_key"]:
        with pytest.raises(ValueError, match="Violation of Privacy Perimeter SC-04"):
            DigitalTwinFact(
                fact_id="f2",
                fact_type=FactType.ENTITY_ATTRIBUTE,
                subject_urn="urn:systemmind:app:com.example",
                predicate=sensitive_pred,
                object_value="classified",
                source_component="detector",
                collector_method="api",
                verification_tier=ProvenanceTier.USER_SPACE_OBSERVED,
                device_id="dev-01",
                observed_at_iso="2026-11-19T10:00:00Z",
                observed_at_epoch_ms=1700000000000,
                evidence_sha256=valid_evidence,
            )

    # 3. URN validation
    with pytest.raises(ValueError, match="subject_urn must start with 'urn:systemmind:'"):
        DigitalTwinFact(
            fact_id="f3",
            fact_type=FactType.ENTITY_EXISTENCE,
            subject_urn="invalid:urn:format",
            predicate="exists",
            object_value="true",
            source_component="detector",
            collector_method="api",
            verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
            device_id="dev-01",
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            evidence_sha256=valid_evidence,
        )

    # 4. Confidence score bounds
    with pytest.raises(ValueError, match="confidence_score must be between 0.0 and 1.0"):
        DigitalTwinFact(
            fact_id="f4",
            fact_type=FactType.ENTITY_EXISTENCE,
            subject_urn="urn:systemmind:host:mach-01",
            predicate="exists",
            object_value="true",
            source_component="detector",
            collector_method="api",
            verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
            device_id="dev-01",
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            evidence_sha256=valid_evidence,
            confidence_score=1.5,
        )

    # 5. Serialization roundtrip
    fact = DigitalTwinFact(
        fact_id="fact_valid_01",
        fact_type=FactType.ENTITY_ATTRIBUTE,
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value="8",
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        evidence_sha256=valid_evidence,
        confidence_score=1.0,
        metadata={"ownership": "SYSTEM_MANAGED"},
    )
    d = fact.to_dict()
    reconstructed = DigitalTwinFact.from_dict(d)
    assert reconstructed == fact


def test_cryptographic_evidence_sealing():
    """Verifies deterministic SHA-256 evidence sealing and tamper detection (INV-PROV-02)."""
    h1 = compute_fact_evidence_sha256(
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value=8,
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        observed_at_epoch_ms=1700000000000,
    )
    assert len(h1) == 64

    # Identical parameters yield identical hash
    h2 = compute_fact_evidence_sha256(
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value="8",  # String vs int serialized canonically
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        observed_at_epoch_ms=1700000000000,
    )
    assert h1 == h2

    # Mutation in any field alters the evidence hash
    h_mutated = compute_fact_evidence_sha256(
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value=16,  # Mutated value
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        observed_at_epoch_ms=1700000000000,
    )
    assert h1 != h_mutated

    # Verification helper
    fact = DigitalTwinFact(
        fact_id="fact_test_01",
        fact_type=FactType.ENTITY_ATTRIBUTE,
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value="8",
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        evidence_sha256=h1,
    )
    assert FactProvenanceManager.verify_fact_integrity(fact) is True

    # Tampered fact
    tampered_fact = DigitalTwinFact(
        fact_id="fact_test_01",
        fact_type=FactType.ENTITY_ATTRIBUTE,
        subject_urn="urn:systemmind:cpu:hw-cpu0",
        predicate="core_count",
        object_value="16",  # Tampered
        source_component="macos_cpu_detector",
        collector_method="sysctl:hw.ncpu",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        device_id="dev-01",
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
        evidence_sha256=h1,  # Still has old hash
    )
    assert FactProvenanceManager.verify_fact_integrity(tampered_fact) is False


def test_fact_extraction_from_twin_entity():
    """Verifies decomposing a TwinEntity into atomic facts with privacy scrubbing (SC-04)."""
    entity = TwinEntity(
        entity_id="urn:systemmind:kernel:mach-27.0.0",
        entity_type=TwinEntityType.OS_KERNEL,
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        attributes={
            "version": "Darwin 27.0.0",
            "arch": "arm64",
            "sip_active": True,
            "private_key": "MIIEvgIBADANBgk...",  # Should be scrubbed!
        },
        created_at="2026-11-19T10:00:00Z",
        updated_at="2026-11-19T10:00:00Z",
        provenance_source="darwin_sysctl",
    )

    facts = FactExtractionEngine.extract_from_entity(
        entity=entity,
        device_id="dev-01",
        source_component="macos_identity_detector",
        collector_method="sysctl:kern.osrelease",
        verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
    )

    # Should contain 1 existence fact + 3 attribute facts (private_key scrubbed)
    assert len(facts) == 4
    predicates = {f.predicate for f in facts}
    assert predicates == {"exists", "version", "arch", "sip_active"}
    assert "private_key" not in predicates

    # All facts share metadata ownership
    for f in facts:
        assert f.metadata["ownership"] == ComponentOwnership.SYSTEM_MANAGED.value
        assert f.verification_tier == ProvenanceTier.KERNEL_AUTHORITATIVE
        assert f.scan_proves_safe is False


def test_fact_extraction_from_twin_relationship():
    """Verifies decomposing a TwinRelationship into an atomic relationship fact."""
    rel = TwinRelationship(
        relation_id="rel:host_contains_kernel",
        source_id="urn:systemmind:host:mach-01",
        target_id="urn:systemmind:kernel:mach-27.0.0",
        relation_type=TwinRelationType.CONTAINS,
        observed_at="2026-11-19T10:00:00Z",
        confidence=0.95,
        properties={"boot_order": 1},
    )

    fact = FactExtractionEngine.extract_from_relationship(
        relationship=rel,
        device_id="dev-01",
        source_component="topology_builder",
        collector_method="graph_assembly",
        verification_tier=ProvenanceTier.INFERRED_DERIVED,
        observed_at_iso="2026-11-19T10:00:00Z",
        observed_at_epoch_ms=1700000000000,
    )

    assert fact.fact_type == FactType.ENTITY_RELATIONSHIP
    assert fact.subject_urn == "urn:systemmind:host:mach-01"
    assert fact.predicate == "CONTAINS"
    assert fact.object_value == "urn:systemmind:kernel:mach-27.0.0"
    assert fact.confidence_score == 0.95
    assert fact.metadata["relation_id"] == "rel:host_contains_kernel"
    assert fact.metadata["boot_order"] == 1


def test_hierarchical_verification_tiers(memory_db):
    """Verifies authority tiering and filtering across all 5 verification tiers (INV-PROV-03)."""
    mgr = FactProvenanceManager(memory_db)
    device_id = "dev-tier-test"

    tiers = [
        (ProvenanceTier.KERNEL_AUTHORITATIVE, "sysctl:kern.osrelease"),
        (ProvenanceTier.SUBSYSTEM_VERIFIED, "launchctl:print"),
        (ProvenanceTier.USER_SPACE_OBSERVED, "ps:procinfo"),
        (ProvenanceTier.INFERRED_DERIVED, "graph_inference"),
        (ProvenanceTier.SYNTHETIC_MOCK, "mock_adapter"),
    ]

    for idx, (tier, method) in enumerate(tiers):
        evidence = compute_fact_evidence_sha256(
            subject_urn=f"urn:systemmind:ent:{idx}",
            predicate="status",
            object_value="active",
            source_component="test_collector",
            collector_method=method,
            observed_at_epoch_ms=1700000000000 + idx,
        )
        fact = DigitalTwinFact(
            fact_id=f"fact_tier_{idx}",
            fact_type=FactType.ENTITY_ATTRIBUTE,
            subject_urn=f"urn:systemmind:ent:{idx}",
            predicate="status",
            object_value="active",
            source_component="test_collector",
            collector_method=method,
            verification_tier=tier,
            device_id=device_id,
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000 + idx,
            evidence_sha256=evidence,
        )
        mgr.record_fact(fact)

    # Query each tier
    for tier, _ in tiers:
        results = mgr.get_facts_by_tier(tier, device_id)
        assert len(results) == 1
        assert results[0].verification_tier == tier


def test_fact_persistence_and_queries(memory_db):
    """Verifies relational database persistence, batch recording, and predicate queries."""
    mgr = FactProvenanceManager(memory_db)
    device_id = "dev-query-test"
    urn = "urn:systemmind:app:com.apple.finder"

    facts = [
        DigitalTwinFact(
            fact_id=f"f_app_{i}",
            fact_type=FactType.ENTITY_ATTRIBUTE,
            subject_urn=urn,
            predicate=pred,
            object_value=val,
            source_component="macos_app_detector",
            collector_method="mdls:bundle_info",
            verification_tier=ProvenanceTier.SUBSYSTEM_VERIFIED,
            device_id=device_id,
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            evidence_sha256=compute_fact_evidence_sha256(
                urn, pred, val, "macos_app_detector", "mdls:bundle_info", 1700000000000
            ),
        )
        for i, (pred, val) in enumerate([
            ("bundle_id", "com.apple.finder"),
            ("version", "14.2"),
            ("is_running", "true"),
        ])
    ]

    count = mgr.record_facts_batch(facts)
    assert count == 3

    # Query all facts for entity
    all_facts = mgr.get_facts_for_entity(urn, device_id)
    assert len(all_facts) == 3

    # Query specific predicate
    v_fact = mgr.get_latest_fact(urn, "version", device_id)
    assert v_fact is not None
    assert v_fact.object_value == "14.2"


def test_point_in_time_fact_state_reconstruction(memory_db):
    """Verifies historical point-in-time state reconstruction across mutating facts (INV-PROV-07)."""
    mgr = FactProvenanceManager(memory_db)
    device_id = "dev-pit-test"
    cpu_urn = "urn:systemmind:cpu:cpu0"

    # Sequence of mutations for cpu.frequency
    epochs = [1000, 2000, 3000]
    frequencies = ["3.2", "3.5", "2.8"]

    for epoch, freq in zip(epochs, frequencies):
        fact = DigitalTwinFact(
            fact_id=f"f_freq_{epoch}",
            fact_type=FactType.ENTITY_ATTRIBUTE,
            subject_urn=cpu_urn,
            predicate="frequency_ghz",
            object_value=freq,
            source_component="macos_cpu_detector",
            collector_method="sysctl:frequency",
            verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
            device_id=device_id,
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=epoch,
            evidence_sha256=compute_fact_evidence_sha256(
                cpu_urn, "frequency_ghz", freq, "macos_cpu_detector", "sysctl:frequency", epoch
            ),
        )
        mgr.record_fact(fact)

    # Query at T = 999 (before any observation) -> empty
    assert len(mgr.get_facts_at(999, device_id, cpu_urn)) == 0

    # Query at T = 1500 -> should resolve epoch 1000 ("3.2")
    facts_1500 = mgr.get_facts_at(1500, device_id, cpu_urn)
    assert len(facts_1500) == 1
    assert facts_1500[0].object_value == "3.2"

    # Query at T = 2500 -> should resolve epoch 2000 ("3.5")
    facts_2500 = mgr.get_facts_at(2500, device_id, cpu_urn)
    assert len(facts_2500) == 1
    assert facts_2500[0].object_value == "3.5"

    # Query at T = 4000 -> should resolve epoch 3000 ("2.8")
    facts_4000 = mgr.get_facts_at(4000, device_id, cpu_urn)
    assert len(facts_4000) == 1
    assert facts_4000[0].object_value == "2.8"


def test_entity_provenance_chain_verification(memory_db):
    """Verifies cryptographic evidence verification and detection of unauthorized tampering."""
    mgr = FactProvenanceManager(memory_db)
    device_id = "dev-chain-test"
    urn = "urn:systemmind:vol:data"

    facts = [
        DigitalTwinFact(
            fact_id=f"f_vol_{i}",
            fact_type=FactType.ENTITY_ATTRIBUTE,
            subject_urn=urn,
            predicate=pred,
            object_value=val,
            source_component="macos_storage_detector",
            collector_method="statvfs",
            verification_tier=ProvenanceTier.SUBSYSTEM_VERIFIED,
            device_id=device_id,
            observed_at_iso="2026-11-19T10:00:00Z",
            observed_at_epoch_ms=1700000000000,
            evidence_sha256=compute_fact_evidence_sha256(
                urn, pred, val, "macos_storage_detector", "statvfs", 1700000000000
            ),
        )
        for i, (pred, val) in enumerate([("mount", "/System/Volumes/Data"), ("fs", "apfs")])
    ]
    mgr.record_facts_batch(facts)

    # 1. Untampered chain should pass cleanly
    is_valid, count, errs = mgr.verify_entity_provenance_chain(urn, device_id)
    assert is_valid is True
    assert count == 2
    assert len(errs) == 0

    # 2. Directly tamper with a record in the database
    memory_db.execute(
        "UPDATE digital_twin_facts SET object_value = 'hacked_mount' WHERE predicate = 'mount'"
    )
    memory_db.commit()

    # 3. Verification must fail with evidence mismatch
    is_valid, count, errs = mgr.verify_entity_provenance_chain(urn, device_id)
    assert is_valid is False
    assert count == 2
    assert len(errs) == 1
    assert "Evidence mismatch" in errs[0]


def test_packaging_and_ast_safety():
    """Verifies that Day 079 audit passes all packaging and AST zero-ambient-shell safety checks."""
    result = ProvenanceMetadataValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert result.provenance_module_present is True
    assert result.design_note_present is True
    assert result.migration_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_provenance_valid is True
    assert result.scan_proves_safe is False
    assert len(result.issues) == 0
