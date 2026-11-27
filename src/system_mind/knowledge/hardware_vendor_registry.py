"""Hardware and vendor documentation source registry (Day 114 / ENG-11).

Maintains a strongly typed, provenance-aware registry of silicon, peripheral, and
OS-hardware vendor documentation sources, mapped to ComponentOwnership (VENDOR_MANAGED /
SYSTEM_MANAGED), HardwareSubsystem, architecture applicability, and Day 111/112
policy-gated ingestion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import os
from pathlib import Path
import platform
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
from system_mind.knowledge.os_connectors import detect_host_platform_target
from system_mind.knowledge.trust_policy import (
    ALLOWED_OS_OR_VENDOR_DOMAINS,
    PROHIBITED_INGESTION_EXTENSIONS,
    KnowledgeContentFormat,
    KnowledgeSourceKind,
    KnowledgeTrustLevel,
    KnowledgeTrustPolicyConfig,
    SourceVerificationMethod,
)
from system_mind.platform.matrix import PlatformTargetId

EXTENDED_HARDWARE_VENDOR_DOMAINS = frozenset(
    {
        "arm.com",
        "developer.arm.com",
        "intel.com",
        "amd.com",
        "nvidia.com",
        "docs.nvidia.com",
        "nvmexpress.org",
        "usb.org",
        "uefi.org",
        "trustedcomputinggroup.org",
        "support.lenovo.com",
        "dell.com",
    }
)

_PROHIBITED_FIRMWARE_EXTENSIONS = PROHIBITED_INGESTION_EXTENSIONS | frozenset(
    {".efi", ".rom", ".cap", ".fd", ".bios", ".fw", ".cab"}
)

_PLATFORM_TARGET_TO_SCOPE: Dict[PlatformTargetId, DocumentPlatformScope] = {
    PlatformTargetId.MACOS_APPLE_SILICON: DocumentPlatformScope.MACOS,
    PlatformTargetId.WINDOWS_11_X64: DocumentPlatformScope.WINDOWS,
    PlatformTargetId.UBUNTU_LTS_X64: DocumentPlatformScope.LINUX,
    PlatformTargetId.NIXOS_VM: DocumentPlatformScope.NIXOS,
}


class HardwareSubsystem(str, Enum):
    """Hardware and firmware documentation domains tracked by SYSTEM MIND X."""

    CPU_SOC = "CPU_SOC"
    MEMORY = "MEMORY"
    GPU_DISPLAY = "GPU_DISPLAY"
    STORAGE_NVME = "STORAGE_NVME"
    BATTERY_POWER = "BATTERY_POWER"
    NETWORK_NIC = "NETWORK_NIC"
    USB_THUNDERBOLT = "USB_THUNDERBOLT"
    FIRMWARE_TPM_SECURITY = "FIRMWARE_TPM_SECURITY"
    THERMAL_SMC = "THERMAL_SMC"


class HardwareArchScope(str, Enum):
    """CPU/SoC ISA applicability of a hardware documentation source."""

    ARM64_APPLE_SILICON = "ARM64_APPLE_SILICON"
    X86_64 = "X86_64"
    CROSS_ARCH = "CROSS_ARCH"


class VendorDocAvailabilityStatus(str, Enum):
    """Availability of a hardware/vendor documentation source for the active host."""

    AVAILABLE = "AVAILABLE"
    MOCK_ONLY = "MOCK_ONLY"
    UNSUPPORTED_ARCH = "UNSUPPORTED_ARCH"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    PRIVACY_BLOCKED = "PRIVACY_BLOCKED"
    POLICY_DENIED = "POLICY_DENIED"


def detect_host_arch_scope() -> HardwareArchScope:
    """Detect active host ISA deterministically without shell invocation."""
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return HardwareArchScope.ARM64_APPLE_SILICON
    if machine in ("x86_64", "amd64", "x64"):
        return HardwareArchScope.X86_64
    return HardwareArchScope.CROSS_ARCH


@dataclass(frozen=True)
class HardwareVendorSourceSpec:
    """Strongly typed descriptor for a curated hardware or OEM vendor documentation source."""

    source_id: str
    vendor_id: str
    vendor_name: str
    vendor_domain: str
    hardware_subsystem: HardwareSubsystem
    architecture_scope: HardwareArchScope
    platform_scope: DocumentPlatformScope
    ownership_class: ComponentOwnership
    claimed_trust_level: KnowledgeTrustLevel
    verification_method: SourceVerificationMethod
    source_uri: str
    content_format: KnowledgeContentFormat
    product_name: str
    product_version: str = ""
    doc_version: str = "1.0"
    freshness_ttl_hours: int = 336
    title: str = ""
    mock_body: str = ""
    mock_only: bool = False
    is_autonomous_flashing_allowed: bool = False  # Charter Non-Goal NG-01
    can_execute_firmware: bool = False  # Charter Non-Goal NG-04
    can_bypass_policy_gate: bool = False  # Charter SC-02
    scan_proves_safe: bool = False  # Charter SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.can_execute_firmware is not False:
            raise ValueError("Invariant Violation (NG-04): can_execute_firmware must be False.")
        if self.is_autonomous_flashing_allowed is not False:
            raise ValueError("Invariant Violation (NG-01): is_autonomous_flashing_allowed must be False.")
        if self.ownership_class == ComponentOwnership.USER_MANAGED:
            raise ValueError(
                "Invariant Violation (SC-02): Hardware/vendor registry cannot claim USER_MANAGED software."
            )
        if not self.source_id.strip() or not self.vendor_id.strip() or not self.source_uri.strip():
            raise ValueError("source_id, vendor_id, and source_uri must be non-empty.")
        if self.freshness_ttl_hours <= 0:
            raise ValueError("freshness_ttl_hours must be positive.")

        parsed = urlparse(self.source_uri.strip())
        _, ext = os.path.splitext((parsed.path or self.source_uri).lower())
        if ext in _PROHIBITED_FIRMWARE_EXTENSIONS:
            raise ValueError(f"Prohibited executable/firmware extension '{ext}' in hardware doc URI.")

    def to_ingestion_metadata(self) -> DocumentationSourceMetadata:
        """Project this vendor entry into a Day 112 DocumentationSourceMetadata contract."""
        parsed = urlparse(self.source_uri.strip())
        scheme = parsed.scheme.lower()
        source_kind = (
            KnowledgeSourceKind.LOCAL_OS_DOC
            if scheme in ("", "file")
            else KnowledgeSourceKind.REMOTE_VENDOR_DOC
        )
        return DocumentationSourceMetadata(
            source_id=self.source_id,
            source_uri=self.source_uri,
            source_kind=source_kind,
            claimed_trust_level=self.claimed_trust_level,
            content_format=self.content_format,
            publisher_name=self.vendor_name,
            publisher_domain=self.vendor_domain or (parsed.hostname or ""),
            product_name=self.product_name,
            product_version=self.product_version,
            doc_version=self.doc_version,
            platform_scope=self.platform_scope,
            os_version_constraint=self.architecture_scope.value,
            verification_method=self.verification_method,
            scan_proves_safe=False,
        )


@dataclass(frozen=True)
class HardwareVendorLookupResult:
    """Evaluated host compatibility & availability state for one registered source."""

    spec: HardwareVendorSourceSpec
    availability: VendorDocAvailabilityStatus
    reason: str
    can_bypass_policy_gate: bool = False
    is_autonomous_flashing_allowed: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.is_autonomous_flashing_allowed is not False:
            raise ValueError("Invariant Violation (NG-01): is_autonomous_flashing_allowed must be False.")


@dataclass(frozen=True)
class HardwareVendorSyncSummary:
    """Summary of syncing curated hardware/vendor docs through DocumentationIngestor."""

    total_attempted: int
    ingested_count: int
    deduplicated_count: int
    updated_count: int
    quarantined_count: int
    rejected_count: int
    results: Tuple[DocumentationIngestionResult, ...] = ()
    can_bypass_policy_gate: bool = False
    is_autonomous_flashing_allowed: bool = False
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.can_bypass_policy_gate is not False:
            raise ValueError("Invariant Violation (SC-02): can_bypass_policy_gate must be False.")
        if self.is_autonomous_flashing_allowed is not False:
            raise ValueError("Invariant Violation (NG-01): is_autonomous_flashing_allowed must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_attempted": self.total_attempted,
            "ingested_count": self.ingested_count,
            "deduplicated_count": self.deduplicated_count,
            "updated_count": self.updated_count,
            "quarantined_count": self.quarantined_count,
            "rejected_count": self.rejected_count,
            "can_bypass_policy_gate": self.can_bypass_policy_gate,
            "is_autonomous_flashing_allowed": self.is_autonomous_flashing_allowed,
            "scan_proves_safe": self.scan_proves_safe,
        }


def _default_hardware_vendor_specs(*, include_extended_oem: bool = False) -> Tuple[HardwareVendorSourceSpec, ...]:
    core_specs: List[HardwareVendorSourceSpec] = [
        HardwareVendorSourceSpec(
            source_id="hw-vendor:apple:silicon-platform-security",
            vendor_id="apple",
            vendor_name="Apple Inc.",
            vendor_domain="support.apple.com",
            hardware_subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY,
            architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
            platform_scope=DocumentPlatformScope.MACOS,
            ownership_class=ComponentOwnership.VENDOR_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://support.apple.com/guide/security/welcome/web",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="Apple Silicon Secure Enclave & Boot Policy",
            product_version="M1/M2/M3",
            doc_version="2025.1",
            title="Apple Platform Security — Apple Silicon & Secure Enclave",
            mock_body=(
                "# Apple Platform Security\n"
                "Secure Boot, Hardware AES Engine, and System Integrity Protection on Apple Silicon."
            ),
            mock_only=True,
        ),
        HardwareVendorSourceSpec(
            source_id="hw-vendor:apple:iokit-power-thermal",
            vendor_id="apple",
            vendor_name="Apple Inc.",
            vendor_domain="developer.apple.com",
            hardware_subsystem=HardwareSubsystem.BATTERY_POWER,
            architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
            platform_scope=DocumentPlatformScope.MACOS,
            ownership_class=ComponentOwnership.SYSTEM_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://developer.apple.com/documentation/iokit/iopowersources",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="IOKit IOPowerSources & Thermal Pressure",
            product_version="15.x",
            doc_version="1.0",
            title="IOKit Power Sources & Apple Silicon Thermal State API",
            mock_body=(
                "# IOKit Power Sources\n"
                "Read-only telemetry APIs for battery health, cycle count, and sysctl thermal pressure."
            ),
            mock_only=True,
        ),
        HardwareVendorSourceSpec(
            source_id="hw-vendor:microsoft:tpm2-vbs-hardware",
            vendor_id="microsoft",
            vendor_name="Microsoft Corporation",
            vendor_domain="learn.microsoft.com",
            hardware_subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY,
            architecture_scope=HardwareArchScope.X86_64,
            platform_scope=DocumentPlatformScope.WINDOWS,
            ownership_class=ComponentOwnership.VENDOR_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://learn.microsoft.com/en-us/windows/security/hardware-security/tpm/tpm-recommendations",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="Windows 11 TPM 2.0 & VBS Requirements",
            product_version="24H2",
            doc_version="1.0",
            title="TPM 2.0 & Virtualization-Based Security Hardware Spec",
            mock_body=(
                "# TPM 2.0 Hardware Requirements\n"
                "Hardware root-of-trust attestation and Virtualization-Based Security requirements for x86_64."
            ),
            mock_only=True,
        ),
        HardwareVendorSourceSpec(
            source_id="hw-vendor:linux-kernel:nvme-pcie-storage",
            vendor_id="linux-kernel",
            vendor_name="Linux Kernel Documentation",
            vendor_domain="kernel.org",
            hardware_subsystem=HardwareSubsystem.STORAGE_NVME,
            architecture_scope=HardwareArchScope.CROSS_ARCH,
            platform_scope=DocumentPlatformScope.LINUX,
            ownership_class=ComponentOwnership.SYSTEM_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.OS_SYSTEM_AUTHORITATIVE,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://kernel.org/doc/html/latest/admin-guide/nvme-multipath.html",
            content_format=KnowledgeContentFormat.HTML_SANITIZED,
            product_name="Linux NVMe & PCIe Storage Driver Subsystem",
            product_version="6.8",
            doc_version="1.0",
            title="Linux Kernel NVMe Block Device & Health Interface",
            mock_body="<h1>Linux NVMe Subsystem</h1><p>Read-only NVMe SMART log page and multipath sysfs interfaces.</p>",
            mock_only=True,
        ),
    ]
    if include_extended_oem:
        core_specs.extend(
            [
                HardwareVendorSourceSpec(
                    source_id="hw-vendor:arm:arm64-architecture-reference",
                    vendor_id="arm",
                    vendor_name="Arm Limited",
                    vendor_domain="developer.arm.com",
                    hardware_subsystem=HardwareSubsystem.CPU_SOC,
                    architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
                    platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
                    ownership_class=ComponentOwnership.VENDOR_MANAGED,
                    claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                    verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                    source_uri="https://developer.arm.com/documentation/ddi0487/latest/",
                    content_format=KnowledgeContentFormat.MARKDOWN,
                    product_name="Arm A-Profile Architecture Reference",
                    product_version="ARMv8.6-A",
                    doc_version="K.a",
                    title="Arm Architecture Reference Manual A-profile",
                    mock_body="# Arm64 Reference\nException levels EL0-EL3 and memory management attributes.",
                    mock_only=True,
                ),
                HardwareVendorSourceSpec(
                    source_id="hw-vendor:nvmexpress:nvme-base-spec",
                    vendor_id="nvmexpress",
                    vendor_name="NVM Express, Inc.",
                    vendor_domain="nvmexpress.org",
                    hardware_subsystem=HardwareSubsystem.STORAGE_NVME,
                    architecture_scope=HardwareArchScope.CROSS_ARCH,
                    platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
                    ownership_class=ComponentOwnership.VENDOR_MANAGED,
                    claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                    verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                    source_uri="https://nvmexpress.org/specifications/",
                    content_format=KnowledgeContentFormat.MARKDOWN,
                    product_name="NVMe Base Specification",
                    product_version="2.0",
                    doc_version="2.0d",
                    title="NVM Express Base Specification Overview",
                    mock_body="# NVMe 2.0\nStandard SMART/Health Information Log command set and read-only namespaces.",
                    mock_only=True,
                ),
            ]
        )
    return tuple(core_specs)


class HardwareVendorRegistryStore:
    """SQLite persistence layer for registered hardware/vendor doc sources & sync logs (Migration 0041)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert_source(
        self,
        spec: HardwareVendorSourceSpec,
        *,
        last_synced_doc_id: Optional[str] = None,
        last_sync_status: str = "REGISTERED",
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO hardware_vendor_doc_sources (
                    source_id, vendor_id, vendor_name, vendor_domain,
                    hardware_subsystem, architecture_scope, platform_scope,
                    ownership_class, claimed_trust_level, verification_method,
                    source_uri, content_format, product_name, product_version,
                    doc_version, freshness_ttl_hours, title, mock_only,
                    last_synced_doc_id, last_sync_status, registered_at, updated_at,
                    is_autonomous_flashing_allowed, can_execute_firmware,
                    can_bypass_policy_gate, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0)
                ON CONFLICT(source_id) DO UPDATE SET
                    vendor_name = excluded.vendor_name,
                    product_version = excluded.product_version,
                    doc_version = excluded.doc_version,
                    last_synced_doc_id = COALESCE(excluded.last_synced_doc_id, hardware_vendor_doc_sources.last_synced_doc_id),
                    last_sync_status = excluded.last_sync_status,
                    updated_at = excluded.updated_at,
                    is_autonomous_flashing_allowed = 0,
                    can_execute_firmware = 0,
                    can_bypass_policy_gate = 0,
                    scan_proves_safe = 0;
                """,
                (
                    spec.source_id,
                    spec.vendor_id,
                    spec.vendor_name,
                    spec.vendor_domain,
                    spec.hardware_subsystem.value,
                    spec.architecture_scope.value,
                    spec.platform_scope.value,
                    spec.ownership_class.value,
                    spec.claimed_trust_level.value,
                    spec.verification_method.value,
                    spec.source_uri,
                    spec.content_format.value,
                    spec.product_name,
                    spec.product_version,
                    spec.doc_version,
                    spec.freshness_ttl_hours,
                    spec.title or spec.product_name,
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
                INSERT INTO hardware_vendor_sync_events (
                    event_id, source_id, decision_id, doc_id,
                    ingestion_status, warnings_json, synced_at, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    f"hwsync:{uuid.uuid4().hex[:16]}",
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
                UPDATE hardware_vendor_doc_sources
                SET last_synced_doc_id = COALESCE(?, last_synced_doc_id),
                    last_sync_status = ?,
                    updated_at = ?
                WHERE source_id = ?;
                """,
                (doc_id, result.status.value, now_iso, source_id),
            )

    def list_registry_view(self) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM v_hardware_vendor_doc_registry ORDER BY source_id;"
        ).fetchall()
        return [dict(r) for r in rows]


class HardwareVendorDocRegistry:
    """In-memory + SQLite-backed registry of hardware and vendor documentation sources."""

    def __init__(
        self,
        specs: Optional[Sequence[HardwareVendorSourceSpec]] = None,
        *,
        allow_extended_oem_domains: bool = False,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> None:
        self._entries: Dict[str, HardwareVendorSourceSpec] = {}
        self._allow_extended_oem_domains = allow_extended_oem_domains
        if policy_config is not None:
            self._policy_config = policy_config
        elif allow_extended_oem_domains:
            self._policy_config = KnowledgeTrustPolicyConfig(
                allowed_remote_domains=ALLOWED_OS_OR_VENDOR_DOMAINS | EXTENDED_HARDWARE_VENDOR_DOMAINS,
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
        allow_extended_oem_domains: bool = False,
        policy_config: Optional[KnowledgeTrustPolicyConfig] = None,
    ) -> "HardwareVendorDocRegistry":
        specs = _default_hardware_vendor_specs(include_extended_oem=allow_extended_oem_domains)
        return cls(
            specs=specs,
            allow_extended_oem_domains=allow_extended_oem_domains,
            policy_config=policy_config,
        )

    def register(self, spec: HardwareVendorSourceSpec) -> None:
        parsed = urlparse(spec.source_uri.strip())
        scheme = parsed.scheme.lower()
        if scheme == "http":
            raise ValueError("Insecure HTTP URI rejected: vendor documentation sources require HTTPS or read-only local paths.")
        if scheme in ("", "file"):
            local_target = parsed.path if scheme == "file" else spec.source_uri
            validate_usage_path_boundary(local_target)
        self._entries[spec.source_id] = spec

    def get(self, source_id: str) -> HardwareVendorSourceSpec:
        if source_id not in self._entries:
            raise KeyError(f"Unknown hardware/vendor source '{source_id}'.")
        return self._entries[source_id]

    def list_sources(
        self,
        *,
        subsystem: Optional[HardwareSubsystem] = None,
        architecture: Optional[HardwareArchScope] = None,
        platform_scope: Optional[DocumentPlatformScope] = None,
        vendor_id: Optional[str] = None,
        ownership_class: Optional[ComponentOwnership] = None,
    ) -> List[HardwareVendorSourceSpec]:
        results: List[HardwareVendorSourceSpec] = []
        for key in sorted(self._entries):
            item = self._entries[key]
            if subsystem is not None and item.hardware_subsystem != subsystem:
                continue
            if architecture is not None and item.architecture_scope not in (
                architecture,
                HardwareArchScope.CROSS_ARCH,
            ):
                continue
            if platform_scope is not None and item.platform_scope not in (
                platform_scope,
                DocumentPlatformScope.CROSS_PLATFORM,
            ):
                continue
            if vendor_id is not None and item.vendor_id.lower() != vendor_id.lower():
                continue
            if ownership_class is not None and item.ownership_class != ownership_class:
                continue
            results.append(item)
        return results

    def evaluate_availability(
        self,
        source_id: str,
        *,
        host_platform: Optional[PlatformTargetId] = None,
        host_arch: Optional[HardwareArchScope] = None,
    ) -> HardwareVendorLookupResult:
        spec = self.get(source_id)
        active_platform = host_platform or detect_host_platform_target()
        active_scope = _PLATFORM_TARGET_TO_SCOPE[active_platform]
        active_arch = host_arch or detect_host_arch_scope()

        if spec.architecture_scope not in (HardwareArchScope.CROSS_ARCH, active_arch):
            return HardwareVendorLookupResult(
                spec=spec,
                availability=VendorDocAvailabilityStatus.UNSUPPORTED_ARCH,
                reason=f"Source targets ISA '{spec.architecture_scope.value}', active host is '{active_arch.value}'.",
            )
        if spec.platform_scope not in (DocumentPlatformScope.CROSS_PLATFORM, active_scope):
            return HardwareVendorLookupResult(
                spec=spec,
                availability=VendorDocAvailabilityStatus.UNSUPPORTED_PLATFORM,
                reason=f"Source targets platform '{spec.platform_scope.value}', active host is '{active_scope.value}'.",
            )
        if spec.mock_only:
            return HardwareVendorLookupResult(
                spec=spec,
                availability=VendorDocAvailabilityStatus.MOCK_ONLY,
                reason="Entry matches host hardware/platform and provides deterministic MOCK_ONLY reference payload.",
            )
        return HardwareVendorLookupResult(
            spec=spec,
            availability=VendorDocAvailabilityStatus.AVAILABLE,
            reason="Entry matches host hardware and platform requirements.",
        )

    def sync_source(
        self,
        source_id: str,
        ingestor: DocumentationIngestor,
        *,
        body_override: Optional[str] = None,
        store: Optional[HardwareVendorRegistryStore] = None,
    ) -> DocumentationIngestionResult:
        spec = self.get(source_id)
        body = body_override if body_override is not None else spec.mock_body
        if not body.strip():
            raise ValueError(f"Hardware/vendor source '{source_id}' requires non-empty documentation content.")

        if store is not None:
            store.upsert_source(spec)

        result = ingestor.ingest_text(
            spec.to_ingestion_metadata(),
            body,
            title=spec.title or spec.product_name,
        )
        if store is not None:
            store.record_sync_event(spec.source_id, result)
        return result

    def sync_all(
        self,
        ingestor: DocumentationIngestor,
        *,
        store: Optional[HardwareVendorRegistryStore] = None,
    ) -> HardwareVendorSyncSummary:
        results: List[DocumentationIngestionResult] = []
        ingested = deduplicated = updated = quarantined = rejected = 0

        for spec in self.list_sources():
            if not spec.mock_body.strip():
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

        return HardwareVendorSyncSummary(
            total_attempted=len(results),
            ingested_count=ingested,
            deduplicated_count=deduplicated,
            updated_count=updated,
            quarantined_count=quarantined,
            rejected_count=rejected,
            results=tuple(results),
            can_bypass_policy_gate=False,
            is_autonomous_flashing_allowed=False,
            scan_proves_safe=False,
        )
