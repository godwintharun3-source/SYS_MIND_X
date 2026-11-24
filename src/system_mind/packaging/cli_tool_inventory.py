"""Packaging and safety invariant validator for Day 093 Command-Line Tool Inventory."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class CliToolInventoryAuditResult:
    """Outcome of auditing Day 093 CLI tool inventory components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    privacy_boundary_valid: bool
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class CliToolInventoryValidator:
    """Audits completeness, safety, and packaging of Day 093 CLI tool inventory components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/cli_inventory.py"),
        Path("src/system_mind/applications/models.py"),
        Path("docs/design/DAY_093_INVENTORY_CLI_TOOLS_AND_PACKAGE_PROVENANCE.md"),
        Path("tools/detect_cli_tools.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> CliToolInventoryAuditResult:
        """Executes comprehensive packaging audit across CLI tool inventory components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        cli_module = base / Path("src/system_mind/applications/cli_inventory.py")
        design_note = base / Path("docs/design/DAY_093_INVENTORY_CLI_TOOLS_AND_PACKAGE_PROVENANCE.md")
        tool_file = base / Path("tools/detect_cli_tools.py")

        module_present = cli_module.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            cli_module,
            base / Path("src/system_mind/packaging/cli_tool_inventory.py"),
            tool_file,
        ]

        for py_path in python_files_to_check:
            if not py_path.is_file():
                continue
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect shell=True
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                issues.append(f"AST Safety Violation (SC-01): shell=True in {py_path}")
                                ast_safety_valid = False
                        # Detect os.system
                        if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                            if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                                issues.append(f"AST Safety Violation (SC-01): os.system in {py_path}")
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parsing error in {py_path}: {exc}")
                ast_safety_valid = False

        # 3. Charter Invariants Verification (SC-03 & SC-02)
        charter_invariants_valid = True
        try:
            from system_mind.applications.cli_inventory import (
                CliBinaryType,
                CliToolInventoryCollector,
                CliToolInventoryResult,
                CliToolProfile,
            )
            from system_mind.applications.models import (
                AppProfileCategory,
                InstallScope,
                PackageSource,
            )
            from system_mind.core.types import ComponentOwnership

            # Verify SC-03 invariant in CliToolInventoryResult
            try:
                CliToolInventoryResult(scan_proves_safe=True)  # type: ignore
                issues.append("Charter Invariant Failure: CliToolInventoryResult did not reject scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Verify SC-03 invariant in CliToolProfile
            try:
                CliToolProfile(
                    tool_name="test",
                    symlink_path="/usr/bin/test",
                    canonical_path="/usr/bin/test",
                    is_symlink=False,
                    symlink_target="",
                    package_source=PackageSource.SYSTEM_PREINSTALLED,
                    package_name="test",
                    package_version="1.0.0",
                    binary_type=CliBinaryType.MACHO_ARM64,
                    architecture="arm64",
                    ownership=ComponentOwnership.SYSTEM_MANAGED,
                    category=AppProfileCategory.SYSTEM_CORE,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    file_size_bytes=100,
                    modified_epoch_ms=1000,
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure: CliToolProfile did not reject scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Verify SC-02 invariant: USER_MANAGED must be excluded from autonomous updates
            try:
                CliToolProfile(
                    tool_name="test",
                    symlink_path="/opt/homebrew/bin/test",
                    canonical_path="/opt/homebrew/bin/test",
                    is_symlink=False,
                    symlink_target="",
                    package_source=PackageSource.HOMEBREW_FORMULA,
                    package_name="test",
                    package_version="1.0.0",
                    binary_type=CliBinaryType.MACHO_ARM64,
                    architecture="arm64",
                    ownership=ComponentOwnership.USER_MANAGED,
                    category=AppProfileCategory.USER_CLI_PACKAGE,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    file_size_bytes=100,
                    modified_epoch_ms=1000,
                    is_excluded_from_autonomous_updates=False,  # Violation!
                )
                issues.append("Charter Invariant Failure: USER_MANAGED CliToolProfile allowed is_excluded=False.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

        except ImportError as exc:
            issues.append(f"Failed to import cli_inventory module: {exc}")
            charter_invariants_valid = False

        # 4. Privacy Boundary Verification (SC-04 / INV-CLI-06)
        privacy_boundary_valid = True
        try:
            from system_mind.applications.cli_inventory import CliToolInventoryCollector

            home = Path.home()
            forbidden_paths = [
                home / "Documents",
                home / "Desktop",
                home / "Downloads",
                home / ".ssh",
                home / ".aws",
                home,
            ]
            for p in forbidden_paths:
                if CliToolInventoryCollector.validate_search_root_safety(p) is not False:
                    issues.append(f"Privacy Boundary Failure: failed to reject forbidden path {p}")
                    privacy_boundary_valid = False

        except Exception as exc:
            issues.append(f"Privacy boundary test error: {exc}")
            privacy_boundary_valid = False

        # 5. Functional Verification (mock inventory and DB persistence)
        functional_verification_valid = True
        try:
            from system_mind.applications.cli_inventory import CliToolInventoryCollector

            mock_res = CliToolInventoryCollector.generate_mock_inventory()
            if mock_res.total_tools < 4:
                issues.append(f"Functional Verification Failure: mock inventory has only {mock_res.total_tools} tools.")
                functional_verification_valid = False

            if mock_res.scan_proves_safe is not False:
                issues.append("Functional Verification Failure: mock inventory scan_proves_safe is not False.")
                functional_verification_valid = False

            # In-memory SQLite persistence test with migration 0025
            mig_file = base / Path("src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql")
            if mig_file.is_file():
                sql_content = mig_file.read_text(encoding="utf-8")
                up_sql = sql_content.split("-- DOWN")[0].replace("-- UP", "")
                conn = sqlite3.connect(":memory:")
                conn.executescript(up_sql)

                # Persist mock tools
                for tool in mock_res.tools:
                    app_prof = tool.to_application_profile("test-device")
                    row = app_prof.to_db_row("test-device")
                    cols = list(row.keys())
                    placeholders = ", ".join("?" for _ in cols)
                    sql = f"INSERT INTO application_profiles ({', '.join(cols)}) VALUES ({placeholders})"
                    conn.execute(sql, [row[c] for c in cols])

                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM application_profiles WHERE app_category = 'USER_CLI_PACKAGE'")
                user_cli_count = cursor.fetchone()[0]
                if user_cli_count == 0:
                    issues.append("Functional Verification Failure: 0 USER_CLI_PACKAGE profiles persisted.")
                    functional_verification_valid = False

                conn.close()

        except Exception as exc:
            issues.append(f"Functional verification error: {exc}")
            functional_verification_valid = False

        is_valid = len(issues) == 0

        return CliToolInventoryAuditResult(
            valid=is_valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            privacy_boundary_valid=privacy_boundary_valid,
            scan_proves_safe=False,
        )
