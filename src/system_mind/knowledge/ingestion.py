"""Documentation ingestion pipeline with source provenance and version lineage (Day 112 / ENG-11)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid

from system_mind.knowledge.trust_policy import (
    IngestionPolicyDecision,
    IngestionPolicyViolationCode,
    IngestionVerdict,
    KnowledgeContentFormat,
    KnowledgeIngestionPolicyEngine,
    KnowledgeSourceCandidate,
    KnowledgeSourceKind,
    KnowledgeTrustLevel,
    KnowledgeTrustPolicyConfig,
    KnowledgeTrustPolicyStore,
    SourceVerificationMethod,
)
from system_mind.security.threat_model import TrustZone


class DocumentPlatformScope(str, Enum):
    """Target platform applicability of an ingested documentation artifact."""

    CROSS_PLATFORM = "CROSS_PLATFORM"
    MACOS = "MACOS"
    WINDOWS = "WINDOWS"
    LINUX = "LINUX"
    NIXOS = "NIXOS"


class DocumentIngestionStatus(str, Enum):
    """Outcome state of a documentation ingestion request."""

    INGESTED = "INGESTED"
    DEDUPLICATED = "DEDUPLICATED"
    VERSION_UPDATED = "VERSION_UPDATED"
    QUARANTINED = "QUARANTINED"
    REJECTED = "REJECTED"


class _SafeHtmlTextExtractor(HTMLParser):
    """Pure-Python HTML text extractor discarding script and style element payloads."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []
        self.tags_stripped = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags_stripped += 1
        if tag.lower() in ("script", "style", "noscript", "iframe", "object", "embed"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "noscript", "iframe", "object", "embed") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag.lower() in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "pre", "tr"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        lines = [line.strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def sanitize_html_to_text(html_content: str) -> Tuple[str, int]:
    """Strip HTML tags and executable script/style blocks into normalized plain text."""
    extractor = _SafeHtmlTextExtractor()
    extractor.feed(html_content)
    extractor.close()
    return extractor.get_text(), extractor.tags_stripped


@dataclass(frozen=True)
class DocumentationSourceMetadata:
    """Strongly typed provenance and version metadata for an ingested document."""

    source_id: str
    source_uri: str
    source_kind: KnowledgeSourceKind
    claimed_trust_level: KnowledgeTrustLevel
    content_format: KnowledgeContentFormat
    publisher_name: str = ""
    publisher_domain: str = ""
    product_name: str = ""
    product_version: str = ""
    doc_version: str = "1.0"
    platform_scope: DocumentPlatformScope = DocumentPlatformScope.CROSS_PLATFORM
    os_version_constraint: str = ""
    verification_method: SourceVerificationMethod = SourceVerificationMethod.NONE
    language: str = "en"
    user_consent_granted: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if not self.source_id or not self.source_id.strip():
            raise ValueError("source_id cannot be empty.")
        if not self.source_uri or not self.source_uri.strip():
            raise ValueError("source_uri cannot be empty.")


@dataclass(frozen=True)
class IngestedDocumentRecord:
    """Cataloged documentation record persisted with verified trust and version lineage."""

    doc_id: str
    source_id: str
    current_version_id: str
    decision_id: str
    source_uri: str
    source_kind: KnowledgeSourceKind
    title: str
    publisher_name: str
    publisher_domain: str
    product_name: str
    product_version: str
    doc_version: str
    platform_scope: DocumentPlatformScope
    os_version_constraint: str
    effective_trust_level: KnowledgeTrustLevel
    trust_zone: TrustZone
    content_format: KnowledgeContentFormat
    language: str
    content_sha256: str
    byte_size: int
    word_count: int
    sanitized_body: str
    ingestion_status: DocumentIngestionStatus
    can_ground_planner: bool
    quarantined: bool
    ingested_at: str
    updated_at: str
    published_at: Optional[str] = None
    expires_at: Optional[str] = None
    can_bypass_policy_gate: bool = False
    is_executable: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.is_executable is not False:
            raise ValueError("Invariant Violation (NG-04): is_executable must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "source_id": self.source_id,
            "current_version_id": self.current_version_id,
            "decision_id": self.decision_id,
            "source_uri": self.source_uri,
            "source_kind": self.source_kind.value,
            "title": self.title,
            "publisher_name": self.publisher_name,
            "publisher_domain": self.publisher_domain,
            "product_name": self.product_name,
            "product_version": self.product_version,
            "doc_version": self.doc_version,
            "platform_scope": self.platform_scope.value,
            "os_version_constraint": self.os_version_constraint,
            "effective_trust_level": self.effective_trust_level.value,
            "trust_zone": self.trust_zone.value,
            "content_format": self.content_format.value,
            "language": self.language,
            "content_sha256": self.content_sha256,
            "byte_size": self.byte_size,
            "word_count": self.word_count,
            "sanitized_body": self.sanitized_body,
            "ingestion_status": self.ingestion_status.value,
            "can_ground_planner": self.can_ground_planner,
            "quarantined": self.quarantined,
            "published_at": self.published_at,
            "expires_at": self.expires_at,
            "ingested_at": self.ingested_at,
            "updated_at": self.updated_at,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "is_executable": self.is_executable,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class DocumentVersionRecord:
    """Immutable historical snapshot of a document version."""

    version_id: str
    doc_id: str
    source_id: str
    decision_id: str
    product_version: str
    doc_version: str
    content_sha256: str
    supersedes_version_id: Optional[str]
    byte_size: int
    word_count: int
    recorded_at: str
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version_id": self.version_id,
            "doc_id": self.doc_id,
            "source_id": self.source_id,
            "decision_id": self.decision_id,
            "product_version": self.product_version,
            "doc_version": self.doc_version,
            "content_sha256": self.content_sha256,
            "supersedes_version_id": self.supersedes_version_id,
            "byte_size": self.byte_size,
            "word_count": self.word_count,
            "recorded_at": self.recorded_at,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class DocumentationIngestionResult:
    """Complete typed response returned after ingesting a documentation payload."""

    status: DocumentIngestionStatus
    policy_decision: IngestionPolicyDecision
    document: Optional[IngestedDocumentRecord] = None
    version_record: Optional[DocumentVersionRecord] = None
    deduplicated: bool = False
    html_tags_stripped: int = 0
    warnings: Tuple[str, ...] = field(default_factory=tuple)
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "deduplicated": self.deduplicated,
            "html_tags_stripped": self.html_tags_stripped,
            "warnings": list(self.warnings),
            "policy_decision": self.policy_decision.to_dict(),
            "document": self.document.to_dict() if self.document else None,
            "version_record": self.version_record.to_dict() if self.version_record else None,
            "scan_proves_safe": self.scan_proves_safe,
        }


class DocumentationIngestor:
    """Coordinates policy-gated, provenance-preserving, versioned documentation ingestion."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> None:
        self._conn = conn
        self._config = policy_config or KnowledgeTrustPolicyConfig()
        self._policy_store = KnowledgeTrustPolicyStore(conn)
        self._policy_store.seed_default_tiers()

    @staticmethod
    def _row_to_document(row: sqlite3.Row) -> IngestedDocumentRecord:
        return IngestedDocumentRecord(
            doc_id=row["doc_id"],
            source_id=row["source_id"],
            current_version_id=row["current_version_id"],
            decision_id=row["decision_id"],
            source_uri=row["source_uri"],
            source_kind=KnowledgeSourceKind(row["source_kind"]),
            title=row["title"],
            publisher_name=row["publisher_name"],
            publisher_domain=row["publisher_domain"],
            product_name=row["product_name"],
            product_version=row["product_version"],
            doc_version=row["doc_version"],
            platform_scope=DocumentPlatformScope(row["platform_scope"]),
            os_version_constraint=row["os_version_constraint"],
            effective_trust_level=KnowledgeTrustLevel(row["effective_trust_level"]),
            trust_zone=TrustZone(row["trust_zone"]),
            content_format=KnowledgeContentFormat(row["content_format"]),
            language=row["language"],
            content_sha256=row["content_sha256"],
            byte_size=int(row["byte_size"]),
            word_count=int(row["word_count"]),
            sanitized_body=row["sanitized_body"],
            ingestion_status=DocumentIngestionStatus(row["ingestion_status"]),
            can_ground_planner=bool(row["can_ground_planner"]),
            quarantined=bool(row["quarantined"]),
            published_at=row["published_at"],
            expires_at=row["expires_at"],
            ingested_at=row["ingested_at"],
            updated_at=row["updated_at"],
            can_bypass_policy_gate=False,
            is_executable=False,
            scan_proves_safe=False,
        )

    @staticmethod
    def _row_to_version(row: sqlite3.Row) -> DocumentVersionRecord:
        return DocumentVersionRecord(
            version_id=row["version_id"],
            doc_id=row["doc_id"],
            source_id=row["source_id"],
            decision_id=row["decision_id"],
            product_version=row["product_version"],
            doc_version=row["doc_version"],
            content_sha256=row["content_sha256"],
            supersedes_version_id=row["supersedes_version_id"],
            byte_size=int(row["byte_size"]),
            word_count=int(row["word_count"]),
            recorded_at=row["recorded_at"],
            scan_proves_safe=False,
        )

    def ingest_text(
        self,
        metadata: DocumentationSourceMetadata,
        raw_content: str,
        *,
        title: str = "",
        published_at: Optional[str] = None,
        expires_at: Optional[str] = None,
    ) -> DocumentationIngestionResult:
        """Validate, sanitize, deduplicate, version, and persist a documentation string."""
        raw_bytes = raw_content.encode("utf-8", errors="replace")
        byte_size = len(raw_bytes)
        content_sha256 = hashlib.sha256(raw_bytes).hexdigest()

        # Screen FULL text body via KnowledgeIngestionPolicyEngine so hidden payloads are never missed
        candidate = KnowledgeSourceCandidate(
            source_id=metadata.source_id,
            source_uri=metadata.source_uri,
            source_kind=metadata.source_kind,
            claimed_trust_level=metadata.claimed_trust_level,
            content_format=metadata.content_format,
            byte_size=byte_size,
            content_sha256=content_sha256,
            verification_method=metadata.verification_method,
            publisher_domain=metadata.publisher_domain,
            user_consent_granted=metadata.user_consent_granted,
            raw_preview_text=raw_content,
            scan_proves_safe=False,
        )
        decision = KnowledgeIngestionPolicyEngine.evaluate_candidate(candidate, config=self._config)
        self._policy_store.save_decision(candidate, decision)

        if decision.verdict == IngestionVerdict.DENY:
            return DocumentationIngestionResult(
                status=DocumentIngestionStatus.REJECTED,
                policy_decision=decision,
                document=None,
                version_record=None,
                deduplicated=False,
                warnings=decision.warnings,
                scan_proves_safe=False,
            )

        # Normalize / sanitize body
        html_tags_stripped = 0
        if metadata.content_format == KnowledgeContentFormat.HTML_SANITIZED:
            sanitized_body, html_tags_stripped = sanitize_html_to_text(raw_content)
        else:
            sanitized_body = "\n".join(line.rstrip() for line in raw_content.replace("\r\n", "\n").splitlines()).strip()

        screening = KnowledgeIngestionPolicyEngine.screen_text_content(sanitized_body)
        if screening.has_secret_leak:
            sanitized_body = screening.redacted_preview

        word_count = len(sanitized_body.split()) if sanitized_body else 0
        now_iso = datetime.now(timezone.utc).isoformat()
        resolved_title = title.strip() or f"{metadata.product_name or metadata.source_id} ({metadata.doc_version})"

        # Check existing source_id for deduplication vs version upgrade
        existing_row = self._conn.execute(
            "SELECT * FROM knowledge_documents WHERE source_id = ? LIMIT 1;",
            (metadata.source_id,),
        ).fetchone()

        if existing_row is not None:
            existing_doc = self._row_to_document(existing_row)
            if (
                existing_doc.content_sha256 == content_sha256
                and existing_doc.doc_version == metadata.doc_version
                and existing_doc.product_version == metadata.product_version
            ):
                ver_row = self._conn.execute(
                    "SELECT * FROM knowledge_document_versions WHERE version_id = ? LIMIT 1;",
                    (existing_doc.current_version_id,),
                ).fetchone()
                return DocumentationIngestionResult(
                    status=DocumentIngestionStatus.DEDUPLICATED,
                    policy_decision=decision,
                    document=existing_doc,
                    version_record=self._row_to_version(ver_row) if ver_row else None,
                    deduplicated=True,
                    html_tags_stripped=html_tags_stripped,
                    warnings=decision.warnings,
                    scan_proves_safe=False,
                )

            doc_id = existing_doc.doc_id
            supersedes_id: Optional[str] = existing_doc.current_version_id
            final_status = (
                DocumentIngestionStatus.QUARANTINED
                if decision.verdict == IngestionVerdict.QUARANTINE
                else DocumentIngestionStatus.VERSION_UPDATED
            )
            ingested_at = existing_doc.ingested_at
        else:
            doc_id = f"kdoc:{uuid.uuid4().hex[:16]}"
            supersedes_id = None
            final_status = (
                DocumentIngestionStatus.QUARANTINED
                if decision.verdict == IngestionVerdict.QUARANTINE
                else DocumentIngestionStatus.INGESTED
            )
            ingested_at = now_iso

        version_id = f"kver:{uuid.uuid4().hex[:16]}"
        version_record = DocumentVersionRecord(
            version_id=version_id,
            doc_id=doc_id,
            source_id=metadata.source_id,
            decision_id=decision.decision_id,
            product_version=metadata.product_version,
            doc_version=metadata.doc_version,
            content_sha256=content_sha256,
            supersedes_version_id=supersedes_id,
            byte_size=byte_size,
            word_count=word_count,
            recorded_at=now_iso,
            scan_proves_safe=False,
        )

        doc_record = IngestedDocumentRecord(
            doc_id=doc_id,
            source_id=metadata.source_id,
            current_version_id=version_id,
            decision_id=decision.decision_id,
            source_uri=metadata.source_uri,
            source_kind=metadata.source_kind,
            title=resolved_title,
            publisher_name=metadata.publisher_name,
            publisher_domain=metadata.publisher_domain,
            product_name=metadata.product_name,
            product_version=metadata.product_version,
            doc_version=metadata.doc_version,
            platform_scope=metadata.platform_scope,
            os_version_constraint=metadata.os_version_constraint,
            effective_trust_level=decision.effective_trust_level,
            trust_zone=decision.trust_zone,
            content_format=metadata.content_format,
            language=metadata.language,
            content_sha256=content_sha256,
            byte_size=byte_size,
            word_count=word_count,
            sanitized_body=sanitized_body,
            ingestion_status=final_status,
            can_ground_planner=decision.can_ground_planner,
            quarantined=decision.quarantined,
            published_at=published_at,
            expires_at=expires_at,
            ingested_at=ingested_at,
            updated_at=now_iso,
            can_bypass_policy_gate=False,
            is_executable=False,
            scan_proves_safe=False,
        )

        self._conn.execute(
            """
            INSERT INTO knowledge_documents (
                doc_id, source_id, current_version_id, decision_id,
                source_uri, source_kind, title, publisher_name, publisher_domain,
                product_name, product_version, doc_version, platform_scope,
                os_version_constraint, effective_trust_level, trust_zone,
                content_format, language, content_sha256, byte_size, word_count,
                sanitized_body, ingestion_status, can_ground_planner, quarantined,
                published_at, expires_at, ingested_at, updated_at,
                can_bypass_policy_gate, is_executable, scan_proves_safe
            ) VALUES (
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                0, 0, 0
            )
            ON CONFLICT(source_id) DO UPDATE SET
                current_version_id = excluded.current_version_id,
                decision_id = excluded.decision_id,
                source_uri = excluded.source_uri,
                title = excluded.title,
                publisher_name = excluded.publisher_name,
                publisher_domain = excluded.publisher_domain,
                product_name = excluded.product_name,
                product_version = excluded.product_version,
                doc_version = excluded.doc_version,
                platform_scope = excluded.platform_scope,
                os_version_constraint = excluded.os_version_constraint,
                effective_trust_level = excluded.effective_trust_level,
                trust_zone = excluded.trust_zone,
                content_format = excluded.content_format,
                content_sha256 = excluded.content_sha256,
                byte_size = excluded.byte_size,
                word_count = excluded.word_count,
                sanitized_body = excluded.sanitized_body,
                ingestion_status = excluded.ingestion_status,
                can_ground_planner = excluded.can_ground_planner,
                quarantined = excluded.quarantined,
                published_at = excluded.published_at,
                expires_at = excluded.expires_at,
                updated_at = excluded.updated_at,
                can_bypass_policy_gate = 0,
                is_executable = 0,
                scan_proves_safe = 0;
            """,
            (
                doc_record.doc_id,
                doc_record.source_id,
                doc_record.current_version_id,
                doc_record.decision_id,
                doc_record.source_uri,
                doc_record.source_kind.value,
                doc_record.title,
                doc_record.publisher_name,
                doc_record.publisher_domain,
                doc_record.product_name,
                doc_record.product_version,
                doc_record.doc_version,
                doc_record.platform_scope.value,
                doc_record.os_version_constraint,
                doc_record.effective_trust_level.value,
                doc_record.trust_zone.value,
                doc_record.content_format.value,
                doc_record.language,
                doc_record.content_sha256,
                doc_record.byte_size,
                doc_record.word_count,
                doc_record.sanitized_body,
                doc_record.ingestion_status.value,
                1 if doc_record.can_ground_planner else 0,
                1 if doc_record.quarantined else 0,
                doc_record.published_at,
                doc_record.expires_at,
                doc_record.ingested_at,
                doc_record.updated_at,
            ),
        )

        self._conn.execute(
            """
            INSERT INTO knowledge_document_versions (
                version_id, doc_id, source_id, decision_id,
                product_version, doc_version, content_sha256,
                supersedes_version_id, byte_size, word_count,
                recorded_at, scan_proves_safe
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
            """,
            (
                version_record.version_id,
                version_record.doc_id,
                version_record.source_id,
                version_record.decision_id,
                version_record.product_version,
                version_record.doc_version,
                version_record.content_sha256,
                version_record.supersedes_version_id,
                version_record.byte_size,
                version_record.word_count,
                version_record.recorded_at,
            ),
        )
        self._conn.commit()

        return DocumentationIngestionResult(
            status=final_status,
            policy_decision=decision,
            document=doc_record,
            version_record=version_record,
            deduplicated=False,
            html_tags_stripped=html_tags_stripped,
            warnings=decision.warnings,
            scan_proves_safe=False,
        )

    def ingest_local_file(
        self,
        metadata: DocumentationSourceMetadata,
        file_path: Path,
        *,
        title: str = "",
        published_at: Optional[str] = None,
        expires_at: Optional[str] = None,
    ) -> DocumentationIngestionResult:
        """Enforce Day 111 admission policy on BOTH metadata URI and physical path BEFORE reading bytes."""
        # Pre-flight policy gate on metadata.source_uri AND physical file_path (SC-04 & extension guards)
        for uri_check in dict.fromkeys((metadata.source_uri, str(file_path))):
            preflight_cand = KnowledgeSourceCandidate(
                source_id=metadata.source_id,
                source_uri=uri_check,
                source_kind=metadata.source_kind,
                claimed_trust_level=metadata.claimed_trust_level,
                content_format=metadata.content_format,
                byte_size=0,
                verification_method=metadata.verification_method,
                publisher_domain=metadata.publisher_domain,
                user_consent_granted=metadata.user_consent_granted,
                scan_proves_safe=False,
            )
            preflight_dec = KnowledgeIngestionPolicyEngine.evaluate_candidate(preflight_cand, config=self._config)
            if preflight_dec.verdict == IngestionVerdict.DENY:
                self._policy_store.save_decision(preflight_cand, preflight_dec)
                return DocumentationIngestionResult(
                    status=DocumentIngestionStatus.REJECTED,
                    policy_decision=preflight_dec,
                    warnings=preflight_dec.warnings,
                    scan_proves_safe=False,
                )

        try:
            with open(file_path, "rb") as fp:
                raw_bytes = fp.read(self._config.max_document_bytes + 1)
        except (OSError, PermissionError) as exc:
            err_dec = IngestionPolicyDecision(
                decision_id=f"knowdec:{uuid.uuid4().hex[:16]}",
                source_id=metadata.source_id,
                source_uri=metadata.source_uri,
                claimed_trust_level=metadata.claimed_trust_level,
                effective_trust_level=KnowledgeTrustLevel.UNTRUSTED_EXTERNAL,
                trust_zone=TrustZone.ZONE_0_UNTRUSTED_EXTERNAL,
                verdict=IngestionVerdict.DENY,
                confidence_cap=0.0,
                violation_codes=(IngestionPolicyViolationCode.ERR_UNSUPPORTED_SOURCE_SCHEME,),
                warnings=(f"Unreadable file '{file_path}': {exc}",),
                scan_proves_safe=False,
            )
            self._policy_store.save_decision(preflight_cand, err_dec)
            return DocumentationIngestionResult(
                status=DocumentIngestionStatus.REJECTED,
                policy_decision=err_dec,
                warnings=err_dec.warnings,
                scan_proves_safe=False,
            )

        # Reject binary payloads containing NUL bytes
        if b"\x00" in raw_bytes:
            bin_dec = IngestionPolicyDecision(
                decision_id=f"knowdec:{uuid.uuid4().hex[:16]}",
                source_id=metadata.source_id,
                source_uri=metadata.source_uri,
                claimed_trust_level=metadata.claimed_trust_level,
                effective_trust_level=KnowledgeTrustLevel.UNTRUSTED_EXTERNAL,
                trust_zone=TrustZone.ZONE_0_UNTRUSTED_EXTERNAL,
                verdict=IngestionVerdict.DENY,
                confidence_cap=0.0,
                violation_codes=(IngestionPolicyViolationCode.ERR_PROHIBITED_EXECUTABLE_FORMAT,),
                warnings=(f"Rejected binary payload containing NUL bytes: '{file_path.name}'.",),
                scan_proves_safe=False,
            )
            self._policy_store.save_decision(preflight_cand, bin_dec)
            return DocumentationIngestionResult(
                status=DocumentIngestionStatus.REJECTED,
                policy_decision=bin_dec,
                warnings=bin_dec.warnings,
                scan_proves_safe=False,
            )

        decoded = raw_bytes.decode("utf-8", errors="replace")
        return self.ingest_text(
            metadata,
            decoded,
            title=title or file_path.stem,
            published_at=published_at,
            expires_at=expires_at,
        )

    def get_document(self, source_or_doc_id: str) -> Optional[IngestedDocumentRecord]:
        row = self._conn.execute(
            "SELECT * FROM knowledge_documents WHERE doc_id = ? OR source_id = ? LIMIT 1;",
            (source_or_doc_id, source_or_doc_id),
        ).fetchone()
        return self._row_to_document(row) if row else None

    def get_version_history(self, source_or_doc_id: str) -> List[DocumentVersionRecord]:
        rows = self._conn.execute(
            """
            SELECT * FROM knowledge_document_versions
            WHERE doc_id = ? OR source_id = ?
            ORDER BY recorded_at DESC;
            """,
            (source_or_doc_id, source_or_doc_id),
        ).fetchall()
        return [self._row_to_version(r) for r in rows]

    def list_documents(
        self,
        *,
        trust_level: Optional[KnowledgeTrustLevel] = None,
        product_name: Optional[str] = None,
        include_quarantined: bool = False,
    ) -> List[IngestedDocumentRecord]:
        clauses: List[str] = []
        params: List[Any] = []
        if not include_quarantined:
            clauses.append("quarantined = 0")
        if trust_level is not None:
            clauses.append("effective_trust_level = ?")
            params.append(trust_level.value)
        if product_name is not None:
            clauses.append("LOWER(product_name) = LOWER(?)")
            params.append(product_name)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM knowledge_documents {where} ORDER BY updated_at DESC;",
            params,
        ).fetchall()
        return [self._row_to_document(r) for r in rows]

    def get_catalog_view(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM v_knowledge_document_catalog;").fetchall()
        return [dict(r) for r in rows]
