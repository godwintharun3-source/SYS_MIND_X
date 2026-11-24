-- Migration: 0032_application_purpose_classifications
-- Description: Relational schema for application purpose classifications and evidence labels
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_purpose_classifications (
    classification_urn TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    primary_purpose TEXT NOT NULL CHECK (primary_purpose IN (
        'DEVELOPER_TOOL',
        'WEB_BROWSER',
        'COMMUNICATION',
        'PRODUCTIVITY',
        'CREATIVE_MEDIA',
        'SYSTEM_UTILITY',
        'SECURITY_ADMINISTRATION',
        'DATABASE_BACKEND',
        'GAMING_ENTERTAINMENT',
        'BACKGROUND_SERVICE',
        'UNKNOWN_UNCLASSIFIED'
    )),
    secondary_purposes_json TEXT NOT NULL DEFAULT '[]',
    confidence_score REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    classification_method TEXT NOT NULL CHECK (classification_method IN (
        'DETERMINISTIC_MULTI_SIGNAL',
        'DECLARED_METADATA_DIRECT',
        'FALLBACK_HEURISTIC',
        'USER_SPECIFIED'
    )),
    ownership TEXT NOT NULL CHECK (ownership IN (
        'SYSTEM_MANAGED',
        'VENDOR_MANAGED',
        'USER_MANAGED',
        'UNKNOWN'
    )),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    privacy_boundary_validated INTEGER NOT NULL DEFAULT 1 CHECK (privacy_boundary_validated = 1),
    classified_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_purpose_profile UNIQUE (profile_urn)
);

CREATE TABLE IF NOT EXISTS application_purpose_evidence_labels (
    label_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN (
        'BUNDLE_METADATA',
        'CODE_SIGNING',
        'BUNDLE_IDENTIFIER',
        'FILE_SYSTEM_LOCATION',
        'DECLARED_ENTITLEMENT',
        'DEPENDENCY_LINKAGE',
        'PROCESS_HIERARCHY',
        'PACKAGE_ECOSYSTEM',
        'USER_SPECIFIED'
    )),
    category_indicator TEXT NOT NULL CHECK (category_indicator IN (
        'DEVELOPER_TOOL',
        'WEB_BROWSER',
        'COMMUNICATION',
        'PRODUCTIVITY',
        'CREATIVE_MEDIA',
        'SYSTEM_UTILITY',
        'SECURITY_ADMINISTRATION',
        'DATABASE_BACKEND',
        'GAMING_ENTERTAINMENT',
        'BACKGROUND_SERVICE',
        'UNKNOWN_UNCLASSIFIED'
    )),
    tag TEXT NOT NULL,
    description TEXT NOT NULL,
    confidence_weight REAL NOT NULL CHECK (confidence_weight >= 0.0 AND confidence_weight <= 1.0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    observed_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_purpose_evidence UNIQUE (profile_urn, source, tag)
);

CREATE INDEX IF NOT EXISTS idx_app_purpose_profile 
ON application_purpose_classifications (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_purpose_primary 
ON application_purpose_classifications (primary_purpose);

CREATE INDEX IF NOT EXISTS idx_app_purpose_evidence_profile 
ON application_purpose_evidence_labels (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_purpose_evidence_indicator 
ON application_purpose_evidence_labels (category_indicator);

CREATE INDEX IF NOT EXISTS idx_app_purpose_evidence_source 
ON application_purpose_evidence_labels (source);

CREATE VIEW IF NOT EXISTS v_application_purpose_summary AS
SELECT
    c.classification_urn,
    c.profile_urn,
    p.app_id,
    p.display_name,
    c.primary_purpose,
    c.secondary_purposes_json,
    c.confidence_score,
    c.classification_method,
    c.ownership,
    c.is_user_managed_protected,
    c.is_autonomous_mutation_allowed,
    0 AS scan_proves_safe,
    c.privacy_boundary_validated,
    COUNT(e.label_id) AS total_evidence_count,
    c.classified_at
FROM application_purpose_classifications c
JOIN application_profiles p ON c.profile_urn = p.profile_urn
LEFT JOIN application_purpose_evidence_labels e ON c.profile_urn = e.profile_urn
GROUP BY c.classification_urn, c.profile_urn, p.app_id, p.display_name, c.primary_purpose,
         c.secondary_purposes_json, c.confidence_score, c.classification_method, c.ownership,
         c.is_user_managed_protected, c.is_autonomous_mutation_allowed, c.privacy_boundary_validated, c.classified_at;

-- DOWN
DROP VIEW IF EXISTS v_application_purpose_summary;
DROP INDEX IF EXISTS idx_app_purpose_evidence_source;
DROP INDEX IF EXISTS idx_app_purpose_evidence_indicator;
DROP INDEX IF EXISTS idx_app_purpose_evidence_profile;
DROP INDEX IF EXISTS idx_app_purpose_primary;
DROP INDEX IF EXISTS idx_app_purpose_profile;
DROP TABLE IF EXISTS application_purpose_evidence_labels;
DROP TABLE IF EXISTS application_purpose_classifications;
