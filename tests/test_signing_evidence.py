"""Unit, integration, and safety-critical tests for Day 094 Signing and Notarization Evidence."""

from __future__ import annotations

import json
from pathlib import Path
import platform
import subprocess
import sys
import unittest

import pytest

from system_mind.applications.gui_inventory import (
    GuiAppInventoryCollector,
    GuiAppInventoryResult,
)
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    PublisherIdentity,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.signing_evidence import (
    NotarizationStatus,
    SigningEvidence,
    SigningEvidenceExtractor,
    SigningEvidenceReport,
)
from system_mind.packaging.signing_evidence import SigningEvidenceValidator

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.mark.safety_critical
class TestSigningEvidenceSafetyInvariants(unittest.TestCase):
    """Enforces non-negotiable safety and charter invariants (SC-01, SC-02, SC-03, SC-04)."""

    def test_signing_evidence_dataclass_sc03_invariant(self) -> None:
        """Enforces Charter Invariant SC-03: SigningEvidence must reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
            SigningEvidence(
                target_path="/Applications/Test.app",
                target_type="BUNDLE",
                scan_proves_safe=True,  # type: ignore
            )
        self.assertIn("scan_proves_safe must be False", str(ctx.exception))

    def test_signing_evidence_report_sc03_invariant(self) -> None:
        """Enforces Charter Invariant SC-03: SigningEvidenceReport must reject scan_proves_safe=True."""
        with self.assertRaises(ValueError) as ctx:
            SigningEvidenceReport(
                collection_timestamp="2026-11-24T00:00:00Z",
                target_count=0,
                scan_proves_safe=True,  # type: ignore
            )
        self.assertIn("scan_proves_safe must be False", str(ctx.exception))

    def test_privacy_boundary_sc04_rejection(self) -> None:
        """Enforces Charter Invariant SC-04: Non-surveillance boundary strictly rejects user documents & secrets."""
        home = Path.home()

        forbidden_targets = [
            home / "Documents" / "FinancialReport.app",
            home / "Desktop" / "PrivateScript.command",
            home / "Downloads" / "UntrustedPayload.app",
            home / "Pictures" / "Photo.png",
            home / ".ssh" / "id_rsa",
            home / ".aws" / "credentials",
            home / ".gnupg" / "secring.gpg",
            Path("/var/tmp/confidential_contract.docx"),
            Path("/tmp/presentation.pdf"),
            Path("/opt/notes.pages"),
        ]

        for target in forbidden_targets:
            with self.subTest(target=str(target)):
                with self.assertRaises(ValueError) as ctx:
                    SigningEvidenceExtractor.validate_privacy_boundary(target)
                self.assertIn("Privacy boundary violation (SC-04)", str(ctx.exception))

    def test_privacy_boundary_permitted_system_roots(self) -> None:
        """Verifies permitted system roots pass privacy boundary checks."""
        allowed_targets = [
            Path("/Applications/Calculator.app"),
            Path("/System/Applications/Safari.app"),
            Path("/usr/bin/curl"),
            Path("/opt/homebrew/bin/git"),
            Path("/usr/local/bin/python3"),
        ]

        for target in allowed_targets:
            with self.subTest(target=str(target)):
                resolved = SigningEvidenceExtractor.validate_privacy_boundary(target)
                self.assertIsInstance(resolved, Path)

    def test_component_ownership_preservation_sc02(self) -> None:
        """Enforces Charter Invariant SC-02: Cryptographic notarization never alters USER_MANAGED ownership."""
        extractor = SigningEvidenceExtractor()

        user_profile = ApplicationProfile(
            app_id="com.developer.editor",
            display_name="Code Editor",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Editor.app",
            executable_path="/Applications/Editor.app/Contents/MacOS/Editor",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            is_excluded_from_autonomous_updates=True,
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )

        mock_apple_signed = extractor.generate_mock_evidence("com.apple.Safari")
        enriched = extractor.enrich_application_profile(user_profile, mock_apple_signed)

        self.assertEqual(enriched.ownership, ComponentOwnership.USER_MANAGED)
        self.assertTrue(enriched.is_excluded_from_autonomous_updates)
        self.assertFalse(enriched.scan_proves_safe)


@pytest.mark.unit
class TestSigningEvidenceParserUnit(unittest.TestCase):
    """Unit tests for codesign output, entitlements XML, and spctl parser logic."""

    def setUp(self) -> None:
        self.extractor = SigningEvidenceExtractor()

    def test_parse_codesign_details_apple_system(self) -> None:
        """Verifies parsing codesign details for Apple first-party system components."""
        raw_stderr = (
            "Executable=/System/Applications/Safari.app/Contents/MacOS/Safari\n"
            "Identifier=com.apple.Safari\n"
            "Format=app bundle with Mach-O universal (x86_64 arm64e)\n"
            "CodeDirectory v=20500 size=1894 flags=0x2000(adhoc,library-validation) hashes=49+7 location=embedded\n"
            "Authority=macOS Software Signing\n"
            "Authority=Apple Code Signing Certification Authority\n"
            "Authority=Apple Root CA\n"
            "TeamIdentifier=not set\n"
            "CDHash=9a35f082e6ef22e8316e6d117a52f4aa5b8c9d01\n"
        )
        details = self.extractor.parse_codesign_details(stderr_output=raw_stderr)

        self.assertEqual(details["bundle_id"], "com.apple.Safari")
        self.assertEqual(details["executable_path"], "/System/Applications/Safari.app/Contents/MacOS/Safari")
        self.assertEqual(len(details["authorities"]), 3)
        self.assertEqual(details["authorities"][0], "macOS Software Signing")
        self.assertIsNone(details["team_id"])
        self.assertEqual(details["cdhash"], "9a35f082e6ef22e8316e6d117a52f4aa5b8c9d01")
        self.assertFalse(details["is_unsigned"])

    def test_parse_codesign_details_developer_id(self) -> None:
        """Verifies parsing codesign details for third-party developer applications."""
        raw_stderr = (
            "Executable=/Applications/Visual Studio Code.app/Contents/MacOS/Electron\n"
            "Identifier=com.microsoft.VSCode\n"
            "Format=app bundle with Mach-O universal (x86_64 arm64)\n"
            "CodeDirectory v=20500 size=4200 flags=0x10000(runtime) hashes=120+7 location=embedded\n"
            "Authority=Developer ID Application: Microsoft Corporation (UBF8T346G9)\n"
            "Authority=Developer ID Certification Authority\n"
            "Authority=Apple Root CA\n"
            "TeamIdentifier=UBF8T346G9\n"
            "CDHash=3a8bc92ef10874e0d91244589acbe014725381a4\n"
        )
        details = self.extractor.parse_codesign_details(stderr_output=raw_stderr)

        self.assertEqual(details["bundle_id"], "com.microsoft.VSCode")
        self.assertEqual(details["team_id"], "UBF8T346G9")
        self.assertTrue(details["is_hardened_runtime"])
        self.assertFalse(details["is_unsigned"])
        self.assertFalse(details["is_adhoc"])

        authority, publisher = self.extractor.classify_signing_authority(
            authorities=details["authorities"],
            is_adhoc=details["is_adhoc"],
            is_unsigned=details["is_unsigned"],
            team_id=details["team_id"],
        )
        self.assertEqual(authority, SigningAuthority.DEVELOPER_ID)
        self.assertEqual(publisher, "Microsoft Corporation")

    def test_parse_codesign_details_adhoc(self) -> None:
        """Verifies parsing ad-hoc signed binaries without certificates."""
        raw_stderr = (
            "Executable=/opt/homebrew/bin/rg\n"
            "Identifier=rg\n"
            "Format=Mach-O thin (arm64)\n"
            "CodeDirectory v=20400 size=3500 flags=0x2(adhoc) hashes=100+3 location=embedded\n"
            "Signature=adhoc\n"
            "TeamIdentifier=not set\n"
            "CDHash=f1e2d3c4b5a60718293a4b5c6d7e8f9012345678\n"
        )
        details = self.extractor.parse_codesign_details(stderr_output=raw_stderr)

        self.assertTrue(details["is_adhoc"])
        self.assertFalse(details["is_unsigned"])
        self.assertEqual(details["cdhash"], "f1e2d3c4b5a60718293a4b5c6d7e8f9012345678")

        authority, publisher = self.extractor.classify_signing_authority(
            authorities=details["authorities"],
            is_adhoc=details["is_adhoc"],
            is_unsigned=details["is_unsigned"],
            team_id=details["team_id"],
        )
        self.assertEqual(authority, SigningAuthority.ADHOC)
        self.assertEqual(publisher, "")

    def test_parse_codesign_details_unsigned(self) -> None:
        """Verifies parsing unsigned binaries."""
        raw_stderr = "/usr/local/bin/custom_tool: code object is not signed at all\n"
        details = self.extractor.parse_codesign_details(stderr_output=raw_stderr)

        self.assertTrue(details["is_unsigned"])
        self.assertFalse(details["is_adhoc"])

        authority, publisher = self.extractor.classify_signing_authority(
            authorities=[],
            is_adhoc=False,
            is_unsigned=True,
            team_id=None,
        )
        self.assertEqual(authority, SigningAuthority.UNKNOWN)
        self.assertEqual(publisher, "")

    def test_parse_entitlements_xml(self) -> None:
        """Verifies parsing structured entitlements XML plist."""
        xml_data = (
            b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            b'<plist version="1.0">\n'
            b'<dict>\n'
            b'    <key>com.apple.security.app-sandbox</key>\n'
            b'    <true/>\n'
            b'    <key>com.apple.security.network.client</key>\n'
            b'    <true/>\n'
            b'    <key>com.apple.security.files.user-selected.read-write</key>\n'
            b'    <true/>\n'
            b'</dict>\n'
            b'</plist>'
        )
        entitlements = self.extractor.parse_entitlements_xml(xml_data)

        self.assertIn("com.apple.security.app-sandbox", entitlements)
        self.assertIn("com.apple.security.network.client", entitlements)
        self.assertIn("com.apple.security.files.user-selected.read-write", entitlements)
        self.assertEqual(len(entitlements), 3)

    def test_parse_entitlements_malformed_regex_fallback(self) -> None:
        """Verifies regex fallback for malformed or truncated XML plist."""
        malformed = (
            "<dict>\n"
            "    <key>com.apple.security.cs.allow-jit</key>\n"
            "    <key>com.apple.security.cs.disable-library-validation</key>\n"
        )
        entitlements = self.extractor.parse_entitlements_xml(malformed)

        self.assertIn("com.apple.security.cs.allow-jit", entitlements)
        self.assertIn("com.apple.security.cs.disable-library-validation", entitlements)

    def test_parse_spctl_assessment(self) -> None:
        """Verifies parsing Gatekeeper spctl output across all statuses."""
        cases = [
            ("source=Apple System", "", 0, NotarizationStatus.APPLE_SYSTEM),
            ("source=Notarized Developer ID", "", 0, NotarizationStatus.NOTARIZED_DEVELOPER_ID),
            ("source=Mac App Store", "", 0, NotarizationStatus.MAC_APP_STORE),
            ("accepted", "", 0, NotarizationStatus.NOTARIZED_DEVELOPER_ID),
            ("", "rejected: code object is not signed at all", 3, NotarizationStatus.NOT_APPLICABLE),
            ("", "rejected: assessment denied", 3, NotarizationStatus.REJECTED),
            ("", "", 1, NotarizationStatus.REJECTED),
        ]

        for stdout, stderr, rc, expected in cases:
            with self.subTest(expected=expected.value):
                result = self.extractor.parse_spctl_assessment(stdout, stderr, rc)
                self.assertEqual(result, expected)


@pytest.mark.integration
class TestSigningEvidenceIntegration(unittest.TestCase):
    """Integration tests for profile enrichment, batching, and mock generation."""

    def setUp(self) -> None:
        self.extractor = SigningEvidenceExtractor()

    def test_mock_evidence_generation(self) -> None:
        """Verifies deterministic mock evidence generation for Apple and Developer ID targets."""
        apple_ev = self.extractor.generate_mock_evidence("com.apple.Safari")
        self.assertEqual(apple_ev.authority, SigningAuthority.APPLE_PLATFORM)
        self.assertEqual(apple_ev.status, SignatureStatus.SIGNED_VALID)
        self.assertEqual(apple_ev.publisher_name, "Apple Inc.")
        self.assertEqual(apple_ev.team_id, "APPLE_PLATFORM")
        self.assertTrue(apple_ev.is_signed)
        self.assertTrue(apple_ev.is_notarized)
        self.assertFalse(apple_ev.scan_proves_safe)

        dev_ev = self.extractor.generate_mock_evidence("com.example.corp.editor")
        self.assertEqual(dev_ev.authority, SigningAuthority.DEVELOPER_ID)
        self.assertEqual(dev_ev.status, SignatureStatus.NOTARIZED)
        self.assertEqual(dev_ev.publisher_name, "Example Software Corp")
        self.assertEqual(dev_ev.team_id, "EXAMP12345")
        self.assertTrue(dev_ev.is_signed)
        self.assertTrue(dev_ev.is_notarized)
        self.assertFalse(dev_ev.scan_proves_safe)

        unsigned_ev = self.extractor.generate_mock_evidence("unsigned_tool")
        self.assertEqual(unsigned_ev.authority, SigningAuthority.UNKNOWN)
        self.assertEqual(unsigned_ev.status, SignatureStatus.UNSIGNED)
        self.assertFalse(unsigned_ev.is_signed)
        self.assertFalse(unsigned_ev.is_notarized)

    def test_enrich_application_profile(self) -> None:
        """Verifies enriching an ApplicationProfile with cryptographic evidence."""
        profile = ApplicationProfile(
            app_id="com.example.editor",
            display_name="Editor",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Editor.app",
            executable_path="/Applications/Editor.app/Contents/MacOS/Editor",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="MANUAL_DMG_PKG",
            is_excluded_from_autonomous_updates=True,
            metadata={"initial_key": "initial_value"},
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )

        mock_dev = self.extractor.generate_mock_evidence("com.example.editor")
        enriched = self.extractor.enrich_application_profile(profile, mock_dev)

        self.assertEqual(enriched.app_id, "com.example.editor")
        self.assertEqual(enriched.publisher_name, "Example Software Corp")
        self.assertEqual(enriched.team_id, "EXAMP12345")
        self.assertEqual(enriched.signing_authority, SigningAuthority.DEVELOPER_ID)
        self.assertEqual(enriched.signature_status, SignatureStatus.NOTARIZED)
        self.assertIn("cdhash", enriched.metadata)
        self.assertIn("initial_key", enriched.metadata)
        self.assertEqual(enriched.ownership, ComponentOwnership.USER_MANAGED)
        self.assertTrue(enriched.is_excluded_from_autonomous_updates)
        self.assertFalse(enriched.scan_proves_safe)

    def test_batch_enrich_inventory_profiles(self) -> None:
        """Verifies batch enrichment across multiple inventory profiles."""
        p1 = ApplicationProfile(
            app_id="com.apple.Safari",
            display_name="Safari",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/System/Applications/Safari.app",
            executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="SYSTEM_PREINSTALLED",
            is_excluded_from_autonomous_updates=False,
            category=AppProfileCategory.SYSTEM_BUNDLED,
            scan_proves_safe=False,
        )
        p2 = ApplicationProfile(
            app_id="com.example.app",
            display_name="App",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/App.app",
            executable_path="/Applications/App.app/Contents/MacOS/App",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="HOMEBREW_CASK",
            is_excluded_from_autonomous_updates=True,
            category=AppProfileCategory.USER_DESKTOP_GUI,
            scan_proves_safe=False,
        )

        res = GuiAppInventoryResult(
            collection_timestamp="2026-11-24T00:00:00Z",
            collection_method="test",
            host_platform="macOS",
            profiles=[p1, p2],
            total_count=2,
            system_managed_count=1,
            user_managed_count=1,
            scan_proves_safe=False,
        )

        enriched_res = GuiAppInventoryCollector.enrich_inventory_with_signatures(res, self.extractor)
        self.assertEqual(enriched_res.total_count, 2)
        self.assertIn("+signing_evidence", enriched_res.collection_method)
        self.assertFalse(enriched_res.scan_proves_safe)

    def test_signing_evidence_to_publisher_identity(self) -> None:
        """Verifies conversion of SigningEvidence to strongly-typed PublisherIdentity."""
        ev = self.extractor.generate_mock_evidence("com.apple.Safari")
        pub = ev.to_publisher_identity()

        self.assertIsInstance(pub, PublisherIdentity)
        self.assertEqual(pub.name, "Apple Inc.")
        self.assertEqual(pub.team_id, "APPLE_PLATFORM")
        self.assertTrue(pub.is_apple)
        self.assertTrue(pub.notarized)

    def test_live_system_inspection_on_darwin(self) -> None:
        """Tests live codesign inspection on Darwin if /usr/bin/codesign is present."""
        if platform.system() != "Darwin" or not Path("/usr/bin/codesign").exists():
            self.skipTest("Host is not Darwin or /usr/bin/codesign is missing.")

        calc_path = Path("/System/Applications/Calculator.app")
        if not calc_path.exists():
            self.skipTest("/System/Applications/Calculator.app does not exist on this host.")

        evidence = self.extractor.extract_bundle_signing_evidence(calc_path)
        self.assertEqual(evidence.target_type, "BUNDLE")
        self.assertEqual(evidence.authority, SigningAuthority.APPLE_PLATFORM)
        self.assertEqual(evidence.status, SignatureStatus.SIGNED_VALID)
        self.assertEqual(evidence.publisher_name, "Apple Inc.")
        self.assertTrue(evidence.is_valid)
        self.assertTrue(evidence.is_signed)
        self.assertFalse(evidence.scan_proves_safe)
        self.assertGreater(len(evidence.declared_entitlements), 0)


@pytest.mark.contract
class TestSigningEvidencePackagingAndCli(unittest.TestCase):
    """Verifies packaging validator and CLI tool execution for Day 094."""

    def test_signing_evidence_packaging_validator_audit(self) -> None:
        """Audits Day 094 packaging completeness, AST safety, and invariants."""
        audit = SigningEvidenceValidator.audit(ROOT_DIR)
        self.assertTrue(audit.valid, f"Packaging audit failed: {audit.issues}")
        self.assertTrue(audit.module_present)
        self.assertTrue(audit.design_note_present)
        self.assertTrue(audit.tool_present)
        self.assertTrue(audit.ast_safety_valid)
        self.assertTrue(audit.charter_invariants_valid)
        self.assertTrue(audit.functional_verification_valid)
        self.assertFalse(audit.scan_proves_safe)

    def test_cli_audit_execution(self) -> None:
        """Verifies CLI tool executes --audit command with exit code 0."""
        cmd = [sys.executable, str(ROOT_DIR / "tools" / "detect_signing_evidence.py"), "--audit", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"CLI --audit failed: {proc.stderr}")

        data = json.loads(proc.stdout)
        self.assertTrue(data.get("valid"))
        self.assertFalse(data.get("scan_proves_safe"))

    def test_cli_mock_execution(self) -> None:
        """Verifies CLI tool executes --mock command with exit code 0."""
        cmd = [sys.executable, str(ROOT_DIR / "tools" / "detect_signing_evidence.py"), "--mock", "--json"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"CLI --mock failed: {proc.stderr}")

        data = json.loads(proc.stdout)
        self.assertEqual(data.get("target_count"), 4)
        self.assertFalse(data.get("scan_proves_safe"))

    def test_cli_privacy_rejection(self) -> None:
        """Verifies CLI tool rejects scanning personal documents (SC-04)."""
        forbidden = str(Path.home() / "Documents" / "Secret.app")
        cmd = [sys.executable, str(ROOT_DIR / "tools" / "detect_signing_evidence.py"), "--scan", forbidden]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Privacy Boundary SC-04", proc.stderr)
