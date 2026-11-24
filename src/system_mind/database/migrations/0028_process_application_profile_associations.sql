-- Migration: 0028_process_application_profile_associations
-- Description: Relational schema for associating active running processes with application profiles, classifying process roles, and enforcing component ownership isolation
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS process_profile_associations (
    association_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    pid INTEGER NOT NULL,
    ppid INTEGER NOT NULL,
    process_urn TEXT NOT NULL,
    process_name TEXT NOT NULL,
    executable_path TEXT NOT NULL,
    command_line_sanitized TEXT NOT NULL DEFAULT '',
    profile_urn TEXT,
    app_id TEXT,
    process_role TEXT NOT NULL CHECK (process_role IN (
        'MAIN_EXECUTABLE',
        'HELPER_PROCESS',
        'CHILD_WORKER',
        'BACKGROUND_DAEMON',
        'UNASSOCIATED'
    )),
    match_strategy TEXT NOT NULL CHECK (match_strategy IN (
        'EXACT_EXECUTABLE_PATH',
        'BUNDLE_CONTAINMENT',
        'SIGNING_ID_MATCH',
        'CANONICAL_SYMLINK_MATCH',
        'ANCESTRY_HEURISTIC',
        'UNASSOCIATED'
    )),
    confidence_score REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    ownership TEXT NOT NULL CHECK (ownership IN ('SYSTEM_MANAGED', 'VENDOR_MANAGED', 'USER_MANAGED', 'UNKNOWN')),
    is_user_managed_protected INTEGER NOT NULL CHECK (is_user_managed_protected IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    memory_rss_bytes INTEGER NOT NULL DEFAULT 0,
    cpu_percent REAL NOT NULL DEFAULT 0.0,
    associated_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_profile 
ON process_profile_associations (profile_urn, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_app_id 
ON process_profile_associations (app_id, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_pid 
ON process_profile_associations (device_id, pid, is_active);

CREATE INDEX IF NOT EXISTS idx_proc_assoc_role 
ON process_profile_associations (process_role, ownership);

CREATE VIEW IF NOT EXISTS v_application_active_processes AS
SELECT
    profile_urn,
    app_id,
    ownership,
    is_user_managed_protected,
    COUNT(*) AS total_process_count,
    SUM(CASE WHEN process_role = 'MAIN_EXECUTABLE' THEN 1 ELSE 0 END) AS main_process_count,
    SUM(CASE WHEN process_role = 'HELPER_PROCESS' THEN 1 ELSE 0 END) AS helper_process_count,
    SUM(CASE WHEN process_role = 'CHILD_WORKER' THEN 1 ELSE 0 END) AS worker_process_count,
    SUM(memory_rss_bytes) AS total_memory_rss_bytes,
    SUM(cpu_percent) AS total_cpu_percent,
    MIN(CASE WHEN process_role = 'MAIN_EXECUTABLE' THEN pid ELSE NULL END) AS main_pid,
    MAX(associated_at) AS last_associated_at,
    0 AS scan_proves_safe
FROM process_profile_associations
WHERE is_active = 1 AND profile_urn IS NOT NULL
GROUP BY profile_urn, app_id, ownership, is_user_managed_protected;

-- DOWN
DROP VIEW IF EXISTS v_application_active_processes;
DROP INDEX IF EXISTS idx_proc_assoc_role;
DROP INDEX IF EXISTS idx_proc_assoc_pid;
DROP INDEX IF EXISTS idx_proc_assoc_app_id;
DROP INDEX IF EXISTS idx_proc_assoc_profile;
DROP TABLE IF EXISTS process_profile_associations;
