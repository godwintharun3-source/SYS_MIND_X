-- Migration: 0022_missing_events_and_reconciliation
-- Description: Detection and reconciliation tracking for missing events and sequence gaps

-- UP
CREATE TABLE IF NOT EXISTS missing_event_detections (
    detection_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    domain TEXT NOT NULL,
    detection_reason TEXT NOT NULL,
    inferred_event_type TEXT NOT NULL,
    inferred_epoch_ms INTEGER NOT NULL,
    gap_id TEXT REFERENCES collector_gaps(gap_id),
    expected_seq_number INTEGER,
    actual_seq_number INTEGER,
    missing_count INTEGER NOT NULL DEFAULT 1,
    confidence_score REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    status TEXT NOT NULL DEFAULT 'RECONCILED',
    details_json TEXT NOT NULL DEFAULT '{}',
    detected_at_iso TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_missing_events_device_epoch ON missing_event_detections (device_id, inferred_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_missing_events_entity_domain ON missing_event_detections (entity_urn, domain);
CREATE INDEX IF NOT EXISTS idx_missing_events_reason ON missing_event_detections (detection_reason);
CREATE INDEX IF NOT EXISTS idx_missing_events_status ON missing_event_detections (status);

-- DOWN
DROP INDEX IF EXISTS idx_missing_events_status;
DROP INDEX IF EXISTS idx_missing_events_reason;
DROP INDEX IF EXISTS idx_missing_events_entity_domain;
DROP INDEX IF EXISTS idx_missing_events_device_epoch;
DROP TABLE IF EXISTS missing_event_detections;
