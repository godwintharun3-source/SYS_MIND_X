"""Application permission and entitlement recording engine.

Extracts declared Mach-O code signing entitlements, declarative Info.plist privacy
usage descriptions, and accessible system authorizations across application profiles
without invasive user surveillance or ambient shell execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import logging
from pathlib import Path
import plistlib
import sqlite3
from typing import Any, Dict, List, Optional, Tuple, Union

from system_mind.applications.models import ComponentOwnership

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Privacy Boundaries (SC-04)
# -----------------------------------------------------------------------------
PROHIBITED_USER_DIRS = (
    "Documents",
    "Desktop",
    "Downloads",
    "Pictures",
    "Music",
    "Movies",
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
)

PROHIBITED_DOCUMENT_EXTENSIONS = (
    ".docx",
    ".pdf",
    ".pages",
    ".xlsx",
    ".pptx",
    ".key",
    ".txt",
    ".rtf",
)


def validate_privacy_boundary(target_path: Union[str, Path]) -> Path:
    """Validate that the target path does not cross personal user non-surveillance boundaries.

    Enforces Charter Invariant SC-04: inspection of personal user folders and document
    content is strictly prohibited.
    """
    resolved = Path(target_path).expanduser().resolve()
    path_str = str(resolved)
    home_dir = str(Path.home().resolve())

    if path_str.startswith(home_dir):
        rel_to_home = resolved.relative_to(Path.home().resolve())
        parts = rel_to_home.parts
        if parts and parts[0] in PROHIBITED_USER_DIRS:
            raise ValueError(
                f"Privacy Boundary Violation (SC-04): target path '{path_str}' enters "
                f"protected personal user directory '~/{parts[0]}'."
            )

    if resolved.suffix.lower() in PROHIBITED_DOCUMENT_EXTENSIONS:
        raise ValueError(
            f"Privacy Boundary Violation (SC-04): inspecting personal document file "
            f"'{path_str}' is strictly prohibited."
        )

    return resolved


# -----------------------------------------------------------------------------
# Enums
# -----------------------------------------------------------------------------
class PermissionType(str, Enum):
    """Categorized origin source of the permission or capability."""

    ENTITLEMENT = "ENTITLEMENT"
    PRIVACY_USAGE_DESCRIPTION = "PRIVACY_USAGE_DESCRIPTION"
    TCC_AUTHORIZATION = "TCC_AUTHORIZATION"


class PermissionCategory(str, Enum):
    """Domain categorization of permissions and entitlements."""

    SANDBOX = "SANDBOX"
    HARDENED_RUNTIME = "HARDENED_RUNTIME"
    NETWORK = "NETWORK"
    PRIVACY_CAMERA = "PRIVACY_CAMERA"
    PRIVACY_MICROPHONE = "PRIVACY_MICROPHONE"
    PRIVACY_LOCATION = "PRIVACY_LOCATION"
    PRIVACY_FILES = "PRIVACY_FILES"
    PRIVACY_MEDIA = "PRIVACY_MEDIA"
    AUTOMATION_CONTROL = "AUTOMATION_CONTROL"
    INPUT_MONITORING = "INPUT_MONITORING"
    SYSTEM_ADMINISTRATION = "SYSTEM_ADMINISTRATION"
    OTHER = "OTHER"


class AuthorizationStatus(str, Enum):
    """Observed or declared status of an application permission."""

    DECLARED = "DECLARED"
    GRANTED = "GRANTED"
    DENIED = "DENIED"
    NOT_DETERMINED = "NOT_DETERMINED"
    RESTRICTED = "RESTRICTED"
    UNKNOWN = "UNKNOWN"


# -----------------------------------------------------------------------------
# Known Entitlements & Privacy Usage Catalogs
# -----------------------------------------------------------------------------
KNOWN_ENTITLEMENTS: Dict[str, Tuple[PermissionCategory, str, float, bool]] = {
    # App Sandbox
    "com.apple.security.app-sandbox": (
        PermissionCategory.SANDBOX,
        "App Sandbox",
        0.0,
        False,
    ),
    "com.apple.security.files.user-selected.read-only": (
        PermissionCategory.SANDBOX,
        "User-Selected Files (Read Only)",
        1.0,
        False,
    ),
    "com.apple.security.files.user-selected.read-write": (
        PermissionCategory.SANDBOX,
        "User-Selected Files (Read/Write)",
        2.0,
        False,
    ),
    "com.apple.security.files.bookmarks.app-scope": (
        PermissionCategory.SANDBOX,
        "App-Scoped File Bookmarks",
        1.5,
        False,
    ),
    "com.apple.security.files.bookmarks.document-scope": (
        PermissionCategory.SANDBOX,
        "Document-Scoped File Bookmarks",
        1.5,
        False,
    ),
    # Hardened Runtime Exceptions
    "com.apple.security.cs.allow-jit": (
        PermissionCategory.HARDENED_RUNTIME,
        "Allow JIT Code Execution",
        7.0,
        True,
    ),
    "com.apple.security.cs.allow-unsigned-executable-memory": (
        PermissionCategory.HARDENED_RUNTIME,
        "Allow Unsigned Executable Memory",
        8.5,
        True,
    ),
    "com.apple.security.cs.disable-library-validation": (
        PermissionCategory.HARDENED_RUNTIME,
        "Disable Library Validation",
        9.0,
        True,
    ),
    "com.apple.security.cs.disable-executable-page-protection": (
        PermissionCategory.HARDENED_RUNTIME,
        "Disable Executable Memory Page Protection",
        8.0,
        True,
    ),
    "com.apple.security.cs.debugger": (
        PermissionCategory.HARDENED_RUNTIME,
        "Attach Debugger Exception",
        8.0,
        True,
    ),
    # Network Capabilities
    "com.apple.security.network.client": (
        PermissionCategory.NETWORK,
        "Outgoing Network Client",
        2.0,
        False,
    ),
    "com.apple.security.network.server": (
        PermissionCategory.NETWORK,
        "Incoming Network Server",
        4.0,
        False,
    ),
    # Hardware Device Access
    "com.apple.security.device.camera": (
        PermissionCategory.PRIVACY_CAMERA,
        "Camera Hardware Access",
        6.0,
        False,
    ),
    "com.apple.security.device.microphone": (
        PermissionCategory.PRIVACY_MICROPHONE,
        "Microphone Audio Access",
        6.0,
        False,
    ),
    "com.apple.security.device.usb": (
        PermissionCategory.SYSTEM_ADMINISTRATION,
        "USB Device Access",
        5.0,
        False,
    ),
    "com.apple.security.device.bluetooth": (
        PermissionCategory.NETWORK,
        "Bluetooth Device Access",
        4.0,
        False,
    ),
    # Personal Information
    "com.apple.security.personal-information.location": (
        PermissionCategory.PRIVACY_LOCATION,
        "Location Access",
        5.0,
        False,
    ),
    "com.apple.security.personal-information.addressbook": (
        PermissionCategory.PRIVACY_FILES,
        "Contacts Address Book Access",
        6.0,
        False,
    ),
    "com.apple.security.personal-information.calendars": (
        PermissionCategory.PRIVACY_FILES,
        "Calendars Access",
        5.0,
        False,
    ),
    # Restricted Enterprise
    "com.apple.developer.endpoint-security.client": (
        PermissionCategory.SYSTEM_ADMINISTRATION,
        "Endpoint Security Client",
        9.5,
        False,
    ),
    "com.apple.developer.system-extension.install": (
        PermissionCategory.SYSTEM_ADMINISTRATION,
        "System Extension Installation",
        9.0,
        False,
    ),
}

KNOWN_PRIVACY_USAGES: Dict[str, Tuple[PermissionCategory, str, float]] = {
    "NSCameraUsageDescription": (
        PermissionCategory.PRIVACY_CAMERA,
        "Camera Access",
        6.0,
    ),
    "NSMicrophoneUsageDescription": (
        PermissionCategory.PRIVACY_MICROPHONE,
        "Microphone Access",
        6.0,
    ),
    "NSLocationWhenInUseUsageDescription": (
        PermissionCategory.PRIVACY_LOCATION,
        "Location When In Use",
        5.0,
    ),
    "NSLocationAlwaysUsageDescription": (
        PermissionCategory.PRIVACY_LOCATION,
        "Location Always",
        7.0,
    ),
    "NSLocationAlwaysAndWhenInUseUsageDescription": (
        PermissionCategory.PRIVACY_LOCATION,
        "Location Always and When In Use",
        7.0,
    ),
    "NSAppleEventsUsageDescription": (
        PermissionCategory.AUTOMATION_CONTROL,
        "AppleEvents Automation",
        7.5,
    ),
    "NSDesktopFolderUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Desktop Folder Access",
        5.0,
    ),
    "NSDocumentsFolderUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Documents Folder Access",
        5.0,
    ),
    "NSDownloadsFolderUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Downloads Folder Access",
        4.0,
    ),
    "NSRemindersUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Reminders Access",
        4.0,
    ),
    "NSContactsUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Contacts Access",
        6.0,
    ),
    "NSCalendarsUsageDescription": (
        PermissionCategory.PRIVACY_FILES,
        "Calendars Access",
        5.0,
    ),
    "NSPhotoLibraryUsageDescription": (
        PermissionCategory.PRIVACY_MEDIA,
        "Photo Library Access",
        5.5,
    ),
    "NSPhotoLibraryAddUsageDescription": (
        PermissionCategory.PRIVACY_MEDIA,
        "Photo Library Additions",
        3.0,
    ),
    "NSAppleMusicUsageDescription": (
        PermissionCategory.PRIVACY_MEDIA,
        "Apple Music Library",
        3.0,
    ),
    "NSSpeechRecognitionUsageDescription": (
        PermissionCategory.PRIVACY_MICROPHONE,
        "Speech Recognition",
        4.5,
    ),
    "NSBluetoothAlwaysUsageDescription": (
        PermissionCategory.NETWORK,
        "Bluetooth Always",
        4.0,
    ),
    "NSBluetoothPeripheralUsageDescription": (
        PermissionCategory.NETWORK,
        "Bluetooth Peripheral",
        3.0,
    ),
    "NSSystemAdministrationUsageDescription": (
        PermissionCategory.SYSTEM_ADMINISTRATION,
        "System Administration Privileges",
        8.5,
    ),
}


# -----------------------------------------------------------------------------
# Data Models
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class ApplicationPermissionEntry:
    """Strongly-typed data contract for a single application permission or entitlement."""

    entry_id: str
    profile_urn: str
    app_id: str
    permission_type: PermissionType
    identifier: str
    category: PermissionCategory
    display_name: str
    declared_description: str = ""
    authorization_status: AuthorizationStatus = AuthorizationStatus.DECLARED
    risk_weight: float = 1.0
    is_hardened_runtime_exception: bool = False
    is_user_managed_protected: bool = True
    is_autonomous_mutation_allowed: bool = False
    observed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        """Enforce charter invariants upon initialization."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Invariant SC-03 violated: scan_proves_safe must always be False in ApplicationPermissionEntry."
            )
        if not (0.0 <= self.risk_weight <= 10.0):
            raise ValueError(
                f"risk_weight must be between 0.0 and 10.0, got {self.risk_weight}"
            )

    def to_dict(self) -> Dict[str, Any]:
        """Convert entry into serializable dictionary."""
        return {
            "entry_id": self.entry_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "permission_type": self.permission_type.value,
            "identifier": self.identifier,
            "category": self.category.value,
            "display_name": self.display_name,
            "declared_description": self.declared_description,
            "authorization_status": self.authorization_status.value,
            "risk_weight": round(self.risk_weight, 2),
            "is_hardened_runtime_exception": self.is_hardened_runtime_exception,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": self.is_autonomous_mutation_allowed,
            "observed_at": self.observed_at,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> ApplicationPermissionEntry:
        """Hydrate entry from SQLite row."""
        return cls(
            entry_id=row["entry_id"],
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            permission_type=PermissionType(row["permission_type"]),
            identifier=row["identifier"],
            category=PermissionCategory(row["category"]),
            display_name=row["display_name"],
            declared_description=row["declared_description"],
            authorization_status=AuthorizationStatus(row["authorization_status"]),
            risk_weight=float(row["risk_weight"]),
            is_hardened_runtime_exception=bool(row["is_hardened_runtime_exception"]),
            is_user_managed_protected=bool(row["is_user_managed_protected"]),
            is_autonomous_mutation_allowed=bool(row["is_autonomous_mutation_allowed"]),
            observed_at=row["observed_at"],
            scan_proves_safe=bool(row["scan_proves_safe"]),
        )


@dataclass(frozen=True)
class ApplicationPermissionSummary:
    """Aggregated permission and entitlement footprint for an application profile."""

    profile_urn: str
    app_id: str
    display_name: str
    ownership: str
    app_category: str
    total_entries_count: int
    entitlements_count: int
    privacy_descriptions_count: int
    tcc_authorizations_count: int
    is_sandboxed: bool
    hardened_runtime_exceptions_count: int
    high_risk_entries_count: int
    composite_permission_risk_score: float
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        """Enforce charter invariants upon initialization."""
        if self.scan_proves_safe is not False:
            raise ValueError(
                "Invariant SC-03 violated: scan_proves_safe must always be False in ApplicationPermissionSummary."
            )

    def to_dict(self) -> Dict[str, Any]:
        """Convert summary into serializable dictionary."""
        return {
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "display_name": self.display_name,
            "ownership": self.ownership,
            "app_category": self.app_category,
            "total_entries_count": self.total_entries_count,
            "entitlements_count": self.entitlements_count,
            "privacy_descriptions_count": self.privacy_descriptions_count,
            "tcc_authorizations_count": self.tcc_authorizations_count,
            "is_sandboxed": self.is_sandboxed,
            "hardened_runtime_exceptions_count": self.hardened_runtime_exceptions_count,
            "high_risk_entries_count": self.high_risk_entries_count,
            "composite_permission_risk_score": round(self.composite_permission_risk_score, 1),
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> ApplicationPermissionSummary:
        """Hydrate summary from SQLite row or view."""
        return cls(
            profile_urn=row["profile_urn"],
            app_id=row["app_id"],
            display_name=row["display_name"] or "",
            ownership=row["ownership"] or "UNKNOWN",
            app_category=row["app_category"] or "UNKNOWN",
            total_entries_count=int(row["total_entries_count"] or 0),
            entitlements_count=int(row["entitlements_count"] or 0),
            privacy_descriptions_count=int(row["privacy_descriptions_count"] or 0),
            tcc_authorizations_count=int(row["tcc_authorizations_count"] or 0),
            is_sandboxed=bool(row["is_sandboxed"]),
            hardened_runtime_exceptions_count=int(row["hardened_runtime_exceptions_count"] or 0),
            high_risk_entries_count=int(row["high_risk_entries_count"] or 0),
            composite_permission_risk_score=float(row["composite_permission_risk_score"] or 0.0),
            scan_proves_safe=bool(row["scan_proves_safe"]),
        )


# -----------------------------------------------------------------------------
# Recorder Engine
# -----------------------------------------------------------------------------
class ApplicationPermissionRecorder:
    """Read-only engine recording declared entitlements, privacy descriptions, and permissions."""

    @staticmethod
    def generate_entry_id(profile_urn: str, perm_type: PermissionType, identifier: str) -> str:
        """Generate deterministic primary key hash for an application permission entry."""
        payload = f"{profile_urn}|{perm_type.value}|{identifier}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]

    @classmethod
    def classify_entitlement(
        cls,
        entitlement_key: str,
        profile_urn: str,
        app_id: str,
    ) -> ApplicationPermissionEntry:
        """Classify a declared Mach-O entitlement key into strongly typed entry."""
        if entitlement_key in KNOWN_ENTITLEMENTS:
            cat, disp, weight, is_hr = KNOWN_ENTITLEMENTS[entitlement_key]
        else:
            cat = PermissionCategory.OTHER
            disp = entitlement_key.split(".")[-1].replace("-", " ").title()
            weight = 1.0
            is_hr = "cs." in entitlement_key or "hardened" in entitlement_key

        return ApplicationPermissionEntry(
            entry_id=cls.generate_entry_id(profile_urn, PermissionType.ENTITLEMENT, entitlement_key),
            profile_urn=profile_urn,
            app_id=app_id,
            permission_type=PermissionType.ENTITLEMENT,
            identifier=entitlement_key,
            category=cat,
            display_name=disp,
            declared_description=f"Mach-O declared code signing entitlement: {entitlement_key}",
            authorization_status=AuthorizationStatus.DECLARED,
            risk_weight=weight,
            is_hardened_runtime_exception=is_hr,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
        )

    @classmethod
    def classify_usage_description(
        cls,
        desc_key: str,
        text_content: str,
        profile_urn: str,
        app_id: str,
    ) -> ApplicationPermissionEntry:
        """Classify a declared Info.plist privacy usage description into strongly typed entry."""
        if desc_key in KNOWN_PRIVACY_USAGES:
            cat, disp, weight = KNOWN_PRIVACY_USAGES[desc_key]
        else:
            cat = PermissionCategory.OTHER
            disp = desc_key.replace("UsageDescription", "").replace("NS", "")
            weight = 3.0

        return ApplicationPermissionEntry(
            entry_id=cls.generate_entry_id(profile_urn, PermissionType.PRIVACY_USAGE_DESCRIPTION, desc_key),
            profile_urn=profile_urn,
            app_id=app_id,
            permission_type=PermissionType.PRIVACY_USAGE_DESCRIPTION,
            identifier=desc_key,
            category=cat,
            display_name=disp,
            declared_description=str(text_content).strip(),
            authorization_status=AuthorizationStatus.DECLARED,
            risk_weight=weight,
            is_hardened_runtime_exception=False,
            is_user_managed_protected=True,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
        )

    @classmethod
    def extract_privacy_usage_descriptions(
        cls,
        info_plist_input: Union[Path, str, Dict[str, Any]],
        profile_urn: str,
        app_id: str,
    ) -> List[ApplicationPermissionEntry]:
        """Safely extract NS*UsageDescription entries from Info.plist or parsed dictionary.

        Enforces SC-04 (non-surveillance boundary) and pure Python deserialization.
        """
        entries: List[ApplicationPermissionEntry] = []
        data: Dict[str, Any] = {}

        if isinstance(info_plist_input, dict):
            data = info_plist_input
        else:
            plist_path = validate_privacy_boundary(info_plist_input)
            if plist_path.is_dir():
                plist_path = plist_path / "Contents" / "Info.plist"
            if not plist_path.exists():
                return []
            try:
                with open(plist_path, "rb") as fp:
                    data = plistlib.load(fp)
            except Exception as exc:
                logger.debug(f"Failed to parse Info.plist at {plist_path}: {exc}")
                return []

        for key, val in data.items():
            if key.startswith("NS") and "UsageDescription" in key:
                entries.append(
                    cls.classify_usage_description(
                        desc_key=key,
                        text_content=str(val),
                        profile_urn=profile_urn,
                        app_id=app_id,
                    )
                )

        return entries

    @classmethod
    def record_application_capabilities(
        cls,
        profile_urn: str,
        app_id: str,
        bundle_path: Optional[Union[Path, str]] = None,
        declared_entitlements: Optional[List[str]] = None,
        info_plist_data: Optional[Dict[str, Any]] = None,
        db_conn: Optional[sqlite3.Connection] = None,
    ) -> List[ApplicationPermissionEntry]:
        """Record and persist all accessible declared entitlements and privacy descriptions."""
        entries: List[ApplicationPermissionEntry] = []

        # 1. Extract Info.plist descriptions
        if info_plist_data is not None:
            entries.extend(
                cls.extract_privacy_usage_descriptions(
                    info_plist_input=info_plist_data,
                    profile_urn=profile_urn,
                    app_id=app_id,
                )
            )
        elif bundle_path is not None:
            entries.extend(
                cls.extract_privacy_usage_descriptions(
                    info_plist_input=bundle_path,
                    profile_urn=profile_urn,
                    app_id=app_id,
                )
            )

        # 2. Extract declared Mach-O entitlements
        if declared_entitlements:
            for ent_key in sorted(set(declared_entitlements)):
                entries.append(
                    cls.classify_entitlement(
                        entitlement_key=ent_key,
                        profile_urn=profile_urn,
                        app_id=app_id,
                    )
                )

        # 3. Persist to SQLite if connection provided
        if db_conn is not None and entries:
            cls.save_permission_entries(entries, db_conn)

        return entries

    @staticmethod
    def save_permission_entries(
        entries: List[ApplicationPermissionEntry],
        db_conn: sqlite3.Connection,
    ) -> None:
        """Persist permission entries into SQLite using parameterized transactions."""
        query = """
        INSERT INTO application_permissions_and_entitlements (
            entry_id, profile_urn, app_id, permission_type, identifier,
            category, display_name, declared_description, authorization_status,
            risk_weight, is_hardened_runtime_exception, is_user_managed_protected,
            is_autonomous_mutation_allowed, observed_at, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (profile_urn, permission_type, identifier) DO UPDATE SET
            display_name = excluded.display_name,
            declared_description = excluded.declared_description,
            authorization_status = excluded.authorization_status,
            risk_weight = excluded.risk_weight,
            is_hardened_runtime_exception = excluded.is_hardened_runtime_exception,
            is_user_managed_protected = excluded.is_user_managed_protected,
            is_autonomous_mutation_allowed = excluded.is_autonomous_mutation_allowed,
            observed_at = excluded.observed_at;
        """
        params = [
            (
                e.entry_id,
                e.profile_urn,
                e.app_id,
                e.permission_type.value,
                e.identifier,
                e.category.value,
                e.display_name,
                e.declared_description,
                e.authorization_status.value,
                e.risk_weight,
                1 if e.is_hardened_runtime_exception else 0,
                1 if e.is_user_managed_protected else 0,
                1 if e.is_autonomous_mutation_allowed else 0,
                e.observed_at,
                0,  # scan_proves_safe = 0
            )
            for e in entries
        ]
        with db_conn:
            db_conn.executemany(query, params)

    @staticmethod
    def get_application_permissions(
        profile_urn: str,
        db_conn: sqlite3.Connection,
    ) -> List[ApplicationPermissionEntry]:
        """Retrieve all recorded permission and entitlement entries for an application profile."""
        query = """
        SELECT * FROM application_permissions_and_entitlements
        WHERE profile_urn = ?
        ORDER BY category, risk_weight DESC;
        """
        cursor = db_conn.cursor()
        cursor.execute(query, (profile_urn,))
        return [ApplicationPermissionEntry.from_row(row) for row in cursor.fetchall()]

    @staticmethod
    def get_application_permission_summary(
        profile_urn: str,
        db_conn: sqlite3.Connection,
    ) -> Optional[ApplicationPermissionSummary]:
        """Retrieve aggregated permission summary from database view v_application_permission_summary."""
        query = """
        SELECT * FROM v_application_permission_summary
        WHERE profile_urn = ?;
        """
        cursor = db_conn.cursor()
        cursor.execute(query, (profile_urn,))
        row = cursor.fetchone()
        if row and row["profile_urn"]:
            return ApplicationPermissionSummary.from_row(row)
        return None

    @staticmethod
    def list_all_summaries(db_conn: sqlite3.Connection) -> List[ApplicationPermissionSummary]:
        """List all application permission summaries across registered application profiles."""
        query = """
        SELECT * FROM v_application_permission_summary
        ORDER BY composite_permission_risk_score DESC, display_name ASC;
        """
        cursor = db_conn.cursor()
        cursor.execute(query)
        return [ApplicationPermissionSummary.from_row(row) for row in cursor.fetchall()]

    @classmethod
    def evaluate_permission_protection(
        cls,
        profile_urn: str,
        ownership: Union[ComponentOwnership, str],
        requested_mutation: str = "MODIFY_PERMISSION",
    ) -> Dict[str, Any]:
        """Evaluate whether an autonomous agent is allowed to mutate an application's permissions.

        Enforces SC-02: permissions of USER_MANAGED and VENDOR_MANAGED applications are
        strictly sovereign. Autonomous agents are permanently barred from revoking, granting,
        or modifying user application permissions.
        """
        ownership_val = ownership.value if isinstance(ownership, ComponentOwnership) else str(ownership)
        is_user_managed = ownership_val in (
            ComponentOwnership.USER_MANAGED.value,
            ComponentOwnership.VENDOR_MANAGED.value,
        )

        return {
            "profile_urn": profile_urn,
            "ownership": ownership_val,
            "requested_mutation": requested_mutation,
            "is_user_managed_protected": is_user_managed,
            "is_autonomous_mutation_allowed": False,  # SC-02: always False for safety
            "protection_reason": (
                "Component ownership sovereignty protection (SC-02): permissions and entitlements "
                "belong exclusively to user sovereignty. Autonomous agents cannot alter, revoke, "
                "or grant permissions on user or vendor applications."
            ),
            "scan_proves_safe": False,
        }

    @classmethod
    def generate_mock_permissions(
        cls,
        profile_urn: str,
        app_id: str,
        category: str = "USER_DESKTOP_GUI",
    ) -> List[ApplicationPermissionEntry]:
        """Generate deterministic, realistic mock permissions and entitlements for testing and CI."""
        entries: List[ApplicationPermissionEntry] = []
        app_id_lower = app_id.lower()

        if "chrome" in app_id_lower or "browser" in app_id_lower:
            # Modern browser: Sandboxed, network client/server, camera, mic, JIT
            entries.extend([
                cls.classify_entitlement("com.apple.security.app-sandbox", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.network.client", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.network.server", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.cs.allow-jit", profile_urn, app_id),
                cls.classify_usage_description(
                    "NSCameraUsageDescription",
                    "Google Chrome needs camera access to enable video calls.",
                    profile_urn,
                    app_id,
                ),
                cls.classify_usage_description(
                    "NSMicrophoneUsageDescription",
                    "Google Chrome needs microphone access to enable voice calls.",
                    profile_urn,
                    app_id,
                ),
            ])
        elif "code" in app_id_lower or "ide" in app_id_lower:
            # IDE: Hardened runtime exceptions (unsigned exec memory, debugger), automation
            entries.extend([
                cls.classify_entitlement("com.apple.security.cs.allow-unsigned-executable-memory", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.cs.debugger", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.cs.disable-library-validation", profile_urn, app_id),
                cls.classify_usage_description(
                    "NSAppleEventsUsageDescription",
                    "Visual Studio Code needs automation access to integrate with developer tools.",
                    profile_urn,
                    app_id,
                ),
            ])
        elif "terminal" in app_id_lower or "iterm" in app_id_lower:
            # Terminal: Full Disk Access, Automation, System Admin
            entries.extend([
                cls.classify_usage_description(
                    "NSSystemAdministrationUsageDescription",
                    "Terminal requires administration access for executing system maintenance.",
                    profile_urn,
                    app_id,
                ),
                cls.classify_usage_description(
                    "NSAppleEventsUsageDescription",
                    "Terminal uses AppleEvents to script system utilities.",
                    profile_urn,
                    app_id,
                ),
            ])
        else:
            # Standard Sandboxed Desktop App
            entries.extend([
                cls.classify_entitlement("com.apple.security.app-sandbox", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.network.client", profile_urn, app_id),
                cls.classify_entitlement("com.apple.security.files.user-selected.read-only", profile_urn, app_id),
            ])

        return entries
