"""Application version tracking, downgrade detection, and update ownership governance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    AppProfileCategory,
    ComponentOwnership,
    PackageSource,
)

logger = logging.getLogger("system_mind.applications.version_tracker")


class VersionTransitionType(str, Enum):
    """Categorization of an application version transition event."""

    INITIAL_DISCOVERY = "INITIAL_DISCOVERY"
    UPGRADE = "UPGRADE"
    DOWNGRADE = "DOWNGRADE"
    BUILD_UPDATE = "BUILD_UPDATE"
    REINSTALL_SAME_VERSION = "REINSTALL_SAME_VERSION"


class UpdateManagerType(str, Enum):
    """Attributed update mechanism or package manager responsible for application updates."""

    MACOS_SOFTWARE_UPDATE = "MACOS_SOFTWARE_UPDATE"
    MAC_APP_STORE = "MAC_APP_STORE"
    HOMEBREW_CASK = "HOMEBREW_CASK"
    HOMEBREW_FORMULA = "HOMEBREW_FORMULA"
    CARGO = "CARGO"
    PIPX = "PIPX"
    NPM_GLOBAL = "NPM_GLOBAL"
    VENDOR_AUTOUPDATE = "VENDOR_AUTOUPDATE"
    MANUAL_INSTALL = "MANUAL_INSTALL"
    UNKNOWN = "UNKNOWN"

    @classmethod
    def from_package_source(cls, source: PackageSource, path: str = "") -> UpdateManagerType:
        """Map PackageSource and installation path to authoritative UpdateManagerType."""
        if source == PackageSource.MAC_APP_STORE:
            return cls.MAC_APP_STORE
        if source == PackageSource.HOMEBREW_CASK:
            return cls.HOMEBREW_CASK
        if source == PackageSource.HOMEBREW_FORMULA:
            return cls.HOMEBREW_FORMULA
        if source == PackageSource.CARGO:
            return cls.CARGO
        if source == PackageSource.PIPX:
            return cls.PIPX
        if source == PackageSource.NPM_GLOBAL:
            return cls.NPM_GLOBAL
        if source == PackageSource.SYSTEM_PREINSTALLED:
            return cls.MACOS_SOFTWARE_UPDATE
        if source == PackageSource.MANUAL_DMG_PKG:
            return cls.MANUAL_INSTALL

        # Path heuristics
        path_lower = path.lower()
        if "/opt/homebrew/" in path_lower:
            return cls.HOMEBREW_FORMULA if "/bin/" in path_lower else cls.HOMEBREW_CASK
        if "/system/" in path_lower:
            return cls.MACOS_SOFTWARE_UPDATE
        if ".cargo/bin" in path_lower:
            return cls.CARGO
        if "pipx/venvs" in path_lower:
            return cls.PIPX

        return cls.UNKNOWN


def parse_version_tuple(version_str: str) -> Tuple[Union[int, str], ...]:
    """Parse a version string into a comparable tuple of integers and string segments."""
    cleaned = version_str.strip().lstrip("vV")
    if not cleaned:
        return (0,)

    # Split into primary version and pre-release/build markers
    parts = re.split(r"[-+~]", cleaned)
    main_part = parts[0]

    segments: List[Union[int, str]] = []
    for chunk in main_part.split("."):
        chunk_clean = chunk.strip()
        if chunk_clean.isdigit():
            segments.append(int(chunk_clean))
        else:
            # Extract leading digit prefix if mixed, e.g. "1beta" -> 1, "beta"
            match = re.match(r"^(\d+)(.*)$", chunk_clean)
            if match:
                segments.append(int(match.group(1)))
                if match.group(2):
                    segments.append(match.group(2))
            else:
                segments.append(chunk_clean)

    return tuple(segments) if segments else (0,)


def compare_versions(v1: str, v2: str) -> int:
    """Compare two version strings.

    Returns:
        1 if v1 > v2 (v1 is newer)
        -1 if v1 < v2 (v1 is older)
        0 if v1 == v2 (identical)
    """
    if v1 == v2:
        return 0

    t1 = parse_version_tuple(v1)
    t2 = parse_version_tuple(v2)

    # Normalize lengths with zero-padding for numeric comparison
    max_len = max(len(t1), len(t2))
    padded_t1 = list(t1) + [0] * (max_len - len(t1))
    padded_t2 = list(t2) + [0] * (max_len - len(t2))

    for a, b in zip(padded_t1, padded_t2):
        # Convert type mismatch to string comparison if needed
        if type(a) is not type(b):
            a_val, b_val = str(a), str(b)
        else:
            a_val, b_val = a, b

        if a_val > b_val:
            return 1
        elif a_val < b_val:
            return -1

    return 0


@dataclass(frozen=True)
class VersionTransitionRecord:
    """Audit record capturing an application version transition and update ownership attribution."""

    version_history_id: str
    profile_urn: str
    app_id: str
    previous_version: str
    new_version: str
    previous_build_version: str = ""
    new_build_version: str = ""
    transition_type: VersionTransitionType = VersionTransitionType.INITIAL_DISCOVERY
    update_ownership_tier: ComponentOwnership = ComponentOwnership.USER_MANAGED
    update_manager: UpdateManagerType = UpdateManagerType.UNKNOWN
    is_autonomous_update_allowed: bool = False
    detected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    evidence_source: str = "inventory:scan"
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe must always be False."""
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def is_downgrade(self) -> bool:
        """Return True if this transition represents a version downgrade anomaly."""
        return self.transition_type == VersionTransitionType.DOWNGRADE

    @property
    def downgrade_reason(self) -> str:
        """Provide audit rationale when a downgrade is detected."""
        if self.is_downgrade:
            return f"Detected version rollback anomaly from {self.previous_version} to {self.new_version}"
        return ""

    @property
    def ownership(self) -> ComponentOwnership:
        """Alias for update_ownership_tier."""
        return self.update_ownership_tier

    @property
    def transition_timestamp(self) -> str:
        """Alias for detected_at."""
        return self.detected_at

    def to_dict(self) -> Dict[str, Any]:
        """Serialize version transition record to dictionary representation."""
        return {
            "version_history_id": self.version_history_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "previous_version": self.previous_version,
            "new_version": self.new_version,
            "previous_build_version": self.previous_build_version,
            "new_build_version": self.new_build_version,
            "transition_type": self.transition_type.value,
            "is_downgrade": self.is_downgrade,
            "downgrade_reason": self.downgrade_reason,
            "update_ownership_tier": self.update_ownership_tier.value,
            "update_manager": self.update_manager.value,
            "is_autonomous_update_allowed": self.is_autonomous_update_allowed,
            "detected_at": self.detected_at,
            "evidence_source": self.evidence_source,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self) -> Dict[str, Any]:
        """Convert record to parameter mapping for SQLite migration 0026 insertion."""
        return {
            "version_history_id": self.version_history_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "previous_version": self.previous_version,
            "new_version": self.new_version,
            "previous_build_version": self.previous_build_version,
            "new_build_version": self.new_build_version,
            "transition_type": self.transition_type.value,
            "update_ownership_tier": self.update_ownership_tier.value,
            "update_manager": self.update_manager.value,
            "is_autonomous_update_allowed": 1 if self.is_autonomous_update_allowed else 0,
            "detected_at": self.detected_at,
            "evidence_source": self.evidence_source,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_db_row(cls, row: Any) -> VersionTransitionRecord:
        """Construct record from SQLite row representation."""
        return cls(
            version_history_id=row["version_history_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            previous_version=row["previous_version"],
            new_version=row["new_version"],
            previous_build_version=row["previous_build_version"],
            new_build_version=row["new_build_version"],
            transition_type=VersionTransitionType(row["transition_type"]),
            update_ownership_tier=ComponentOwnership(row["update_ownership_tier"]),
            update_manager=UpdateManagerType(row["update_manager"]),
            is_autonomous_update_allowed=bool(row["is_autonomous_update_allowed"]),
            detected_at=row["detected_at"],
            evidence_source=row["evidence_source"],
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ApplicationVersionDelta:
    """Consolidated delta report summarizing version transitions across an inventory scan."""

    upgrades: List[VersionTransitionRecord] = field(default_factory=list)
    downgrades: List[VersionTransitionRecord] = field(default_factory=list)
    build_updates: List[VersionTransitionRecord] = field(default_factory=list)
    new_installations: List[VersionTransitionRecord] = field(default_factory=list)
    reinstalls: List[VersionTransitionRecord] = field(default_factory=list)
    unchanged_count: int = 0
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe must always be False."""
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def total_transitions(self) -> int:
        """Total number of detected state transitions."""
        return (
            len(self.upgrades)
            + len(self.downgrades)
            + len(self.build_updates)
            + len(self.new_installations)
            + len(self.reinstalls)
        )

    @property
    def total_scanned(self) -> int:
        """Total applications scanned in the inventory."""
        return self.total_transitions + self.unchanged_count

    @property
    def upgrades_count(self) -> int:
        return len(self.upgrades)

    @property
    def downgrades_count(self) -> int:
        return len(self.downgrades)

    @property
    def build_updates_count(self) -> int:
        return len(self.build_updates)

    @property
    def new_installations_count(self) -> int:
        return len(self.new_installations)

    @property
    def initial_discoveries_count(self) -> int:
        return len(self.new_installations)

    @property
    def reinstalls_count(self) -> int:
        return len(self.reinstalls)

    @property
    def transitions(self) -> List[VersionTransitionRecord]:
        return self.upgrades + self.downgrades + self.build_updates + self.new_installations + self.reinstalls

    def to_dict(self) -> Dict[str, Any]:
        """Serialize version delta report to dictionary representation."""
        return {
            "total_scanned": self.total_scanned,
            "total_transitions": self.total_transitions,
            "upgrades_count": self.upgrades_count,
            "downgrades_count": self.downgrades_count,
            "build_updates_count": self.build_updates_count,
            "new_installations_count": self.new_installations_count,
            "reinstalls_count": self.reinstalls_count,
            "unchanged_count": self.unchanged_count,
            "scan_proves_safe": self.scan_proves_safe,
            "upgrades": [r.to_dict() for r in self.upgrades],
            "downgrades": [r.to_dict() for r in self.downgrades],
            "build_updates": [r.to_dict() for r in self.build_updates],
            "new_installations": [r.to_dict() for r in self.new_installations],
            "reinstalls": [r.to_dict() for r in self.reinstalls],
        }


class ApplicationVersionTracker:
    """Manages application version transitions, downgrade auditing, and update ownership evaluation."""

    # Prohibited personal user directories enforcing non-surveillance boundary (SC-04)
    FORBIDDEN_USER_DIRECTORIES: Tuple[str, ...] = (
        "documents",
        "desktop",
        "downloads",
        "pictures",
        "music",
        "movies",
        ".ssh",
        ".aws",
        ".gnupg",
        ".config/secrets",
    )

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

    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn

    @property
    def connection(self) -> Optional[sqlite3.Connection]:
        """Return the active SQLite database connection."""
        return self._conn

    @classmethod
    def validate_privacy_boundary(cls, path: Union[Path, str]) -> Path:
        """Validate that path does not infringe upon personal user directories (SC-04)."""
        resolved = Path(path).expanduser().resolve()
        path_str = str(resolved).lower()

        # Reject prohibited file extensions (user documents)
        if resolved.suffix.lower() in cls.FORBIDDEN_EXTENSIONS:
            raise ValueError(
                f"Privacy boundary violation (SC-04): Cannot inspect user document '{resolved.name}'."
            )

        # Check for forbidden personal folder roots under user home
        home = str(Path.home()).lower()
        if path_str.startswith(home):
            rel_parts = [p.lower() for p in resolved.relative_to(Path.home()).parts]
            if rel_parts:
                first_part = rel_parts[0]
                if first_part in cls.FORBIDDEN_USER_DIRECTORIES:
                    raise ValueError(
                        f"Privacy boundary violation (SC-04): Path '{resolved}' falls within personal folder '{first_part}'."
                    )
                # Check for hidden credentials e.g. ~/.ssh/id_rsa
                for part in rel_parts:
                    if part in (".ssh", ".aws", ".gnupg", ".kube"):
                        raise ValueError(
                            f"Privacy boundary violation (SC-04): Path '{resolved}' targets private credential directory '{part}'."
                        )

        return resolved

    @classmethod
    def classify_transition(
        cls,
        previous_version: Optional[str],
        new_version: Optional[str] = "",
        previous_build: Optional[str] = "",
        new_build: Optional[str] = "",
    ) -> VersionTransitionType:
        """Deterministically classify the type of version transition."""
        prev_v = previous_version or ""
        prev_b = previous_build or ""
        new_v = new_version or ""
        new_b = new_build or ""

        if not prev_v and not prev_b:
            return VersionTransitionType.INITIAL_DISCOVERY

        comp = compare_versions(new_v, prev_v)
        if comp > 0:
            return VersionTransitionType.UPGRADE
        elif comp < 0:
            return VersionTransitionType.DOWNGRADE

        # Primary version is identical; check build numbers
        if prev_b or new_b:
            if prev_b != new_b:
                build_comp = compare_versions(new_b, prev_b)
                if build_comp > 0:
                    return VersionTransitionType.BUILD_UPDATE
                elif build_comp < 0:
                    return VersionTransitionType.DOWNGRADE
                return VersionTransitionType.BUILD_UPDATE

        return VersionTransitionType.REINSTALL_SAME_VERSION

    @classmethod
    def evaluate_update_permission(
        cls,
        ownership: ComponentOwnership,
        manager: Optional[UpdateManagerType] = None,
    ) -> Tuple[bool, str]:
        """Evaluate whether autonomous background updates are permitted for an ownership tier (SC-02).

        Returns:
            (is_allowed: bool, rationale: str)
        """
        if ownership == ComponentOwnership.USER_MANAGED:
            return (
                False,
                "USER_MANAGED components are strictly excluded from autonomous system updates (SC-02).",
            )
        elif ownership == ComponentOwnership.VENDOR_MANAGED:
            return (
                False,
                "VENDOR_MANAGED components must be updated via vendor-managed channels (SC-02).",
            )
        elif ownership == ComponentOwnership.SYSTEM_MANAGED:
            return (
                True,
                "SYSTEM_MANAGED component eligible for autonomous system patching under verified policy.",
            )
        return (False, "Unknown ownership tier; defaulting to autonomous update prohibition.")

    @classmethod
    def detect_update_manager(
        cls,
        ownership: ComponentOwnership,
        managed_by: Optional[str] = None,
        install_path: Optional[str] = None,
    ) -> UpdateManagerType:
        """Resolve UpdateManagerType from ownership and metadata."""
        if managed_by:
            try:
                return UpdateManagerType(managed_by)
            except ValueError:
                pass
            m_upper = managed_by.upper()
            for cand in UpdateManagerType:
                if cand.value in m_upper or m_upper in cand.value:
                    return cand

        # Fallback to path heuristics
        return UpdateManagerType.from_package_source(PackageSource.UNKNOWN, install_path or "")

    def record_version_transition(self, record: VersionTransitionRecord, conn: Optional[sqlite3.Connection] = None) -> None:
        """Persist a VersionTransitionRecord into SQLite migration 0026 table."""
        target_conn = conn or self._conn
        if target_conn is None:
            return

        sql = """
        INSERT INTO application_version_history (
            version_history_id, profile_urn, app_id, previous_version, new_version,
            previous_build_version, new_build_version, transition_type, update_ownership_tier,
            update_manager, is_autonomous_update_allowed, detected_at, evidence_source, scan_proves_safe
        ) VALUES (
            :version_history_id, :profile_urn, :app_id, :previous_version, :new_version,
            :previous_build_version, :new_build_version, :transition_type, :update_ownership_tier,
            :update_manager, :is_autonomous_update_allowed, :detected_at, :evidence_source, :scan_proves_safe
        );
        """
        target_conn.execute(sql, record.to_db_row())
        target_conn.commit()

    def record_transition(self, record: VersionTransitionRecord, conn: Optional[sqlite3.Connection] = None) -> None:
        """Alias for record_version_transition."""
        self.record_version_transition(record, conn=conn)

    def get_version_history(self, profile_urn: str) -> List[VersionTransitionRecord]:
        """Retrieve complete version transition timeline for an application profile."""
        if self._conn is None:
            return []

        sql = """
        SELECT * FROM application_version_history
        WHERE profile_urn = ? OR app_id = ?
        ORDER BY detected_at DESC;
        """
        cursor = self._conn.execute(sql, (profile_urn, profile_urn))
        return [VersionTransitionRecord.from_db_row(r) for r in cursor.fetchall()]

    def get_downgrades(self, device_id: Optional[str] = None) -> List[VersionTransitionRecord]:
        """Retrieve all recorded DOWNGRADE transition events for forensic auditing."""
        if self._conn is None:
            return []

        sql = """
        SELECT * FROM application_version_history
        WHERE transition_type = 'DOWNGRADE'
        ORDER BY detected_at DESC;
        """
        cursor = self._conn.execute(sql)
        return [VersionTransitionRecord.from_db_row(r) for r in cursor.fetchall()]

    def track_profile_update(
        self,
        current_profile: ApplicationProfile,
        previous_profile: Optional[ApplicationProfile] = None,
        device_id: str = "default",
        evidence_source: str = "inventory:scan",
        is_initial: bool = False,
    ) -> Optional[VersionTransitionRecord]:
        """Compare current profile against previous state, record transition, and enforce ownership."""
        profile_urn = f"urn:system_mind:app:{device_id}:{current_profile.app_id}"

        if is_initial:
            prev_version = ""
            prev_build = ""
            prev_ownership = current_profile.ownership
        elif previous_profile is not None:
            prev_version = previous_profile.version
            prev_build = previous_profile.build_version
            prev_ownership = previous_profile.ownership
        elif self._conn is not None:
            sql = "SELECT * FROM application_profiles WHERE profile_urn = ? LIMIT 1;"
            cursor = self._conn.execute(sql, (profile_urn,))
            row = cursor.fetchone()
            if row:
                prev_version = row["version"]
                prev_build = row["build_version"]
                prev_ownership = ComponentOwnership(row["ownership"])
            else:
                prev_version = ""
                prev_build = ""
                prev_ownership = current_profile.ownership
        else:
            prev_version = ""
            prev_build = ""
            prev_ownership = current_profile.ownership

        # Determine transition type
        transition_type = self.classify_transition(
            previous_version=prev_version,
            new_version=current_profile.version,
            previous_build=prev_build,
            new_build=current_profile.build_version,
        )

        # Attribute update manager
        update_mgr = UpdateManagerType.from_package_source(
            source=current_profile.package_source,
            path=current_profile.install_path or current_profile.executable_path,
        )

        # Evaluate autonomous update allowance (SC-02)
        is_allowed, _ = self.evaluate_update_permission(current_profile.ownership)

        record = VersionTransitionRecord(
            version_history_id=f"verhist:{uuid.uuid4().hex[:16]}",
            profile_urn=profile_urn,
            app_id=current_profile.app_id,
            previous_version=prev_version,
            new_version=current_profile.version,
            previous_build_version=prev_build,
            new_build_version=current_profile.build_version,
            transition_type=transition_type,
            update_ownership_tier=current_profile.ownership,
            update_manager=update_mgr,
            is_autonomous_update_allowed=is_allowed,
            detected_at=datetime.now(timezone.utc).isoformat(),
            evidence_source=evidence_source,
            scan_proves_safe=False,
        )

        if self._conn is not None:
            self.record_version_transition(record)

        return record

    def track_inventory_deltas(
        self,
        new_profiles: Sequence[ApplicationProfile],
        device_id: str = "default",
        evidence_source: str = "inventory:scan",
    ) -> ApplicationVersionDelta:
        """Compare a batch of newly collected application profiles against stored state."""
        upgrades: List[VersionTransitionRecord] = []
        downgrades: List[VersionTransitionRecord] = []
        build_updates: List[VersionTransitionRecord] = []
        new_installations: List[VersionTransitionRecord] = []
        reinstalls: List[VersionTransitionRecord] = []
        unchanged_count = 0

        for profile in new_profiles:
            profile_urn = f"urn:system_mind:app:{device_id}:{profile.app_id}"
            prev_row = None

            if self._conn is not None:
                cursor = self._conn.execute(
                    "SELECT version, build_version FROM application_profiles WHERE profile_urn = ? LIMIT 1;",
                    (profile_urn,),
                )
                prev_row = cursor.fetchone()

            if prev_row is None:
                # Initial discovery
                rec = self.track_profile_update(
                    current_profile=profile,
                    previous_profile=None,
                    device_id=device_id,
                    evidence_source=evidence_source,
                    is_initial=True,
                )
                if rec:
                    new_installations.append(rec)
            else:
                prev_v = prev_row["version"]
                prev_b = prev_row["build_version"]

                # Check if version or build changed
                if prev_v != profile.version or prev_b != profile.build_version:
                    rec = self.track_profile_update(
                        current_profile=profile,
                        previous_profile=None,
                        device_id=device_id,
                        evidence_source=evidence_source,
                    )
                    if rec:
                        if rec.transition_type == VersionTransitionType.UPGRADE:
                            upgrades.append(rec)
                        elif rec.transition_type == VersionTransitionType.DOWNGRADE:
                            downgrades.append(rec)
                        elif rec.transition_type == VersionTransitionType.BUILD_UPDATE:
                            build_updates.append(rec)
                        elif rec.transition_type == VersionTransitionType.REINSTALL_SAME_VERSION:
                            reinstalls.append(rec)
                else:
                    unchanged_count += 1

        return ApplicationVersionDelta(
            upgrades=upgrades,
            downgrades=downgrades,
            build_updates=build_updates,
            new_installations=new_installations,
            reinstalls=reinstalls,
            unchanged_count=unchanged_count,
            scan_proves_safe=False,
        )

    @classmethod
    def generate_mock_delta(cls) -> ApplicationVersionDelta:
        """Generate deterministic mock version delta for testing and demonstration."""
        t_now = "2026-11-24T12:00:00Z"
        upgrades = [
            VersionTransitionRecord(
                version_history_id="verhist:mock_upg_01",
                profile_urn="urn:system_mind:app:mock:com.google.Chrome",
                app_id="com.google.Chrome",
                previous_version="130.0.6723.91",
                new_version="131.0.6778.86",
                previous_build_version="6723.91",
                new_build_version="6778.86",
                transition_type=VersionTransitionType.UPGRADE,
                update_ownership_tier=ComponentOwnership.USER_MANAGED,
                update_manager=UpdateManagerType.HOMEBREW_CASK,
                is_autonomous_update_allowed=False,
                detected_at=t_now,
                evidence_source="mock:test",
                scan_proves_safe=False,
            ),
            VersionTransitionRecord(
                version_history_id="verhist:mock_upg_02",
                profile_urn="urn:system_mind:app:mock:com.apple.Safari",
                app_id="com.apple.Safari",
                previous_version="17.6",
                new_version="18.0",
                previous_build_version="17618.3.11.11.5",
                new_build_version="18619.1.26.31.2",
                transition_type=VersionTransitionType.UPGRADE,
                update_ownership_tier=ComponentOwnership.SYSTEM_MANAGED,
                update_manager=UpdateManagerType.MACOS_SOFTWARE_UPDATE,
                is_autonomous_update_allowed=True,
                detected_at=t_now,
                evidence_source="mock:test",
                scan_proves_safe=False,
            ),
        ]
        downgrades = [
            VersionTransitionRecord(
                version_history_id="verhist:mock_dwn_01",
                profile_urn="urn:system_mind:app:mock:cli.node",
                app_id="cli.node",
                previous_version="22.11.0",
                new_version="20.18.0",
                previous_build_version="",
                new_build_version="",
                transition_type=VersionTransitionType.DOWNGRADE,
                update_ownership_tier=ComponentOwnership.USER_MANAGED,
                update_manager=UpdateManagerType.HOMEBREW_FORMULA,
                is_autonomous_update_allowed=False,
                detected_at=t_now,
                evidence_source="mock:test",
                scan_proves_safe=False,
            ),
        ]
        return ApplicationVersionDelta(
            upgrades=upgrades,
            downgrades=downgrades,
            build_updates=[],
            new_installations=[],
            reinstalls=[],
            unchanged_count=42,
            scan_proves_safe=False,
        )
