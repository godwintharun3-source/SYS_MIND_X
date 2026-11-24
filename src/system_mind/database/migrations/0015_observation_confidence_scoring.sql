-- Migration: 0015_observation_confidence_scoring
-- Description: Dedicated relational schema for observation confidence scoring, source quality assessment, and penalty tracking with strict SC-03 invariant check

-- UP
CREATE TABLE IF NOT EXISTS observation_quality_scores (
    score_id TEXT PRIMARY KEY,
    observation_record_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    collector_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    base_source_quality REAL NOT NULL CHECK (base_source_quality >= 0.0 AND base_source_quality <= 1.0),
    final_confidence_score REAL NOT NULL CHECK (final_confidence_score >= 0.0 AND final_confidence_score <= 1.0),
    confidence_tier TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    penalties_json TEXT NOT NULL DEFAULT '{}',
    corroborating_sources_json TEXT NOT NULL DEFAULT '[]',
    evaluated_at_iso TEXT NOT NULL,
    evaluated_at_epoch_ms INTEGER NOT NULL,
    rationale TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_obs_quality_record_id ON observation_quality_scores (observation_record_id);
CREATE INDEX IF NOT EXISTS idx_obs_quality_entity_urn ON observation_quality_scores (entity_urn);
CREATE INDEX IF NOT EXISTS idx_obs_quality_device_id ON observation_quality_scores (device_id);
CREATE INDEX IF NOT EXISTS idx_obs_quality_tier ON observation_quality_scores (confidence_tier);
CREATE INDEX IF NOT EXISTS idx_obs_quality_score ON observation_quality_scores (final_confidence_score);
CREATE INDEX IF NOT EXISTS idx_obs_quality_epoch_ms ON observation_quality_scores (evaluated_at_epoch_ms);

-- DOWN
DROP INDEX IF EXISTS idx_obs_quality_epoch_ms;
DROP INDEX IF EXISTS idx_obs_quality_score;
DROP INDEX IF EXISTS idx_obs_quality_tier;
DROP INDEX IF EXISTS idx_obs_quality_device_id;
DROP INDEX IF EXISTS idx_obs_quality_entity_urn;
DROP INDEX IF EXISTS idx_obs_quality_record_id;
DROP TABLE IF EXISTS observation_quality_scores;
