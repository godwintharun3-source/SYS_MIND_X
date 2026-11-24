-- Migration: 0026_application_version_history
-- Description: Dedicated relational schema for tracking application version transitions, upgrades, downgrades, and update ownership attribution
-- Invariant: SC-03 (scan_proves_safe must always be 0)

-- UP
CREATE TABLE IF NOT EXISTS application_version_history (
    version_history_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    previous_version TEXT NOT NULL,
    new_version TEXT NOT NULL,
    previous_build_version TEXT NOT NULL DEFAULT '',
    new_build_version TEXT NOT NULL DEFAULT '',
    transition_type TEXT NOT NULL CHECK (transition_type IN (
        'INITIAL_DISCOVERY',
        'UPGRADE',
        'DOWNGRADE',
        'BUILD_UPDATE',
        'REINSTALL_SAME_VERSION'
    )),
    update_ownership_tier TEXT NOT NULL CHECK (update_ownership_tier IN (
        'SYSTEM_MANAGED',
        'VENDOR_MANAGED',
        'USER_MANAGED'
    )),
    update_manager TEXT NOT NULL DEFAULT 'UNKNOWN',
    is_autonomous_update_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_update_allowed IN (0, 1)),
    detected_at TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_ver_hist_profile 
ON application_version_history (profile_urn, detected_at DESC);

CREATE INDEX IF NOT EXISTS idx_app_ver_hist_transition 
ON application_version_history (transition_type, update_ownership_tier);

CREATE INDEX IF NOT EXISTS idx_app_ver_hist_app_id 
ON application_version_history (app_id, detected_at DESC);

-- DOWN
DROP INDEX IF EXISTS idx_app_ver_hist_app_id;
DROP INDEX IF EXISTS idx_app_ver_hist_transition;
DROP INDEX IF EXISTS idx_app_ver_hist_profile;
DROP TABLE IF EXISTS application_version_history;
