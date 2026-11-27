-- Migration: 0037_application_usage_privacy_controls
-- Description: Relational schema for per-application & global usage metadata privacy policies,
--              redaction/purge audit events, and privacy posture projection view.
-- Invariants:
--   - SC-02: Ownership protection preserved across opt-out and purge actions
--   - SC-03: CHECK (scan_proves_safe = 0) enforced at table and view level
--   - SC-04: Privacy controls restrict usage metadata without enabling surveillance

-- UP
CREATE TABLE IF NOT EXISTS usage_privacy_policies (
    policy_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL DEFAULT 'default',
    scope TEXT NOT NULL CHECK (scope IN ('GLOBAL', 'APP')),
    profile_urn TEXT,
    app_id TEXT NOT NULL,
    privacy_mode TEXT NOT NULL CHECK (privacy_mode IN (
        'OFF_EXCLUDED',
        'AGGREGATE_ONLY',
        'STRICT_MINIMAL',
        'BALANCED_PSEUDONYMIZED'
    )),
    collect_process_telemetry INTEGER NOT NULL DEFAULT 1 CHECK (collect_process_telemetry IN (0, 1)),
    collect_command_line_args INTEGER NOT NULL DEFAULT 0 CHECK (collect_command_line_args IN (0, 1)),
    collect_resource_baselines INTEGER NOT NULL DEFAULT 1 CHECK (collect_resource_baselines IN (0, 1)),
    collect_behaviour_observations INTEGER NOT NULL DEFAULT 1 CHECK (collect_behaviour_observations IN (0, 1)),
    collect_network_metadata INTEGER NOT NULL DEFAULT 1 CHECK (collect_network_metadata IN (0, 1)),
    retain_raw_paths INTEGER NOT NULL DEFAULT 0 CHECK (retain_raw_paths IN (0, 1)),
    strip_window_titles INTEGER NOT NULL DEFAULT 1 CHECK (strip_window_titles IN (0, 1)),
    pseudonymize_usernames INTEGER NOT NULL DEFAULT 1 CHECK (pseudonymize_usernames IN (0, 1)),
    retention_days INTEGER NOT NULL DEFAULT 30 CHECK (retention_days >= 0 AND retention_days <= 3650),
    consent_granted INTEGER NOT NULL DEFAULT 1 CHECK (consent_granted IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    updated_by TEXT NOT NULL DEFAULT 'operator:local',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_usage_privacy_scope_app UNIQUE (device_id, scope, app_id)
);

CREATE TABLE IF NOT EXISTS usage_privacy_redaction_events (
    event_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL DEFAULT 'default',
    app_id TEXT NOT NULL,
    profile_urn TEXT,
    action_type TEXT NOT NULL CHECK (action_type IN (
        'POLICY_UPDATED',
        'TELEMETRY_FILTERED',
        'USAGE_METADATA_PURGED',
        'COLLECTION_BLOCKED',
        'RETENTION_PRUNED'
    )),
    privacy_mode TEXT NOT NULL CHECK (privacy_mode IN (
        'OFF_EXCLUDED',
        'AGGREGATE_ONLY',
        'STRICT_MINIMAL',
        'BALANCED_PSEUDONYMIZED'
    )),
    sanitized_usernames_count INTEGER NOT NULL DEFAULT 0 CHECK (sanitized_usernames_count >= 0),
    sanitized_paths_count INTEGER NOT NULL DEFAULT 0 CHECK (sanitized_paths_count >= 0),
    sanitized_metadata_count INTEGER NOT NULL DEFAULT 0 CHECK (sanitized_metadata_count >= 0),
    redacted_secrets_count INTEGER NOT NULL DEFAULT 0 CHECK (redacted_secrets_count >= 0),
    purged_records_count INTEGER NOT NULL DEFAULT 0 CHECK (purged_records_count >= 0),
    details_json TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL DEFAULT 'system',
    idempotency_key TEXT,
    recorded_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_usage_privacy_policies_device_app
ON usage_privacy_policies (device_id, scope, app_id);

CREATE INDEX IF NOT EXISTS idx_usage_privacy_events_device_app
ON usage_privacy_redaction_events (device_id, app_id, recorded_at);

CREATE INDEX IF NOT EXISTS idx_usage_privacy_events_idempotency
ON usage_privacy_redaction_events (idempotency_key);

CREATE VIEW IF NOT EXISTS v_application_privacy_posture AS
SELECT
    p.profile_urn,
    p.device_id,
    p.app_id,
    p.display_name,
    p.ownership,
    CASE WHEN p.ownership IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE 0 END AS is_user_managed_protected,
    p.is_excluded_from_autonomous_updates,
    COALESCE(ap.privacy_mode, gp.privacy_mode, 'BALANCED_PSEUDONYMIZED') AS effective_privacy_mode,
    CASE WHEN COALESCE(ap.privacy_mode, gp.privacy_mode, 'BALANCED_PSEUDONYMIZED') = 'OFF_EXCLUDED' THEN 1 ELSE 0 END AS is_collection_paused,
    COALESCE(ap.collect_process_telemetry, gp.collect_process_telemetry, 1) AS collect_process_telemetry,
    COALESCE(ap.collect_command_line_args, gp.collect_command_line_args, 0) AS collect_command_line_args,
    COALESCE(ap.collect_resource_baselines, gp.collect_resource_baselines, 1) AS collect_resource_baselines,
    COALESCE(ap.collect_behaviour_observations, gp.collect_behaviour_observations, 1) AS collect_behaviour_observations,
    COALESCE(ap.collect_network_metadata, gp.collect_network_metadata, 1) AS collect_network_metadata,
    COALESCE(ap.strip_window_titles, gp.strip_window_titles, 1) AS strip_window_titles,
    COALESCE(ap.pseudonymize_usernames, gp.pseudonymize_usernames, 1) AS pseudonymize_usernames,
    COALESCE(ap.retention_days, gp.retention_days, 30) AS effective_retention_days,
    CASE WHEN ap.policy_id IS NOT NULL THEN 1 ELSE 0 END AS has_custom_override,
    COALESCE(ap.updated_at, gp.updated_at, p.observed_at) AS policy_updated_at,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN usage_privacy_policies ap
    ON ap.scope = 'APP' AND ap.device_id = p.device_id AND ap.app_id = p.app_id
LEFT JOIN usage_privacy_policies gp
    ON gp.scope = 'GLOBAL' AND gp.device_id = p.device_id AND gp.app_id = '__GLOBAL__';

-- DOWN
DROP VIEW IF EXISTS v_application_privacy_posture;
DROP INDEX IF EXISTS idx_usage_privacy_events_idempotency;
DROP INDEX IF EXISTS idx_usage_privacy_events_device_app;
DROP INDEX IF EXISTS idx_usage_privacy_policies_device_app;
DROP TABLE IF EXISTS usage_privacy_redaction_events;
DROP TABLE IF EXISTS usage_privacy_policies;
