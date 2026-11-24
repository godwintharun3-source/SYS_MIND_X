"""Packaging and safety invariant validator for Day 089 Digital Twin Consistency Report."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class TwinConsistencyAuditResult:
    """Outcome of auditing Day 089 digital-twin consistency reporting components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    migration_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class TwinConsistencyPackagingValidator:
    """Audits completeness, safety, and packaging of Day 089 digital twin consistency components."""

    REQUIRED_FILES = [
        Path("src/system_mind/database/migrations/0024_digital_twin_consistency_reports.sql"),
        Path("src/system_mind/twin/consistency.py"),
        Path("docs/design/DAY_089_DIGITAL_TWIN_CONSISTENCY_REPORT.md"),
        Path("tools/generate_twin_consistency_report.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> TwinConsistencyAuditResult:
        """Executes comprehensive packaging audit across digital twin consistency components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        migration_file = (
            base / "src/system_mind/database/migrations/0024_digital_twin_consistency_reports.sql"
        )
        module_file = base / "src/system_mind/twin/consistency.py"
        design_file = (
            base / "docs/design/DAY_089_DIGITAL_TWIN_CONSISTENCY_REPORT.md"
        )
        tool_file = base / "tools/generate_twin_consistency_report.py"

        mig_present = migration_file.is_file()
        mod_present = module_file.is_file()
        des_present = design_file.is_file()
        tool_present = tool_file.is_file()

        if not mig_present:
            issues.append(f"Missing migration file: {migration_file}")
        if not mod_present:
            issues.append(f"Missing domain module file: {module_file}")
        if not des_present:
            issues.append(f"Missing design note: {design_file}")
        if not tool_present:
            issues.append(f"Missing CLI tool: {tool_file}")

        # AST Safety analysis on module and tool
        ast_valid = True
        for f in (module_file, tool_file):
            if f.is_file():
                try:
                    tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Call):
                            func = node.func
                            if isinstance(func, ast.Attribute):
                                if (
                                    func.attr == "system"
                                    and isinstance(func.value, ast.Name)
                                    and func.value.id == "os"
                                ):
                                    ast_valid = False
                                    issues.append(f"Prohibited os.system call detected in {f.name}")
                            for kw in node.keywords:
                                if (
                                    kw.arg == "shell"
                                    and isinstance(kw.value, ast.Constant)
                                    and kw.value.value is True
                                ):
                                    ast_valid = False
                                    issues.append(f"Prohibited shell=True detected in {f.name}")
                except Exception as e:
                    ast_valid = False
                    issues.append(f"AST parsing error in {f.name}: {e}")

        # Charter invariant checks in migration and code
        charter_valid = True
        if mig_present:
            sql = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" not in sql:
                charter_valid = False
                issues.append("Migration 0024 missing strict scan_proves_safe check constraint")
            if "consistency_check_reports" not in sql:
                charter_valid = False
                issues.append("Migration 0024 missing required consistency_check_reports table")
            if "consistency_issue_records" not in sql:
                charter_valid = False
                issues.append("Migration 0024 missing required consistency_issue_records table")

        # Functional verification
        func_valid = False
        if mig_present and mod_present:
            try:
                conn = sqlite3.connect(":memory:")
                mig_dir = base / "src/system_mind/database/migrations"
                for mig in sorted(mig_dir.glob("*.sql")):
                    raw_sql = mig.read_text(encoding="utf-8")
                    up_sql = raw_sql.split("-- DOWN")[0].replace("-- UP", "")
                    conn.executescript(up_sql)

                from system_mind.twin.consistency import (
                    ConsistencyReportConfig,
                    DigitalTwinConsistencyEngine,
                )
                from system_mind.twin.graph import DigitalTwinGraph

                graph = DigitalTwinGraph()
                engine = DigitalTwinConsistencyEngine(
                    conn=conn, graph=graph, device_id="audit-consistency-device"
                )

                # 1. Clean report generation
                report = engine.generate_consistency_report(
                    config=ConsistencyReportConfig(device_id="audit-consistency-device"),
                    persist=True,
                )
                assert report.overall_healthy is True
                assert report.total_checks >= 6
                assert report.failed_checks == 0
                assert report.critical_issues_count == 0
                assert report.high_issues_count == 0
                assert report.scan_proves_safe is False

                # 2. Markdown formatting check
                md = engine.format_markdown_report(report)
                assert "# SYSTEM MIND X — Digital Twin Consistency Report" in md
                assert "HEALTHY" in md

                func_valid = True
                conn.close()
            except Exception as e:
                issues.append(f"Functional verification failed: {e}")

        is_valid = bool(
            mig_present
            and mod_present
            and des_present
            and tool_present
            and ast_valid
            and charter_valid
            and func_valid
            and not issues
        )

        return TwinConsistencyAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            module_present=mod_present,
            design_note_present=des_present,
            migration_present=mig_present,
            tool_present=tool_present,
            ast_safety_valid=ast_valid,
            charter_invariants_valid=charter_valid,
            functional_verification_valid=func_valid,
            scan_proves_safe=False,
        )
