"""Packaging and safety invariant validator for Day 078 File Creation and Modification Tracking from Monitored Roots."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class FileLifecycleAuditResult:
    """Outcome of auditing Day 078 file creation and modification tracking components and invariants."""

    valid: bool
    issues: tuple[str, ...]
    file_lifecycle_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_lifecycle_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class FileLifecycleValidator:
    """Audits the completeness, safety, and packaging of Day 078 file lifecycle tracking."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0013_file_lifecycle_events.sql"),
        Path("src/system_mind/twin/file_lifecycle.py"),
        Path("docs/design/DAY_078_FILE_CREATION_AND_MODIFICATION_TRACKING.md"),
        Path("tools/detect_file_lifecycle.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> FileLifecycleAuditResult:
        """Executes comprehensive packaging audit across file lifecycle tracking components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0013_file_lifecycle_events.sql"
        )
        module_file = base / "src/system_mind/twin/file_lifecycle.py"
        design_file = (
            base / "docs/design/DAY_078_FILE_CREATION_AND_MODIFICATION_TRACKING.md"
        )
        tool_file = base / "tools/detect_file_lifecycle.py"

        migration_present = migration_file.is_file()
        file_lifecycle_present = module_file.is_file()
        design_note_present = design_file.is_file()
        tool_present = tool_file.is_file()

        for req in cls.REQUIRED_FILES:
            if not (base / req).is_file():
                issues.append(f"Missing required file: {req}")

        # Check migration file content
        if migration_present:
            content = migration_file.read_text(encoding="utf-8")
            if "-- UP" not in content or "-- DOWN" not in content:
                issues.append(
                    "Migration 0013 must contain both '-- UP' and '-- DOWN' markers."
                )
            if "file_lifecycle_events" not in content:
                issues.append(
                    "Migration 0013 must create table file_lifecycle_events."
                )
            if (
                "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)"
                not in content
            ):
                issues.append(
                    "Migration 0013 must enforce CHECK (scan_proves_safe = 0)."
                )

        # AST Safety Check on Python files (SC-01: Zero ambient shell authority)
        ast_safety_valid = True
        python_files = [module_file, tool_file]
        for pf in python_files:
            if pf.is_file():
                try:
                    tree = ast.parse(pf.read_text(encoding="utf-8"))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            if isinstance(node.func, ast.Attribute):
                                if (
                                    isinstance(node.func.value, ast.Name)
                                    and node.func.value.id == "os"
                                ):
                                    if node.func.attr in ("system", "popen"):
                                        issues.append(
                                            f"Forbidden call to os.{node.func.attr} in {pf.name}"
                                        )
                                        ast_safety_valid = False
                            for kw in node.keywords:
                                if (
                                    kw.arg == "shell"
                                    and isinstance(kw.value, ast.Constant)
                                    and kw.value.value is True
                                ):
                                    issues.append(f"Forbidden shell=True in {pf.name}")
                                    ast_safety_valid = False
                except Exception as e:
                    issues.append(f"Failed to parse AST of {pf.name}: {e}")
                    ast_safety_valid = False

        # Invariant checks on runtime models (SC-03: scan_proves_safe = False)
        charter_invariants_valid = True
        try:
            from system_mind.core.types import ComponentOwnership
            from system_mind.files.models import FileCategory, FileTrustState
            from system_mind.twin.identity import StableEntityIdGenerator
            from system_mind.twin.file_lifecycle import (
                FileDetectionSource,
                FileLifecycleEvent,
                FileLifecycleEventType,
                MonitoredRootConfig,
            )

            test_urn = StableEntityIdGenerator.generate_file_urn(
                device_id="dev-test-01",
                volume_id="root",
                canonical_path="/Applications/TestApp.app",
            )
            ev = FileLifecycleEvent(
                event_id="fevt_test_01",
                device_id="dev-test-01",
                entity_urn=test_urn.urn,
                event_type=FileLifecycleEventType.FILE_CREATED,
                canonical_path="/Applications/TestApp.app",
                monitored_root="/Applications",
                file_name="TestApp.app",
                file_size_bytes=1024,
                sha256_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                file_category=FileCategory.EXECUTABLE_BINARY,
                trust_state=FileTrustState.UNTRUSTED_UNKNOWN,
                ownership=ComponentOwnership.USER_MANAGED,
                detection_source=FileDetectionSource.DIRECTORY_POLLING,
                observed_at_iso="2026-11-19T10:00:00Z",
                observed_at_epoch_ms=1700000000000,
                created_epoch_ms=1700000000000,
                scan_proves_safe=False,
            )
            if ev.scan_proves_safe is not False:
                issues.append("FileLifecycleEvent allowed scan_proves_safe=True.")
                charter_invariants_valid = False

            # Test that scan_proves_safe=True raises ValueError
            try:
                FileLifecycleEvent(
                    event_id="fevt_test_02",
                    device_id="dev-test-01",
                    entity_urn=test_urn.urn,
                    event_type=FileLifecycleEventType.FILE_CREATED,
                    canonical_path="/Applications/TestApp.app",
                    monitored_root="/Applications",
                    file_name="TestApp.app",
                    scan_proves_safe=True,  # type: ignore[arg-type]
                )
                issues.append("FileLifecycleEvent failed to reject scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correct behavior

            # MonitoredRootConfig invariant check
            root_cfg = MonitoredRootConfig(
                root_path="/Applications",
                description="User and System Applications",
                scan_proves_safe=False,
            )
            if root_cfg.scan_proves_safe is not False:
                issues.append("MonitoredRootConfig allowed scan_proves_safe=True.")
                charter_invariants_valid = False

        except Exception as e:
            issues.append(f"Failed charter invariants check: {e}")
            charter_invariants_valid = False

        # Functional check on lifecycle tracker and database schema
        functional_lifecycle_valid = True
        try:
            from system_mind.twin.file_lifecycle import (
                FileLifecycleManager,
                FileLifecycleTracker,
            )

            prev_files = [
                {"path": "/Applications/Safari.app", "size_bytes": 50000, "sha256": "hash_safari_1"},
                {"path": "/Applications/OldTool.app", "size_bytes": 10000, "sha256": "hash_old_1"},
                {"path": "/Users/user/.ssh/id_rsa", "size_bytes": 3200, "sha256": "hash_secret"},  # Must be excluded!
            ]
            curr_files = [
                {"path": "/Applications/Safari.app", "size_bytes": 55000, "sha256": "hash_safari_2"},  # Modified
                {"path": "/Applications/NewTool.app", "size_bytes": 20000, "sha256": "hash_new_1"},   # Created
                {"path": "/Users/user/.ssh/id_rsa", "size_bytes": 3200, "sha256": "hash_secret"},      # Excluded
            ]

            diff = FileLifecycleTracker.diff_directory_snapshots(
                baseline_snapshot=prev_files,
                current_snapshot=curr_files,
                monitored_root="/Applications",
                device_id="dev-test-01",
                observed_at_epoch_ms=1700000010000,
            )

            # Check privacy exclusion: .ssh should not appear anywhere in diff
            for ev in diff.all_events:
                if ".ssh" in ev.canonical_path:
                    issues.append("Privacy perimeter breach: .ssh path appeared in file lifecycle diff.")
                    functional_lifecycle_valid = False

            # Should detect 1 created, 1 modified, 1 deleted
            if len(diff.created_events) != 1 or diff.created_events[0].file_name != "NewTool.app":
                issues.append("FileLifecycleTracker failed to detect creation of NewTool.app.")
                functional_lifecycle_valid = False
            if len(diff.modified_events) != 1 or diff.modified_events[0].file_name != "Safari.app":
                issues.append("FileLifecycleTracker failed to detect modification of Safari.app.")
                functional_lifecycle_valid = False
            if len(diff.deleted_events) != 1 or diff.deleted_events[0].file_name != "OldTool.app":
                issues.append("FileLifecycleTracker failed to detect deletion of OldTool.app.")
                functional_lifecycle_valid = False

            # In-memory SQLite migration test
            if migration_present:
                mem_conn = sqlite3.connect(":memory:")
                cur = mem_conn.cursor()
                up_sql = migration_file.read_text(encoding="utf-8").split("-- UP")[1].split("-- DOWN")[0]
                cur.executescript(up_sql)

                FileLifecycleManager.record_events(mem_conn, diff.all_events)
                retrieved = FileLifecycleManager.get_events(mem_conn, device_id="dev-test-01")
                if len(retrieved) != 3:
                    issues.append(f"FileLifecycleManager stored {len(retrieved)} events, expected 3.")
                    functional_lifecycle_valid = False

                # Point-in-time check at t=1700000010000
                active_files = FileLifecycleManager.get_files_at(
                    mem_conn,
                    target_epoch_ms=1700000010000,
                    monitored_root="/Applications",
                    device_id="dev-test-01",
                )
                active_names = [f["file_name"] for f in active_files]
                if "NewTool.app" not in active_names or "OldTool.app" in active_names:
                    issues.append(f"Point-in-time active files incorrect: {active_names}")
                    functional_lifecycle_valid = False

                mem_conn.close()

        except Exception as e:
            issues.append(f"Functional file lifecycle check failed: {e}")
            functional_lifecycle_valid = False

        valid = (
            len(issues) == 0
            and migration_present
            and file_lifecycle_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_lifecycle_valid
        )

        return FileLifecycleAuditResult(
            valid=valid,
            issues=tuple(issues),
            file_lifecycle_present=file_lifecycle_present,
            design_note_present=design_note_present,
            migration_present=migration_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_lifecycle_valid=functional_lifecycle_valid,
            scan_proves_safe=False,
        )
