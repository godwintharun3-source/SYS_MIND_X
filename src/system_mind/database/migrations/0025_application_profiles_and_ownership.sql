-- Migration: 0025_application_profiles_and_ownership
-- Description: Dedicated relational schema for comprehensive application profiles, ownership categorization, and ownership transition audit history
-- Invariant: SC-03 (scan_proves_safe must always be 0)

-- UP
CREATE TABLE IF NOT EXISTS application_profiles (
    profile_urn TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    app_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    bundle_id TEXT,
    version TEXT NOT NULL DEFAULT '',
    build_version TEXT NOT NULL DEFAULT '',
    architecture TEXT NOT NULL DEFAULT 'unknown',
    ownership TEXT NOT NULL CHECK (ownership IN ('SYSTEM_MANAGED', 'VENDOR_MANAGED', 'USER_MANAGED')),
    app_category TEXT NOT NULL CHECK (app_category IN (
        'SYSTEM_CORE',
        'SYSTEM_BUNDLED',
        'VENDOR_MANAGED',
        'USER_DESKTOP_GUI',
        'USER_CLI_PACKAGE',
        'DEVELOPER_RUNTIME',
        'PROJECT_WORKSPACE',
        'BACKGROUND_DAEMON_AGENT'
    )),
    install_scope TEXT NOT NULL CHECK (install_scope IN ('SYSTEM_WIDE', 'USER_LOCAL', 'PROJECT_LOCAL')),
    install_path TEXT NOT NULL,
    executable_path TEXT NOT NULL,
    publisher_name TEXT NOT NULL DEFAULT '',
    team_id TEXT NOT NULL DEFAULT '',
    signing_authority TEXT NOT NULL DEFAULT 'UNKNOWN',
    signature_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    package_source TEXT NOT NULL DEFAULT 'UNKNOWN',
    sandbox_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    is_excluded_from_autonomous_updates INTEGER NOT NULL DEFAULT 1,
    declared_entitlements_json TEXT NOT NULL DEFAULT '[]',
    framework_dependencies_json TEXT NOT NULL DEFAULT '[]',
    network_capability TEXT NOT NULL DEFAULT 'UNKNOWN',
    background_modes_json TEXT NOT NULL DEFAULT '[]',
    privacy_risk_score REAL NOT NULL DEFAULT 0.0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    observed_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS application_ownership_history (
    history_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    previous_ownership TEXT NOT NULL,
    new_ownership TEXT NOT NULL,
    transition_reason TEXT NOT NULL,
    actor TEXT NOT NULL,
    transitioned_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_profiles_device_app 
ON application_profiles (device_id, app_id);

CREATE INDEX IF NOT EXISTS idx_app_profiles_bundle_id 
ON application_profiles (bundle_id);

CREATE INDEX IF NOT EXISTS idx_app_profiles_ownership_cat 
ON application_profiles (ownership, app_category);

CREATE INDEX IF NOT EXISTS idx_app_profiles_signature 
ON application_profiles (signature_status);

CREATE INDEX IF NOT EXISTS idx_app_profiles_observed 
ON application_profiles (observed_at DESC);

CREATE INDEX IF NOT EXISTS idx_app_ownership_hist_profile 
ON application_ownership_history (profile_urn, transitioned_at DESC);

-- DOWN
DROP INDEX IF EXISTS idx_app_ownership_hist_profile;
DROP INDEX IF EXISTS idx_app_profiles_observed;
DROP INDEX IF EXISTS idx_app_profiles_signature;
DROP INDEX IF EXISTS idx_app_profiles_ownership_cat;
DROP INDEX IF EXISTS idx_app_profiles_bundle_id;
DROP INDEX IF EXISTS idx_app_profiles_device_app;
DROP TABLE IF EXISTS application_ownership_history;
DROP TABLE IF EXISTS application_profiles;
