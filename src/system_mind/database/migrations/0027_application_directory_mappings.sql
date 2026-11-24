-- Migration: 0027_application_directory_mappings
-- Description: Relational schema for mapping application bundles to installed files, support directories, containers, preferences, and caches
-- Invariants: SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_directory_mappings (
    mapping_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    directory_type TEXT NOT NULL CHECK (directory_type IN (
        'BUNDLE_ROOT',
        'APPLICATION_SUPPORT',
        'PREFERENCES',
        'CACHES',
        'LOGS',
        'CONTAINER',
        'GROUP_CONTAINER',
        'LAUNCH_AGENT',
        'SAVED_STATE',
        'WEBKIT_STORAGE',
        'CLI_BINARY',
        'CLI_CONFIG',
        'CLI_DATA',
        'OTHER'
    )),
    path TEXT NOT NULL,
    is_user_level INTEGER NOT NULL CHECK (is_user_level IN (0, 1)),
    path_exists INTEGER NOT NULL CHECK (path_exists IN (0, 1)),
    estimated_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    discovered_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_profile 
ON application_directory_mappings (profile_urn, directory_type);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_app_id 
ON application_directory_mappings (app_id, directory_type);

CREATE INDEX IF NOT EXISTS idx_app_dir_map_path 
ON application_directory_mappings (path);

CREATE VIEW IF NOT EXISTS v_application_footprint_summary AS
SELECT
    profile_urn,
    app_id,
    COUNT(*) AS total_directories_mapped,
    SUM(CASE WHEN path_exists = 1 THEN 1 ELSE 0 END) AS existing_directories_count,
    SUM(estimated_size_bytes) AS total_estimated_size_bytes,
    SUM(file_count) AS total_file_count,
    MAX(discovered_at) AS last_mapped_at,
    0 AS scan_proves_safe
FROM application_directory_mappings
GROUP BY profile_urn, app_id;

-- DOWN
DROP VIEW IF EXISTS v_application_footprint_summary;
DROP INDEX IF EXISTS idx_app_dir_map_path;
DROP INDEX IF EXISTS idx_app_dir_map_app_id;
DROP INDEX IF EXISTS idx_app_dir_map_profile;
DROP TABLE IF EXISTS application_directory_mappings;
