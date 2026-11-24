-- Migration: 0024_digital_twin_consistency_reports
-- Description: Dedicated audit tables and indexes for digital twin structural, relational, temporal, and cryptographic consistency reporting
-- Invariant: SC-03 (scan_proves_safe must always be 0)

-- UP
CREATE TABLE IF NOT EXISTS consistency_check_reports (
    report_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    executed_at_iso TEXT NOT NULL,
    executed_at_epoch_ms INTEGER NOT NULL,
    overall_healthy INTEGER NOT NULL,
    total_checks INTEGER NOT NULL,
    passed_checks INTEGER NOT NULL,
    failed_checks INTEGER NOT NULL,
    critical_issues_count INTEGER NOT NULL,
    high_issues_count INTEGER NOT NULL,
    medium_issues_count INTEGER NOT NULL,
    low_issues_count INTEGER NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE TABLE IF NOT EXISTS consistency_issue_records (
    issue_id TEXT PRIMARY KEY,
    report_id TEXT NOT NULL,
    rule_code TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFORMATIONAL')),
    entity_urn TEXT,
    description TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    suggested_action TEXT NOT NULL,
    detected_at_epoch_ms INTEGER NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (report_id) REFERENCES consistency_check_reports (report_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_consistency_reports_device_time 
ON consistency_check_reports (device_id, executed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_consistency_issues_report_severity 
ON consistency_issue_records (report_id, severity);

CREATE INDEX IF NOT EXISTS idx_consistency_issues_entity 
ON consistency_issue_records (entity_urn);

CREATE INDEX IF NOT EXISTS idx_consistency_issues_rule 
ON consistency_issue_records (rule_code);

-- DOWN
DROP INDEX IF EXISTS idx_consistency_issues_rule;
DROP INDEX IF EXISTS idx_consistency_issues_entity;
DROP INDEX IF EXISTS idx_consistency_issues_report_severity;
DROP INDEX IF EXISTS idx_consistency_reports_device_time;
DROP TABLE IF EXISTS consistency_issue_records;
DROP TABLE IF EXISTS consistency_check_reports;
