-- Migration: 0016_hardware_os_state_views_and_indices
-- Description: Dedicated relational views and compound indexes for hardware and OS state queries

-- UP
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

CREATE INDEX IF NOT EXISTS idx_obs_records_device_type_epoch 
ON system_observation_records (device_id, observation_type, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_obs_records_entity_epoch 
ON system_observation_records (entity_urn, observed_at_epoch_ms DESC);

-- DOWN
DROP INDEX IF EXISTS idx_obs_records_entity_epoch;
DROP INDEX IF EXISTS idx_obs_records_device_type_epoch;
DROP VIEW IF EXISTS v_current_os_kernel_entities;
DROP VIEW IF EXISTS v_current_hardware_entities;
