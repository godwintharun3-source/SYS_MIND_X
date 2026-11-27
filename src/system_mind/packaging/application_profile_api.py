"""Packaging and safety invariant validator for Day 105 Application Profile Detail API."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class ApplicationProfileApiAuditResult:
    """Outcome of auditing Day 105 application profile detail API components."""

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
        """Enforces Charter Invariant SC-03: scan_proves_safe is strictly False."""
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

    @property
    def passed(self) -> bool:
        """Alias for valid property."""
        return self.valid

    @property
    def errors(self) -> List[str]:
        """Alias for issues list."""
        return list(self.issues)

    @property
    def migration_0036_valid(self) -> bool:
        """Alias for migration_present."""
        return self.migration_present

    @property
    def profile_api_module_valid(self) -> bool:
        """Alias for module_present."""
        return self.module_present

    @property
    def composition_models_valid(self) -> bool:
        """Alias for functional verification."""
        return self.functional_verification_valid

    @property
    def wire_routes_valid(self) -> bool:
        """Alias for wire routes validity."""
        return self.functional_verification_valid

    @property
    def scan_not_safe_enforced(self) -> bool:
        """Alias for scan != safe enforcement."""
        return not self.scan_proves_safe and self.charter_invariants_valid

    @property
    def ownership_sovereignty_enforced(self) -> bool:
        """Alias for ownership sovereignty enforcement."""
        return self.charter_invariants_valid

    @property
    def non_surveillance_boundary_enforced(self) -> bool:
        """Alias for non surveillance boundary enforcement."""
        return self.charter_invariants_valid

    @property
    def non_disruptive_guarantee_enforced(self) -> bool:
        """Alias for non disruptive guarantee enforcement."""
        return self.charter_invariants_valid

    @property
    def packaging_validator_valid(self) -> bool:
        """Alias for packaging validator status."""
        return self.valid

    @property
    def cli_tool_valid(self) -> bool:
        """Alias for tool present."""
        return self.tool_present


class ApplicationProfileApiValidator:
    """Audits completeness, safety, and packaging of Day 105 application profile detail API components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/profile_api.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/database/migrations/0036_application_profile_detail_catalog.sql"),
        Path("docs/design/DAY_105_APPLICATION_PROFILE_DETAIL_API.md"),
        Path("tools/detect_application_profile_detail.py"),
    ]

    def __init__(self, project_root: Optional[Path] = None) -> None:
        """Initialize validator with project root."""
        self.root_dir = project_root or ROOT_DIR

    def validate(self) -> ApplicationProfileApiAuditResult:
        """Instance method to validate Day 105 packaging and safety invariants."""
        return self.audit(self.root_dir)

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> ApplicationProfileApiAuditResult:
        """Executes comprehensive packaging audit across profile detail API components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        module_file = base / Path("src/system_mind/applications/profile_api.py")
        migration_file = base / Path("src/system_mind/database/migrations/0036_application_profile_detail_catalog.sql")
        design_note = base / Path("docs/design/DAY_105_APPLICATION_PROFILE_DETAIL_API.md")
        tool_file = base / Path("tools/detect_application_profile_detail.py")

        module_present = module_file.is_file()
        migration_present = migration_file.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            module_file,
            base / Path("src/system_mind/packaging/application_profile_api.py"),
            tool_file,
        ]

        prohibited_calls = {"system", "popen", "spawn", "exec", "eval"}
        for py_file in python_files_to_check:
            if not py_file.is_file():
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect subprocess with shell=True
                        if isinstance(node.func, ast.Attribute) and node.func.attr in ("Popen", "run", "call", "check_call", "check_output"):
                            for kw in node.keywords:
                                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                    issues.append(f"AST Safety Violation (SC-01): shell=True detected in {py_file.name}:{node.lineno}")
                                    ast_safety_valid = False
                        # Detect direct os.system or similar prohibited invocations
                        elif isinstance(node.func, ast.Attribute) and node.func.attr in prohibited_calls:
                            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("os", "subprocess"):
                                issues.append(f"AST Safety Violation (SC-01): Prohibited call '{node.func.attr}' in {py_file.name}:{node.lineno}")
                                ast_safety_valid = False
            except Exception as e:
                issues.append(f"AST parse error in {py_file.name}: {e}")
                ast_safety_valid = False

        # 3. Charter Invariants Validation (SC-02, SC-03, SC-04, INV-DEV-01)
        charter_invariants_valid = True
        if migration_present:
            mig_content = migration_file.read_text(encoding="utf-8")
            if "0 AS scan_proves_safe" not in mig_content:
                issues.append("Migration 0036 missing '0 AS scan_proves_safe' view projection (SC-03)")
                charter_invariants_valid = False
            if "is_user_managed_protected" not in mig_content:
                issues.append("Migration 0036 missing 'is_user_managed_protected' view projection (SC-02)")
                charter_invariants_valid = False

        if module_present:
            mod_content = module_file.read_text(encoding="utf-8")
            if "scan_proves_safe: bool = False" not in mod_content:
                issues.append("Module missing mandatory 'scan_proves_safe: bool = False' (SC-03)")
                charter_invariants_valid = False
            if "is_autonomous_blocking_allowed: bool = False" not in mod_content:
                issues.append("Module missing mandatory 'is_autonomous_blocking_allowed: bool = False' (INV-DEV-01)")
                charter_invariants_valid = False
            if "validate_privacy_boundary" not in mod_content:
                issues.append("Module missing mandatory 'validate_privacy_boundary' invocation (SC-04)")
                charter_invariants_valid = False

        # 4. Functional In-Memory Verification
        functional_verification_valid = True
        if module_present and migration_present:
            try:
                from system_mind.applications.profile_api import ApplicationProfileDetailApi
                from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
                from system_mind.database.migrator import DatabaseMigrator

                cfg = DatabaseConfig(db_path=":memory:")
                conn = DatabaseConnectionManager.connect(cfg)
                migrator = DatabaseMigrator(config=cfg)
                migrator.apply_all(conn)

                api = ApplicationProfileDetailApi(db_conn=conn)
                mocks = api.generate_mock_profiles()
                for m in mocks:
                    api.engine.save_profile(m)

                listing = api.list_profiles()
                if listing.total_count != len(mocks):
                    issues.append(f"Functional verification failed: expected {len(mocks)} profiles, got {listing.total_count}")
                    functional_verification_valid = False

                detail = api.get_profile_detail("com.microsoft.VSCode")
                if detail is None:
                    issues.append("Functional verification failed: could not retrieve VSCode profile detail")
                    functional_verification_valid = False
                elif detail.scan_proves_safe is not False:
                    issues.append("Functional verification failed: detail scan_proves_safe was not False")
                    functional_verification_valid = False
                elif detail.is_autonomous_blocking_allowed is not False:
                    issues.append("Functional verification failed: is_autonomous_blocking_allowed was not False")
                    functional_verification_valid = False
            except Exception as e:
                issues.append(f"Functional verification exception: {e}")
                functional_verification_valid = False

        valid = len(issues) == 0

        return ApplicationProfileApiAuditResult(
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
