# DAY 079 — Provenance Metadata for Every Digital-Twin Fact

## 1. Architectural Context & Objective

In SYSTEM MIND X, the Temporal Digital Twin maintains an accurate, queryable, time-indexed property graph of host entities (operating system, kernel, CPU, memory, storage volumes, network interfaces, installed applications, processes, launchd services, and monitored filesystem nodes).

Prior to Day 079, digital twin entities recorded a coarse string property `provenance_source: str = "telemetry_pipeline"`, and observation records sealed payload SHA-256 digests. However, within an AI-native operating system control plane, an AI reasoning engine or deterministic policy broker must not operate on ungrounded or anonymous claims. Every discrete assertion—whether an entity existence assertion, a specific hardware attribute (e.g., `cpu.core_count = 8`), an operating system configuration setting (e.g., `ssv.is_sealed = True`), or a directed topological relationship (e.g., `APPLICATION -> OWNS -> PROCESS`)—represents a distinct **fact**.

Day 079 establishes the formal **Fact Provenance Architecture** for the temporal digital twin. Every digital-twin fact is modeled as an atomic, cryptographically sealed, provenance-grounded assertion with:
1. Exact source collector and inspection mechanism (e.g., `sysctl -n hw.ncpu`, `libproc proc_pidinfo`, `EndpointSecurity NOTIFY_EXEC`, `statvfs`).
2. Categorical verification tier (`KERNEL_AUTHORITATIVE`, `SUBSYSTEM_VERIFIED`, `USER_SPACE_OBSERVED`, `INFERRED_DERIVED`, `SYNTHETIC_MOCK`).
3. Dual-time temporal anchoring (UTC ISO 8601 and integer epoch milliseconds).
4. Deterministic cryptographic evidence sealing (`evidence_sha256`).
5. Bounded epistemic confidence score ($0.0 \le c \le 1.0$).
6. Universal "Scan != Safe" enforcement (`SC-03` / `CHECK (scan_proves_safe = 0)`).
7. Non-destructive temporal persistence enabling point-in-time fact reconstruction.

---

## 2. Mathematical Formalism & Invariants

### 2.1 Fact Tuple Definition
A digital-twin fact $F$ is formalized as an 11-tuple:
$$F = (id, \tau, U_{\text{subj}}, P, V_{\text{obj}}, S_{\text{comp}}, M_{\text{coll}}, T_{\text{ver}}, t_{\text{obs}}, c, H_{\text{evid}})$$

Where:
- $id \in \text{UUIDv4} \cup \text{SHA256}$: Unique fact identifier.
- $\tau \in \text{FactType}$: Fact categorization (`ENTITY_EXISTENCE`, `ENTITY_ATTRIBUTE`, `ENTITY_RELATIONSHIP`, `SYSTEM_CONFIGURATION_STATE`, `SECURITY_POSTURE_STATE`).
- $U_{\text{subj}} \in \text{EntityUrn}$: Canonical URN of the subject entity (`urn:systemmind:<domain>:<qualifier>`).
- $P \in \text{String}$: Predicate identifier (e.g., `core_count`, `is_sealed`, `CONTAINS`, `OWNS`).
- $V_{\text{obj}} \in \text{Any}$: Canonical serialized JSON representation of the object value or target URN.
- $S_{\text{comp}} \in \text{String}$: Subsystem collector component (e.g., `macos_cpu_detector`, `macos_storage_detector`).
- $M_{\text{coll}} \in \text{String}$: Concrete collection invocation or query method (e.g., `sysctl:hw.ncpu`, `mount:statvfs`).
- $T_{\text{ver}} \in \text{ProvenanceTier}$: Epistemic authority tier.
- $t_{\text{obs}} = (t_{\text{iso}}, t_{\text{epoch\_ms}})$: Dual-clock temporal timestamp.
- $c \in [0.0, 1.0]$: Epistemic confidence score.
- $H_{\text{evid}} \in \text{Hex}_{64}$: Cryptographic SHA-256 evidence digest.

### 2.2 Invariant System

- **INV-PROV-01 (Atomic Fact Grounding):** Every assertion in the digital twin graph (entity presence, attribute key-value, or relationship edge) must map to an atomic `DigitalTwinFact` record possessing non-empty `source_component` and `collector_method`.
- **INV-PROV-02 (Cryptographic Evidence Sealing):** The evidence digest $H_{\text{evid}}$ is deterministically derived via:
  $$H_{\text{evid}} = \text{SHA-256}\Big(\text{canonical\_json}(U_{\text{subj}}, P, V_{\text{obj}}, S_{\text{comp}}, M_{\text{coll}}, t_{\text{epoch\_ms}})\Big)$$
- **INV-PROV-03 (Hierarchical Verification Tiering):** Authority tiers are strictly ordered:
  $$\text{KERNEL\_AUTHORITATIVE} > \text{SUBSYSTEM\_VERIFIED} > \text{USER\_SPACE\_OBSERVED} > \text{INFERRED\_DERIVED} > \text{SYNTHETIC\_MOCK}$$
  Synthetic test mocks and user-space parsers are structurally prohibited from claiming `KERNEL_AUTHORITATIVE`.
- **INV-PROV-04 (Universal "Scan != Safe" Invariant):** All fact models and database tables enforce `scan_proves_safe = False` and `CHECK (scan_proves_safe = 0)`. Recording a system fact reflects factual observation, never software safety.
- **INV-PROV-05 (Bounded Epistemic Confidence):** Confidence scores are strictly bounded:
  $$\forall F, \quad 0.0 \le F.c \le 1.0$$
- **INV-PROV-06 (Dual-Clock Temporal Anchoring):** Every fact binds UTC ISO 8601 wall-clock string and monotonic epoch milliseconds, satisfying $t_{\text{epoch\_ms}} = \lfloor \text{unix\_timestamp}(t_{\text{iso}}) \times 1000 \rfloor$.
- **INV-PROV-07 (Non-Destructive Temporal Fact Versioning):** When an attribute mutates, historical fact records are retained. Point-in-time fact queries at target epoch $T$ resolve the latest fact record where $t_{\text{epoch\_ms}} \le T$.
- **INV-PROV-08 (Privacy Perimeter Protection — SC-04):** Fact predicates and values are scrubbed against credential patterns (`password`, `token`, `secret`, `private_key`). Personal file contents and excluded directories are strictly rejected.
- **INV-PROV-09 (Zero Ambient Shell Authority — SC-01):** All fact extraction, hashing, and database persistence execute purely in-memory via parameterized SQL without ambient shell processes (`shell=False`).

---

## 3. Schema Architecture (Migration 0014)

```sql
CREATE TABLE IF NOT EXISTS digital_twin_facts (
    fact_id TEXT PRIMARY KEY,
    fact_type TEXT NOT NULL,
    subject_urn TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    source_component TEXT NOT NULL,
    collector_method TEXT NOT NULL,
    verification_tier TEXT NOT NULL,
    device_id TEXT NOT NULL,
    observed_at_iso TEXT NOT NULL,
    observed_at_epoch_ms INTEGER NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    parent_event_id TEXT,
    confidence_score REAL NOT NULL DEFAULT 1.0 CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_dt_facts_subject_urn ON digital_twin_facts (subject_urn);
CREATE INDEX IF NOT EXISTS idx_dt_facts_predicate ON digital_twin_facts (predicate);
CREATE INDEX IF NOT EXISTS idx_dt_facts_subject_predicate ON digital_twin_facts (subject_urn, predicate);
CREATE INDEX IF NOT EXISTS idx_dt_facts_device_id ON digital_twin_facts (device_id);
CREATE INDEX IF NOT EXISTS idx_dt_facts_verification_tier ON digital_twin_facts (verification_tier);
CREATE INDEX IF NOT EXISTS idx_dt_facts_observed_epoch_ms ON digital_twin_facts (observed_at_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_dt_facts_evidence_sha256 ON digital_twin_facts (evidence_sha256);
```

---

## 4. Subsystem Components

1. `src/system_mind/twin/provenance.py`: Core domain models (`DigitalTwinFact`, `FactProvenanceEnvelope`, enums `FactType`, `ProvenanceTier`), evidence hashing routines, decomposition engine (`FactExtractionEngine`), and persistence manager (`FactProvenanceManager`).
2. `src/system_mind/database/migrations/0014_fact_provenance_metadata.sql`: Reversible migration creating `digital_twin_facts` with check constraints and 7 performance indexes.
3. `src/system_mind/packaging/provenance_metadata.py`: Programmatic validator `ProvenanceMetadataValidator` and audit model `ProvenanceMetadataAuditResult`.
4. `tools/detect_fact_provenance.py`: Developer CLI tool for inspecting facts, verifying evidence digests, and querying historical provenance chains.
5. `tests/test_fact_provenance.py`: Polyglot unit, integration, and invariant tests.
