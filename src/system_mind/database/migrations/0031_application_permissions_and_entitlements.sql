-- Migration: 0031_application_permissions_and_entitlements
-- Description: Relational schema for application declared entitlements, privacy usage descriptions, and accessible runtime permissions
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_permissions_and_entitlements (
    entry_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    permission_type TEXT NOT NULL CHECK (permission_type IN (
        'ENTITLEMENT',
        'PRIVACY_USAGE_DESCRIPTION',
        'TCC_AUTHORIZATION'
    )),
    identifier TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'SANDBOX',
        'HARDENED_RUNTIME',
        'NETWORK',
        'PRIVACY_CAMERA',
        'PRIVACY_MICROPHONE',
        'PRIVACY_LOCATION',
        'PRIVACY_FILES',
        'PRIVACY_MEDIA',
        'AUTOMATION_CONTROL',
        'INPUT_MONITORING',
        'SYSTEM_ADMINISTRATION',
        'OTHER'
    )),
    display_name TEXT NOT NULL,
    declared_description TEXT NOT NULL DEFAULT '',
    authorization_status TEXT NOT NULL CHECK (authorization_status IN (
        'DECLARED',
        'GRANTED',
        'DENIED',
        'NOT_DETERMINED',
        'RESTRICTED',
        'UNKNOWN'
    )),
    risk_weight REAL NOT NULL DEFAULT 1.0 CHECK (risk_weight >= 0.0 AND risk_weight <= 10.0),
    is_hardened_runtime_exception INTEGER NOT NULL DEFAULT 0 CHECK (is_hardened_runtime_exception IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed IN (0, 1)),
    observed_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_perm_entry UNIQUE (profile_urn, permission_type, identifier)
);

CREATE INDEX IF NOT EXISTS idx_app_perms_profile 
ON application_permissions_and_entitlements (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_perms_cat 
ON application_permissions_and_entitlements (category);

CREATE INDEX IF NOT EXISTS idx_app_perms_type 
ON application_permissions_and_entitlements (permission_type);

CREATE INDEX IF NOT EXISTS idx_app_perms_auth_status 
ON application_permissions_and_entitlements (authorization_status);

CREATE VIEW IF NOT EXISTS v_application_permission_summary AS
SELECT
    p.profile_urn,
    p.app_id,
    p.display_name,
    p.ownership,
    p.app_category,
    COUNT(pe.entry_id) AS total_entries_count,
    SUM(CASE WHEN pe.permission_type = 'ENTITLEMENT' THEN 1 ELSE 0 END) AS entitlements_count,
    SUM(CASE WHEN pe.permission_type = 'PRIVACY_USAGE_DESCRIPTION' THEN 1 ELSE 0 END) AS privacy_descriptions_count,
    SUM(CASE WHEN pe.permission_type = 'TCC_AUTHORIZATION' THEN 1 ELSE 0 END) AS tcc_authorizations_count,
    MAX(CASE WHEN pe.identifier = 'com.apple.security.app-sandbox' THEN 1 ELSE 0 END) AS is_sandboxed,
    SUM(CASE WHEN pe.is_hardened_runtime_exception = 1 THEN 1 ELSE 0 END) AS hardened_runtime_exceptions_count,
    SUM(CASE WHEN pe.risk_weight >= 7.0 THEN 1 ELSE 0 END) AS high_risk_entries_count,
    ROUND(MIN(100.0, TOTAL(pe.risk_weight) * 3.5), 1) AS composite_permission_risk_score,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN application_permissions_and_entitlements pe ON p.profile_urn = pe.profile_urn
GROUP BY p.profile_urn, p.app_id, p.display_name, p.ownership, p.app_category;

-- DOWN
DROP VIEW IF EXISTS v_application_permission_summary;
DROP INDEX IF EXISTS idx_app_perms_auth_status;
DROP INDEX IF EXISTS idx_app_perms_type;
DROP INDEX IF EXISTS idx_app_perms_cat;
DROP INDEX IF EXISTS idx_app_perms_profile;
DROP TABLE IF EXISTS application_permissions_and_entitlements;
