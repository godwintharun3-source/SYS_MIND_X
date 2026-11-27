-- Migration: 0041_hardware_vendor_documentation_registry
-- Description: Relational registry for hardware & vendor documentation sources and audited
--              ingestion sync events (Day 114 / ENG-11).
-- Invariants:
--   - NG-01: CHECK (is_autonomous_flashing_allowed = 0) prevents unattended firmware flashing
--   - NG-04: CHECK (can_execute_firmware = 0) guarantees strictly passive reference data
--   - SC-02: CHECK (can_bypass_policy_gate = 0) enforces policy gate segregation
--   - SC-03: CHECK (scan_proves_safe = 0) enforced at table and view level

-- UP
CREATE TABLE IF NOT EXISTS hardware_vendor_doc_sources (
    source_id TEXT PRIMARY KEY,
    vendor_id TEXT NOT NULL,
    vendor_name TEXT NOT NULL,
    vendor_domain TEXT NOT NULL DEFAULT '',
    hardware_subsystem TEXT NOT NULL CHECK (hardware_subsystem IN (
        'CPU_SOC',
        'MEMORY',
        'GPU_DISPLAY',
        'STORAGE_NVME',
        'BATTERY_POWER',
        'NETWORK_NIC',
        'USB_THUNDERBOLT',
        'FIRMWARE_TPM_SECURITY',
        'THERMAL_SMC'
    )),
    architecture_scope TEXT NOT NULL CHECK (architecture_scope IN (
        'ARM64_APPLE_SILICON',
        'X86_64',
        'CROSS_ARCH'
    )),
    platform_scope TEXT NOT NULL CHECK (platform_scope IN (
        'CROSS_PLATFORM',
        'MACOS',
        'WINDOWS',
        'LINUX',
        'NIXOS'
    )),
    ownership_class TEXT NOT NULL CHECK (ownership_class IN (
        'SYSTEM_MANAGED',
        'VENDOR_MANAGED'
    )),
    claimed_trust_level TEXT NOT NULL CHECK (claimed_trust_level IN (
        'OS_SYSTEM_AUTHORITATIVE',
        'LOCAL_SYSTEM_MIND_SCHEMA',
        'VENDOR_VERIFIED',
        'USER_APPROVED_WORKSPACE',
        'UNTRUSTED_EXTERNAL'
    )),
    verification_method TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    content_format TEXT NOT NULL,
    product_name TEXT NOT NULL,
    product_version TEXT NOT NULL DEFAULT '',
    doc_version TEXT NOT NULL DEFAULT '1.0',
    freshness_ttl_hours INTEGER NOT NULL DEFAULT 336 CHECK (freshness_ttl_hours > 0),
    title TEXT NOT NULL,
    mock_only INTEGER NOT NULL DEFAULT 0 CHECK (mock_only IN (0, 1)),
    last_synced_doc_id TEXT,
    last_sync_status TEXT NOT NULL DEFAULT 'REGISTERED',
    registered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    is_autonomous_flashing_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_flashing_allowed = 0),
    can_execute_firmware INTEGER NOT NULL DEFAULT 0 CHECK (can_execute_firmware = 0),
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS hardware_vendor_sync_events (
    event_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    doc_id TEXT,
    ingestion_status TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    synced_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (source_id) REFERENCES hardware_vendor_doc_sources (source_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_hw_vendor_docs_subsystem_arch
    ON hardware_vendor_doc_sources (hardware_subsystem, architecture_scope, platform_scope);

CREATE INDEX IF NOT EXISTS idx_hw_vendor_sync_source_time
    ON hardware_vendor_sync_events (source_id, synced_at DESC);

CREATE VIEW IF NOT EXISTS v_hardware_vendor_doc_registry AS
SELECT
    s.source_id,
    s.vendor_id,
    s.vendor_name,
    s.vendor_domain,
    s.hardware_subsystem,
    s.architecture_scope,
    s.platform_scope,
    s.ownership_class,
    s.claimed_trust_level,
    s.product_name,
    s.doc_version,
    s.last_synced_doc_id,
    s.last_sync_status,
    s.updated_at,
    (SELECT COUNT(*) FROM hardware_vendor_sync_events e WHERE e.source_id = s.source_id) AS sync_event_count,
    0 AS is_autonomous_flashing_allowed,
    0 AS can_execute_firmware,
    0 AS can_bypass_policy_gate,
    0 AS scan_proves_safe
FROM hardware_vendor_doc_sources s;

-- DOWN
DROP VIEW IF EXISTS v_hardware_vendor_doc_registry;
DROP INDEX IF EXISTS idx_hw_vendor_sync_source_time;
DROP INDEX IF EXISTS idx_hw_vendor_docs_subsystem_arch;
DROP TABLE IF EXISTS hardware_vendor_sync_events;
DROP TABLE IF EXISTS hardware_vendor_doc_sources;
