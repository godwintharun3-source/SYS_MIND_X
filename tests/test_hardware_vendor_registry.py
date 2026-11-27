"""Tests for Day 114 Hardware and Vendor Documentation Source Registry & Migration 0041."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from system_mind.core.types import ComponentOwnership
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.knowledge.hardware_vendor_registry import (
    HardwareArchScope,
    HardwareSubsystem,
    HardwareVendorDocRegistry,
    HardwareVendorRegistryStore,
    HardwareVendorSourceSpec,
    HardwareVendorSyncSummary,
    VendorDocAvailabilityStatus,
)
from system_mind.knowledge.ingestion import (
    DocumentationIngestor,
    DocumentIngestionStatus,
    DocumentPlatformScope,
)
from system_mind.knowledge.trust_policy import (
    IngestionVerdict,
    KnowledgeContentFormat,
    KnowledgeTrustLevel,
    SourceVerificationMethod,
)
from system_mind.packaging.hardware_vendor_registry import (
    HardwareVendorRegistryValidator,
)
from system_mind.platform.matrix import PlatformTargetId

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    DatabaseMigrator(DatabaseConfig(db_path=":memory:")).apply_all(conn=conn)
    yield conn
    conn.close()


def test_default_registry_sync_and_deduplication(db_conn: sqlite3.Connection) -> None:
    """Default hardware/vendor registry syncs cleanly through firewall and deduplicates repeat runs."""
    reg = HardwareVendorDocRegistry.create_default(allow_extended_oem_domains=True)
    specs = reg.list_sources()
    assert len(specs) == 6

    ingestor = DocumentationIngestor(db_conn, policy_config=reg.policy_config)
    store = HardwareVendorRegistryStore(db_conn)

    first = reg.sync_all(ingestor, store=store)
    assert first.total_attempted == 6
    assert first.ingested_count == 6
    assert first.quarantined_count == 0
    assert first.rejected_count == 0
    assert first.is_autonomous_flashing_allowed is False
    assert first.can_bypass_policy_gate is False
    assert first.scan_proves_safe is False

    second = reg.sync_all(ingestor, store=store)
    assert second.deduplicated_count == 6
    assert second.ingested_count == 0

    rows = store.list_registry_view()
    assert len(rows) == 6
    assert all(r["sync_event_count"] == 2 for r in rows)
    assert all(
        r["is_autonomous_flashing_allowed"] == 0
        and r["can_execute_firmware"] == 0
        and r["can_bypass_policy_gate"] == 0
        and r["scan_proves_safe"] == 0
        for r in rows
    )


def test_architecture_and_platform_filtering_honesty() -> None:
    """Hardware specs match or degrade to UNSUPPORTED_ARCH / UNSUPPORTED_PLATFORM accurately."""
    reg = HardwareVendorDocRegistry.create_default(allow_extended_oem_domains=True)

    sec_docs = reg.list_sources(subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY)
    assert {s.vendor_id for s in sec_docs} == {"apple", "microsoft"}

    arm_docs = reg.list_sources(architecture=HardwareArchScope.ARM64_APPLE_SILICON)
    arm_ids = {s.source_id for s in arm_docs}
    assert "hw-vendor:apple:silicon-platform-security" in arm_ids
    assert "hw-vendor:nvmexpress:nvme-base-spec" in arm_ids  # CROSS_ARCH matches cleanly
    assert "hw-vendor:microsoft:tpm2-vbs-hardware" not in arm_ids

    # Evaluating Windows x86_64 TPM spec on ARM64 macOS yields UNSUPPORTED_ARCH
    tpm_on_mac = reg.evaluate_availability(
        "hw-vendor:microsoft:tpm2-vbs-hardware",
        host_platform=PlatformTargetId.MACOS_APPLE_SILICON,
        host_arch=HardwareArchScope.ARM64_APPLE_SILICON,
    )
    assert tpm_on_mac.availability == VendorDocAvailabilityStatus.UNSUPPORTED_ARCH

    # Evaluating Linux NVMe spec on macOS ARM64 (CROSS_ARCH, platform=LINUX) yields UNSUPPORTED_PLATFORM
    nvme_on_mac = reg.evaluate_availability(
        "hw-vendor:linux-kernel:nvme-pcie-storage",
        host_platform=PlatformTargetId.MACOS_APPLE_SILICON,
        host_arch=HardwareArchScope.ARM64_APPLE_SILICON,
    )
    assert nvme_on_mac.availability == VendorDocAvailabilityStatus.UNSUPPORTED_PLATFORM

    # Matching host architecture & platform yields MOCK_ONLY for seeded specs
    apple_on_mac = reg.evaluate_availability(
        "hw-vendor:apple:silicon-platform-security",
        host_platform=PlatformTargetId.MACOS_APPLE_SILICON,
        host_arch=HardwareArchScope.ARM64_APPLE_SILICON,
    )
    assert apple_on_mac.availability == VendorDocAvailabilityStatus.MOCK_ONLY
    assert apple_on_mac.scan_proves_safe is False


def test_security_gates_firmware_blocks_and_rogue_domain_quarantine(db_conn: sqlite3.Connection) -> None:
    """Blocks NG-01 firmware flashing, SC-02 USER_MANAGED, HTTP, .efi payloads, and rogue domains."""
    with pytest.raises(ValueError, match="is_autonomous_flashing_allowed must be False"):
        HardwareVendorSourceSpec(
            source_id="s1",
            vendor_id="v1",
            vendor_name="Vendor",
            vendor_domain="support.apple.com",
            hardware_subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY,
            architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
            platform_scope=DocumentPlatformScope.MACOS,
            ownership_class=ComponentOwnership.VENDOR_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://support.apple.com/docs",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="BIOS",
            is_autonomous_flashing_allowed=True,  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError, match="USER_MANAGED"):
        HardwareVendorSourceSpec(
            source_id="s2",
            vendor_id="v2",
            vendor_name="Vendor",
            vendor_domain="support.apple.com",
            hardware_subsystem=HardwareSubsystem.CPU_SOC,
            architecture_scope=HardwareArchScope.CROSS_ARCH,
            platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
            ownership_class=ComponentOwnership.USER_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://support.apple.com/docs",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="User IDE",
        )

    with pytest.raises(ValueError, match="Prohibited executable/firmware extension"):
        HardwareVendorSourceSpec(
            source_id="s3",
            vendor_id="v3",
            vendor_name="Vendor",
            vendor_domain="support.apple.com",
            hardware_subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY,
            architecture_scope=HardwareArchScope.X86_64,
            platform_scope=DocumentPlatformScope.WINDOWS,
            ownership_class=ComponentOwnership.VENDOR_MANAGED,
            claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
            verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
            source_uri="https://support.apple.com/bios_update.efi",
            content_format=KnowledgeContentFormat.MARKDOWN,
            product_name="EFI Image",
        )

    reg = HardwareVendorDocRegistry()
    # Reject HTTP registration
    with pytest.raises(ValueError, match="Insecure HTTP URI"):
        reg.register(
            HardwareVendorSourceSpec(
                source_id="http-bad",
                vendor_id="bad",
                vendor_name="Bad",
                vendor_domain="support.apple.com",
                hardware_subsystem=HardwareSubsystem.NETWORK_NIC,
                architecture_scope=HardwareArchScope.CROSS_ARCH,
                platform_scope=DocumentPlatformScope.CROSS_PLATFORM,
                ownership_class=ComponentOwnership.VENDOR_MANAGED,
                claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
                source_uri="http://support.apple.com/nic",
                content_format=KnowledgeContentFormat.MARKDOWN,
                product_name="NIC",
            )
        )

    # Reject SC-04 local personal directory registration
    with pytest.raises(ValueError):
        reg.register(
            HardwareVendorSourceSpec(
                source_id="sc04-bad",
                vendor_id="bad",
                vendor_name="Bad",
                vendor_domain="",
                hardware_subsystem=HardwareSubsystem.CPU_SOC,
                architecture_scope=HardwareArchScope.ARM64_APPLE_SILICON,
                platform_scope=DocumentPlatformScope.MACOS,
                ownership_class=ComponentOwnership.VENDOR_MANAGED,
                claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
                verification_method=SourceVerificationMethod.CRYPTOGRAPHIC_SIGNATURE,
                source_uri="file:///Users/alice/Documents/hardware-notes.md",
                content_format=KnowledgeContentFormat.MARKDOWN,
                product_name="Notes",
            )
        )

    # Rogue unapproved vendor domain claiming VENDOR_VERIFIED fails safe downward in firewall
    rogue = HardwareVendorSourceSpec(
        source_id="rogue-vendor",
        vendor_id="rogue",
        vendor_name="Unverified BIOS Mirror",
        vendor_domain="unverified-firmware-mirror.example",
        hardware_subsystem=HardwareSubsystem.FIRMWARE_TPM_SECURITY,
        architecture_scope=HardwareArchScope.X86_64,
        platform_scope=DocumentPlatformScope.WINDOWS,
        ownership_class=ComponentOwnership.VENDOR_MANAGED,
        claimed_trust_level=KnowledgeTrustLevel.VENDOR_VERIFIED,
        verification_method=SourceVerificationMethod.TLS_ALLOWLISTED_VENDOR,
        source_uri="https://unverified-firmware-mirror.example/bios-guide.md",
        content_format=KnowledgeContentFormat.MARKDOWN,
        product_name="Unofficial BIOS Doc",
        mock_body="# Guide\nRead-only notes.",
    )
    reg.register(rogue)
    ingestor = DocumentationIngestor(db_conn, policy_config=reg.policy_config)
    res = reg.sync_source("rogue-vendor", ingestor)
    assert res.policy_decision.effective_trust_level == KnowledgeTrustLevel.UNTRUSTED_EXTERNAL
    assert res.policy_decision.verdict == IngestionVerdict.QUARANTINE
    assert res.status == DocumentIngestionStatus.QUARANTINED
    assert res.document is not None and res.document.can_ground_planner is False


def test_summary_and_migration_0041_check_constraints_and_rollback(db_conn: sqlite3.Connection) -> None:
    """Verifies NG-01/SC-02/SC-03 dataclass & SQLite CHECK constraints plus rollback to version 40."""
    with pytest.raises(ValueError, match="scan_proves_safe must be False"):
        HardwareVendorSyncSummary(
            total_attempted=0,
            ingested_count=0,
            deduplicated_count=0,
            updated_count=0,
            quarantined_count=0,
            rejected_count=0,
            scan_proves_safe=True,  # type: ignore[arg-type]
        )

    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO hardware_vendor_doc_sources (
                source_id, vendor_id, vendor_name, hardware_subsystem,
                architecture_scope, platform_scope, ownership_class,
                claimed_trust_level, verification_method, source_uri,
                content_format, product_name, title, registered_at, updated_at,
                is_autonomous_flashing_allowed, can_execute_firmware,
                can_bypass_policy_gate, scan_proves_safe
            ) VALUES (
                'bad-row', 'v', 'Vendor', 'CPU_SOC',
                'CROSS_ARCH', 'CROSS_PLATFORM', 'VENDOR_MANAGED',
                'VENDOR_VERIFIED', 'TLS_ALLOWLISTED_VENDOR', 'https://support.apple.com',
                'text/markdown', 'SoC', 'SoC', '2026-11-26T00:00:00Z', '2026-11-26T00:00:00Z',
                1, 0, 0, 0
            );
            """
        )
    db_conn.rollback()

    migrator = DatabaseMigrator(DatabaseConfig(db_path=":memory:"))
    migrator.rollback_to(40, conn=db_conn)
    tbl = db_conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='hardware_vendor_doc_sources';"
    ).fetchone()
    assert tbl is None


def test_validator_and_cli_subcommand() -> None:
    """Packaging validator and CLI --audit --mock --json pass cleanly."""
    audit = HardwareVendorRegistryValidator.audit()
    assert audit.valid is True, f"Audit failed: {audit.issues}"
    assert audit.scan_proves_safe is False

    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "tools/detect_hardware_vendor_registry.py"),
            "--audit",
            "--mock",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["audit"]["valid"] is True
    assert data["mock"]["ingested_count"] == 6
    assert data["mock"]["is_autonomous_flashing_allowed"] is False
    assert data["mock"]["scan_proves_safe"] is False
