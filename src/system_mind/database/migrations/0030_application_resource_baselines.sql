-- Migration: 0030_application_resource_baselines
-- Description: Relational schema for application empirical resource-use baselines across operational execution states
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_resource_baselines (
    baseline_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    execution_state TEXT NOT NULL CHECK (execution_state IN (
        'IDLE',
        'ACTIVE',
        'BACKGROUND',
        'PEAK',
        'AGGREGATE'
    )),
    sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count >= 1),
    observation_window_seconds REAL NOT NULL DEFAULT 0.0 CHECK (observation_window_seconds >= 0.0),
    avg_memory_rss_bytes INTEGER NOT NULL CHECK (avg_memory_rss_bytes >= 0),
    peak_memory_rss_bytes INTEGER NOT NULL CHECK (peak_memory_rss_bytes >= 0),
    min_memory_rss_bytes INTEGER NOT NULL CHECK (min_memory_rss_bytes >= 0),
    avg_memory_vms_bytes INTEGER NOT NULL DEFAULT 0 CHECK (avg_memory_vms_bytes >= 0),
    avg_cpu_percent REAL NOT NULL CHECK (avg_cpu_percent >= 0.0),
    peak_cpu_percent REAL NOT NULL CHECK (peak_cpu_percent >= 0.0),
    avg_process_count REAL NOT NULL DEFAULT 1.0 CHECK (avg_process_count >= 1.0),
    peak_process_count INTEGER NOT NULL DEFAULT 1 CHECK (peak_process_count >= 1),
    avg_thread_count REAL NOT NULL DEFAULT 1.0 CHECK (avg_thread_count >= 1.0),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    first_sampled_at TEXT NOT NULL,
    last_sampled_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_baseline_state UNIQUE (profile_urn, execution_state)
);

CREATE INDEX IF NOT EXISTS idx_app_baselines_profile 
ON application_resource_baselines (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_baselines_app_state 
ON application_resource_baselines (app_id, execution_state);

CREATE INDEX IF NOT EXISTS idx_app_baselines_state 
ON application_resource_baselines (execution_state);

CREATE VIEW IF NOT EXISTS v_application_resource_baselines AS
SELECT
    b.baseline_id,
    b.device_id,
    b.profile_urn,
    b.app_id,
    p.display_name,
    p.ownership,
    p.app_category,
    b.execution_state,
    b.sample_count,
    b.observation_window_seconds,
    b.avg_memory_rss_bytes,
    b.peak_memory_rss_bytes,
    b.min_memory_rss_bytes,
    b.avg_memory_vms_bytes,
    b.avg_cpu_percent,
    b.peak_cpu_percent,
    b.avg_process_count,
    b.peak_process_count,
    b.avg_thread_count,
    b.is_user_managed_protected,
    b.first_sampled_at,
    b.last_sampled_at,
    0 AS scan_proves_safe
FROM application_resource_baselines b
LEFT JOIN application_profiles p ON b.profile_urn = p.profile_urn;

-- DOWN
DROP VIEW IF EXISTS v_application_resource_baselines;
DROP INDEX IF EXISTS idx_app_baselines_state;
DROP INDEX IF EXISTS idx_app_baselines_app_state;
DROP INDEX IF EXISTS idx_app_baselines_profile;
DROP TABLE IF EXISTS application_resource_baselines;
