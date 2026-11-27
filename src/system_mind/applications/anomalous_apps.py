"""Anomalous Application Bundle Inspector for renamed, unsigned, and partially installed apps (Day 108).

Provides non-disruptive, read-only structural inspection of incomplete `.app` / `.appdownload`
/ `.partial` staging bundles, unsigned or tampered binaries, and renamed application paths/IDs
without executing unknown code (`NG-04`) or violating personal-folder boundaries (`SC-04`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import plistlib
from typing import Any, Dict, Iterable, List, Optional, Sequence
import uuid

from system_mind.applications.gui_inventory import GuiAppInventoryCollector
from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.signing_evidence import SigningEvidenceExtractor
from system_mind.applications.usage_privacy import validate_usage_path_boundary
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.anomalous_apps")

STAGING_SUFFIXES = (".appdownload", ".download", ".partial", ".tmpapp")


class ApplicationAnomalyCategory(str, Enum):
    """Structured diagnostic classification for non-standard application bundles."""

    RENAMED_BUNDLE = "RENAMED_BUNDLE"
    RENAMED_EXECUTABLE = "RENAMED_EXECUTABLE"
    UNSIGNED_BUNDLE = "UNSIGNED_BUNDLE"
    ADHOC_SIGNED = "ADHOC_SIGNED"
    BROKEN_SIGNATURE = "BROKEN_SIGNATURE"
    PARTIAL_MISSING_PLIST = "PARTIAL_MISSING_PLIST"
    PARTIAL_CORRUPT_PLIST = "PARTIAL_CORRUPT_PLIST"
    PARTIAL_MISSING_EXECUTABLE = "PARTIAL_MISSING_EXECUTABLE"
    PARTIAL_TRUNCATED_BINARY = "PARTIAL_TRUNCATED_BINARY"
    PARTIAL_STAGING_BUNDLE = "PARTIAL_STAGING_BUNDLE"
    SPOOFED_SYSTEM_BUNDLE_ID = "SPOOFED_SYSTEM_BUNDLE_ID"
    MISSING_DECLARED_BUNDLE_ID = "MISSING_DECLARED_BUNDLE_ID"
    UNREADABLE_BUNDLE = "UNREADABLE_BUNDLE"


class AnomalySeverity(str, Enum):
    """Operational diagnostic severity tier (non-blocking triage)."""

    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


@dataclass(frozen=True)
class AnomalousApplicationFinding:
    """Immutable finding describing a renamed, unsigned, or partially installed app bundle."""

    finding_id: str
    category: ApplicationAnomalyCategory
    severity: AnomalySeverity
    bundle_path: str
    app_id: Optional[str]
    display_name: str
    expected_name: str
    observed_name: str
    ownership: ComponentOwnership
    signature_status: SignatureStatus
    install_completeness: str
    is_user_managed_protected: bool
    is_excluded_from_autonomous_updates: bool
    explanation: str
    detected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    is_autonomous_blocking_allowed: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.is_autonomous_blocking_allowed is not False:
            raise ValueError("Non-Disruptive Invariant Violation (INV-DEV-01): blocking must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "category": self.category.value,
            "severity": self.severity.value,
            "bundle_path": self.bundle_path,
            "app_id": self.app_id,
            "display_name": self.display_name,
            "expected_name": self.expected_name,
            "observed_name": self.observed_name,
            "ownership": self.ownership.value,
            "signature_status": self.signature_status.value,
            "install_completeness": self.install_completeness,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_excluded_from_autonomous_updates": self.is_excluded_from_autonomous_updates,
            "is_autonomous_blocking_allowed": False,
            "explanation": self.explanation,
            "detected_at": self.detected_at,
            "scan_proves_safe": False,
        }


@dataclass(frozen=True)
class AnomalousApplicationReport:
    """Consolidated read-only inspection report for anomalous application bundles."""

    collection_timestamp: str
    roots_scanned: Tuple[str, ...]
    scanned_bundles_count: int
    renamed_count: int
    unsigned_count: int
    partial_count: int
    findings: Tuple[AnomalousApplicationFinding, ...]
    profiles: Tuple[ApplicationProfile, ...]
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection_timestamp": self.collection_timestamp,
            "roots_scanned": list(self.roots_scanned),
            "scanned_bundles_count": self.scanned_bundles_count,
            "renamed_count": self.renamed_count,
            "unsigned_count": self.unsigned_count,
            "partial_count": self.partial_count,
            "total_findings": len(self.findings),
            "findings": [f.to_dict() for f in self.findings],
            "profiles": [p.to_dict() for p in self.profiles],
            "scan_proves_safe": False,
        }


class ApplicationAnomalyInspector:
    """Static, read-only inspector for renamed, unsigned, and partially installed applications."""

    @classmethod
    def inspect_bundle(
        cls,
        bundle_path: Path,
        *,
        baseline_profiles: Optional[Sequence[ApplicationProfile]] = None,
        signing_extractor: Optional[SigningEvidenceExtractor] = None,
    ) -> Tuple[Optional[ApplicationProfile], List[AnomalousApplicationFinding]]:
        """Inspect a single bundle directory for rename drift, missing signatures, and partial install."""
        validate_usage_path_boundary(str(bundle_path))
        findings: List[AnomalousApplicationFinding] = []
        baseline_by_id = {p.app_id: p for p in (baseline_profiles or []) if p.app_id}
        suffix_lower = bundle_path.suffix.lower()

        def _make_finding(
            cat: ApplicationAnomalyCategory,
            sev: AnomalySeverity,
            *,
            app_id: Optional[str],
            display_name: str,
            expected_name: str,
            observed_name: str,
            ownership: ComponentOwnership,
            sig_status: SignatureStatus,
            completeness: str,
            explanation: str,
        ) -> AnomalousApplicationFinding:
            is_prot = ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
            return AnomalousApplicationFinding(
                finding_id=f"anom_{uuid.uuid4().hex[:14]}",
                category=cat,
                severity=sev,
                bundle_path=str(bundle_path),
                app_id=app_id,
                display_name=display_name,
                expected_name=expected_name,
                observed_name=observed_name,
                ownership=ownership,
                signature_status=sig_status,
                install_completeness=completeness,
                is_user_managed_protected=is_prot,
                is_excluded_from_autonomous_updates=True if ownership == ComponentOwnership.USER_MANAGED else False,
                explanation=explanation,
                scan_proves_safe=False,
            )

        # 1. Interrupted installer staging directory (.appdownload / .partial / .download)
        if bundle_path.is_dir() and suffix_lower in STAGING_SUFFIXES:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.PARTIAL_STAGING_BUNDLE,
                    AnomalySeverity.LOW,
                    app_id=None,
                    display_name=bundle_path.stem,
                    expected_name=".app bundle",
                    observed_name=bundle_path.name,
                    ownership=ComponentOwnership.USER_MANAGED,
                    sig_status=SignatureStatus.UNKNOWN,
                    completeness="PARTIAL_STAGING_BUNDLE",
                    explanation=f"Staging bundle '{bundle_path.name}' indicates an incomplete download or installation.",
                )
            )
            return None, findings

        if not bundle_path.is_dir() or suffix_lower != ".app":
            return None, findings

        plist_path = bundle_path / "Contents" / "Info.plist"
        try:
            plist_exists = plist_path.is_file()
        except PermissionError:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.UNREADABLE_BUNDLE,
                    AnomalySeverity.MEDIUM,
                    app_id=None,
                    display_name=bundle_path.stem,
                    expected_name="readable Info.plist",
                    observed_name="PermissionError",
                    ownership=ComponentOwnership.USER_MANAGED,
                    sig_status=SignatureStatus.UNKNOWN,
                    completeness="UNREADABLE",
                    explanation="Bundle Info.plist cannot be inspected due to OS permissions; no privilege bypass attempted.",
                )
            )
            return None, findings

        if not plist_exists:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.PARTIAL_MISSING_PLIST,
                    AnomalySeverity.MEDIUM,
                    app_id=None,
                    display_name=bundle_path.stem,
                    expected_name="Contents/Info.plist",
                    observed_name="missing",
                    ownership=ComponentOwnership.USER_MANAGED,
                    sig_status=SignatureStatus.UNSIGNED,
                    completeness="PARTIAL_MISSING_PLIST",
                    explanation=f"Application directory '{bundle_path.name}' is missing Contents/Info.plist (partial/stub bundle).",
                )
            )
            return None, findings

        # Inspect raw plist before delegating to scan_single_bundle to distinguish corrupt plists accurately
        try:
            with open(plist_path, "rb") as fp:
                plist_raw = plistlib.load(fp)
            if not isinstance(plist_raw, dict):
                raise ValueError("Info.plist root is not a dictionary")
        except Exception:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.PARTIAL_CORRUPT_PLIST,
                    AnomalySeverity.HIGH,
                    app_id=None,
                    display_name=bundle_path.stem,
                    expected_name="valid XML/binary Info.plist",
                    observed_name="corrupt",
                    ownership=ComponentOwnership.USER_MANAGED,
                    sig_status=SignatureStatus.UNKNOWN,
                    completeness="PARTIAL_CORRUPT_PLIST",
                    explanation=f"Bundle '{bundle_path.name}' contains unreadable or corrupt Info.plist bytes.",
                )
            )
            return None, findings

        profile = GuiAppInventoryCollector.scan_single_bundle(bundle_path)
        if profile is None:
            return None, findings

        if signing_extractor is not None:
            try:
                profile = signing_extractor.enrich_application_profile(profile)
            except Exception as exc:
                logger.debug(f"Signing enrichment skipped for {bundle_path}: {exc}")

        completeness = str(profile.metadata.get("install_completeness", "COMPLETE"))

        # Check missing CFBundleIdentifier fallback
        if not plist_raw.get("CFBundleIdentifier"):
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.MISSING_DECLARED_BUNDLE_ID,
                    AnomalySeverity.LOW,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name="CFBundleIdentifier",
                    observed_name=profile.app_id,
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Info.plist omitted CFBundleIdentifier; assigned fail-safe synthetic ID '{profile.app_id}'.",
                )
            )

        # Check spoofed com.apple.* identifier outside /System/
        if profile.metadata.get("spoofed_system_bundle_id"):
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.SPOOFED_SYSTEM_BUNDLE_ID,
                    AnomalySeverity.HIGH,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name="/System/...",
                    observed_name=profile.install_path,
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=(
                        f"Bundle '{bundle_path.name}' declares Apple ID '{profile.app_id}' outside /System/; "
                        f"classified fail-safe as {profile.ownership.value} (SC-02 protected)."
                    ),
                )
            )

        # Check folder rename vs Info.plist declared name OR baseline install_path relocation
        declared_name = str(profile.metadata.get("declared_plist_name", ""))
        if profile.metadata.get("is_renamed_bundle"):
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.RENAMED_BUNDLE,
                    AnomalySeverity.MEDIUM,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name=declared_name,
                    observed_name=bundle_path.stem,
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=(
                        f"Bundle folder '{bundle_path.name}' differs from Info.plist name '{declared_name}' "
                        f"(canonical bundle_id='{profile.bundle_id}')."
                    ),
                )
            )
        elif profile.app_id in baseline_by_id:
            prev = baseline_by_id[profile.app_id]
            if prev.install_path != profile.install_path:
                findings.append(
                    _make_finding(
                        ApplicationAnomalyCategory.RENAMED_BUNDLE,
                        AnomalySeverity.MEDIUM,
                        app_id=profile.app_id,
                        display_name=profile.display_name,
                        expected_name=prev.install_path,
                        observed_name=profile.install_path,
                        ownership=profile.ownership,
                        sig_status=profile.signature_status,
                        completeness=completeness,
                        explanation=(
                            f"Known bundle '{profile.app_id}' moved or renamed from '{prev.install_path}' "
                            f"to '{profile.install_path}'."
                        ),
                    )
                )

        # Check partial executable states
        if completeness in ("PARTIAL_MISSING_EXECUTABLE", "PARTIAL_MISSING_EXECUTABLE_KEY"):
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.PARTIAL_MISSING_EXECUTABLE,
                    AnomalySeverity.HIGH,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name=str(plist_raw.get("CFBundleExecutable", "CFBundleExecutable")),
                    observed_name="missing",
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Bundle '{bundle_path.name}' has valid Info.plist but main executable is missing on disk.",
                )
            )
        elif completeness == "PARTIAL_TRUNCATED_BINARY":
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.PARTIAL_TRUNCATED_BINARY,
                    AnomalySeverity.HIGH,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name=">=4-byte Mach-O header",
                    observed_name="<4 bytes",
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Bundle '{bundle_path.name}' executable is truncated or empty.",
                )
            )

        # Check signature states
        if profile.signature_status == SignatureStatus.UNSIGNED:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.UNSIGNED_BUNDLE,
                    AnomalySeverity.MEDIUM,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name="Valid cryptographic signature",
                    observed_name="UNSIGNED",
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Application '{bundle_path.name}' has no code signature directory or signing authority.",
                )
            )
        elif profile.signature_status == SignatureStatus.ADHOC:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.ADHOC_SIGNED,
                    AnomalySeverity.LOW,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name="DEVELOPER_ID / APPLE_PLATFORM",
                    observed_name="ADHOC",
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Application '{bundle_path.name}' is ad-hoc signed without developer identity.",
                )
            )
        elif profile.signature_status == SignatureStatus.SIGNED_INVALID:
            findings.append(
                _make_finding(
                    ApplicationAnomalyCategory.BROKEN_SIGNATURE,
                    AnomalySeverity.HIGH,
                    app_id=profile.app_id,
                    display_name=profile.display_name,
                    expected_name="Intact seal",
                    observed_name="SIGNED_INVALID",
                    ownership=profile.ownership,
                    sig_status=profile.signature_status,
                    completeness=completeness,
                    explanation=f"Application '{bundle_path.name}' signature verification failed (tampered or partially modified).",
                )
            )

        return profile, findings

    @classmethod
    def inspect_roots(
        cls,
        roots: Optional[Iterable[Path]] = None,
        *,
        baseline_profiles: Optional[Sequence[ApplicationProfile]] = None,
        signing_extractor: Optional[SigningEvidenceExtractor] = None,
        mock: bool = False,
    ) -> AnomalousApplicationReport:
        """Scan root directories safely for renamed, unsigned, and partially installed applications."""
        now_iso = datetime.now(timezone.utc).isoformat()
        if mock:
            return cls.generate_mock_report()

        scan_roots = list(roots or GuiAppInventoryCollector.DEFAULT_SEARCH_ROOTS)
        for root in scan_roots:
            validate_usage_path_boundary(str(root))

        findings: List[AnomalousApplicationFinding] = []
        profiles: List[ApplicationProfile] = []
        scanned = 0

        for root in scan_roots:
            if not root.is_dir():
                continue
            try:
                entries = sorted(root.iterdir(), key=lambda p: p.name)
            except PermissionError:
                findings.append(
                    AnomalousApplicationFinding(
                        finding_id=f"anom_{uuid.uuid4().hex[:14]}",
                        category=ApplicationAnomalyCategory.UNREADABLE_BUNDLE,
                        severity=AnomalySeverity.LOW,
                        bundle_path=str(root),
                        app_id=None,
                        display_name=root.name,
                        expected_name="readable directory",
                        observed_name="PermissionError",
                        ownership=ComponentOwnership.USER_MANAGED,
                        signature_status=SignatureStatus.UNKNOWN,
                        install_completeness="UNREADABLE",
                        is_user_managed_protected=True,
                        is_excluded_from_autonomous_updates=True,
                        explanation=f"Scan root '{root}' denied read permission; degraded cleanly.",
                        scan_proves_safe=False,
                    )
                )
                continue

            for item in entries:
                if not item.is_dir():
                    continue
                if item.suffix.lower() not in (".app",) + STAGING_SUFFIXES:
                    continue
                scanned += 1
                prof, item_findings = cls.inspect_bundle(
                    item,
                    baseline_profiles=baseline_profiles,
                    signing_extractor=signing_extractor,
                )
                if prof is not None:
                    profiles.append(prof)
                findings.extend(item_findings)

        return cls._build_report(now_iso, [str(r) for r in scan_roots], scanned, findings, profiles)

    @classmethod
    def _build_report(
        cls,
        ts: str,
        roots: List[str],
        scanned_count: int,
        findings: List[AnomalousApplicationFinding],
        profiles: List[ApplicationProfile],
    ) -> AnomalousApplicationReport:
        renamed_cats = {
            ApplicationAnomalyCategory.RENAMED_BUNDLE,
            ApplicationAnomalyCategory.RENAMED_EXECUTABLE,
            ApplicationAnomalyCategory.SPOOFED_SYSTEM_BUNDLE_ID,
        }
        unsigned_cats = {
            ApplicationAnomalyCategory.UNSIGNED_BUNDLE,
            ApplicationAnomalyCategory.ADHOC_SIGNED,
            ApplicationAnomalyCategory.BROKEN_SIGNATURE,
        }
        partial_cats = {
            ApplicationAnomalyCategory.PARTIAL_MISSING_PLIST,
            ApplicationAnomalyCategory.PARTIAL_CORRUPT_PLIST,
            ApplicationAnomalyCategory.PARTIAL_MISSING_EXECUTABLE,
            ApplicationAnomalyCategory.PARTIAL_TRUNCATED_BINARY,
            ApplicationAnomalyCategory.PARTIAL_STAGING_BUNDLE,
        }
        return AnomalousApplicationReport(
            collection_timestamp=ts,
            roots_scanned=tuple(roots),
            scanned_bundles_count=scanned_count,
            renamed_count=sum(1 for f in findings if f.category in renamed_cats),
            unsigned_count=sum(1 for f in findings if f.category in unsigned_cats),
            partial_count=sum(1 for f in findings if f.category in partial_cats),
            findings=tuple(findings),
            profiles=tuple(profiles),
            scan_proves_safe=False,
        )

    @classmethod
    def generate_mock_report(cls) -> AnomalousApplicationReport:
        """Deterministic synthetic report demonstrating renamed, unsigned, and partial cases."""
        now_iso = datetime.now(timezone.utc).isoformat()
        findings = [
            AnomalousApplicationFinding(
                finding_id="anom_mock_renamed_01",
                category=ApplicationAnomalyCategory.RENAMED_BUNDLE,
                severity=AnomalySeverity.MEDIUM,
                bundle_path="/Applications/MyCustomCode.app",
                app_id="com.microsoft.VSCode",
                display_name="Visual Studio Code",
                expected_name="Visual Studio Code",
                observed_name="MyCustomCode",
                ownership=ComponentOwnership.USER_MANAGED,
                signature_status=SignatureStatus.NOTARIZED,
                install_completeness="COMPLETE",
                is_user_managed_protected=True,
                is_excluded_from_autonomous_updates=True,
                explanation="Bundle renamed on disk while retaining CFBundleIdentifier 'com.microsoft.VSCode'.",
                detected_at=now_iso,
                scan_proves_safe=False,
            ),
            AnomalousApplicationFinding(
                finding_id="anom_mock_unsigned_02",
                category=ApplicationAnomalyCategory.UNSIGNED_BUNDLE,
                severity=AnomalySeverity.MEDIUM,
                bundle_path="/Applications/LocalDevUtility.app",
                app_id="local.dev.utility",
                display_name="Local Dev Utility",
                expected_name="Valid cryptographic signature",
                observed_name="UNSIGNED",
                ownership=ComponentOwnership.USER_MANAGED,
                signature_status=SignatureStatus.UNSIGNED,
                install_completeness="COMPLETE",
                is_user_managed_protected=True,
                is_excluded_from_autonomous_updates=True,
                explanation="Bundle lacks Contents/_CodeSignature; marked UNSIGNED without speculative trust.",
                detected_at=now_iso,
                scan_proves_safe=False,
            ),
            AnomalousApplicationFinding(
                finding_id="anom_mock_partial_03",
                category=ApplicationAnomalyCategory.PARTIAL_MISSING_EXECUTABLE,
                severity=AnomalySeverity.HIGH,
                bundle_path="/Applications/InterruptedInstaller.app",
                app_id="org.example.interrupted",
                display_name="Interrupted Installer App",
                expected_name="InterruptedBinary",
                observed_name="missing",
                ownership=ComponentOwnership.USER_MANAGED,
                signature_status=SignatureStatus.UNSIGNED,
                install_completeness="PARTIAL_MISSING_EXECUTABLE",
                is_user_managed_protected=True,
                is_excluded_from_autonomous_updates=True,
                explanation="Info.plist declares CFBundleExecutable='InterruptedBinary' which is absent on disk.",
                detected_at=now_iso,
                scan_proves_safe=False,
            ),
        ]
        return cls._build_report(now_iso, ["/Applications"], 3, findings, [])
