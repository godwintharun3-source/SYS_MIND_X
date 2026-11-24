"""Packaging and safety invariant validator for Day 079 Provenance Metadata for Digital-Twin Facts."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ProvenanceMetadataAuditResult:
    """Outcome of auditing Day 079 provenance metadata components and invariants."""

    valid: bool
    issues: tuple[str, ...]
    provenance_module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_provenance_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class ProvenanceMetadataValidator:
    """Audits the completeness, safety, and packaging of Day 079 fact provenance metadata."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0014_fact_provenance_metadata.sql"),
        Path("src/system_mind/twin/provenance.py"),
        Path("docs/design/DAY_079_PROVENANCE_METADATA_FOR_DIGITAL_TWIN_FACTS.md"),
        Path("tools/detect_fact_provenance.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ProvenanceMetadataAuditResult:
        """Executes comprehensive packaging audit across fact provenance metadata components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0014_fact_provenance_metadata.sql"
        )
        module_file = base / "src/system_mind/twin/provenance.py"
        design_file = (
            base / "docs/design/DAY_079_PROVENANCE_METADATA_FOR_DIGITAL_TWIN_FACTS.md"
        )
        tool_file = base / "tools/detect_fact_provenance.py"

        migration_present = migration_file.is_file()
        if not migration_present:
            issues.append(f"Missing migration file: {migration_file.relative_to(base)}")

        provenance_module_present = module_file.is_file()
        if not provenance_module_present:
            issues.append(f"Missing provenance module: {module_file.relative_to(base)}")

        design_note_present = design_file.is_file()
        if not design_note_present:
            issues.append(f"Missing design note: {design_file.relative_to(base)}")

        tool_present = tool_file.is_file()
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file.relative_to(base)}")

        # AST Safety Check (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        for target in [module_file, tool_file]:
            if target.is_file():
                try:
                    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if node.func.attr in ("system", "popen", "spawn"):
                                    ast_safety_valid = False
                                    issues.append(
                                        f"Prohibited shell execution AST node '{node.func.attr}' in {target.name}"
                                    )
                except Exception as exc:
                    ast_safety_valid = False
                    issues.append(f"AST parse error in {target.name}: {exc}")

        # Charter Invariant Checks (SC-03: scan_proves_safe check constraint)
        charter_invariants_valid = True
        if migration_present:
            sql_text = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe" not in sql_text or "CHECK (scan_proves_safe = 0)" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0014 missing CHECK (scan_proves_safe = 0) constraint.")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0014 missing reversible -- UP or -- DOWN markers.")

        # Functional Provenance Test
        functional_provenance_valid = True
        if migration_present and provenance_module_present:
            try:
                from system_mind.core.types import ComponentOwnership
                from system_mind.twin.models import TwinEntity, TwinEntityType, TwinRelationship, TwinRelationType
                from system_mind.twin.provenance import (
                    FactExtractionEngine,
                    FactProvenanceManager,
                    FactType,
                    ProvenanceTier,
                    compute_fact_evidence_sha256,
                )

                conn = sqlite3.connect(":memory:")
                up_sql = sql_text.split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)

                mgr = FactProvenanceManager(conn)

                # Test entity fact extraction
                ent = TwinEntity(
                    entity_id="urn:systemmind:cpu:dev-01:cpu0",
                    entity_type=TwinEntityType.HARDWARE_DEVICE,
                    ownership=ComponentOwnership.SYSTEM_MANAGED,
                    attributes={"core_count": 8, "model": "Apple M1", "is_efficiency": False},
                    created_at="2026-11-19T10:00:00Z",
                    updated_at="2026-11-19T10:00:00Z",
                    provenance_source="macos_cpu_detector",
                    is_stale=False,
                )
                facts = FactExtractionEngine.extract_from_entity(
                    entity=ent,
                    device_id="dev-01",
                    source_component="macos_cpu_detector",
                    collector_method="sysctl:hw.ncpu",
                    verification_tier=ProvenanceTier.KERNEL_AUTHORITATIVE,
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                    confidence=1.0,
                )

                if len(facts) != 4:  # exists + 3 attributes
                    functional_provenance_valid = False
                    issues.append(f"Expected 4 extracted facts from entity, got {len(facts)}")

                # Persist batch
                mgr.record_facts_batch(facts)

                # Query facts
                retrieved = mgr.get_facts_for_entity(ent.entity_id)
                if len(retrieved) != 4:
                    functional_provenance_valid = False
                    issues.append(f"Expected 4 retrieved facts, got {len(retrieved)}")

                # Test evidence verification
                valid_chain, count, errs = mgr.verify_entity_provenance_chain(ent.entity_id)
                if not valid_chain or count != 4 or errs:
                    functional_provenance_valid = False
                    issues.append(f"Evidence verification failed: {errs}")

                # Test relationship fact extraction
                rel = TwinRelationship(
                    relation_id="rel:dev-01:host_contains_cpu",
                    source_id="urn:systemmind:host:dev-01",
                    target_id=ent.entity_id,
                    relation_type=TwinRelationType.CONTAINS,
                    observed_at="2026-11-19T10:00:00Z",
                    confidence=1.0,
                )
                rel_fact = FactExtractionEngine.extract_from_relationship(
                    relationship=rel,
                    device_id="dev-01",
                    source_component="topology_builder",
                    collector_method="graph_assembly",
                    verification_tier=ProvenanceTier.INFERRED_DERIVED,
                    observed_at_iso="2026-11-19T10:00:00Z",
                    observed_at_epoch_ms=1700000000000,
                )
                mgr.record_fact(rel_fact)

                # Query by tier
                kernel_facts = mgr.get_facts_by_tier(ProvenanceTier.KERNEL_AUTHORITATIVE)
                if len(kernel_facts) != 4:
                    functional_provenance_valid = False
                    issues.append(f"Expected 4 kernel facts, got {len(kernel_facts)}")

                derived_facts = mgr.get_facts_by_tier(ProvenanceTier.INFERRED_DERIVED)
                if len(derived_facts) != 1:
                    functional_provenance_valid = False
                    issues.append(f"Expected 1 derived fact, got {len(derived_facts)}")

                # Test point-in-time fact state
                pit_facts = mgr.get_facts_at(1700000000000, "dev-01", ent.entity_id)
                if len(pit_facts) != 4:
                    functional_provenance_valid = False
                    issues.append(f"Expected 4 PIT facts, got {len(pit_facts)}")

                conn.close()
            except Exception as e:
                functional_provenance_valid = False
                issues.append(f"Functional provenance validation error: {e}")

        all_valid = (
            migration_present
            and provenance_module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_provenance_valid
            and len(issues) == 0
        )

        return ProvenanceMetadataAuditResult(
            valid=all_valid,
            issues=tuple(issues),
            provenance_module_present=provenance_module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_provenance_valid=functional_provenance_valid,
            scan_proves_safe=False,
        )
