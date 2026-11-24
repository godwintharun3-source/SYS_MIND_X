"""Application Purpose Classification and Evidence Labeling Engine.

Implements multi-signal deterministic classification of application functional roles
backed by auditable evidence labels extracted from bundle metadata, code signatures,
linked frameworks, entitlements, process roles, and filesystem locations.

Enforces:
- INV-PURPOSE-01: Deterministic Multi-Signal Classification (no LLM hallucination).
- INV-PURPOSE-02: Granular Evidence Label Attribution.
- INV-PURPOSE-03 / SC-02: Component Ownership Sovereignty Protection.
- INV-PURPOSE-04 / SC-03: Universal 'scan_proves_safe = False' invariant.
- INV-PURPOSE-05 / SC-04: Non-surveillance privacy boundary enforcement.
- INV-PURPOSE-06 / SC-01: Zero ambient shell authority (pure Python / parameterized SQL).
- INV-PURPOSE-07: Multi-category resolution (primary + secondary purposes).
- INV-PURPOSE-08: Relational integrity with cascade support.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
)


class PurposeCategory(str, Enum):
    """Functional role and purpose taxonomy for applications."""

    DEVELOPER_TOOL = "DEVELOPER_TOOL"
    WEB_BROWSER = "WEB_BROWSER"
    COMMUNICATION = "COMMUNICATION"
    PRODUCTIVITY = "PRODUCTIVITY"
    CREATIVE_MEDIA = "CREATIVE_MEDIA"
    SYSTEM_UTILITY = "SYSTEM_UTILITY"
    SECURITY_ADMINISTRATION = "SECURITY_ADMINISTRATION"
    DATABASE_BACKEND = "DATABASE_BACKEND"
    GAMING_ENTERTAINMENT = "GAMING_ENTERTAINMENT"
    BACKGROUND_SERVICE = "BACKGROUND_SERVICE"
    UNKNOWN_UNCLASSIFIED = "UNKNOWN_UNCLASSIFIED"


class EvidenceSource(str, Enum):
    """Source provenance of classification evidence signals."""

    BUNDLE_METADATA = "BUNDLE_METADATA"
    CODE_SIGNING = "CODE_SIGNING"
    BUNDLE_IDENTIFIER = "BUNDLE_IDENTIFIER"
    FILE_SYSTEM_LOCATION = "FILE_SYSTEM_LOCATION"
    DECLARED_ENTITLEMENT = "DECLARED_ENTITLEMENT"
    DEPENDENCY_LINKAGE = "DEPENDENCY_LINKAGE"
    PROCESS_HIERARCHY = "PROCESS_HIERARCHY"
    PACKAGE_ECOSYSTEM = "PACKAGE_ECOSYSTEM"
    USER_SPECIFIED = "USER_SPECIFIED"


class ClassificationMethod(str, Enum):
    """Methodology applied to derive the purpose classification."""

    DETERMINISTIC_MULTI_SIGNAL = "DETERMINISTIC_MULTI_SIGNAL"
    DECLARED_METADATA_DIRECT = "DECLARED_METADATA_DIRECT"
    FALLBACK_HEURISTIC = "FALLBACK_HEURISTIC"
    USER_SPECIFIED = "USER_SPECIFIED"


# ---------------------------------------------------------------------------
# Privacy Boundary Validation (SC-04)
# ---------------------------------------------------------------------------

FORBIDDEN_USER_DIRECTORIES: Set[str] = {
    "documents",
    "desktop",
    "downloads",
    ".ssh",
    "pictures",
    "movies",
    "music",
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
    ".txt",
    ".rtf",
    ".md",
    ".csv",
}


def validate_privacy_boundary(path_str: str) -> bool:
    """Validate that path does not invade user privacy folders or inspect personal documents.

    Enforces SC-04 / INV-PURPOSE-05.
    Raises ValueError if path violates the non-surveillance boundary.
    """
    if not path_str:
        return True

    norm = os.path.normpath(path_str).lower()
    home = os.path.expanduser("~").lower()

    # Check for forbidden document extensions
    _, ext = os.path.splitext(norm)
    if ext in FORBIDDEN_DOCUMENT_EXTENSIONS:
        raise ValueError(
            f"SC-04 Privacy Boundary Violation: Cannot inspect user document format '{ext}' in path: {path_str}"
        )

    # Check for forbidden user directories
    if norm.startswith(home):
        rel = os.path.relpath(norm, home)
        parts = rel.split(os.sep)
        if parts and parts[0] in FORBIDDEN_USER_DIRECTORIES:
            raise ValueError(
                f"SC-04 Privacy Boundary Violation: Inspection of personal folder '{parts[0]}' "
                f"is strictly prohibited: {path_str}"
            )

    return True


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PurposeEvidenceLabel:
    """An individual verifiable evidence observation attributing an application to a purpose."""

    label_id: str
    profile_urn: str
    app_id: str
    source: EvidenceSource
    category_indicator: PurposeCategory
    tag: str
    description: str
    confidence_weight: float
    observed_at: str
    provenance_source: str = "system_mind:purpose_classifier"
    scan_proves_safe: bool = False  # Invariant SC-03

    def __post_init__(self) -> None:
        if not (0.0 <= self.confidence_weight <= 1.0):
            raise ValueError(f"confidence_weight must be between 0.0 and 1.0, got {self.confidence_weight}")
        if self.scan_proves_safe:
            raise ValueError("SC-03 Invariant Violation: scan_proves_safe must always be False")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "label_id": self.label_id,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "source": self.source.value,
            "category_indicator": self.category_indicator.value,
            "tag": self.tag,
            "description": self.description,
            "confidence_weight": self.confidence_weight,
            "scan_proves_safe": False,
            "observed_at": self.observed_at,
            "provenance_source": self.provenance_source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> PurposeEvidenceLabel:
        """Construct from dictionary."""
        return cls(
            label_id=str(data["label_id"]),
            profile_urn=str(data["profile_urn"]),
            app_id=str(data["app_id"]),
            source=EvidenceSource(data["source"]),
            category_indicator=PurposeCategory(data["category_indicator"]),
            tag=str(data["tag"]),
            description=str(data["description"]),
            confidence_weight=float(data.get("confidence_weight", 0.5)),
            observed_at=str(data["observed_at"]),
            provenance_source=str(data.get("provenance_source", "system_mind:purpose_classifier")),
            scan_proves_safe=False,
        )

    def to_db_row(self) -> Tuple[Any, ...]:
        """Convert to tuple for SQLite insertion into application_purpose_evidence_labels."""
        return (
            self.label_id,
            self.profile_urn,
            self.app_id,
            self.source.value,
            self.category_indicator.value,
            self.tag,
            self.description,
            self.confidence_weight,
            0,  # scan_proves_safe
            self.observed_at,
            self.provenance_source,
        )


@dataclass(frozen=True)
class ApplicationPurposeClassification:
    """Consolidated purpose classification record for an application."""

    classification_urn: str
    profile_urn: str
    app_id: str
    primary_purpose: PurposeCategory
    secondary_purposes: List[PurposeCategory]
    confidence_score: float
    classification_method: ClassificationMethod
    ownership: ComponentOwnership
    evidence_labels: List[PurposeEvidenceLabel] = field(default_factory=list)
    is_user_managed_protected: bool = True  # SC-02
    is_autonomous_mutation_allowed: bool = False  # SC-02
    scan_proves_safe: bool = False  # SC-03
    privacy_boundary_validated: bool = True  # SC-04
    classified_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    provenance_source: str = "system_mind:purpose_classifier"

    def __post_init__(self) -> None:
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"confidence_score must be between 0.0 and 1.0, got {self.confidence_score}")
        if self.scan_proves_safe:
            raise ValueError("SC-03 Invariant Violation: scan_proves_safe must always be False")
        if self.is_autonomous_mutation_allowed:
            raise ValueError("SC-02 Invariant Violation: is_autonomous_mutation_allowed must always be False")

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "classification_urn": self.classification_urn,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "primary_purpose": self.primary_purpose.value,
            "secondary_purposes": [p.value for p in self.secondary_purposes],
            "confidence_score": self.confidence_score,
            "classification_method": self.classification_method.value,
            "ownership": self.ownership.value,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": False,
            "scan_proves_safe": False,
            "privacy_boundary_validated": self.privacy_boundary_validated,
            "evidence_count": len(self.evidence_labels),
            "evidence_labels": [e.to_dict() for e in self.evidence_labels],
            "classified_at": self.classified_at,
            "provenance_source": self.provenance_source,
        }

    def summary_dict(self) -> Dict[str, Any]:
        """Compact summary dictionary."""
        return {
            "classification_urn": self.classification_urn,
            "profile_urn": self.profile_urn,
            "app_id": self.app_id,
            "primary_purpose": self.primary_purpose.value,
            "secondary_purposes": [p.value for p in self.secondary_purposes],
            "confidence_score": round(self.confidence_score, 3),
            "classification_method": self.classification_method.value,
            "ownership": self.ownership.value,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_mutation_allowed": False,
            "scan_proves_safe": False,
            "privacy_boundary_validated": self.privacy_boundary_validated,
            "evidence_count": len(self.evidence_labels),
            "classified_at": self.classified_at,
        }

    def to_db_row(self) -> Tuple[Any, ...]:
        """Convert to tuple for SQLite insertion into application_purpose_classifications."""
        return (
            self.classification_urn,
            self.profile_urn,
            self.app_id,
            self.primary_purpose.value,
            json.dumps([p.value for p in self.secondary_purposes]),
            self.confidence_score,
            self.classification_method.value,
            self.ownership.value,
            1 if self.is_user_managed_protected else 0,
            0,  # is_autonomous_mutation_allowed
            0,  # scan_proves_safe
            1 if self.privacy_boundary_validated else 0,
            self.classified_at,
            self.provenance_source,
        )


# ---------------------------------------------------------------------------
# Catalogs and Multi-Signal Knowledge
# ---------------------------------------------------------------------------

LS_CATEGORY_MAPPINGS: Dict[str, Tuple[PurposeCategory, float]] = {
    "public.app-category.developer-tools": (PurposeCategory.DEVELOPER_TOOL, 0.95),
    "public.app-category.productivity": (PurposeCategory.PRODUCTIVITY, 0.95),
    "public.app-category.utilities": (PurposeCategory.SYSTEM_UTILITY, 0.90),
    "public.app-category.social-networking": (PurposeCategory.COMMUNICATION, 0.95),
    "public.app-category.video": (PurposeCategory.CREATIVE_MEDIA, 0.95),
    "public.app-category.music": (PurposeCategory.CREATIVE_MEDIA, 0.95),
    "public.app-category.photography": (PurposeCategory.CREATIVE_MEDIA, 0.95),
    "public.app-category.graphics-design": (PurposeCategory.CREATIVE_MEDIA, 0.95),
    "public.app-category.games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.action-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.adventure-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.puzzle-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.role-playing-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.simulation-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.strategy-games": (PurposeCategory.GAMING_ENTERTAINMENT, 0.95),
    "public.app-category.business": (PurposeCategory.PRODUCTIVITY, 0.90),
    "public.app-category.finance": (PurposeCategory.PRODUCTIVITY, 0.90),
    "public.app-category.education": (PurposeCategory.PRODUCTIVITY, 0.85),
    "public.app-category.reference": (PurposeCategory.PRODUCTIVITY, 0.85),
    "public.app-category.news": (PurposeCategory.PRODUCTIVITY, 0.80),
    "public.app-category.lifestyle": (PurposeCategory.PRODUCTIVITY, 0.75),
    "public.app-category.weather": (PurposeCategory.SYSTEM_UTILITY, 0.85),
}

BUNDLE_ID_PREFIX_MAPPINGS: List[Tuple[str, PurposeCategory, float, str]] = [
    ("com.apple.dt.", PurposeCategory.DEVELOPER_TOOL, 0.95, "Apple Developer Tools bundle identifier"),
    ("com.microsoft.VSCode", PurposeCategory.DEVELOPER_TOOL, 0.95, "Visual Studio Code bundle identifier"),
    ("com.jetbrains.", PurposeCategory.DEVELOPER_TOOL, 0.95, "JetBrains IDE bundle identifier"),
    ("com.sublimetext.", PurposeCategory.DEVELOPER_TOOL, 0.90, "Sublime Text bundle identifier"),
    ("com.googlecode.iterm2", PurposeCategory.DEVELOPER_TOOL, 0.90, "iTerm2 terminal emulator identifier"),
    ("com.apple.Terminal", PurposeCategory.DEVELOPER_TOOL, 0.90, "Apple Terminal bundle identifier"),
    ("com.docker.", PurposeCategory.DEVELOPER_TOOL, 0.90, "Docker container platform identifier"),
    ("com.google.Chrome", PurposeCategory.WEB_BROWSER, 0.95, "Google Chrome web browser"),
    ("org.mozilla.firefox", PurposeCategory.WEB_BROWSER, 0.95, "Mozilla Firefox web browser"),
    ("com.brave.Browser", PurposeCategory.WEB_BROWSER, 0.95, "Brave web browser"),
    ("com.apple.Safari", PurposeCategory.WEB_BROWSER, 0.95, "Apple Safari web browser"),
    ("company.thebrowser.Browser", PurposeCategory.WEB_BROWSER, 0.90, "Arc web browser"),
    ("com.tinyspeck.slackmacgap", PurposeCategory.COMMUNICATION, 0.95, "Slack desktop client"),
    ("us.zoom.xos", PurposeCategory.COMMUNICATION, 0.95, "Zoom video conferencing client"),
    ("com.microsoft.teams", PurposeCategory.COMMUNICATION, 0.95, "Microsoft Teams client"),
    ("com.hnc.Discord", PurposeCategory.COMMUNICATION, 0.95, "Discord communication client"),
    ("org.whispersystems.signal-desktop", PurposeCategory.COMMUNICATION, 0.95, "Signal secure messaging client"),
    ("com.apple.mail", PurposeCategory.COMMUNICATION, 0.95, "Apple Mail client"),
    ("com.apple.iWork.", PurposeCategory.PRODUCTIVITY, 0.95, "Apple iWork suite (Pages, Numbers, Keynote)"),
    ("com.microsoft.Word", PurposeCategory.PRODUCTIVITY, 0.95, "Microsoft Word document editor"),
    ("com.microsoft.Excel", PurposeCategory.PRODUCTIVITY, 0.95, "Microsoft Excel spreadsheet"),
    ("com.microsoft.Powerpoint", PurposeCategory.PRODUCTIVITY, 0.95, "Microsoft PowerPoint presentation editor"),
    ("md.obsidian", PurposeCategory.PRODUCTIVITY, 0.90, "Obsidian markdown knowledge base"),
    ("notion.id", PurposeCategory.PRODUCTIVITY, 0.90, "Notion workspace client"),
    ("com.adobe.", PurposeCategory.CREATIVE_MEDIA, 0.90, "Adobe Creative Cloud application"),
    ("com.apple.FinalCut", PurposeCategory.CREATIVE_MEDIA, 0.95, "Apple Final Cut Pro"),
    ("com.apple.logic10", PurposeCategory.CREATIVE_MEDIA, 0.95, "Apple Logic Pro"),
    ("org.blenderfoundation.blender", PurposeCategory.CREATIVE_MEDIA, 0.95, "Blender 3D modeling suite"),
    ("com.spotify.client", PurposeCategory.CREATIVE_MEDIA, 0.90, "Spotify audio streaming player"),
    ("org.videolan.vlc", PurposeCategory.CREATIVE_MEDIA, 0.90, "VLC media player"),
    ("com.apple.ActivityMonitor", PurposeCategory.SYSTEM_UTILITY, 0.95, "Apple Activity Monitor"),
    ("com.apple.DiskUtility", PurposeCategory.SYSTEM_UTILITY, 0.95, "Apple Disk Utility"),
    ("com.raycast.macos", PurposeCategory.SYSTEM_UTILITY, 0.90, "Raycast launcher and productivity utility"),
    ("com.runningwithcrayons.Alfred", PurposeCategory.SYSTEM_UTILITY, 0.90, "Alfred launcher utility"),
    ("com.1password.", PurposeCategory.SYSTEM_UTILITY, 0.90, "1Password security & credential vault"),
    ("com.apple.archiveutility", PurposeCategory.SYSTEM_UTILITY, 0.95, "Apple Archive Utility"),
    ("org.wireshark.", PurposeCategory.SECURITY_ADMINISTRATION, 0.95, "Wireshark packet analyzer"),
    ("at.obdev.littlesnitch", PurposeCategory.SECURITY_ADMINISTRATION, 0.95, "Little Snitch network firewall"),
    ("com.malwarebytes.", PurposeCategory.SECURITY_ADMINISTRATION, 0.95, "Malwarebytes security software"),
    ("net.openvpn.", PurposeCategory.SECURITY_ADMINISTRATION, 0.90, "OpenVPN client"),
    ("com.tinyapp.TablePlus", PurposeCategory.DATABASE_BACKEND, 0.90, "TablePlus database GUI client"),
    ("com.dbeaver.", PurposeCategory.DATABASE_BACKEND, 0.90, "DBeaver universal database tool"),
    ("com.valvesoftware.steam", PurposeCategory.GAMING_ENTERTAINMENT, 0.95, "Valve Steam gaming platform"),
    ("com.epicgames.", PurposeCategory.GAMING_ENTERTAINMENT, 0.90, "Epic Games store launcher"),
    ("net.minecraft.", PurposeCategory.GAMING_ENTERTAINMENT, 0.95, "Minecraft game client"),
]

FRAMEWORK_MAPPINGS: List[Tuple[str, PurposeCategory, float, str]] = [
    ("WebKit.framework", PurposeCategory.WEB_BROWSER, 0.70, "WebKit browser engine linkage"),
    ("XCTest.framework", PurposeCategory.DEVELOPER_TOOL, 0.85, "XCTest test harness linkage"),
    ("AVFoundation.framework", PurposeCategory.CREATIVE_MEDIA, 0.50, "AVFoundation audio/video framework"),
    ("CoreAudio.framework", PurposeCategory.CREATIVE_MEDIA, 0.50, "CoreAudio low-level audio framework"),
    ("Metal.framework", PurposeCategory.CREATIVE_MEDIA, 0.40, "Metal hardware graphics framework"),
    ("SceneKit.framework", PurposeCategory.CREATIVE_MEDIA, 0.55, "SceneKit 3D rendering framework"),
]

ENTITLEMENT_MAPPINGS: List[Tuple[str, PurposeCategory, float, str]] = [
    ("com.apple.security.cs.allow-jit", PurposeCategory.DEVELOPER_TOOL, 0.75, "Hardened Runtime JIT permission (common in IDEs/runtimes)"),
    ("com.apple.security.get-task-allow", PurposeCategory.DEVELOPER_TOOL, 0.85, "Debugging task inspection entitlement"),
    ("com.apple.security.device.camera", PurposeCategory.COMMUNICATION, 0.50, "Camera access entitlement"),
    ("com.apple.security.device.microphone", PurposeCategory.COMMUNICATION, 0.50, "Microphone access entitlement"),
]


# ---------------------------------------------------------------------------
# Application Purpose Classifier Engine
# ---------------------------------------------------------------------------

class ApplicationPurposeClassifier:
    """Deterministic, evidence-backed application purpose classification engine."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path

    @staticmethod
    def _make_label_id(profile_urn: str, source: str, tag: str) -> str:
        """Create deterministic unique label ID."""
        raw = f"{profile_urn}:{source}:{tag}"
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return f"lbl_{digest}"

    @staticmethod
    def _make_classification_urn(profile_urn: str) -> str:
        """Create deterministic classification URN."""
        return f"urn:system_mind:purpose:{profile_urn}"

    def evaluate_purpose_protection(self, profile: ApplicationProfile) -> Dict[str, Any]:
        """Evaluate SC-02 component ownership protection for an application's purpose classification."""
        is_user_managed = profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
        return {
            "profile_urn": profile.profile_urn,
            "app_id": profile.app_id,
            "ownership": profile.ownership.value,
            "is_user_managed_protected": is_user_managed,
            "is_autonomous_mutation_allowed": False,  # Mandatory False (SC-02)
            "sovereignty_verdict": "PROTECTED_USER_SOVEREIGNTY" if is_user_managed else "SYSTEM_CONTROLLED",
            "enforcement": "Autonomous reclassification or purpose alteration is strictly forbidden by policy SC-02",
        }

    def classify_profile(
        self,
        profile: ApplicationProfile,
        bundle_metadata: Optional[Dict[str, Any]] = None,
        dependencies: Optional[List[str]] = None,
        entitlements: Optional[List[str]] = None,
        process_roles: Optional[List[str]] = None,
    ) -> ApplicationPurposeClassification:
        """Classify an application profile and produce attributed evidence labels.

        Enforces:
        - INV-PURPOSE-01: Multi-signal deterministic synthesis.
        - INV-PURPOSE-02: Evidence label attribution.
        - INV-PURPOSE-03 / SC-02: Ownership sovereignty.
        - INV-PURPOSE-04 / SC-03: scan_proves_safe = False.
        - INV-PURPOSE-05 / SC-04: Non-surveillance privacy boundary.
        - INV-PURPOSE-07: Primary and secondary purpose disambiguation.
        """
        # Validate privacy boundary on install and executable paths
        validate_privacy_boundary(profile.install_path)
        validate_privacy_boundary(profile.executable_path)

        now_iso = datetime.now(timezone.utc).isoformat()
        evidence_labels: List[PurposeEvidenceLabel] = []
        category_scores: Dict[PurposeCategory, float] = {cat: 0.0 for cat in PurposeCategory}

        # 1. Inspect Bundle Metadata (LSApplicationCategoryType)
        meta = bundle_metadata or profile.metadata or {}
        ls_cat = meta.get("LSApplicationCategoryType")
        if ls_cat and isinstance(ls_cat, str):
            mapping = LS_CATEGORY_MAPPINGS.get(ls_cat)
            if mapping:
                cat, weight = mapping
                lbl = PurposeEvidenceLabel(
                    label_id=self._make_label_id(profile.profile_urn, EvidenceSource.BUNDLE_METADATA.value, ls_cat),
                    profile_urn=profile.profile_urn,
                    app_id=profile.app_id,
                    source=EvidenceSource.BUNDLE_METADATA,
                    category_indicator=cat,
                    tag=f"ls_category:{ls_cat}",
                    description=f"Declared Info.plist LSApplicationCategoryType '{ls_cat}'",
                    confidence_weight=weight,
                    observed_at=now_iso,
                    scan_proves_safe=False,
                )
                evidence_labels.append(lbl)

        # 2. Inspect Bundle Identifier Prefix / ID
        bundle_id = profile.bundle_id or profile.app_id
        if bundle_id:
            for prefix, cat, weight, desc in BUNDLE_ID_PREFIX_MAPPINGS:
                if bundle_id.startswith(prefix) or bundle_id == prefix:
                    lbl = PurposeEvidenceLabel(
                        label_id=self._make_label_id(profile.profile_urn, EvidenceSource.BUNDLE_IDENTIFIER.value, prefix),
                        profile_urn=profile.profile_urn,
                        app_id=profile.app_id,
                        source=EvidenceSource.BUNDLE_IDENTIFIER,
                        category_indicator=cat,
                        tag=f"bundle_prefix:{prefix}",
                        description=desc,
                        confidence_weight=weight,
                        observed_at=now_iso,
                        scan_proves_safe=False,
                    )
                    evidence_labels.append(lbl)
                    break

        # 3. Inspect Filesystem Location
        install_path = profile.install_path.lower() if profile.install_path else ""
        if "/utilities" in install_path:
            lbl = PurposeEvidenceLabel(
                label_id=self._make_label_id(profile.profile_urn, EvidenceSource.FILE_SYSTEM_LOCATION.value, "path_utilities"),
                profile_urn=profile.profile_urn,
                app_id=profile.app_id,
                source=EvidenceSource.FILE_SYSTEM_LOCATION,
                category_indicator=PurposeCategory.SYSTEM_UTILITY,
                tag="path:utilities",
                description="Located inside system or user Utilities folder",
                confidence_weight=0.70,
                observed_at=now_iso,
                scan_proves_safe=False,
            )
            evidence_labels.append(lbl)
        elif "/.cargo/bin" in install_path or "/.rustup" in install_path:
            lbl = PurposeEvidenceLabel(
                label_id=self._make_label_id(profile.profile_urn, EvidenceSource.FILE_SYSTEM_LOCATION.value, "path_cargo"),
                profile_urn=profile.profile_urn,
                app_id=profile.app_id,
                source=EvidenceSource.FILE_SYSTEM_LOCATION,
                category_indicator=PurposeCategory.DEVELOPER_TOOL,
                tag="path:cargo_bin",
                description="Rust cargo toolchain installation path",
                confidence_weight=0.85,
                observed_at=now_iso,
                scan_proves_safe=False,
            )
            evidence_labels.append(lbl)
        elif "/opt/homebrew/bin" in install_path or "/usr/local/bin" in install_path:
            lbl = PurposeEvidenceLabel(
                label_id=self._make_label_id(profile.profile_urn, EvidenceSource.FILE_SYSTEM_LOCATION.value, "path_homebrew"),
                profile_urn=profile.profile_urn,
                app_id=profile.app_id,
                source=EvidenceSource.FILE_SYSTEM_LOCATION,
                category_indicator=PurposeCategory.DEVELOPER_TOOL,
                tag="path:package_prefix",
                description="Command-line package prefix installation path",
                confidence_weight=0.60,
                observed_at=now_iso,
                scan_proves_safe=False,
            )
            evidence_labels.append(lbl)

        # 4. Inspect Declared / Observed Dependencies
        deps = dependencies or profile.framework_dependencies or []
        for dep in deps:
            dep_name = os.path.basename(dep)
            for fw, cat, weight, desc in FRAMEWORK_MAPPINGS:
                if fw.lower() in dep_name.lower():
                    lbl = PurposeEvidenceLabel(
                        label_id=self._make_label_id(profile.profile_urn, EvidenceSource.DEPENDENCY_LINKAGE.value, fw),
                        profile_urn=profile.profile_urn,
                        app_id=profile.app_id,
                        source=EvidenceSource.DEPENDENCY_LINKAGE,
                        category_indicator=cat,
                        tag=f"framework:{fw}",
                        description=desc,
                        confidence_weight=weight,
                        observed_at=now_iso,
                        scan_proves_safe=False,
                    )
                    evidence_labels.append(lbl)

        # 5. Inspect Declared Entitlements
        ents = entitlements or profile.declared_entitlements or []
        for ent in ents:
            for ent_prefix, cat, weight, desc in ENTITLEMENT_MAPPINGS:
                if ent == ent_prefix or ent.startswith(ent_prefix):
                    lbl = PurposeEvidenceLabel(
                        label_id=self._make_label_id(profile.profile_urn, EvidenceSource.DECLARED_ENTITLEMENT.value, ent),
                        profile_urn=profile.profile_urn,
                        app_id=profile.app_id,
                        source=EvidenceSource.DECLARED_ENTITLEMENT,
                        category_indicator=cat,
                        tag=f"entitlement:{ent}",
                        description=desc,
                        confidence_weight=weight,
                        observed_at=now_iso,
                        scan_proves_safe=False,
                    )
                    evidence_labels.append(lbl)

        # 6. Inspect Observed Process Roles
        procs = process_roles or []
        for role in procs:
            if role in ("WEB_CONTENT_WORKER", "RENDERER_PROCESS"):
                lbl = PurposeEvidenceLabel(
                    label_id=self._make_label_id(profile.profile_urn, EvidenceSource.PROCESS_HIERARCHY.value, role),
                    profile_urn=profile.profile_urn,
                    app_id=profile.app_id,
                    source=EvidenceSource.PROCESS_HIERARCHY,
                    category_indicator=PurposeCategory.WEB_BROWSER,
                    tag=f"process_role:{role}",
                    description=f"Spawns web content rendering child process '{role}'",
                    confidence_weight=0.65,
                    observed_at=now_iso,
                    scan_proves_safe=False,
                )
                evidence_labels.append(lbl)

        # Deduplicate evidence labels by (source, tag)
        seen_keys: Set[Tuple[str, str]] = set()
        deduped_labels: List[PurposeEvidenceLabel] = []
        for lbl in evidence_labels:
            key = (lbl.source.value, lbl.tag)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_labels.append(lbl)

        # 7. Aggregate Scores using Multi-Signal Probabilistic Synthesis
        # S(C) = 1.0 - prod(1.0 - w_i)
        for cat in PurposeCategory:
            cat_labels = [l for l in deduped_labels if l.category_indicator == cat]
            if cat_labels:
                prod = 1.0
                for l in cat_labels:
                    prod *= (1.0 - l.confidence_weight)
                category_scores[cat] = 1.0 - prod

        # Determine Primary and Secondary Purposes
        sorted_categories = sorted(
            [(c, s) for c, s in category_scores.items() if c != PurposeCategory.UNKNOWN_UNCLASSIFIED],
            key=lambda x: x[1],
            reverse=True,
        )

        classification_method = ClassificationMethod.DETERMINISTIC_MULTI_SIGNAL
        if sorted_categories and sorted_categories[0][1] >= 0.35:
            primary_purpose, top_score = sorted_categories[0]
            confidence_score = round(min(1.0, top_score), 3)

            # Secondary purposes are other categories with score >= 0.40
            secondary_purposes = [
                c for c, s in sorted_categories[1:]
                if s >= 0.40 and c != primary_purpose
            ]

            # If top score came strictly from LSApplicationCategoryType
            ls_labels = [l for l in deduped_labels if l.source == EvidenceSource.BUNDLE_METADATA]
            if len(deduped_labels) == 1 and ls_labels and ls_labels[0].category_indicator == primary_purpose:
                classification_method = ClassificationMethod.DECLARED_METADATA_DIRECT
        else:
            primary_purpose = PurposeCategory.UNKNOWN_UNCLASSIFIED
            secondary_purposes = []
            confidence_score = 0.0
            classification_method = ClassificationMethod.FALLBACK_HEURISTIC

        is_user_managed = profile.ownership in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)

        return ApplicationPurposeClassification(
            classification_urn=self._make_classification_urn(profile.profile_urn),
            profile_urn=profile.profile_urn,
            app_id=profile.app_id,
            primary_purpose=primary_purpose,
            secondary_purposes=secondary_purposes,
            confidence_score=confidence_score,
            classification_method=classification_method,
            ownership=profile.ownership,
            evidence_labels=deduped_labels,
            is_user_managed_protected=is_user_managed,
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            privacy_boundary_validated=True,
            classified_at=now_iso,
            provenance_source="system_mind:purpose_classifier",
        )

    # -----------------------------------------------------------------------
    # Database Persistence (Pure Python Parameterized SQLite)
    # -----------------------------------------------------------------------

    def save_classification(
        self,
        conn: sqlite3.Connection,
        classification: ApplicationPurposeClassification,
    ) -> None:
        """Persist purpose classification and evidence labels to SQLite with atomic transaction."""
        with conn:
            # 1. Upsert classification record
            conn.execute(
                """
                INSERT INTO application_purpose_classifications (
                    classification_urn, profile_urn, app_id, primary_purpose,
                    secondary_purposes_json, confidence_score, classification_method,
                    ownership, is_user_managed_protected, is_autonomous_mutation_allowed,
                    scan_proves_safe, privacy_boundary_validated, classified_at, provenance_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_urn) DO UPDATE SET
                    primary_purpose = excluded.primary_purpose,
                    secondary_purposes_json = excluded.secondary_purposes_json,
                    confidence_score = excluded.confidence_score,
                    classification_method = excluded.classification_method,
                    ownership = excluded.ownership,
                    is_user_managed_protected = excluded.is_user_managed_protected,
                    is_autonomous_mutation_allowed = excluded.is_autonomous_mutation_allowed,
                    scan_proves_safe = excluded.scan_proves_safe,
                    privacy_boundary_validated = excluded.privacy_boundary_validated,
                    classified_at = excluded.classified_at,
                    provenance_source = excluded.provenance_source
                """,
                classification.to_db_row(),
            )

            # 2. Delete prior evidence labels for this profile to ensure clean idempotency
            conn.execute(
                "DELETE FROM application_purpose_evidence_labels WHERE profile_urn = ?",
                (classification.profile_urn,),
            )

            # 3. Insert fresh evidence labels
            for lbl in classification.evidence_labels:
                conn.execute(
                    """
                    INSERT INTO application_purpose_evidence_labels (
                        label_id, profile_urn, app_id, source, category_indicator,
                        tag, description, confidence_weight, scan_proves_safe,
                        observed_at, provenance_source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile_urn, source, tag) DO UPDATE SET
                        description = excluded.description,
                        confidence_weight = excluded.confidence_weight,
                        observed_at = excluded.observed_at
                    """,
                    lbl.to_db_row(),
                )

    def get_classification(
        self,
        conn: sqlite3.Connection,
        profile_urn: str,
    ) -> Optional[ApplicationPurposeClassification]:
        """Fetch purpose classification and its associated evidence labels for a profile."""
        cur = conn.execute(
            """
            SELECT classification_urn, profile_urn, app_id, primary_purpose,
                   secondary_purposes_json, confidence_score, classification_method,
                   ownership, is_user_managed_protected, is_autonomous_mutation_allowed,
                   scan_proves_safe, privacy_boundary_validated, classified_at, provenance_source
            FROM application_purpose_classifications
            WHERE profile_urn = ?
            """,
            (profile_urn,),
        )
        row = cur.fetchone()
        if not row:
            return None

        (
            cls_urn, p_urn, app_id, primary_purp, sec_json, conf, method,
            own, prot, mut, safe, priv, ts, prov
        ) = row

        # Fetch evidence labels
        labels_cur = conn.execute(
            """
            SELECT label_id, profile_urn, app_id, source, category_indicator,
                   tag, description, confidence_weight, scan_proves_safe,
                   observed_at, provenance_source
            FROM application_purpose_evidence_labels
            WHERE profile_urn = ?
            ORDER BY confidence_weight DESC
            """,
            (profile_urn,),
        )

        labels: List[PurposeEvidenceLabel] = []
        for l_row in labels_cur.fetchall():
            labels.append(
                PurposeEvidenceLabel(
                    label_id=l_row[0],
                    profile_urn=l_row[1],
                    app_id=l_row[2],
                    source=EvidenceSource(l_row[3]),
                    category_indicator=PurposeCategory(l_row[4]),
                    tag=l_row[5],
                    description=l_row[6],
                    confidence_weight=float(l_row[7]),
                    scan_proves_safe=False,
                    observed_at=l_row[9],
                    provenance_source=l_row[10],
                )
            )

        return ApplicationPurposeClassification(
            classification_urn=cls_urn,
            profile_urn=p_urn,
            app_id=app_id,
            primary_purpose=PurposeCategory(primary_purp),
            secondary_purposes=[PurposeCategory(p) for p in json.loads(sec_json)],
            confidence_score=float(conf),
            classification_method=ClassificationMethod(method),
            ownership=ComponentOwnership(own),
            evidence_labels=labels,
            is_user_managed_protected=bool(prot),
            is_autonomous_mutation_allowed=False,
            scan_proves_safe=False,
            privacy_boundary_validated=bool(priv),
            classified_at=ts,
            provenance_source=prov,
        )

    def list_classifications(
        self,
        conn: sqlite3.Connection,
        primary_purpose: Optional[PurposeCategory] = None,
    ) -> List[ApplicationPurposeClassification]:
        """List all purpose classifications, optionally filtered by primary purpose."""
        if primary_purpose:
            cur = conn.execute(
                "SELECT profile_urn FROM application_purpose_classifications WHERE primary_purpose = ?",
                (primary_purpose.value,),
            )
        else:
            cur = conn.execute("SELECT profile_urn FROM application_purpose_classifications")

        results: List[ApplicationPurposeClassification] = []
        for (p_urn,) in cur.fetchall():
            cls = self.get_classification(conn, p_urn)
            if cls:
                results.append(cls)
        return results

    # -----------------------------------------------------------------------
    # Deterministic Mock Profiles Generation (For Unit / Contract Testing)
    # -----------------------------------------------------------------------

    @staticmethod
    def generate_mock_profiles_and_classifications() -> List[Tuple[ApplicationProfile, ApplicationPurposeClassification]]:
        """Generate canonical test profiles across purpose categories for offline deterministic testing."""
        classifier = ApplicationPurposeClassifier()
        items = [
            (
                ApplicationProfile(
                    app_id="com.microsoft.VSCode",
                    display_name="Visual Studio Code",
                    app_type=ApplicationType.USER_DESKTOP_APP,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/Applications/Visual Studio Code.app",
                    executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                    ownership=ComponentOwnership.USER_MANAGED,
                    managed_by="user",
                    bundle_id="com.microsoft.VSCode",
                    metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
                    declared_entitlements=["com.apple.security.cs.allow-jit"],
                    framework_dependencies=["/System/Library/Frameworks/WebKit.framework/WebKit"],
                ),
                ["RENDERER_PROCESS"],
            ),
            (
                ApplicationProfile(
                    app_id="com.google.Chrome",
                    display_name="Google Chrome",
                    app_type=ApplicationType.USER_DESKTOP_APP,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/Applications/Google Chrome.app",
                    executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    ownership=ComponentOwnership.USER_MANAGED,
                    managed_by="vendor",
                    bundle_id="com.google.Chrome",
                    metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},  # some browsers declare productivity or dev
                    declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone"],
                    framework_dependencies=["/System/Library/Frameworks/WebKit.framework/WebKit"],
                ),
                ["WEB_CONTENT_WORKER", "RENDERER_PROCESS"],
            ),
            (
                ApplicationProfile(
                    app_id="com.tinyspeck.slackmacgap",
                    display_name="Slack",
                    app_type=ApplicationType.USER_DESKTOP_APP,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/Applications/Slack.app",
                    executable_path="/Applications/Slack.app/Contents/MacOS/Slack",
                    ownership=ComponentOwnership.USER_MANAGED,
                    managed_by="user",
                    bundle_id="com.tinyspeck.slackmacgap",
                    metadata={"LSApplicationCategoryType": "public.app-category.social-networking"},
                    declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone"],
                    framework_dependencies=[],
                ),
                [],
            ),
            (
                ApplicationProfile(
                    app_id="com.apple.ActivityMonitor",
                    display_name="Activity Monitor",
                    app_type=ApplicationType.SYSTEM_CORE,
                    install_scope=InstallScope.SYSTEM_WIDE,
                    install_path="/System/Applications/Utilities/Activity Monitor.app",
                    executable_path="/System/Applications/Utilities/Activity Monitor.app/Contents/MacOS/Activity Monitor",
                    ownership=ComponentOwnership.SYSTEM_MANAGED,
                    managed_by="system",
                    bundle_id="com.apple.ActivityMonitor",
                    metadata={"LSApplicationCategoryType": "public.app-category.utilities"},
                    declared_entitlements=[],
                    framework_dependencies=[],
                ),
                [],
            ),
            (
                ApplicationProfile(
                    app_id="com.custom.unclassified",
                    display_name="Custom In-House Tool",
                    app_type=ApplicationType.USER_CLI_TOOL,
                    install_scope=InstallScope.USER_LOCAL,
                    install_path="/opt/tools/custom_bin",
                    executable_path="/opt/tools/custom_bin",
                    ownership=ComponentOwnership.USER_MANAGED,
                    managed_by="user",
                    bundle_id="com.custom.unclassified",
                    metadata={},
                    declared_entitlements=[],
                    framework_dependencies=[],
                ),
                [],
            ),
        ]

        results = []
        for prof, proc_roles in items:
            cls = classifier.classify_profile(prof, process_roles=proc_roles)
            results.append((prof, cls))
        return results
