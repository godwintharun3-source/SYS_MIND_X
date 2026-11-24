"""Packaging and safety invariant validator for Day 084 Historical Timeline API and Filters."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class TimelineQueriesAuditResult:
    """Outcome of auditing Day 084 historical timeline API, queries, and invariants."""

    valid: bool
    issues: tuple[str, ...]
    query_module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_queries_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class TimelineQueriesValidator:
    """Audits the completeness, safety, and packaging of Day 084 historical timeline components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0019_historical_timeline_views_and_indices.sql"),
        Path("src/system_mind/twin/timeline.py"),
        Path("docs/design/DAY_084_HISTORICAL_TIMELINE_API_AND_FILTERS.md"),
        Path("tools/detect_historical_timeline.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> TimelineQueriesAuditResult:
        """Executes comprehensive packaging audit across historical timeline components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0019_historical_timeline_views_and_indices.sql"
        )
        module_file = base / "src/system_mind/twin/timeline.py"
        design_file = (
            base / "docs/design/DAY_084_HISTORICAL_TIMELINE_API_AND_FILTERS.md"
        )
        tool_file = base / "tools/detect_historical_timeline.py"

        migration_present = migration_file.is_file()
        if not migration_present:
            issues.append(f"Missing migration file: {migration_file.relative_to(base)}")

        query_module_present = module_file.is_file()
        if not query_module_present:
            issues.append(f"Missing query module: {module_file.relative_to(base)}")

        design_note_present = design_file.is_file()
        if not design_note_present:
            issues.append(f"Missing design note: {design_file.relative_to(base)}")

        tool_present = tool_file.is_file()
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file.relative_to(base)}")

        # AST Safety Check (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        for target in [module_file, tool_file]:
            if target.is_file():
                try:
                    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if node.func.attr in ("system", "popen", "spawn"):
                                    ast_safety_valid = False
                                    issues.append(
                                        f"Prohibited shell execution AST node '{node.func.attr}' in {target.name}"
                                    )
                except Exception as exc:
                    ast_safety_valid = False
                    issues.append(f"AST parse error in {target.name}: {exc}")

        # Charter Invariant Checks (SC-03 & views)
        charter_invariants_valid = True
        if migration_present:
            sql_text = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0019 missing scan_proves_safe in views.")
            if "v_historical_timeline" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0019 missing v_historical_timeline view.")
            if "-- DOWN" not in sql_text or "DROP VIEW" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0019 missing complete DOWN migration rollback statements.")

        # Functional query engine verification in in-memory SQLite
        functional_queries_valid = True
        if migration_present and query_module_present:
            try:
                conn = sqlite3.connect(":memory:")
                # Apply all prerequisite migrations (0001 to 0019)
                mig_dir = base / "src/system_mind/database/migrations"
                for mig_num in range(1, 20):
                    matching = list(mig_dir.glob(f"{mig_num:04d}_*.sql"))
                    if matching:
                        sql_content = matching[0].read_text(encoding="utf-8")
                        up_part = sql_content.split("-- DOWN")[0]
                        conn.executescript(up_part)

                from system_mind.twin.timeline import (
                    TimelineCategory,
                    TimelineFilter,
                    TimelineQueryEngine,
                )

                engine = TimelineQueryEngine(conn)
                now_ms = 1700000000000

                # Seed sample data across all 4 tables
                # 1. system_events
                conn.execute(
                    """
                    INSERT INTO system_events (
                        sequence_number, event_id, device_id, entity_urn, event_type,
                        timestamp_iso, timestamp_epoch_ms, correlation_id, causation_id,
                        prev_event_hash, payload_sha256, event_hash, payload_json,
                        metadata_json, component_ownership, scan_proves_safe
                    ) VALUES (
                        1, 'sys-ev-1', 'dev-1', 'urn:systemmind:host:dev-1', 'CONFIG_MUTATED',
                        '2026-11-20T00:00:00Z', ?, NULL, NULL,
                        '0000', '1111', '2222', '{"setting": "firewall_active"}',
                        '{}', 'SYSTEM_MANAGED', 0
                    )
                    """,
                    (now_ms,),
                )

                # 2. application_entities & application_lifecycle_events
                conn.execute(
                    """
                    INSERT INTO application_entities (
                        entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
                        code_signature_json, observed_at, provenance_source, scan_proves_safe
                    ) VALUES (
                        'urn:systemmind:app:test-app', 'dev-1', 'com.test.app', 'Test App', '1.0.0',
                        '/Applications/Test App.app', 'USER_MANAGED', '{}', '2026-11-20T00:00:00Z', 'app_test', 0
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO application_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, bundle_id, app_name, bundle_path,
                        version, previous_version, previous_path, ownership, detection_source,
                        observed_at_iso, observed_at_epoch_ms, code_signature_json, metadata_json, scan_proves_safe
                    ) VALUES (
                        'app-ev-1', 'dev-1', 'urn:systemmind:app:test-app', 'APPLICATION_INSTALLED',
                        'com.test.app', 'Test App', '/Applications/Test App.app', '1.0.0', NULL, NULL,
                        'USER_MANAGED', 'app_test', '2026-11-20T00:01:00Z', ?, '{}', '{}', 0
                    )
                    """,
                    (now_ms + 60000,),
                )

                # 3. process_lifecycle_events
                conn.execute(
                    """
                    INSERT INTO process_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
                        command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
                        runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
                        parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
                    ) VALUES (
                        'proc-ev-1', 'dev-1', 'urn:systemmind:proc:dev-1:100:1001', 'PROCESS_SPAWNED', 1001, 1,
                        'TestApp', '/Applications/Test App.app/Contents/MacOS/TestApp', '', 'user', 501,
                        ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 'audit_test', '2026-11-20T00:02:00Z', ?,
                        NULL, 'urn:systemmind:app:test-app', '{}', 0
                    )
                    """,
                    (now_ms + 120000, now_ms + 120000),
                )

                # 4. file_lifecycle_events
                conn.execute(
                    """
                    INSERT INTO file_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, canonical_path, previous_path,
                        monitored_root, volume_id, file_name, file_size_bytes, sha256_hash, mime_type,
                        file_category, trust_state, ownership, is_directory, is_symlink, is_quarantined,
                        originating_pid, originating_proc_urn, originating_user, detection_source,
                        observed_at_iso, observed_at_epoch_ms, created_epoch_ms, deleted_epoch_ms,
                        metadata_json, scan_proves_safe
                    ) VALUES (
                        'file-ev-1', 'dev-1', 'urn:systemmind:file:test-doc', 'FILE_CREATED',
                        '/Users/Shared/output.json', NULL, '/Users/Shared', 'vol-1', 'output.json',
                        512, 'a' * 64, 'application/json', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED',
                        'USER_MANAGED', 0, 0, 0, 1001, 'urn:systemmind:proc:dev-1:100:1001', 'user',
                        'fsevents', '2026-11-20T00:03:00Z', ?, ?, NULL, '{}', 0
                    )
                    """,
                    (now_ms + 180000, now_ms + 180000),
                )
                conn.commit()

                # Verify query methods
                # 1. query all events
                all_res = engine.query_timeline(TimelineFilter(limit=10))
                if all_res.total_count != 4 or len(all_res.events) != 4:
                    functional_queries_valid = False
                    issues.append(f"query_timeline returned {all_res.total_count} events; expected 4")

                # 2. category filter
                proc_res = engine.query_timeline(TimelineFilter(categories=[TimelineCategory.PROCESS]))
                if proc_res.total_count != 1 or proc_res.events[0].category != "PROCESS":
                    functional_queries_valid = False
                    issues.append("query_timeline category filter failed")

                # 3. application timeline
                app_res = engine.get_application_timeline("urn:systemmind:app:test-app")
                if app_res.total_count < 2:
                    functional_queries_valid = False
                    issues.append(f"get_application_timeline returned {app_res.total_count} events; expected >= 2")

                # 4. process timeline
                p_res = engine.get_process_timeline(1001)
                if p_res.total_count < 2:
                    functional_queries_valid = False
                    issues.append(f"get_process_timeline returned {p_res.total_count} events; expected >= 2")

                # 5. forensic incident window
                inc_res = engine.get_incident_window(center_epoch_ms=now_ms + 100000, window_ms=100000)
                if inc_res.total_count < 2:
                    functional_queries_valid = False
                    issues.append("get_incident_window returned unexpected count")

                # 6. statistics
                stats = engine.compute_timeline_statistics()
                if stats.total_events != 4 or len(stats.category_distribution) != 4:
                    functional_queries_valid = False
                    issues.append("compute_timeline_statistics returned unexpected counts")

                conn.close()
            except Exception as exc:
                functional_queries_valid = False
                issues.append(f"Functional query verification exception: {exc}")

        is_valid = (
            migration_present
            and query_module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_queries_valid
            and len(issues) == 0
        )

        return TimelineQueriesAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            query_module_present=query_module_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_queries_valid=functional_queries_valid,
            scan_proves_safe=False,
        )
