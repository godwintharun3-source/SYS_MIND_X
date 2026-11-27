"""Packaging and safety invariant validator for Day 112 Documentation Ingestion."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class DocumentationIngestionAuditResult:
    """Outcome of auditing Day 112 documentation ingestion modules, migration 0039, CLI, and invariants."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    migration_present: bool
    design_note_present: bool
    tool_present: bool
    tests_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def passed(self) -> bool:
        return self.valid

    @property
    def errors(self) -> List[str]:
        return list(self.issues)


class DocumentationIngestionValidator:
    """Audits Day 112 file completeness, migration 0039 reversibility, AST SC-01, and SC-02/03/04."""

    REQUIRED_FILES = [
        Path("docs/design/DAY_112_DOCUMENTATION_INGESTION_WITH_SOURCE_AND_VERSION_METADATA.md"),
        Path("src/system_mind/knowledge/ingestion.py"),
        Path("src/system_mind/database/migrations/0039_documentation_ingestion_catalog.sql"),
        Path("src/system_mind/packaging/documentation_ingestion.py"),
        Path("tools/detect_documentation_ingestion.py"),
        Path("tests/test_documentation_ingestion.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> DocumentationIngestionAuditResult:
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> DocumentationIngestionAuditResult:
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        for rel in cls.REQUIRED_FILES:
            if not (base / rel).is_file():
                issues.append(f"Missing required Day 112 file: {rel}")

        module_present = (base / "src/system_mind/knowledge/ingestion.py").is_file()
        mig_path = base / "src/system_mind/database/migrations/0039_documentation_ingestion_catalog.sql"
        migration_present = mig_path.is_file()
        design_note_present = (
            base / "docs/design/DAY_112_DOCUMENTATION_INGESTION_WITH_SOURCE_AND_VERSION_METADATA.md"
        ).is_file()
        tool_present = (base / "tools/detect_documentation_ingestion.py").is_file()
        tests_present = (base / "tests/test_documentation_ingestion.py").is_file()

        if migration_present:
            sql_text = mig_path.read_text(encoding="utf-8")
            if "-- UP" not in sql_text or "-- DOWN" not in sql_text:
                issues.append("Migration 0039 missing reversible -- UP / -- DOWN markers.")
            for chk in ("CHECK (scan_proves_safe = 0)", "CHECK (can_bypass_policy_gate = 0)", "CHECK (is_executable = 0)"):
                if chk not in sql_text:
                    issues.append(f"Migration 0039 missing {chk}.")

        ast_safety_valid = True
        for rel_py in (
            Path("src/system_mind/knowledge/ingestion.py"),
            Path("src/system_mind/packaging/documentation_ingestion.py"),
            Path("tools/detect_documentation_ingestion.py"),
        ):
            py_file = base / rel_py
            if not py_file.is_file():
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(f"AST Safety Violation (SC-01): shell=True in {rel_py}:{node.lineno}")
                                    ast_safety_valid = False
                        elif node.func.attr in ("system", "popen", "spawn", "exec", "eval"):
                            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                                issues.append(
                                    f"AST Safety Violation (SC-01): prohibited '{node.func.attr}' in {rel_py}:{node.lineno}"
                                )
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parse error in {rel_py}: {exc}")
                ast_safety_valid = False

        charter_invariants_valid = True
        if base == ROOT_DIR:
            try:
                from system_mind.knowledge.ingestion import (
                    DocumentationSourceMetadata,
                    DocumentIngestionStatus,
                )
                from system_mind.knowledge.trust_policy import (
                    KnowledgeContentFormat,
                    KnowledgeSourceKind,
                    KnowledgeTrustLevel,
                )

                try:
                    DocumentationSourceMetadata(
                        source_id="bad",
                        source_uri="https://developer.apple.com/docs",
                        source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
                        claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
                        content_format=KnowledgeContentFormat.MARKDOWN,
                        scan_proves_safe=True,
                    )
                    issues.append("SC-03 Failure: DocumentationSourceMetadata allowed scan_proves_safe=True.")
                    charter_invariants_valid = False
                except ValueError:
                    pass
                _ = DocumentIngestionStatus.INGESTED
            except Exception as exc:
                issues.append(f"Charter self-check failed: {exc}")
                charter_invariants_valid = False

        return DocumentationIngestionAuditResult(
            valid=len(issues) == 0,
            issues=tuple(issues),
            module_present=module_present,
            migration_present=migration_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            tests_present=tests_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            scan_proves_safe=False,
        )
