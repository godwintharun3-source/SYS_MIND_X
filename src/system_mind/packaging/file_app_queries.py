"""Packaging and safety invariant validator for Day 083 File-to-Application Relationship Queries."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class FileAppQueriesAuditResult:
    """Outcome of auditing Day 083 file-to-application relationship queries and invariants."""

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


class FileAppQueriesValidator:
    """Audits the completeness, safety, and packaging of Day 083 file-application queries."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0018_file_application_relationship_views_and_indices.sql"),
        Path("src/system_mind/twin/file_app_queries.py"),
        Path("docs/design/DAY_083_FILE_TO_APPLICATION_RELATIONSHIP_QUERIES.md"),
        Path("tools/detect_file_app_queries.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> FileAppQueriesAuditResult:
        """Executes comprehensive packaging audit across file-application query components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0018_file_application_relationship_views_and_indices.sql"
        )
        module_file = base / "src/system_mind/twin/file_app_queries.py"
        design_file = (
            base / "docs/design/DAY_083_FILE_TO_APPLICATION_RELATIONSHIP_QUERIES.md"
        )
        tool_file = base / "tools/detect_file_app_queries.py"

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
                issues.append("Migration 0018 missing scan_proves_safe in views.")
            if "v_file_application_mutations" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0018 missing v_file_application_mutations view.")
            if "-- DOWN" not in sql_text or "DROP VIEW" not in sql_text:
                charter_invariants_valid = False
                issues.append("Migration 0018 missing complete DOWN migration rollback statements.")

        # Functional query engine verification in in-memory SQLite
        functional_queries_valid = True
        if migration_present and query_module_present:
            try:
                conn = sqlite3.connect(":memory:")
                # Apply all prerequisite migrations (0001 to 0018)
                mig_dir = base / "src/system_mind/database/migrations"
                for mig_num in range(1, 19):
                    matching = list(mig_dir.glob(f"{mig_num:04d}_*.sql"))
                    if matching:
                        sql_content = matching[0].read_text(encoding="utf-8")
                        up_part = sql_content.split("-- DOWN")[0]
                        conn.executescript(up_part)

                from system_mind.twin.file_app_queries import FileAppQueryEngine

                engine = FileAppQueryEngine(conn)

                # Seed sample application, process, and file lifecycle event
                now_ms = 1700000000000
                conn.execute(
                    """
                    INSERT INTO application_entities (
                        entity_urn, device_id, bundle_id, app_name, version, install_path, ownership,
                        code_signature_json, observed_at, provenance_source, scan_proves_safe
                    ) VALUES (
                        'urn:systemmind:app:test-editor', 'dev-1', 'com.test.editor', 'Test Editor', '1.0.0',
                        '/Applications/Test Editor.app', 'USER_MANAGED', '{}', '2026-11-19T00:00:00Z', 'app_test', 0
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO process_lifecycle_events (
                        event_id, device_id, entity_urn, event_type, pid, ppid, process_name, binary_path,
                        command_line, user_name, uid, start_epoch_ms, exit_epoch_ms, exit_code, exit_status,
                        runtime_ms, ownership, detection_source, observed_at_iso, observed_at_epoch_ms,
                        parent_entity_urn, app_entity_urn, metadata_json, scan_proves_safe
                    ) VALUES (
                        'proc-ev-1', 'dev-1', 'urn:systemmind:proc:dev-1:100:1000', 'PROCESS_SPAWNED', 1000, 1,
                        'TestEditor', '/Applications/Test Editor.app/Contents/MacOS/TestEditor', '', 'user', 501,
                        ?, NULL, NULL, 'UNKNOWN', NULL, 'USER_MANAGED', 'audit_test', '2026-11-19T00:00:00Z', ?,
                        NULL, 'urn:systemmind:app:test-editor', '{}', 0
                    )
                    """,
                    (now_ms, now_ms),
                )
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
                        '/Users/Shared/test_doc.txt', NULL, '/Users/Shared', 'vol-1', 'test_doc.txt',
                        1024, 'a' * 64, 'text/plain', 'PASSIVE_DOCUMENT_DATA', 'USER_ATTESTED',
                        'USER_MANAGED', 0, 0, 0, 1000, 'urn:systemmind:proc:dev-1:100:1000', 'user',
                        'fsevents', '2026-11-19T00:00:00Z', ?, ?, NULL, '{}', 0
                    )
                    """,
                    (now_ms + 1000, now_ms + 1000),
                )
                conn.commit()

                # Verify query methods
                bindings = engine.query_files_modified_by_application("urn:systemmind:app:test-editor", "dev-1")
                if len(bindings) != 1 or bindings[0].canonical_path != "/Users/Shared/test_doc.txt":
                    functional_queries_valid = False
                    issues.append("Functional query: query_files_modified_by_application failed to return seeded file.")

                file_app = engine.query_application_for_file("/Users/Shared/test_doc.txt", "dev-1")
                if not file_app or file_app.app_name != "Test Editor":
                    functional_queries_valid = False
                    issues.append("Functional query: query_application_for_file failed to resolve app.")

                footprint = engine.query_application_file_footprint("dev-1")
                if len(footprint) != 1 or footprint[0].total_files_mutated != 1 or footprint[0].total_bytes_written != 1024:
                    functional_queries_valid = False
                    issues.append("Functional query: query_application_file_footprint failed aggregation.")

                hist = engine.query_file_app_state_at(now_ms + 1500, "dev-1")
                if len(hist) != 1 or hist[0].canonical_path != "/Users/Shared/test_doc.txt":
                    functional_queries_valid = False
                    issues.append("Functional query: query_file_app_state_at failed historical reconstruction.")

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

        return FileAppQueriesAuditResult(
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
