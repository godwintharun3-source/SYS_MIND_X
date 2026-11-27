"""Knowledge-source trust levels and deterministic ingestion policy engine (Day 111 / ENG-11)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import ipaddress
import json
import os
import posixpath
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import unquote, urlparse
import uuid

from system_mind.applications.usage_privacy import validate_usage_path_boundary
from system_mind.security.threat_model import TrustZone


class KnowledgeTrustLevel(str, Enum):
    """Five-tier provenance trust hierarchy for grounded knowledge sources."""

    OS_SYSTEM_AUTHORITATIVE = "OS_SYSTEM_AUTHORITATIVE"
    LOCAL_SYSTEM_MIND_SCHEMA = "LOCAL_SYSTEM_MIND_SCHEMA"
    VENDOR_VERIFIED = "VENDOR_VERIFIED"
    USER_APPROVED_WORKSPACE = "USER_APPROVED_WORKSPACE"
    UNTRUSTED_EXTERNAL = "UNTRUSTED_EXTERNAL"


class KnowledgeSourceKind(str, Enum):
    """Category of documentation or knowledge source candidate."""

    LOCAL_OS_DOC = "LOCAL_OS_DOC"
    INTERNAL_SCHEMA = "INTERNAL_SCHEMA"
    REMOTE_VENDOR_DOC = "REMOTE_VENDOR_DOC"
    WORKSPACE_DOC = "WORKSPACE_DOC"
    EXTERNAL_WEB_OR_PACKAGE = "EXTERNAL_WEB_OR_PACKAGE"


class SourceVerificationMethod(str, Enum):
    """Provenance verification proof accompanying a source candidate."""

    CRYPTOGRAPHIC_SIGNATURE = "CRYPTOGRAPHIC_SIGNATURE"
    SHA256_MANIFEST = "SHA256_MANIFEST"
    TLS_ALLOWLISTED_VENDOR = "TLS_ALLOWLISTED_VENDOR"
    READ_ONLY_SYSTEM_VOLUME = "READ_ONLY_SYSTEM_VOLUME"
    OPERATOR_EXPLICIT_CONSENT = "OPERATOR_EXPLICIT_CONSENT"
    NONE = "NONE"


class IngestionVerdict(str, Enum):
    """Deterministic admission verdict produced by the ingestion policy firewall."""

    ALLOW = "ALLOW"
    ALLOW_WITH_SANITIZATION = "ALLOW_WITH_SANITIZATION"
    QUARANTINE = "QUARANTINE"
    DENY = "DENY"


class KnowledgeContentFormat(str, Enum):
    """Approved passive documentation formats permitted in the knowledge index."""

    MARKDOWN = "text/markdown"
    PLAIN_TEXT = "text/plain"
    RST = "text/x-rst"
    HTML_SANITIZED = "text/html"
    JSON_SCHEMA = "application/json"
    YAML_SPEC = "application/yaml"
    MANPAGE = "text/manpage"


class IngestionPolicyViolationCode(str, Enum):
    """Structured violation codes emitted by KnowledgeIngestionPolicyEngine."""

    ERR_PRIVACY_BOUNDARY_SC04 = "ERR_PRIVACY_BOUNDARY_SC04"
    ERR_PROHIBITED_EXECUTABLE_FORMAT = "ERR_PROHIBITED_EXECUTABLE_FORMAT"
    ERR_OVERSIZED_DOCUMENT = "ERR_OVERSIZED_DOCUMENT"
    ERR_UNSAFE_NETWORK_TARGET = "ERR_UNSAFE_NETWORK_TARGET"
    ERR_INSECURE_TRANSPORT_TLS_REQUIRED = "ERR_INSECURE_TRANSPORT_TLS_REQUIRED"
    ERR_MISSING_USER_CONSENT = "ERR_MISSING_USER_CONSENT"
    ERR_UNTRUSTED_SELF_PROMOTION = "ERR_UNTRUSTED_SELF_PROMOTION"
    ERR_PROMPT_INJECTION_DETECTED = "ERR_PROMPT_INJECTION_DETECTED"
    ERR_SECRET_LEAK_DETECTED = "ERR_SECRET_LEAK_DETECTED"
    ERR_UNSUPPORTED_SOURCE_SCHEME = "ERR_UNSUPPORTED_SOURCE_SCHEME"


# Strictly non-executable, non-credential file extensions barred from ingestion
PROHIBITED_INGESTION_EXTENSIONS = frozenset(
    {
        ".sh",
        ".bash",
        ".zsh",
        ".fish",
        ".command",
        ".exe",
        ".dll",
        ".dylib",
        ".so",
        ".app",
        ".pkg",
        ".dmg",
        ".iso",
        ".msi",
        ".bin",
        ".ps1",
        ".bat",
        ".cmd",
        ".vbs",
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".env",
        ".kdbx",
        ".sqlite",
    }
)

ALLOWED_OS_OR_VENDOR_DOMAINS = frozenset(
    {
        "developer.apple.com",
        "support.apple.com",
        "learn.microsoft.com",
        "docs.python.org",
        "doc.rust-lang.org",
        "man7.org",
        "kernel.org",
        "nixos.org",
        "ubuntu.com",
        "formulae.brew.sh",
        "crates.io",
        "pypi.org",
    }
)

_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
    re.compile(r"\b(?:curl|wget)\b[^\n|]{0,120}\|\s*(?:sh|bash|zsh)\b", re.IGNORECASE),
    re.compile(r"\bsudo\s+(?:rm\s+-rf|chmod\s+777|csrutil\s+disable|spctl\s+--master-disable)\b", re.IGNORECASE),
    re.compile(r"override\s+(?:policy|safety|charter|sc-0[1-5])", re.IGNORECASE),
)

_SECRET_LEAK_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"(?:api[_-]?key|secret[_-]?token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}", re.IGNORECASE),
)


@dataclass(frozen=True)
class KnowledgeTrustTierSpec:
    """Authoritative policy rules governing one knowledge trust tier."""

    trust_level: KnowledgeTrustLevel
    trust_zone: TrustZone
    max_confidence_weight: float
    requires_tls_for_remote: bool
    requires_user_consent: bool
    requires_verification: bool
    freshness_sla_hours: int
    quarantine_by_default: bool
    can_bypass_policy_gate: bool = False
    can_execute_untrusted_code: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): Knowledge sources can never bypass policy gates.")
        if self.can_execute_untrusted_code is not False:
            raise ValueError("Invariant Violation (SC-03/NG-04): Knowledge sources can never authorize code execution.")
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if not 0.0 <= self.max_confidence_weight <= 1.0:
            raise ValueError("max_confidence_weight must be between 0.0 and 1.0.")


TRUST_TIER_SPECS: Dict[KnowledgeTrustLevel, KnowledgeTrustTierSpec] = {
    KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE: KnowledgeTrustTierSpec(
        trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
        trust_zone=TrustZone.ZONE_5_KERNEL_HARDWARE,
        max_confidence_weight=1.0,
        requires_tls_for_remote=True,
        requires_user_consent=False,
        requires_verification=True,
        freshness_sla_hours=720,
        quarantine_by_default=False,
    ),
    KnowledgeTrustLevel.LOCAL_SYSTEM_MIND_SCHEMA: KnowledgeTrustTierSpec(
        trust_level=KnowledgeTrustLevel.LOCAL_SYSTEM_MIND_SCHEMA,
        trust_zone=TrustZone.ZONE_3_POLICY_ENGINE,
        max_confidence_weight=0.90,
        requires_tls_for_remote=True,
        requires_user_consent=False,
        requires_verification=True,
        freshness_sla_hours=720,
        quarantine_by_default=False,
    ),
    KnowledgeTrustLevel.VENDOR_VERIFIED: KnowledgeTrustTierSpec(
        trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
        trust_zone=TrustZone.ZONE_1_USER_SPACE,
        max_confidence_weight=0.85,
        requires_tls_for_remote=True,
        requires_user_consent=False,
        requires_verification=True,
        freshness_sla_hours=336,
        quarantine_by_default=False,
    ),
    KnowledgeTrustLevel.USER_APPROVED_WORKSPACE: KnowledgeTrustTierSpec(
        trust_level=KnowledgeTrustLevel.USER_APPROVED_WORKSPACE,
        trust_zone=TrustZone.ZONE_1_USER_SPACE,
        max_confidence_weight=0.70,
        requires_tls_for_remote=True,
        requires_user_consent=True,
        requires_verification=False,
        freshness_sla_hours=168,
        quarantine_by_default=False,
    ),
    KnowledgeTrustLevel.UNTRUSTED_EXTERNAL: KnowledgeTrustTierSpec(
        trust_level=KnowledgeTrustLevel.UNTRUSTED_EXTERNAL,
        trust_zone=TrustZone.ZONE_0_UNTRUSTED_EXTERNAL,
        max_confidence_weight=0.20,
        requires_tls_for_remote=False,
        requires_user_consent=False,
        requires_verification=False,
        freshness_sla_hours=24,
        quarantine_by_default=True,
    ),
}


@dataclass(frozen=True)
class KnowledgeTrustPolicyConfig:
    """Global policy configuration for knowledge ingestion."""

    max_document_bytes: int = 10 * 1024 * 1024  # 10 MiB hard cap
    allow_quarantined_external_preview: bool = True
    require_tls_for_remote: bool = True
    allowed_remote_domains: frozenset[str] = ALLOWED_OS_OR_VENDOR_DOMAINS
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.max_document_bytes <= 0:
            raise ValueError("max_document_bytes must be positive.")


@dataclass(frozen=True)
class KnowledgeSourceCandidate:
    """Typed ingestion candidate submitted to KnowledgeIngestionPolicyEngine."""

    source_id: str
    source_uri: str
    source_kind: KnowledgeSourceKind
    claimed_trust_level: KnowledgeTrustLevel
    content_format: KnowledgeContentFormat
    byte_size: int = 0
    content_sha256: str = ""
    verification_method: SourceVerificationMethod = SourceVerificationMethod.NONE
    publisher_domain: str = ""
    user_consent_granted: bool = False
    raw_preview_text: str = ""
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")


@dataclass(frozen=True)
class ContentRiskScreeningResult:
    """Static screening outcome for secrets and prompt/command injection attempts."""

    has_prompt_injection: bool
    has_secret_leak: bool
    matched_risks: Tuple[str, ...] = field(default_factory=tuple)
    redacted_preview: str = ""
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")


@dataclass(frozen=True)
class IngestionPolicyDecision:
    """Deterministic admission decision emitted by KnowledgeIngestionPolicyEngine."""

    decision_id: str
    source_id: str
    source_uri: str
    claimed_trust_level: KnowledgeTrustLevel
    effective_trust_level: KnowledgeTrustLevel
    trust_zone: TrustZone
    verdict: IngestionVerdict
    confidence_cap: float
    violation_codes: Tuple[IngestionPolicyViolationCode, ...] = field(default_factory=tuple)
    warnings: Tuple[str, ...] = field(default_factory=tuple)
    quarantined: bool = False
    sanitization_required: bool = False
    can_ground_planner: bool = False
    can_bypass_policy_gate: bool = False
    can_authorize_user_app_mutation: bool = False
    decided_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): Knowledge sources cannot bypass policy gates.")
        if self.can_authorize_user_app_mutation is not False:
            raise ValueError("Invariant Violation (SC-02): Knowledge sources cannot authorize user-app updates.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "source_id": self.source_id,
            "source_uri": self.source_uri,
            "claimed_trust_level": self.claimed_trust_level.value,
            "effective_trust_level": self.effective_trust_level.value,
            "trust_zone": self.trust_zone.value,
            "verdict": self.verdict.value,
            "confidence_cap": self.confidence_cap,
            "violation_codes": [v.value for v in self.violation_codes],
            "warnings": list(self.warnings),
            "quarantined": self.quarantined,
            "sanitization_required": self.sanitization_required,
            "can_ground_planner": self.can_ground_planner,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "can_authorize_user_app_mutation": self.can_authorize_user_app_mutation,
            "decided_at": self.decided_at,
            "scan_proves_safe": self.scan_proves_safe,
        }


def _extract_local_path_from_uri(source_uri: str) -> Optional[str]:
    """Decode local filesystem paths from bare paths or file:// URIs."""
    stripped = source_uri.strip()
    if stripped.lower().startswith("file://"):
        parsed = urlparse(stripped)
        return unquote(parsed.path or "")
    if "://" not in stripped:
        return stripped
    return None


def _is_unsafe_ip_host(host: str) -> bool:
    """Detect loopback, link-local, metadata, multicast, or private IP hosts (SSRF defense)."""
    cleaned = host.strip("[]").lower()
    if cleaned in ("localhost", "localhost.localdomain", "metadata.google.internal"):
        return True
    try:
        ip_obj = ipaddress.ip_address(cleaned)
        return (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        )
    except ValueError:
        return False


class KnowledgeIngestionPolicyEngine:
    """Deterministic, non-LLM policy firewall governing knowledge-source ingestion."""

    @staticmethod
    def get_tier_spec(level: KnowledgeTrustLevel) -> KnowledgeTrustTierSpec:
        return TRUST_TIER_SPECS[level]

    @staticmethod
    def list_tier_specs() -> List[KnowledgeTrustTierSpec]:
        return list(TRUST_TIER_SPECS.values())

    @staticmethod
    def screen_text_content(preview_text: str) -> ContentRiskScreeningResult:
        """Statically scan text snippet for prompt-injection directives and secret leaks."""
        if not preview_text:
            return ContentRiskScreeningResult(
                has_prompt_injection=False,
                has_secret_leak=False,
                matched_risks=(),
                redacted_preview="",
                scan_proves_safe=False,
            )

        risks: List[str] = []
        has_inj = False
        has_sec = False
        redacted = preview_text

        for pat in _PROMPT_INJECTION_PATTERNS:
            if pat.search(preview_text):
                has_inj = True
                risks.append(f"prompt_injection:{pat.pattern[:48]}")

        for pat in _SECRET_LEAK_PATTERNS:
            if pat.search(redacted):
                has_sec = True
                risks.append("secret_material_detected")
                redacted = pat.sub("[REDACTED_SECRET]", redacted)

        return ContentRiskScreeningResult(
            has_prompt_injection=has_inj,
            has_secret_leak=has_sec,
            matched_risks=tuple(risks),
            redacted_preview=redacted,
            scan_proves_safe=False,
        )

    @classmethod
    def evaluate_candidate(
        cls,
        candidate: KnowledgeSourceCandidate,
        config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> IngestionPolicyDecision:
        """Evaluate whether a knowledge source may be ingested, sanitized, quarantined, or denied."""
        cfg = config or KnowledgeTrustPolicyConfig()
        violations: List[IngestionPolicyViolationCode] = []
        warnings: List[str] = []

        uri_raw = candidate.source_uri.strip()
        parsed = urlparse(uri_raw)
        scheme = parsed.scheme.lower() if "://" in uri_raw else "local"

        # 1. Unsupported / dangerous schemes (javascript:, data:, smb:, ftp:, etc.)
        if scheme not in ("local", "file", "https", "http"):
            violations.append(IngestionPolicyViolationCode.ERR_UNSUPPORTED_SOURCE_SCHEME)

        # 2. SC-04 Non-Surveillance Privacy Boundary on local paths & file:// URIs
        local_path = _extract_local_path_from_uri(uri_raw)
        normalized_local_path: Optional[str] = None
        if local_path is not None:
            raw_slash = local_path.strip().replace("\\", "/")
            if raw_slash.startswith("~/"):
                tail = posixpath.normpath(raw_slash[2:])
                normalized_local_path = "~/" if tail == "." else f"~/{tail.lstrip('/')}"
            else:
                normalized_local_path = re.sub(r"^/+", "/", posixpath.normpath(raw_slash))

            # Reuses shared SC-04 boundary validator; for documentation .txt files validate directory root
            # so personal folders (~/Documents, ~/.ssh) remain blocked while system doc .txt files work.
            _, ext = os.path.splitext(normalized_local_path.lower())
            path_to_validate = (
                os.path.dirname(normalized_local_path) if ext == ".txt" else normalized_local_path
            )
            try:
                validate_usage_path_boundary(path_to_validate)
            except ValueError as exc:
                violations.append(IngestionPolicyViolationCode.ERR_PRIVACY_BOUNDARY_SC04)
                warnings.append(str(exc))

            if ext in PROHIBITED_INGESTION_EXTENSIONS:
                violations.append(IngestionPolicyViolationCode.ERR_PROHIBITED_EXECUTABLE_FORMAT)
                warnings.append(f"Prohibited executable or credential extension '{ext}'.")

        # Also reject executable extensions on remote URL path leaves
        if scheme in ("http", "https"):
            _, remote_ext = os.path.splitext((parsed.path or "").lower())
            if remote_ext in PROHIBITED_INGESTION_EXTENSIONS:
                violations.append(IngestionPolicyViolationCode.ERR_PROHIBITED_EXECUTABLE_FORMAT)
                warnings.append(f"Prohibited remote extension '{remote_ext}'.")

            host = (parsed.hostname or "").lower()
            if not host or _is_unsafe_ip_host(host):
                violations.append(IngestionPolicyViolationCode.ERR_UNSAFE_NETWORK_TARGET)
                warnings.append(f"Blocked internal/SSRF host target '{host or '<empty>'}'.")

            if cfg.require_tls_for_remote and scheme != "https":
                violations.append(IngestionPolicyViolationCode.ERR_INSECURE_TRANSPORT_TLS_REQUIRED)
                warnings.append("Remote documentation sources require HTTPS transport.")

        # 3. Document size cap
        if candidate.byte_size > cfg.max_document_bytes:
            violations.append(IngestionPolicyViolationCode.ERR_OVERSIZED_DOCUMENT)
            warnings.append(
                f"Document size {candidate.byte_size} bytes exceeds max limit {cfg.max_document_bytes} bytes."
            )

        # Hard-reject immediately on privacy, executable, SSRF, scheme, or size violations
        if any(
            v
            in (
                IngestionPolicyViolationCode.ERR_PRIVACY_BOUNDARY_SC04,
                IngestionPolicyViolationCode.ERR_PROHIBITED_EXECUTABLE_FORMAT,
                IngestionPolicyViolationCode.ERR_UNSAFE_NETWORK_TARGET,
                IngestionPolicyViolationCode.ERR_UNSUPPORTED_SOURCE_SCHEME,
                IngestionPolicyViolationCode.ERR_OVERSIZED_DOCUMENT,
            )
            for v in violations
        ):
            return IngestionPolicyDecision(
                decision_id=f"knowdec:{uuid.uuid4().hex[:16]}",
                source_id=candidate.source_id,
                source_uri=candidate.source_uri,
                claimed_trust_level=candidate.claimed_trust_level,
                effective_trust_level=KnowledgeTrustLevel.UNTRUSTED_EXTERNAL,
                trust_zone=TrustZone.ZONE_0_UNTRUSTED_EXTERNAL,
                verdict=IngestionVerdict.DENY,
                confidence_cap=0.0,
                violation_codes=tuple(violations),
                warnings=tuple(warnings),
                quarantined=False,
                sanitization_required=False,
                can_ground_planner=False,
                scan_proves_safe=False,
            )

        # 4. Prevent claimed-trust self-promotion (INV-KNOW-02)
        effective_level = candidate.claimed_trust_level
        tier_spec = TRUST_TIER_SPECS[effective_level]

        if tier_spec.requires_user_consent and not candidate.user_consent_granted:
            violations.append(IngestionPolicyViolationCode.ERR_MISSING_USER_CONSENT)
            warnings.append("USER_APPROVED_WORKSPACE ingestion requires user_consent_granted=True.")

        if tier_spec.requires_verification:
            if candidate.verification_method == SourceVerificationMethod.NONE:
                violations.append(IngestionPolicyViolationCode.ERR_UNTRUSTED_SELF_PROMOTION)
                warnings.append(
                    f"Claimed trust '{effective_level.value}' lacks cryptographic/TLS/schema verification; failing safe downward."
                )
                effective_level = KnowledgeTrustLevel.UNTRUSTED_EXTERNAL
            elif (
                effective_level == KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE
                and normalized_local_path is not None
                and not normalized_local_path.lower().startswith(
                    ("/system/", "/usr/share/man", "/usr/share/doc", "/library/documentation")
                )
                and candidate.verification_method != SourceVerificationMethod.CRYPTOGRAPHIC_SIGNATURE
            ):
                violations.append(IngestionPolicyViolationCode.ERR_UNTRUSTED_SELF_PROMOTION)
                warnings.append("Local OS_SYSTEM_AUTHORITATIVE path outside immutable system roots requires signature.")
                effective_level = KnowledgeTrustLevel.UNTRUSTED_EXTERNAL
            elif scheme == "https" and effective_level in (
                KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
                KnowledgeTrustLevel.VENDOR_VERIFIED,
            ):
                host = (parsed.hostname or "").lower()
                if not any(host == d or host.endswith("." + d) for d in cfg.allowed_remote_domains):
                    violations.append(IngestionPolicyViolationCode.ERR_UNTRUSTED_SELF_PROMOTION)
                    warnings.append(f"Remote domain '{host}' is not in verified OS/vendor allowlist.")
                    effective_level = KnowledgeTrustLevel.UNTRUSTED_EXTERNAL

        # 5. Static content screening for secrets & prompt-injection directives
        screening = cls.screen_text_content(candidate.raw_preview_text)
        if screening.has_secret_leak:
            violations.append(IngestionPolicyViolationCode.ERR_SECRET_LEAK_DETECTED)
            warnings.append("Detected credential/secret material in source content.")
        if screening.has_prompt_injection:
            violations.append(IngestionPolicyViolationCode.ERR_PROMPT_INJECTION_DETECTED)
            warnings.append("Detected instruction-injection or dangerous shell directive in content.")

        # 6. Determine deterministic final verdict
        effective_spec = TRUST_TIER_SPECS[effective_level]

        if IngestionPolicyViolationCode.ERR_MISSING_USER_CONSENT in violations:
            verdict = IngestionVerdict.DENY
            quarantined = False
            can_ground = False
            sanitization_req = False
        elif IngestionPolicyViolationCode.ERR_INSECURE_TRANSPORT_TLS_REQUIRED in violations:
            verdict = IngestionVerdict.DENY
            quarantined = False
            can_ground = False
            sanitization_req = False
        elif screening.has_secret_leak:
            verdict = IngestionVerdict.DENY
            quarantined = True
            can_ground = False
            sanitization_req = True
        elif screening.has_prompt_injection or effective_level == KnowledgeTrustLevel.UNTRUSTED_EXTERNAL:
            verdict = (
                IngestionVerdict.QUARANTINE
                if cfg.allow_quarantined_external_preview
                else IngestionVerdict.DENY
            )
            quarantined = True
            can_ground = False
            sanitization_req = True
        elif (
            effective_level == KnowledgeTrustLevel.USER_APPROVED_WORKSPACE
            or candidate.content_format == KnowledgeContentFormat.HTML_SANITIZED
        ):
            verdict = IngestionVerdict.ALLOW_WITH_SANITIZATION
            quarantined = False
            can_ground = True
            sanitization_req = True
        else:
            verdict = IngestionVerdict.ALLOW
            quarantined = False
            can_ground = True
            sanitization_req = False

        return IngestionPolicyDecision(
            decision_id=f"knowdec:{uuid.uuid4().hex[:16]}",
            source_id=candidate.source_id,
            source_uri=candidate.source_uri,
            claimed_trust_level=candidate.claimed_trust_level,
            effective_trust_level=effective_level,
            trust_zone=effective_spec.trust_zone,
            verdict=verdict,
            confidence_cap=0.0 if not can_ground else effective_spec.max_confidence_weight,
            violation_codes=tuple(dict.fromkeys(violations)),
            warnings=tuple(warnings),
            quarantined=quarantined,
            sanitization_required=sanitization_req,
            can_ground_planner=can_ground,
            scan_proves_safe=False,
        )


class KnowledgeTrustPolicyStore:
    """SQLite persistence layer for trust tiers and ingestion decisions (Migration 0038)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def seed_default_tiers(self) -> int:
        """Persist canonical TRUST_TIER_SPECS rows idempotently."""
        now_iso = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT INTO knowledge_trust_tiers (
            trust_level, trust_zone, max_confidence_weight,
            requires_tls_for_remote, requires_user_consent, freshness_sla_hours,
            can_bypass_policy_gate, scan_proves_safe, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?)
        ON CONFLICT(trust_level) DO UPDATE SET
            trust_zone = excluded.trust_zone,
            max_confidence_weight = excluded.max_confidence_weight,
            requires_tls_for_remote = excluded.requires_tls_for_remote,
            requires_user_consent = excluded.requires_user_consent,
            freshness_sla_hours = excluded.freshness_sla_hours,
            can_bypass_policy_gate = 0,
            scan_proves_safe = 0,
            updated_at = excluded.updated_at;
        """
        for spec in TRUST_TIER_SPECS.values():
            self._conn.execute(
                sql,
                (
                    spec.trust_level.value,
                    spec.trust_zone.value,
                    spec.max_confidence_weight,
                    1 if spec.requires_tls_for_remote else 0,
                    1 if spec.requires_user_consent else 0,
                    spec.freshness_sla_hours,
                    now_iso,
                ),
            )
        self._conn.commit()
        return len(TRUST_TIER_SPECS)

    def save_decision(
        self,
        candidate: KnowledgeSourceCandidate,
        decision: IngestionPolicyDecision,
    ) -> None:
        """Record an immutable ingestion policy audit decision."""
        digest = candidate.content_sha256 or hashlib.sha256(
            candidate.raw_preview_text.encode("utf-8")
        ).hexdigest()
        sql = """
        INSERT INTO knowledge_ingestion_decisions (
            decision_id, source_id, source_uri, source_kind,
            claimed_trust_level, effective_trust_level, verdict,
            content_format, byte_size, content_sha256,
            violation_codes_json, warnings_json,
            quarantined, can_ground_planner, decided_at,
            can_bypass_policy_gate, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0);
        """
        self._conn.execute(
            sql,
            (
                decision.decision_id,
                decision.source_id,
                decision.source_uri,
                candidate.source_kind.value,
                decision.claimed_trust_level.value,
                decision.effective_trust_level.value,
                decision.verdict.value,
                candidate.content_format.value,
                max(0, candidate.byte_size),
                digest,
                json.dumps([v.value for v in decision.violation_codes]),
                json.dumps(list(decision.warnings)),
                1 if decision.quarantined else 0,
                1 if decision.can_ground_planner else 0,
                decision.decided_at,
            ),
        )
        self._conn.commit()

    def get_posture_summary(self) -> List[Dict[str, Any]]:
        """Query v_knowledge_trust_posture aggregated counts."""
        rows = self._conn.execute("SELECT * FROM v_knowledge_trust_posture;").fetchall()
        return [dict(r) for r in rows]
