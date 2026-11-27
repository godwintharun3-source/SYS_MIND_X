-- Migration: 0042_software_developer_documentation_registry
-- Description: Relational registry for software & developer documentation sources and audited
--              ingestion sync events (Day 115 / ENG-11).
-- Invariants:
--   - SC-02: USER_MANAGED and VENDOR_MANAGED entries require is_excluded_from_autonomous_updates = 1
--   - SC-02: CHECK (can_install_or_modify_packages = 0) & CHECK (can_bypass_policy_gate = 0)
--   - SC-01/NG-04: CHECK (can_execute_samples = 0) keeps snippet docs strictly passive
--   - SC-03: CHECK (scan_proves_safe = 0) enforced at table and view level

-- UP
CREATE TABLE IF NOT EXISTS software_developer_doc_sources (
    source_id TEXT PRIMARY KEY,
    ecosystem TEXT NOT NULL CHECK (ecosystem IN (
        'PYTHON_PYPI',
        'RUST_CARGO',
        'NODE_TYPESCRIPT',
        'HOMEBREW',
        'APPLE_XCODE_SWIFT',
        'TAURI_WEBVIEW',
        'SQLITE',
        'CONTAINER_SANDBOX',
        'GENERAL_SYSTEM'
    )),
    category TEXT NOT NULL CHECK (category IN (
        'LANGUAGE_RUNTIME',
        'PACKAGE_MANAGER',
        'BUILD_TOOLCHAIN',
        'FRAMEWORK_SDK',
        'LOCAL_WORKSPACE_DOC',
        'SYSTEM_DEV_SDK',
        'DATABASE_ENGINE'
    )),
    package_or_tool_name TEXT NOT NULL,
    version_constraint TEXT NOT NULL DEFAULT '',
    doc_version TEXT NOT NULL DEFAULT '1.0',
    platform_scope TEXT NOT NULL CHECK (platform_scope IN (
        'CROSS_PLATFORM',
        'MACOS',
        'WINDOWS',
        'LINUX',
        'NIXOS'
    )),
    ownership_class TEXT NOT NULL CHECK (ownership_class IN (
        'SYSTEM_MANAGED',
        'VENDOR_MANAGED',
        'USER_MANAGED'
    )),
    is_excluded_from_autonomous_updates INTEGER NOT NULL DEFAULT 1 CHECK (
        is_excluded_from_autonomous_updates IN (0, 1)
        AND (ownership_class NOT IN ('USER_MANAGED', 'VENDOR_MANAGED') OR is_excluded_from_autonomous_updates = 1)
    ),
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
    publisher_name TEXT NOT NULL DEFAULT '',
    publisher_domain TEXT NOT NULL DEFAULT '',
    user_consent_granted INTEGER NOT NULL DEFAULT 0 CHECK (user_consent_granted IN (0, 1)),
    freshness_ttl_hours INTEGER NOT NULL DEFAULT 336 CHECK (freshness_ttl_hours > 0),
    title TEXT NOT NULL,
    mock_only INTEGER NOT NULL DEFAULT 0 CHECK (mock_only IN (0, 1)),
    last_synced_doc_id TEXT,
    last_sync_status TEXT NOT NULL DEFAULT 'REGISTERED',
    registered_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    can_install_or_modify_packages INTEGER NOT NULL DEFAULT 0 CHECK (can_install_or_modify_packages = 0),
    can_execute_samples INTEGER NOT NULL DEFAULT 0 CHECK (can_execute_samples = 0),
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS software_developer_sync_events (
    event_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    doc_id TEXT,
    ingestion_status TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    synced_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (source_id) REFERENCES software_developer_doc_sources (source_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sw_dev_docs_ecosystem_category
    ON software_developer_doc_sources (ecosystem, category, platform_scope);

CREATE INDEX IF NOT EXISTS idx_sw_dev_sync_source_time
    ON software_developer_sync_events (source_id, synced_at DESC);

CREATE VIEW IF NOT EXISTS v_software_developer_doc_registry AS
SELECT
    s.source_id,
    s.ecosystem,
    s.category,
    s.package_or_tool_name,
    s.version_constraint,
    s.doc_version,
    s.platform_scope,
    s.ownership_class,
    s.is_excluded_from_autonomous_updates,
    s.claimed_trust_level,
    s.publisher_name,
    s.last_synced_doc_id,
    s.last_sync_status,
    s.updated_at,
    (SELECT COUNT(*) FROM software_developer_sync_events e WHERE e.source_id = s.source_id) AS sync_event_count,
    0 AS can_install_or_modify_packages,
    0 AS can_execute_samples,
    0 AS can_bypass_policy_gate,
    0 AS scan_proves_safe
FROM software_developer_doc_sources s;

-- DOWN
DROP VIEW IF EXISTS v_software_developer_doc_registry;
DROP INDEX IF EXISTS idx_sw_dev_sync_source_time;
DROP INDEX IF EXISTS idx_sw_dev_docs_ecosystem_category;
DROP TABLE IF EXISTS software_developer_sync_events;
DROP TABLE IF EXISTS software_developer_doc_sources;
