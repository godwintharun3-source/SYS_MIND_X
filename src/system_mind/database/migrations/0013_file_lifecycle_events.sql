-- Migration: 0013_file_lifecycle_events
-- Description: Dedicated relational schema for filesystem node lifecycle events (create, modify, delete, rename) from monitored roots with strict SC-03 invariant check

-- UP
CREATE TABLE IF NOT EXISTS file_lifecycle_events (
    event_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    entity_urn TEXT NOT NULL,
    event_type TEXT NOT NULL,
    canonical_path TEXT NOT NULL,
    previous_path TEXT,
    monitored_root TEXT NOT NULL,
    volume_id TEXT NOT NULL DEFAULT 'root',
    file_name TEXT NOT NULL,
    file_size_bytes INTEGER,
    sha256_hash TEXT,
    mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    file_category TEXT NOT NULL DEFAULT 'PASSIVE_DOCUMENT_DATA',
    trust_state TEXT NOT NULL DEFAULT 'UNTRUSTED_UNKNOWN',
    ownership TEXT NOT NULL DEFAULT 'USER_MANAGED',
    is_directory INTEGER NOT NULL DEFAULT 0,
    is_symlink INTEGER NOT NULL DEFAULT 0,
    is_quarantined INTEGER NOT NULL DEFAULT 0,
    originating_pid INTEGER,
    originating_proc_urn TEXT,
    originating_user TEXT,
    detection_source TEXT NOT NULL,
    observed_at_iso TEXT NOT NULL,
    observed_at_epoch_ms INTEGER NOT NULL,
    created_epoch_ms INTEGER NOT NULL,
    deleted_epoch_ms INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_device_id ON file_lifecycle_events (device_id);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_entity_urn ON file_lifecycle_events (entity_urn);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_event_type ON file_lifecycle_events (event_type);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_canonical_path ON file_lifecycle_events (canonical_path);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_monitored_root ON file_lifecycle_events (monitored_root);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_epoch_ms ON file_lifecycle_events (observed_at_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_created_deleted ON file_lifecycle_events (created_epoch_ms, deleted_epoch_ms);
CREATE INDEX IF NOT EXISTS idx_file_lifecycle_events_sha256 ON file_lifecycle_events (sha256_hash);

-- DOWN
DROP INDEX IF EXISTS idx_file_lifecycle_events_sha256;
DROP INDEX IF EXISTS idx_file_lifecycle_events_created_deleted;
DROP INDEX IF EXISTS idx_file_lifecycle_events_epoch_ms;
DROP INDEX IF EXISTS idx_file_lifecycle_events_monitored_root;
DROP INDEX IF EXISTS idx_file_lifecycle_events_canonical_path;
DROP INDEX IF EXISTS idx_file_lifecycle_events_event_type;
DROP INDEX IF EXISTS idx_file_lifecycle_events_entity_urn;
DROP INDEX IF EXISTS idx_file_lifecycle_events_device_id;
DROP TABLE IF EXISTS file_lifecycle_events;
