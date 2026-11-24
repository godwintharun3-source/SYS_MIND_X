"""SYSTEM MIND X — Application Dependency and Dynamic Library Mapping Engine.

Day 098: Map applications to declared and observed dependencies.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.

Invariants:
- INV-DEP-01: Dual-Mode Dependency Introspection (declared Mach-O & observed runtime).
- INV-DEP-02: Strictly Typed Dependency Taxonomy (DependencyCategory, DetectionNature, LinkageType).
- INV-DEP-03: Component Ownership & ABI Breakage Protection (SC-02: user-managed protection).
- INV-DEP-04: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe = False / 0).
- INV-DEP-05: Non-Surveillance Privacy Boundary (SC-04: no personal user content or memory scraping).
- INV-DEP-06: Zero Ambient Shell Authority (SC-01: pure Python Mach-O parsing & safe subprocess).
- INV-DEP-07: RPATH & Bundle Resolution (resolving @rpath, @executable_path, @loader_path).
- INV-DEP-08: Relational Persistence & Aggregation (migration 0029 & summary view).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
)
from system_mind.database.connection import DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.dependency_mapper")

# Mach-O load command constants
LC_LOAD_DYLIB = 0x0C
LC_LOAD_WEAK_DYLIB = 0x18 | 0x80000000
LC_REEXPORT_DYLIB = 0x1F | 0x80000000
LC_LOAD_UPWARD_DYLIB = 0x23 | 0x80000000
LC_RPATH = 0x1C | 0x80000000
LC_RPATH_ALT = 0x1C


class DependencyCategory(str, Enum):
    """Categorization of an application dependency."""

    SYSTEM_FRAMEWORK = "SYSTEM_FRAMEWORK"        # macOS system frameworks (/System/Library/Frameworks, /usr/lib)
    BUNDLED_FRAMEWORK = "BUNDLED_FRAMEWORK"      # Embedded in .app/Contents/Frameworks or bundle root
    USER_SHARED_LIBRARY = "USER_SHARED_LIBRARY"  # User-installed shared libs (/usr/local/lib, /opt/homebrew)
    PACKAGE_DEPENDENCY = "PACKAGE_DEPENDENCY"    # Explicit package manager dependency
    DYNAMIC_PLUGIN = "DYNAMIC_PLUGIN"            # Dynamically loaded plugin/bundle
    UNKNOWN = "UNKNOWN"


class DetectionNature(str, Enum):
    """How the dependency relationship was identified."""

    DECLARED = "DECLARED"    # Statically declared in Mach-O headers or metadata
    OBSERVED = "OBSERVED"    # Observed loaded at runtime in active process
    BOTH = "BOTH"            # Statically declared and verified active at runtime


class LinkageType(str, Enum):
    """Linkage mechanism between application and dependency."""

    DYNAMIC_LINK = "DYNAMIC_LINK"    # LC_LOAD_DYLIB standard dynamic link
    WEAK_LINK = "WEAK_LINK"          # LC_LOAD_WEAK_DYLIB weak/optional link
    REEXPORT = "REEXPORT"            # LC_REEXPORT_DYLIB re-exported library
    RUNTIME_LOAD = "RUNTIME_LOAD"    # dlopen / runtime loaded dynamic module


def validate_privacy_boundary(path: str) -> None:
    """Validate that path does not violate non-surveillance boundary (SC-04)."""
    norm_path = path.lower().replace("\\", "/")

    # Reject personal user folders
    personal_patterns = [
        r"^/users/[^/]+/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
        r"^/home/[^/]+/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
        r"^~/(?:documents|desktop|downloads|pictures|movies|music)(?:/.*)?$",
    ]
    for pattern in personal_patterns:
        if re.match(pattern, norm_path):
            raise ValueError(
                f"Privacy Boundary Violation (SC-04): Dependency inspection targeting "
                f"personal user directories is strictly prohibited: '{path}'"
            )

    # Reject private credentials
    cred_patterns = [
        r"^/users/[^/]+/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
        r"^/home/[^/]+/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
        r"^~/\.(?:ssh|aws|gnupg|kube)(?:/.*)?$",
    ]
    for pattern in cred_patterns:
        if re.match(pattern, norm_path):
            raise ValueError(
                f"Privacy Boundary Violation (SC-04): Dependency inspection targeting "
                f"private credential stores is strictly prohibited: '{path}'"
            )

    # Reject document file extensions
    doc_extensions = (".docx", ".pdf", ".pages", ".xlsx", ".pptx", ".key", ".txt", ".rtf")
    if norm_path.endswith(doc_extensions):
        raise ValueError(
            f"Privacy Boundary Violation (SC-04): Dependency inspection targeting "
            f"user document formats is strictly prohibited: '{path}'"
        )


def format_version(ver_int: int) -> str:
    """Convert Mach-O 32-bit version number to major.minor.patch string."""
    if ver_int <= 0:
        return ""
    major = (ver_int >> 16) & 0xFFFF
    minor = (ver_int >> 8) & 0xFF
    patch = ver_int & 0xFF
    return f"{major}.{minor}.{patch}"


@dataclass(frozen=True)
class RawDependencyDeclaration:
    """Statically parsed dependency declaration from Mach-O load command."""

    raw_path: str
    linkage_type: LinkageType = LinkageType.DYNAMIC_LINK
    compatibility_version: str = ""
    current_version: str = ""


def categorize_dependency_path(raw_path: str, resolved_path: Optional[str] = None) -> Tuple[DependencyCategory, bool]:
    """Categorize a dependency path and determine if it is system provided."""
    target = (resolved_path or raw_path).strip()
    norm = target.replace("\\", "/")

    # System Frameworks & Libraries
    if (
        norm.startswith("/System/Library/")
        or norm.startswith("/System/Volumes/")
        or norm.startswith("/usr/lib/")
        or norm.startswith("/Library/Apple/")
    ):
        return DependencyCategory.SYSTEM_FRAMEWORK, True

    # Bundled Frameworks
    if (
        raw_path.startswith(("@rpath", "@executable_path", "@loader_path"))
        or "/Contents/Frameworks/" in norm
        or "/Contents/MacOS/" in norm
    ):
        return DependencyCategory.BUNDLED_FRAMEWORK, False

    # User Shared Libraries (Homebrew, MacPorts, /usr/local)
    if (
        norm.startswith("/opt/homebrew/")
        or norm.startswith("/usr/local/")
        or norm.startswith("/opt/local/")
        or norm.startswith("/opt/")
    ):
        return DependencyCategory.USER_SHARED_LIBRARY, False

    # Package dependencies
    if (
        "/node_modules/" in norm
        or "/site-packages/" in norm
        or "/.venv/" in norm
        or "/.cargo/" in norm
        or "/.npm-global/" in norm
        or "/.pipx/" in norm
    ):
        return DependencyCategory.PACKAGE_DEPENDENCY, False

    # Dynamic plugins
    if "/Library/Application Support/" in norm or "/PlugIns/" in norm:
        return DependencyCategory.DYNAMIC_PLUGIN, False

    return DependencyCategory.UNKNOWN, False


def resolve_rpath_variable(
    raw_path: str,
    executable_path: str,
    rpaths: Optional[List[str]] = None,
    bundle_root: Optional[str] = None,
) -> Optional[str]:
    """Resolve @executable_path, @loader_path, and @rpath tokens to absolute filesystem paths."""
    if not executable_path:
        return None

    exec_p = Path(executable_path).resolve()
    exec_dir = exec_p.parent
    loader_dir = exec_dir

    candidate = raw_path

    # Handle @executable_path
    if candidate.startswith("@executable_path"):
        rel_sub = candidate[len("@executable_path"):].lstrip("/")
        resolved = (exec_dir / rel_sub).resolve()
        return str(resolved)

    # Handle @loader_path
    if candidate.startswith("@loader_path"):
        rel_sub = candidate[len("@loader_path"):].lstrip("/")
        resolved = (loader_dir / rel_sub).resolve()
        return str(resolved)

    # Handle @rpath
    if candidate.startswith("@rpath"):
        rel_sub = candidate[len("@rpath"):].lstrip("/")

        # Search provided rpaths first
        if rpaths:
            for rpath in rpaths:
                resolved_rpath = resolve_rpath_variable(rpath, str(exec_p), rpaths=None, bundle_root=bundle_root) or rpath
                test_p = Path(resolved_rpath) / rel_sub
                if test_p.exists():
                    return str(test_p.resolve())

        # Fallback to bundle_root or standard bundle Frameworks directory: .app/Contents/Frameworks
        if bundle_root:
            bf = Path(bundle_root) / "Contents" / "Frameworks"
            if (bf / rel_sub).exists():
                return str((bf / rel_sub).resolve())
            return str((bf / rel_sub).resolve())

        if "/Contents/MacOS" in str(exec_dir):
            bundle_frameworks = exec_dir.parent / "Frameworks"
            test_p = bundle_frameworks / rel_sub
            if test_p.exists():
                return str(test_p.resolve())

        # Return synthesized path under bundle frameworks if exists
        synthesized = (exec_dir.parent / "Frameworks" / rel_sub).resolve()
        return str(synthesized)

    return candidate


def parse_macho_load_commands(binary_path: str) -> Tuple[List[RawDependencyDeclaration], List[str]]:
    """Parse Mach-O binary headers in pure Python to extract load command dependencies and rpaths.

    Safely reads Mach-O headers (64-bit, 32-bit, Universal Fat) without executing the binary.
    """
    validate_privacy_boundary(binary_path)

    p = Path(binary_path)
    if not p.is_file():
        return [], []

    declarations: List[RawDependencyDeclaration] = []
    rpaths: List[str] = []

    try:
        with open(p, "rb") as f:
            header = f.read(32)
            if len(header) < 4:
                return [], []

            magic = struct.unpack(">I", header[:4])[0]

            # 1. Fat / Universal Binary handling
            if magic in (0xCAFEBABE, 0xBEBAFECA):
                is_be = (magic == 0xCAFEBABE)
                endian = ">" if is_be else "<"
                nfat_arch = struct.unpack(f"{endian}I", header[4:8])[0]
                # Read first slice
                f.seek(8)
                arch_bytes = f.read(20)
                if len(arch_bytes) >= 20:
                    cputype, cpusubtype, offset, size, align = struct.unpack(f"{endian}IIIII", arch_bytes)
                    f.seek(offset)
                    header = f.read(32)
                    magic = struct.unpack(">I", header[:4])[0]

            # 2. Inspect Mach-O 32-bit / 64-bit
            is_64 = magic in (0xFEEDFACF, 0xCFFAEDFE)
            is_32 = magic in (0xFEEDFACE, 0xCEFAEDFE)

            if not (is_64 or is_32):
                # Non-Mach-O binary or script
                return _fallback_otool_inspection(binary_path)

            endian = ">" if magic in (0xFEEDFACF, 0xFEEDFACE) else "<"

            if is_64:
                if len(header) < 32:
                    return [], []
                magic_val, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved = struct.unpack(
                    f"{endian}IIIIIIII", header
                )
                cmd_offset = 32
            else:
                if len(header) < 28:
                    return [], []
                magic_val, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags = struct.unpack(
                    f"{endian}IIIIIII", header[:28]
                )
                cmd_offset = 28

            f.seek(cmd_offset)
            cmd_data = f.read(sizeofcmds)

            cur = 0
            for _ in range(ncmds):
                if cur + 8 > len(cmd_data):
                    break
                cmd, cmdsize = struct.unpack(f"{endian}II", cmd_data[cur : cur + 8])
                if cmdsize < 8 or cur + cmdsize > len(cmd_data):
                    break

                # LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LOAD_UPWARD_DYLIB
                if cmd in (LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LOAD_UPWARD_DYLIB):
                    if cur + 24 <= len(cmd_data):
                        name_offset, timestamp, current_version, compat_version = struct.unpack(
                            f"{endian}IIII", cmd_data[cur + 8 : cur + 24]
                        )
                        str_start = cur + name_offset
                        str_end = cur + cmdsize
                        if str_start < str_end:
                            raw_str_bytes = cmd_data[str_start:str_end].split(b"\x00")[0]
                            dep_str = raw_str_bytes.decode("utf-8", errors="replace").strip()
                            if dep_str:
                                if cmd == LC_LOAD_WEAK_DYLIB:
                                    link_type = LinkageType.WEAK_LINK
                                elif cmd == LC_REEXPORT_DYLIB:
                                    link_type = LinkageType.REEXPORT
                                else:
                                    link_type = LinkageType.DYNAMIC_LINK

                                declarations.append(
                                    RawDependencyDeclaration(
                                        raw_path=dep_str,
                                        linkage_type=link_type,
                                        compatibility_version=format_version(compat_version),
                                        current_version=format_version(current_version),
                                    )
                                )

                # LC_RPATH
                elif cmd in (LC_RPATH, LC_RPATH_ALT):
                    if cur + 12 <= len(cmd_data):
                        path_offset = struct.unpack(f"{endian}I", cmd_data[cur + 8 : cur + 12])[0]
                        str_start = cur + path_offset
                        str_end = cur + cmdsize
                        if str_start < str_end:
                            rpath_bytes = cmd_data[str_start:str_end].split(b"\x00")[0]
                            rpath_str = rpath_bytes.decode("utf-8", errors="replace").strip()
                            if rpath_str:
                                rpaths.append(rpath_str)

                cur += cmdsize

    except (OSError, struct.error, UnicodeDecodeError):
        pass

    if not declarations and sys.platform == "darwin":
        return _fallback_otool_inspection(binary_path)

    return declarations, rpaths


def _fallback_otool_inspection(binary_path: str) -> Tuple[List[RawDependencyDeclaration], List[str]]:
    """Safe non-shell fallback invocation of /usr/bin/otool -L on Darwin."""
    if sys.platform != "darwin" or not os.path.exists("/usr/bin/otool"):
        return [], []

    try:
        res = subprocess.run(
            ["/usr/bin/otool", "-L", binary_path],
            capture_output=True,
            text=True,
            check=False,
            timeout=5.0,
        )
        if res.returncode != 0:
            return [], []

        declarations: List[RawDependencyDeclaration] = []
        lines = res.stdout.strip().splitlines()
        # Skip first line (header)
        for line in lines[1:]:
            line_str = line.strip()
            if not line_str:
                continue
            # Format: <path> (compatibility version X.X.X, current version Y.Y.Y)
            match = re.match(r"^(\S+)\s+\(compatibility version ([\d\.]+),\s*current version ([\d\.]+)\)", line_str)
            if match:
                dep_path = match.group(1)
                compat_ver = match.group(2)
                curr_ver = match.group(3)
                declarations.append(
                    RawDependencyDeclaration(
                        raw_path=dep_path,
                        linkage_type=LinkageType.DYNAMIC_LINK,
                        compatibility_version=compat_ver,
                        current_version=curr_ver,
                    )
                )
            else:
                dep_path = line_str.split()[0]
                declarations.append(
                    RawDependencyDeclaration(
                        raw_path=dep_path,
                        linkage_type=LinkageType.DYNAMIC_LINK,
                    )
                )
        return declarations, []
    except (subprocess.SubprocessError, OSError):
        return [], []


@dataclass(frozen=True)
class ApplicationDependencyEntry:
    """Strongly typed record modeling a declared or observed application dependency."""

    mapping_id: str
    device_id: str
    profile_urn: str
    app_id: str
    dependency_name: str
    dependency_path: str
    resolved_path: Optional[str]
    dependency_category: DependencyCategory
    detection_nature: DetectionNature
    linkage_type: LinkageType
    is_system_provided: bool
    is_user_managed_protected: bool
    path_exists: bool
    version_compatibility: str = ""
    mapped_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter invariants."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert entry to dictionary representation."""
        return {
            "mapping_id": self.mapping_id,
            "device_id": self.device_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "dependency_name": self.dependency_name,
            "dependency_path": self.dependency_path,
            "resolved_path": self.resolved_path,
            "dependency_category": self.dependency_category.value,
            "detection_nature": self.detection_nature.value,
            "linkage_type": self.linkage_type.value,
            "is_system_provided": self.is_system_provided,
            "is_user_managed_protected": self.is_user_managed_protected,
            "path_exists": self.path_exists,
            "version_compatibility": self.version_compatibility,
            "mapped_at": self.mapped_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self) -> Dict[str, Any]:
        """Convert entry to SQLite parameter dictionary for migration 0029."""
        return {
            "mapping_id": self.mapping_id,
            "device_id": self.device_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "dependency_name": self.dependency_name,
            "dependency_path": self.dependency_path,
            "resolved_path": self.resolved_path,
            "dependency_category": self.dependency_category.value,
            "detection_nature": self.detection_nature.value,
            "linkage_type": self.linkage_type.value,
            "is_system_provided": 1 if self.is_system_provided else 0,
            "is_user_managed_protected": 1 if self.is_user_managed_protected else 0,
            "path_exists": 1 if self.path_exists else 0,
            "version_compatibility": self.version_compatibility,
            "mapped_at": self.mapped_at,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_db_row(cls, row: sqlite3.Row) -> ApplicationDependencyEntry:
        """Hydrate entry from SQLite row."""
        return cls(
            mapping_id=row["mapping_id"],
            device_id=row["device_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            dependency_name=row["dependency_name"],
            dependency_path=row["dependency_path"],
            resolved_path=row["resolved_path"],
            dependency_category=DependencyCategory(row["dependency_category"]),
            detection_nature=DetectionNature(row["detection_nature"]),
            linkage_type=LinkageType(row["linkage_type"]),
            is_system_provided=bool(row["is_system_provided"]),
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            path_exists=bool(row["path_exists"]),
            version_compatibility=row["version_compatibility"] or "",
            mapped_at=row["mapped_at"],
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ApplicationDependencySummary:
    """Aggregated dependency footprint summary for an application profile."""

    profile_urn: str
    app_id: str
    total_dependency_count: int
    system_framework_count: int
    bundled_framework_count: int
    user_shared_library_count: int
    package_dependency_count: int
    declared_count: int
    observed_count: int
    missing_dependency_count: int
    is_user_managed_protected: bool
    last_mapped_at: str
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter invariants."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert summary to dictionary representation."""
        return {
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "total_dependency_count": self.total_dependency_count,
            "system_framework_count": self.system_framework_count,
            "bundled_framework_count": self.bundled_framework_count,
            "user_shared_library_count": self.user_shared_library_count,
            "package_dependency_count": self.package_dependency_count,
            "declared_count": self.declared_count,
            "observed_count": self.observed_count,
            "missing_dependency_count": self.missing_dependency_count,
            "is_user_managed_protected": self.is_user_managed_protected,
            "last_mapped_at": self.last_mapped_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_db_row(cls, row: sqlite3.Row) -> ApplicationDependencySummary:
        """Hydrate summary from SQLite row or view."""
        return cls(
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            total_dependency_count=int(row["total_dependency_count"]),
            system_framework_count=int(row["system_framework_count"]),
            bundled_framework_count=int(row["bundled_framework_count"]),
            user_shared_library_count=int(row["user_shared_library_count"]),
            package_dependency_count=int(row["package_dependency_count"]),
            declared_count=int(row["declared_count"]),
            observed_count=int(row["observed_count"]),
            missing_dependency_count=int(row["missing_dependency_count"]),
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            last_mapped_at=row["last_mapped_at"] or datetime.now(timezone.utc).isoformat(),
            scan_proves_safe=False,
        )


class ApplicationDependencyMapper:
    """Maps applications to statically declared and dynamically observed dependencies."""

    def __init__(
        self,
        conn: Optional[sqlite3.Connection] = None,
        database_manager: Optional[DatabaseConnectionManager] = None,
        device_id: str = "default",
    ) -> None:
        self._conn = conn
        self._database_manager = database_manager
        self._device_id = device_id

    @property
    def connection(self) -> Optional[sqlite3.Connection]:
        """Return the active SQLite connection."""
        return self._conn

    def _ensure_db_initialized(self, conn: sqlite3.Connection) -> None:
        """Ensure migration 0029 is applied to connection."""
        conn.row_factory = sqlite3.Row
        migrations_dir = Path(__file__).resolve().parent.parent / "database" / "migrations"
        if migrations_dir.exists():
            migrator = DatabaseMigrator(migrations_dir=migrations_dir)
            migrator.apply_all(conn)

    def map_application_dependencies(
        self,
        profile: ApplicationProfile,
        observed_libraries: Optional[List[str]] = None,
        conn: Optional[sqlite3.Connection] = None,
        save: bool = True,
    ) -> List[ApplicationDependencyEntry]:
        """Map statically declared and dynamically observed dependencies for an application profile."""
        profile_urn = f"urn:system_mind:app:{self._device_id}:{profile.app_id}"
        is_user_protected = profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Parse declared Mach-O load commands
        declared_decls: List[RawDependencyDeclaration] = []
        rpaths: List[str] = []
        if profile.executable_path and os.path.exists(profile.executable_path):
            declared_decls, rpaths = parse_macho_load_commands(profile.executable_path)

        # 2. Collect bundled frameworks if install_path is .app bundle
        if profile.install_path and os.path.isdir(profile.install_path):
            frameworks_dir = Path(profile.install_path) / "Contents" / "Frameworks"
            if frameworks_dir.is_dir():
                for item in frameworks_dir.glob("*.framework"):
                    fw_name = item.name
                    raw_fw_path = f"@rpath/{fw_name}"
                    if not any(d.raw_path.endswith(fw_name) for d in declared_decls):
                        declared_decls.append(
                            RawDependencyDeclaration(
                                raw_path=raw_fw_path,
                                linkage_type=LinkageType.DYNAMIC_LINK,
                            )
                        )

        # Map entries by resolved path / raw path to combine DECLARED + OBSERVED into BOTH
        mapped_dict: Dict[str, ApplicationDependencyEntry] = {}

        for decl in declared_decls:
            raw_path = decl.raw_path
            resolved = resolve_rpath_variable(raw_path, profile.executable_path, rpaths)
            dep_name = Path(raw_path).name or raw_path
            cat, is_sys = categorize_dependency_path(raw_path, resolved)
            path_exists = os.path.exists(resolved) if resolved else False

            entry = ApplicationDependencyEntry(
                mapping_id=str(uuid.uuid4()),
                device_id=self._device_id,
                profile_urn=profile_urn,
                app_id=profile.app_id,
                dependency_name=dep_name,
                dependency_path=raw_path,
                resolved_path=resolved,
                dependency_category=cat,
                detection_nature=DetectionNature.DECLARED,
                linkage_type=decl.linkage_type,
                is_system_provided=is_sys,
                is_user_managed_protected=is_user_protected,
                path_exists=path_exists,
                version_compatibility=decl.compatibility_version,
                mapped_at=now_iso,
                scan_proves_safe=False,
            )
            key = resolved or raw_path
            mapped_dict[key] = entry

        # 3. Incorporate observed runtime libraries
        if observed_libraries:
            for obs_path in observed_libraries:
                validate_privacy_boundary(obs_path)
                key = str(Path(obs_path).resolve()) if os.path.exists(obs_path) else obs_path
                dep_name = Path(obs_path).name or obs_path
                cat, is_sys = categorize_dependency_path(obs_path, key)
                path_exists = os.path.exists(key)

                if key in mapped_dict:
                    existing = mapped_dict[key]
                    # Upgrade to BOTH
                    mapped_dict[key] = ApplicationDependencyEntry(
                        mapping_id=existing.mapping_id,
                        device_id=existing.device_id,
                        profile_urn=existing.profile_urn,
                        app_id=existing.app_id,
                        dependency_name=existing.dependency_name,
                        dependency_path=existing.dependency_path,
                        resolved_path=existing.resolved_path,
                        dependency_category=existing.dependency_category,
                        detection_nature=DetectionNature.BOTH,
                        linkage_type=existing.linkage_type,
                        is_system_provided=existing.is_system_provided,
                        is_user_managed_protected=existing.is_user_managed_protected,
                        path_exists=existing.path_exists,
                        version_compatibility=existing.version_compatibility,
                        mapped_at=now_iso,
                        scan_proves_safe=False,
                    )
                else:
                    mapped_dict[key] = ApplicationDependencyEntry(
                        mapping_id=str(uuid.uuid4()),
                        device_id=self._device_id,
                        profile_urn=profile_urn,
                        app_id=profile.app_id,
                        dependency_name=dep_name,
                        dependency_path=obs_path,
                        resolved_path=key,
                        dependency_category=cat,
                        detection_nature=DetectionNature.OBSERVED,
                        linkage_type=LinkageType.RUNTIME_LOAD,
                        is_system_provided=is_sys,
                        is_user_managed_protected=is_user_protected,
                        path_exists=path_exists,
                        version_compatibility="",
                        mapped_at=now_iso,
                        scan_proves_safe=False,
                    )

        results = list(mapped_dict.values())

        if save:
            active_conn = conn or self._conn
            if active_conn is not None:
                self.save_dependency_mappings(results, conn=active_conn)

        return results

    def save_dependency_mappings(
        self,
        mappings: List[ApplicationDependencyEntry],
        conn: Optional[sqlite3.Connection] = None,
    ) -> int:
        """Persist application dependency mappings into migration 0029 schema."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        saved = 0
        for entry in mappings:
            row = entry.to_db_row()
            cursor.execute(
                """
                INSERT OR REPLACE INTO application_dependency_mappings (
                    mapping_id, device_id, profile_urn, app_id, dependency_name,
                    dependency_path, resolved_path, dependency_category, detection_nature,
                    linkage_type, is_system_provided, is_user_managed_protected, path_exists,
                    version_compatibility, mapped_at, scan_proves_safe
                ) VALUES (
                    :mapping_id, :device_id, :profile_urn, :app_id, :dependency_name,
                    :dependency_path, :resolved_path, :dependency_category, :detection_nature,
                    :linkage_type, :is_system_provided, :is_user_managed_protected, :path_exists,
                    :version_compatibility, :mapped_at, :scan_proves_safe
                )
                """,
                row,
            )
            saved += 1

        active_conn.commit()
        return saved

    def get_dependency_mappings(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        dependency_category: Optional[DependencyCategory] = None,
        missing_only: bool = False,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationDependencyEntry]:
        """Retrieve stored dependency mappings matching query filters."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM application_dependency_mappings WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
            if not profile_urn.startswith("urn:"):
                query += " AND (app_id = ? OR profile_urn = ?)"
                params.extend([profile_urn, profile_urn])
            else:
                query += " AND profile_urn = ?"
                params.append(profile_urn)
        elif app_id:
            query += " AND app_id = ?"
            params.append(app_id)

        if dependency_category is not None:
            query += " AND dependency_category = ?"
            params.append(dependency_category.value)

        if missing_only:
            query += " AND path_exists = 0"

        query += " ORDER BY dependency_category ASC, dependency_name ASC"

        cursor = active_conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()

        return [ApplicationDependencyEntry.from_db_row(r) for r in rows]

    def get_dependency_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationDependencySummary]:
        """Retrieve aggregated dependency summary from view v_application_dependency_summary."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM v_application_dependency_summary WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
            if not profile_urn.startswith("urn:"):
                query += " AND (app_id = ? OR profile_urn = ?)"
                params.extend([profile_urn, profile_urn])
            else:
                query += " AND profile_urn = ?"
                params.append(profile_urn)
        elif app_id:
            query += " AND app_id = ?"
            params.append(app_id)

        cursor = active_conn.cursor()
        cursor.execute(query, params)
        row = cursor.fetchone()
        if not row:
            return None

        return ApplicationDependencySummary.from_db_row(row)

    def list_dependency_summaries(
        self,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationDependencySummary]:
        """List all application dependency summaries."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        cursor = active_conn.cursor()
        cursor.execute("SELECT * FROM v_application_dependency_summary ORDER BY total_dependency_count DESC;")
        rows = cursor.fetchall()

        return [ApplicationDependencySummary.from_db_row(r) for r in rows]

    def evaluate_dependency_protection(
        self,
        dependency_path: str,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Dict[str, Any]:
        """Evaluate whether a shared dependency is protected from autonomous update/deletion (SC-02)."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        norm_path = dependency_path.strip()
        cat, is_sys = categorize_dependency_path(norm_path)
        cursor = active_conn.cursor()
        cursor.execute(
            """
            SELECT DISTINCT app_id, is_user_managed_protected
            FROM application_dependency_mappings
            WHERE dependency_path = ? OR resolved_path = ?;
            """,
            (norm_path, norm_path),
        )
        rows = cursor.fetchall()
        dependent_apps = [r["app_id"] for r in rows]
        is_protected = any(r["is_user_managed_protected"] == 1 for r in rows)

        if is_protected:
            rationale = (
                f"Dependency '{dependency_path}' is relied upon by USER_MANAGED application(s) "
                f"{dependent_apps}; autonomous update or modification is strictly barred under charter invariant SC-02."
            )
            return {
                "dependency_path": dependency_path,
                "dependency_category": cat.value,
                "is_system_provided": is_sys,
                "dependent_apps": dependent_apps,
                "dependent_app_count": len(dependent_apps),
                "dependent_user_apps": dependent_apps,
                "is_user_managed_protected": True,
                "is_autonomous_update_allowed": False,
                "is_autonomous_modification_allowed": False,
                "is_autonomous_deletion_allowed": False,
                "reason": rationale,
                "rationale": rationale,
                "scan_proves_safe": False,
            }

        rationale = (
            f"Dependency '{dependency_path}' is not associated with any protected user applications; "
            "system-level update policies apply."
        )
        return {
            "dependency_path": dependency_path,
            "dependency_category": cat.value,
            "is_system_provided": is_sys,
            "dependent_apps": dependent_apps,
            "dependent_app_count": len(dependent_apps),
            "dependent_user_apps": dependent_apps,
            "is_user_managed_protected": False,
            "is_autonomous_update_allowed": True,
            "is_autonomous_modification_allowed": True,
            "is_autonomous_deletion_allowed": False,
            "reason": rationale,
            "rationale": rationale,
            "scan_proves_safe": False,
        }

    def generate_mock_dependencies(
        self,
        profile_urn: str = "urn:system_mind:app:default:com.google.Chrome",
        app_id: str = "com.google.Chrome",
        device_id: str = "default",
    ) -> Tuple[List[ApplicationDependencyEntry], List[ApplicationDependencySummary]]:
        """Generate deterministic mock application dependencies for testing and simulation."""
        now_iso = datetime.now(timezone.utc).isoformat()
        entries = [
            ApplicationDependencyEntry(
                mapping_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=profile_urn,
                app_id=app_id,
                dependency_name="AppKit.framework",
                dependency_path="/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit",
                resolved_path="/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit",
                dependency_category=DependencyCategory.SYSTEM_FRAMEWORK,
                detection_nature=DetectionNature.BOTH,
                linkage_type=LinkageType.DYNAMIC_LINK,
                is_system_provided=True,
                is_user_managed_protected=True,
                path_exists=True,
                version_compatibility="45.0.0",
                mapped_at=now_iso,
                scan_proves_safe=False,
            ),
            ApplicationDependencyEntry(
                mapping_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=profile_urn,
                app_id=app_id,
                dependency_name="Foundation.framework",
                dependency_path="/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation",
                resolved_path="/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation",
                dependency_category=DependencyCategory.SYSTEM_FRAMEWORK,
                detection_nature=DetectionNature.BOTH,
                linkage_type=LinkageType.DYNAMIC_LINK,
                is_system_provided=True,
                is_user_managed_protected=True,
                path_exists=True,
                version_compatibility="300.0.0",
                mapped_at=now_iso,
                scan_proves_safe=False,
            ),
            ApplicationDependencyEntry(
                mapping_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=profile_urn,
                app_id=app_id,
                dependency_name="Google Chrome Framework.framework",
                dependency_path="@rpath/Google Chrome Framework.framework/Google Chrome Framework",
                resolved_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Google Chrome Framework",
                dependency_category=DependencyCategory.BUNDLED_FRAMEWORK,
                detection_nature=DetectionNature.DECLARED,
                linkage_type=LinkageType.DYNAMIC_LINK,
                is_system_provided=False,
                is_user_managed_protected=True,
                path_exists=True,
                version_compatibility="1.0.0",
                mapped_at=now_iso,
                scan_proves_safe=False,
            ),
            ApplicationDependencyEntry(
                mapping_id=str(uuid.uuid4()),
                device_id=device_id,
                profile_urn=profile_urn,
                app_id=app_id,
                dependency_name="libssl.3.dylib",
                dependency_path="/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
                resolved_path="/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
                dependency_category=DependencyCategory.USER_SHARED_LIBRARY,
                detection_nature=DetectionNature.OBSERVED,
                linkage_type=LinkageType.RUNTIME_LOAD,
                is_system_provided=False,
                is_user_managed_protected=True,
                path_exists=True,
                version_compatibility="3.0.0",
                mapped_at=now_iso,
                scan_proves_safe=False,
            ),
        ]

        summary = ApplicationDependencySummary(
            profile_urn=profile_urn,
            app_id=app_id,
            total_dependency_count=4,
            system_framework_count=2,
            bundled_framework_count=1,
            user_shared_library_count=1,
            package_dependency_count=0,
            declared_count=3,
            observed_count=3,
            missing_dependency_count=0,
            is_user_managed_protected=True,
            last_mapped_at=now_iso,
            scan_proves_safe=False,
        )

        return entries, [summary]

    # Backward-compatible and convenience alias
    generate_mock_dependency_mappings = generate_mock_dependencies

