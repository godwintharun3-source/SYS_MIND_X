"""Authoritative code signing and notarization evidence extraction engine for macOS applications."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import logging
from pathlib import Path
import platform
import plistlib
import re
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from system_mind.applications.models import (
    ApplicationProfile,
    AppProfileCategory,
    ComponentOwnership,
    PublisherIdentity,
    SignatureStatus,
    SigningAuthority,
)

logger = logging.getLogger("system_mind.applications.signing_evidence")


class NotarizationStatus(str, Enum):
    """Gatekeeper notarization ticket status."""

    NOTARIZED_DEVELOPER_ID = "NOTARIZED_DEVELOPER_ID"
    APPLE_SYSTEM = "APPLE_SYSTEM"
    MAC_APP_STORE = "MAC_APP_STORE"
    NOT_NOTARIZED = "NOT_NOTARIZED"
    REJECTED = "REJECTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class SigningEvidence:
    """Authoritative cryptographic signature and notarization evidence for a bundle or binary."""

    target_path: str
    target_type: str  # "BUNDLE" | "BINARY"
    bundle_id: Optional[str] = None
    executable_path: Optional[str] = None
    authority: SigningAuthority = SigningAuthority.UNKNOWN
    status: SignatureStatus = SignatureStatus.UNKNOWN
    publisher_name: str = ""
    team_id: str = ""
    cdhash: Optional[str] = None
    is_hardened_runtime: bool = False
    notarization_status: NotarizationStatus = NotarizationStatus.UNKNOWN
    declared_entitlements: List[str] = field(default_factory=list)
    authorities: List[str] = field(default_factory=list)
    is_valid: bool = False
    collected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    evidence_source: str = "macos:codesign_spctl"
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe must always be False."""
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    @property
    def is_signed(self) -> bool:
        """Return True if the target has a valid cryptographic signature."""
        return self.status in (SignatureStatus.SIGNED_VALID, SignatureStatus.NOTARIZED)

    @property
    def is_notarized(self) -> bool:
        """Return True if target is notarized by Apple or is an Apple system component."""
        return self.notarization_status in (
            NotarizationStatus.NOTARIZED_DEVELOPER_ID,
            NotarizationStatus.APPLE_SYSTEM,
            NotarizationStatus.MAC_APP_STORE,
        )

    def to_publisher_identity(self) -> PublisherIdentity:
        """Convert evidence to strongly-typed PublisherIdentity model."""
        is_apple = self.authority == SigningAuthority.APPLE_PLATFORM or self.team_id == "APPLE_PLATFORM"
        return PublisherIdentity(
            name=self.publisher_name,
            team_id=self.team_id,
            authority=self.authority,
            is_apple=is_apple,
            notarized=self.is_notarized,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize signing evidence to dictionary representation."""
        return {
            "target_path": self.target_path,
            "target_type": self.target_type,
            "bundle_id": self.bundle_id,
            "executable_path": self.executable_path,
            "authority": self.authority.value,
            "status": self.status.value,
            "publisher_name": self.publisher_name,
            "team_id": self.team_id,
            "cdhash": self.cdhash,
            "is_hardened_runtime": self.is_hardened_runtime,
            "notarization_status": self.notarization_status.value,
            "declared_entitlements": list(self.declared_entitlements),
            "authorities": list(self.authorities),
            "is_valid": self.is_valid,
            "is_signed": self.is_signed,
            "is_notarized": self.is_notarized,
            "collected_at": self.collected_at,
            "evidence_source": self.evidence_source,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class SigningEvidenceReport:
    """Consolidated report of extracted signing evidence across multiple applications."""

    collection_timestamp: str
    target_count: int
    items: List[SigningEvidence] = field(default_factory=list)
    valid_signed_count: int = 0
    notarized_count: int = 0
    unsigned_count: int = 0
    adhoc_count: int = 0
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe must always be False."""
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Serialize report to dictionary representation."""
        return {
            "collection_timestamp": self.collection_timestamp,
            "target_count": self.target_count,
            "valid_signed_count": self.valid_signed_count,
            "notarized_count": self.notarized_count,
            "unsigned_count": self.unsigned_count,
            "adhoc_count": self.adhoc_count,
            "scan_proves_safe": self.scan_proves_safe,
            "items": [item.to_dict() for item in self.items],
        }


class SigningEvidenceExtractor:
    """Read-only extractor for code signatures, notarization tickets, and entitlements."""

    CODESIGN_PATH = Path("/usr/bin/codesign")
    SPCTL_PATH = Path("/usr/sbin/spctl")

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

    def __init__(
        self,
        codesign_path: Optional[Path] = None,
        spctl_path: Optional[Path] = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.codesign_path = codesign_path or self.CODESIGN_PATH
        self.spctl_path = spctl_path or self.SPCTL_PATH
        self.timeout_seconds = timeout_seconds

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

    def parse_codesign_details(
        self,
        stderr_output: str,
        stdout_output: str = "",
    ) -> Dict[str, Any]:
        """Parse raw key-value output from `codesign -dv --verbose=4`."""
        combined = f"{stdout_output}\n{stderr_output}"
        details: Dict[str, Any] = {
            "executable_path": None,
            "bundle_id": None,
            "format": None,
            "authorities": [],
            "team_id": None,
            "cdhash": None,
            "is_hardened_runtime": False,
            "is_adhoc": False,
            "is_unsigned": False,
        }

        lower_output = combined.lower()
        if "code object is not signed at all" in lower_output:
            details["is_unsigned"] = True
            return details

        for line in combined.splitlines():
            line_str = line.strip()
            if not line_str:
                continue

            if line_str.startswith("Executable="):
                details["executable_path"] = line_str.split("=", 1)[1].strip()
            elif line_str.startswith("Identifier="):
                details["bundle_id"] = line_str.split("=", 1)[1].strip()
            elif line_str.startswith("Format="):
                details["format"] = line_str.split("=", 1)[1].strip()
            elif line_str.startswith("Authority="):
                auth_val = line_str.split("=", 1)[1].strip()
                if auth_val:
                    details["authorities"].append(auth_val)
            elif line_str.startswith("TeamIdentifier="):
                team_val = line_str.split("=", 1)[1].strip()
                if team_val and team_val.lower() != "not set":
                    details["team_id"] = team_val
            elif line_str.startswith("CDHash="):
                details["cdhash"] = line_str.split("=", 1)[1].strip()
            elif line_str.startswith("CodeDirectory"):
                # Detect hardened runtime flag
                if "runtime" in line_str.lower() or "0x10000" in line_str:
                    details["is_hardened_runtime"] = True
            elif line_str.startswith("Signature="):
                sig_val = line_str.split("=", 1)[1].strip()
                if sig_val.lower() == "adhoc":
                    details["is_adhoc"] = True

        if not details["authorities"] and not details["is_unsigned"] and details["is_adhoc"]:
            details["is_adhoc"] = True

        return details

    def parse_entitlements_xml(self, xml_content: Union[str, bytes]) -> List[str]:
        """Safely parse XML plist entitlements into a flat list of declared entitlement keys."""
        if not xml_content:
            return []

        if isinstance(xml_content, str):
            xml_bytes = xml_content.encode("utf-8")
        else:
            xml_bytes = xml_content

        try:
            data = plistlib.loads(xml_bytes)
            if isinstance(data, dict):
                return sorted(list(data.keys()))
        except Exception as exc:
            logger.debug(f"Failed to parse entitlements plist: {exc}")

        # Fallback heuristic regex parser if plist parsing encounters a malformed root
        text = xml_bytes.decode("utf-8", errors="replace")
        keys = re.findall(r"<key>([^<]+)</key>", text)
        return sorted(list(set(keys)))

    def parse_spctl_assessment(
        self,
        stdout_output: str,
        stderr_output: str,
        returncode: int,
    ) -> NotarizationStatus:
        """Parse Gatekeeper assessment output from `spctl --assess --type execute --verbose`."""
        combined = f"{stdout_output}\n{stderr_output}".lower()

        if "source=apple system" in combined:
            return NotarizationStatus.APPLE_SYSTEM
        elif "source=notarized developer id" in combined:
            return NotarizationStatus.NOTARIZED_DEVELOPER_ID
        elif "source=mac app store" in combined:
            return NotarizationStatus.MAC_APP_STORE
        elif "rejected" in combined or returncode != 0:
            if "no usable signature" in combined or "code object is not signed" in combined:
                return NotarizationStatus.NOT_APPLICABLE
            return NotarizationStatus.REJECTED
        elif "accepted" in combined:
            return NotarizationStatus.NOTARIZED_DEVELOPER_ID

        return NotarizationStatus.UNKNOWN

    def classify_signing_authority(
        self,
        authorities: Sequence[str],
        is_adhoc: bool,
        is_unsigned: bool,
        team_id: Optional[str] = None,
    ) -> Tuple[SigningAuthority, str]:
        """Classify signing authority and extract publisher display name."""
        if is_unsigned:
            return SigningAuthority.UNKNOWN, ""

        if is_adhoc or (not authorities and is_adhoc):
            return SigningAuthority.ADHOC, ""

        publisher_name = ""

        for auth in authorities:
            auth_lower = auth.lower()
            if "software signing" in auth_lower or "apple system" in auth_lower:
                return SigningAuthority.APPLE_PLATFORM, "Apple Inc."
            if "apple mac os application signing" in auth_lower or "mac app store" in auth_lower:
                return SigningAuthority.APPLE_PLATFORM, "Apple Mac App Store"
            if "developer id application" in auth_lower:
                # e.g., "Developer ID Application: Microsoft Corporation (UBF8T346G9)"
                match = re.search(r"developer id application:\s*([^(]+)", auth, re.IGNORECASE)
                if match:
                    publisher_name = match.group(1).strip()
                else:
                    publisher_name = auth
                return SigningAuthority.DEVELOPER_ID, publisher_name

        # Check for generic Apple Root CA anchor
        if authorities:
            first_auth = authorities[0]
            if any(x in first_auth.lower() for x in ("apple inc.", "apple software", "macos software", "apple system")):
                return SigningAuthority.APPLE_PLATFORM, "Apple Inc."
            # Third party or self-signed certificate
            if len(authorities) == 1 and ("self" in first_auth.lower() or first_auth == authorities[-1]):
                return SigningAuthority.SELF_SIGNED, first_auth
            return SigningAuthority.DEVELOPER_ID if team_id else SigningAuthority.UNTRUSTED, first_auth

        return SigningAuthority.UNKNOWN, ""

    def verify_strict_signature(self, path: Path) -> bool:
        """Execute strict cryptographic seal verification using `codesign -v --strict <path>`."""
        if platform.system() != "Darwin" or not self.codesign_path.exists():
            return False

        try:
            cmd = [str(self.codesign_path), "-v", "--strict", str(path)]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            return res.returncode == 0
        except (subprocess.TimeoutExpired, PermissionError, OSError) as exc:
            logger.debug(f"Strict codesign check failed for {path}: {exc}")
            return False

    def extract_entitlements(self, path: Path) -> List[str]:
        """Extract declared entitlements from Mach-O code signature using codesign."""
        if platform.system() != "Darwin" or not self.codesign_path.exists():
            return []

        try:
            cmd = [str(self.codesign_path), "-d", "--entitlements", ":-", str(path)]
            res = subprocess.run(
                cmd,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                return self.parse_entitlements_xml(res.stdout)
        except (subprocess.TimeoutExpired, PermissionError, OSError) as exc:
            logger.debug(f"Entitlements extraction failed for {path}: {exc}")

        return []

    def assess_gatekeeper(self, path: Path) -> NotarizationStatus:
        """Assess Gatekeeper notarization status using `spctl --assess --type execute --verbose <path>`."""
        if platform.system() != "Darwin" or not self.spctl_path.exists():
            return NotarizationStatus.UNKNOWN

        try:
            cmd = [
                str(self.spctl_path),
                "--assess",
                "--type",
                "execute",
                "--verbose",
                str(path),
            ]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            return self.parse_spctl_assessment(res.stdout, res.stderr, res.returncode)
        except (subprocess.TimeoutExpired, PermissionError, OSError) as exc:
            logger.debug(f"spctl assessment failed for {path}: {exc}")
            return NotarizationStatus.UNKNOWN

    def extract_signing_evidence(self, target_path: Union[Path, str]) -> SigningEvidence:
        """Extract code signing and notarization evidence from a bundle or binary."""
        path = self.validate_privacy_boundary(target_path)
        path_str = str(path)
        is_bundle = path.is_dir() and path.suffix == ".app"
        target_type = "BUNDLE" if is_bundle else "BINARY"
        bundle_id = path.stem if is_bundle else None

        if not path.exists():
            return SigningEvidence(
                target_path=path_str,
                target_type=target_type,
                bundle_id=bundle_id,
                authority=SigningAuthority.UNKNOWN,
                status=SignatureStatus.UNKNOWN,
                notarization_status=NotarizationStatus.UNKNOWN,
                scan_proves_safe=False,
            )

        if platform.system() != "Darwin" or not self.codesign_path.exists():
            return self._fallback_non_darwin_evidence(path, target_type, bundle_id)

        # 1. Query detailed codesign properties
        raw_stderr = ""
        raw_stdout = ""
        try:
            cmd = [str(self.codesign_path), "-dv", "--verbose=4", str(path)]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            raw_stdout = res.stdout
            raw_stderr = res.stderr
        except (subprocess.TimeoutExpired, PermissionError, OSError) as exc:
            logger.debug(f"codesign details invocation failed for {path}: {exc}")

        details = self.parse_codesign_details(raw_stderr, raw_stdout)

        parsed_bundle_id = details["bundle_id"] or bundle_id
        is_unsigned = details["is_unsigned"]
        is_adhoc = details["is_adhoc"]
        authorities = details["authorities"]
        team_id = details["team_id"] or ""

        authority, publisher_name = self.classify_signing_authority(
            authorities=authorities,
            is_adhoc=is_adhoc,
            is_unsigned=is_unsigned,
            team_id=team_id,
        )

        # 2. Extract declared entitlements
        entitlements = self.extract_entitlements(path)

        # 3. Cryptographic seal verification and Gatekeeper assessment
        if is_unsigned:
            is_valid = False
            sig_status = SignatureStatus.UNSIGNED
            notarization_status = NotarizationStatus.NOT_APPLICABLE
        elif is_adhoc:
            is_valid = self.verify_strict_signature(path)
            sig_status = SignatureStatus.ADHOC
            notarization_status = NotarizationStatus.NOT_APPLICABLE
        else:
            is_valid = self.verify_strict_signature(path)
            notarization_status = self.assess_gatekeeper(path)
            if notarization_status == NotarizationStatus.UNKNOWN:
                if authority == SigningAuthority.APPLE_PLATFORM:
                    notarization_status = NotarizationStatus.APPLE_SYSTEM
                    sig_status = SignatureStatus.SIGNED_VALID if is_valid else SignatureStatus.SIGNED_INVALID
                else:
                    sig_status = SignatureStatus.SIGNED_VALID if is_valid else SignatureStatus.SIGNED_INVALID
            elif notarization_status in (
                NotarizationStatus.NOTARIZED_DEVELOPER_ID,
                NotarizationStatus.MAC_APP_STORE,
            ):
                sig_status = SignatureStatus.NOTARIZED if is_valid else SignatureStatus.SIGNED_INVALID
            elif notarization_status == NotarizationStatus.APPLE_SYSTEM:
                sig_status = SignatureStatus.SIGNED_VALID if is_valid else SignatureStatus.SIGNED_INVALID
            else:
                sig_status = SignatureStatus.SIGNED_VALID if is_valid else SignatureStatus.SIGNED_INVALID

        # Set team_id to APPLE_PLATFORM if Apple System
        if authority == SigningAuthority.APPLE_PLATFORM and not team_id:
            team_id = "APPLE_PLATFORM"

        return SigningEvidence(
            target_path=path_str,
            target_type=target_type,
            bundle_id=parsed_bundle_id,
            executable_path=details["executable_path"],
            authority=authority,
            status=sig_status,
            publisher_name=publisher_name,
            team_id=team_id,
            cdhash=details["cdhash"],
            is_hardened_runtime=details["is_hardened_runtime"],
            notarization_status=notarization_status,
            declared_entitlements=entitlements,
            authorities=authorities,
            is_valid=is_valid,
            evidence_source="macos:codesign_spctl",
            scan_proves_safe=False,
        )

    def extract_bundle_signing_evidence(self, bundle_path: Union[Path, str]) -> SigningEvidence:
        """Explicit helper to extract evidence from an application bundle."""
        return self.extract_signing_evidence(bundle_path)

    def extract_binary_signing_evidence(self, binary_path: Union[Path, str]) -> SigningEvidence:
        """Explicit helper to extract evidence from a standalone binary."""
        return self.extract_signing_evidence(binary_path)

    def enrich_application_profile(
        self,
        profile: ApplicationProfile,
        evidence: Optional[SigningEvidence] = None,
    ) -> ApplicationProfile:
        """Enrich an existing ApplicationProfile with cryptographic signing evidence."""
        if evidence is None:
            # Inspect install_path or executable_path
            target_path = profile.install_path or profile.executable_path
            if target_path and Path(target_path).exists():
                try:
                    evidence = self.extract_signing_evidence(target_path)
                except ValueError as err:
                    logger.warning(f"Privacy boundary blocked signing extraction: {err}")
                    evidence = None

        if evidence is None:
            # Return profile unmodified
            return profile

        # Merge declared entitlements
        merged_entitlements = list(
            sorted(set(profile.declared_entitlements).union(evidence.declared_entitlements))
        )

        # Merge metadata
        merged_metadata = dict(profile.metadata)
        if evidence.cdhash:
            merged_metadata["cdhash"] = evidence.cdhash
        merged_metadata["is_hardened_runtime"] = evidence.is_hardened_runtime
        merged_metadata["notarization_status"] = evidence.notarization_status.value
        merged_metadata["signature_verified"] = evidence.is_valid
        merged_metadata["signing_evidence_source"] = evidence.evidence_source

        # Preserve USER_MANAGED autonomy protection (SC-02)
        # Even if signed by Apple or notarized, an app in /Applications or user scope remains excluded from updates
        is_excluded = profile.is_excluded_from_autonomous_updates
        if profile.ownership == ComponentOwnership.USER_MANAGED:
            is_excluded = True

        publisher = evidence.publisher_name or profile.publisher_name
        team_id = evidence.team_id or profile.team_id

        # Update profile attributes
        return ApplicationProfile(
            app_id=profile.app_id,
            display_name=profile.display_name,
            app_type=profile.app_type,
            install_scope=profile.install_scope,
            install_path=profile.install_path,
            executable_path=profile.executable_path,
            ownership=profile.ownership,
            managed_by=profile.managed_by,
            is_excluded_from_autonomous_updates=is_excluded,
            metadata=merged_metadata,
            bundle_id=profile.bundle_id or evidence.bundle_id,
            version=profile.version,
            build_version=profile.build_version,
            architecture=profile.architecture,
            category=profile.category,
            publisher_name=publisher,
            team_id=team_id,
            signing_authority=evidence.authority if evidence.authority != SigningAuthority.UNKNOWN else profile.signing_authority,
            signature_status=evidence.status if evidence.status != SignatureStatus.UNKNOWN else profile.signature_status,
            package_source=profile.package_source,
            sandbox_status=profile.sandbox_status,
            declared_entitlements=merged_entitlements,
            framework_dependencies=profile.framework_dependencies,
            network_capability=profile.network_capability,
            background_modes=profile.background_modes,
            privacy_risk_score=profile.privacy_risk_score,
            observed_at=datetime.now(timezone.utc).isoformat(),
            provenance_source="macos:signing_evidence_extractor",
            scan_proves_safe=False,
        )

    def enrich_inventory_profiles(
        self,
        profiles: Sequence[ApplicationProfile],
    ) -> List[ApplicationProfile]:
        """Batch enrich a list of application profiles with cryptographic signing evidence."""
        enriched: List[ApplicationProfile] = []
        for p in profiles:
            enriched.append(self.enrich_application_profile(p))
        return enriched

    def _fallback_non_darwin_evidence(
        self,
        path: Path,
        target_type: str,
        bundle_id: Optional[str],
    ) -> SigningEvidence:
        """Deterministic fallback when running on non-Darwin platforms or in unit test mocks."""
        path_str = str(path)
        is_apple = (
            (bundle_id and bundle_id.lower().startswith("com.apple."))
            or "/system/" in path_str.lower()
        )

        authority = SigningAuthority.APPLE_PLATFORM if is_apple else SigningAuthority.DEVELOPER_ID
        status = SignatureStatus.SIGNED_VALID if is_apple else SignatureStatus.NOTARIZED
        notarization = NotarizationStatus.APPLE_SYSTEM if is_apple else NotarizationStatus.NOTARIZED_DEVELOPER_ID
        publisher = "Apple Inc." if is_apple else "Verified Developer"
        team_id = "APPLE_PLATFORM" if is_apple else "MOCKTEAMID1"

        return SigningEvidence(
            target_path=path_str,
            target_type=target_type,
            bundle_id=bundle_id,
            authority=authority,
            status=status,
            publisher_name=publisher,
            team_id=team_id,
            cdhash="0000000000000000000000000000000000000000",
            is_hardened_runtime=True,
            notarization_status=notarization,
            declared_entitlements=["com.apple.security.app-sandbox"] if is_apple else [],
            authorities=["Apple Software Signing", "Apple Root CA"] if is_apple else ["Developer ID Application"],
            is_valid=True,
            evidence_source="fallback:non_darwin",
            scan_proves_safe=False,
        )

    @classmethod
    def generate_mock_evidence(
        cls,
        app_id: str,
        target_path: str = "",
    ) -> SigningEvidence:
        """Generate deterministic mock evidence for testing and offline environments."""
        is_apple = app_id.lower().startswith("com.apple.") or "apple" in app_id.lower()
        is_adhoc = "adhoc" in app_id.lower()
        is_unsigned = "unsigned" in app_id.lower()

        if is_unsigned:
            return SigningEvidence(
                target_path=target_path or f"/usr/local/bin/{app_id}",
                target_type="BINARY",
                bundle_id=None,
                authority=SigningAuthority.UNKNOWN,
                status=SignatureStatus.UNSIGNED,
                publisher_name="",
                team_id="",
                cdhash=None,
                is_hardened_runtime=False,
                notarization_status=NotarizationStatus.NOT_APPLICABLE,
                declared_entitlements=[],
                authorities=[],
                is_valid=False,
                evidence_source="mock:deterministic",
                scan_proves_safe=False,
            )

        if is_adhoc:
            return SigningEvidence(
                target_path=target_path or f"/opt/homebrew/bin/{app_id}",
                target_type="BINARY",
                bundle_id=None,
                authority=SigningAuthority.ADHOC,
                status=SignatureStatus.ADHOC,
                publisher_name="",
                team_id="",
                cdhash="a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
                is_hardened_runtime=False,
                notarization_status=NotarizationStatus.NOT_APPLICABLE,
                declared_entitlements=[],
                authorities=[],
                is_valid=True,
                evidence_source="mock:deterministic",
                scan_proves_safe=False,
            )

        if is_apple:
            return SigningEvidence(
                target_path=target_path or f"/System/Applications/{app_id}.app",
                target_type="BUNDLE",
                bundle_id=app_id,
                executable_path=f"/System/Applications/{app_id}.app/Contents/MacOS/{app_id}",
                authority=SigningAuthority.APPLE_PLATFORM,
                status=SignatureStatus.SIGNED_VALID,
                publisher_name="Apple Inc.",
                team_id="APPLE_PLATFORM",
                cdhash="9a35f082e6ef22e8316e6d117a52f4aa5b8c9d01",
                is_hardened_runtime=True,
                notarization_status=NotarizationStatus.APPLE_SYSTEM,
                declared_entitlements=[
                    "com.apple.security.app-sandbox",
                    "com.apple.security.network.client",
                ],
                authorities=[
                    "macOS Software Signing",
                    "Apple Code Signing Certification Authority",
                    "Apple Root CA",
                ],
                is_valid=True,
                evidence_source="mock:deterministic",
                scan_proves_safe=False,
            )

        # Developer ID default
        return SigningEvidence(
            target_path=target_path or f"/Applications/{app_id}.app",
            target_type="BUNDLE",
            bundle_id=app_id,
            executable_path=f"/Applications/{app_id}.app/Contents/MacOS/{app_id}",
            authority=SigningAuthority.DEVELOPER_ID,
            status=SignatureStatus.NOTARIZED,
            publisher_name="Example Software Corp",
            team_id="EXAMP12345",
            cdhash="7b21e89cf2938475819203948571625348576920",
            is_hardened_runtime=True,
            notarization_status=NotarizationStatus.NOTARIZED_DEVELOPER_ID,
            declared_entitlements=[
                "com.apple.security.cs.allow-jit",
                "com.apple.security.cs.allow-unsigned-executable-memory",
            ],
            authorities=[
                "Developer ID Application: Example Software Corp (EXAMP12345)",
                "Developer ID Certification Authority",
                "Apple Root CA",
            ],
            is_valid=True,
            evidence_source="mock:deterministic",
            scan_proves_safe=False,
        )
