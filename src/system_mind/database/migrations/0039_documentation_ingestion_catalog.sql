-- Migration: 0039_documentation_ingestion_catalog
-- Description: Relational catalog for ingested documentation, source provenance, and immutable
--              version history (Day 112 / ENG-11).
-- Invariants:
--   - SC-02: Knowledge records cannot bypass policy gates
--   - SC-03: CHECK (scan_proves_safe = 0) enforced at table and view level
--   - NG-04: CHECK (is_executable = 0) guarantees strictly passive document data

-- UP
CREATE TABLE IF NOT EXISTS knowledge_documents (
    doc_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE,
    current_version_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    title TEXT NOT NULL,
    publisher_name TEXT NOT NULL DEFAULT '',
    publisher_domain TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL DEFAULT '',
    product_version TEXT NOT NULL DEFAULT '',
    doc_version TEXT NOT NULL DEFAULT '',
    platform_scope TEXT NOT NULL CHECK (platform_scope IN (
        'CROSS_PLATFORM',
        'MACOS',
        'WINDOWS',
        'LINUX',
        'NIXOS'
    )),
    os_version_constraint TEXT NOT NULL DEFAULT '',
    effective_trust_level TEXT NOT NULL CHECK (effective_trust_level IN (
        'OS_SYSTEM_AUTHORITATIVE',
        'LOCAL_SYSTEM_MIND_SCHEMA',
        'VENDOR_VERIFIED',
        'USER_APPROVED_WORKSPACE',
        'UNTRUSTED_EXTERNAL'
    )),
    trust_zone TEXT NOT NULL,
    content_format TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    content_sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    word_count INTEGER NOT NULL CHECK (word_count >= 0),
    sanitized_body TEXT NOT NULL,
    ingestion_status TEXT NOT NULL CHECK (ingestion_status IN (
        'INGESTED',
        'DEDUPLICATED',
        'VERSION_UPDATED',
        'QUARANTINED',
        'REJECTED'
    )),
    can_ground_planner INTEGER NOT NULL DEFAULT 0 CHECK (can_ground_planner IN (0, 1)),
    quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)),
    published_at TEXT,
    expires_at TEXT,
    ingested_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    is_executable INTEGER NOT NULL DEFAULT 0 CHECK (is_executable = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (decision_id) REFERENCES knowledge_ingestion_decisions (decision_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS knowledge_document_versions (
    version_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    product_version TEXT NOT NULL DEFAULT '',
    doc_version TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT NOT NULL,
    supersedes_version_id TEXT,
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    word_count INTEGER NOT NULL CHECK (word_count >= 0),
    recorded_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (doc_id) REFERENCES knowledge_documents (doc_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_docs_trust_product
    ON knowledge_documents (effective_trust_level, product_name, platform_scope, quarantined);

CREATE INDEX IF NOT EXISTS idx_knowledge_doc_versions_doc
    ON knowledge_document_versions (doc_id, recorded_at DESC);

CREATE VIEW IF NOT EXISTS v_knowledge_document_catalog AS
SELECT
    d.doc_id,
    d.source_id,
    d.title,
    d.publisher_name,
    d.product_name,
    d.product_version,
    d.doc_version,
    d.platform_scope,
    d.effective_trust_level,
    d.ingestion_status,
    d.quarantined,
    d.can_ground_planner,
    d.content_sha256,
    d.word_count,
    d.updated_at,
    (SELECT COUNT(*) FROM knowledge_document_versions v WHERE v.doc_id = d.doc_id) AS version_count,
    0 AS can_bypass_policy_gate,
    0 AS is_executable,
    0 AS scan_proves_safe
FROM knowledge_documents d;

-- DOWN
DROP VIEW IF EXISTS v_knowledge_document_catalog;
DROP INDEX IF EXISTS idx_knowledge_doc_versions_doc;
DROP INDEX IF EXISTS idx_knowledge_docs_trust_product;
DROP TABLE IF EXISTS knowledge_document_versions;
DROP TABLE IF EXISTS knowledge_documents;
