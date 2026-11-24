"""Packaging and safety invariant validator for Day 101 Application Purpose Classification."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationPurposeAuditResult:
    """Outcome of auditing Day 101 application purpose classification components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    migration_present: bool
    design_note_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def is_valid(self) -> bool:
        """Alias for valid property."""
        return self.valid

    @property
    def cli_tool_present(self) -> bool:
        """Alias for tool_present property."""
        return self.tool_present

    @property
    def ast_safety_passed(self) -> bool:
        """Alias for ast_safety_valid property."""
        return self.ast_safety_valid

    @property
    def charter_invariants_passed(self) -> bool:
        """Alias for charter_invariants_valid property."""
        return self.charter_invariants_valid

    @property
    def functional_verification_passed(self) -> bool:
        """Alias for functional_verification_valid property."""
        return self.functional_verification_valid


class ApplicationPurposeValidator:
    """Audits completeness, safety, and packaging of Day 101 application purpose components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/purpose_classifier.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0032_application_purpose_classifications.sql"),
        Path("docs/design/DAY_101_CREATE_APPLICATION_PURPOSE_CLASSIFICATION.md"),
        Path("tools/detect_application_purpose.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationPurposeAuditResult:
        """Executes comprehensive packaging audit across application purpose components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/purpose_classifier.py")
        migration_file = base / Path("src/system_mind/database/migrations/0032_application_purpose_classifications.sql")
        design_note = base / Path("docs/design/DAY_101_CREATE_APPLICATION_PURPOSE_CLASSIFICATION.md")
        tool_file = base / Path("tools/detect_application_purpose.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/application_purpose.py"),
            tool_file,
        ]

        for p_file in python_files_to_check:
            if not p_file.is_file():
                continue
            try:
                tree = ast.parse(p_file.read_text(encoding="utf-8"), filename=str(p_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect os.system, subprocess.run(..., shell=True)
                        if isinstance(node.func, ast.Attribute):
                            if node.func.attr == "system" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                                issues.append(f"AST Safety Violation (SC-01): os.system call detected in {p_file.name}:{node.lineno}")
                                ast_safety_valid = False
                            if node.func.attr in ("run", "Popen", "check_output", "call") and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                                for kw in node.keywords:
                                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                        issues.append(f"AST Safety Violation (SC-01): shell=True detected in {p_file.name}:{node.lineno}")
                                        ast_safety_valid = False
            except Exception as exc:
                issues.append(f"Failed to parse AST for {p_file.name}: {exc}")
                ast_safety_valid = False

        # 3. Charter Invariants Verification
        charter_invariants_valid = True

        if migration_present:
            migration_content = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" not in migration_content:
                issues.append("Migration 0032 missing mandatory CHECK (scan_proves_safe = 0) constraint (SC-03).")
                charter_invariants_valid = False
            if "0 AS scan_proves_safe" not in migration_content and "0 as scan_proves_safe" not in migration_content:
                issues.append("Migration 0032 view missing mandatory 0 AS scan_proves_safe column (SC-03).")
                charter_invariants_valid = False
            if "is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0)" not in migration_content:
                issues.append("Migration 0032 missing mandatory is_autonomous_mutation_allowed = 0 constraint (SC-02).")
                charter_invariants_valid = False

        # 4. Functional Verification
        functional_verification_valid = True
        try:
            from system_mind.applications.models import (
                ApplicationProfile,
                ApplicationType,
                ComponentOwnership,
                InstallScope,
            )
            from system_mind.applications.purpose_classifier import (
                ApplicationPurposeClassifier,
                PurposeCategory,
                validate_privacy_boundary,
            )

            # Test privacy boundary rejection (SC-04)
            try:
                validate_privacy_boundary(str(Path.home() / "Documents" / "Secret.docx"))
                issues.append("Privacy boundary failed to reject ~/Documents (SC-04).")
                functional_verification_valid = False
            except ValueError:
                pass  # expected

            classifier = ApplicationPurposeClassifier()

            # Test deterministic classification
            profile = ApplicationProfile(
                app_id="com.microsoft.VSCode",
                display_name="Visual Studio Code",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Visual Studio Code.app",
                executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
                bundle_id="com.microsoft.VSCode",
                metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
                declared_entitlements=["com.apple.security.cs.allow-jit"],
            )

            cls_result = classifier.classify_profile(profile)
            if cls_result.primary_purpose != PurposeCategory.DEVELOPER_TOOL:
                issues.append(f"Classification mismatch for VS Code: got {cls_result.primary_purpose}")
                functional_verification_valid = False

            if not cls_result.evidence_labels:
                issues.append("Classification produced zero evidence labels (INV-PURPOSE-02).")
                functional_verification_valid = False

            # Test SC-02 sovereignty
            prot = classifier.evaluate_purpose_protection(profile)
            if not prot["is_user_managed_protected"] or prot["is_autonomous_mutation_allowed"] is not False:
                issues.append("Purpose protection evaluation failed SC-02 requirements.")
                functional_verification_valid = False

            # Test in-memory DB persistence
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            if migration_present:
                conn.execute("PRAGMA foreign_keys = OFF;")
                up_sql = migration_content.split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)

                classifier.save_classification(conn, cls_result)
                retrieved = classifier.get_classification(conn, profile.profile_urn)
                if not retrieved or retrieved.primary_purpose != PurposeCategory.DEVELOPER_TOOL:
                    issues.append("Database save/retrieve failed for purpose classification.")
                    functional_verification_valid = False

        except Exception as exc:
            issues.append(f"Functional verification encountered exception: {exc}")
            functional_verification_valid = False

        valid = (
            len(issues) == 0
            and module_present
            and migration_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
        )

        return ApplicationPurposeAuditResult(
            valid=valid,
            issues=tuple(issues),
            module_present=module_present,
            migration_present=migration_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
