-- Migration: 0029_application_dependency_mappings
-- Description: Relational schema for mapping applications to declared and observed dependencies, dynamic libraries, and frameworks
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_dependency_mappings (
    mapping_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    dependency_name TEXT NOT NULL,
    dependency_path TEXT NOT NULL,
    resolved_path TEXT,
    dependency_category TEXT NOT NULL CHECK (dependency_category IN (
        'SYSTEM_FRAMEWORK',
        'BUNDLED_FRAMEWORK',
        'USER_SHARED_LIBRARY',
        'PACKAGE_DEPENDENCY',
        'DYNAMIC_PLUGIN',
        'UNKNOWN'
    )),
    detection_nature TEXT NOT NULL CHECK (detection_nature IN (
        'DECLARED',
        'OBSERVED',
        'BOTH'
    )),
    linkage_type TEXT NOT NULL CHECK (linkage_type IN (
        'DYNAMIC_LINK',
        'WEAK_LINK',
        'REEXPORT',
        'RUNTIME_LOAD'
    )),
    is_system_provided INTEGER NOT NULL CHECK (is_system_provided IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL CHECK (is_user_managed_protected IN (0, 1)),
    path_exists INTEGER NOT NULL CHECK (path_exists IN (0, 1)),
    version_compatibility TEXT,
    mapped_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_deps_profile 
ON application_dependency_mappings (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_deps_app_id 
ON application_dependency_mappings (app_id);

CREATE INDEX IF NOT EXISTS idx_app_deps_category 
ON application_dependency_mappings (dependency_category);

CREATE INDEX IF NOT EXISTS idx_app_deps_path 
ON application_dependency_mappings (dependency_path);

CREATE VIEW IF NOT EXISTS v_application_dependency_summary AS
SELECT
    profile_urn,
    app_id,
    COUNT(*) AS total_dependency_count,
    SUM(CASE WHEN dependency_category = 'SYSTEM_FRAMEWORK' THEN 1 ELSE 0 END) AS system_framework_count,
    SUM(CASE WHEN dependency_category = 'BUNDLED_FRAMEWORK' THEN 1 ELSE 0 END) AS bundled_framework_count,
    SUM(CASE WHEN dependency_category = 'USER_SHARED_LIBRARY' THEN 1 ELSE 0 END) AS user_shared_library_count,
    SUM(CASE WHEN dependency_category = 'PACKAGE_DEPENDENCY' THEN 1 ELSE 0 END) AS package_dependency_count,
    SUM(CASE WHEN detection_nature IN ('DECLARED', 'BOTH') THEN 1 ELSE 0 END) AS declared_count,
    SUM(CASE WHEN detection_nature IN ('OBSERVED', 'BOTH') THEN 1 ELSE 0 END) AS observed_count,
    SUM(CASE WHEN path_exists = 0 THEN 1 ELSE 0 END) AS missing_dependency_count,
    MAX(is_user_managed_protected) AS is_user_managed_protected,
    MAX(mapped_at) AS last_mapped_at,
    0 AS scan_proves_safe
FROM application_dependency_mappings
GROUP BY profile_urn, app_id;

-- DOWN
DROP VIEW IF EXISTS v_application_dependency_summary;
DROP INDEX IF EXISTS idx_app_deps_path;
DROP INDEX IF EXISTS idx_app_deps_category;
DROP INDEX IF EXISTS idx_app_deps_app_id;
DROP INDEX IF EXISTS idx_app_deps_profile;
DROP TABLE IF EXISTS application_dependency_mappings;
