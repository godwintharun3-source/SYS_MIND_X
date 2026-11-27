-- Migration: 0040_os_documentation_connectors
-- Description: Relational registry for OS documentation connector interfaces, capability parity
--              probes, and audited sync runs (Day 113 / ENG-11).
-- Invariants:
--   - SC-02: Connector records cannot bypass policy gates
--   - SC-03: CHECK (scan_proves_safe = 0) enforced at table and view level
--   - SC-01/NG-04: CHECK (can_execute_untrusted = 0) guarantees strictly read-only passive access

-- UP
CREATE TABLE IF NOT EXISTS os_documentation_connectors (
    connector_id TEXT PRIMARY KEY,
    platform_target_id TEXT NOT NULL,
    platform_scope TEXT NOT NULL CHECK (platform_scope IN (
        'CROSS_PLATFORM',
        'MACOS',
        'WINDOWS',
        'LINUX',
        'NIXOS'
    )),
    display_name TEXT NOT NULL,
    native_api TEXT NOT NULL,
    permission_requirement TEXT NOT NULL,
    capability_status TEXT NOT NULL CHECK (capability_status IN (
        'SUPPORTED',
        'PARTIAL',
        'UNSUPPORTED',
        'MOCK_ONLY'
    )),
    error_code TEXT NOT NULL,
    mock_mode INTEGER NOT NULL DEFAULT 0 CHECK (mock_mode IN (0, 1)),
    probed_at TEXT NOT NULL,
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    can_execute_untrusted INTEGER NOT NULL DEFAULT 0 CHECK (can_execute_untrusted = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS os_documentation_sync_runs (
    run_id TEXT PRIMARY KEY,
    connector_id TEXT NOT NULL,
    platform_target_id TEXT NOT NULL,
    capability_status TEXT NOT NULL CHECK (capability_status IN (
        'SUPPORTED',
        'PARTIAL',
        'UNSUPPORTED',
        'MOCK_ONLY'
    )),
    error_code TEXT NOT NULL,
    discovered_count INTEGER NOT NULL DEFAULT 0 CHECK (discovered_count >= 0),
    ingested_count INTEGER NOT NULL DEFAULT 0 CHECK (ingested_count >= 0),
    deduplicated_count INTEGER NOT NULL DEFAULT 0 CHECK (deduplicated_count >= 0),
    updated_count INTEGER NOT NULL DEFAULT 0 CHECK (updated_count >= 0),
    quarantined_count INTEGER NOT NULL DEFAULT 0 CHECK (quarantined_count >= 0),
    rejected_count INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    mock_mode INTEGER NOT NULL DEFAULT 0 CHECK (mock_mode IN (0, 1)),
    started_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    can_bypass_policy_gate INTEGER NOT NULL DEFAULT 0 CHECK (can_bypass_policy_gate = 0),
    can_execute_untrusted INTEGER NOT NULL DEFAULT 0 CHECK (can_execute_untrusted = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (connector_id) REFERENCES os_documentation_connectors (connector_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_os_doc_connectors_platform
    ON os_documentation_connectors (platform_target_id, capability_status);

CREATE INDEX IF NOT EXISTS idx_os_doc_sync_runs_connector
    ON os_documentation_sync_runs (connector_id, completed_at DESC);

CREATE VIEW IF NOT EXISTS v_os_documentation_connector_status AS
SELECT
    c.connector_id,
    c.platform_target_id,
    c.platform_scope,
    c.display_name,
    c.capability_status,
    c.error_code,
    c.mock_mode,
    c.probed_at,
    (SELECT COUNT(*) FROM os_documentation_sync_runs r WHERE r.connector_id = c.connector_id) AS sync_run_count,
    COALESCE((SELECT SUM(r.ingested_count + r.updated_count) FROM os_documentation_sync_runs r WHERE r.connector_id = c.connector_id), 0) AS total_synced_docs,
    0 AS can_bypass_policy_gate,
    0 AS can_execute_untrusted,
    0 AS scan_proves_safe
FROM os_documentation_connectors c;

-- DOWN
DROP VIEW IF EXISTS v_os_documentation_connector_status;
DROP INDEX IF EXISTS idx_os_doc_sync_runs_connector;
DROP INDEX IF EXISTS idx_os_doc_connectors_platform;
DROP TABLE IF EXISTS os_documentation_sync_runs;
DROP TABLE IF EXISTS os_documentation_connectors;
