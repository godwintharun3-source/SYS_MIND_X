# DAY 081 — Current Hardware and OS State Queries

## 1. Architectural Context & Objective

In SYSTEM MIND X, the Temporal Digital Twin acts as the authoritative, tamper-evident epistemic model of the managed host computer. Telemetry collected across heterogeneous sensors (Darwin sysctl, Mach VM, Endpoint Security, FSEvents, launchd, diskutil, IOPowerSources, Metal, IOUSBHost, and synthetic adapters) is continuously ingested as typed entities, property graph relationships, timestamped observation records, validity intervals, and cryptographically sealed provenance facts.

Prior to Day 081, querying current hardware configuration and operating system posture required either:
1. Directly querying live OS collectors (violating the digital twin decoupling boundary and risking execution latency or permission failures during evaluation), or
2. Writing low-level fragmented SQL statements across `hardware_entities`, `os_kernel_entities`, `system_observation_records`, `entity_temporal_validity`, `digital_twin_facts`, and `observation_quality_scores`.

Day 081 establishes the **Hardware & OS State Query Engine** (`src/system_mind/twin/hardware_os_queries.py`), schema migration `0016` (`src/system_mind/database/migrations/0016_hardware_os_state_views_and_indices.sql`), packaging validator (`src/system_mind/packaging/hardware_os_queries.py`), and developer CLI tool (`tools/detect_hardware_os_queries.py`).

---

## 2. Invariants & Mathematical Guarantees

- **INV-QUERY-01 (Temporal Freshness Resolution):**
  Every queried hardware and OS component reflects the latest temporal validity window $\Delta T = [T_{\text{observed}}, T_{\text{valid\_until}}]$. If $T_{\text{now}} > T_{\text{valid\_until}}$, the component is deterministically marked with its decay status (`AGING`, `STALE`, or `EXPIRED`) and staleness score $S \in [0.0, 1.0]$.
- **INV-QUERY-02 (Epistemic Confidence Propagation):**
  Every queried component retains its evaluated epistemic confidence score $C \in [0.0, 1.0]$ and tier (`KERNEL_AUTHORITATIVE`, `SUBSYSTEM_VERIFIED`, `HEURISTIC_PARSED`, `DEGRADED_PARTIAL`, `ESTIMATED_MOCK`) derived from Day 080 source-quality scoring.
- **INV-QUERY-03 (Component Ownership Invariance — SC-02):**
  Hardware devices, physical/virtual memory, CPU cores, display controllers, kernel release, and core OS installations are strictly immutable system foundations classified as `ComponentOwnership.SYSTEM_MANAGED`.
- **INV-QUERY-04 (Universal "Scan != Safe" Invariant — SC-03):**
  Querying hardware inventory or OS security posture returns measured telemetry. It NEVER denotes that the host or any peripheral is safe, malware-free, or trustworthy (`CHECK (scan_proves_safe = 0)`).
- **INV-QUERY-05 (Point-in-Time Historical Reconstruction):**
  For any query timestamp $T_{\text{hist}} \le T_{\text{now}}$, the query engine accurately reconstructs the exact hardware topology and OS kernel configuration as observed at $T_{\text{hist}}$, filtering observations where $T_{\text{observed}} \le T_{\text{hist}}$.
- **INV-QUERY-06 (Subsystem Completeness):**
  A current hardware summary must aggregate all foundational subsystems: CPU, Memory, Storage Volumes, Power/Battery, Network Interfaces, Display/GPU, and USB Peripherals.
- **INV-QUERY-07 (Fact Provenance Grounding):**
  Detailed component queries bind directly to atomic provenance facts (`digital_twin_facts`) and evidence digests ($H_{\text{evid}}$), ensuring end-to-end traceability from query output back to collector method and kernel syscall.
- **INV-QUERY-08 (Zero Ambient Shell Authority — SC-01):**
  All state queries execute purely in-memory via parameterized SQL statements and SQLite relational views without invoking shell subprocesses (`shell=False`).

---

## 3. Relational Schema Architecture (Migration 0016)

Migration `0016_hardware_os_state_views_and_indices.sql` introduces optimized relational views and compound indexes:

```sql
-- View: Current Hardware Entities with Temporal Freshness & Quality
CREATE VIEW IF NOT EXISTS v_current_hardware_entities AS
SELECT 
    h.entity_urn,
    h.device_id,
    h.category,
    h.model_name,
    h.vendor,
    h.serial_hash,
    h.attributes_json,
    h.observed_at,
    h.provenance_source,
    COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
    COALESCE(v.staleness_score, 0.0) AS staleness_score,
    COALESCE(v.is_stale, 0) AS is_stale,
    COALESCE(v.valid_until_epoch_ms, 0) AS valid_until_epoch_ms,
    COALESCE(q.final_confidence_score, 1.0) AS confidence_score,
    COALESCE(q.confidence_tier, 'SUBSYSTEM_VERIFIED') AS confidence_tier,
    h.scan_proves_safe
FROM hardware_entities h
LEFT JOIN entity_temporal_validity v ON h.entity_urn = v.entity_urn
LEFT JOIN observation_quality_scores q ON h.entity_urn = q.entity_urn;

-- View: Current OS Kernel Entities with Temporal Freshness & Quality
CREATE VIEW IF NOT EXISTS v_current_os_kernel_entities AS
SELECT 
    o.entity_urn,
    o.device_id,
    o.os_family,
    o.product_version,
    o.build_version,
    o.kernel_release,
    o.architecture,
    o.security_posture_json,
    o.observed_at,
    o.provenance_source,
    COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
    COALESCE(v.staleness_score, 0.0) AS staleness_score,
    COALESCE(v.is_stale, 0) AS is_stale,
    COALESCE(q.final_confidence_score, 0.98) AS confidence_score,
    COALESCE(q.confidence_tier, 'KERNEL_AUTHORITATIVE') AS confidence_tier,
    o.scan_proves_safe
FROM os_kernel_entities o
LEFT JOIN entity_temporal_validity v ON o.entity_urn = v.entity_urn
LEFT JOIN observation_quality_scores q ON o.entity_urn = q.entity_urn;

-- Compound indexes for rapid observation retrieval
CREATE INDEX IF NOT EXISTS idx_obs_records_device_type_epoch 
ON system_observation_records (device_id, observation_type, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_obs_records_entity_epoch 
ON system_observation_records (entity_urn, observed_at_epoch_ms DESC);
```

---

## 4. Query Engine Interfaces

The query engine exposes clean, strongly typed methods:

```python
class HardwareOsQueryEngine:
    def query_current_os_state(self, device_id: str) -> Optional[OsStateSnapshot]:
        """Resolves current OS version, Darwin kernel release, uptime, and security posture."""

    def query_current_hardware_components(
        self, device_id: str, category: Optional[str] = None
    ) -> List[HardwareComponentState]:
        """Resolves all active hardware components or filtered by category."""

    def query_current_system_state(self, device_id: str) -> CurrentSystemState:
        """Aggregates unified hardware and OS state summary with freshness metrics."""

    def query_hardware_component_detail(
        self, entity_urn: str, device_id: Optional[str] = None
    ) -> Optional[HardwareComponentDetail]:
        """Fetches component detail enriched with atomic provenance facts and quality penalties."""

    def query_hardware_state_at(
        self, target_epoch_ms: int, device_id: str
    ) -> List[HardwareComponentState]:
        """Reconstructs historical hardware topology at specific epoch millisecond."""

    def query_os_state_at(
        self, target_epoch_ms: int, device_id: str
    ) -> Optional[OsStateSnapshot]:
        """Reconstructs historical OS state and security posture at specific epoch millisecond."""

    def query_stale_components(self, device_id: str) -> List[HardwareComponentState]:
        """Returns components whose observations have decayed or expired."""
```
