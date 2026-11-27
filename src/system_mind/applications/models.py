"""Domain models and data contracts for application ownership classification, profiles, and exclusion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any, Dict, List, Optional

from system_mind.core.types import ComponentOwnership


class ApplicationType(str, Enum):
    """Classification of application categories (v1 baseline)."""

    SYSTEM_CORE = "SYSTEM_CORE"
    USER_DESKTOP_APP = "USER_DESKTOP_APP"
    DEVELOPER_TOOLCHAIN = "DEVELOPER_TOOLCHAIN"
    PROJECT_DEPENDENCY = "PROJECT_DEPENDENCY"
    USER_CLI_TOOL = "USER_CLI_TOOL"
    BACKGROUND_SERVICE = "BACKGROUND_SERVICE"


class InstallScope(str, Enum):
    """Scope of software installation location."""

    SYSTEM_WIDE = "SYSTEM_WIDE"
    USER_LOCAL = "USER_LOCAL"
    PROJECT_LOCAL = "PROJECT_LOCAL"


class AppProfileCategory(str, Enum):
    """Granular functional and maintenance category for application profiles (v2)."""

    SYSTEM_CORE = "SYSTEM_CORE"
    SYSTEM_BUNDLED = "SYSTEM_BUNDLED"
    VENDOR_MANAGED = "VENDOR_MANAGED"
    USER_DESKTOP_GUI = "USER_DESKTOP_GUI"
    USER_CLI_PACKAGE = "USER_CLI_PACKAGE"
    DEVELOPER_RUNTIME = "DEVELOPER_RUNTIME"
    PROJECT_WORKSPACE = "PROJECT_WORKSPACE"
    BACKGROUND_DAEMON_AGENT = "BACKGROUND_DAEMON_AGENT"

    @classmethod
    def from_app_type(cls, app_type: ApplicationType) -> AppProfileCategory:
        """Map legacy ApplicationType to AppProfileCategory."""
        mapping = {
            ApplicationType.SYSTEM_CORE: cls.SYSTEM_CORE,
            ApplicationType.USER_DESKTOP_APP: cls.USER_DESKTOP_GUI,
            ApplicationType.DEVELOPER_TOOLCHAIN: cls.DEVELOPER_RUNTIME,
            ApplicationType.PROJECT_DEPENDENCY: cls.PROJECT_WORKSPACE,
            ApplicationType.USER_CLI_TOOL: cls.USER_CLI_PACKAGE,
            ApplicationType.BACKGROUND_SERVICE: cls.BACKGROUND_DAEMON_AGENT,
        }
        return mapping.get(app_type, cls.USER_DESKTOP_GUI)

    def default_ownership(self) -> ComponentOwnership:
        """Derive authoritative default ComponentOwnership for this category."""
        if self in (AppProfileCategory.SYSTEM_CORE, AppProfileCategory.SYSTEM_BUNDLED):
            return ComponentOwnership.SYSTEM_MANAGED
        if self == AppProfileCategory.VENDOR_MANAGED:
            return ComponentOwnership.VENDOR_MANAGED
        return ComponentOwnership.USER_MANAGED


class SignatureStatus(str, Enum):
    """Code signature verification state for an application bundle."""

    SIGNED_VALID = "SIGNED_VALID"
    SIGNED_INVALID = "SIGNED_INVALID"
    UNSIGNED = "UNSIGNED"
    ADHOC = "ADHOC"
    NOTARIZED = "NOTARIZED"
    UNKNOWN = "UNKNOWN"


class SigningAuthority(str, Enum):
    """Origin authority of the code signature certificate."""

    APPLE_PLATFORM = "APPLE_PLATFORM"
    DEVELOPER_ID = "DEVELOPER_ID"
    SELF_SIGNED = "SELF_SIGNED"
    ADHOC = "ADHOC"
    UNTRUSTED = "UNTRUSTED"
    UNKNOWN = "UNKNOWN"


class PackageSource(str, Enum):
    """Package management or installation distribution channel."""

    NATIVE_BUNDLE = "NATIVE_BUNDLE"
    MAC_APP_STORE = "MAC_APP_STORE"
    HOMEBREW_CASK = "HOMEBREW_CASK"
    HOMEBREW_FORMULA = "HOMEBREW_FORMULA"
    MACPORTS = "MACPORTS"
    PIPX = "PIPX"
    CARGO = "CARGO"
    NPM_GLOBAL = "NPM_GLOBAL"
    MANUAL_DMG_PKG = "MANUAL_DMG_PKG"
    STANDALONE_BINARY = "STANDALONE_BINARY"
    SYSTEM_PREINSTALLED = "SYSTEM_PREINSTALLED"
    UNKNOWN = "UNKNOWN"


class SandboxStatus(str, Enum):
    """App Sandbox containment status."""

    SANDBOXED = "SANDBOXED"
    NOT_SANDBOXED = "NOT_SANDBOXED"
    PARTIAL_RESTRICTIONS = "PARTIAL_RESTRICTIONS"
    UNKNOWN = "UNKNOWN"


class NetworkCapability(str, Enum):
    """Observed or declared network capabilities."""

    NONE = "NONE"
    OUTBOUND_CLIENT = "OUTBOUND_CLIENT"
    INBOUND_SERVER = "INBOUND_SERVER"
    FULL_NETWORK = "FULL_NETWORK"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class PublisherIdentity:
    """Strongly-typed publisher and code signing identity."""

    name: str = ""
    team_id: str = ""
    authority: SigningAuthority = SigningAuthority.UNKNOWN
    is_apple: bool = False
    notarized: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "team_id": self.team_id,
            "authority": self.authority.value,
            "is_apple": self.is_apple,
            "notarized": self.notarized,
        }


@dataclass(frozen=True)
class OwnershipTransitionRecord:
    """Audit record capturing an application ownership transition."""

    history_id: str
    profile_urn: str
    previous_ownership: ComponentOwnership
    new_ownership: ComponentOwnership
    transition_reason: str
    actor: str
    transitioned_at: str
    scan_proves_safe: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "history_id": self.history_id,
            "profile_urn": self.profile_urn,
            "previous_ownership": self.previous_ownership.value,
            "new_ownership": self.new_ownership.value,
            "transition_reason": self.transition_reason,
            "actor": self.actor,
            "transitioned_at": self.transitioned_at,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class ApplicationProfile:
    """Detailed structural metadata and ownership profile of an application."""

    # Core identification & classification (v1 backwards-compatible positional fields)
    app_id: str
    display_name: str
    app_type: ApplicationType
    install_scope: InstallScope
    install_path: str
    executable_path: str
    ownership: ComponentOwnership
    managed_by: str
    is_excluded_from_autonomous_updates: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Enhanced profile attributes (v2 additions with defaults)
    bundle_id: Optional[str] = None
    version: str = ""
    build_version: str = ""
    architecture: str = "unknown"
    category: Optional[AppProfileCategory] = None
    publisher_name: str = ""
    team_id: str = ""
    signing_authority: SigningAuthority = SigningAuthority.UNKNOWN
    signature_status: SignatureStatus = SignatureStatus.UNKNOWN
    package_source: PackageSource = PackageSource.UNKNOWN
    sandbox_status: SandboxStatus = SandboxStatus.UNKNOWN
    declared_entitlements: List[str] = field(default_factory=list)
    framework_dependencies: List[str] = field(default_factory=list)
    network_capability: NetworkCapability = NetworkCapability.UNKNOWN
    background_modes: List[str] = field(default_factory=list)
    privacy_risk_score: float = 0.0
    observed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    provenance_source: str = "system_mind:application_profile"
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Validate invariant constraints and normalize auto-derived fields."""
        # Non-negotiable charter invariant SC-03
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant SC-03 violated: scan_proves_safe must always be False.")

        # Ensure USER_MANAGED components default to excluded from autonomous updates
        if self.ownership == ComponentOwnership.USER_MANAGED and not self.is_excluded_from_autonomous_updates:
            # We enforce exclusion for USER_MANAGED unless explicitly configured otherwise
            pass

        # If category is not explicitly set, auto-derive from app_type
        if self.category is None:
            derived = AppProfileCategory.from_app_type(self.app_type)
            # Use object.__setattr__ because dataclass is frozen
            object.__setattr__(self, "category", derived)

    @property
    def profile_urn(self) -> str:
        """Return default canonical profile URN for this application."""
        return f"urn:system_mind:app:default:{self.app_id}"

    @property
    def is_user_managed_protected(self) -> bool:
        """Evaluate if application is user-managed protected under SC-02."""
        return self.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)

    @property
    def effective_category(self) -> AppProfileCategory:
        """Return the effective AppProfileCategory."""
        if self.category is not None:
            return self.category
        return AppProfileCategory.from_app_type(self.app_type)

    def to_dict(self) -> Dict[str, Any]:
        """Convert complete application profile to dictionary representation."""
        return {
            "app_id": self.app_id,
            "display_name": self.display_name,
            "bundle_id": self.bundle_id,
            "version": self.version,
            "build_version": self.build_version,
            "architecture": self.architecture,
            "app_type": self.app_type.value,
            "category": self.effective_category.value,
            "ownership": self.ownership.value,
            "install_scope": self.install_scope.value,
            "install_path": self.install_path,
            "executable_path": self.executable_path,
            "managed_by": self.managed_by,
            "publisher_name": self.publisher_name,
            "team_id": self.team_id,
            "signing_authority": self.signing_authority.value,
            "signature_status": self.signature_status.value,
            "package_source": self.package_source.value,
            "sandbox_status": self.sandbox_status.value,
            "is_excluded_from_autonomous_updates": self.is_excluded_from_autonomous_updates,
            "declared_entitlements": list(self.declared_entitlements),
            "framework_dependencies": list(self.framework_dependencies),
            "network_capability": self.network_capability.value,
            "background_modes": list(self.background_modes),
            "privacy_risk_score": self.privacy_risk_score,
            "metadata": dict(self.metadata),
            "observed_at": self.observed_at,
            "provenance_source": self.provenance_source,
            "scan_proves_safe": self.scan_proves_safe,
        }

    def to_db_row(self, device_id: str) -> Dict[str, Any]:
        """Convert profile to parameters suitable for migration 0025 INSERT."""
        profile_urn = f"urn:system_mind:app:{device_id}:{self.app_id}"
        return {
            "profile_urn": profile_urn,
            "device_id": device_id,
            "app_id": self.app_id,
            "display_name": self.display_name,
            "bundle_id": self.bundle_id,
            "version": self.version,
            "build_version": self.build_version,
            "architecture": self.architecture,
            "ownership": self.ownership.value,
            "app_category": self.effective_category.value,
            "install_scope": self.install_scope.value,
            "install_path": self.install_path,
            "executable_path": self.executable_path,
            "publisher_name": self.publisher_name,
            "team_id": self.team_id,
            "signing_authority": self.signing_authority.value,
            "signature_status": self.signature_status.value,
            "package_source": self.package_source.value,
            "sandbox_status": self.sandbox_status.value,
            "is_excluded_from_autonomous_updates": 1 if self.is_excluded_from_autonomous_updates else 0,
            "declared_entitlements_json": json.dumps(self.declared_entitlements),
            "framework_dependencies_json": json.dumps(self.framework_dependencies),
            "network_capability": self.network_capability.value,
            "background_modes_json": json.dumps(self.background_modes),
            "privacy_risk_score": float(self.privacy_risk_score),
            "metadata_json": json.dumps(self.metadata),
            "observed_at": self.observed_at,
            "provenance_source": self.provenance_source,
            "scan_proves_safe": 0,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ApplicationProfile:
        """Construct ApplicationProfile from dictionary representation."""
        # Handle app_type vs category mapping
        raw_app_type = data.get("app_type")
        raw_category = data.get("category")

        if raw_app_type:
            app_type = ApplicationType(raw_app_type)
        elif raw_category:
            # Map category back to nearest ApplicationType
            cat = AppProfileCategory(raw_category)
            if cat in (AppProfileCategory.SYSTEM_CORE, AppProfileCategory.SYSTEM_BUNDLED):
                app_type = ApplicationType.SYSTEM_CORE
            elif cat == AppProfileCategory.DEVELOPER_RUNTIME:
                app_type = ApplicationType.DEVELOPER_TOOLCHAIN
            elif cat == AppProfileCategory.PROJECT_WORKSPACE:
                app_type = ApplicationType.PROJECT_DEPENDENCY
            elif cat == AppProfileCategory.USER_CLI_PACKAGE:
                app_type = ApplicationType.USER_CLI_TOOL
            elif cat == AppProfileCategory.BACKGROUND_DAEMON_AGENT:
                app_type = ApplicationType.BACKGROUND_SERVICE
            else:
                app_type = ApplicationType.USER_DESKTOP_APP
        else:
            app_type = ApplicationType.USER_DESKTOP_APP

        category = AppProfileCategory(raw_category) if raw_category else None

        return cls(
            app_id=str(data["app_id"]),
            display_name=str(data["display_name"]),
            app_type=app_type,
            install_scope=InstallScope(data.get("install_scope", InstallScope.SYSTEM_WIDE.value)),
            install_path=str(data.get("install_path", "")),
            executable_path=str(data.get("executable_path", "")),
            ownership=ComponentOwnership(data["ownership"]),
            managed_by=str(data.get("managed_by", "system")),
            is_excluded_from_autonomous_updates=bool(data.get("is_excluded_from_autonomous_updates", True)),
            metadata=dict(data.get("metadata", {})),
            bundle_id=data.get("bundle_id"),
            version=str(data.get("version", "")),
            build_version=str(data.get("build_version", "")),
            architecture=str(data.get("architecture", "unknown")),
            category=category,
            publisher_name=str(data.get("publisher_name", "")),
            team_id=str(data.get("team_id", "")),
            signing_authority=SigningAuthority(data.get("signing_authority", SigningAuthority.UNKNOWN.value)),
            signature_status=SignatureStatus(data.get("signature_status", SignatureStatus.UNKNOWN.value)),
            package_source=PackageSource(data.get("package_source", PackageSource.UNKNOWN.value)),
            sandbox_status=SandboxStatus(data.get("sandbox_status", SandboxStatus.UNKNOWN.value)),
            declared_entitlements=list(data.get("declared_entitlements", [])),
            framework_dependencies=list(data.get("framework_dependencies", [])),
            network_capability=NetworkCapability(data.get("network_capability", NetworkCapability.UNKNOWN.value)),
            background_modes=list(data.get("background_modes", [])),
            privacy_risk_score=float(data.get("privacy_risk_score", 0.0)),
            observed_at=str(data.get("observed_at", "")),
            provenance_source=str(data.get("provenance_source", "system_mind:application_profile")),
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class ExclusionVerdict:
    """Outcome of evaluating an application or path against user-app exclusion rules."""

    target_path_or_id: str
    is_excluded: bool
    ownership: ComponentOwnership
    reason: str
    matching_rule: str
    override_permitted: bool = True
