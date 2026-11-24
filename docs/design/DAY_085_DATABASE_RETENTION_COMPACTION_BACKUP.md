# DAY 085 — Database Retention, Compaction and Backup Policies

## 1. Architectural Context & Objective

In SYSTEM MIND X, the Temporal Digital Twin maintains an append-only, tamper-evident epistemic history of system state. Over preceding days, dedicated database schemas and query engines were established for:
- System event storage with cryptographic hash chaining (`system_events` via Day 070)
- Observation records and delta tracking (`system_observation_records`, `observation_deltas` via Days 069 & 074)
- Process lifecycle tracking (`process_lifecycle_events` via Day 077)
- Filesystem lifecycle tracking (`file_lifecycle_events` via Day 078)
- Fact provenance and source quality scoring (`digital_twin_facts`, `observation_quality_scores` via Days 079 & 080)
- Consolidated historical timeline relational view (`v_historical_timeline` via Day 084)

In a continuous, 24/7 operating system environment, periodic telemetry, transient process lifecycles (compilers, shell scripts, worker threads), and rapid filesystem mutations can generate tens of thousands of records daily. Without structured lifecycle management:
1. High-frequency sensor observations would cause unbounded disk space consumption.
2. In-memory and B-tree index traversal times would degrade, increasing query latency across the historical timeline API.
3. Simply deleting SQLite rows does not return reclaimed storage space to the host filesystem unless SQLite page vacuuming and WAL truncation are explicitly managed.
4. Database backups must never block live event ingestion or cause partial/corrupted write states.

Day 085 establishes the **Database Retention, Compaction, and Hot Backup Engine** (`src/system_mind/twin/retention.py`), schema migration `0020` (`src/system_mind/database/migrations/0020_retention_compaction_backup_policies.sql`), packaging validator (`src/system_mind/packaging/retention.py`), developer CLI tool (`tools/detect_database_retention.py`), and test suite (`tests/test_database_retention.py`).

---

## 2. Invariants & Mathematical Guarantees

- **INV-RET-01 (Deterministic Tiered Retention):**
  Storage lifecycle is governed by explicit retention windows per domain:
  - `OBSERVATIONS` (default 7 days): Raw high-frequency periodic telemetry observations.
  - `OBSERVATION_QUALITY_SCORES` (default 7 days): Epistemic confidence evaluations bound to pruned observations.
  - `OBSERVATION_DELTAS` (default 14 days): Consecutive state diffs.
  - `PROCESS_LIFECYCLE` (default 30 days for exited processes): Terminal process exit records.
  - `FILE_LIFECYCLE` (default 30 days for deleted files): Terminal file deletion records.
  - `SNAPSHOTS` (default 30 days): Periodic digital twin graph snapshots.
  - `MAINTENANCE_RUNS` (default 90 days): Historical maintenance operation audit logs.
- **INV-RET-02 (Active State Preservation):**
  Retention pruning **NEVER** purges active processes (`exit_epoch_ms IS NULL`) or active filesystem nodes (`deleted_epoch_ms IS NULL`), regardless of creation timestamp. Only terminal states with confirmed exit or deletion are eligible for age-based pruning.
- **INV-RET-03 (Cryptographic Immutability of Append-Only Ledgers):**
  `system_events` retains strict append-only semantics enforced by database immutability triggers (`trg_system_events_prevent_delete`). Pruning never deletes records from `system_events` or breaks the cryptographic hash chain. Long-term historical preservation across epochs is achieved via verifiable backup snapshots.
- **INV-RET-04 (Non-Blocking Online Hot Backup):**
  Live database backups use SQLite's native online backup API (`sqlite3.Connection.backup()`), guaranteeing ACID consistency across snapshots without blocking concurrent reader or writer connections.
- **INV-RET-05 (Cryptographic Integrity Verification):**
  Every backup snapshot calculates a deterministic SHA-256 digest over the resulting backup file and executes an independent `PRAGMA integrity_check` on the backup file to guarantee zero page corruption prior to registration in `database_backups`.
- **INV-RET-06 (Compaction & Freelist Reclamation):**
  Compaction executes safe WAL checkpoints (`PRAGMA wal_checkpoint(TRUNCATE)`) to flush pending WAL pages and executes `VACUUM` to reclaim empty freelist pages back to the host filesystem, recording `initial_size_bytes`, `final_size_bytes`, and `bytes_freed`.
- **INV-RET-07 (Auditability & Safety Invariants — SC-03):**
  All maintenance operations (pruning, compaction, backups) are audited in `database_maintenance_runs` and `database_backups` with `scan_proves_safe = False` (`CHECK (scan_proves_safe = 0)`). A clean backup or vacuum never implies software safety or malware immunity.
- **INV-RET-08 (Zero Ambient Shell Authority — SC-01):**
  All database operations, WAL checkpoints, vacuum routines, and backup copies execute purely in-memory and through native SQLite C API bindings (`conn.backup()`) without invoking external shell processes (`shell=False`).

---

## 3. Relational Schema Architecture (Migration 0020)

Migration `0020_retention_compaction_backup_policies.sql` establishes three dedicated tables:

```sql
-- 1. Retention Policies Specification Table
CREATE TABLE IF NOT EXISTS database_retention_policies (
    policy_id TEXT PRIMARY KEY,
    domain_name TEXT NOT NULL UNIQUE,
    target_table TEXT NOT NULL,
    retention_days INTEGER NOT NULL CHECK (retention_days > 0),
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    last_pruned_epoch_ms INTEGER,
    description TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

-- 2. Database Maintenance Operations Ledger
CREATE TABLE IF NOT EXISTS database_maintenance_runs (
    run_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    run_type TEXT NOT NULL,
    started_at_iso TEXT NOT NULL,
    started_at_epoch_ms INTEGER NOT NULL,
    completed_at_iso TEXT NOT NULL,
    completed_at_epoch_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    initial_size_bytes INTEGER NOT NULL DEFAULT 0,
    final_size_bytes INTEGER NOT NULL DEFAULT 0,
    bytes_freed INTEGER NOT NULL DEFAULT 0,
    records_pruned_json TEXT NOT NULL DEFAULT '{}',
    details_json TEXT NOT NULL DEFAULT '{}',
    error_message TEXT,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

-- 3. Database Backups Registry
CREATE TABLE IF NOT EXISTS database_backups (
    backup_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    backup_type TEXT NOT NULL,
    source_db_path TEXT NOT NULL,
    backup_file_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256_hash TEXT NOT NULL,
    created_at_iso TEXT NOT NULL,
    created_at_epoch_ms INTEGER NOT NULL,
    wal_checkpointed INTEGER NOT NULL CHECK (wal_checkpointed IN (0, 1)),
    integrity_verified INTEGER NOT NULL CHECK (integrity_verified IN (0, 1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);
```

---

## 4. Domain Models & Lifecycle API

```python
class MaintenanceRunType(str, Enum):
    RETENTION_PRUNE = "RETENTION_PRUNE"
    COMPACTION_VACUUM = "COMPACTION_VACUUM"
    BACKUP_SNAPSHOT = "BACKUP_SNAPSHOT"
    INTEGRITY_CHECK = "INTEGRITY_CHECK"
    FULL_MAINTENANCE = "FULL_MAINTENANCE"

class MaintenanceStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"

class BackupType(str, Enum):
    FULL_ONLINE = "FULL_ONLINE"
    SCHEDULED_HOT = "SCHEDULED_HOT"
    MANUAL_SNAPSHOT = "MANUAL_SNAPSHOT"

@dataclass(frozen=True)
class RetentionPolicyConfig:
    policy_id: str
    domain_name: str
    target_table: str
    retention_days: int
    is_enabled: bool = True
    last_pruned_epoch_ms: Optional[int] = None
    description: str = ""
    scan_proves_safe: bool = False

@dataclass(frozen=True)
class PruneResult:
    run_id: str
    dry_run: bool
    total_records_pruned: int
    records_pruned_by_table: Dict[str, int]
    duration_ms: float
    success: bool
    error: Optional[str] = None
    scan_proves_safe: bool = False

@dataclass(frozen=True)
class CompactionResult:
    run_id: str
    initial_size_bytes: int
    final_size_bytes: int
    bytes_freed: int
    reclaimed_ratio: float
    integrity_verified: bool
    duration_ms: float
    success: bool
    error: Optional[str] = None
    scan_proves_safe: bool = False

@dataclass(frozen=True)
class BackupRecord:
    backup_id: str
    device_id: str
    backup_type: str
    source_db_path: str
    backup_file_path: str
    size_bytes: int
    sha256_hash: str
    created_at_iso: str
    created_at_epoch_ms: int
    wal_checkpointed: bool
    integrity_verified: bool
    metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False
```

---

## 5. Maintenance Manager Capabilities

The `DatabaseMaintenanceManager` provides:
1. `get_policies() -> List[RetentionPolicyConfig]`: Retrieves all active and disabled retention policies.
2. `update_policy(...)`: Configures retention window days and enablement.
3. `apply_retention_pruning(current_epoch_ms, dry_run) -> PruneResult`: Executes age-based deletion across telemetry tables while strictly preserving active processes and files.
4. `execute_compaction(vacuum=True) -> CompactionResult`: Truncates WAL and performs full `VACUUM` with integrity verification.
5. `create_online_backup(destination, backup_type, verify_integrity) -> BackupRecord`: Performs non-blocking hot backup using `conn.backup()`, computes SHA-256 digest, and executes `PRAGMA integrity_check`.
6. `verify_database_integrity() -> Tuple[bool, str]`: Runs `PRAGMA integrity_check` on the active connection.
7. `prune_old_backups(max_backups, max_age_days) -> List[str]`: Automatically rotates backup snapshots according to age and quantity retention thresholds.
8. `run_full_maintenance_cycle(backup_dir) -> Dict[str, Any]`: Coordinates backup -> retention prune -> compaction -> post-compaction verification in a single atomic sequence.
