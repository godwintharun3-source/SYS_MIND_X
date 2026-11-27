-- Migration: 0035_application_behaviour_deviations
-- Description: Relational schema for application behavioral deviations, anomaly scores, and non-blocking triage records
-- Invariants: SC-02 (ownership protection / no autonomous blocking), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
CREATE TABLE IF NOT EXISTS application_behaviour_deviations (
    deviation_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'PROCESS_SPAWNING',
        'NETWORK_ACTIVITY',
        'FILESYSTEM_ACCESS',
        'EXECUTION_LIFECYCLE',
        'PRIVILEGE_USE'
    )),
    severity TEXT NOT NULL CHECK (severity IN (
        'INFO',
        'LOW',
        'MEDIUM',
        'HIGH',
        'CRITICAL'
    )),
    verdict TEXT NOT NULL CHECK (verdict IN (
        'BENIGN_EXPANSION',
        'UNUSUAL_DRIFT',
        'SUSPICIOUS_ANOMALY'
    )),
    observed_value TEXT NOT NULL,
    baseline_expectation TEXT NOT NULL,
    anomaly_score REAL NOT NULL CHECK (anomaly_score >= 0.0 AND anomaly_score <= 1.0),
    is_benign_adaptation_candidate INTEGER NOT NULL DEFAULT 0 CHECK (is_benign_adaptation_candidate IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_blocking_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_blocking_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    detected_at TEXT NOT NULL,
    explanation TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_deviations_profile 
ON application_behaviour_deviations (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_deviations_category 
ON application_behaviour_deviations (category);

CREATE INDEX IF NOT EXISTS idx_app_deviations_severity 
ON application_behaviour_deviations (severity);

CREATE INDEX IF NOT EXISTS idx_app_deviations_verdict 
ON application_behaviour_deviations (verdict);

CREATE VIEW IF NOT EXISTS v_application_deviation_summary AS
SELECT
    p.profile_urn,
    p.app_id,
    p.display_name,
    p.ownership,
    p.app_category,
    COUNT(d.deviation_id) AS total_deviations,
    SUM(CASE WHEN d.severity IN ('HIGH', 'CRITICAL') THEN 1 ELSE 0 END) AS high_critical_count,
    SUM(CASE WHEN d.severity = 'MEDIUM' THEN 1 ELSE 0 END) AS medium_count,
    SUM(CASE WHEN d.severity IN ('INFO', 'LOW') THEN 1 ELSE 0 END) AS low_info_count,
    SUM(CASE WHEN d.is_benign_adaptation_candidate = 1 THEN 1 ELSE 0 END) AS benign_adaptation_count,
    COALESCE(MAX(d.anomaly_score), 0.0) AS max_anomaly_score,
    0 AS is_autonomous_blocking_allowed,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN application_behaviour_deviations d ON p.profile_urn = d.profile_urn
GROUP BY p.profile_urn, p.app_id, p.display_name, p.ownership, p.app_category;

-- DOWN
DROP VIEW IF EXISTS v_application_deviation_summary;
DROP INDEX IF EXISTS idx_app_deviations_verdict;
DROP INDEX IF EXISTS idx_app_deviations_severity;
DROP INDEX IF EXISTS idx_app_deviations_category;
DROP INDEX IF EXISTS idx_app_deviations_profile;
DROP TABLE IF EXISTS application_behaviour_deviations;
