"""Packaging and safety invariant validator for Day 100 Application Permissions and Entitlements."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationPermissionAuditResult:
    """Outcome of auditing Day 100 application permission and entitlement components."""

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


class ApplicationPermissionValidator:
    """Audits completeness, safety, and packaging of Day 100 application permission components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/permission_recorder.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0031_application_permissions_and_entitlements.sql"),
        Path("docs/design/DAY_100_RECORD_PERMISSION_AND_ENTITLEMENT_INFORMATION.md"),
        Path("tools/detect_application_permissions.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationPermissionAuditResult:
        """Executes comprehensive packaging audit across permission and entitlement components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/permission_recorder.py")
        migration_file = base / Path("src/system_mind/database/migrations/0031_application_permissions_and_entitlements.sql")
        design_note = base / Path("docs/design/DAY_100_RECORD_PERMISSION_AND_ENTITLEMENT_INFORMATION.md")
        tool_file = base / Path("tools/detect_application_permissions.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/application_permissions.py"),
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

        # Check SC-03 in migration file: must have CHECK (scan_proves_safe = 0)
        if migration_present:
            migration_content = migration_file.read_text(encoding="utf-8")
            if "scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0)" not in migration_content:
                issues.append("Migration 0031 missing mandatory CHECK (scan_proves_safe = 0) constraint (SC-03).")
                charter_invariants_valid = False
            if "0 AS scan_proves_safe" not in migration_content and "0 as scan_proves_safe" not in migration_content:
                issues.append("Migration 0031 view missing mandatory 0 AS scan_proves_safe column (SC-03).")
                charter_invariants_valid = False

        # 4. Functional Verification
        functional_verification_valid = True
        try:
            from system_mind.applications.permission_recorder import (
                ApplicationPermissionEntry,
                ApplicationPermissionRecorder,
                AuthorizationStatus,
                PermissionCategory,
                PermissionType,
                validate_privacy_boundary,
            )

            # Test privacy boundary rejection
            try:
                validate_privacy_boundary(Path.home() / "Documents" / "Secret.docx")
                issues.append("Privacy boundary failed to reject ~/Documents (SC-04).")
                functional_verification_valid = False
            except ValueError:
                pass  # expected

            # Test classification
            entry = ApplicationPermissionRecorder.classify_entitlement(
                entitlement_key="com.apple.security.app-sandbox",
                profile_urn="urn:app:test:profile",
                app_id="com.test.app",
            )
            if entry.category != PermissionCategory.SANDBOX or entry.risk_weight != 0.0:
                issues.append(f"Entitlement classification mismatch: got {entry.category}")
                functional_verification_valid = False

            # Test hardened runtime exception classification
            hr_entry = ApplicationPermissionRecorder.classify_entitlement(
                entitlement_key="com.apple.security.cs.disable-library-validation",
                profile_urn="urn:app:test:profile",
                app_id="com.test.app",
            )
            if not hr_entry.is_hardened_runtime_exception or hr_entry.risk_weight < 8.0:
                issues.append("Hardened runtime exception classification failure.")
                functional_verification_valid = False

            # Test ownership sovereignty protection (SC-02)
            prot = ApplicationPermissionRecorder.evaluate_permission_protection(
                profile_urn="urn:app:test:profile",
                ownership="USER_MANAGED",
            )
            if prot["is_autonomous_mutation_allowed"] is not False or not prot["is_user_managed_protected"]:
                issues.append("Permission protection evaluation failed SC-02 requirements.")
                functional_verification_valid = False

            # Test in-memory DB persistence
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            if migration_present:
                conn.execute("PRAGMA foreign_keys = OFF;")
                # Execute migration 0031 UP section
                up_sql = migration_content.split("-- DOWN")[0].replace("-- UP", "")
                conn.executescript(up_sql)

                ApplicationPermissionRecorder.save_permission_entries([entry, hr_entry], conn)
                retrieved = ApplicationPermissionRecorder.get_application_permissions(
                    profile_urn="urn:app:test:profile",
                    db_conn=conn,
                )
                if len(retrieved) != 2:
                    issues.append(f"Database roundtrip failed: expected 2 entries, got {len(retrieved)}")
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

        return ApplicationPermissionAuditResult(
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
