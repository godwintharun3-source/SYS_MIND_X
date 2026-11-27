"""Software and developer documentation source registry (Day 115 / ENG-11).

Maintains a strongly typed, privacy- and ownership-segregated registry of programming
languages, package managers, SDKs, database engines, and explicitly consented local
workspace documentation, routed strictly through Day 111/112 policy-gated ingestion.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse
import uuid

from system_mind.applications.usage_privacy import validate_usage_path_boundary
from system_mind.core.types import ComponentOwnership
from system_mind.knowledge.ingestion import (
    DocumentationIngestionResult,
    DocumentationIngestor,
    DocumentationSourceMetadata,
    DocumentIngestionStatus,
    DocumentPlatformScope,
)
from system_mind.knowledge.trust_policy import (
    ALLOWED_OS_OR_VENDOR_DOMAINS,
    PROHIBITED_INGESTION_EXTENSIONS,
    KnowledgeContentFormat,
    KnowledgeSourceKind,
    KnowledgeTrustLevel,
    KnowledgeTrustPolicyConfig,
    SourceVerificationMethod,
)

EXTENDED_SOFTWARE_DEVELOPER_DOMAINS = frozenset(
    {
        "nodejs.org",
        "typescriptlang.org",
        "go.dev",
        "tauri.app",
        "v2.tauri.app",
        "sqlite.org",
        "react.dev",
        "docs.docker.com",
        "docs.pytest.org",
        "git-scm.com",
    }
)


class DeveloperEcosystem(str, Enum):
    """Software runtime, toolchain, or developer platform ecosystem."""

    PYTHON_PYPI = "PYTHON_PYPI"
    RUST_CARGO = "RUST_CARGO"
    NODE_TYPESCRIPT = "NODE_TYPESCRIPT"
    HOMEBREW = "HOMEBREW"
    APPLE_XCODE_SWIFT = "APPLE_XCODE_SWIFT"
    TAURI_WEBVIEW = "TAURI_WEBVIEW"
    SQLITE = "SQLITE"
    CONTAINER_SANDBOX = "CONTAINER_SANDBOX"
    GENERAL_SYSTEM = "GENERAL_SYSTEM"


class SoftwareDocCategory(str, Enum):
    """Documentation functional category in software/developer registry."""

    LANGUAGE_RUNTIME = "LANGUAGE_RUNTIME"
    PACKAGE_MANAGER = "PACKAGE_MANAGER"
    BUILD_TOOLCHAIN = "BUILD_TOOLCHAIN"
    FRAMEWORK_SDK = "FRAMEWORK_SDK"
    LOCAL_WORKSPACE_DOC = "LOCAL_WORKSPACE_DOC"
    SYSTEM_DEV_SDK = "SYSTEM_DEV_SDK"
    DATABASE_ENGINE = "DATABASE_ENGINE"


def _check_prohibited_name_or_ext(raw_path: str) -> None:
    stripped = raw_path.strip()
    basename = os.path.basename(stripped.rstrip("/\\")).lower()
    _, ext = os.path.splitext(stripped.lower())
    if ext in PROHIBITED_INGESTION_EXTENSIONS or basename in PROHIBITED_INGESTION_EXTENSIONS or basename.startswith(".env"):
        raise ValueError(f"Prohibited executable/credential extension or filename '{basename or ext}' in '{raw_path}'.")


def _validate_doc_uri_and_path(source_uri: str, local_file_path: Optional[Path]) -> None:
    """Reject insecure HTTP, prohibited extensions/dotfiles, and SC-04 personal directories before use."""
    parsed = urlparse(source_uri.strip())
    scheme = parsed.scheme.lower()
    if scheme == "http":
        raise ValueError("Insecure HTTP URI rejected: software/developer docs require HTTPS or consented local paths.")

    target_for_ext = parsed.path if scheme in ("http", "https", "file") else source_uri
    _check_prohibited_name_or_ext(target_for_ext)

    if scheme in ("", "file"):
        local_str = parsed.path if scheme == "file" else source_uri
        _, local_ext = os.path.splitext(local_str.lower())
        validate_str = str(Path(local_str).parent) if local_ext == ".txt" else local_str
        validate_usage_path_boundary(validate_str)

    if local_file_path is not None:
        raw = str(local_file_path)
        _check_prohibited_name_or_ext(raw)
        _, path_ext = os.path.splitext(raw.lower())
        validate_str = str(local_file_path.parent) if path_ext == ".txt" else raw
        validate_usage_path_boundary(validate_str)


@dataclass(frozen=True)
class SoftwareDeveloperSourceSpec:
    """Strongly typed descriptor for a software or developer documentation source."""

    source_id: str
    ecosystem: DeveloperEcosystem
    category: SoftwareDocCategory
    package_or_tool_name: str
    source_uri: str
    content_format: KnowledgeContentFormat
    claimed_trust_level: KnowledgeTrustLevel
    verification_method: SourceVerificationMethod
    ownership_class: ComponentOwnership = ComponentOwnership.USER_MANAGED
    is_excluded_from_autonomous_updates: bool = True
    version_constraint: str = ""
    doc_version: str = "1.0"
    platform_scope: DocumentPlatformScope = DocumentPlatformScope.CROSS_PLATFORM
    publisher_name: str = ""
    publisher_domain: str = ""
    user_consent_granted: bool = False
    freshness_ttl_hours: int = 336
    title: str = ""
    local_file_path: Optional[Path] = None
    mock_body: str = ""
    mock_only: bool = False
    can_install_or_modify_packages: bool = False  # Charter SC-02
    can_execute_samples: bool = False  # Charter SC-01 / NG-04
    can_bypass_policy_gate: bool = False  # Charter SC-02
    scan_proves_safe: bool = False  # Charter SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.can_install_or_modify_packages is not False:
            raise ValueError("Invariant Violation (SC-02): can_install_or_modify_packages must be False.")
        if self.can_execute_samples is not False:
            raise ValueError("Invariant Violation (SC-01/NG-04): can_execute_samples must be False.")
        if (
            self.ownership_class in (ComponentOwnership.USER_MANAGED, ComponentOwnership.VENDOR_MANAGED)
            and self.is_excluded_from_autonomous_updates is not True
        ):
            raise ValueError(
                "Invariant Violation (SC-02): USER_MANAGED and VENDOR_MANAGED developer tools "
                "must have is_excluded_from_autonomous_updates=True."
            )
        if not self.source_id.strip() or not self.package_or_tool_name.strip() or not self.source_uri.strip():
            raise ValueError("source_id, package_or_tool_name, and source_uri must be non-empty.")
        if self.freshness_ttl_hours <= 0:
            raise ValueError("freshness_ttl_hours must be positive.")
        if self.category == SoftwareDocCategory.LOCAL_WORKSPACE_DOC and not self.user_consent_granted:
            raise ValueError(
                "Invariant Violation (SC-04): LOCAL_WORKSPACE_DOC requires explicit user_consent_granted=True."
            )
        _validate_doc_uri_and_path(self.source_uri, self.local_file_path)

    def to_ingestion_metadata(self) -> DocumentationSourceMetadata:
        parsed = urlparse(self.source_uri.strip())
        scheme = parsed.scheme.lower()
        if self.category == SoftwareDocCategory.LOCAL_WORKSPACE_DOC or scheme in ("", "file"):
            kind = KnowledgeSourceKind.WORKSPACE_DOC
        elif self.claimed_trust_level == KnowledgeTrustLevel.LOCAL_SYSTEM_MIND_SCHEMA:
            kind = KnowledgeSourceKind.INTERNAL_SCHEMA
        else:
            kind = KnowledgeSourceKind.REMOTE_VENDOR_DOC

        return DocumentationSourceMetadata(
            source_id=self.source_id,
            source_uri=self.source_uri,
            source_kind=kind,
            claimed_trust_level=self.claimed_trust_level,
            content_format=self.content_format,
            publisher_name=self.publisher_name,
            publisher_domain=self.publisher_domain or (parsed.hostname or ""),
            product_name=self.package_or_tool_name,
            product_version=self.version_constraint,
            doc_version=self.doc_version,
            platform_scope=self.platform_scope,
            os_version_constraint=self.ecosystem.value,
            verification_method=self.verification_method,
            user_consent_granted=self.user_consent_granted,
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class SoftwareDeveloperSyncSummary:
    """Summary of syncing software & developer documentation sources via DocumentationIngestor."""

    total_attempted: int
    ingested_count: int
    deduplicated_count: int
    updated_count: int
    quarantined_count: int
    rejected_count: int
    results: Tuple[DocumentationIngestionResult, ...] = ()
    can_install_or_modify_packages: bool = False
    can_execute_samples: bool = False
    can_bypass_policy_gate: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.can_install_or_modify_packages is not False:
            raise ValueError("Invariant Violation (SC-02): can_install_or_modify_packages must be False.")
        if self.can_execute_samples is not False:
            raise ValueError("Invariant Violation (SC-01/NG-04): can_execute_samples must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_attempted": self.total_attempted,
            "ingested_count": self.ingested_count,
            "deduplicated_count": self.deduplicated_count,
            "updated_count": self.updated_count,
            "quarantined_count": self.quarantined_count,
            "rejected_count": self.rejected_count,
            "can_install_or_modify_packages": self.can_install_or_modify_packages,
            "can_execute_samples": self.can_execute_samples,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "scan_proves_safe": self.scan_proves_safe,
        }


def _default_software_developer_specs(
    *, include_extended_dev: bool = False
) -> Tuple[SoftwareDeveloperSourceSpec, ...]:
    core_specs: List[SoftwareDeveloperSourceSpec] = [
        SoftwareDeveloperSourceSpec(
            source_id="sw-dev:python:stdlib-3.12",
            ecosystem=DeveloperEcosystem.PYTHON_PYPI,
            category=SoftwareDocCategory.LANGUAGE_RUNTIME,
            package_or_tool_name="Python",
            version_constraint="3.12",
            doc_version="3.12.6",
            platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
            ownership_class=ComponentOwnership.USER_MANAGED,
            is_excluded_from_autonomous_updates=True,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://docs.python.org/3.12/library/sqlite3.html",
            content_format=KnowledgeContentFormat.HTML_SANITIZED,
            publisher_name="Python Software Foundation",
            publisher_domain="docs.python.org",
            title="Python 3.12 Standard Library Reference",
            mock_body="<h1>Python 3.12</h1><p>sqlite3 DB-API 2.0 interface and parameterized query bindings.</p>",
            mock_only=True,
        ),
        SoftwareDeveloperSourceSpec(
            source_id="sw-dev:rust:cargo-book",
            ecosystem=DeveloperEcosystem.RUST_CARGO,
            category=SoftwareDocCategory.BUILD_TOOLCHAIN,
            package_or_tool_name="cargo",
            version_constraint="1.8x",
            doc_version="2025.1",
            platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
            ownership_class=ComponentOwnership.USER_MANAGED,
            is_excluded_from_autonomous_updates=True,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://doc.rust-lang.org/cargo/reference/manifest.html",
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name="The Rust Project Developers",
            publisher_domain="doc.rust-lang.org",
            title="Cargo Manifest & Workspace Lockfile Reference",
            mock_body="# Cargo Manifest\nDeterministic Cargo.lock resolution and workspace member isolation.",
            mock_only=True,
        ),
        SoftwareDeveloperSourceSpec(
            source_id="sw-dev:homebrew:formulae-index",
            ecosystem=DeveloperEcosystem.HOMEBREW,
            category=SoftwareDocCategory.PACKAGE_MANAGER,
            package_or_tool_name="homebrew",
            version_constraint="4.x",
            doc_version="1.0",
            platform_scope=DocumentPlatformScope.MACOS,
            ownership_class=ComponentOwnership.USER_MANAGED,
            is_excluded_from_autonomous_updates=True,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://formulae.brew.sh/docs/api/",
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name="Homebrew Project",
            publisher_domain="formulae.brew.sh",
            title="Homebrew JSON Formulae Metadata API (Read-Only)",
            mock_body="# Homebrew API\nRead-only formulae metadata schema; never auto-upgrades user packages.",
            mock_only=True,
        ),
        SoftwareDeveloperSourceSpec(
            source_id="sw-dev:apple:swift-foundation",
            ecosystem=DeveloperEcosystem.APPLE_XCODE_SWIFT,
            category=SoftwareDocCategory.SYSTEM_DEV_SDK,
            package_or_tool_name="Swift Foundation",
            version_constraint="macOS 15 SDK",
            doc_version="1.0",
            platform_scope=DocumentPlatformScope.MACOS,
            ownership_class=ComponentOwnership.VENDOR_MANAGED,
            is_excluded_from_autonomous_updates=True,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://developer.apple.com/documentation/foundation",
            content_format=KnowledgeContentFormat.MARKDOWN,
            publisher_name="Apple Inc.",
            publisher_domain="developer.apple.com",
            title="Apple Foundation & Code Signing Framework Documentation",
            mock_body="# Apple Foundation\nProcessInfo, FileManager, and macOS SDK bundle inspection APIs.",
            mock_only=True,
        ),
    ]
    if include_extended_dev:
        core_specs.extend(
            [
                SoftwareDeveloperSourceSpec(
                    source_id="sw-dev:nodejs:test-runner",
                    ecosystem=DeveloperEcosystem.NODE_TYPESCRIPT,
                    category=SoftwareDocCategory.LANGUAGE_RUNTIME,
                    package_or_tool_name="node",
                    version_constraint=">=22.0",
                    doc_version="22.x",
                    platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
                    ownership_class=ComponentOwnership.USER_MANAGED,
                    is_excluded_from_autonomous_updates=True,
                    claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                    verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                    source_uri="https://nodejs.org/api/test.html",
                    content_format=KnowledgeContentFormat.HTML_SANITIZED,
                    publisher_name="OpenJS Foundation",
                    publisher_domain="nodejs.org",
                    title="Node.js 22 Native Test Runner & Type Stripping",
                    mock_body="<h1>Node.js Test Runner</h1><p>Native TypeScript execution via --experimental-strip-types.</p>",
                    mock_only=True,
                ),
                SoftwareDeveloperSourceSpec(
                    source_id="sw-dev:tauri:security-capabilities",
                    ecosystem=DeveloperEcosystem.TAURI_WEBVIEW,
                    category=SoftwareDocCategory.FRAMEWORK_SDK,
                    package_or_tool_name="tauri",
                    version_constraint="2.x",
                    doc_version="2.0",
                    platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
                    ownership_class=ComponentOwnership.USER_MANAGED,
                    is_excluded_from_autonomous_updates=True,
                    claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                    verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                    source_uri="https://v2.tauri.app/security/",
                    content_format=KnowledgeContentFormat.MARKDOWN,
                    publisher_name="Tauri Programme",
                    publisher_domain="v2.tauri.app",
                    title="Tauri v2 Security & Capability ACL Reference",
                    mock_body="# Tauri Security\nCapability-scoped IPC boundaries isolating webview presentation from Rust core.",
                    mock_only=True,
                ),
            ]
        )
    return tuple(core_specs)


class SoftwareDeveloperRegistryStore:
    """SQLite persistence layer for software/developer doc sources & sync logs (Migration 0042)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_source(
        self,
        spec: SoftwareDeveloperSourceSpec,
        *,
        last_synced_doc_id: Optional[str] = None,
        last_sync_status: str = "REGISTERED",
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO software_developer_doc_sources (
                    source_id, ecosystem, category, package_or_tool_name,
                    version_constraint, doc_version, platform_scope, ownership_class,
                    is_excluded_from_autonomous_updates, claimed_trust_level,
                    verification_method, source_uri, content_format,
                    publisher_name, publisher_domain, user_consent_granted,
                    freshness_ttl_hours, title, mock_only,
                    last_synced_doc_id, last_sync_status, registered_at, updated_at,
                    can_install_or_modify_packages, can_execute_samples,
                    can_bypass_policy_gate, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0)
                ON CONFLICT(source_id) DO UPDATE SET
                    version_constraint = excluded.version_constraint,
                    doc_version = excluded.doc_version,
                    last_synced_doc_id = COALESCE(excluded.last_synced_doc_id, software_developer_doc_sources.last_synced_doc_id),
                    last_sync_status = excluded.last_sync_status,
                    updated_at = excluded.updated_at,
                    can_install_or_modify_packages = 0,
                    can_execute_samples = 0,
                    can_bypass_policy_gate = 0,
                    scan_proves_safe = 0;
                """,
                (
                    spec.source_id,
                    spec.ecosystem.value,
                    spec.category.value,
                    spec.package_or_tool_name,
                    spec.version_constraint,
                    spec.doc_version,
                    spec.platform_scope.value,
                    spec.ownership_class.value,
                    1 if spec.is_excluded_from_autonomous_updates else 0,
                    spec.claimed_trust_level.value,
                    spec.verification_method.value,
                    spec.source_uri,
                    spec.content_format.value,
                    spec.publisher_name,
                    spec.publisher_domain,
                    1 if spec.user_consent_granted else 0,
                    spec.freshness_ttl_hours,
                    spec.title or spec.package_or_tool_name,
                    1 if spec.mock_only else 0,
                    last_synced_doc_id,
                    last_sync_status,
                    now_iso,
                    now_iso,
                ),
            )

    def record_sync_event(self, source_id: str, result: DocumentationIngestionResult) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        doc_id = result.document.doc_id if result.document else None
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO software_developer_sync_events (
                    event_id, source_id, decision_id, doc_id,
                    ingestion_status, warnings_json, synced_at, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    f"swsync:{uuid.uuid4().hex[:16]}",
                    source_id,
                    result.policy_decision.decision_id,
                    doc_id,
                    result.status.value,
                    json.dumps(list(result.warnings)),
                    now_iso,
                ),
            )
            self._conn.execute(
                """
                UPDATE software_developer_doc_sources
                SET last_synced_doc_id = COALESCE(?, last_synced_doc_id),
                    last_sync_status = ?,
                    updated_at = ?
                WHERE source_id = ?;
                """,
                (doc_id, result.status.value, now_iso, source_id),
            )

    def list_registry_view(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM v_software_developer_doc_registry ORDER BY source_id;"
        ).fetchall()
        return [dict(r) for r in rows]


class SoftwareDeveloperDocRegistry:
    """In-memory + SQLite-backed registry for software and developer documentation sources."""

    def __init__(
        self,
        specs: Optional[Sequence[SoftwareDeveloperSourceSpec]] = None,
        *,
        allow_extended_dev_domains: bool = False,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> None:
        self._entries: Dict[str, SoftwareDeveloperSourceSpec] = {}
        self._allow_extended_dev_domains = allow_extended_dev_domains
        if policy_config is not None:
            self._policy_config = policy_config
        elif allow_extended_dev_domains:
            self._policy_config = KnowledgeTrustPolicyConfig(
                allowed_remote_domains=ALLOWED_OS_OR_VENDOR_DOMAINS | EXTENDED_SOFTWARE_DEVELOPER_DOMAINS,
            )
        else:
            self._policy_config = KnowledgeTrustPolicyConfig()

        if specs:
            for item in specs:
                self.register(item)

    @property
    def policy_config(self) -> KnowledgeTrustPolicyConfig:
        return self._policy_config

    @classmethod
    def create_default(
        cls,
        *,
        allow_extended_dev_domains: bool = False,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> "SoftwareDeveloperDocRegistry":
        specs = _default_software_developer_specs(include_extended_dev=allow_extended_dev_domains)
        return cls(
            specs=specs,
            allow_extended_dev_domains=allow_extended_dev_domains,
            policy_config=policy_config,
        )

    def register(self, spec: SoftwareDeveloperSourceSpec) -> None:
        _validate_doc_uri_and_path(spec.source_uri, spec.local_file_path)
        self._entries[spec.source_id] = spec

    def register_workspace_doc(
        self,
        *,
        source_id: str,
        tool_or_project_name: str,
        file_path: Path,
        content_format: KnowledgeContentFormat = KnowledgeContentFormat.MARKDOWN,
        ecosystem: DeveloperEcosystem = DeveloperEcosystem.GENERAL_SYSTEM,
        doc_version: str = "1.0",
        title: str = "",
        user_consent_granted: bool = False,
    ) -> SoftwareDeveloperSourceSpec:
        """Register a local developer workspace doc only after explicit consent & SC-04 boundary check."""
        spec = SoftwareDeveloperSourceSpec(
            source_id=source_id,
            ecosystem=ecosystem,
            category=SoftwareDocCategory.LOCAL_WORKSPACE_DOC,
            package_or_tool_name=tool_or_project_name,
            source_uri=str(file_path),
            content_format=content_format,
            claimed_trust_level=KnowledgeTrustLevel.USER_APPROVED_WORKSPACE,
            verification_method=SourceVerificationMethod.OPERATOR_EXPLICIT_CONSENT,
            ownership_class=ComponentOwnership.USER_MANAGED,
            is_excluded_from_autonomous_updates=True,
            doc_version=doc_version,
            publisher_name="Workspace Operator",
            user_consent_granted=user_consent_granted,
            title=title or file_path.stem,
            local_file_path=file_path,
        )
        self.register(spec)
        return spec

    def get(self, source_id: str) -> SoftwareDeveloperSourceSpec:
        if source_id not in self._entries:
            raise KeyError(f"Unknown software/developer source '{source_id}'.")
        return self._entries[source_id]

    def list_sources(
        self,
        *,
        ecosystem: Optional[DeveloperEcosystem] = None,
        category: Optional[SoftwareDocCategory] = None,
        ownership_class: Optional[ComponentOwnership] = None,
        platform_scope: Optional[DocumentPlatformScope] = None,
    ) -> List[SoftwareDeveloperSourceSpec]:
        out: List[SoftwareDeveloperSourceSpec] = []
        for key in sorted(self._entries):
            item = self._entries[key]
            if ecosystem is not None and item.ecosystem != ecosystem:
                continue
            if category is not None and item.category != category:
                continue
            if ownership_class is not None and item.ownership_class != ownership_class:
                continue
            if platform_scope is not None and item.platform_scope not in (
                platform_scope,
                DocumentPlatformScope.CROSS_PLATFORM,
            ):
                continue
            out.append(item)
        return out

    def sync_source(
        self,
        source_id: str,
        ingestor: DocumentationIngestor,
        *,
        body_override: Optional[str] = None,
        store: Optional[SoftwareDeveloperRegistryStore] = None,
    ) -> DocumentationIngestionResult:
        spec = self.get(source_id)
        if store is not None:
            store.upsert_source(spec)

        meta = spec.to_ingestion_metadata()
        resolved_title = spec.title or spec.package_or_tool_name
        if spec.local_file_path is not None and body_override is None:
            result = ingestor.ingest_local_file(meta, spec.local_file_path, title=resolved_title)
        else:
            body = body_override if body_override is not None else spec.mock_body
            if not body.strip():
                raise ValueError(f"Software/developer source '{source_id}' requires non-empty content.")
            result = ingestor.ingest_text(meta, body, title=resolved_title)

        if store is not None:
            store.record_sync_event(spec.source_id, result)
        return result

    def sync_all(
        self,
        ingestor: DocumentationIngestor,
        *,
        store: Optional[SoftwareDeveloperRegistryStore] = None,
    ) -> SoftwareDeveloperSyncSummary:
        results: List[DocumentationIngestionResult] = []
        ingested = deduplicated = updated = quarantined = rejected = 0

        for spec in self.list_sources():
            if spec.local_file_path is None and not spec.mock_body.strip():
                continue
            res = self.sync_source(spec.source_id, ingestor, store=store)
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

        return SoftwareDeveloperSyncSummary(
            total_attempted=len(results),
            ingested_count=ingested,
            deduplicated_count=deduplicated,
            updated_count=updated,
            quarantined_count=quarantined,
            rejected_count=rejected,
            results=tuple(results),
            can_install_or_modify_packages=False,
            can_execute_samples=False,
            can_bypass_policy_gate=False,
            scan_proves_safe=False,
        )
