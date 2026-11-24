-- Migration: 0021_out_of_order_and_duplicate_events
-- Description: Anomaly tracking and deduplication cache for out-of-order and duplicate event handling

-- UP
CREATE TABLE IF NOT EXISTS event_ingestion_anomalies (
    anomaly_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    event_type TEXT NOT NULL,
    anomaly_type TEXT NOT NULL,
    event_epoch_ms INTEGER NOT NULL,
    high_water_mark_epoch_ms INTEGER NOT NULL,
    arrival_epoch_ms INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL,
    resolution_action TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    detected_at_iso TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS event_deduplication_cache (
    fingerprint_sha256 TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_epoch_ms INTEGER NOT NULL,
    first_seen_epoch_ms INTEGER NOT NULL,
    last_seen_epoch_ms INTEGER NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_ingestion_anomalies_device_epoch ON event_ingestion_anomalies (device_id, event_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_ingestion_anomalies_entity_type ON event_ingestion_anomalies (entity_urn, event_type);
CREATE INDEX IF NOT EXISTS idx_ingestion_anomalies_type ON event_ingestion_anomalies (anomaly_type);
CREATE INDEX IF NOT EXISTS idx_event_dedup_cache_epoch ON event_deduplication_cache (last_seen_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_event_dedup_cache_entity ON event_deduplication_cache (entity_urn);

-- DOWN
DROP INDEX IF EXISTS idx_event_dedup_cache_entity;
DROP INDEX IF EXISTS idx_event_dedup_cache_epoch;
DROP INDEX IF EXISTS idx_ingestion_anomalies_type;
DROP INDEX IF EXISTS idx_ingestion_anomalies_entity_type;
DROP INDEX IF EXISTS idx_ingestion_anomalies_device_epoch;
DROP TABLE IF EXISTS event_deduplication_cache;
DROP TABLE IF EXISTS event_ingestion_anomalies;
