"""Domain models and inventory collector for command-line tools and package-manager provenance.

Enforces invariants INV-CLI-01 through INV-CLI-09:
- Non-surveillance privacy boundary (SC-04): never scans user documents, desktop, credentials.
- Zero ambient shell authority (SC-01): pure byte-level Mach-O and script header introspection without subprocesses.
- Universal 'Scan != Safe' invariant (SC-03): scan_proves_safe = False across all models and tables.
- Tripartite ownership preservation (SC-02): user CLI tools default to is_excluded_from_autonomous_updates = True.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import struct
from typing import Any, Dict, List, Optional, Set, Tuple

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    InstallScope,
    NetworkCapability,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.core.types import ComponentOwnership

logger = logging.getLogger("system_mind.applications.cli_inventory")


class CliBinaryType(str, Enum):
    """Classification of CLI executable binary formats."""

    MACHO_ARM64 = "MACHO_ARM64"
    MACHO_X86_64 = "MACHO_X86_64"
    MACHO_UNIVERSAL = "MACHO_UNIVERSAL"
    SHELL_SCRIPT = "SHELL_SCRIPT"
    PYTHON_SCRIPT = "PYTHON_SCRIPT"
    NODE_SCRIPT = "NODE_SCRIPT"
    RUBY_SCRIPT = "RUBY_SCRIPT"
    PERL_SCRIPT = "PERL_SCRIPT"
    GENERIC_SCRIPT = "GENERIC_SCRIPT"
    ELF_BINARY = "ELF_BINARY"
    PE_BINARY = "PE_BINARY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class CliToolProfile:
    """Strongly typed profile for an installed command-line tool executable."""

    tool_name: str
    symlink_path: str
    canonical_path: str
    is_symlink: bool
    symlink_target: str
    package_source: PackageSource
    package_name: str
    package_version: str
    binary_type: CliBinaryType
    architecture: str  # "arm64", "x86_64", "universal", "script", "unknown"
    ownership: ComponentOwnership
    category: AppProfileCategory
    install_scope: InstallScope
    file_size_bytes: int
    modified_epoch_ms: int
    is_excluded_from_autonomous_updates: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)
    observed_at: str = ""
    provenance_source: str = "cli_inventory_collector"
    scan_proves_safe: bool = False  # Inviolable SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation: scan_proves_safe must be False (SC-03)")
        if self.ownership == ComponentOwnership.USER_MANAGED and not self.is_excluded_from_autonomous_updates:
            raise ValueError(
                "Charter Invariant Violation: USER_MANAGED CLI tools must be excluded from autonomous updates (SC-02)"
            )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize CLI tool profile to standard dictionary representation."""
        return {
            "tool_name": self.tool_name,
            "symlink_path": self.symlink_path,
            "canonical_path": self.canonical_path,
            "is_symlink": self.is_symlink,
            "symlink_target": self.symlink_target,
            "package_source": self.package_source.value,
            "package_name": self.package_name,
            "package_version": self.package_version,
            "binary_type": self.binary_type.value,
            "architecture": self.architecture,
            "ownership": self.ownership.value,
            "category": self.category.value,
            "install_scope": self.install_scope.value,
            "file_size_bytes": self.file_size_bytes,
            "modified_epoch_ms": self.modified_epoch_ms,
            "is_excluded_from_autonomous_updates": self.is_excluded_from_autonomous_updates,
            "metadata": dict(self.metadata),
            "observed_at": self.observed_at,
            "provenance_source": self.provenance_source,
            "scan_proves_safe": False,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CliToolProfile:
        """Deserialize dictionary into strongly typed CliToolProfile."""
        return cls(
            tool_name=data["tool_name"],
            symlink_path=data["symlink_path"],
            canonical_path=data["canonical_path"],
            is_symlink=bool(data.get("is_symlink", False)),
            symlink_target=data.get("symlink_target", ""),
            package_source=PackageSource(data["package_source"]),
            package_name=data.get("package_name", ""),
            package_version=data.get("package_version", ""),
            binary_type=CliBinaryType(data["binary_type"]),
            architecture=data.get("architecture", "unknown"),
            ownership=ComponentOwnership(data["ownership"]),
            category=AppProfileCategory(data["category"]),
            install_scope=InstallScope(data["install_scope"]),
            file_size_bytes=int(data.get("file_size_bytes", 0)),
            modified_epoch_ms=int(data.get("modified_epoch_ms", 0)),
            is_excluded_from_autonomous_updates=bool(data.get("is_excluded_from_autonomous_updates", True)),
            metadata=dict(data.get("metadata", {})),
            observed_at=data.get("observed_at", ""),
            provenance_source=data.get("provenance_source", "cli_inventory_collector"),
            scan_proves_safe=False,
        )

    def to_application_profile(self, device_id: str = "dev-macos-host") -> ApplicationProfile:
        """Map CLI tool profile into authoritative ApplicationProfile schema (Day 091)."""
        is_system = self.ownership == ComponentOwnership.SYSTEM_MANAGED
        signing_auth = SigningAuthority.APPLE_PLATFORM if is_system else SigningAuthority.DEVELOPER_ID
        signature_status = SignatureStatus.SIGNED_VALID if is_system else SignatureStatus.UNKNOWN

        app_id = f"cli.{self.tool_name}"
        bundle_id = f"cli.{self.package_name or 'system'}.{self.tool_name}"

        return ApplicationProfile(
            app_id=app_id,
            display_name=self.tool_name,
            app_type=ApplicationType.SYSTEM_CORE if is_system else ApplicationType.USER_CLI_TOOL,
            install_scope=self.install_scope,
            install_path=self.symlink_path,
            executable_path=self.canonical_path,
            ownership=self.ownership,
            managed_by=self.package_source.value,
            is_excluded_from_autonomous_updates=self.is_excluded_from_autonomous_updates,
            metadata={
                "symlink_target": self.symlink_target,
                "is_symlink": self.is_symlink,
                "binary_type": self.binary_type.value,
                "file_size_bytes": self.file_size_bytes,
                **self.metadata,
            },
            bundle_id=bundle_id,
            version=self.package_version or "1.0.0",
            build_version="",
            architecture=self.architecture,
            category=self.category,
            publisher_name="Apple Inc." if is_system else "",
            team_id="APPLE_PLATFORM" if is_system else "",
            signing_authority=signing_auth,
            signature_status=signature_status,
            package_source=self.package_source,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            declared_entitlements=[],
            framework_dependencies=[],
            network_capability=NetworkCapability.UNKNOWN,
            background_modes=[],
            privacy_risk_score=0.2 if is_system else 0.4,
            observed_at=self.observed_at or datetime.now(timezone.utc).isoformat(),
            provenance_source=self.provenance_source,
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class CliToolInventoryResult:
    """Snapshot report of discovered command-line tools across scanned roots."""

    tools: List[CliToolProfile] = field(default_factory=list)
    total_tools: int = 0
    system_managed_count: int = 0
    user_managed_count: int = 0
    by_package_source: Dict[str, int] = field(default_factory=dict)
    by_binary_type: Dict[str, int] = field(default_factory=dict)
    scanned_roots: List[str] = field(default_factory=list)
    observed_at: str = ""
    provenance_source: str = "cli_inventory_collector"
    scan_proves_safe: bool = False  # Inviolable SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation: scan_proves_safe must be False (SC-03)")

    def to_dict(self) -> Dict[str, Any]:
        """Serialize snapshot report to standard dictionary."""
        return {
            "total_tools": self.total_tools,
            "system_managed_count": self.system_managed_count,
            "user_managed_count": self.user_managed_count,
            "by_package_source": self.by_package_source,
            "by_binary_type": self.by_binary_type,
            "scanned_roots": self.scanned_roots,
            "observed_at": self.observed_at,
            "provenance_source": self.provenance_source,
            "scan_proves_safe": False,
            "tools": [t.to_dict() for t in self.tools],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CliToolInventoryResult:
        """Deserialize dictionary into strongly typed CliToolInventoryResult."""
        tools = [CliToolProfile.from_dict(t) for t in data.get("tools", [])]
        return cls(
            tools=tools,
            total_tools=int(data.get("total_tools", len(tools))),
            system_managed_count=int(data.get("system_managed_count", 0)),
            user_managed_count=int(data.get("user_managed_count", 0)),
            by_package_source=dict(data.get("by_package_source", {})),
            by_binary_type=dict(data.get("by_binary_type", {})),
            scanned_roots=list(data.get("scanned_roots", [])),
            observed_at=data.get("observed_at", ""),
            provenance_source=data.get("provenance_source", "cli_inventory_collector"),
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class CliToolInventoryDelta:
    """State transitions between consecutive CLI tool inventory snapshots."""

    added: List[CliToolProfile] = field(default_factory=list)
    updated: List[CliToolProfile] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    unchanged_count: int = 0
    previous_scan_timestamp: str = ""
    current_scan_timestamp: str = ""
    scan_proves_safe: bool = False  # Inviolable SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation: scan_proves_safe must be False (SC-03)")

    def to_dict(self) -> Dict[str, Any]:
        """Serialize delta tracking report to dictionary."""
        return {
            "added_count": len(self.added),
            "updated_count": len(self.updated),
            "removed_count": len(self.removed),
            "unchanged_count": self.unchanged_count,
            "previous_scan_timestamp": self.previous_scan_timestamp,
            "current_scan_timestamp": self.current_scan_timestamp,
            "scan_proves_safe": False,
            "added": [t.to_dict() for t in self.added],
            "updated": [t.to_dict() for t in self.updated],
            "removed": list(self.removed),
        }


class CliToolInventoryCollector:
    """Discovers and inspects installed command-line tools without ambient shell execution."""

    # Designated standard binary search directories (INV-CLI-01)
    DEFAULT_SYSTEM_ROOTS: List[Path] = [
        Path("/usr/bin"),
        Path("/bin"),
        Path("/usr/sbin"),
        Path("/sbin"),
    ]

    DEFAULT_BREW_ROOTS: List[Path] = [
        Path("/opt/homebrew/bin"),
        Path("/opt/homebrew/sbin"),
        Path("/usr/local/bin"),
        Path("/usr/local/sbin"),
    ]

    # Explicit Non-Surveillance Forbidden Roots (SC-04 / INV-CLI-06)
    FORBIDDEN_USER_DIRECTORIES: Set[str] = {
        "documents",
        "desktop",
        "downloads",
        "pictures",
        "music",
        "movies",
        ".ssh",
        ".aws",
        ".gnupg",
        ".config/gcloud",
        ".password-store",
    }

    @classmethod
    def get_default_roots(cls) -> List[Path]:
        """Resolve valid existing standard binary search roots for the current host."""
        roots: List[Path] = []
        # System roots
        for r in cls.DEFAULT_SYSTEM_ROOTS:
            if r.is_dir():
                roots.append(r)

        # Homebrew roots
        for r in cls.DEFAULT_BREW_ROOTS:
            if r.is_dir():
                roots.append(r)

        # User package roots
        home = Path.home()
        cargo_bin = home / ".cargo" / "bin"
        if cargo_bin.is_dir():
            roots.append(cargo_bin)

        local_bin = home / ".local" / "bin"
        if local_bin.is_dir():
            roots.append(local_bin)

        return roots

    @classmethod
    def validate_search_root_safety(cls, root: Path) -> bool:
        """Enforce strict non-surveillance privacy boundary (SC-04 / INV-CLI-06)."""
        root_str = str(root.resolve()).lower()
        home_str = str(Path.home().resolve()).lower()

        # Reject any path targeting personal user folders
        for forbidden in cls.FORBIDDEN_USER_DIRECTORIES:
            forbidden_target = f"{home_str}/{forbidden}".lower()
            if root_str == forbidden_target or root_str.startswith(f"{forbidden_target}/"):
                logger.warning(
                    f"Privacy boundary violation rejected: {root} targets forbidden user folder '{forbidden}'"
                )
                return False

        # Reject scanning user home root directory itself
        if root_str == home_str:
            logger.warning(f"Privacy boundary violation rejected: cannot scan user home directory root {root}")
            return False

        return True

    @classmethod
    def detect_binary_type(cls, file_path: Path) -> Tuple[CliBinaryType, str]:
        """Safely introspect Mach-O headers or script shebangs without binary execution (INV-CLI-03)."""
        if not file_path.is_file():
            return CliBinaryType.UNKNOWN, "unknown"

        try:
            with open(file_path, "rb") as fp:
                header = fp.read(8)

                if len(header) < 2:
                    return CliBinaryType.UNKNOWN, "unknown"

                # 1. Script shebang (starts with #! / 0x2321)
                if header.startswith(b"#!"):
                    fp.seek(0)
                    first_line = fp.readline(256).decode("utf-8", errors="ignore").lower()
                    if "python" in first_line:
                        return CliBinaryType.PYTHON_SCRIPT, "script"
                    elif any(s in first_line for s in ("bash", "zsh", "sh")):
                        return CliBinaryType.SHELL_SCRIPT, "script"
                    elif "node" in first_line:
                        return CliBinaryType.NODE_SCRIPT, "script"
                    elif "ruby" in first_line:
                        return CliBinaryType.RUBY_SCRIPT, "script"
                    elif "perl" in first_line:
                        return CliBinaryType.PERL_SCRIPT, "script"
                    return CliBinaryType.GENERIC_SCRIPT, "script"

                if len(header) < 4:
                    return CliBinaryType.UNKNOWN, "unknown"

                magic_4 = header[:4]

                # 2. Mach-O Universal / Fat Binary: 0xcafebabe or 0xbebafeca
                if magic_4 in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                    return CliBinaryType.MACHO_UNIVERSAL, "universal"

                # 3. 64-bit Mach-O little-endian (arm64 or x86_64 on Darwin): 0xcffaedfe
                if magic_4 == b"\xcf\xfa\xed\xfe":
                    if len(header) >= 8:
                        cpu_type = struct.unpack("<I", header[4:8])[0]
                        # CPU_TYPE_ARM64 = 0x0100000c (16777228)
                        if cpu_type == 0x0100000c:
                            return CliBinaryType.MACHO_ARM64, "arm64"
                        # CPU_TYPE_X86_64 = 0x01000007 (16777223)
                        elif cpu_type == 0x01000007:
                            return CliBinaryType.MACHO_X86_64, "x86_64"
                    return CliBinaryType.MACHO_ARM64, platform.machine() or "arm64"

                # 4. 64-bit Mach-O big-endian: 0xfeedfacf
                if magic_4 == b"\xfe\xed\xfa\xcf":
                    return CliBinaryType.MACHO_UNIVERSAL, "universal"

                # 5. ELF binary: \x7fELF (0x7f454c46)
                if magic_4 == b"\x7fELF":
                    return CliBinaryType.ELF_BINARY, "elf"

                # 6. Windows PE executable: MZ (0x4d5a)
                if header[:2] == b"MZ":
                    return CliBinaryType.PE_BINARY, "pe"

        except Exception as exc:
            logger.debug(f"Failed to inspect binary header for {file_path}: {exc}")

        return CliBinaryType.UNKNOWN, "unknown"

    @classmethod
    def detect_package_provenance(
        cls, path: Path, symlink_target: str = ""
    ) -> Tuple[PackageSource, str, str]:
        """Resolve package manager provenance and package metadata from filesystem location (INV-CLI-02)."""
        path_str = str(path)
        tool_name = path.name

        # 1. System Preinstalled (macOS SIP protected system binaries)
        if path_str.startswith(("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/System/")):
            return PackageSource.SYSTEM_PREINSTALLED, "macos-base-system", "macos-core"

        # 2. Homebrew Formula (either in /opt/homebrew or symlinking into Cellar)
        combined_path_check = f"{path_str} {symlink_target}"
        if "cellar/" in combined_path_check.lower() or "/opt/homebrew/" in path_str or "/usr/local/bin" in path_str:
            # Try to extract formula name and version from Cellar segment:
            # e.g. /opt/homebrew/Cellar/ripgrep/14.1.0/bin/rg
            target_to_parse = symlink_target if "cellar" in symlink_target.lower() else path_str
            parts = target_to_parse.replace("\\", "/").split("/")
            formula_name = tool_name
            formula_version = ""
            for i, part in enumerate(parts):
                if part.lower() == "cellar" and i + 2 < len(parts):
                    formula_name = parts[i + 1]
                    formula_version = parts[i + 2]
                    break

            return PackageSource.HOMEBREW_FORMULA, formula_name, formula_version

        # 3. Cargo Crate (installed via cargo install)
        if "/.cargo/bin" in path_str or "cargo" in path_str.lower():
            return PackageSource.CARGO, tool_name, ""

        # 4. Pipx Virtualenv
        if "pipx/venvs/" in combined_path_check:
            parts = symlink_target.replace("\\", "/").split("/")
            pkg_name = tool_name
            for i, part in enumerate(parts):
                if part.lower() == "venvs" and i + 1 < len(parts):
                    pkg_name = parts[i + 1]
                    break
            return PackageSource.PIPX, pkg_name, ""

        # 5. Global Node Module
        if "node_modules/" in combined_path_check:
            parts = symlink_target.replace("\\", "/").split("/")
            pkg_name = tool_name
            for i, part in enumerate(parts):
                if part == "node_modules" and i + 1 < len(parts):
                    pkg_name = parts[i + 1]
                    break
            return PackageSource.NPM_GLOBAL, pkg_name, ""

        # 6. User Standalone Binary
        if "/.local/bin" in path_str or str(Path.home()) in path_str:
            return PackageSource.STANDALONE_BINARY, tool_name, ""

        return PackageSource.STANDALONE_BINARY, tool_name, ""

    @classmethod
    def scan_single_tool(cls, path: Path) -> Optional[CliToolProfile]:
        """Safely introspect a single command-line binary or script file."""
        if not path.exists():
            return None

        # Exclude hidden files, editor backups, or non-executable objects
        if path.name.startswith(".") or path.name.endswith(("~", ".bak", ".tmp")):
            return None

        is_symlink = path.is_symlink()
        symlink_target = ""
        canonical_path = path

        if is_symlink:
            try:
                symlink_target = os.readlink(path)
                canonical_path = path.resolve()
            except Exception as exc:
                logger.debug(f"Failed to resolve symlink for {path}: {exc}")
                canonical_path = path

        # File must be a regular file or link to a regular file
        if not canonical_path.is_file():
            return None

        # Safety boundary check
        if not cls.validate_search_root_safety(path.parent):
            return None

        # Detect binary format and architecture (SC-01: byte reads only, zero subprocesses)
        binary_type, arch = cls.detect_binary_type(canonical_path)

        # Detect package provenance
        package_source, pkg_name, pkg_version = cls.detect_package_provenance(path, symlink_target)

        # Derive component ownership and category
        if package_source == PackageSource.SYSTEM_PREINSTALLED:
            ownership = ComponentOwnership.SYSTEM_MANAGED
            category = AppProfileCategory.SYSTEM_CORE
            install_scope = InstallScope.SYSTEM_WIDE
            is_excluded = False
        else:
            ownership = ComponentOwnership.USER_MANAGED
            category = (
                AppProfileCategory.DEVELOPER_RUNTIME
                if package_source == PackageSource.CARGO
                else AppProfileCategory.USER_CLI_PACKAGE
            )
            install_scope = InstallScope.USER_LOCAL if str(Path.home()) in str(path) else InstallScope.SYSTEM_WIDE
            is_excluded = True

        # Read file stat
        try:
            st = canonical_path.stat()
            file_size = st.st_size
            mtime_ms = int(st.st_mtime * 1000)
        except Exception:
            file_size = 0
            mtime_ms = 0

        observed_at = datetime.now(timezone.utc).isoformat()

        return CliToolProfile(
            tool_name=path.name,
            symlink_path=str(path),
            canonical_path=str(canonical_path),
            is_symlink=is_symlink,
            symlink_target=symlink_target,
            package_source=package_source,
            package_name=pkg_name,
            package_version=pkg_version,
            binary_type=binary_type,
            architecture=arch,
            ownership=ownership,
            category=category,
            install_scope=install_scope,
            file_size_bytes=file_size,
            modified_epoch_ms=mtime_ms,
            is_excluded_from_autonomous_updates=is_excluded,
            metadata={
                "is_symlink": is_symlink,
                "symlink_target": symlink_target,
            },
            observed_at=observed_at,
            provenance_source="cli_inventory_collector",
            scan_proves_safe=False,
        )

    @classmethod
    def scan_cli_tools(
        cls,
        roots: Optional[List[Path]] = None,
        max_tools_per_root: int = 500,
    ) -> CliToolInventoryResult:
        """Scan command-line binaries across verified search roots."""
        scan_roots = roots if roots is not None else cls.get_default_roots()
        scanned_root_strs: List[str] = []
        tools: List[CliToolProfile] = []

        by_source: Dict[str, int] = {}
        by_binary: Dict[str, int] = {}
        system_count = 0
        user_count = 0

        for root in scan_roots:
            if not root.is_dir():
                continue

            # Non-surveillance boundary validation (SC-04 / INV-CLI-06)
            if not cls.validate_search_root_safety(root):
                continue

            scanned_root_strs.append(str(root))
            count_in_root = 0

            try:
                entries = sorted(root.iterdir(), key=lambda p: p.name)
            except Exception as exc:
                logger.debug(f"Failed to list directory {root}: {exc}")
                continue

            for entry in entries:
                if count_in_root >= max_tools_per_root:
                    break

                try:
                    profile = cls.scan_single_tool(entry)
                    if profile is not None:
                        tools.append(profile)
                        count_in_root += 1

                        # Aggregate metrics
                        source_key = profile.package_source.value
                        by_source[source_key] = by_source.get(source_key, 0) + 1

                        bin_key = profile.binary_type.value
                        by_binary[bin_key] = by_binary.get(bin_key, 0) + 1

                        if profile.ownership == ComponentOwnership.SYSTEM_MANAGED:
                            system_count += 1
                        else:
                            user_count += 1
                except Exception as exc:
                    logger.debug(f"Failed to scan entry {entry}: {exc}")

        observed_at = datetime.now(timezone.utc).isoformat()

        return CliToolInventoryResult(
            tools=tools,
            total_tools=len(tools),
            system_managed_count=system_count,
            user_managed_count=user_count,
            by_package_source=by_source,
            by_binary_type=by_binary,
            scanned_roots=scanned_root_strs,
            observed_at=observed_at,
            provenance_source="cli_inventory_collector",
            scan_proves_safe=False,
        )

    @classmethod
    def generate_mock_inventory(cls) -> CliToolInventoryResult:
        """Generate high-fidelity synthetic CLI tool inventory for testing and mock runs."""
        observed_at = datetime.now(timezone.utc).isoformat()

        mock_tools: List[CliToolProfile] = [
            CliToolProfile(
                tool_name="tar",
                symlink_path="/usr/bin/tar",
                canonical_path="/usr/bin/tar",
                is_symlink=False,
                symlink_target="",
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                package_name="macos-base-system",
                package_version="macos-core",
                binary_type=CliBinaryType.MACHO_ARM64,
                architecture="arm64",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                category=AppProfileCategory.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                file_size_bytes=425984,
                modified_epoch_ms=1710000000000,
                is_excluded_from_autonomous_updates=False,
                metadata={"is_mock": True},
                observed_at=observed_at,
                provenance_source="mock_cli_inventory",
                scan_proves_safe=False,
            ),
            CliToolProfile(
                tool_name="curl",
                symlink_path="/usr/bin/curl",
                canonical_path="/usr/bin/curl",
                is_symlink=False,
                symlink_target="",
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                package_name="macos-base-system",
                package_version="macos-core",
                binary_type=CliBinaryType.MACHO_UNIVERSAL,
                architecture="universal",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                category=AppProfileCategory.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                file_size_bytes=524288,
                modified_epoch_ms=1710000000000,
                is_excluded_from_autonomous_updates=False,
                metadata={"is_mock": True},
                observed_at=observed_at,
                provenance_source="mock_cli_inventory",
                scan_proves_safe=False,
            ),
            CliToolProfile(
                tool_name="rg",
                symlink_path="/opt/homebrew/bin/rg",
                canonical_path="/opt/homebrew/Cellar/ripgrep/14.1.0/bin/rg",
                is_symlink=True,
                symlink_target="../Cellar/ripgrep/14.1.0/bin/rg",
                package_source=PackageSource.HOMEBREW_FORMULA,
                package_name="ripgrep",
                package_version="14.1.0",
                binary_type=CliBinaryType.MACHO_ARM64,
                architecture="arm64",
                ownership=ComponentOwnership.USER_MANAGED,
                category=AppProfileCategory.USER_CLI_PACKAGE,
                install_scope=InstallScope.SYSTEM_WIDE,
                file_size_bytes=5439488,
                modified_epoch_ms=1715000000000,
                is_excluded_from_autonomous_updates=True,
                metadata={"is_mock": True},
                observed_at=observed_at,
                provenance_source="mock_cli_inventory",
                scan_proves_safe=False,
            ),
            CliToolProfile(
                tool_name="cargo-watch",
                symlink_path=str(Path.home() / ".cargo" / "bin" / "cargo-watch"),
                canonical_path=str(Path.home() / ".cargo" / "bin" / "cargo-watch"),
                is_symlink=False,
                symlink_target="",
                package_source=PackageSource.CARGO,
                package_name="cargo-watch",
                package_version="8.5.2",
                binary_type=CliBinaryType.MACHO_ARM64,
                architecture="arm64",
                ownership=ComponentOwnership.USER_MANAGED,
                category=AppProfileCategory.DEVELOPER_RUNTIME,
                install_scope=InstallScope.USER_LOCAL,
                file_size_bytes=3145728,
                modified_epoch_ms=1716000000000,
                is_excluded_from_autonomous_updates=True,
                metadata={"is_mock": True},
                observed_at=observed_at,
                provenance_source="mock_cli_inventory",
                scan_proves_safe=False,
            ),
            CliToolProfile(
                tool_name="deploy-tool.sh",
                symlink_path=str(Path.home() / ".local" / "bin" / "deploy-tool.sh"),
                canonical_path=str(Path.home() / ".local" / "bin" / "deploy-tool.sh"),
                is_symlink=False,
                symlink_target="",
                package_source=PackageSource.STANDALONE_BINARY,
                package_name="deploy-tool.sh",
                package_version="1.0.0",
                binary_type=CliBinaryType.SHELL_SCRIPT,
                architecture="script",
                ownership=ComponentOwnership.USER_MANAGED,
                category=AppProfileCategory.USER_CLI_PACKAGE,
                install_scope=InstallScope.USER_LOCAL,
                file_size_bytes=1024,
                modified_epoch_ms=1717000000000,
                is_excluded_from_autonomous_updates=True,
                metadata={"is_mock": True},
                observed_at=observed_at,
                provenance_source="mock_cli_inventory",
                scan_proves_safe=False,
            ),
        ]

        by_source: Dict[str, int] = {}
        by_binary: Dict[str, int] = {}
        sys_count = 0
        usr_count = 0

        for t in mock_tools:
            by_source[t.package_source.value] = by_source.get(t.package_source.value, 0) + 1
            by_binary[t.binary_type.value] = by_binary.get(t.binary_type.value, 0) + 1
            if t.ownership == ComponentOwnership.SYSTEM_MANAGED:
                sys_count += 1
            else:
                usr_count += 1

        return CliToolInventoryResult(
            tools=mock_tools,
            total_tools=len(mock_tools),
            system_managed_count=sys_count,
            user_managed_count=usr_count,
            by_package_source=by_source,
            by_binary_type=by_binary,
            scanned_roots=["/usr/bin", "/opt/homebrew/bin", str(Path.home() / ".cargo" / "bin"), str(Path.home() / ".local" / "bin")],
            observed_at=observed_at,
            provenance_source="mock_cli_inventory",
            scan_proves_safe=False,
        )

    @classmethod
    def compute_inventory_delta(
        cls,
        previous: CliToolInventoryResult,
        current: CliToolInventoryResult,
    ) -> CliToolInventoryDelta:
        """Compute state transitions between consecutive inventory snapshots (INV-CLI-08)."""
        prev_map: Dict[str, CliToolProfile] = {t.symlink_path: t for t in previous.tools}
        curr_map: Dict[str, CliToolProfile] = {t.symlink_path: t for t in current.tools}

        added: List[CliToolProfile] = []
        updated: List[CliToolProfile] = []
        removed: List[str] = []
        unchanged_count = 0

        for sym_path, curr_tool in curr_map.items():
            if sym_path not in prev_map:
                added.append(curr_tool)
            else:
                prev_tool = prev_map[sym_path]
                if (
                    curr_tool.canonical_path != prev_tool.canonical_path
                    or curr_tool.package_version != prev_tool.package_version
                    or curr_tool.file_size_bytes != prev_tool.file_size_bytes
                    or curr_tool.modified_epoch_ms != prev_tool.modified_epoch_ms
                ):
                    updated.append(curr_tool)
                else:
                    unchanged_count += 1

        for sym_path in prev_map:
            if sym_path not in curr_map:
                removed.append(sym_path)

        return CliToolInventoryDelta(
            added=added,
            updated=updated,
            removed=removed,
            unchanged_count=unchanged_count,
            previous_scan_timestamp=previous.observed_at,
            current_scan_timestamp=current.observed_at,
            scan_proves_safe=False,
        )

    @classmethod
    def persist_to_database(
        cls,
        result: CliToolInventoryResult,
        db_path: Path,
        device_id: str = "dev-macos-host",
    ) -> int:
        """Persist CLI tool inventory profiles into SQLite application_profiles table (INV-CLI-09)."""
        import sqlite3

        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        persisted_count = 0

        try:
            with conn:
                for tool in result.tools:
                    app_prof = tool.to_application_profile(device_id)
                    row = app_prof.to_db_row(device_id)
                    columns = list(row.keys())
                    placeholders = ", ".join("?" for _ in columns)
                    col_names = ", ".join(columns)
                    values = [row[c] for c in columns]

                    # UPSERT into application_profiles
                    sql = f"""
                    INSERT INTO application_profiles ({col_names})
                    VALUES ({placeholders})
                    ON CONFLICT(profile_urn) DO UPDATE SET
                        display_name = excluded.display_name,
                        version = excluded.version,
                        executable_path = excluded.executable_path,
                        architecture = excluded.architecture,
                        ownership = excluded.ownership,
                        app_category = excluded.app_category,
                        package_source = excluded.package_source,
                        observed_at = excluded.observed_at,
                        metadata_json = excluded.metadata_json,
                        scan_proves_safe = 0
                    """
                    conn.execute(sql, values)
                    persisted_count += 1
        finally:
            conn.close()

        return persisted_count
