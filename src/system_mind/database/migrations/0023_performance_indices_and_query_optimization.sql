-- Migration: 0023_performance_indices_and_query_optimization
-- Description: Composite covering indices for high-throughput state queries and dedicated benchmark telemetry persistence
-- Invariant: SC-03 (scan_proves_safe must always be 0)

-- UP
CREATE TABLE IF NOT EXISTS benchmark_execution_reports (
    report_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    benchmark_name TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    total_duration_ms REAL NOT NULL,
    throughput_ops_sec REAL NOT NULL,
    p50_latency_ms REAL NOT NULL,
    p90_latency_ms REAL NOT NULL,
    p95_latency_ms REAL NOT NULL,
    p99_latency_ms REAL NOT NULL,
    passed_thresholds INTEGER NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    executed_at_iso TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)
);

CREATE INDEX IF NOT EXISTS idx_bench_reports_device_name ON benchmark_execution_reports (device_id, benchmark_name);
CREATE INDEX IF NOT EXISTS idx_bench_reports_executed_at ON benchmark_execution_reports (executed_at_iso DESC);
CREATE INDEX IF NOT EXISTS idx_bench_reports_passed ON benchmark_execution_reports (passed_thresholds);

-- High-performance composite seek indices for state-query engines and timeline aggregations
CREATE INDEX IF NOT EXISTS idx_sys_events_composite_seek 
ON system_events (device_id, event_type, timestamp_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_proc_lifecycle_composite_seek 
ON process_lifecycle_events (device_id, event_type, start_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_file_lifecycle_composite_seek 
ON file_lifecycle_events (device_id, event_type, observed_at_epoch_ms DESC);

CREATE INDEX IF NOT EXISTS idx_missing_detections_composite_seek 
ON missing_event_detections (device_id, detection_reason, inferred_epoch_ms DESC);

-- DOWN
DROP INDEX IF EXISTS idx_missing_detections_composite_seek;
DROP INDEX IF EXISTS idx_file_lifecycle_composite_seek;
DROP INDEX IF EXISTS idx_proc_lifecycle_composite_seek;
DROP INDEX IF EXISTS idx_sys_events_composite_seek;
DROP INDEX IF EXISTS idx_bench_reports_passed;
DROP INDEX IF EXISTS idx_bench_reports_executed_at;
DROP INDEX IF EXISTS idx_bench_reports_device_name;
DROP TABLE IF EXISTS benchmark_execution_reports;
