-- Migration: 0014_fact_provenance_metadata
-- Description: Dedicated relational schema for atomic digital-twin facts with cryptographic provenance, verification tiers, and strict SC-03 invariant check

-- UP
CREATE TABLE IF NOT EXISTS digital_twin_facts (
    fact_id TEXT PRIMARY KEY,
    fact_type TEXT NOT NULL,
    subject_urn TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    source_component TEXT NOT NULL,
    collector_method TEXT NOT NULL,
    verification_tier TEXT NOT NULL,
    device_id TEXT NOT NULL,
    observed_at_iso TEXT NOT NULL,
    observed_at_epoch_ms INTEGER NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    parent_event_id TEXT,
    confidence_score REAL NOT NULL DEFAULT 1.0 CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_dt_facts_subject_urn ON digital_twin_facts (subject_urn);
CREATE INDEX IF NOT EXISTS idx_dt_facts_predicate ON digital_twin_facts (predicate);
CREATE INDEX IF NOT EXISTS idx_dt_facts_subject_predicate ON digital_twin_facts (subject_urn, predicate);
CREATE INDEX IF NOT EXISTS idx_dt_facts_device_id ON digital_twin_facts (device_id);
CREATE INDEX IF NOT EXISTS idx_dt_facts_verification_tier ON digital_twin_facts (verification_tier);
CREATE INDEX IF NOT EXISTS idx_dt_facts_observed_epoch_ms ON digital_twin_facts (observed_at_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_dt_facts_evidence_sha256 ON digital_twin_facts (evidence_sha256);

-- DOWN
DROP INDEX IF EXISTS idx_dt_facts_evidence_sha256;
DROP INDEX IF EXISTS idx_dt_facts_observed_epoch_ms;
DROP INDEX IF EXISTS idx_dt_facts_verification_tier;
DROP INDEX IF EXISTS idx_dt_facts_device_id;
DROP INDEX IF EXISTS idx_dt_facts_subject_predicate;
DROP INDEX IF EXISTS idx_dt_facts_predicate;
DROP INDEX IF EXISTS idx_dt_facts_subject_urn;
DROP TABLE IF EXISTS digital_twin_facts;
