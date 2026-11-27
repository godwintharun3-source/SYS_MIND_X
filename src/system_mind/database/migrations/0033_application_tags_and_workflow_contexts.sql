-- Migration: 0033_application_tags_and_workflow_contexts
-- Description: Relational schema for user-approved application tags and workflow operational contexts
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_user_tags (
    tag_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    tag_name TEXT NOT NULL,
    tag_domain TEXT NOT NULL CHECK (tag_domain IN (
        'ORGANIZATIONAL',
        'ENVIRONMENT',
        'DATA_SENSITIVITY',
        'FUNCTIONAL',
        'MAINTENANCE'
    )),
    approval_state TEXT NOT NULL CHECK (approval_state IN (
        'USER_CREATED',
        'USER_APPROVED',
        'PROPOSED',
        'REJECTED'
    )),
    actor TEXT NOT NULL,
    justification TEXT NOT NULL DEFAULT '',
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    approved_at TEXT,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_tag UNIQUE (profile_urn, tag_name)
);

CREATE TABLE IF NOT EXISTS application_workflow_contexts (
    workflow_id TEXT PRIMARY KEY,
    workflow_name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    criticality TEXT NOT NULL CHECK (criticality IN (
        'MISSION_CRITICAL',
        'HIGH',
        'STANDARD',
        'LOW'
    )),
    status TEXT NOT NULL CHECK (status IN (
        'ACTIVE',
        'DORMANT',
        'ARCHIVED'
    )),
    owner TEXT NOT NULL DEFAULT 'user',
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_workflow_bindings (
    binding_id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    role_in_workflow TEXT NOT NULL DEFAULT 'PRIMARY',
    approval_state TEXT NOT NULL CHECK (approval_state IN (
        'USER_CREATED',
        'USER_APPROVED',
        'PROPOSED',
        'REJECTED'
    )),
    actor TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    bound_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (workflow_id) REFERENCES application_workflow_contexts (workflow_id) ON DELETE CASCADE,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_workflow_app_binding UNIQUE (workflow_id, profile_urn)
);

CREATE INDEX IF NOT EXISTS idx_app_tags_profile 
ON application_user_tags (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_tags_state 
ON application_user_tags (approval_state);

CREATE INDEX IF NOT EXISTS idx_app_tags_domain 
ON application_user_tags (tag_domain);

CREATE INDEX IF NOT EXISTS idx_workflow_status 
ON application_workflow_contexts (status);

CREATE INDEX IF NOT EXISTS idx_workflow_criticality 
ON application_workflow_contexts (criticality);

CREATE INDEX IF NOT EXISTS idx_bindings_workflow 
ON application_workflow_bindings (workflow_id);

CREATE INDEX IF NOT EXISTS idx_bindings_profile 
ON application_workflow_bindings (profile_urn);

CREATE INDEX IF NOT EXISTS idx_bindings_state 
ON application_workflow_bindings (approval_state);

CREATE VIEW IF NOT EXISTS v_application_workflow_summary AS
SELECT
    p.profile_urn,
    p.app_id,
    p.display_name,
    p.ownership,
    COUNT(DISTINCT t.tag_id) AS total_tags_count,
    COUNT(DISTINCT CASE WHEN t.approval_state IN ('USER_CREATED', 'USER_APPROVED') THEN t.tag_id END) AS active_tags_count,
    COUNT(DISTINCT CASE WHEN t.approval_state = 'PROPOSED' THEN t.tag_id END) AS proposed_tags_count,
    COUNT(DISTINCT b.workflow_id) AS total_workflows_count,
    GROUP_CONCAT(DISTINCT CASE WHEN t.approval_state IN ('USER_CREATED', 'USER_APPROVED') THEN t.tag_name END) AS active_tag_names,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN application_user_tags t ON p.profile_urn = t.profile_urn
LEFT JOIN application_workflow_bindings b ON p.profile_urn = b.profile_urn AND b.approval_state IN ('USER_CREATED', 'USER_APPROVED')
GROUP BY p.profile_urn, p.app_id, p.display_name, p.ownership;

-- DOWN
DROP VIEW IF EXISTS v_application_workflow_summary;
DROP INDEX IF EXISTS idx_bindings_state;
DROP INDEX IF EXISTS idx_bindings_profile;
DROP INDEX IF EXISTS idx_bindings_workflow;
DROP INDEX IF EXISTS idx_workflow_criticality;
DROP INDEX IF EXISTS idx_workflow_status;
DROP INDEX IF EXISTS idx_app_tags_domain;
DROP INDEX IF EXISTS idx_app_tags_state;
DROP INDEX IF EXISTS idx_app_tags_profile;
DROP TABLE IF EXISTS application_workflow_bindings;
DROP TABLE IF EXISTS application_workflow_contexts;
DROP TABLE IF EXISTS application_user_tags;
