"""Platform-specific OS documentation connector interfaces and adapters (Day 113 / ENG-11).

Provides abstract read-only connector interfaces across the first-release platform matrix
(macOS Apple Silicon, Windows 11 x64, Ubuntu LTS x64, NixOS VM), typed capability/error
states, SC-04 privacy perimeter guards, deterministic mock adapters, and mandatory routing
through Day 111's KnowledgeIngestionPolicyEngine and Day 112's DocumentationIngestor.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid

from system_mind.applications.usage_privacy import validate_usage_path_boundary
from system_mind.core.types import CapabilityStatus
from system_mind.knowledge.ingestion import (
    DocumentationIngestionResult,
    DocumentationIngestor,
    DocumentationSourceMetadata,
    DocumentIngestionStatus,
    DocumentPlatformScope,
)
from system_mind.knowledge.trust_policy import (
    PROHIBITED_INGESTION_EXTENSIONS,
    KnowledgeContentFormat,
    KnowledgeSourceKind,
    KnowledgeTrustLevel,
    KnowledgeTrustPolicyConfig,
    SourceVerificationMethod,
)
from system_mind.platform.matrix import PlatformTargetId

_IMMUTABLE_OS_DOC_PREFIXES: Tuple[str, ...] = (
    "/system/",
    "/usr/share/man",
    "/usr/share/doc",
    "/library/documentation",
)

_FORMAT_BY_EXTENSION: Dict[str, KnowledgeContentFormat] = {
    ".md": KnowledgeContentFormat.MARKDOWN,
    ".markdown": KnowledgeContentFormat.MARKDOWN,
    ".txt": KnowledgeContentFormat.PLAIN_TEXT,
    ".rst": KnowledgeContentFormat.RST,
    ".html": KnowledgeContentFormat.HTML_SANITIZED,
    ".htm": KnowledgeContentFormat.HTML_SANITIZED,
    ".json": KnowledgeContentFormat.JSON_SCHEMA,
    ".yaml": KnowledgeContentFormat.YAML_SPEC,
    ".yml": KnowledgeContentFormat.YAML_SPEC,
    ".1": KnowledgeContentFormat.MANPAGE,
    ".2": KnowledgeContentFormat.MANPAGE,
    ".3": KnowledgeContentFormat.MANPAGE,
    ".4": KnowledgeContentFormat.MANPAGE,
    ".5": KnowledgeContentFormat.MANPAGE,
    ".6": KnowledgeContentFormat.MANPAGE,
    ".7": KnowledgeContentFormat.MANPAGE,
    ".8": KnowledgeContentFormat.MANPAGE,
    ".9": KnowledgeContentFormat.MANPAGE,
    ".man": KnowledgeContentFormat.MANPAGE,
}


class OSConnectorErrorCode(str, Enum):
    """Structured error and capability states emitted by OS documentation connectors."""

    NONE = "NONE"
    UNSUPPORTED_HOST = "UNSUPPORTED_HOST"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    ROOT_NOT_FOUND = "ROOT_NOT_FOUND"
    PRIVACY_BOUNDARY_BLOCKED = "PRIVACY_BOUNDARY_BLOCKED"
    OFFLINE_OR_UNAVAILABLE = "OFFLINE_OR_UNAVAILABLE"


class OSDocFetchStatus(str, Enum):
    """Outcome state when fetching a single OS documentation artifact."""

    FETCHED = "FETCHED"
    NOT_FOUND = "NOT_FOUND"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    UNSUPPORTED_HOST = "UNSUPPORTED_HOST"
    PRIVACY_BLOCKED = "PRIVACY_BLOCKED"
    SIZE_EXCEEDED = "SIZE_EXCEEDED"
    BINARY_REJECTED = "BINARY_REJECTED"


@dataclass(frozen=True)
class OSConnectorCapabilityReport:
    """Typed capability parity, permission, and availability report for an OS doc connector."""

    connector_id: str
    platform_target_id: PlatformTargetId
    platform_scope: DocumentPlatformScope
    display_name: str
    status: CapabilityStatus
    error_code: OSConnectorErrorCode
    native_api: str
    permission_requirement: str
    discovered_roots: Tuple[str, ...] = ()
    limitations: Tuple[str, ...] = ()
    mock_mode: bool = False
    probed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    can_bypass_policy_gate: bool = False
    can_execute_untrusted: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.can_execute_untrusted is not False:
            raise ValueError("Invariant Violation (SC-01/NG-04): can_execute_untrusted must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connector_id": self.connector_id,
            "platform_target_id": self.platform_target_id.value,
            "platform_scope": self.platform_scope.value,
            "display_name": self.display_name,
            "status": self.status.value,
            "error_code": self.error_code.value,
            "native_api": self.native_api,
            "permission_requirement": self.permission_requirement,
            "discovered_roots": list(self.discovered_roots),
            "limitations": list(self.limitations),
            "mock_mode": self.mock_mode,
            "probed_at": self.probed_at,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "can_execute_untrusted": self.can_execute_untrusted,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class OSDocConnectorSourceDescriptor:
    """Discovered OS documentation source ready for fetch or direct policy-gated ingestion."""

    source_id: str
    metadata: DocumentationSourceMetadata
    title: str
    local_path: Optional[Path] = None
    inline_content: Optional[str] = None
    section: str = ""
    mock_only: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.local_path is None and self.inline_content is None:
            raise ValueError("OSDocConnectorSourceDescriptor requires either local_path or inline_content.")


@dataclass(frozen=True)
class OSConnectorDiscoveryResult:
    """Result returned by discover_sources(), preserving capability status and warnings."""

    connector_id: str
    capability: OSConnectorCapabilityReport
    sources: Tuple[OSDocConnectorSourceDescriptor, ...] = ()
    warnings: Tuple[str, ...] = ()
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")


@dataclass(frozen=True)
class OSDocFetchOutcome:
    """Result returned by fetch_document() without executing payloads."""

    source_id: str
    status: OSDocFetchStatus
    descriptor: Optional[OSDocConnectorSourceDescriptor] = None
    raw_content: Optional[str] = None
    error_message: str = ""
    can_execute_untrusted: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_execute_untrusted is not False:
            raise ValueError("Invariant Violation (NG-04): can_execute_untrusted must be False.")


@dataclass(frozen=True)
class OSConnectorSyncSummary:
    """Audit summary of syncing an OS documentation connector through DocumentationIngestor."""

    run_id: str
    connector_id: str
    platform_target_id: PlatformTargetId
    capability_status: CapabilityStatus
    error_code: OSConnectorErrorCode
    discovered_count: int
    ingested_count: int
    deduplicated_count: int
    updated_count: int
    quarantined_count: int
    rejected_count: int
    results: Tuple[DocumentationIngestionResult, ...] = ()
    warnings: Tuple[str, ...] = ()
    mock_mode: bool = False
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    can_bypass_policy_gate: bool = False
    can_execute_untrusted: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.can_execute_untrusted is not False:
            raise ValueError("Invariant Violation (NG-04): can_execute_untrusted must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "connector_id": self.connector_id,
            "platform_target_id": self.platform_target_id.value,
            "capability_status": self.capability_status.value,
            "error_code": self.error_code.value,
            "discovered_count": self.discovered_count,
            "ingested_count": self.ingested_count,
            "deduplicated_count": self.deduplicated_count,
            "updated_count": self.updated_count,
            "quarantined_count": self.quarantined_count,
            "rejected_count": self.rejected_count,
            "warnings": list(self.warnings),
            "mock_mode": self.mock_mode,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "can_execute_untrusted": self.can_execute_untrusted,
            "scan_proves_safe": self.scan_proves_safe,
        }


def detect_host_platform_target() -> PlatformTargetId:
    """Detect current host platform target deterministically without ambient shell calls."""
    if sys.platform == "darwin":
        return PlatformTargetId.MACOS_APPLE_SILICON
    if sys.platform == "win32" or os.name == "nt":
        return PlatformTargetId.WINDOWS_11_X64
    if Path("/etc/NIXOS").exists():
        return PlatformTargetId.NIXOS_VM
    return PlatformTargetId.UBUNTU_LTS_X64


def _validate_path_privacy_boundary(path: Path) -> Optional[str]:
    """Validate path against SC-04 non-surveillance boundary; return error string if blocked."""
    raw = str(path)
    _, ext = os.path.splitext(raw.lower())
    target = str(path.parent) if ext == ".txt" else raw
    try:
        validate_usage_path_boundary(target)
    except ValueError as exc:
        return str(exc)
    return None


def _is_immutable_system_doc_path(path: Path) -> bool:
    normalized = str(path).replace("\\", "/").lower()
    return any(normalized.startswith(prefix) for prefix in _IMMUTABLE_OS_DOC_PREFIXES)


class OSDocumentationConnector(ABC):
    """Authoritative abstract base interface for OS documentation connectors."""

    @property
    @abstractmethod
    def connector_id(self) -> str:
        """Stable unique connector identifier (e.g. 'os-doc:macos-manpages')."""
        ...

    @property
    @abstractmethod
    def platform_target_id(self) -> PlatformTargetId:
        """Target platform matrix identifier served by this connector."""
        ...

    @property
    @abstractmethod
    def platform_scope(self) -> DocumentPlatformScope:
        """DocumentPlatformScope persisted with ingested documentation records."""
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human-readable connector name."""
        ...

    @property
    def mock_mode(self) -> bool:
        """Return True only when operating as an explicit offline mock simulation connector."""
        return False

    @abstractmethod
    def probe_capability(
        self,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
    ) -> OSConnectorCapabilityReport:
        """Check availability, permission requirements, and SC-04 safety before discovery."""
        ...

    @abstractmethod
    def discover_sources(
        self,
        *,
        limit: int = 100,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
    ) -> OSConnectorDiscoveryResult:
        """Discover passive documentation sources without executing binaries or shells."""
        ...

    @abstractmethod
    def fetch_document(
        self,
        source_id: str,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> OSDocFetchOutcome:
        """Read passive document bytes/text with size bounds, binary guards, and SC-04 checks."""
        ...

    def sync_into_ingestor(
        self,
        ingestor: DocumentationIngestor,
        *,
        limit: int = 50,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
        store: Optional["OSConnectorStore"] = None,
    ) -> OSConnectorSyncSummary:
        """Discover sources and route every artifact through DocumentationIngestor + trust policy."""
        started_at = datetime.now(timezone.utc).isoformat()
        discovery = self.discover_sources(
            limit=limit,
            host_platform=host_platform,
            root_override=root_override,
        )
        results: List[DocumentationIngestionResult] = []
        warnings: List[str] = list(discovery.warnings)
        ingested = deduplicated = updated = quarantined = rejected = 0

        for desc in discovery.sources:
            if desc.local_path is not None:
                res = ingestor.ingest_local_file(
                    desc.metadata,
                    desc.local_path,
                    title=desc.title,
                )
            else:
                res = ingestor.ingest_text(
                    desc.metadata,
                    desc.inline_content or "",
                    title=desc.title,
                )
            results.append(res)
            if res.status == DocumentIngestionStatus.INGESTED:
                ingested += 1
            elif res.status == DocumentIngestionStatus.DEDUPLICATED:
                deduplicated += 1
            elif res.status == DocumentIngestionStatus.VERSION_UPDATED:
                updated += 1
            elif res.status == DocumentIngestionStatus.QUARANTINED:
                quarantined += 1
            elif res.status == DocumentIngestionStatus.REJECTED:
                rejected += 1
                warnings.extend(res.warnings)

        completed_at = datetime.now(timezone.utc).isoformat()
        summary = OSConnectorSyncSummary(
            run_id=f"osrun:{uuid.uuid4().hex[:16]}",
            connector_id=self.connector_id,
            platform_target_id=self.platform_target_id,
            capability_status=discovery.capability.status,
            error_code=discovery.capability.error_code,
            discovered_count=len(discovery.sources),
            ingested_count=ingested,
            deduplicated_count=deduplicated,
            updated_count=updated,
            quarantined_count=quarantined,
            rejected_count=rejected,
            results=tuple(results),
            warnings=tuple(dict.fromkeys(warnings)),
            mock_mode=self.mock_mode,
            started_at=started_at,
            completed_at=completed_at,
            can_bypass_policy_gate=False,
            can_execute_untrusted=False,
            scan_proves_safe=False,
        )
        if store is not None:
            store.record_capability(discovery.capability)
            store.record_sync_run(summary)
        return summary


class _BaseFilesystemOSConnector(OSDocumentationConnector):
    """Shared read-only filesystem discovery, SC-04 perimeter enforcement, and mock fixture base."""

    _NATIVE_API: str = ""
    _PERMISSION_REQUIREMENT: str = "Unprivileged read-only filesystem access"
    _DEFAULT_ROOTS: Tuple[Path, ...] = ()
    _PUBLISHER_NAME: str = ""
    _PUBLISHER_DOMAIN: str = ""
    _PRODUCT_NAME: str = ""
    _DEFAULT_OS_VERSION: str = ""
    _LIMITATIONS: Tuple[str, ...] = ()

    def __init__(
        self,
        *,
        mock_mode: bool = False,
        custom_roots: Optional[Sequence[Path]] = None,
        max_document_bytes: int = 10 * 1024 * 1024,
    ) -> None:
        self._mock_mode = mock_mode
        self._custom_roots = tuple(custom_roots) if custom_roots is not None else None
        self._max_document_bytes = max_document_bytes

    @property
    def mock_mode(self) -> bool:
        return self._mock_mode

    @abstractmethod
    def _build_mock_fixtures(self) -> Tuple[OSDocConnectorSourceDescriptor, ...]:
        """Return deterministic MOCK_ONLY documentation fixtures for this platform."""
        ...

    def _resolve_roots(self, root_override: Optional[Path]) -> Tuple[Path, ...]:
        if root_override is not None:
            return (root_override,)
        if self._custom_roots is not None:
            return self._custom_roots
        return self._DEFAULT_ROOTS

    def probe_capability(
        self,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
    ) -> OSConnectorCapabilityReport:
        active_host = host_platform or detect_host_platform_target()
        roots = self._resolve_roots(root_override)

        # SC-04 boundary check takes priority before any filesystem stat/traversal
        for candidate_root in roots:
            privacy_err = _validate_path_privacy_boundary(candidate_root)
            if privacy_err is not None:
                return OSConnectorCapabilityReport(
                    connector_id=self.connector_id,
                    platform_target_id=self.platform_target_id,
                    platform_scope=self.platform_scope,
                    display_name=self.display_name,
                    status=CapabilityStatus.UNSUPPORTED,
                    error_code=OSConnectorErrorCode.PRIVACY_BOUNDARY_BLOCKED,
                    native_api=self._NATIVE_API,
                    permission_requirement=self._PERMISSION_REQUIREMENT,
                    discovered_roots=(),
                    limitations=(privacy_err,),
                    mock_mode=self._mock_mode,
                )

        if self._mock_mode:
            return OSConnectorCapabilityReport(
                connector_id=self.connector_id,
                platform_target_id=self.platform_target_id,
                platform_scope=self.platform_scope,
                display_name=self.display_name,
                status=CapabilityStatus.MOCK_ONLY,
                error_code=OSConnectorErrorCode.NONE,
                native_api=f"{self._NATIVE_API} (MOCK_ONLY fixtures)",
                permission_requirement="None (in-memory simulation fixtures)",
                discovered_roots=tuple(str(r) for r in roots),
                limitations=self._LIMITATIONS + ("Operating in deterministic MOCK_ONLY simulation mode.",),
                mock_mode=True,
            )

        if active_host != self.platform_target_id and root_override is None:
            return OSConnectorCapabilityReport(
                connector_id=self.connector_id,
                platform_target_id=self.platform_target_id,
                platform_scope=self.platform_scope,
                display_name=self.display_name,
                status=CapabilityStatus.UNSUPPORTED,
                error_code=OSConnectorErrorCode.UNSUPPORTED_HOST,
                native_api=self._NATIVE_API,
                permission_requirement=self._PERMISSION_REQUIREMENT,
                discovered_roots=(),
                limitations=(
                    f"Active host '{active_host.value}' does not match connector target '{self.platform_target_id.value}'.",
                ),
                mock_mode=False,
            )

        readable_roots: List[str] = []
        permission_errors: List[str] = []
        for root in roots:
            try:
                if root.is_dir():
                    # Probe directory readability non-recursively without elevating privileges
                    next(root.iterdir(), None)
                    readable_roots.append(str(root))
            except PermissionError as exc:
                permission_errors.append(f"Permission denied accessing '{root}': {exc}")
            except OSError as exc:
                permission_errors.append(f"OS error probing '{root}': {exc}")

        if not readable_roots:
            err_code = (
                OSConnectorErrorCode.PERMISSION_DENIED
                if permission_errors
                else OSConnectorErrorCode.ROOT_NOT_FOUND
            )
            status = CapabilityStatus.PARTIAL if permission_errors else CapabilityStatus.UNSUPPORTED
            return OSConnectorCapabilityReport(
                connector_id=self.connector_id,
                platform_target_id=self.platform_target_id,
                platform_scope=self.platform_scope,
                display_name=self.display_name,
                status=status,
                error_code=err_code,
                native_api=self._NATIVE_API,
                permission_requirement=self._PERMISSION_REQUIREMENT,
                discovered_roots=(),
                limitations=tuple(permission_errors) if permission_errors else (
                    f"No documentation roots found among: {', '.join(str(r) for r in roots)}",
                ),
                mock_mode=False,
            )

        return OSConnectorCapabilityReport(
            connector_id=self.connector_id,
            platform_target_id=self.platform_target_id,
            platform_scope=self.platform_scope,
            display_name=self.display_name,
            status=CapabilityStatus.PARTIAL if permission_errors else CapabilityStatus.SUPPORTED,
            error_code=OSConnectorErrorCode.PERMISSION_DENIED if permission_errors else OSConnectorErrorCode.NONE,
            native_api=self._NATIVE_API,
            permission_requirement=self._PERMISSION_REQUIREMENT,
            discovered_roots=tuple(readable_roots),
            limitations=self._LIMITATIONS + tuple(permission_errors),
            mock_mode=False,
        )

    def _descriptor_for_file(self, file_path: Path, root_dir: Path) -> Optional[OSDocConnectorSourceDescriptor]:
        ext = file_path.suffix.lower()
        if ext in PROHIBITED_INGESTION_EXTENSIONS:
            return None
        content_format = _FORMAT_BY_EXTENSION.get(ext)
        if content_format is None:
            return None

        privacy_err = _validate_path_privacy_boundary(file_path)
        if privacy_err is not None:
            return None

        rel_posix = file_path.relative_to(root_dir).as_posix()
        is_immutable = _is_immutable_system_doc_path(file_path)
        claimed_trust = (
            KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE
            if is_immutable
            else KnowledgeTrustLevel.USER_APPROVED_WORKSPACE
        )
        source_kind = (
            KnowledgeSourceKind.LOCAL_OS_DOC if is_immutable else KnowledgeSourceKind.WORKSPACE_DOC
        )
        verification = (
            SourceVerificationMethod.READ_ONLY_SYSTEM_VOLUME
            if is_immutable
            else SourceVerificationMethod.OPERATOR_EXPLICIT_CONSENT
        )
        user_consent = not is_immutable

        metadata = DocumentationSourceMetadata(
            source_id=f"{self.connector_id}:{rel_posix}",
            source_uri=str(file_path),
            source_kind=source_kind,
            claimed_trust_level=claimed_trust,
            content_format=content_format,
            publisher_name=self._PUBLISHER_NAME,
            publisher_domain=self._PUBLISHER_DOMAIN,
            product_name=self._PRODUCT_NAME,
            product_version=self._DEFAULT_OS_VERSION,
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint=self._DEFAULT_OS_VERSION,
            verification_method=verification,
            user_consent_granted=user_consent,
            scan_proves_safe=False,
        )
        return OSDocConnectorSourceDescriptor(
            source_id=metadata.source_id,
            metadata=metadata,
            title=file_path.stem,
            local_path=file_path,
            section=file_path.parent.name,
            mock_only=False,
            scan_proves_safe=False,
        )

    def discover_sources(
        self,
        *,
        limit: int = 100,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
    ) -> OSConnectorDiscoveryResult:
        cap = self.probe_capability(host_platform=host_platform, root_override=root_override)
        if cap.status == CapabilityStatus.MOCK_ONLY:
            fixtures = self._build_mock_fixtures()[: max(limit, 0)]
            return OSConnectorDiscoveryResult(
                connector_id=self.connector_id,
                capability=cap,
                sources=fixtures,
                warnings=cap.limitations,
                scan_proves_safe=False,
            )

        if cap.status == CapabilityStatus.UNSUPPORTED or not cap.discovered_roots:
            return OSConnectorDiscoveryResult(
                connector_id=self.connector_id,
                capability=cap,
                sources=(),
                warnings=cap.limitations,
                scan_proves_safe=False,
            )

        descriptors: List[OSDocConnectorSourceDescriptor] = []
        warnings: List[str] = list(cap.limitations)
        cap_limit = max(limit, 0)

        for root_str in cap.discovered_roots:
            root_path = Path(root_str)
            try:
                candidates = sorted(p for p in root_path.rglob("*") if p.is_file() and not p.is_symlink())
            except (PermissionError, OSError) as exc:
                warnings.append(f"Error scanning '{root_path}': {exc}")
                continue

            for file_path in candidates:
                if len(descriptors) >= cap_limit:
                    break
                desc = self._descriptor_for_file(file_path, root_path)
                if desc is not None:
                    descriptors.append(desc)
            if len(descriptors) >= cap_limit:
                break

        return OSConnectorDiscoveryResult(
            connector_id=self.connector_id,
            capability=cap,
            sources=tuple(descriptors),
            warnings=tuple(dict.fromkeys(warnings)),
            scan_proves_safe=False,
        )

    def fetch_document(
        self,
        source_id: str,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        root_override: Optional[Path] = None,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> OSDocFetchOutcome:
        discovery = self.discover_sources(
            limit=500,
            host_platform=host_platform,
            root_override=root_override,
        )
        cap = discovery.capability
        if cap.error_code == OSConnectorErrorCode.PRIVACY_BOUNDARY_BLOCKED:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.PRIVACY_BLOCKED,
                error_message="; ".join(cap.limitations),
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )
        if cap.status == CapabilityStatus.UNSUPPORTED and cap.error_code == OSConnectorErrorCode.UNSUPPORTED_HOST:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.UNSUPPORTED_HOST,
                error_message="; ".join(cap.limitations),
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        target = next((s for s in discovery.sources if s.source_id == source_id), None)
        if target is None:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.NOT_FOUND,
                error_message=f"Source '{source_id}' was not discovered by '{self.connector_id}'.",
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        if target.inline_content is not None:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.FETCHED,
                descriptor=target,
                raw_content=target.inline_content,
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        assert target.local_path is not None
        max_bytes = (policy_config.max_document_bytes if policy_config else self._max_document_bytes)
        privacy_err = _validate_path_privacy_boundary(target.local_path)
        if privacy_err is not None:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.PRIVACY_BLOCKED,
                descriptor=target,
                error_message=privacy_err,
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        try:
            with open(target.local_path, "rb") as fp:
                raw_bytes = fp.read(max_bytes + 1)
        except PermissionError as exc:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.PERMISSION_DENIED,
                descriptor=target,
                error_message=str(exc),
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )
        except OSError as exc:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.NOT_FOUND,
                descriptor=target,
                error_message=str(exc),
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        if len(raw_bytes) > max_bytes:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.SIZE_EXCEEDED,
                descriptor=target,
                error_message=f"Document '{target.local_path}' exceeds {max_bytes} bytes.",
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )
        if b"\x00" in raw_bytes:
            return OSDocFetchOutcome(
                source_id=source_id,
                status=OSDocFetchStatus.BINARY_REJECTED,
                descriptor=target,
                error_message=f"Rejected binary payload containing NUL bytes: '{target.local_path.name}'.",
                can_execute_untrusted=False,
                scan_proves_safe=False,
            )

        return OSDocFetchOutcome(
            source_id=source_id,
            status=OSDocFetchStatus.FETCHED,
            descriptor=target,
            raw_content=raw_bytes.decode("utf-8", errors="replace"),
            can_execute_untrusted=False,
            scan_proves_safe=False,
        )


class MacOSDocumentationConnector(_BaseFilesystemOSConnector):
    """Read-only connector for macOS system manual pages and authoritative Apple references."""

    _NATIVE_API = "APFS Sealed Volume Read + POSIX man/doc scan (no shell)"
    _PERMISSION_REQUIREMENT = "Unprivileged read access to /usr/share/man or /Library/Documentation"
    _DEFAULT_ROOTS = (Path("/usr/share/man"), Path("/Library/Documentation"))
    _PUBLISHER_NAME = "Apple Inc."
    _PUBLISHER_DOMAIN = "developer.apple.com"
    _PRODUCT_NAME = "macOS"
    _DEFAULT_OS_VERSION = "15.x"
    _LIMITATIONS = ("Compressed .gz manpages require non-executing archive decompression in later milestones.",)

    @property
    def connector_id(self) -> str:
        return "os-doc:macos"

    @property
    def platform_target_id(self) -> PlatformTargetId:
        return PlatformTargetId.MACOS_APPLE_SILICON

    @property
    def platform_scope(self) -> DocumentPlatformScope:
        return DocumentPlatformScope.MACOS

    @property
    def display_name(self) -> str:
        return "macOS Authoritative OS Documentation Connector"

    def _build_mock_fixtures(self) -> Tuple[OSDocConnectorSourceDescriptor, ...]:
        m1 = DocumentationSourceMetadata(
            source_id="os-doc:macos:man8/launchd.8",
            source_uri="/usr/share/man/man8/launchd.8",
            source_kind=KnowledgeSourceKind.LOCAL_OS_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.MANPAGE,
            publisher_name=self._PUBLISHER_NAME,
            publisher_domain="",
            product_name="launchd",
            product_version="15.2",
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint=">=14.0",
            verification_method=SourceVerificationMethod.READ_ONLY_SYSTEM_VOLUME,
            scan_proves_safe=False,
        )
        m2 = DocumentationSourceMetadata(
            source_id="os-doc:macos:apple/endpoint-security",
            source_uri="https://developer.apple.com/documentation/endpointsecurity",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name=self._PUBLISHER_NAME,
            publisher_domain="developer.apple.com",
            product_name="EndpointSecurity",
            product_version="15.2",
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint=">=13.0",
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            scan_proves_safe=False,
        )
        return (
            OSDocConnectorSourceDescriptor(
                source_id=m1.source_id,
                metadata=m1,
                title="launchd(8) macOS System Service Manager",
                inline_content="NAME\nlaunchd -- System wide and per-user daemon/agent manager.\nSYNOPSIS\nlaunchd runs non-interactively under PID 1.",
                section="man8",
                mock_only=True,
                scan_proves_safe=False,
            ),
            OSDocConnectorSourceDescriptor(
                source_id=m2.source_id,
                metadata=m2,
                title="Apple EndpointSecurity Framework Overview",
                inline_content="# EndpointSecurity\nMonitor system events for authorization and telemetry with Apple-signed entitlements.",
                section="frameworks",
                mock_only=True,
                scan_proves_safe=False,
            ),
        )


class WindowsDocumentationConnector(_BaseFilesystemOSConnector):
    """Read-only connector for Windows 11 OS documentation, Win32/WDAC specs, and Help files."""

    _NATIVE_API = "Windows Help / System32 Read-Only FS + learn.microsoft.com OS Docs"
    _PERMISSION_REQUIREMENT = "Standard unprivileged read access on Windows host"
    _DEFAULT_ROOTS = (Path("C:/Windows/System32/en-US"),)
    _PUBLISHER_NAME = "Microsoft Corporation"
    _PUBLISHER_DOMAIN = "learn.microsoft.com"
    _PRODUCT_NAME = "Windows 11"
    _DEFAULT_OS_VERSION = "24H2"
    _LIMITATIONS = ("Native NTFS/SystemRoot local help paths are only available on Windows hosts.",)

    @property
    def connector_id(self) -> str:
        return "os-doc:windows"

    @property
    def platform_target_id(self) -> PlatformTargetId:
        return PlatformTargetId.WINDOWS_11_X64

    @property
    def platform_scope(self) -> DocumentPlatformScope:
        return DocumentPlatformScope.WINDOWS

    @property
    def display_name(self) -> str:
        return "Windows 11 OS Documentation Connector"

    def _build_mock_fixtures(self) -> Tuple[OSDocConnectorSourceDescriptor, ...]:
        m1 = DocumentationSourceMetadata(
            source_id="os-doc:windows:wdac-overview",
            source_uri="https://learn.microsoft.com/en-us/windows/security/application-security/application-control/app-control-for-business/appcontrol",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name=self._PUBLISHER_NAME,
            publisher_domain=self._PUBLISHER_DOMAIN,
            product_name="App Control for Business (WDAC)",
            product_version="24H2",
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint="Windows 11 x64",
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            scan_proves_safe=False,
        )
        return (
            OSDocConnectorSourceDescriptor(
                source_id=m1.source_id,
                metadata=m1,
                title="Windows App Control (WDAC) Policy Architecture",
                inline_content="# App Control for Business\nKernel-mode and user-mode code integrity enforcement via signed policies.",
                section="security",
                mock_only=True,
                scan_proves_safe=False,
            ),
        )


class UbuntuDocumentationConnector(_BaseFilesystemOSConnector):
    """Read-only connector for Ubuntu LTS & Linux kernel/manpage documentation."""

    _NATIVE_API = "POSIX read-only /usr/share/man + /usr/share/doc + ubuntu.com/kernel.org"
    _PERMISSION_REQUIREMENT = "Standard unprivileged read access to /usr/share/man and /usr/share/doc"
    _DEFAULT_ROOTS = (Path("/usr/share/man"), Path("/usr/share/doc"))
    _PUBLISHER_NAME = "Canonical / Linux Kernel"
    _PUBLISHER_DOMAIN = "ubuntu.com"
    _PRODUCT_NAME = "Ubuntu LTS"
    _DEFAULT_OS_VERSION = "24.04"
    _LIMITATIONS = ("Linux AppArmor/Landlock kernel ABI docs apply strictly to Linux targets.",)

    @property
    def connector_id(self) -> str:
        return "os-doc:ubuntu"

    @property
    def platform_target_id(self) -> PlatformTargetId:
        return PlatformTargetId.UBUNTU_LTS_X64

    @property
    def platform_scope(self) -> DocumentPlatformScope:
        return DocumentPlatformScope.LINUX

    @property
    def display_name(self) -> str:
        return "Ubuntu LTS / Linux OS Documentation Connector"

    def _build_mock_fixtures(self) -> Tuple[OSDocConnectorSourceDescriptor, ...]:
        m1 = DocumentationSourceMetadata(
            source_id="os-doc:ubuntu:landlock-abi",
            source_uri="https://kernel.org/doc/html/latest/userspace-api/landlock.html",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.HTML_SANITIZED,
            publisher_name="Linux Kernel Documentation",
            publisher_domain="kernel.org",
            product_name="Landlock LSM",
            product_version="6.8",
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint="Linux >= 5.13",
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            scan_proves_safe=False,
        )
        return (
            OSDocConnectorSourceDescriptor(
                source_id=m1.source_id,
                metadata=m1,
                title="Landlock Unprivileged Access Control Manual",
                inline_content="<h1>Landlock LSM</h1><p>Self-sandboxing filesystem and network access control for unprivileged processes.</p>",
                section="userspace-api",
                mock_only=True,
                scan_proves_safe=False,
            ),
        )


class NixOSDocumentationConnector(_BaseFilesystemOSConnector):
    """Read-only connector for NixOS VM declarative generation & manual documentation."""

    _NATIVE_API = "NixOS immutable generation /run/current-system/sw/share/doc + nixos.org"
    _PERMISSION_REQUIREMENT = "Standard unprivileged read access inside NixOS VM guest"
    _DEFAULT_ROOTS = (Path("/run/current-system/sw/share/doc"), Path("/run/current-system/sw/share/man"))
    _PUBLISHER_NAME = "NixOS Foundation"
    _PUBLISHER_DOMAIN = "nixos.org"
    _PRODUCT_NAME = "NixOS"
    _DEFAULT_OS_VERSION = "24.11"
    _LIMITATIONS = ("Local NixOS store documentation paths are present only inside NixOS VMs.",)

    @property
    def connector_id(self) -> str:
        return "os-doc:nixos"

    @property
    def platform_target_id(self) -> PlatformTargetId:
        return PlatformTargetId.NIXOS_VM

    @property
    def platform_scope(self) -> DocumentPlatformScope:
        return DocumentPlatformScope.NIXOS

    @property
    def display_name(self) -> str:
        return "NixOS Declarative OS Documentation Connector"

    def _build_mock_fixtures(self) -> Tuple[OSDocConnectorSourceDescriptor, ...]:
        m1 = DocumentationSourceMetadata(
            source_id="os-doc:nixos:manual-generations",
            source_uri="https://nixos.org/manual/nixos/stable/#sec-changing-config",
            source_kind=KnowledgeSourceKind.REMOTE_VENDOR_DOC,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name=self._PUBLISHER_NAME,
            publisher_domain=self._PUBLISHER_DOMAIN,
            product_name="NixOS System Generations",
            product_version="24.11",
            doc_version="1.0",
            platform_scope=self.platform_scope,
            os_version_constraint="NixOS 24.11 VM",
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            scan_proves_safe=False,
        )
        return (
            OSDocConnectorSourceDescriptor(
                source_id=m1.source_id,
                metadata=m1,
                title="NixOS Declarative Configuration & Atomic Rollbacks",
                inline_content="# NixOS Generations\nDeclarative /etc/nixos/configuration.nix rebuilds produce immutable rollback profiles.",
                section="manual",
                mock_only=True,
                scan_proves_safe=False,
            ),
        )


class OSConnectorStore:
    """SQLite persistence store for OS documentation connectors and sync runs (Migration 0040)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record_capability(self, report: OSConnectorCapabilityReport) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO os_documentation_connectors (
                    connector_id, platform_target_id, platform_scope, display_name,
                    native_api, permission_requirement, capability_status, error_code,
                    mock_mode, probed_at, can_bypass_policy_gate, can_execute_untrusted, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0)
                ON CONFLICT(connector_id) DO UPDATE SET
                    capability_status = excluded.capability_status,
                    error_code = excluded.error_code,
                    mock_mode = excluded.mock_mode,
                    probed_at = excluded.probed_at,
                    can_bypass_policy_gate = 0,
                    can_execute_untrusted = 0,
                    scan_proves_safe = 0;
                """,
                (
                    report.connector_id,
                    report.platform_target_id.value,
                    report.platform_scope.value,
                    report.display_name,
                    report.native_api,
                    report.permission_requirement,
                    report.status.value,
                    report.error_code.value,
                    1 if report.mock_mode else 0,
                    report.probed_at,
                ),
            )

    def record_sync_run(self, summary: OSConnectorSyncSummary) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO os_documentation_sync_runs (
                    run_id, connector_id, platform_target_id, capability_status, error_code,
                    discovered_count, ingested_count, deduplicated_count, updated_count,
                    quarantined_count, rejected_count, mock_mode, started_at, completed_at,
                    can_bypass_policy_gate, can_execute_untrusted, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0);
                """,
                (
                    summary.run_id,
                    summary.connector_id,
                    summary.platform_target_id.value,
                    summary.capability_status.value,
                    summary.error_code.value,
                    summary.discovered_count,
                    summary.ingested_count,
                    summary.deduplicated_count,
                    summary.updated_count,
                    summary.quarantined_count,
                    summary.rejected_count,
                    1 if summary.mock_mode else 0,
                    summary.started_at,
                    summary.completed_at,
                ),
            )

    def list_connector_status_view(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM v_os_documentation_connector_status ORDER BY connector_id;").fetchall()
        return [dict(r) for r in rows]


class OSDocumentationConnectorRegistry:
    """Central registry coordinating platform OS documentation connectors across the support matrix."""

    def __init__(self, connectors: Optional[Sequence[OSDocumentationConnector]] = None) -> None:
        self._by_id: Dict[str, OSDocumentationConnector] = {}
        self._by_platform: Dict[PlatformTargetId, OSDocumentationConnector] = {}
        if connectors:
            for conn in connectors:
                self.register(conn)

    @classmethod
    def create_default(cls, *, mock_mode: bool = False) -> "OSDocumentationConnectorRegistry":
        return cls(
            [
                MacOSDocumentationConnector(mock_mode=mock_mode),
                WindowsDocumentationConnector(mock_mode=mock_mode),
                UbuntuDocumentationConnector(mock_mode=mock_mode),
                NixOSDocumentationConnector(mock_mode=mock_mode),
            ]
        )

    def register(self, connector: OSDocumentationConnector) -> None:
        self._by_id[connector.connector_id] = connector
        self._by_platform[connector.platform_target_id] = connector

    def get(self, connector_id: str) -> OSDocumentationConnector:
        if connector_id not in self._by_id:
            raise KeyError(f"Unknown OS documentation connector '{connector_id}'.")
        return self._by_id[connector_id]

    def get_for_platform(self, platform_target_id: PlatformTargetId) -> OSDocumentationConnector:
        if platform_target_id not in self._by_platform:
            raise KeyError(f"No OS documentation connector registered for '{platform_target_id.value}'.")
        return self._by_platform[platform_target_id]

    def list_connectors(self) -> List[OSDocumentationConnector]:
        return [self._by_id[k] for k in sorted(self._by_id)]

    def probe_all(
        self,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        store: Optional[OSConnectorStore] = None,
    ) -> List[OSConnectorCapabilityReport]:
        reports = [conn.probe_capability(host_platform=host_platform) for conn in self.list_connectors()]
        if store is not None:
            for report in reports:
                store.record_capability(report)
        return reports

    def sync_all(
        self,
        ingestor: DocumentationIngestor,
        *,
        limit_per_connector: int = 25,
        host_platform: Optional[PlatformTargetId] = None,
        store: Optional[OSConnectorStore] = None,
    ) -> List[OSConnectorSyncSummary]:
        return [
            conn.sync_into_ingestor(
                ingestor,
                limit=limit_per_connector,
                host_platform=host_platform,
                store=store,
            )
            for conn in self.list_connectors()
        ]
