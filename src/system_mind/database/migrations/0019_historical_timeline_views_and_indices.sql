-- Migration: 0019_historical_timeline_views_and_indices
-- Description: Consolidated relational view and compound indexes for querying the unified historical timeline across system, process, application, and file lifecycles
-- Date: 2026-11-20

-- UP
CREATE VIEW IF NOT EXISTS v_historical_timeline AS

-- 1. System Events
SELECT 
    'sys-' || e.event_id AS timeline_id,
    'system_events' AS source_table,
    e.device_id,
    e.entity_urn,
    'SYSTEM' AS category,
    e.event_type,
    e.timestamp_iso,
    e.timestamp_epoch_ms,
    e.component_ownership,
    'System event ' || e.event_type || ' recorded for ' || e.entity_urn AS summary,
    e.event_id AS primary_identifier,
    e.correlation_id AS related_urn,
    0.95 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    e.payload_json AS details_json,
    e.scan_proves_safe
FROM system_events e

UNION ALL

-- 2. Process Lifecycle Events
SELECT 
    'proc-' || p.event_id AS timeline_id,
    'process_lifecycle_events' AS source_table,
    p.device_id,
    p.entity_urn,
    'PROCESS' AS category,
    p.event_type,
    p.observed_at_iso AS timestamp_iso,
    p.observed_at_epoch_ms AS timestamp_epoch_ms,
    p.ownership AS component_ownership,
    'Process ' || p.process_name || ' (PID ' || p.pid || ') ' || p.event_type AS summary,
    CAST(p.pid AS TEXT) AS primary_identifier,
    COALESCE(p.app_entity_urn, p.parent_entity_urn) AS related_urn,
    0.98 AS confidence_score,
    'KERNEL_AUTHORITATIVE' AS confidence_tier,
    json_object(
        'pid', p.pid,
        'ppid', p.ppid,
        'process_name', p.process_name,
        'binary_path', p.binary_path,
        'command_line', p.command_line,
        'user_name', p.user_name,
        'uid', p.uid,
        'start_epoch_ms', p.start_epoch_ms,
        'exit_epoch_ms', p.exit_epoch_ms,
        'exit_code', p.exit_code,
        'exit_status', p.exit_status,
        'runtime_ms', p.runtime_ms,
        'app_entity_urn', p.app_entity_urn,
        'parent_entity_urn', p.parent_entity_urn
    ) AS details_json,
    p.scan_proves_safe
FROM process_lifecycle_events p

UNION ALL

-- 3. Application Lifecycle Events
SELECT 
    'app-' || a.event_id AS timeline_id,
    'application_lifecycle_events' AS source_table,
    a.device_id,
    a.entity_urn,
    'APPLICATION' AS category,
    a.event_type,
    a.observed_at_iso AS timestamp_iso,
    a.observed_at_epoch_ms AS timestamp_epoch_ms,
    a.ownership AS component_ownership,
    'Application ' || a.app_name || ' (' || a.version || ') ' || a.event_type AS summary,
    a.bundle_id AS primary_identifier,
    a.entity_urn AS related_urn,
    0.95 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    json_object(
        'bundle_id', a.bundle_id,
        'app_name', a.app_name,
        'bundle_path', a.bundle_path,
        'version', a.version,
        'previous_version', a.previous_version,
        'previous_path', a.previous_path,
        'detection_source', a.detection_source
    ) AS details_json,
    a.scan_proves_safe
FROM application_lifecycle_events a

UNION ALL

-- 4. Filesystem Lifecycle Events
SELECT 
    'file-' || f.event_id AS timeline_id,
    'file_lifecycle_events' AS source_table,
    f.device_id,
    f.entity_urn,
    'FILESYSTEM' AS category,
    f.event_type,
    f.observed_at_iso AS timestamp_iso,
    f.observed_at_epoch_ms AS timestamp_epoch_ms,
    f.ownership AS component_ownership,
    'File ' || f.file_name || ' ' || f.event_type || ' (' || f.canonical_path || ')' AS summary,
    f.canonical_path AS primary_identifier,
    COALESCE(f.originating_proc_urn, '') AS related_urn,
    0.92 AS confidence_score,
    'SUBSYSTEM_VERIFIED' AS confidence_tier,
    json_object(
        'canonical_path', f.canonical_path,
        'file_name', f.file_name,
        'file_size_bytes', f.file_size_bytes,
        'sha256_hash', f.sha256_hash,
        'mime_type', f.mime_type,
        'file_category', f.file_category,
        'trust_state', f.trust_state,
        'originating_pid', f.originating_pid,
        'originating_proc_urn', f.originating_proc_urn,
        'is_directory', f.is_directory,
        'is_symlink', f.is_symlink,
        'is_quarantined', f.is_quarantined,
        'monitored_root', f.monitored_root
    ) AS details_json,
    f.scan_proves_safe
FROM file_lifecycle_events f;

-- Compound performance indexes for multi-criteria timeline queries
CREATE INDEX IF NOT EXISTS idx_sys_events_device_epoch 
ON system_events (device_id, timestamp_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_device_epoch 
ON process_lifecycle_events (device_id, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_app_epoch 
ON process_lifecycle_events (app_entity_urn, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_app_lifecycle_device_epoch 
ON application_lifecycle_events (device_id, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_device_epoch 
ON file_lifecycle_events (device_id, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_proc_epoch 
ON file_lifecycle_events (originating_proc_urn, observed_at_epoch_ms DESC);

-- DOWN
DROP INDEX IF EXISTS idx_file_lifecycle_proc_epoch;
DROP INDEX IF EXISTS idx_file_lifecycle_device_epoch;
DROP INDEX IF EXISTS idx_app_lifecycle_device_epoch;
DROP INDEX IF EXISTS idx_proc_lifecycle_app_epoch;
DROP INDEX IF EXISTS idx_proc_lifecycle_device_epoch;
DROP INDEX IF EXISTS idx_sys_events_device_epoch;
DROP VIEW IF EXISTS v_historical_timeline;
