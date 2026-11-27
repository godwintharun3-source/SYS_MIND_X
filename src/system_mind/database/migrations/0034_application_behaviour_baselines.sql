-- Migration: 0034_application_behaviour_baselines
-- Description: Relational schema for application empirical behaviour baselines and observation records
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_behaviour_baselines (
    baseline_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (lifecycle_state IN (
        'LEARNING',
        'ESTABLISHED',
        'FROZEN',
        'DRIFTING',
        'RETIRED'
    )),
    sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count >= 1),
    observation_window_seconds REAL NOT NULL DEFAULT 0.0 CHECK (observation_window_seconds >= 0.0),
    confidence_score REAL NOT NULL DEFAULT 0.0 CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    typical_process_roles TEXT NOT NULL DEFAULT '[]',
    max_process_depth INTEGER NOT NULL DEFAULT 1 CHECK (max_process_depth >= 1),
    expected_child_binaries TEXT NOT NULL DEFAULT '[]',
    spawns_interactive_shells INTEGER NOT NULL DEFAULT 0 CHECK (spawns_interactive_shells IN (0, 1)),
    spawns_interpreters INTEGER NOT NULL DEFAULT 0 CHECK (spawns_interpreters IN (0, 1)),
    network_scope TEXT NOT NULL CHECK (network_scope IN (
        'NETWORK_ISOLATED',
        'LOOPBACK_ONLY',
        'OUTBOUND_CLIENT',
        'LISTEN_INBOUND',
        'HYBRID'
    )),
    standard_ports TEXT NOT NULL DEFAULT '[]',
    allowed_write_locations TEXT NOT NULL DEFAULT '[]',
    expected_temporary_dirs TEXT NOT NULL DEFAULT '[]',
    monitors_filesystem INTEGER NOT NULL DEFAULT 0 CHECK (monitors_filesystem IN (0, 1)),
    lifecycle_type TEXT NOT NULL CHECK (lifecycle_type IN (
        'INTERACTIVE_GUI',
        'DAEMON_BACKGROUND',
        'EPHEMERAL_CLI',
        'SCHEDULED_TASK',
        'HELPER_UTILITY'
    )),
    typical_session_duration_sec REAL NOT NULL DEFAULT 0.0 CHECK (typical_session_duration_sec >= 0.0),
    clean_exit_rate REAL NOT NULL DEFAULT 1.0 CHECK (clean_exit_rate >= 0.0 AND clean_exit_rate <= 1.0),
    active_entitlements TEXT NOT NULL DEFAULT '[]',
    active_tcc_services TEXT NOT NULL DEFAULT '[]',
    behavior_fingerprint TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_behaviour_baseline UNIQUE (profile_urn)
);

CREATE TABLE IF NOT EXISTS application_behaviour_observations (
    observation_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    observation_type TEXT NOT NULL CHECK (observation_type IN (
        'PROCESS_SPAWN',
        'NETWORK_SOCKET',
        'FILESYSTEM_ACCESS',
        'LIFECYCLE_EVENT',
        'ENTITLEMENT_EXERCISED'
    )),
    observed_value TEXT NOT NULL,
    process_role TEXT,
    target_path TEXT,
    network_endpoint TEXT,
    timestamp TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_behav_baseline_profile 
ON application_behaviour_baselines (profile_urn);

CREATE INDEX IF NOT EXISTS idx_behav_baseline_state 
ON application_behaviour_baselines (lifecycle_state);

CREATE INDEX IF NOT EXISTS idx_behav_baseline_network 
ON application_behaviour_baselines (network_scope);

CREATE INDEX IF NOT EXISTS idx_behav_obs_profile 
ON application_behaviour_observations (profile_urn);

CREATE INDEX IF NOT EXISTS idx_behav_obs_type 
ON application_behaviour_observations (observation_type);

CREATE VIEW IF NOT EXISTS v_application_behaviour_summary AS
SELECT
    b.baseline_id,
    b.device_id,
    b.profile_urn,
    b.app_id,
    p.display_name,
    p.ownership,
    p.app_category,
    b.lifecycle_state,
    b.sample_count,
    b.observation_window_seconds,
    b.confidence_score,
    b.network_scope,
    b.lifecycle_type,
    b.max_process_depth,
    b.spawns_interactive_shells,
    b.spawns_interpreters,
    b.typical_session_duration_sec,
    b.clean_exit_rate,
    b.behavior_fingerprint,
    b.is_user_managed_protected,
    b.created_at,
    b.updated_at,
    (SELECT COUNT(*) FROM application_behaviour_observations o WHERE o.profile_urn = b.profile_urn) AS total_observations_count,
    0 AS scan_proves_safe
FROM application_behaviour_baselines b
LEFT JOIN application_profiles p ON b.profile_urn = p.profile_urn;

-- DOWN
DROP VIEW IF EXISTS v_application_behaviour_summary;
DROP INDEX IF EXISTS idx_behav_obs_type;
DROP INDEX IF EXISTS idx_behav_obs_profile;
DROP INDEX IF EXISTS idx_behav_baseline_network;
DROP INDEX IF EXISTS idx_behav_baseline_state;
DROP INDEX IF EXISTS idx_behav_baseline_profile;
DROP TABLE IF EXISTS application_behaviour_observations;
DROP TABLE IF EXISTS application_behaviour_baselines;
