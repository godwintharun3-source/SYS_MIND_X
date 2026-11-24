"""Comprehensive unit, integration, and contract tests for Day 093 Command-Line Tool Inventory.

Verifies:
- Safe Mach-O and script header introspection without binary execution (INV-CLI-03).
- Package manager provenance resolution (Homebrew Cellar, Cargo, pipx, System) (INV-CLI-02).
- Strict non-surveillance privacy boundary rejecting personal user directories (SC-04 / INV-CLI-06).
- Incremental inventory delta computation (INV-CLI-08).
- Database persistence into SQLite application_profiles table under migration 0025 (INV-CLI-09).
- Inviolable Charter Invariants: scan_proves_safe = False (SC-03) and user app protection (SC-02).
- Zero ambient shell authority (SC-01).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
from typing import Dict, List

import pytest

from system_mind.applications.cli_inventory import (
    CliBinaryType,
    CliToolInventoryCollector,
    CliToolInventoryDelta,
    CliToolInventoryResult,
    CliToolProfile,
)
from system_mind.applications.models import (
    AppProfileCategory,
    InstallScope,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.core.types import ComponentOwnership
from system_mind.packaging.cli_tool_inventory import CliToolInventoryValidator

ROOT_DIR = Path(__file__).resolve().parent.parent


def test_cli_inventory_mock_mode() -> None:
    """Verifies synthetic mock inventory generation satisfies all contracts and invariants."""
    res = CliToolInventoryCollector.generate_mock_inventory()
    assert isinstance(res, CliToolInventoryResult)
    assert res.total_tools == 5
    assert res.system_managed_count == 2
    assert res.user_managed_count == 3
    assert res.scan_proves_safe is False

    # Verify tool categories and ownerships
    tool_map = {t.tool_name: t for t in res.tools}
    assert "tar" in tool_map
    assert tool_map["tar"].ownership == ComponentOwnership.SYSTEM_MANAGED
    assert tool_map["tar"].category == AppProfileCategory.SYSTEM_CORE
    assert tool_map["tar"].package_source == PackageSource.SYSTEM_PREINSTALLED
    assert tool_map["tar"].scan_proves_safe is False

    assert "rg" in tool_map
    assert tool_map["rg"].ownership == ComponentOwnership.USER_MANAGED
    assert tool_map["rg"].category == AppProfileCategory.USER_CLI_PACKAGE
    assert tool_map["rg"].package_source == PackageSource.HOMEBREW_FORMULA
    assert tool_map["rg"].package_name == "ripgrep"
    assert tool_map["rg"].package_version == "14.1.0"
    assert tool_map["rg"].is_excluded_from_autonomous_updates is True
    assert tool_map["rg"].scan_proves_safe is False

    assert "cargo-watch" in tool_map
    assert tool_map["cargo-watch"].ownership == ComponentOwnership.USER_MANAGED
    assert tool_map["cargo-watch"].category == AppProfileCategory.DEVELOPER_RUNTIME
    assert tool_map["cargo-watch"].package_source == PackageSource.CARGO
    assert tool_map["cargo-watch"].is_excluded_from_autonomous_updates is True


def test_cli_inventory_charter_invariant_sc03() -> None:
    """Charter Invariant SC-03: scan_proves_safe must always be False."""
    with pytest.raises(ValueError, match="scan_proves_safe must be False"):
        CliToolInventoryResult(scan_proves_safe=True)  # type: ignore

    with pytest.raises(ValueError, match="scan_proves_safe must be False"):
        CliToolInventoryDelta(scan_proves_safe=True)  # type: ignore

    with pytest.raises(ValueError, match="scan_proves_safe must be False"):
        CliToolProfile(
            tool_name="tool",
            symlink_path="/usr/bin/tool",
            canonical_path="/usr/bin/tool",
            is_symlink=False,
            symlink_target="",
            package_source=PackageSource.SYSTEM_PREINSTALLED,
            package_name="system",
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


def test_cli_inventory_charter_invariant_sc02_user_managed_exclusion() -> None:
    """Charter Invariant SC-02: USER_MANAGED CLI tools must be excluded from autonomous updates."""
    with pytest.raises(ValueError, match="USER_MANAGED CLI tools must be excluded"):
        CliToolProfile(
            tool_name="my_cli",
            symlink_path="/opt/homebrew/bin/my_cli",
            canonical_path="/opt/homebrew/bin/my_cli",
            is_symlink=False,
            symlink_target="",
            package_source=PackageSource.HOMEBREW_FORMULA,
            package_name="my_cli",
            package_version="1.0.0",
            binary_type=CliBinaryType.MACHO_ARM64,
            architecture="arm64",
            ownership=ComponentOwnership.USER_MANAGED,
            category=AppProfileCategory.USER_CLI_PACKAGE,
            install_scope=InstallScope.SYSTEM_WIDE,
            file_size_bytes=1000,
            modified_epoch_ms=2000,
            is_excluded_from_autonomous_updates=False,  # Violation!
        )


def test_detect_binary_type_macho_and_scripts(tmp_path: Path) -> None:
    """Verifies byte-level binary header and script shebang introspection without process execution (INV-CLI-03)."""
    # 1. Mach-O arm64 (0xcffaedfe + CPU 0x0100000c)
    arm64_bin = tmp_path / "bin_arm64"
    arm64_bin.write_bytes(b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000C))
    btype, arch = CliToolInventoryCollector.detect_binary_type(arm64_bin)
    assert btype == CliBinaryType.MACHO_ARM64
    assert arch == "arm64"

    # 2. Mach-O x86_64 (0xcffaedfe + CPU 0x01000007)
    x86_bin = tmp_path / "bin_x86"
    x86_bin.write_bytes(b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x01000007))
    btype, arch = CliToolInventoryCollector.detect_binary_type(x86_bin)
    assert btype == CliBinaryType.MACHO_X86_64
    assert arch == "x86_64"

    # 3. Mach-O Universal / Fat Binary (0xcafebabe)
    fat_bin = tmp_path / "bin_fat"
    fat_bin.write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x02")
    btype, arch = CliToolInventoryCollector.detect_binary_type(fat_bin)
    assert btype == CliBinaryType.MACHO_UNIVERSAL
    assert arch == "universal"

    # 4. Python script shebang
    py_script = tmp_path / "tool.py"
    py_script.write_text("#!/usr/bin/env python3\nprint('hello')\n")
    btype, arch = CliToolInventoryCollector.detect_binary_type(py_script)
    assert btype == CliBinaryType.PYTHON_SCRIPT
    assert arch == "script"

    # 5. Shell script shebang
    sh_script = tmp_path / "tool.sh"
    sh_script.write_text("#!/bin/bash\necho 'hello'\n")
    btype, arch = CliToolInventoryCollector.detect_binary_type(sh_script)
    assert btype == CliBinaryType.SHELL_SCRIPT
    assert arch == "script"

    # 6. Node script shebang
    node_script = tmp_path / "tool.js"
    node_script.write_text("#!/usr/bin/env node\nconsole.log('hi');\n")
    btype, arch = CliToolInventoryCollector.detect_binary_type(node_script)
    assert btype == CliBinaryType.NODE_SCRIPT
    assert arch == "script"

    # 7. ELF binary
    elf_bin = tmp_path / "bin_elf"
    elf_bin.write_bytes(b"\x7fELF\x02\x01\x01\x00")
    btype, arch = CliToolInventoryCollector.detect_binary_type(elf_bin)
    assert btype == CliBinaryType.ELF_BINARY
    assert arch == "elf"

    # 8. Empty or invalid file
    empty_file = tmp_path / "empty"
    empty_file.write_bytes(b"")
    btype, arch = CliToolInventoryCollector.detect_binary_type(empty_file)
    assert btype == CliBinaryType.UNKNOWN
    assert arch == "unknown"


def test_detect_package_provenance_resolution() -> None:
    """Verifies deterministic package-manager attribution from file location and symlinks (INV-CLI-02)."""
    # 1. System preinstalled
    src, name, ver = CliToolInventoryCollector.detect_package_provenance(Path("/usr/bin/grep"))
    assert src == PackageSource.SYSTEM_PREINSTALLED
    assert name == "macos-base-system"

    src, name, ver = CliToolInventoryCollector.detect_package_provenance(Path("/bin/sh"))
    assert src == PackageSource.SYSTEM_PREINSTALLED

    # 2. Homebrew formula with Cellar symlink
    brew_path = Path("/opt/homebrew/bin/ripgrep")
    target = "../Cellar/ripgrep/14.1.0/bin/rg"
    src, name, ver = CliToolInventoryCollector.detect_package_provenance(brew_path, target)
    assert src == PackageSource.HOMEBREW_FORMULA
    assert name == "ripgrep"
    assert ver == "14.1.0"

    # 3. Cargo crate
    cargo_path = Path.home() / ".cargo" / "bin" / "cargo-tarpaulin"
    src, name, ver = CliToolInventoryCollector.detect_package_provenance(cargo_path)
    assert src == PackageSource.CARGO
    assert name == "cargo-tarpaulin"

    # 4. Pipx venv symlink
    pipx_target = "/Users/testuser/.local/pipx/venvs/black/bin/black"
    src, name, ver = CliToolInventoryCollector.detect_package_provenance(Path("/Users/testuser/.local/bin/black"), pipx_target)
    assert src == PackageSource.PIPX
    assert name == "black"

    # 5. Standalone user binary
    local_path = Path.home() / ".local" / "bin" / "my_custom_tool"
    src, name, ver = CliToolInventoryCollector.detect_package_provenance(local_path)
    assert src == PackageSource.STANDALONE_BINARY
    assert name == "my_custom_tool"


def test_scan_single_tool_synthetic(tmp_path: Path) -> None:
    """Verifies single tool introspection over a synthetic symlink to a binary."""
    # Create target binary
    cellar_dir = tmp_path / "Cellar" / "bat" / "0.24.0" / "bin"
    cellar_dir.mkdir(parents=True)
    real_bin = cellar_dir / "bat"
    real_bin.write_bytes(b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000C))

    # Create symlink in bin directory
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    symlink_bin = bin_dir / "bat"
    symlink_bin.symlink_to(real_bin)

    profile = CliToolInventoryCollector.scan_single_tool(symlink_bin)
    assert profile is not None
    assert profile.tool_name == "bat"
    assert profile.is_symlink is True
    assert profile.canonical_path == str(real_bin.resolve())
    assert profile.package_source == PackageSource.HOMEBREW_FORMULA
    assert profile.package_name == "bat"
    assert profile.package_version == "0.24.0"
    assert profile.binary_type == CliBinaryType.MACHO_ARM64
    assert profile.architecture == "arm64"
    assert profile.ownership == ComponentOwnership.USER_MANAGED
    assert profile.category == AppProfileCategory.USER_CLI_PACKAGE
    assert profile.is_excluded_from_autonomous_updates is True
    assert profile.scan_proves_safe is False


def test_non_surveillance_boundary_omits_forbidden_roots() -> None:
    """Verifies non-surveillance boundary rejects scanning user documents or private directories (SC-04)."""
    home = Path.home()
    forbidden = [
        home / "Documents",
        home / "Desktop",
        home / "Downloads",
        home / "Pictures",
        home / "Music",
        home / "Movies",
        home / ".ssh",
        home / ".aws",
        home / ".gnupg",
        home,
    ]
    for p in forbidden:
        assert CliToolInventoryCollector.validate_search_root_safety(p) is False, f"Expected {p} to be rejected"

    # Scan with a forbidden root must reject it and produce empty results
    res = CliToolInventoryCollector.scan_cli_tools(roots=[home / "Documents"])
    assert res.total_tools == 0
    assert len(res.scanned_roots) == 0


def test_inventory_delta_computation() -> None:
    """Verifies incremental delta tracking between consecutive snapshots (INV-CLI-08)."""
    initial = CliToolInventoryCollector.generate_mock_inventory()

    # Create mutated second snapshot
    mutated = [t for t in initial.tools if t.tool_name != "deploy-tool.sh"]
    new_tool = CliToolProfile(
        tool_name="zoxide",
        symlink_path="/opt/homebrew/bin/zoxide",
        canonical_path="/opt/homebrew/Cellar/zoxide/0.9.4/bin/zoxide",
        is_symlink=True,
        symlink_target="../Cellar/zoxide/0.9.4/bin/zoxide",
        package_source=PackageSource.HOMEBREW_FORMULA,
        package_name="zoxide",
        package_version="0.9.4",
        binary_type=CliBinaryType.MACHO_ARM64,
        architecture="arm64",
        ownership=ComponentOwnership.USER_MANAGED,
        category=AppProfileCategory.USER_CLI_PACKAGE,
        install_scope=InstallScope.SYSTEM_WIDE,
        file_size_bytes=1200000,
        modified_epoch_ms=1718000000000,
        is_excluded_from_autonomous_updates=True,
        scan_proves_safe=False,
    )
    mutated.append(new_tool)

    second_snap = CliToolInventoryResult(
        tools=mutated,
        total_tools=len(mutated),
        observed_at="2026-11-24T12:00:00Z",
        scan_proves_safe=False,
    )

    delta = CliToolInventoryCollector.compute_inventory_delta(initial, second_snap)
    assert len(delta.added) == 1
    assert delta.added[0].tool_name == "zoxide"
    assert len(delta.removed) == 1
    assert "/Users" in delta.removed[0] and "deploy-tool.sh" in delta.removed[0]
    assert delta.unchanged_count == 4
    assert delta.scan_proves_safe is False


def test_persist_to_database_integration(tmp_path: Path) -> None:
    """Verifies persisting CLI profiles to SQLite migration 0025 application_profiles table (INV-CLI-09)."""
    db_file = tmp_path / "test_cli_inventory.db"

    # Setup database with migration 0025 schema
    mig_file = ROOT_DIR / "src/system_mind/database/migrations/0025_application_profiles_and_ownership.sql"
    assert mig_file.is_file()
    up_sql = mig_file.read_text(encoding="utf-8").split("-- DOWN")[0].replace("-- UP", "")

    conn = sqlite3.connect(str(db_file))
    conn.executescript(up_sql)
    conn.close()

    mock_res = CliToolInventoryCollector.generate_mock_inventory()
    count = CliToolInventoryCollector.persist_to_database(mock_res, db_file, device_id="test-host")
    assert count == 5

    # Query rows and verify constraints
    conn = sqlite3.connect(str(db_file))
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM application_profiles WHERE scan_proves_safe = 0")
    assert cursor.fetchone()[0] == 5

    cursor.execute("SELECT app_id, ownership, app_category, is_excluded_from_autonomous_updates FROM application_profiles WHERE app_id = 'cli.rg'")
    row = cursor.fetchone()
    assert row is not None
    assert row[0] == "cli.rg"
    assert row[1] == "USER_MANAGED"
    assert row[2] == "USER_CLI_PACKAGE"
    assert row[3] == 1  # Excluded from updates!

    cursor.execute("SELECT app_id, ownership, app_category, is_excluded_from_autonomous_updates FROM application_profiles WHERE app_id = 'cli.tar'")
    row = cursor.fetchone()
    assert row is not None
    assert row[1] == "SYSTEM_MANAGED"
    assert row[2] == "SYSTEM_CORE"
    assert row[3] == 0

    conn.close()


def test_packaging_validator_audit() -> None:
    """Verifies that CliToolInventoryValidator passes cleanly across all audit facets."""
    audit = CliToolInventoryValidator.audit(ROOT_DIR)
    assert audit.valid is True, f"Audit issues: {audit.issues}"
    assert audit.module_present is True
    assert audit.design_note_present is True
    assert audit.tool_present is True
    assert audit.ast_safety_valid is True
    assert audit.charter_invariants_valid is True
    assert audit.functional_verification_valid is True
    assert audit.privacy_boundary_valid is True
    assert audit.scan_proves_safe is False


def test_cli_execution_modes() -> None:
    """Verifies that tools/detect_cli_tools.py runs cleanly across all execution flags."""
    cli_tool = ROOT_DIR / "tools" / "detect_cli_tools.py"
    assert cli_tool.is_file()

    # 1. Audit mode
    proc_audit = subprocess.run(
        [sys.executable, str(cli_tool), "--audit", "--json"],
        capture_output=True,
        text=True,
        shell=False,
    )
    assert proc_audit.returncode == 0
    data_audit = json.loads(proc_audit.stdout)
    assert data_audit["valid"] is True
    assert data_audit["scan_proves_safe"] is False

    # 2. Mock scan mode
    proc_mock = subprocess.run(
        [sys.executable, str(cli_tool), "--mock", "--scan", "--json"],
        capture_output=True,
        text=True,
        shell=False,
    )
    assert proc_mock.returncode == 0
    data_mock = json.loads(proc_mock.stdout)
    assert data_mock["total_tools"] == 5
    assert data_mock["scan_proves_safe"] is False

    # 3. Delta mode
    proc_delta = subprocess.run(
        [sys.executable, str(cli_tool), "--delta", "--json"],
        capture_output=True,
        text=True,
        shell=False,
    )
    assert proc_delta.returncode == 0
    data_delta = json.loads(proc_delta.stdout)
    assert data_delta["added_count"] == 1
    assert data_delta["scan_proves_safe"] is False


def test_ast_safety_clean() -> None:
    """Verifies that new files contain zero shell=True and zero os.system invocations (SC-01)."""
    new_files = [
        ROOT_DIR / "src/system_mind/applications/cli_inventory.py",
        ROOT_DIR / "src/system_mind/packaging/cli_tool_inventory.py",
        ROOT_DIR / "tools/detect_cli_tools.py",
    ]
    for py_file in new_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant):
                        assert kw.value.value is False, f"shell=True found in {py_file}"
                if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                        pytest.fail(f"os.system found in {py_file}")
