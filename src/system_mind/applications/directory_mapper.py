"""Application bundle and support directory mapping engine, footprint estimation, and privacy enforcement.

Invariants Enforced:
- INV-DIR-01: Deterministic Directory Categorization (strictly typed DirectoryCategory enum).
- INV-DIR-02: Non-Surveillance Privacy Boundary (SC-04: reject personal user folders and document extensions).
- INV-DIR-03: Universal 'Scan != Safe' Invariant (SC-03: scan_proves_safe must always be False/0).
- INV-DIR-04: Component Ownership Protection (SC-02: user-managed directories isolated from autonomous system maintenance).
- INV-DIR-05: Zero Ambient Shell Authority (SC-01: pure Python pathlib/os.scandir without du, find, ls, rm).
- INV-DIR-06: Traversal & Symlink Safety (depth limit, file count limit, non-follow symlinks, graceful error handling).
- INV-DIR-07: Dual-Scope Topology Resolution (segregation of system-wide /Library from user-level ~/Library).
- INV-DIR-08: Relational Referential Integrity (foreign key cascade to application_profiles).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
)
from system_mind.database.connection import DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.directory_mapper")


class DirectoryCategory(str, Enum):
    """Categorization of installed application files, support trees, and runtime storage."""

    BUNDLE_ROOT = "BUNDLE_ROOT"
    APPLICATION_SUPPORT = "APPLICATION_SUPPORT"
    PREFERENCES = "PREFERENCES"
    CACHES = "CACHES"
    LOGS = "LOGS"
    CONTAINER = "CONTAINER"
    GROUP_CONTAINER = "GROUP_CONTAINER"
    LAUNCH_AGENT = "LAUNCH_AGENT"
    SAVED_STATE = "SAVED_STATE"
    WEBKIT_STORAGE = "WEBKIT_STORAGE"
    CLI_BINARY = "CLI_BINARY"
    CLI_CONFIG = "CLI_CONFIG"
    CLI_DATA = "CLI_DATA"
    OTHER = "OTHER"


@dataclass(frozen=True)
class ApplicationDirectoryEntry:
    """Strongly-typed record of a directory or file associated with an application."""

    mapping_id: str
    profile_urn: str
    app_id: str
    directory_type: DirectoryCategory
    path: str
    is_user_level: bool
    path_exists: bool
    estimated_size_bytes: int = 0
    file_count: int = 0
    discovered_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter invariants upon instantiation."""
        # Non-negotiable charter invariant SC-03: Scan != Safe
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

        # Non-negotiable charter invariant SC-04: Non-surveillance boundary
        ApplicationDirectoryMapper.validate_privacy_boundary(self.path)

    @property
    def exists(self) -> bool:
        """Convenience property for path existence."""
        return self.path_exists

    def to_dict(self) -> Dict[str, Any]:
        """Convert entry to dictionary representation."""
        return {
            "mapping_id": self.mapping_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "directory_type": self.directory_type.value,
            "path": self.path,
            "is_user_level": self.is_user_level,
            "path_exists": self.path_exists,
            "exists": self.path_exists,
            "estimated_size_bytes": self.estimated_size_bytes,
            "file_count": self.file_count,
            "discovered_at": self.discovered_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self) -> Dict[str, Any]:
        """Convert entry to SQLite parameter row for migration 0027 insertion."""
        return {
            "mapping_id": self.mapping_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "directory_type": self.directory_type.value,
            "path": self.path,
            "is_user_level": 1 if self.is_user_level else 0,
            "path_exists": 1 if self.path_exists else 0,
            "estimated_size_bytes": int(self.estimated_size_bytes),
            "file_count": int(self.file_count),
            "discovered_at": self.discovered_at,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationDirectoryEntry:
        """Construct entry from dictionary representation."""
        path_exists = bool(data.get("path_exists", data.get("exists", False)))
        return cls(
            mapping_id=str(data["mapping_id"]),
            profile_urn=str(data["profile_urn"]),
            app_id=str(data["app_id"]),
            directory_type=DirectoryCategory(data["directory_type"]),
            path=str(data["path"]),
            is_user_level=bool(data["is_user_level"]),
            path_exists=path_exists,
            estimated_size_bytes=int(data.get("estimated_size_bytes", 0)),
            file_count=int(data.get("file_count", 0)),
            discovered_at=str(data.get("discovered_at", datetime.now(timezone.utc).isoformat())),
            scan_proves_safe=False,
        )

    @classmethod
    def from_db_row(cls, row: Any) -> ApplicationDirectoryEntry:
        """Construct entry from SQLite row representation."""
        return cls(
            mapping_id=row["mapping_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            directory_type=DirectoryCategory(row["directory_type"]),
            path=row["path"],
            is_user_level=bool(row["is_user_level"]),
            path_exists=bool(row["path_exists"]),
            estimated_size_bytes=int(row["estimated_size_bytes"]),
            file_count=int(row["file_count"]),
            discovered_at=row["discovered_at"],
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ApplicationFootprintSummary:
    """Consolidated footprint summary across all mapped directories of an application."""

    profile_urn: str
    app_id: str
    total_directories_mapped: int
    existing_directories_count: int
    total_estimated_size_bytes: int
    total_file_count: int
    last_mapped_at: str
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforce charter invariants upon instantiation."""
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert summary to dictionary representation."""
        return {
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "total_directories_mapped": self.total_directories_mapped,
            "existing_directories_count": self.existing_directories_count,
            "total_estimated_size_bytes": self.total_estimated_size_bytes,
            "total_file_count": self.total_file_count,
            "last_mapped_at": self.last_mapped_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationFootprintSummary:
        """Construct summary from dictionary representation."""
        return cls(
            profile_urn=str(data["profile_urn"]),
            app_id=str(data["app_id"]),
            total_directories_mapped=int(data["total_directories_mapped"]),
            existing_directories_count=int(data["existing_directories_count"]),
            total_estimated_size_bytes=int(data["total_estimated_size_bytes"]),
            total_file_count=int(data["total_file_count"]),
            last_mapped_at=str(data["last_mapped_at"]),
            scan_proves_safe=False,
        )

    @classmethod
    def from_db_row(cls, row: Any) -> ApplicationFootprintSummary:
        """Construct summary from SQLite row representation."""
        return cls(
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            total_directories_mapped=int(row["total_directories_mapped"]),
            existing_directories_count=int(row["existing_directories_count"]),
            total_estimated_size_bytes=int(row["total_estimated_size_bytes"] or 0),
            total_file_count=int(row["total_file_count"] or 0),
            last_mapped_at=str(row["last_mapped_at"] or datetime.now(timezone.utc).isoformat()),
            scan_proves_safe=False,
        )


def estimate_directory_footprint(
    path: Union[Path, str],
    max_depth: int = 5,
    max_files: int = 10000,
) -> Tuple[int, int]:
    """Estimate disk footprint (bytes, file count) without ambient shell or content inspection (SC-01, SC-04).

    Guarantees:
    - Pure Python os.scandir / pathlib without invoking `du`, `find`, or shell commands (SC-01).
    - Metadata-only inspection (st_size, is_file): never opens or reads file contents (SC-04).
    - Ignores directory symlinks to avoid recursion loops and escaping mapped paths (INV-DIR-06).
    - Gracefully catches PermissionError and FileNotFoundError without halting traversal.
    - Limits recursion depth and file counts to prevent unbounded resource consumption.
    """
    target = Path(path).expanduser().resolve()
    if not target.exists():
        return 0, 0

    if target.is_file():
        try:
            return target.stat().st_size, 1
        except (OSError, PermissionError):
            return 0, 1

    total_bytes = 0
    file_count = 0

    def _walk_dir(current_dir: Path, current_depth: int) -> None:
        nonlocal total_bytes, file_count

        if current_depth > max_depth or file_count >= max_files:
            return

        try:
            with os.scandir(current_dir) as iterator:
                for entry in iterator:
                    if file_count >= max_files:
                        break
                    try:
                        # Never follow symlinks
                        is_symlink = entry.is_symlink()
                        if is_symlink:
                            continue

                        if entry.is_file():
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                            file_count += 1
                        elif entry.is_dir():
                            _walk_dir(Path(entry.path), current_depth + 1)
                    except (PermissionError, FileNotFoundError, OSError):
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            return

    _walk_dir(target, 0)
    return total_bytes, file_count


class ApplicationDirectoryMapper:
    """Resolves and maps application bundles to their installed files and support directories."""

    # Explicit prohibited personal folders under user home (SC-04)
    FORBIDDEN_USER_DIRECTORIES: Tuple[str, ...] = (
        "documents",
        "desktop",
        "downloads",
        "pictures",
        "movies",
        "music",
    )

    # Prohibited personal credential or sensitive roots (SC-04)
    FORBIDDEN_CREDENTIAL_ROOTS: Tuple[str, ...] = (
        ".ssh",
        ".aws",
        ".gnupg",
        ".kube",
        ".password-store",
    )

    # Prohibited document file extensions (SC-04)
    FORBIDDEN_EXTENSIONS: Tuple[str, ...] = (
        ".doc",
        ".docx",
        ".pdf",
        ".pages",
        ".numbers",
        ".key",
        ".txt",
        ".rtf",
        ".csv",
        ".xlsx",
    )

    def __init__(
        self,
        conn: Optional[sqlite3.Connection] = None,
        database_manager: Optional[DatabaseConnectionManager] = None,
    ) -> None:
        self._conn = conn
        self._database_manager = database_manager

    @property
    def connection(self) -> Optional[sqlite3.Connection]:
        """Return the active SQLite connection."""
        return self._conn

    @classmethod
    def validate_privacy_boundary(cls, path: Union[Path, str]) -> Path:
        """Validate that a target path strictly complies with the non-surveillance boundary (SC-04).

        Raises:
            ValueError: If path infringes on personal documents or private credentials.
        """
        # String pre-check for common raw patterns before filesystem resolution
        raw_str = str(path).replace("\\", "/").lower()
        for forbidden in cls.FORBIDDEN_USER_DIRECTORIES:
            pattern = rf"(^|/)users/[^/]+/{forbidden}(/|$)"
            if re.search(pattern, raw_str):
                raise ValueError(
                    f"Privacy boundary violation (SC-04): Path '{path}' falls inside protected personal user directory '{forbidden}'."
                )

        for cred in cls.FORBIDDEN_CREDENTIAL_ROOTS:
            cred_clean = cred.lstrip(".")
            pattern = rf"(^|/)\.{cred_clean}(/|$)"
            if re.search(pattern, raw_str):
                raise ValueError(
                    f"Privacy boundary violation (SC-04): Path '{path}' targets private credential directory '{cred}'."
                )

        # File extension check
        for ext in cls.FORBIDDEN_EXTENSIONS:
            if raw_str.endswith(ext):
                raise ValueError(
                    f"Privacy boundary violation (SC-04): Cannot track user document with extension '{ext}'."
                )

        # Filesystem path resolution
        resolved = Path(path).expanduser()
        try:
            resolved_full = resolved.resolve()
        except (OSError, RuntimeError):
            resolved_full = resolved

        # Check relative to home if home is available
        try:
            home = Path.home().resolve()
            if resolved_full == home or home in resolved_full.parents:
                rel = resolved_full.relative_to(home)
                parts_lower = [p.lower() for p in rel.parts]
                if parts_lower:
                    if parts_lower[0] in cls.FORBIDDEN_USER_DIRECTORIES:
                        raise ValueError(
                            f"Privacy boundary violation (SC-04): Path '{resolved_full}' falls inside personal folder '{parts_lower[0]}'."
                        )
                    for part in parts_lower:
                        if part in cls.FORBIDDEN_CREDENTIAL_ROOTS:
                            raise ValueError(
                                f"Privacy boundary violation (SC-04): Path '{resolved_full}' targets private credential directory '{part}'."
                            )
        except (ValueError, RuntimeError):
            pass

        return resolved_full

    def _ensure_db_initialized(self, conn: sqlite3.Connection) -> None:
        """Ensure migration 0027 is applied to connection."""
        conn.row_factory = sqlite3.Row
        migrations_dir = Path(__file__).resolve().parent.parent / "database" / "migrations"
        if migrations_dir.exists():
            migrator = DatabaseMigrator(migrations_dir=migrations_dir)
            migrator.apply_all(conn)

    def resolve_gui_application_paths(
        self,
        bundle_id: Optional[str],
        display_name: str,
        install_path: str,
        user_home: Optional[Path] = None,
    ) -> List[Tuple[DirectoryCategory, Path, bool]]:
        """Resolve candidate support directories for a macOS GUI application."""
        home = user_home if user_home is not None else Path.home()
        clean_name = display_name.strip()
        bid = bundle_id.strip() if bundle_id else ""

        results: List[Tuple[DirectoryCategory, Path, bool]] = []
        seen_paths: Set[str] = set()

        def _add_candidate(category: DirectoryCategory, candidate_path: Path, is_user: bool) -> None:
            resolved_str = str(candidate_path.resolve() if candidate_path.exists() else candidate_path)
            if resolved_str not in seen_paths:
                seen_paths.add(resolved_str)
                results.append((category, candidate_path, is_user))

        # 1. BUNDLE_ROOT
        if install_path:
            p = Path(install_path)
            is_user_bundle = str(home) in str(p)
            _add_candidate(DirectoryCategory.BUNDLE_ROOT, p, is_user_bundle)

        # 2. APPLICATION_SUPPORT
        if clean_name:
            _add_candidate(DirectoryCategory.APPLICATION_SUPPORT, Path(f"/Library/Application Support/{clean_name}"), False)
            _add_candidate(DirectoryCategory.APPLICATION_SUPPORT, home / f"Library/Application Support/{clean_name}", True)
        if bid and bid != clean_name:
            _add_candidate(DirectoryCategory.APPLICATION_SUPPORT, Path(f"/Library/Application Support/{bid}"), False)
            _add_candidate(DirectoryCategory.APPLICATION_SUPPORT, home / f"Library/Application Support/{bid}", True)

        # 3. PREFERENCES
        if bid:
            _add_candidate(DirectoryCategory.PREFERENCES, Path(f"/Library/Preferences/{bid}.plist"), False)
            _add_candidate(DirectoryCategory.PREFERENCES, home / f"Library/Preferences/{bid}.plist", True)

        # 4. CACHES
        if bid:
            _add_candidate(DirectoryCategory.CACHES, Path(f"/Library/Caches/{bid}"), False)
            _add_candidate(DirectoryCategory.CACHES, home / f"Library/Caches/{bid}", True)
        elif clean_name:
            _add_candidate(DirectoryCategory.CACHES, home / f"Library/Caches/{clean_name}", True)

        # 5. LOGS
        if clean_name:
            _add_candidate(DirectoryCategory.LOGS, Path(f"/Library/Logs/{clean_name}"), False)
            _add_candidate(DirectoryCategory.LOGS, home / f"Library/Logs/{clean_name}", True)
        if bid and bid != clean_name:
            _add_candidate(DirectoryCategory.LOGS, Path(f"/Library/Logs/{bid}"), False)
            _add_candidate(DirectoryCategory.LOGS, home / f"Library/Logs/{bid}", True)

        # 6. CONTAINER (App Sandbox)
        if bid:
            _add_candidate(DirectoryCategory.CONTAINER, home / f"Library/Containers/{bid}", True)

        # 7. GROUP_CONTAINER
        if bid:
            _add_candidate(DirectoryCategory.GROUP_CONTAINER, home / f"Library/Group Containers/{bid}", True)

        # 8. LAUNCH_AGENT / DAEMON
        if bid:
            _add_candidate(DirectoryCategory.LAUNCH_AGENT, Path(f"/Library/LaunchAgents/{bid}.plist"), False)
            _add_candidate(DirectoryCategory.LAUNCH_AGENT, Path(f"/Library/LaunchDaemons/{bid}.plist"), False)
            _add_candidate(DirectoryCategory.LAUNCH_AGENT, home / f"Library/LaunchAgents/{bid}.plist", True)

        # 9. SAVED_STATE
        if bid:
            _add_candidate(DirectoryCategory.SAVED_STATE, home / f"Library/Saved Application State/{bid}.savedState", True)

        # 10. WEBKIT_STORAGE
        if bid:
            _add_candidate(DirectoryCategory.WEBKIT_STORAGE, home / f"Library/WebKit/{bid}", True)
            _add_candidate(DirectoryCategory.WEBKIT_STORAGE, home / f"Library/HTTPStorages/{bid}", True)

        return results

    def resolve_cli_tool_paths(
        self,
        executable_path: str,
        install_path: str,
        app_id: str,
        display_name: str,
        user_home: Optional[Path] = None,
    ) -> List[Tuple[DirectoryCategory, Path, bool]]:
        """Resolve candidate files and support paths for a command-line tool."""
        home = user_home if user_home is not None else Path.home()
        clean_name = display_name.strip() or app_id.strip()

        results: List[Tuple[DirectoryCategory, Path, bool]] = []
        seen_paths: Set[str] = set()

        def _add_candidate(category: DirectoryCategory, candidate_path: Path, is_user: bool) -> None:
            resolved_str = str(candidate_path.resolve() if candidate_path.exists() else candidate_path)
            if resolved_str not in seen_paths:
                seen_paths.add(resolved_str)
                results.append((category, candidate_path, is_user))

        # Binary executable
        binary_p = Path(executable_path or install_path)
        is_user_bin = str(home) in str(binary_p)
        _add_candidate(DirectoryCategory.CLI_BINARY, binary_p, is_user_bin)

        # XDG Base Directory specification paths
        tool_slug = clean_name.lower().replace(" ", "_")
        _add_candidate(DirectoryCategory.CLI_CONFIG, home / f".config/{tool_slug}", True)
        _add_candidate(DirectoryCategory.CLI_DATA, home / f".local/share/{tool_slug}", True)
        _add_candidate(DirectoryCategory.CACHES, home / f".cache/{tool_slug}", True)

        return results

    def map_application(
        self,
        profile: ApplicationProfile,
        user_home: Optional[Path] = None,
        calculate_sizes: bool = True,
        only_existing: bool = False,
        device_id: str = "default",
    ) -> List[ApplicationDirectoryEntry]:
        """Map an application profile to its directory entries across standard roots."""
        profile_urn = f"urn:system_mind:app:{device_id}:{profile.app_id}"
        is_cli = (
            profile.effective_category in (AppProfileCategory.USER_CLI_PACKAGE, AppProfileCategory.DEVELOPER_RUNTIME)
            or not profile.install_path.endswith(".app")
        )

        if is_cli:
            candidates = self.resolve_cli_tool_paths(
                executable_path=profile.executable_path,
                install_path=profile.install_path,
                app_id=profile.app_id,
                display_name=profile.display_name,
                user_home=user_home,
            )
        else:
            candidates = self.resolve_gui_application_paths(
                bundle_id=profile.bundle_id,
                display_name=profile.display_name,
                install_path=profile.install_path,
                user_home=user_home,
            )

        entries: List[ApplicationDirectoryEntry] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for category, path, is_user in candidates:
            # Validate non-surveillance privacy boundary (SC-04)
            self.validate_privacy_boundary(path)

            exists = path.exists()
            if only_existing and not exists:
                continue

            size_bytes = 0
            count = 0
            if exists and calculate_sizes:
                size_bytes, count = estimate_directory_footprint(path)

            entry = ApplicationDirectoryEntry(
                mapping_id=str(uuid.uuid4()),
                profile_urn=profile_urn,
                app_id=profile.app_id,
                directory_type=category,
                path=str(path),
                is_user_level=is_user,
                path_exists=exists,
                estimated_size_bytes=size_bytes,
                file_count=count,
                discovered_at=now_iso,
                scan_proves_safe=False,
            )
            entries.append(entry)

        return entries

    def save_directory_mappings(
        self,
        mappings: List[ApplicationDirectoryEntry],
        conn: Optional[sqlite3.Connection] = None,
    ) -> int:
        """Persist directory mappings into SQLite migration 0027 schema."""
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
                INSERT OR REPLACE INTO application_directory_mappings (
                    mapping_id, profile_urn, app_id, directory_type, path,
                    is_user_level, path_exists, estimated_size_bytes, file_count,
                    discovered_at, scan_proves_safe
                ) VALUES (
                    :mapping_id, :profile_urn, :app_id, :directory_type, :path,
                    :is_user_level, :path_exists, :estimated_size_bytes, :file_count,
                    :discovered_at, :scan_proves_safe
                )
                """,
                row,
            )
            saved += 1

        active_conn.commit()
        return saved

    def get_directory_mappings(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        directory_type: Optional[DirectoryCategory] = None,
        only_existing: bool = False,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationDirectoryEntry]:
        """Retrieve directory mappings matching filter criteria."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM application_directory_mappings WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
            query += " AND profile_urn = ?"
            params.append(profile_urn)
        elif app_id:
            query += " AND app_id = ?"
            params.append(app_id)

        if directory_type:
            query += " AND directory_type = ?"
            params.append(directory_type.value)

        if only_existing:
            query += " AND path_exists = 1"

        query += " ORDER BY directory_type ASC, is_user_level ASC, path ASC"

        cursor = active_conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()

        return [ApplicationDirectoryEntry.from_db_row(r) for r in rows]

    def get_footprint_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Optional[ApplicationFootprintSummary]:
        """Query consolidated footprint summary from view v_application_footprint_summary."""
        active_conn = conn or self._conn
        if active_conn is None:
            raise ValueError("No active database connection available.")

        self._ensure_db_initialized(active_conn)

        query = "SELECT * FROM v_application_footprint_summary WHERE 1=1"
        params: List[Any] = []

        if profile_urn:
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

        return ApplicationFootprintSummary.from_db_row(row)

    def evaluate_ownership_isolation(
        self,
        profile: ApplicationProfile,
    ) -> Dict[str, Any]:
        """Evaluate component ownership isolation (SC-02) for mapped application files."""
        is_user_managed = profile.ownership == ComponentOwnership.USER_MANAGED
        is_vendor_managed = profile.ownership == ComponentOwnership.VENDOR_MANAGED

        if is_user_managed or is_vendor_managed:
            return {
                "ownership": profile.ownership.value,
                "is_autonomous_maintenance_allowed": False,
                "is_autonomous_deletion_allowed": False,
                "reason": (
                    f"Component is {profile.ownership.value}; application directories and support files "
                    "are strictly isolated from autonomous system mutation or deletion under charter invariant SC-02."
                ),
                "scan_proves_safe": False,
            }

        return {
            "ownership": profile.ownership.value,
            "is_autonomous_maintenance_allowed": not profile.is_excluded_from_autonomous_updates,
            "is_autonomous_deletion_allowed": False,
            "reason": (
                "Component is SYSTEM_MANAGED; maintenance operations are governed by system update policy."
            ),
            "scan_proves_safe": False,
        }

    def generate_mock_footprint(
        self,
        app_id: str,
        display_name: str,
        profile_urn: Optional[str] = None,
        is_sandboxed: bool = False,
        device_id: str = "default",
    ) -> Tuple[List[ApplicationDirectoryEntry], ApplicationFootprintSummary]:
        """Generate a deterministic mock set of application directory mappings for testing and audits."""
        urn = profile_urn or f"urn:system_mind:app:{device_id}:{app_id}"
        now_iso = datetime.now(timezone.utc).isoformat()

        mock_specs = [
            (DirectoryCategory.BUNDLE_ROOT, f"/Applications/{display_name}.app", False, True, 184520960, 1420),
            (DirectoryCategory.APPLICATION_SUPPORT, f"/Library/Application Support/{display_name}", False, True, 12450816, 42),
            (DirectoryCategory.APPLICATION_SUPPORT, f"/Users/demo/Library/Application Support/{display_name}", True, True, 45283920, 118),
            (DirectoryCategory.PREFERENCES, f"/Users/demo/Library/Preferences/{app_id}.plist", True, True, 4096, 1),
            (DirectoryCategory.CACHES, f"/Users/demo/Library/Caches/{app_id}", True, True, 68157440, 560),
            (DirectoryCategory.LOGS, f"/Users/demo/Library/Logs/{display_name}", True, True, 2097152, 14),
            (DirectoryCategory.SAVED_STATE, f"/Users/demo/Library/Saved Application State/{app_id}.savedState", True, True, 524288, 6),
            (DirectoryCategory.LAUNCH_AGENT, f"/Library/LaunchAgents/{app_id}.plist", False, False, 0, 0),
        ]

        if is_sandboxed:
            mock_specs.append(
                (DirectoryCategory.CONTAINER, f"/Users/demo/Library/Containers/{app_id}", True, True, 94371840, 840)
            )

        entries: List[ApplicationDirectoryEntry] = []
        total_size = 0
        total_files = 0
        existing_count = 0

        for cat, path_str, is_user, exists, size_bytes, file_count in mock_specs:
            entry = ApplicationDirectoryEntry(
                mapping_id=str(uuid.uuid4()),
                profile_urn=urn,
                app_id=app_id,
                directory_type=cat,
                path=path_str,
                is_user_level=is_user,
                path_exists=exists,
                estimated_size_bytes=size_bytes,
                file_count=file_count,
                discovered_at=now_iso,
                scan_proves_safe=False,
            )
            entries.append(entry)
            if exists:
                existing_count += 1
                total_size += size_bytes
                total_files += file_count

        summary = ApplicationFootprintSummary(
            profile_urn=urn,
            app_id=app_id,
            total_directories_mapped=len(entries),
            existing_directories_count=existing_count,
            total_estimated_size_bytes=total_size,
            total_file_count=total_files,
            last_mapped_at=now_iso,
            scan_proves_safe=False,
        )

        return entries, summary
