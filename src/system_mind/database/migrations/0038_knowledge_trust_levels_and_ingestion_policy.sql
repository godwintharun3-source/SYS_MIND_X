-- Migration: 0038_knowledge_trust_levels_and_ingestion_policy
-- Description: Relational schema for hierarchical knowledge-source trust tiers and immutable
--              knowledge ingestion policy decision records (Day 111 / ENG-11).
-- Invariants:
--   - SC-02: Knowledge sources cannot bypass policy gates or authorize user-app updates
--   - SC-03: CHECK (scan_proves_safe = 0) enforced across all tables and views
--   - SC-04: Personal user folders, vaults, and secrets excluded from ingestion

-- UP
CREATE TABLE IF NOT EXISTS knowledge_trust_tiers (
    trust_level TEXT PRIMARY KEY CHECK (trust_level IN (
        'OS_SYSTEM_AUTHORITATIVE',
        'LOCAL_SYSTEM_MIND_SCHEMA',
        'VENDOR_VERIFIED',
        'USER_APPROVED_WORKSPACE',
        'UNTRUSTED_EXTERNAL'
    )),
    trust_zone TEXT NOT NULL CHECK (trust_zone IN (
        'ZONE_0_UNTRUSTED_EXTERNAL',
        'ZONE_1_USER_SPACE',
        'ZONE_2_AI_CONTROL_PLANE',
        'ZONE_3_POLICY_ENGINE',
        'ZONE_4_PRIVILEGED_BROKER',
        'ZONE_5_KERNEL_HARDWARE'
    )),
    max_confidence_weight REAL NOT NULL CHECK (max_confidence_weight >= 0.0 AND max_confidence_weight <= 1.0),
    requires_tls_for_remote INTEGER NOT NULL DEFAULT 1 CHECK (requires_tls_for_remote IN (0, 1)),
    requires_user_consent INTEGER NOT NULL DEFAULT 0 CHECK (requires_user_consent IN (0, 1)),
    freshness_sla_hours INTEGER NOT NULL DEFAULT 168 CHECK (freshness_sla_hours >= 1),
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_ingestion_decisions (
    decision_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN (
        'LOCAL_OS_DOC',
        'INTERNAL_SCHEMA',
        'REMOTE_VENDOR_DOC',
        'WORKSPACE_DOC',
        'EXTERNAL_WEB_OR_PACKAGE'
    )),
    claimed_trust_level TEXT NOT NULL CHECK (claimed_trust_level IN (
        'OS_SYSTEM_AUTHORITATIVE',
        'LOCAL_SYSTEM_MIND_SCHEMA',
        'VENDOR_VERIFIED',
        'USER_APPROVED_WORKSPACE',
        'UNTRUSTED_EXTERNAL'
    )),
    effective_trust_level TEXT NOT NULL CHECK (effective_trust_level IN (
        'OS_SYSTEM_AUTHORITATIVE',
        'LOCAL_SYSTEM_MIND_SCHEMA',
        'VENDOR_VERIFIED',
        'USER_APPROVED_WORKSPACE',
        'UNTRUSTED_EXTERNAL'
    )),
    verdict TEXT NOT NULL CHECK (verdict IN (
        'ALLOW',
        'ALLOW_WITH_SANITIZATION',
        'QUARANTINE',
        'DENY'
    )),
    content_format TEXT NOT NULL,
    byte_size INTEGER NOT NULL DEFAULT 0 CHECK (byte_size >= 0),
    content_sha256 TEXT NOT NULL DEFAULT '',
    violation_codes_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)),
    can_ground_planner INTEGER NOT NULL DEFAULT 0 CHECK (can_ground_planner IN (0, 1)),
    decided_at TEXT NOT NULL,
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_decisions_verdict
    ON knowledge_ingestion_decisions (verdict, effective_trust_level, decided_at DESC);

CREATE INDEX IF NOT EXISTS idx_knowledge_decisions_source
    ON knowledge_ingestion_decisions (source_id, decided_at DESC);

CREATE VIEW IF NOT EXISTS v_knowledge_trust_posture AS
SELECT
    effective_trust_level,
    verdict,
    COUNT(*) AS decisions_count,
    SUM(CASE WHEN quarantined = 1 THEN 1 ELSE 0 END) AS quarantined_count,
    SUM(CASE WHEN can_ground_planner = 1 THEN 1 ELSE 0 END) AS planner_grounded_count,
    MAX(decided_at) AS latest_decision_at,
    0 AS can_bypass_policy_gate,
    0 AS scan_proves_safe
FROM knowledge_ingestion_decisions
GROUP BY effective_trust_level, verdict;

-- DOWN
DROP VIEW IF EXISTS v_knowledge_trust_posture;
DROP INDEX IF EXISTS idx_knowledge_decisions_source;
DROP INDEX IF EXISTS idx_knowledge_decisions_verdict;
DROP TABLE IF EXISTS knowledge_ingestion_decisions;
DROP TABLE IF EXISTS knowledge_trust_tiers;
