-- Migration: 0018_file_application_relationship_views_and_indices
-- Description: Optimized relational views and compound indexes for querying file-to-application relationships, runtime mutations, and historical reconstruction
-- Date: 2026-11-19

-- UP
CREATE VIEW IF NOT EXISTS v_file_application_mutations AS
SELECT 
    f.event_id AS file_event_id,
    f.device_id,
    f.entity_urn AS file_urn,
    f.canonical_path,
    f.file_name,
    f.event_type AS file_event_type,
    f.file_size_bytes,
    f.sha256_hash,
    f.mime_type,
    f.file_category,
    f.trust_state,
    f.ownership AS file_ownership,
    f.is_quarantined,
    f.originating_pid,
    f.originating_proc_urn,
    COALESCE(p.process_name, 'UNKNOWN') AS originating_process_name,
    p.app_entity_urn,
    COALESCE(a.bundle_id, 'UNASSOCIATED') AS app_bundle_id,
    COALESCE(a.app_name, p.process_name, 'UNASSOCIATED') AS app_name,
    COALESCE(a.version, 'UNKNOWN') AS app_version,
    COALESCE(a.ownership, f.ownership) AS app_ownership,
    f.observed_at_epoch_ms,
    f.created_epoch_ms,
    f.deleted_epoch_ms,
    CASE WHEN f.deleted_epoch_ms IS NULL THEN 1 ELSE 0 END AS is_active_file,
    COALESCE(v.freshness_state, 'FRESH') AS freshness_state,
    COALESCE(v.staleness_score, 0.0) AS staleness_score,
    COALESCE(q.final_confidence_score, 0.90) AS confidence_score,
    COALESCE(q.confidence_tier, 'SUBSYSTEM_VERIFIED') AS confidence_tier,
    f.scan_proves_safe
FROM file_lifecycle_events f
LEFT JOIN process_lifecycle_events p ON (
    f.originating_proc_urn = p.entity_urn 
    OR (f.originating_proc_urn IS NULL AND f.originating_pid = p.pid AND f.device_id = p.device_id AND p.exit_epoch_ms IS NULL)
)
LEFT JOIN application_entities a ON p.app_entity_urn = a.entity_urn
LEFT JOIN entity_temporal_validity v ON f.entity_urn = v.entity_urn
LEFT JOIN observation_quality_scores q ON f.entity_urn = q.entity_urn;

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_proc_urn 
ON file_lifecycle_events (originating_proc_urn);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_pid_epoch 
ON file_lifecycle_events (originating_pid, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_path_prefix 
ON file_lifecycle_events (canonical_path);

-- DOWN
DROP INDEX IF EXISTS idx_file_lifecycle_path_prefix;
DROP INDEX IF EXISTS idx_file_lifecycle_pid_epoch;
DROP INDEX IF EXISTS idx_file_lifecycle_proc_urn;
DROP VIEW IF EXISTS v_file_application_mutations;
