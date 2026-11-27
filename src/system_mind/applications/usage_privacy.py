"""SYSTEM MIND X — Usage Metadata Collection Privacy Controls Engine (Day 107).

Provides operator-configurable, non-surveillance privacy governance over application
usage metadata collection across process associations, resource baselines, behaviour
observations, deviation events, directory mappings, and wire API responses.

Reuses Day 059 `MacPrivacyFilter` and Day 097 `sanitize_command_line` rather than
duplicating redaction engines, and enforces Charter Invariants SC-01, SC-02, SC-03,
SC-04, NG-02, NG-06, and AG-05.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import uuid

from system_mind.applications.models import ComponentOwnership
from system_mind.applications.process_associator import sanitize_command_line
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger
from system_mind.macos.privacy_filter import MacPrivacyFilter
from system_mind.macos.privacy_models import (
    PrivacyFilterAuditRecord,
    PrivacyScrubbingLevel,
)

logger = get_logger("system_mind.applications.usage_privacy")

GLOBAL_APP_SENTINEL = "__GLOBAL__"

# ---------------------------------------------------------------------------
# Enumerations & Non-Surveillance Constants
# ---------------------------------------------------------------------------


class UsagePrivacyMode(str, Enum):
    """Operator-selected privacy collection posture for application usage metadata."""

    OFF_EXCLUDED = "OFF_EXCLUDED"
    AGGREGATE_ONLY = "AGGREGATE_ONLY"
    STRICT_MINIMAL = "STRICT_MINIMAL"
    BALANCED_PSEUDONYMIZED = "BALANCED_PSEUDONYMIZED"


class UsageTelemetryFacet(str, Enum):
    """Configurable coarse telemetry facets permitted within SC-04 boundaries."""

    PROCESS_TELEMETRY = "PROCESS_TELEMETRY"
    COMMAND_LINE_ARGS = "COMMAND_LINE_ARGS"
    RESOURCE_BASELINES = "RESOURCE_BASELINES"
    DIRECTORY_FOOTPRINT = "DIRECTORY_FOOTPRINT"
    BEHAVIOUR_OBSERVATIONS = "BEHAVIOUR_OBSERVATIONS"
    DEVIATION_EVENTS = "DEVIATION_EVENTS"
    NETWORK_METADATA = "NETWORK_METADATA"
    WINDOW_TITLES = "WINDOW_TITLES"
    WORKFLOW_TAGS = "WORKFLOW_TAGS"


class ProhibitedSurveillanceCategory(str, Enum):
    """Surveillance categories permanently blocked by SC-04, NG-02, and NG-06."""

    KEYSTROKES = "KEYSTROKES"
    SCREEN_CAPTURE_OCR = "SCREEN_CAPTURE_OCR"
    CLIPBOARD = "CLIPBOARD"
    BROWSER_HISTORY = "BROWSER_HISTORY"
    RAW_PACKET_PAYLOAD = "RAW_PACKET_PAYLOAD"
    PERSONAL_DOCUMENTS = "PERSONAL_DOCUMENTS"
    CREDENTIAL_VAULT = "CREDENTIAL_VAULT"


class PlatformPrivacyCapabilityStatus(str, Enum):
    """Platform readiness & OS permission status for usage metadata collection."""

    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    DENIED_TCC = "DENIED_TCC"
    UNSUPPORTED = "UNSUPPORTED"


class PrivacyActionType(str, Enum):
    """Auditable event types stored in usage_privacy_redaction_events."""

    POLICY_UPDATED = "POLICY_UPDATED"
    TELEMETRY_FILTERED = "TELEMETRY_FILTERED"
    USAGE_METADATA_PURGED = "USAGE_METADATA_PURGED"
    COLLECTION_BLOCKED = "COLLECTION_BLOCKED"
    RETENTION_PRUNED = "RETENTION_PRUNED"


FORBIDDEN_SURVEILLANCE_KEYS: Tuple[str, ...] = (
    "keystroke",
    "keystrokes",
    "screen_capture",
    "screen_ocr",
    "screen_content",
    "screenshot",
    "clipboard",
    "browser_history",
    "browsing_history",
    "packet_payload",
    "raw_packet",
    "audio_stream",
    "audio_buffer",
    "document_content",
    "file_content",
    "password",
    "passwd",
    "private_key",
    "secret",
    "cookie",
    "token",
)

FORBIDDEN_PERSONAL_DIR_NAMES: Set[str] = {
    "documents",
    "desktop",
    "downloads",
    "pictures",
    "movies",
    "music",
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
}

FORBIDDEN_DOCUMENT_EXTENSIONS: Set[str] = {
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".pptx",
    ".ppt",
    ".pdf",
    ".pages",
    ".numbers",
    ".key",
    ".keynote",
    ".odt",
    ".rtf",
    ".txt",
}

_MODE_PRESETS: Dict[UsagePrivacyMode, Dict[str, Any]] = {
    UsagePrivacyMode.OFF_EXCLUDED: {
        "collect_process_telemetry": False,
        "collect_command_line_args": False,
        "collect_resource_baselines": False,
        "collect_behaviour_observations": False,
        "collect_network_metadata": False,
        "retain_raw_paths": False,
        "strip_window_titles": True,
        "pseudonymize_usernames": True,
        "retention_days": 0,
        "consent_granted": False,
    },
    UsagePrivacyMode.AGGREGATE_ONLY: {
        "collect_process_telemetry": False,
        "collect_command_line_args": False,
        "collect_resource_baselines": True,
        "collect_behaviour_observations": True,
        "collect_network_metadata": False,
        "retain_raw_paths": False,
        "strip_window_titles": True,
        "pseudonymize_usernames": True,
        "retention_days": 30,
        "consent_granted": True,
    },
    UsagePrivacyMode.STRICT_MINIMAL: {
        "collect_process_telemetry": True,
        "collect_command_line_args": False,
        "collect_resource_baselines": True,
        "collect_behaviour_observations": True,
        "collect_network_metadata": False,
        "retain_raw_paths": False,
        "strip_window_titles": True,
        "pseudonymize_usernames": True,
        "retention_days": 14,
        "consent_granted": True,
    },
    UsagePrivacyMode.BALANCED_PSEUDONYMIZED: {
        "collect_process_telemetry": True,
        "collect_command_line_args": False,
        "collect_resource_baselines": True,
        "collect_behaviour_observations": True,
        "collect_network_metadata": True,
        "retain_raw_paths": False,
        "strip_window_titles": True,
        "pseudonymize_usernames": True,
        "retention_days": 30,
        "consent_granted": True,
    },
}

_SCRUB_LEVEL_BY_MODE: Dict[UsagePrivacyMode, PrivacyScrubbingLevel] = {
    UsagePrivacyMode.OFF_EXCLUDED: PrivacyScrubbingLevel.STRICT,
    UsagePrivacyMode.AGGREGATE_ONLY: PrivacyScrubbingLevel.STRICT,
    UsagePrivacyMode.STRICT_MINIMAL: PrivacyScrubbingLevel.STRICT,
    UsagePrivacyMode.BALANCED_PSEUDONYMIZED: PrivacyScrubbingLevel.BALANCED,
}


# ---------------------------------------------------------------------------
# Shared Privacy Validation Helpers (SC-04)
# ---------------------------------------------------------------------------


def validate_usage_path_boundary(path_str: str) -> bool:
    """Validate that a path does not cross personal user folders or sensitive vaults (SC-04).

    Raises ValueError on any personal directory, credential vault, or user document extension.
    """
    if not path_str:
        return True

    norm = path_str.strip().lower().replace("\\", "/")
    home = os.path.expanduser("~").lower().replace("\\", "/")

    # Reject forbidden document extensions anywhere in path leaf
    _, ext = os.path.splitext(norm)
    if ext in FORBIDDEN_DOCUMENT_EXTENSIONS:
        raise ValueError(
            f"SC-04 Privacy Boundary Violation: Cannot collect personal document format '{ext}': {path_str}"
        )

    # Reject explicit /Users/<u/<dir>, /home/<u/<dir>, ~/<dir>, C:/Users/<u/<dir>
    dir_regex = (
        r"(?:^/(?:users|home)/[^/]+|^c:/users/[^/]+|^~)/(?P<folder>documents|desktop|downloads|"
        r"pictures|movies|music|\.ssh|\.aws|\.gnupg|\.kube)(?:/.*)?$"
    )
    if re.search(dir_regex, norm):
        raise ValueError(
            f"SC-04 Privacy Boundary Violation: Usage collection in personal folder or credential vault is prohibited: {path_str}"
        )

    if norm.startswith(home + "/") or norm == home:
        rel = os.path.relpath(norm, home)
        first = rel.split("/")[0] if rel else ""
        if first in FORBIDDEN_PERSONAL_DIR_NAMES:
            raise ValueError(
                f"SC-04 Privacy Boundary Violation: Folder '{first}' is excluded from collection: {path_str}"
            )

    return True


def is_prohibited_surveillance_key(key_name: str) -> bool:
    """Return True if a metadata key name represents prohibited surveillance content."""
    lowered = key_name.strip().lower()
    return any(tok in lowered for tok in FORBIDDEN_SURVEILLANCE_KEYS)


def reject_prohibited_surveillance(
    *,
    requested_facets: Optional[Iterable[str]] = None,
    metadata_keys: Optional[Iterable[str]] = None,
    paths: Optional[Iterable[str]] = None,
) -> None:
    """Hard-reject any attempt to request or ingest permanently prohibited surveillance telemetry."""
    if requested_facets:
        prohibited_names = {c.value.lower() for c in ProhibitedSurveillanceCategory}
        for facet in requested_facets:
            norm_f = str(facet).strip().lower()
            if norm_f in prohibited_names or is_prohibited_surveillance_key(norm_f):
                raise ValueError(
                    f"Charter Invariant Violation (SC-04 / NG-02): Prohibited surveillance facet '{facet}' cannot be enabled."
                )

    if metadata_keys:
        for k in metadata_keys:
            if is_prohibited_surveillance_key(str(k)):
                raise ValueError(
                    f"Charter Invariant Violation (SC-04 / NG-02): Prohibited metadata key '{k}' cannot be collected."
                )

    if paths:
        for p in paths:
            validate_usage_path_boundary(str(p))


# ---------------------------------------------------------------------------
# Strongly Typed Domain Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UsagePrivacyPolicy:
    """Global or per-application usage metadata collection privacy policy."""

    policy_id: str
    device_id: str
    scope: str  # "GLOBAL" or "APP"
    app_id: str
    profile_urn: Optional[str] = None
    privacy_mode: UsagePrivacyMode = UsagePrivacyMode.BALANCED_PSEUDONYMIZED
    collect_process_telemetry: bool = True
    collect_command_line_args: bool = False
    collect_resource_baselines: bool = True
    collect_behaviour_observations: bool = True
    collect_network_metadata: bool = True
    retain_raw_paths: bool = False
    strip_window_titles: bool = True
    pseudonymize_usernames: bool = True
    retention_days: int = 30
    consent_granted: bool = True
    is_user_managed_protected: bool = True
    updated_by: str = "operator:local"
    reason: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.scope not in ("GLOBAL", "APP"):
            raise ValueError(f"Invalid policy scope '{self.scope}': must be GLOBAL or APP.")
        if not (0 <= self.retention_days <= 3650):
            raise ValueError(f"retention_days must be within [0, 3650], got {self.retention_days}.")
        if not self.app_id or not self.app_id.strip():
            raise ValueError("app_id cannot be empty.")

    @property
    def is_collection_paused(self) -> bool:
        """Whether all runtime usage telemetry collection is paused/excluded."""
        return self.privacy_mode == UsagePrivacyMode.OFF_EXCLUDED or not self.consent_granted

    @classmethod
    def from_mode(
        cls,
        mode: UsagePrivacyMode,
        *,
        app_id: str = GLOBAL_APP_SENTINEL,
        device_id: str = "default",
        profile_urn: Optional[str] = None,
        is_user_managed_protected: bool = True,
        updated_by: str = "operator:local",
        reason: str = "",
        policy_id: Optional[str] = None,
    ) -> UsagePrivacyPolicy:
        """Construct a policy initialized with safe defaults for the requested privacy mode."""
        preset = _MODE_PRESETS[mode]
        scope = "GLOBAL" if app_id == GLOBAL_APP_SENTINEL else "APP"
        now_iso = datetime.now(timezone.utc).isoformat()
        return cls(
            policy_id=policy_id or f"privpol_{uuid.uuid4().hex[:14]}",
            device_id=device_id,
            scope=scope,
            app_id=app_id,
            profile_urn=profile_urn,
            privacy_mode=mode,
            collect_process_telemetry=bool(preset["collect_process_telemetry"]),
            collect_command_line_args=bool(preset["collect_command_line_args"]),
            collect_resource_baselines=bool(preset["collect_resource_baselines"]),
            collect_behaviour_observations=bool(preset["collect_behaviour_observations"]),
            collect_network_metadata=bool(preset["collect_network_metadata"]),
            retain_raw_paths=bool(preset["retain_raw_paths"]),
            strip_window_titles=bool(preset["strip_window_titles"]),
            pseudonymize_usernames=bool(preset["pseudonymize_usernames"]),
            retention_days=int(preset["retention_days"]),
            consent_granted=bool(preset["consent_granted"]),
            is_user_managed_protected=is_user_managed_protected,
            updated_by=updated_by,
            reason=reason,
            created_at=now_iso,
            updated_at=now_iso,
            scan_proves_safe=False,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize policy to wire-safe JSON dictionary."""
        return {
            "policy_id": self.policy_id,
            "device_id": self.device_id,
            "scope": self.scope,
            "app_id": self.app_id,
            "profile_urn": self.profile_urn,
            "privacy_mode": self.privacy_mode.value,
            "is_collection_paused": self.is_collection_paused,
            "collect_process_telemetry": self.collect_process_telemetry,
            "collect_command_line_args": self.collect_command_line_args,
            "collect_resource_baselines": self.collect_resource_baselines,
            "collect_behaviour_observations": self.collect_behaviour_observations,
            "collect_network_metadata": self.collect_network_metadata,
            "retain_raw_paths": self.retain_raw_paths,
            "strip_window_titles": self.strip_window_titles,
            "pseudonymize_usernames": self.pseudonymize_usernames,
            "retention_days": self.retention_days,
            "consent_granted": self.consent_granted,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_blocking_allowed": False,
            "is_permanently_prohibited_surveillance": True,
            "updated_by": self.updated_by,
            "reason": self.reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "scan_proves_safe": False,
        }


@dataclass(frozen=True)
class UsageCollectionDecision:
    """Deterministic decision explaining whether and how a usage facet may be collected."""

    allowed: bool
    app_id: str
    facet: UsageTelemetryFacet
    effective_mode: UsagePrivacyMode
    reason: str
    redaction_required: bool
    aggregate_only: bool
    platform_status: PlatformPrivacyCapabilityStatus = PlatformPrivacyCapabilityStatus.SUPPORTED
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "app_id": self.app_id,
            "facet": self.facet.value,
            "effective_mode": self.effective_mode.value,
            "reason": self.reason,
            "redaction_required": self.redaction_required,
            "aggregate_only": self.aggregate_only,
            "platform_status": self.platform_status.value,
            "scan_proves_safe": False,
        }


@dataclass(frozen=True)
class UsagePrivacyFilterResult:
    """Result of sanitizing/filtering usage telemetry payload under an active policy."""

    sanitized_payload: Any
    audit: PrivacyFilterAuditRecord
    policy_applied: UsagePrivacyPolicy
    fields_stripped: Tuple[str, ...]
    collection_blocked: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sanitized_payload": self.sanitized_payload,
            "audit": self.audit.to_dict(),
            "policy_applied": self.policy_applied.to_dict(),
            "fields_stripped": list(self.fields_stripped),
            "collection_blocked": self.collection_blocked,
            "scan_proves_safe": False,
        }


@dataclass(frozen=True)
class UsageMetadataPurgeResult:
    """Auditable outcome of purging collected runtime usage telemetry for one application."""

    app_id: str
    device_id: str
    deleted_processes: int
    deleted_resource_baselines: int
    deleted_behaviour_baselines: int
    deleted_deviations: int
    structural_profile_preserved: bool = True
    ownership_protection_preserved: bool = True
    purged_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def total_deleted(self) -> int:
        return (
            self.deleted_processes
            + self.deleted_resource_baselines
            + self.deleted_behaviour_baselines
            + self.deleted_deviations
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_id": self.app_id,
            "device_id": self.device_id,
            "deleted_processes": self.deleted_processes,
            "deleted_resource_baselines": self.deleted_resource_baselines,
            "deleted_behaviour_baselines": self.deleted_behaviour_baselines,
            "deleted_deviations": self.deleted_deviations,
            "total_deleted": self.total_deleted,
            "structural_profile_preserved": self.structural_profile_preserved,
            "ownership_protection_preserved": self.ownership_protection_preserved,
            "purged_at": self.purged_at,
            "scan_proves_safe": False,
        }


@dataclass(frozen=True)
class UsagePrivacySummary:
    """Aggregated system privacy posture across application profiles."""

    device_id: str
    global_mode: UsagePrivacyMode
    global_retention_days: int
    total_profiles: int
    excluded_apps_count: int
    aggregate_only_apps_count: int
    strict_minimal_apps_count: int
    balanced_apps_count: int
    custom_overrides_count: int
    total_redactions_recorded: int
    total_purged_records: int
    platform_status: PlatformPrivacyCapabilityStatus
    prohibited_categories: Tuple[str, ...] = tuple(c.value for c in ProhibitedSurveillanceCategory)
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "global_mode": self.global_mode.value,
            "global_retention_days": self.global_retention_days,
            "total_profiles": self.total_profiles,
            "excluded_apps_count": self.excluded_apps_count,
            "aggregate_only_apps_count": self.aggregate_only_apps_count,
            "strict_minimal_apps_count": self.strict_minimal_apps_count,
            "balanced_apps_count": self.balanced_apps_count,
            "custom_overrides_count": self.custom_overrides_count,
            "total_redactions_recorded": self.total_redactions_recorded,
            "total_purged_records": self.total_purged_records,
            "platform_status": self.platform_status.value,
            "prohibited_categories": list(self.prohibited_categories),
            "scan_proves_safe": False,
        }


# ---------------------------------------------------------------------------
# Privacy Controls Engine
# ---------------------------------------------------------------------------


class UsagePrivacyController:
    """Deterministic manager for application usage metadata privacy policies, scrubbing, and purging."""

    def __init__(
        self,
        db_conn: Optional[sqlite3.Connection] = None,
        *,
        salt: str = "system-mind-usage-privacy",
        platform_name: str = "darwin",
        tcc_authorized: bool = True,
    ) -> None:
        """Initialize controller with optional SQLite connection and platform flags."""
        if db_conn is not None:
            self._conn = db_conn
        else:
            cfg = DatabaseConfig(db_path=":memory:")
            self._conn = DatabaseConnectionManager.connect(cfg)
            migrator = DatabaseMigrator(config=cfg)
            migrator.apply_all(self._conn)

        self._salt = salt
        self._platform_name = platform_name.lower().strip() or "darwin"
        self._tcc_authorized = tcc_authorized

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    @property
    def platform_status(self) -> PlatformPrivacyCapabilityStatus:
        """Report honest OS/TCC capability status for usage metadata collection (AG-05)."""
        if self._platform_name not in ("darwin", "macos"):
            return PlatformPrivacyCapabilityStatus.UNSUPPORTED
        if not self._tcc_authorized:
            return PlatformPrivacyCapabilityStatus.DENIED_TCC
        return PlatformPrivacyCapabilityStatus.SUPPORTED

    def _table_exists(self, table_name: str) -> bool:
        cur = self._conn.cursor()
        cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
            (table_name,),
        )
        return cur.fetchone() is not None

    def _resolve_profile_meta(self, app_id: str, device_id: str) -> Tuple[Optional[str], bool]:
        if app_id == GLOBAL_APP_SENTINEL or not self._table_exists("application_profiles"):
            return None, True
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT profile_urn, ownership
            FROM application_profiles
            WHERE device_id = ? AND (app_id = ? OR profile_urn = ? OR bundle_id = ?)
            LIMIT 1
            """,
            (device_id, app_id, app_id, app_id),
        )
        row = cur.fetchone()
        if row is None:
            return None, True
        is_protected = row["ownership"] in (
            ComponentOwnership.USER_MANAGED.value,
            ComponentOwnership.VENDOR_MANAGED.value,
        )
        return str(row["profile_urn"]), is_protected

    def _row_to_policy(self, row: sqlite3.Row) -> UsagePrivacyPolicy:
        return UsagePrivacyPolicy(
            policy_id=str(row["policy_id"]),
            device_id=str(row["device_id"]),
            scope=str(row["scope"]),
            app_id=str(row["app_id"]),
            profile_urn=row["profile_urn"],
            privacy_mode=UsagePrivacyMode(str(row["privacy_mode"])),
            collect_process_telemetry=bool(row["collect_process_telemetry"]),
            collect_command_line_args=bool(row["collect_command_line_args"]),
            collect_resource_baselines=bool(row["collect_resource_baselines"]),
            collect_behaviour_observations=bool(row["collect_behaviour_observations"]),
            collect_network_metadata=bool(row["collect_network_metadata"]),
            retain_raw_paths=bool(row["retain_raw_paths"]),
            strip_window_titles=bool(row["strip_window_titles"]),
            pseudonymize_usernames=bool(row["pseudonymize_usernames"]),
            retention_days=int(row["retention_days"]),
            consent_granted=bool(row["consent_granted"]),
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            updated_by=str(row["updated_by"]),
            reason=str(row["reason"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            scan_proves_safe=False,
        )

    def get_global_policy(self, device_id: str = "default") -> UsagePrivacyPolicy:
        """Retrieve global default usage privacy policy (returns BALANCED default if none persisted)."""
        if self._table_exists("usage_privacy_policies"):
            cur = self._conn.cursor()
            cur.execute(
                """
                SELECT * FROM usage_privacy_policies
                WHERE device_id = ? AND scope = 'GLOBAL' AND app_id = ?
                LIMIT 1
                """,
                (device_id, GLOBAL_APP_SENTINEL),
            )
            row = cur.fetchone()
            if row is not None:
                return self._row_to_policy(row)

        return UsagePrivacyPolicy.from_mode(
            UsagePrivacyMode.BALANCED_PSEUDONYMIZED,
            app_id=GLOBAL_APP_SENTINEL,
            device_id=device_id,
            reason="Default non-surveillance usage metadata policy",
        )

    def get_effective_policy(
        self,
        app_id: str,
        device_id: str = "default",
    ) -> UsagePrivacyPolicy:
        """Return app-specific privacy policy override if defined, else fall back to global policy."""
        if app_id != GLOBAL_APP_SENTINEL and self._table_exists("usage_privacy_policies"):
            cur = self._conn.cursor()
            cur.execute(
                """
                SELECT * FROM usage_privacy_policies
                WHERE device_id = ? AND scope = 'APP' AND (app_id = ? OR profile_urn = ?)
                LIMIT 1
                """,
                (device_id, app_id, app_id),
            )
            row = cur.fetchone()
            if row is not None:
                return self._row_to_policy(row)

        global_pol = self.get_global_policy(device_id=device_id)
        if app_id == GLOBAL_APP_SENTINEL:
            return global_pol

        urn, is_protected = self._resolve_profile_meta(app_id, device_id)
        return UsagePrivacyPolicy(
            policy_id=global_pol.policy_id,
            device_id=device_id,
            scope="APP",
            app_id=app_id,
            profile_urn=urn,
            privacy_mode=global_pol.privacy_mode,
            collect_process_telemetry=global_pol.collect_process_telemetry,
            collect_command_line_args=global_pol.collect_command_line_args,
            collect_resource_baselines=global_pol.collect_resource_baselines,
            collect_behaviour_observations=global_pol.collect_behaviour_observations,
            collect_network_metadata=global_pol.collect_network_metadata,
            retain_raw_paths=global_pol.retain_raw_paths,
            strip_window_titles=global_pol.strip_window_titles,
            pseudonymize_usernames=global_pol.pseudonymize_usernames,
            retention_days=global_pol.retention_days,
            consent_granted=global_pol.consent_granted,
            is_user_managed_protected=is_protected,
            updated_by=global_pol.updated_by,
            reason=global_pol.reason,
            created_at=global_pol.created_at,
            updated_at=global_pol.updated_at,
            scan_proves_safe=False,
        )

    def list_policies(self, device_id: str = "default") -> List[UsagePrivacyPolicy]:
        """List all persisted global and per-application privacy policies."""
        if not self._table_exists("usage_privacy_policies"):
            return [self.get_global_policy(device_id=device_id)]
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT * FROM usage_privacy_policies
            WHERE device_id = ?
            ORDER BY CASE WHEN scope = 'GLOBAL' THEN 0 ELSE 1 END, app_id ASC
            """,
            (device_id,),
        )
        rows = cur.fetchall()
        if not rows:
            return [self.get_global_policy(device_id=device_id)]
        return [self._row_to_policy(r) for r in rows]

    def set_policy(
        self,
        *,
        app_id: str = GLOBAL_APP_SENTINEL,
        privacy_mode: UsagePrivacyMode = UsagePrivacyMode.BALANCED_PSEUDONYMIZED,
        device_id: str = "default",
        collect_process_telemetry: Optional[bool] = None,
        collect_command_line_args: Optional[bool] = None,
        collect_resource_baselines: Optional[bool] = None,
        collect_behaviour_observations: Optional[bool] = None,
        collect_network_metadata: Optional[bool] = None,
        retain_raw_paths: Optional[bool] = None,
        strip_window_titles: Optional[bool] = None,
        pseudonymize_usernames: Optional[bool] = None,
        retention_days: Optional[int] = None,
        consent_granted: Optional[bool] = None,
        updated_by: str = "operator:local",
        reason: str = "",
        idempotency_key: Optional[str] = None,
        requested_facets: Optional[Iterable[str]] = None,
    ) -> UsagePrivacyPolicy:
        """Create or update a persisted global or per-app usage privacy policy."""
        reject_prohibited_surveillance(requested_facets=requested_facets)

        if not self._table_exists("usage_privacy_policies"):
            raise RuntimeError("Migration 0037 (usage_privacy_policies) has not been applied.")

        if idempotency_key and self._table_exists("usage_privacy_redaction_events"):
            existing_cur = self._conn.cursor()
            existing_cur.execute(
                """
                SELECT 1 FROM usage_privacy_redaction_events
                WHERE device_id = ? AND app_id = ? AND action_type = ? AND idempotency_key = ?
                LIMIT 1
                """,
                (device_id, app_id, PrivacyActionType.POLICY_UPDATED.value, idempotency_key),
            )
            if existing_cur.fetchone() is not None:
                return self.get_effective_policy(app_id=app_id, device_id=device_id)

        base = UsagePrivacyPolicy.from_mode(
            privacy_mode,
            app_id=app_id,
            device_id=device_id,
            updated_by=updated_by,
            reason=reason,
        )
        urn, is_protected = self._resolve_profile_meta(app_id, device_id)

        eff_consent = (
            False
            if privacy_mode == UsagePrivacyMode.OFF_EXCLUDED
            else (base.consent_granted if consent_granted is None else bool(consent_granted))
        )
        eff_cmd_args = (
            False
            if privacy_mode in (UsagePrivacyMode.OFF_EXCLUDED, UsagePrivacyMode.AGGREGATE_ONLY, UsagePrivacyMode.STRICT_MINIMAL)
            else (base.collect_command_line_args if collect_command_line_args is None else bool(collect_command_line_args))
        )
        eff_strip_titles = True if privacy_mode != UsagePrivacyMode.BALANCED_PSEUDONYMIZED else (
            base.strip_window_titles if strip_window_titles is None else bool(strip_window_titles)
        )

        # Idempotent policy creation/update retains original created_at & policy_id if existing
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT policy_id, created_at FROM usage_privacy_policies
            WHERE device_id = ? AND scope = ? AND app_id = ?
            """,
            (device_id, base.scope, app_id),
        )
        existing = cur.fetchone()
        now_iso = datetime.now(timezone.utc).isoformat()
        policy = UsagePrivacyPolicy(
            policy_id=str(existing["policy_id"]) if existing else base.policy_id,
            device_id=device_id,
            scope=base.scope,
            app_id=app_id,
            profile_urn=urn,
            privacy_mode=privacy_mode,
            collect_process_telemetry=(
                False if privacy_mode == UsagePrivacyMode.OFF_EXCLUDED else
                (base.collect_process_telemetry if collect_process_telemetry is None else bool(collect_process_telemetry))
            ),
            collect_command_line_args=eff_cmd_args,
            collect_resource_baselines=(
                False if privacy_mode == UsagePrivacyMode.OFF_EXCLUDED else
                (base.collect_resource_baselines if collect_resource_baselines is None else bool(collect_resource_baselines))
            ),
            collect_behaviour_observations=(
                False if privacy_mode == UsagePrivacyMode.OFF_EXCLUDED else
                (base.collect_behaviour_observations if collect_behaviour_observations is None else bool(collect_behaviour_observations))
            ),
            collect_network_metadata=(
                False if privacy_mode in (UsagePrivacyMode.OFF_EXCLUDED, UsagePrivacyMode.AGGREGATE_ONLY) else
                (base.collect_network_metadata if collect_network_metadata is None else bool(collect_network_metadata))
            ),
            retain_raw_paths=(
                False if privacy_mode in (UsagePrivacyMode.OFF_EXCLUDED, UsagePrivacyMode.AGGREGATE_ONLY, UsagePrivacyMode.STRICT_MINIMAL) else
                (base.retain_raw_paths if retain_raw_paths is None else bool(retain_raw_paths))
            ),
            strip_window_titles=eff_strip_titles,
            pseudonymize_usernames=(
                True if privacy_mode != UsagePrivacyMode.BALANCED_PSEUDONYMIZED else
                (base.pseudonymize_usernames if pseudonymize_usernames is None else bool(pseudonymize_usernames))
            ),
            retention_days=base.retention_days if retention_days is None else int(retention_days),
            consent_granted=eff_consent,
            is_user_managed_protected=is_protected,
            updated_by=updated_by,
            reason=reason,
            created_at=str(existing["created_at"]) if existing else now_iso,
            updated_at=now_iso,
            scan_proves_safe=False,
        )

        with self._conn:
            cur.execute(
                """
                INSERT INTO usage_privacy_policies (
                    policy_id, device_id, scope, profile_urn, app_id, privacy_mode,
                    collect_process_telemetry, collect_command_line_args,
                    collect_resource_baselines, collect_behaviour_observations,
                    collect_network_metadata, retain_raw_paths,
                    strip_window_titles, pseudonymize_usernames,
                    retention_days, consent_granted, is_user_managed_protected,
                    updated_by, reason, created_at, updated_at, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(device_id, scope, app_id) DO UPDATE SET
                    profile_urn = excluded.profile_urn,
                    privacy_mode = excluded.privacy_mode,
                    collect_process_telemetry = excluded.collect_process_telemetry,
                    collect_command_line_args = excluded.collect_command_line_args,
                    collect_resource_baselines = excluded.collect_resource_baselines,
                    collect_behaviour_observations = excluded.collect_behaviour_observations,
                    collect_network_metadata = excluded.collect_network_metadata,
                    retain_raw_paths = excluded.retain_raw_paths,
                    strip_window_titles = excluded.strip_window_titles,
                    pseudonymize_usernames = excluded.pseudonymize_usernames,
                    retention_days = excluded.retention_days,
                    consent_granted = excluded.consent_granted,
                    is_user_managed_protected = excluded.is_user_managed_protected,
                    updated_by = excluded.updated_by,
                    reason = excluded.reason,
                    updated_at = excluded.updated_at,
                    scan_proves_safe = 0
                """,
                (
                    policy.policy_id,
                    policy.device_id,
                    policy.scope,
                    policy.profile_urn,
                    policy.app_id,
                    policy.privacy_mode.value,
                    1 if policy.collect_process_telemetry else 0,
                    1 if policy.collect_command_line_args else 0,
                    1 if policy.collect_resource_baselines else 0,
                    1 if policy.collect_behaviour_observations else 0,
                    1 if policy.collect_network_metadata else 0,
                    1 if policy.retain_raw_paths else 0,
                    1 if policy.strip_window_titles else 0,
                    1 if policy.pseudonymize_usernames else 0,
                    policy.retention_days,
                    1 if policy.consent_granted else 0,
                    1 if policy.is_user_managed_protected else 0,
                    policy.updated_by,
                    policy.reason,
                    policy.created_at,
                    policy.updated_at,
                ),
            )
            self._record_event(
                device_id=device_id,
                app_id=app_id,
                profile_urn=urn,
                action_type=PrivacyActionType.POLICY_UPDATED,
                privacy_mode=policy.privacy_mode,
                details={"scope": policy.scope, "retention_days": policy.retention_days, "reason": policy.reason},
                actor=updated_by,
                idempotency_key=idempotency_key,
            )

        return policy

    def evaluate_collection_permission(
        self,
        app_id: str,
        facet: UsageTelemetryFacet,
        *,
        device_id: str = "default",
    ) -> UsageCollectionDecision:
        """Decide deterministically whether a usage facet can be collected for an application."""
        policy = self.get_effective_policy(app_id=app_id, device_id=device_id)
        p_status = self.platform_status

        if p_status == PlatformPrivacyCapabilityStatus.UNSUPPORTED:
            if facet in (
                UsageTelemetryFacet.WINDOW_TITLES,
                UsageTelemetryFacet.DIRECTORY_FOOTPRINT,
                UsageTelemetryFacet.PROCESS_TELEMETRY,
            ):
                return UsageCollectionDecision(
                    allowed=False,
                    app_id=app_id,
                    facet=facet,
                    effective_mode=policy.privacy_mode,
                    reason=f"Platform '{self._platform_name}' does not support macOS TCC usage collector facet {facet.value}.",
                    redaction_required=True,
                    aggregate_only=(policy.privacy_mode == UsagePrivacyMode.AGGREGATE_ONLY),
                    platform_status=PlatformPrivacyCapabilityStatus.UNSUPPORTED,
                    scan_proves_safe=False,
                )

        if p_status == PlatformPrivacyCapabilityStatus.DENIED_TCC and facet == UsageTelemetryFacet.WINDOW_TITLES:
            return UsageCollectionDecision(
                allowed=False,
                app_id=app_id,
                facet=facet,
                effective_mode=policy.privacy_mode,
                reason="macOS Accessibility/Screen Recording TCC permission not granted; skipping window title metadata cleanly.",
                redaction_required=True,
                aggregate_only=(policy.privacy_mode == UsagePrivacyMode.AGGREGATE_ONLY),
                platform_status=PlatformPrivacyCapabilityStatus.DENIED_TCC,
                scan_proves_safe=False,
            )

        if policy.is_collection_paused:
            return UsageCollectionDecision(
                allowed=False,
                app_id=app_id,
                facet=facet,
                effective_mode=policy.privacy_mode,
                reason=f"Usage metadata collection paused under policy mode {policy.privacy_mode.value}.",
                redaction_required=True,
                aggregate_only=False,
                platform_status=p_status,
                scan_proves_safe=False,
            )

        facet_allowed_map = {
            UsageTelemetryFacet.PROCESS_TELEMETRY: policy.collect_process_telemetry,
            UsageTelemetryFacet.COMMAND_LINE_ARGS: policy.collect_command_line_args,
            UsageTelemetryFacet.RESOURCE_BASELINES: policy.collect_resource_baselines,
            UsageTelemetryFacet.DIRECTORY_FOOTPRINT: policy.privacy_mode != UsagePrivacyMode.AGGREGATE_ONLY,
            UsageTelemetryFacet.BEHAVIOUR_OBSERVATIONS: policy.collect_behaviour_observations,
            UsageTelemetryFacet.DEVIATION_EVENTS: policy.collect_behaviour_observations,
            UsageTelemetryFacet.NETWORK_METADATA: policy.collect_network_metadata,
            UsageTelemetryFacet.WINDOW_TITLES: not policy.strip_window_titles,
            UsageTelemetryFacet.WORKFLOW_TAGS: True,
        }
        allowed = facet_allowed_map.get(facet, False)
        is_agg = policy.privacy_mode == UsagePrivacyMode.AGGREGATE_ONLY

        return UsageCollectionDecision(
            allowed=allowed,
            app_id=app_id,
            facet=facet,
            effective_mode=policy.privacy_mode,
            reason=(
                "Permitted under active privacy posture with deterministic redaction."
                if allowed
                else f"Facet {facet.value} disabled by policy mode {policy.privacy_mode.value}."
            ),
            redaction_required=(policy.pseudonymize_usernames or not policy.retain_raw_paths),
            aggregate_only=is_agg,
            platform_status=p_status,
            scan_proves_safe=False,
        )

    def scrub_usage_payload(
        self,
        app_id: str,
        payload: Any,
        *,
        device_id: str = "default",
        record_audit: bool = False,
        actor: str = "privacy_pipeline",
    ) -> UsagePrivacyFilterResult:
        """Strip disallowed fields and redact PII/secrets/personal paths via MacPrivacyFilter."""
        policy = self.get_effective_policy(app_id=app_id, device_id=device_id)
        scrub_level = _SCRUB_LEVEL_BY_MODE[policy.privacy_mode]
        mac_filter = MacPrivacyFilter(level=scrub_level, salt=self._salt)

        if policy.is_collection_paused:
            empty_audit = PrivacyFilterAuditRecord(
                sanitized_usernames_count=0,
                sanitized_paths_count=0,
                sanitized_metadata_count=0,
                redacted_secrets_count=0,
                level=scrub_level,
                rules_applied=["COLLECTION_PAUSED_OFF_EXCLUDED"],
                scan_proves_safe=False,
            )
            if record_audit and self._table_exists("usage_privacy_redaction_events"):
                urn, _ = self._resolve_profile_meta(app_id, device_id)
                with self._conn:
                    self._record_event(
                        device_id=device_id,
                        app_id=app_id,
                        profile_urn=urn,
                        action_type=PrivacyActionType.COLLECTION_BLOCKED,
                        privacy_mode=policy.privacy_mode,
                        details={"reason": "OFF_EXCLUDED"},
                        actor=actor,
                    )
            return UsagePrivacyFilterResult(
                sanitized_payload=None,
                audit=empty_audit,
                policy_applied=policy,
                fields_stripped=("ALL_USAGE_METADATA",),
                collection_blocked=True,
                scan_proves_safe=False,
            )

        stripped_fields: List[str] = []
        working = copy.deepcopy(payload)

        def _strip_disallowed(node: Any) -> Any:
            if isinstance(node, dict):
                out: Dict[str, Any] = {}
                for k, v in node.items():
                    k_str = str(k)
                    k_lower = k_str.lower()
                    if is_prohibited_surveillance_key(k_lower):
                        stripped_fields.append(k_str)
                        continue
                    if not policy.collect_command_line_args and k_lower in (
                        "command_line",
                        "command_line_sanitized",
                        "cmdline",
                        "argv",
                        "args",
                        "environment",
                        "env",
                    ):
                        stripped_fields.append(k_str)
                        if k_lower == "command_line_sanitized" and isinstance(v, str) and v:
                            exe_part = v.split()[0]
                            out[k_str] = f"{exe_part} [ARGS_REDACTED_BY_POLICY]"
                        continue
                    if policy.strip_window_titles and k_lower in ("window_title", "document_title", "page_title", "url"):
                        stripped_fields.append(k_str)
                        out[k_str] = "<REDACTED_WINDOW_METADATA>"
                        continue
                    if not policy.collect_network_metadata and k_lower in (
                        "standard_ports",
                        "remote_host",
                        "remote_ip",
                        "peer_address",
                        "dns_query",
                    ):
                        stripped_fields.append(k_str)
                        continue
                    out[k_str] = _strip_disallowed(v)
                return out
            if isinstance(node, list):
                return [_strip_disallowed(item) for item in node]
            if isinstance(node, tuple):
                return [_strip_disallowed(item) for item in node]
            return node

        pre_cleaned = _strip_disallowed(working)
        mac_sanitized, mac_audit = mac_filter.sanitize_payload(pre_cleaned)

        extra_cmdline_scrubs = 0

        def _defense_in_depth_cli_scrub(node: Any) -> Any:
            nonlocal extra_cmdline_scrubs
            if isinstance(node, dict):
                return {k: _defense_in_depth_cli_scrub(v) for k, v in node.items()}
            if isinstance(node, list):
                return [_defense_in_depth_cli_scrub(item) for item in node]
            if isinstance(node, str):
                after = sanitize_command_line(node)
                if after != node:
                    extra_cmdline_scrubs += 1
                return after
            return node

        sanitized = _defense_in_depth_cli_scrub(mac_sanitized)
        rules_applied = list(mac_audit.rules_applied)
        if stripped_fields and "POLICY_FIELD_STRIP" not in rules_applied:
            rules_applied.append("POLICY_FIELD_STRIP")
        if extra_cmdline_scrubs > 0 and "CLI_SECRET_AND_PATH_SCRUB" not in rules_applied:
            rules_applied.append("CLI_SECRET_AND_PATH_SCRUB")

        audit = PrivacyFilterAuditRecord(
            sanitized_usernames_count=mac_audit.sanitized_usernames_count,
            sanitized_paths_count=mac_audit.sanitized_paths_count,
            sanitized_metadata_count=mac_audit.sanitized_metadata_count + len(stripped_fields),
            redacted_secrets_count=mac_audit.redacted_secrets_count + extra_cmdline_scrubs,
            level=mac_audit.level,
            rules_applied=rules_applied,
            scan_proves_safe=False,
        )

        if record_audit and self._table_exists("usage_privacy_redaction_events"):
            urn, _ = self._resolve_profile_meta(app_id, device_id)
            with self._conn:
                self._record_event(
                    device_id=device_id,
                    app_id=app_id,
                    profile_urn=urn,
                    action_type=PrivacyActionType.TELEMETRY_FILTERED,
                    privacy_mode=policy.privacy_mode,
                    audit=audit,
                    details={"fields_stripped": sorted(set(stripped_fields))},
                    actor=actor,
                )

        return UsagePrivacyFilterResult(
            sanitized_payload=sanitized,
            audit=audit,
            policy_applied=policy,
            fields_stripped=tuple(sorted(set(stripped_fields))),
            collection_blocked=False,
            scan_proves_safe=False,
        )

    def apply_privacy_controls_to_detail_dict(
        self,
        detail_dict: Dict[str, Any],
        *,
        device_id: str = "default",
    ) -> Dict[str, Any]:
        """Enforce active privacy policy across an ApplicationProfileDetail serialized payload."""
        app_id = str(detail_dict.get("app_id", ""))
        policy = self.get_effective_policy(app_id=app_id, device_id=device_id)
        scrub_level = _SCRUB_LEVEL_BY_MODE[policy.privacy_mode]
        mac_filter = MacPrivacyFilter(level=scrub_level, salt=self._salt)

        result = copy.deepcopy(detail_dict)
        stripped_fields: List[str] = []

        # 1. OFF_EXCLUDED omits all runtime usage facets while keeping structural identity & SC-02 flags intact
        if policy.is_collection_paused:
            result["associated_processes"] = []
            result["process_summary"] = None
            result["resource_baselines"] = []
            result["behaviour_baseline"] = None
            result["behaviour_summary"] = {"collection_paused": True, "scan_proves_safe": False}
            result["deviations"] = []
            result["deviation_summary"] = {"collection_paused": True, "scan_proves_safe": False}
            stripped_fields.extend([
                "associated_processes",
                "process_summary",
                "resource_baselines",
                "behaviour_baseline",
                "deviations",
            ])
        elif policy.privacy_mode == UsagePrivacyMode.AGGREGATE_ONLY:
            # AGGREGATE_ONLY preserves numeric summaries and counts while withholding detailed process/path items
            procs = result.get("associated_processes") or []
            if procs:
                stripped_fields.append("associated_processes")
            result["associated_processes"] = []
            proc_sum = result.get("process_summary")
            if isinstance(proc_sum, dict) and "main_pid" in proc_sum:
                proc_sum["main_pid"] = None
                stripped_fields.append("process_summary.main_pid")
            result["directory_mappings"] = [
                {
                    **d,
                    "path": "<AGGREGATE_ONLY_PATH_WITHHELD>",
                }
                for d in (result.get("directory_mappings") or [])
            ]
            if result.get("deviations"):
                result["deviations"] = [
                    {
                        **dev,
                        "observed_value": "<AGGREGATE_ONLY_VALUE_REDACTED>",
                    }
                    for dev in result["deviations"]
                ]
                stripped_fields.append("deviations.observed_value")
            bb = result.get("behaviour_baseline")
            if isinstance(bb, dict):
                bb["expected_child_binaries"] = []
                bb["standard_ports"] = []
                bb["allowed_write_locations"] = []
                stripped_fields.append("behaviour_baseline.itemized_facets")
        elif policy.privacy_mode == UsagePrivacyMode.STRICT_MINIMAL:
            procs = result.get("associated_processes") or []
            for p_rec in procs:
                if isinstance(p_rec, dict) and p_rec.get("command_line_sanitized"):
                    exe = str(p_rec.get("executable_path") or "binary")
                    p_rec["command_line_sanitized"] = f"{exe} [STRIPPED_BY_STRICT_PRIVACY]"
            if procs:
                stripped_fields.append("associated_processes.command_line_sanitized")
            dirs = result.get("directory_mappings") or []
            cleaned_dirs = []
            for d in dirs:
                if isinstance(d, dict) and d.get("is_user_level"):
                    cleaned_dirs.append({**d, "path": "<USER_DIRECTORY_MASKED_STRICT>"})
                else:
                    cleaned_dirs.append(d)
            result["directory_mappings"] = cleaned_dirs
            bb = result.get("behaviour_baseline")
            if isinstance(bb, dict):
                bb["standard_ports"] = []
                bb["allowed_write_locations"] = []
                stripped_fields.append("behaviour_baseline.network_and_paths")
        else:
            # BALANCED_PSEUDONYMIZED: mask CLI arguments if collect_command_line_args=False while keeping exe
            if not policy.collect_command_line_args:
                for p_rec in (result.get("associated_processes") or []):
                    if isinstance(p_rec, dict) and p_rec.get("command_line_sanitized"):
                        raw_cmd = str(p_rec["command_line_sanitized"])
                        cleaned_cmd = sanitize_command_line(raw_cmd)
                        p_rec["command_line_sanitized"] = cleaned_cmd

        # Apply MacPrivacyFilter across runtime usage facets & paths
        for facet_key in (
            "directory_mappings",
            "associated_processes",
            "deviations",
            "user_tags",
            "behaviour_baseline",
        ):
            if result.get(facet_key) is not None:
                result[facet_key], _ = mac_filter.sanitize_payload(result[facet_key])

        audit_dict = {
            "sanitized_usernames_count": 0,
            "sanitized_paths_count": 0,
            "sanitized_metadata_count": 0,
            "redacted_secrets_count": 0,
        }
        # Re-run a combined pass on filtered facets to get exact aggregate counts
        _, total_audit = mac_filter.sanitize_payload({
            k: detail_dict.get(k)
            for k in ("directory_mappings", "associated_processes", "deviations")
            if detail_dict.get(k) is not None
        })
        audit_dict = total_audit.to_dict()

        result["privacy_posture"] = {
            "privacy_mode": policy.privacy_mode.value,
            "is_collection_paused": policy.is_collection_paused,
            "consent_granted": policy.consent_granted,
            "retention_days": policy.retention_days,
            "platform_status": self.platform_status.value,
            "fields_stripped": sorted(set(stripped_fields)),
            "redaction_audit": audit_dict,
            "is_permanently_prohibited_surveillance": True,
            "scan_proves_safe": False,
        }
        result["scan_proves_safe"] = False
        result["is_autonomous_blocking_allowed"] = False
        return result

    def purge_app_usage_metadata(
        self,
        app_id: str,
        *,
        device_id: str = "default",
        actor: str = "operator:local",
        idempotency_key: Optional[str] = None,
    ) -> UsageMetadataPurgeResult:
        """Purge collected runtime usage metadata for an app while preserving structural identity & SC-02 protection."""
        if idempotency_key and self._table_exists("usage_privacy_redaction_events"):
            chk_cur = self._conn.cursor()
            chk_cur.execute(
                """
                SELECT details_json, recorded_at FROM usage_privacy_redaction_events
                WHERE device_id = ? AND app_id = ? AND action_type = ? AND idempotency_key = ?
                LIMIT 1
                """,
                (device_id, app_id, PrivacyActionType.USAGE_METADATA_PURGED.value, idempotency_key),
            )
            prev_row = chk_cur.fetchone()
            if prev_row is not None:
                det = json.loads(prev_row["details_json"] or "{}")
                return UsageMetadataPurgeResult(
                    app_id=app_id,
                    device_id=device_id,
                    deleted_processes=int(det.get("deleted_processes", 0)),
                    deleted_resource_baselines=int(det.get("deleted_resource_baselines", 0)),
                    deleted_behaviour_baselines=int(det.get("deleted_behaviour_baselines", 0)),
                    deleted_deviations=int(det.get("deleted_deviations", 0)),
                    structural_profile_preserved=True,
                    ownership_protection_preserved=True,
                    purged_at=str(prev_row["recorded_at"]),
                    scan_proves_safe=False,
                )

        urn, _ = self._resolve_profile_meta(app_id, device_id)
        del_proc = 0
        del_res = 0
        del_beh = 0
        del_dev = 0

        with self._conn:
            cur = self._conn.cursor()

            if self._table_exists("process_profile_associations"):
                if urn:
                    cur.execute(
                        "DELETE FROM process_profile_associations WHERE device_id = ? AND (app_id = ? OR profile_urn = ?)",
                        (device_id, app_id, urn),
                    )
                else:
                    cur.execute(
                        "DELETE FROM process_profile_associations WHERE device_id = ? AND app_id = ?",
                        (device_id, app_id),
                    )
                del_proc = cur.rowcount or 0

            if self._table_exists("application_resource_baselines"):
                if urn:
                    cur.execute(
                        "DELETE FROM application_resource_baselines WHERE device_id = ? AND (app_id = ? OR profile_urn = ?)",
                        (device_id, app_id, urn),
                    )
                else:
                    cur.execute(
                        "DELETE FROM application_resource_baselines WHERE device_id = ? AND app_id = ?",
                        (device_id, app_id),
                    )
                del_res = cur.rowcount or 0

            if self._table_exists("application_behaviour_baselines"):
                if urn:
                    cur.execute(
                        "DELETE FROM application_behaviour_baselines WHERE device_id = ? AND (app_id = ? OR profile_urn = ?)",
                        (device_id, app_id, urn),
                    )
                else:
                    cur.execute(
                        "DELETE FROM application_behaviour_baselines WHERE device_id = ? AND app_id = ?",
                        (device_id, app_id),
                    )
                del_beh = cur.rowcount or 0

            if self._table_exists("application_behaviour_deviations"):
                if urn:
                    cur.execute(
                        "DELETE FROM application_behaviour_deviations WHERE app_id = ? OR profile_urn = ?",
                        (app_id, urn),
                    )
                else:
                    cur.execute(
                        "DELETE FROM application_behaviour_deviations WHERE app_id = ?",
                        (app_id,),
                    )
                del_dev = cur.rowcount or 0

            total_deleted = del_proc + del_res + del_beh + del_dev
            policy = self.get_effective_policy(app_id=app_id, device_id=device_id)
            if self._table_exists("usage_privacy_redaction_events"):
                self._record_event(
                    device_id=device_id,
                    app_id=app_id,
                    profile_urn=urn,
                    action_type=PrivacyActionType.USAGE_METADATA_PURGED,
                    privacy_mode=policy.privacy_mode,
                    purged_records_count=total_deleted,
                    details={
                        "deleted_processes": del_proc,
                        "deleted_resource_baselines": del_res,
                        "deleted_behaviour_baselines": del_beh,
                        "deleted_deviations": del_dev,
                        "structural_profile_preserved": True,
                    },
                    actor=actor,
                    idempotency_key=idempotency_key,
                )

        return UsageMetadataPurgeResult(
            app_id=app_id,
            device_id=device_id,
            deleted_processes=del_proc,
            deleted_resource_baselines=del_res,
            deleted_behaviour_baselines=del_beh,
            deleted_deviations=del_dev,
            structural_profile_preserved=True,
            ownership_protection_preserved=True,
            scan_proves_safe=False,
        )

    def prune_expired_usage_metadata(
        self,
        device_id: str = "default",
        *,
        now: Optional[datetime] = None,
        actor: str = "retention_scheduler",
    ) -> int:
        """Delete usage records older than the effective policy retention window."""
        ref_now = now or datetime.now(timezone.utc)
        policies = self.list_policies(device_id=device_id)
        global_pol = next((p for p in policies if p.scope == "GLOBAL"), self.get_global_policy(device_id=device_id))

        app_overrides = {p.app_id: p for p in policies if p.scope == "APP"}
        total_pruned = 0

        # Gather all app_ids present in profiles or policies
        app_ids: Set[str] = set(app_overrides.keys())
        if self._table_exists("application_profiles"):
            cur = self._conn.cursor()
            cur.execute("SELECT DISTINCT app_id FROM application_profiles WHERE device_id = ?", (device_id,))
            app_ids.update(str(r[0]) for r in cur.fetchall())

        with self._conn:
            cur = self._conn.cursor()
            for app_id in sorted(app_ids):
                pol = app_overrides.get(app_id, global_pol)
                cutoff = (ref_now - timedelta(days=pol.retention_days)).isoformat()
                deleted_app = 0

                if self._table_exists("process_profile_associations"):
                    cur.execute(
                        "DELETE FROM process_profile_associations WHERE device_id = ? AND app_id = ? AND associated_at < ?",
                        (device_id, app_id, cutoff),
                    )
                    deleted_app += cur.rowcount or 0

                if self._table_exists("application_resource_baselines"):
                    cur.execute(
                        "DELETE FROM application_resource_baselines WHERE device_id = ? AND app_id = ? AND last_sampled_at < ?",
                        (device_id, app_id, cutoff),
                    )
                    deleted_app += cur.rowcount or 0

                if self._table_exists("application_behaviour_deviations"):
                    cur.execute(
                        "DELETE FROM application_behaviour_deviations WHERE app_id = ? AND detected_at < ?",
                        (app_id, cutoff),
                    )
                    deleted_app += cur.rowcount or 0

                if deleted_app > 0:
                    total_pruned += deleted_app
                    urn, _ = self._resolve_profile_meta(app_id, device_id)
                    if self._table_exists("usage_privacy_redaction_events"):
                        self._record_event(
                            device_id=device_id,
                            app_id=app_id,
                            profile_urn=urn,
                            action_type=PrivacyActionType.RETENTION_PRUNED,
                            privacy_mode=pol.privacy_mode,
                            purged_records_count=deleted_app,
                            details={"retention_days": pol.retention_days, "cutoff_iso": cutoff},
                            actor=actor,
                        )

        return total_pruned

    def list_audit_events(self, device_id: str = "default", limit: int = 25) -> List[Dict[str, Any]]:
        """Return recent privacy audit events from usage_privacy_redaction_events."""
        if not self._table_exists("usage_privacy_redaction_events"):
            return []
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT * FROM usage_privacy_redaction_events
            WHERE device_id = ?
            ORDER BY recorded_at DESC
            LIMIT ?
            """,
            (device_id, limit),
        )
        events: List[Dict[str, Any]] = []
        for row in cur.fetchall():
            events.append({
                "event_id": row["event_id"],
                "device_id": row["device_id"],
                "app_id": row["app_id"],
                "profile_urn": row["profile_urn"],
                "action_type": row["action_type"],
                "privacy_mode": row["privacy_mode"],
                "sanitized_usernames_count": int(row["sanitized_usernames_count"]),
                "sanitized_paths_count": int(row["sanitized_paths_count"]),
                "sanitized_metadata_count": int(row["sanitized_metadata_count"]),
                "redacted_secrets_count": int(row["redacted_secrets_count"]),
                "purged_records_count": int(row["purged_records_count"]),
                "details": json.loads(row["details_json"] or "{}"),
                "actor": row["actor"],
                "idempotency_key": row["idempotency_key"],
                "recorded_at": row["recorded_at"],
                "scan_proves_safe": False,
            })
        return events

    def get_privacy_summary(self, device_id: str = "default") -> UsagePrivacySummary:
        """Compute system-wide privacy posture counts across all cataloged applications."""
        global_pol = self.get_global_policy(device_id=device_id)
        excluded = 0
        agg = 0
        strict = 0
        balanced = 0
        custom = 0
        total_profiles = 0

        if self._table_exists("v_application_privacy_posture"):
            cur = self._conn.cursor()
            cur.execute(
                """
                SELECT effective_privacy_mode, has_custom_override
                FROM v_application_privacy_posture
                WHERE device_id = ?
                """,
                (device_id,),
            )
            rows = cur.fetchall()
            total_profiles = len(rows)
            for row in rows:
                mode = str(row["effective_privacy_mode"])
                if int(row["has_custom_override"]) == 1:
                    custom += 1
                if mode == UsagePrivacyMode.OFF_EXCLUDED.value:
                    excluded += 1
                elif mode == UsagePrivacyMode.AGGREGATE_ONLY.value:
                    agg += 1
                elif mode == UsagePrivacyMode.STRICT_MINIMAL.value:
                    strict += 1
                else:
                    balanced += 1

        total_redactions = 0
        total_purged = 0
        if self._table_exists("usage_privacy_redaction_events"):
            cur = self._conn.cursor()
            cur.execute(
                """
                SELECT
                    COALESCE(SUM(sanitized_usernames_count + sanitized_paths_count + sanitized_metadata_count + redacted_secrets_count), 0) AS r_count,
                    COALESCE(SUM(purged_records_count), 0) AS p_count
                FROM usage_privacy_redaction_events
                WHERE device_id = ?
                """,
                (device_id,),
            )
            agg_row = cur.fetchone()
            if agg_row:
                total_redactions = int(agg_row["r_count"] or 0)
                total_purged = int(agg_row["p_count"] or 0)

        return UsagePrivacySummary(
            device_id=device_id,
            global_mode=global_pol.privacy_mode,
            global_retention_days=global_pol.retention_days,
            total_profiles=total_profiles,
            excluded_apps_count=excluded,
            aggregate_only_apps_count=agg,
            strict_minimal_apps_count=strict,
            balanced_apps_count=balanced,
            custom_overrides_count=custom,
            total_redactions_recorded=total_redactions,
            total_purged_records=total_purged,
            platform_status=self.platform_status,
            scan_proves_safe=False,
        )

    def _record_event(
        self,
        *,
        device_id: str,
        app_id: str,
        profile_urn: Optional[str],
        action_type: PrivacyActionType,
        privacy_mode: UsagePrivacyMode,
        audit: Optional[PrivacyFilterAuditRecord] = None,
        purged_records_count: int = 0,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "system",
        idempotency_key: Optional[str] = None,
    ) -> None:
        if not self._table_exists("usage_privacy_redaction_events"):
            return
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO usage_privacy_redaction_events (
                event_id, device_id, app_id, profile_urn, action_type, privacy_mode,
                sanitized_usernames_count, sanitized_paths_count,
                sanitized_metadata_count, redacted_secrets_count,
                purged_records_count, details_json, actor, idempotency_key,
                recorded_at, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                f"privevt_{uuid.uuid4().hex[:14]}",
                device_id,
                app_id,
                profile_urn,
                action_type.value,
                privacy_mode.value,
                audit.sanitized_usernames_count if audit else 0,
                audit.sanitized_paths_count if audit else 0,
                audit.sanitized_metadata_count if audit else 0,
                audit.redacted_secrets_count if audit else 0,
                purged_records_count,
                json.dumps(details or {}, default=str),
                actor,
                idempotency_key,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
