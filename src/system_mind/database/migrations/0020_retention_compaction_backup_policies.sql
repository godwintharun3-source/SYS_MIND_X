-- Migration: 0020_retention_compaction_backup_policies
-- Description: Database retention policy specifications, maintenance operation audit ledger, and verified backup registry
-- Date: 2026-11-20

-- UP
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

-- Seed default retention policy configurations
INSERT OR IGNORE INTO database_retention_policies (
    policy_id, domain_name, target_table, retention_days, is_enabled, description, scan_proves_safe
) VALUES 
(
    'pol-obs', 'OBSERVATIONS', 'system_observation_records', 7, 1,
    'Periodic high-frequency telemetry observation records from hardware and OS collectors', 0
),
(
    'pol-obs-qual', 'OBSERVATION_QUALITY_SCORES', 'observation_quality_scores', 7, 1,
    'Epistemic confidence scores and latency penalty assessments for observation records', 0
),
(
    'pol-obs-deltas', 'OBSERVATION_DELTAS', 'observation_deltas', 14, 1,
    'Computed attribute differences and change classifications between consecutive observations', 0
),
(
    'pol-proc', 'PROCESS_LIFECYCLE', 'process_lifecycle_events', 30, 1,
    'Process start, exit, and runtime tracking records for terminal exited processes only', 0
),
(
    'pol-file', 'FILE_LIFECYCLE', 'file_lifecycle_events', 30, 1,
    'Filesystem creation and modification event records for confirmed deleted files only', 0
),
(
    'pol-snapshots', 'SNAPSHOTS', 'digital_twin_snapshots', 30, 1,
    'Periodic graph topology snapshots and canonical state digests', 0
),
(
    'pol-maint', 'MAINTENANCE_RUNS', 'database_maintenance_runs', 90, 1,
    'Historical audit logs of database retention, compaction, and backup executions', 0
);

-- Indexes for efficient querying of policies, maintenance runs, and backup catalogs
CREATE INDEX IF NOT EXISTS idx_retention_domain ON database_retention_policies (domain_name);
CREATE INDEX IF NOT EXISTS idx_maint_runs_device_epoch ON database_maintenance_runs (device_id, started_at_epoch_ms DESC);
CREATE INDEX IF NOT EXISTS idx_maint_runs_type ON database_maintenance_runs (run_type);
CREATE INDEX IF NOT EXISTS idx_backups_device_epoch ON database_backups (device_id, created_at_epoch_ms DESC);
CREATE INDEX IF NOT EXISTS idx_backups_sha256 ON database_backups (sha256_hash);

-- DOWN
DROP INDEX IF EXISTS idx_backups_sha256;
DROP INDEX IF EXISTS idx_backups_device_epoch;
DROP INDEX IF EXISTS idx_maint_runs_type;
DROP INDEX IF EXISTS idx_maint_runs_device_epoch;
DROP INDEX IF EXISTS idx_retention_domain;
DROP TABLE IF EXISTS database_backups;
DROP TABLE IF EXISTS database_maintenance_runs;
DROP TABLE IF EXISTS database_retention_policies;
