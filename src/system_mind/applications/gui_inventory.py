"""GUI application inventory collector and structural bundle inspector for macOS."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from pathlib import Path
import platform
import plistlib
import struct
import subprocess
from typing import Any, Dict, List, Optional, Set

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import (
    ApplicationProfileEngine,
    ApplicationProfileValidator,
)

logger = logging.getLogger("system_mind.applications.gui_inventory")


@dataclass(frozen=True)
class GuiAppInventoryResult:
    """Strongly-typed snapshot report of discovered GUI applications."""

    collection_timestamp: str
    collection_method: str
    host_platform: str
    profiles: List[ApplicationProfile] = field(default_factory=list)
    total_count: int = 0
    system_managed_count: int = 0
    vendor_managed_count: int = 0
    user_managed_count: int = 0
    scan_proves_safe: bool = False  # Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe must be False."""
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def find_by_bundle_id(self, bundle_id: str) -> Optional[ApplicationProfile]:
        """Lookup an application profile by case-insensitive bundle identifier."""
        target = bundle_id.lower()
        for p in self.profiles:
            if p.bundle_id and p.bundle_id.lower() == target:
                return p
        return None

    def find_by_name(self, name: str) -> Optional[ApplicationProfile]:
        """Lookup an application profile by case-insensitive display name."""
        target = name.lower()
        for p in self.profiles:
            if p.display_name.lower() == target:
                return p
        return None

    def filter_by_ownership(self, ownership: ComponentOwnership) -> List[ApplicationProfile]:
        """Filter discovered application profiles by ownership tier."""
        return [p for p in self.profiles if p.ownership == ownership]

    def filter_by_category(self, category: AppProfileCategory) -> List[ApplicationProfile]:
        """Filter discovered application profiles by functional category."""
        return [p for p in self.profiles if p.effective_category == category]

    def to_dict(self) -> Dict[str, Any]:
        """Serialize inventory report to dictionary representation."""
        return {
            "collection_timestamp": self.collection_timestamp,
            "collection_method": self.collection_method,
            "host_platform": self.host_platform,
            "total_count": self.total_count,
            "system_managed_count": self.system_managed_count,
            "vendor_managed_count": self.vendor_managed_count,
            "user_managed_count": self.user_managed_count,
            "scan_proves_safe": self.scan_proves_safe,
            "profiles": [p.to_dict() for p in self.profiles],
        }


@dataclass(frozen=True)
class GuiAppInventoryDelta:
    """Incremental differences between consecutive GUI application inventory scans."""

    added: List[ApplicationProfile] = field(default_factory=list)
    updated: List[ApplicationProfile] = field(default_factory=list)
    removed: List[ApplicationProfile] = field(default_factory=list)
    unchanged_count: int = 0
    scan_proves_safe: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize delta representation to dictionary."""
        return {
            "added_count": len(self.added),
            "updated_count": len(self.updated),
            "removed_count": len(self.removed),
            "unchanged_count": self.unchanged_count,
            "added": [p.to_dict() for p in self.added],
            "updated": [p.to_dict() for p in self.updated],
            "removed": [p.to_dict() for p in self.removed],
            "scan_proves_safe": self.scan_proves_safe,
        }


class GuiAppInventoryCollector:
    """Read-only, passive introspection engine for macOS installed GUI applications (.app bundles)."""

    DEFAULT_SEARCH_ROOTS: List[Path] = [
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/System/Applications/Utilities"),
        Path.home() / "Applications",
        Path("/System/Library/CoreServices/Applications"),
    ]

    @classmethod
    def detect_package_source(cls, bundle_path: Path) -> PackageSource:
        """Deterministically detect distribution channel or package manager for a bundle."""
        # 1. Mac App Store (presence of _MASReceipt receipt file)
        receipt_file = bundle_path / "Contents" / "_MASReceipt" / "receipt"
        if receipt_file.is_file():
            return PackageSource.MAC_APP_STORE

        path_str = str(bundle_path)

        # 2. System Preinstalled (located under read-only system volume)
        if path_str.startswith(("/System/", "/System/Applications")):
            return PackageSource.SYSTEM_PREINSTALLED

        # 3. Homebrew Cask (symlink or installed under Homebrew Caskroom)
        try:
            if bundle_path.is_symlink():
                target = str(bundle_path.resolve())
                if "/caskroom/" in target.lower():
                    return PackageSource.HOMEBREW_CASK
        except Exception:
            pass

        if "/caskroom/" in path_str.lower():
            return PackageSource.HOMEBREW_CASK

        # 4. Default for third-party macOS applications
        return PackageSource.MANUAL_DMG_PKG

    @classmethod
    def detect_architecture(cls, executable_path: Optional[Path]) -> str:
        """Inspect Mach-O binary headers to determine binary architecture safely."""
        if not executable_path or not executable_path.is_file():
            return "arm64" if platform.machine() == "arm64" else "x86_64"

        try:
            with open(executable_path, "rb") as fp:
                header = fp.read(4)

                if len(header) < 4:
                    return "unknown"

                # Universal / Fat Binary: 0xcafebabe or 0xbebafeca
                if header in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
                    return "universal"

                # 64-bit Mach-O little-endian (arm64 or x86_64 on Darwin): 0xcffaedfe
                if header == b"\xcf\xfa\xed\xfe":
                    # Check CPU type at offset 4-8
                    fp.seek(4)
                    cpu_bytes = fp.read(4)
                    if len(cpu_bytes) == 4:
                        cpu_type = struct.unpack("<I", cpu_bytes)[0]
                        # CPU_TYPE_ARM64 = 0x0100000c (16777228)
                        if cpu_type == 0x0100000c:
                            return "arm64"
                        # CPU_TYPE_X86_64 = 0x01000007 (16777223)
                        elif cpu_type == 0x01000007:
                            return "x86_64"
                    return platform.machine() or "arm64"

                # 64-bit Mach-O big-endian: 0xfeedfacf
                if header == b"\xfe\xed\xfa\xcf":
                    return "universal"

        except Exception as exc:
            logger.debug(f"Failed to read binary header for {executable_path}: {exc}")

        return platform.machine() or "arm64"

    @classmethod
    def detect_sandbox_and_entitlements(
        cls,
        bundle_path: Path,
        info_data: Dict[str, Any],
    ) -> tuple[SandboxStatus, List[str]]:
        """Introspect App Sandbox status and declared entitlements from bundle structure."""
        declared_entitlements: List[str] = []
        is_sandboxed = False

        # Look for explicit entitlements plist in Resources or bundle root if present
        entitlements_candidates = [
            bundle_path / "Contents" / "Resources" / "entitlements.plist",
            bundle_path / "Contents" / "entitlements.plist",
        ]

        for cand in entitlements_candidates:
            if cand.is_file():
                try:
                    with open(cand, "rb") as fp:
                        ent_data = plistlib.load(fp)
                    if isinstance(ent_data, dict):
                        for k, v in ent_data.items():
                            if v is True or (isinstance(v, list) and v):
                                declared_entitlements.append(k)
                                if k == "com.apple.security.app-sandbox":
                                    is_sandboxed = True
                except Exception:
                    pass

        # Check App Sandbox receipt/container marker or App Store requirement
        receipt_file = bundle_path / "Contents" / "_MASReceipt" / "receipt"
        if receipt_file.is_file():
            # Mac App Store guidelines require App Sandbox for all non-system submissions
            is_sandboxed = True
            if "com.apple.security.app-sandbox" not in declared_entitlements:
                declared_entitlements.append("com.apple.security.app-sandbox")

        sandbox_status = SandboxStatus.SANDBOXED if is_sandboxed else SandboxStatus.NOT_SANDBOXED
        return sandbox_status, declared_entitlements

    @classmethod
    def classify_ownership_and_category(
        cls,
        bundle_id: str,
        name: str,
        bundle_path: Path,
    ) -> tuple[ComponentOwnership, AppProfileCategory, InstallScope]:
        """Classify component ownership, functional category, and installation scope."""
        import posixpath

        path_str = posixpath.normpath(str(bundle_path).replace("\\", "/"))
        while path_str.startswith("//"):
            path_str = path_str[1:]
        bid = bundle_id.lower()
        name_lower = name.lower()

        # 1. System-Managed Core OS (must live under /System/Library/CoreServices or Finder/Dock under /System/)
        if "/system/library/coreservices/" in path_str.lower() or (
            path_str.startswith("/system/") and bid in ("com.apple.finder", "com.apple.dock")
        ):
            return (
                ComponentOwnership.SYSTEM_MANAGED,
                AppProfileCategory.SYSTEM_CORE,
                InstallScope.SYSTEM_WIDE,
            )

        # 2. System-Managed Bundled Apple Apps (must reside in OS system volume, never user-writable paths)
        if path_str.startswith(
            (
                "/System/Applications",
                "/System/Library",
                "/System/Cryptexes/",
                "/System/Volumes/Preboot/Cryptexes/",
            )
        ):
            return (
                ComponentOwnership.SYSTEM_MANAGED,
                AppProfileCategory.SYSTEM_BUNDLED,
                InstallScope.SYSTEM_WIDE,
            )

        # 3. User-Local Applications (installed in user home folder)
        if "/users/" in path_str.lower() or str(Path.home()) in path_str:
            return (
                ComponentOwnership.USER_MANAGED,
                AppProfileCategory.USER_DESKTOP_GUI,
                InstallScope.USER_LOCAL,
            )

        # 4. Third-Party Applications in /Applications
        # Specific enterprise/managed packages (e.g. MDM or vendor suites)
        if any(v in bid for v in ("microsoft.teams", "cisco.webex", "jamf", "kandji")):
            return (
                ComponentOwnership.VENDOR_MANAGED,
                AppProfileCategory.VENDOR_MANAGED,
                InstallScope.SYSTEM_WIDE,
            )

        # Third-party developer tools installed by user
        if any(d in bid for d in ("vscode", "sublime", "intellij", "pycharm", "postman")) or any(
            d in name_lower for d in ("visual studio code", "sublime text", "intellij", "pycharm")
        ):
            return (
                ComponentOwnership.USER_MANAGED,
                AppProfileCategory.USER_DESKTOP_GUI,
                InstallScope.SYSTEM_WIDE,
            )

        # Default third-party user desktop applications
        return (
            ComponentOwnership.USER_MANAGED,
            AppProfileCategory.USER_DESKTOP_GUI,
            InstallScope.SYSTEM_WIDE,
        )

    @classmethod
    def scan_single_bundle(cls, bundle_path: Path) -> Optional[ApplicationProfile]:
        """Safely parse a single .app bundle into an authoritative ApplicationProfile."""
        if not bundle_path.is_dir() or bundle_path.suffix != ".app":
            return None

        plist_path = bundle_path / "Contents" / "Info.plist"
        if not plist_path.is_file():
            return None

        try:
            with open(plist_path, "rb") as fp:
                data = plistlib.load(fp)

            if not isinstance(data, dict):
                return None

            # Extract bundle identifier
            bundle_id = data.get("CFBundleIdentifier")
            if not bundle_id or not isinstance(bundle_id, str):
                bundle_id = f"local.{bundle_path.stem.lower()}"

            # Extract display name and detect bundle renaming drift
            declared_plist_name = data.get("CFBundleDisplayName") or data.get("CFBundleName") or ""
            name = declared_plist_name or bundle_path.stem
            if not isinstance(name, str) or not name.strip():
                name = bundle_path.stem
            is_renamed_bundle = bool(
                isinstance(declared_plist_name, str)
                and declared_plist_name.strip()
                and bundle_path.stem.lower() != declared_plist_name.strip().lower()
            )

            # Extract version strings
            version = data.get("CFBundleShortVersionString") or data.get("CFBundleVersion") or "1.0.0"
            if not isinstance(version, str):
                version = str(version)

            build_version = data.get("CFBundleVersion") or ""
            if not isinstance(build_version, str):
                build_version = str(build_version)

            # Executable binary path & partial install detection
            executable_name = data.get("CFBundleExecutable")
            executable_path_str = ""
            exec_path_obj: Optional[Path] = None
            executable_exists = False
            install_completeness = "COMPLETE"
            is_partial_install = False

            if isinstance(executable_name, str) and executable_name.strip():
                candidate_exec = bundle_path / "Contents" / "MacOS" / executable_name
                executable_path_str = str(candidate_exec)
                if candidate_exec.exists():
                    exec_path_obj = candidate_exec
                    executable_exists = True
                    try:
                        if candidate_exec.stat().st_size < 4:
                            install_completeness = "PARTIAL_TRUNCATED_BINARY"
                            is_partial_install = True
                    except OSError:
                        install_completeness = "PARTIAL_UNREADABLE_BINARY"
                        is_partial_install = True
                else:
                    install_completeness = "PARTIAL_MISSING_EXECUTABLE"
                    is_partial_install = True
            else:
                executable_path_str = str(bundle_path / "Contents" / "MacOS" / name)
                install_completeness = "PARTIAL_MISSING_EXECUTABLE_KEY"
                is_partial_install = True

            # Classify ownership, category, and install scope
            ownership, category, install_scope = cls.classify_ownership_and_category(
                bundle_id, name, bundle_path
            )

            # Detect package source and architecture
            package_source = cls.detect_package_source(bundle_path)
            architecture = cls.detect_architecture(exec_path_obj)

            # Detect App Sandbox and declared entitlements
            sandbox_status, declared_entitlements = cls.detect_sandbox_and_entitlements(bundle_path, data)

            # Determine honest signing posture from structural _CodeSignature presence
            has_code_signature = (
                (bundle_path / "Contents" / "_CodeSignature" / "CodeResources").is_file()
                or (bundle_path / "Contents" / "_CodeSignature").is_dir()
            )
            is_apple_system = bundle_id.lower().startswith("com.apple.") and str(bundle_path).startswith("/System/")
            spoofed_system_id = bundle_id.lower().startswith("com.apple.") and not str(bundle_path).startswith("/System/")
            if is_apple_system and has_code_signature:
                signing_authority = SigningAuthority.APPLE_PLATFORM
                signature_status = SignatureStatus.SIGNED_VALID
            elif is_apple_system:
                signing_authority = SigningAuthority.APPLE_PLATFORM
                signature_status = SignatureStatus.UNKNOWN
            elif has_code_signature:
                # Present signature directory requires verification via SigningEvidenceExtractor
                signing_authority = SigningAuthority.UNKNOWN
                signature_status = SignatureStatus.UNKNOWN
            else:
                signing_authority = SigningAuthority.UNKNOWN
                signature_status = SignatureStatus.UNSIGNED

            # Autonomous updates exclusion invariant (SC-02)
            is_excluded = True if ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED) else False

            # Normalize app_id
            app_id = bundle_id

            profile = ApplicationProfile(
                app_id=app_id,
                display_name=name,
                app_type=ApplicationType.SYSTEM_CORE if category in (AppProfileCategory.SYSTEM_CORE, AppProfileCategory.SYSTEM_BUNDLED) else ApplicationType.USER_DESKTOP_APP,
                install_scope=install_scope,
                install_path=str(bundle_path),
                executable_path=executable_path_str,
                ownership=ownership,
                managed_by=package_source.value,
                is_excluded_from_autonomous_updates=is_excluded,
                metadata={
                    "bundle_path": str(bundle_path),
                    "bundle_folder_name": bundle_path.name,
                    "declared_plist_name": declared_plist_name if isinstance(declared_plist_name, str) else "",
                    "is_renamed_bundle": is_renamed_bundle,
                    "has_code_signature": has_code_signature,
                    "executable_exists": executable_exists,
                    "is_partial_install": is_partial_install,
                    "install_completeness": install_completeness,
                    "spoofed_system_bundle_id": spoofed_system_id,
                },
                bundle_id=bundle_id,
                version=version,
                build_version=build_version,
                architecture=architecture,
                category=category,
                publisher_name="Apple Inc." if is_apple_system else "",
                team_id="APPLE_PLATFORM" if is_apple_system else "",
                signing_authority=signing_authority,
                signature_status=signature_status,
                package_source=package_source,
                sandbox_status=sandbox_status,
                declared_entitlements=declared_entitlements,
                framework_dependencies=[],
                network_capability=NetworkCapability.UNKNOWN,
                background_modes=[],
                privacy_risk_score=0.2 if sandbox_status == SandboxStatus.SANDBOXED else 0.5,
                provenance_source="macos:gui_app_collector",
                scan_proves_safe=False,
            )

            # Non-surveillance privacy validation check
            violations = ApplicationProfileValidator.validate(profile)
            if violations:
                logger.debug(f"Skipping bundle {bundle_path} due to privacy/schema violation: {violations}")
                return None

            return profile

        except Exception as exc:
            logger.debug(f"Failed to scan bundle {bundle_path}: {exc}")
            return None

    @classmethod
    def get_mock_inventory(cls) -> List[ApplicationProfile]:
        """Generate high-fidelity, deterministic synthetic GUI applications across all tiers."""
        profiles: List[ApplicationProfile] = [
            # 1. Apple Core System
            ApplicationProfile(
                app_id="com.apple.finder",
                display_name="Finder",
                app_type=ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/System/Library/CoreServices/Finder.app",
                executable_path="/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                managed_by=PackageSource.SYSTEM_PREINSTALLED.value,
                is_excluded_from_autonomous_updates=False,
                bundle_id="com.apple.finder",
                version="14.0",
                build_version="14.0.1",
                architecture="arm64",
                category=AppProfileCategory.SYSTEM_CORE,
                publisher_name="Apple Inc.",
                team_id="APPLE_PLATFORM",
                signing_authority=SigningAuthority.APPLE_PLATFORM,
                signature_status=SignatureStatus.SIGNED_VALID,
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                sandbox_status=SandboxStatus.SANDBOXED,
                declared_entitlements=["com.apple.security.app-sandbox"],
                privacy_risk_score=0.1,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 2. Apple Bundled Browser
            ApplicationProfile(
                app_id="com.apple.Safari",
                display_name="Safari",
                app_type=ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/System/Applications/Safari.app",
                executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                managed_by=PackageSource.SYSTEM_PREINSTALLED.value,
                is_excluded_from_autonomous_updates=False,
                bundle_id="com.apple.Safari",
                version="18.0",
                build_version="18.0.0",
                architecture="arm64",
                category=AppProfileCategory.SYSTEM_BUNDLED,
                publisher_name="Apple Inc.",
                team_id="APPLE_PLATFORM",
                signing_authority=SigningAuthority.APPLE_PLATFORM,
                signature_status=SignatureStatus.SIGNED_VALID,
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                sandbox_status=SandboxStatus.SANDBOXED,
                declared_entitlements=["com.apple.security.app-sandbox", "com.apple.security.network.client"],
                privacy_risk_score=0.3,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 3. Apple Bundled Utility
            ApplicationProfile(
                app_id="com.apple.Terminal",
                display_name="Terminal",
                app_type=ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/System/Applications/Utilities/Terminal.app",
                executable_path="/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                managed_by=PackageSource.SYSTEM_PREINSTALLED.value,
                is_excluded_from_autonomous_updates=False,
                bundle_id="com.apple.Terminal",
                version="2.14",
                build_version="453",
                architecture="arm64",
                category=AppProfileCategory.SYSTEM_BUNDLED,
                publisher_name="Apple Inc.",
                team_id="APPLE_PLATFORM",
                signing_authority=SigningAuthority.APPLE_PLATFORM,
                signature_status=SignatureStatus.SIGNED_VALID,
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                sandbox_status=SandboxStatus.NOT_SANDBOXED,
                declared_entitlements=[],
                privacy_risk_score=0.4,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 4. Vendor-Managed Commercial Suite
            ApplicationProfile(
                app_id="com.microsoft.teams2",
                display_name="Microsoft Teams",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Microsoft Teams.app",
                executable_path="/Applications/Microsoft Teams.app/Contents/MacOS/Teams",
                ownership=ComponentOwnership.VENDOR_MANAGED,
                managed_by=PackageSource.MANUAL_DMG_PKG.value,
                is_excluded_from_autonomous_updates=True,
                bundle_id="com.microsoft.teams2",
                version="24.1",
                build_version="24.1.0",
                architecture="universal",
                category=AppProfileCategory.VENDOR_MANAGED,
                publisher_name="Microsoft Corporation",
                team_id="UBF8T346G9",
                signing_authority=SigningAuthority.DEVELOPER_ID,
                signature_status=SignatureStatus.NOTARIZED,
                package_source=PackageSource.MANUAL_DMG_PKG,
                sandbox_status=SandboxStatus.SANDBOXED,
                declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone"],
                privacy_risk_score=0.7,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 5. User-Managed Developer IDE
            ApplicationProfile(
                app_id="com.microsoft.VSCode",
                display_name="Visual Studio Code",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Visual Studio Code.app",
                executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by=PackageSource.MANUAL_DMG_PKG.value,
                is_excluded_from_autonomous_updates=True,
                bundle_id="com.microsoft.VSCode",
                version="1.95.0",
                build_version="1.95.0.0",
                architecture="arm64",
                category=AppProfileCategory.USER_DESKTOP_GUI,
                publisher_name="Microsoft Corporation",
                team_id="UBF8T346G9",
                signing_authority=SigningAuthority.DEVELOPER_ID,
                signature_status=SignatureStatus.NOTARIZED,
                package_source=PackageSource.MANUAL_DMG_PKG,
                sandbox_status=SandboxStatus.NOT_SANDBOXED,
                declared_entitlements=["com.apple.security.cs.allow-jit"],
                privacy_risk_score=0.4,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 6. User-Managed Mac App Store App
            ApplicationProfile(
                app_id="com.tinyspeck.slackmacgap",
                display_name="Slack",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Slack.app",
                executable_path="/Applications/Slack.app/Contents/MacOS/Slack",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by=PackageSource.MAC_APP_STORE.value,
                is_excluded_from_autonomous_updates=True,
                bundle_id="com.tinyspeck.slackmacgap",
                version="4.39.0",
                build_version="4.39.0.1",
                architecture="universal",
                category=AppProfileCategory.USER_DESKTOP_GUI,
                publisher_name="Slack Technologies, LLC",
                team_id="BQR82RBBHL",
                signing_authority=SigningAuthority.DEVELOPER_ID,
                signature_status=SignatureStatus.NOTARIZED,
                package_source=PackageSource.MAC_APP_STORE,
                sandbox_status=SandboxStatus.SANDBOXED,
                declared_entitlements=["com.apple.security.app-sandbox"],
                privacy_risk_score=0.5,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
            # 7. User-Local GUI App in ~/Applications
            ApplicationProfile(
                app_id="com.user.CustomTool",
                display_name="CustomTool",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.USER_LOCAL,
                install_path=str(Path.home() / "Applications" / "CustomTool.app"),
                executable_path=str(Path.home() / "Applications" / "CustomTool.app" / "Contents" / "MacOS" / "CustomTool"),
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by=PackageSource.MANUAL_DMG_PKG.value,
                is_excluded_from_autonomous_updates=True,
                bundle_id="com.user.CustomTool",
                version="0.1.0",
                build_version="1",
                architecture="arm64",
                category=AppProfileCategory.USER_DESKTOP_GUI,
                publisher_name="Self",
                team_id="",
                signing_authority=SigningAuthority.ADHOC,
                signature_status=SignatureStatus.ADHOC,
                package_source=PackageSource.MANUAL_DMG_PKG,
                sandbox_status=SandboxStatus.NOT_SANDBOXED,
                declared_entitlements=[],
                privacy_risk_score=0.3,
                provenance_source="mock:gui_app_collector",
                scan_proves_safe=False,
            ),
        ]
        return profiles

    @classmethod
    def scan(
        cls,
        mock: bool = False,
        roots: Optional[List[Path]] = None,
    ) -> GuiAppInventoryResult:
        """Execute GUI application inventory discovery scan."""
        now_iso = datetime.now(timezone.utc).isoformat()
        host = f"macOS {platform.mac_ver()[0]} ({platform.machine()})"

        if mock or platform.system() != "Darwin":
            profiles = cls.get_mock_inventory()
            method = "MOCK_PLATFORM_ADAPTER" if mock else "SIMULATED_NON_DARWIN"
        else:
            method = "DARWIN_GUI_BUNDLE_INTROSPECTION"
            search_roots = roots or cls.DEFAULT_SEARCH_ROOTS
            discovered_bundles: Set[Path] = set()

            for root in search_roots:
                if not root.is_dir():
                    continue
                try:
                    for item in root.iterdir():
                        if item.is_dir() and item.suffix == ".app":
                            discovered_bundles.add(item.resolve())
                except Exception as exc:
                    logger.debug(f"Could not iterate root {root}: {exc}")

            profiles = []
            for b_path in sorted(discovered_bundles):
                profile = cls.scan_single_bundle(b_path)
                if profile is not None:
                    profiles.append(profile)

        sys_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.SYSTEM_MANAGED)
        ven_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.VENDOR_MANAGED)
        usr_count = sum(1 for p in profiles if p.ownership == ComponentOwnership.USER_MANAGED)

        return GuiAppInventoryResult(
            collection_timestamp=now_iso,
            collection_method=method,
            host_platform=host,
            profiles=profiles,
            total_count=len(profiles),
            system_managed_count=sys_count,
            vendor_managed_count=ven_count,
            user_managed_count=usr_count,
            scan_proves_safe=False,
        )

    @classmethod
    def compute_deltas(
        cls,
        previous_profiles: List[ApplicationProfile],
        current_profiles: List[ApplicationProfile],
    ) -> GuiAppInventoryDelta:
        """Compute structural additions, updates, and removals between consecutive inventory scans."""
        prev_map = {p.app_id: p for p in previous_profiles}
        curr_map = {p.app_id: p for p in current_profiles}

        added: List[ApplicationProfile] = []
        updated: List[ApplicationProfile] = []
        removed: List[ApplicationProfile] = []
        unchanged_count = 0

        for app_id, curr_p in curr_map.items():
            if app_id not in prev_map:
                added.append(curr_p)
            else:
                prev_p = prev_map[app_id]
                # Check if version, build_version, install/executable path, display name, completeness, or signature changed
                if (
                    prev_p.version != curr_p.version
                    or prev_p.build_version != curr_p.build_version
                    or prev_p.install_path != curr_p.install_path
                    or prev_p.executable_path != curr_p.executable_path
                    or prev_p.display_name != curr_p.display_name
                    or prev_p.signature_status != curr_p.signature_status
                    or prev_p.metadata.get("install_completeness") != curr_p.metadata.get("install_completeness")
                ):
                    updated.append(curr_p)
                else:
                    unchanged_count += 1

        for app_id, prev_p in prev_map.items():
            if app_id not in curr_map:
                removed.append(prev_p)

        return GuiAppInventoryDelta(
            added=added,
            updated=updated,
            removed=removed,
            unchanged_count=unchanged_count,
            scan_proves_safe=False,
        )

    @classmethod
    def persist_to_database(
        cls,
        engine: ApplicationProfileEngine,
        device_id: str,
        profiles: List[ApplicationProfile],
    ) -> int:
        """Persist inventory application profiles to SQLite migration 0025 application_profiles table."""
        saved_count = 0
        for p in profiles:
            engine.save_profile(p, device_id=device_id)
            saved_count += 1
        return saved_count

    @classmethod
    def enrich_inventory_with_signatures(
        cls,
        result: GuiAppInventoryResult,
        extractor: Optional[Any] = None,
    ) -> GuiAppInventoryResult:
        """Enrich a GuiAppInventoryResult with cryptographic signing evidence (INV-SIG-07)."""
        from system_mind.applications.signing_evidence import SigningEvidenceExtractor

        ext = extractor or SigningEvidenceExtractor()
        enriched_profiles = ext.enrich_inventory_profiles(result.profiles)
        return GuiAppInventoryResult(
            collection_timestamp=result.collection_timestamp,
            collection_method=f"{result.collection_method}+signing_evidence",
            host_platform=result.host_platform,
            profiles=enriched_profiles,
            total_count=len(enriched_profiles),
            system_managed_count=sum(
                1 for p in enriched_profiles if p.ownership == ComponentOwnership.SYSTEM_MANAGED
            ),
            vendor_managed_count=sum(
                1 for p in enriched_profiles if p.ownership == ComponentOwnership.VENDOR_MANAGED
            ),
            user_managed_count=sum(
                1 for p in enriched_profiles if p.ownership == ComponentOwnership.USER_MANAGED
            ),
            scan_proves_safe=False,
        )

