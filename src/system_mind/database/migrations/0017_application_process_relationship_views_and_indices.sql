-- Migration: 0017_application_process_relationship_views_and_indices
-- Description: Optimized relational views and compound indexes for querying application-to-process bindings, hierarchies, and historical reconstruction
-- Date: 2026-11-19

-- UP
CREATE VIEW IF NOT EXISTS v_active_application_processes AS
SELECT 
    p.event_id AS process_event_id,
    p.device_id,
    p.entity_urn AS process_urn,
    p.pid,
    p.ppid,
    p.process_name,
    p.binary_path,
    p.command_line,
    p.user_name,
    p.uid,
    p.start_epoch_ms,
    p.exit_epoch_ms,
    p.ownership AS process_ownership,
    p.detection_source,
    p.app_entity_urn,
    COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
    COALESCE(a.app_name, p.process_name) AS app_name,
    COALESCE(a.version, 'UNKNOWN') AS app_version,
    COALESCE(a.install_path, '') AS app_install_path,
    COALESCE(a.ownership, p.ownership) AS app_ownership,
    COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
    COALESCE(v.staleness_score, 0.0) AS staleness_score,
    COALESCE(q.final_confidence_score, 0.90) AS confidence_score,
    COALESCE(q.confidence_tier, 'SUBSYSTEM_VERIFIED') AS confidence_tier,
    p.scan_proves_safe
FROM process_lifecycle_events p
LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
LEFT JOIN entity_temporal_validity v ON p.entity_urn = v.entity_urn
LEFT JOIN observation_quality_scores q ON p.entity_urn = q.entity_urn
WHERE p.exit_epoch_ms IS NULL;

CREATE VIEW IF NOT EXISTS v_all_application_process_bindings AS
SELECT 
    p.event_id AS process_event_id,
    p.device_id,
    p.entity_urn AS process_urn,
    p.pid,
    p.ppid,
    p.process_name,
    p.binary_path,
    p.command_line,
    p.user_name,
    p.uid,
    p.start_epoch_ms,
    p.exit_epoch_ms,
    COALESCE(p.runtime_ms, 0) AS runtime_ms,
    p.exit_status,
    p.ownership AS process_ownership,
    p.detection_source,
    p.app_entity_urn,
    COALESCE(a.bundle_id, 'UNASSOCIATED') AS bundle_id,
    COALESCE(a.app_name, p.process_name) AS app_name,
    COALESCE(a.version, 'UNKNOWN') AS app_version,
    COALESCE(a.install_path, '') AS app_install_path,
    COALESCE(a.ownership, p.ownership) AS app_ownership,
    CASE WHEN p.exit_epoch_ms IS NULL THEN 1 ELSE 0 END AS is_active,
    p.scan_proves_safe
FROM process_lifecycle_events p
LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn;

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_app_active 
ON process_lifecycle_events (app_entity_urn, exit_epoch_ms);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_device_app_start 
ON process_lifecycle_events (device_id, app_entity_urn, start_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_pid_active 
ON process_lifecycle_events (pid, exit_epoch_ms);

-- DOWN
DROP INDEX IF EXISTS idx_proc_lifecycle_pid_active;
DROP INDEX IF EXISTS idx_proc_lifecycle_device_app_start;
DROP INDEX IF EXISTS idx_proc_lifecycle_app_active;
DROP VIEW IF EXISTS v_all_application_process_bindings;
DROP VIEW IF EXISTS v_active_application_processes;
