"""Packaging and safety invariant validator for Day 094 Code Signing and Notarization Evidence."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent


@dataclass(frozen=True)
class SigningEvidenceAuditResult:
    """Outcome of auditing Day 094 signing and notarization evidence components."""

    valid: bool
    issues: tuple[str, ...]
    module_present: bool
    design_note_present: bool
    tool_present: bool
    ast_safety_valid: bool
    charter_invariants_valid: bool
    functional_verification_valid: bool
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is NEVER True."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")


class SigningEvidenceValidator:
    """Audits completeness, safety, and packaging of Day 094 signing evidence components."""

    REQUIRED_FILES = [
        Path("src/system_mind/applications/signing_evidence.py"),
        Path("src/system_mind/applications/models.py"),
        Path("src/system_mind/applications/profile.py"),
        Path("docs/design/DAY_094_EXTRACT_PUBLISHER_SIGNING_AND_NOTARIZATION_EVIDENCE.md"),
        Path("tools/detect_signing_evidence.py"),
    ]

    @classmethod
    def audit(cls, root_dir: Optional[Path] = None) -> SigningEvidenceAuditResult:
        """Executes comprehensive packaging audit across signing evidence components."""
        base = root_dir or ROOT_DIR
        issues: List[str] = []

        # 1. Verify required files
        for req in cls.REQUIRED_FILES:
            full_path = base / req
            if not full_path.is_file():
                issues.append(f"Missing required component file: {req}")

        signing_module = base / Path("src/system_mind/applications/signing_evidence.py")
        design_note = base / Path("docs/design/DAY_094_EXTRACT_PUBLISHER_SIGNING_AND_NOTARIZATION_EVIDENCE.md")
        tool_file = base / Path("tools/detect_signing_evidence.py")

        module_present = signing_module.is_file()
        design_note_present = design_note.is_file()
        tool_present = tool_file.is_file()

        # 2. AST Safety Analysis (SC-01: Zero Ambient Shell)
        ast_safety_valid = True
        python_files_to_check = [
            signing_module,
            base / Path("src/system_mind/packaging/signing_evidence.py"),
            tool_file,
        ]

        for py_path in python_files_to_check:
            if not py_path.is_file():
                continue
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        # Detect shell=True
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                issues.append(f"AST Safety Violation (SC-01): shell=True in {py_path}")
                                ast_safety_valid = False
                        # Detect os.system
                        if isinstance(node.func, ast.Attribute) and node.func.attr == "system":
                            if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                                issues.append(f"AST Safety Violation (SC-01): os.system in {py_path}")
                                ast_safety_valid = False
            except Exception as exc:
                issues.append(f"AST parsing error in {py_path}: {exc}")
                ast_safety_valid = False

        # 3. Charter Invariants Verification
        charter_invariants_valid = True
        try:
            from system_mind.applications.signing_evidence import (
                NotarizationStatus,
                SigningEvidence,
                SigningEvidenceExtractor,
                SigningEvidenceReport,
            )

            # Invariant SC-03: SigningEvidence must reject scan_proves_safe=True
            try:
                SigningEvidence(
                    target_path="/Applications/Test.app",
                    target_type="BUNDLE",
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): SigningEvidence accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-03: SigningEvidenceReport must reject scan_proves_safe=True
            try:
                SigningEvidenceReport(
                    collection_timestamp="2026-11-24T00:00:00Z",
                    target_count=0,
                    scan_proves_safe=True,  # type: ignore
                )
                issues.append("Charter Invariant Failure (SC-03): SigningEvidenceReport accepted scan_proves_safe=True.")
                charter_invariants_valid = False
            except ValueError:
                pass  # Correctly rejected

            # Invariant SC-04: validate_privacy_boundary must reject personal folders and documents
            forbidden_cases = [
                Path.home() / "Documents" / "Test.app",
                Path.home() / ".ssh" / "id_rsa",
                Path.home() / "Desktop" / "Secret.app",
                Path("/tmp/some_contract.docx"),
            ]
            for forbidden_path in forbidden_cases:
                try:
                    SigningEvidenceExtractor.validate_privacy_boundary(forbidden_path)
                    issues.append(f"Charter Invariant Failure (SC-04): validate_privacy_boundary accepted {forbidden_path}.")
                    charter_invariants_valid = False
                except ValueError:
                    pass  # Correctly rejected

        except ImportError as exc:
            issues.append(f"Failed to import signing_evidence module: {exc}")
            charter_invariants_valid = False

        # 4. Functional Verification
        functional_verification_valid = True
        try:
            from system_mind.applications.models import (
                ApplicationProfile,
                ApplicationType,
                AppProfileCategory,
                ComponentOwnership,
                InstallScope,
                SignatureStatus,
                SigningAuthority,
            )
            from system_mind.applications.signing_evidence import (
                NotarizationStatus,
                SigningEvidence,
                SigningEvidenceExtractor,
            )

            extractor = SigningEvidenceExtractor()

            # Verify mock evidence generation
            mock_apple = extractor.generate_mock_evidence("com.apple.Safari")
            if mock_apple.authority != SigningAuthority.APPLE_PLATFORM or not mock_apple.is_signed:
                issues.append("Functional Verification Failed: mock_apple evidence did not verify as APPLE_PLATFORM signed.")
                functional_verification_valid = False

            mock_dev = extractor.generate_mock_evidence("com.example.app")
            if mock_dev.authority != SigningAuthority.DEVELOPER_ID or mock_dev.team_id != "EXAMP12345":
                issues.append("Functional Verification Failed: mock_dev evidence did not verify as DEVELOPER_ID.")
                functional_verification_valid = False

            # Verify profile enrichment and SC-02 preservation
            user_profile = ApplicationProfile(
                app_id="com.example.userapp",
                display_name="User App",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/UserApp.app",
                executable_path="/Applications/UserApp.app/Contents/MacOS/UserApp",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="HOMEBREW_CASK",
                is_excluded_from_autonomous_updates=True,
                category=AppProfileCategory.USER_DESKTOP_GUI,
                scan_proves_safe=False,
            )

            enriched = extractor.enrich_application_profile(user_profile, mock_dev)
            if enriched.ownership != ComponentOwnership.USER_MANAGED:
                issues.append("Functional Verification Failed: ComponentOwnership changed from USER_MANAGED.")
                functional_verification_valid = False
            if not enriched.is_excluded_from_autonomous_updates:
                issues.append("Functional Verification Failed (SC-02): is_excluded_from_autonomous_updates must remain True.")
                functional_verification_valid = False
            if enriched.publisher_name != "Example Software Corp" or enriched.team_id != "EXAMP12345":
                issues.append("Functional Verification Failed: profile publisher or team_id not enriched.")
                functional_verification_valid = False
            if enriched.scan_proves_safe is not False:
                issues.append("Functional Verification Failed (SC-03): scan_proves_safe is not False.")
                functional_verification_valid = False

            # Verify codesign parsing
            raw_codesign = (
                "Executable=/Applications/Test.app/Contents/MacOS/Test\n"
                "Identifier=com.test.app\n"
                "Format=app bundle with Mach-O thin (arm64)\n"
                "CodeDirectory v=20500 size=1000 flags=0x10000(runtime) hashes=20+5 location=embedded\n"
                "Authority=Developer ID Application: Test Org (ABCDE12345)\n"
                "Authority=Developer ID Certification Authority\n"
                "Authority=Apple Root CA\n"
                "TeamIdentifier=ABCDE12345\n"
                "CDHash=1234567890abcdef1234567890abcdef12345678\n"
            )
            parsed_details = extractor.parse_codesign_details(raw_codesign)
            if (
                parsed_details["bundle_id"] != "com.test.app"
                or parsed_details["team_id"] != "ABCDE12345"
                or not parsed_details["is_hardened_runtime"]
            ):
                issues.append("Functional Verification Failed: parse_codesign_details failed.")
                functional_verification_valid = False

            # Verify entitlements plist parsing
            xml_sample = (
                b'<?xml version="1.0" encoding="UTF-8"?>\n'
                b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                b'<plist version="1.0">\n'
                b'<dict>\n'
                b'    <key>com.apple.security.app-sandbox</key>\n'
                b'    <true/>\n'
                b'    <key>com.apple.security.network.client</key>\n'
                b'    <true/>\n'
                b'</dict>\n'
                b'</plist>'
            )
            parsed_entitlements = extractor.parse_entitlements_xml(xml_sample)
            if "com.apple.security.app-sandbox" not in parsed_entitlements:
                issues.append("Functional Verification Failed: parse_entitlements_xml failed.")
                functional_verification_valid = False

        except Exception as exc:
            issues.append(f"Functional verification failed with exception: {exc}")
            functional_verification_valid = False

        overall_valid = (
            module_present
            and design_note_present
            and tool_present
            and ast_safety_valid
            and charter_invariants_valid
            and functional_verification_valid
            and len(issues) == 0
        )

        return SigningEvidenceAuditResult(
            valid=overall_valid,
            issues=tuple(issues),
            module_present=module_present,
            design_note_present=design_note_present,
            tool_present=tool_present,
            ast_safety_valid=ast_safety_valid,
            charter_invariants_valid=charter_invariants_valid,
            functional_verification_valid=functional_verification_valid,
            scan_proves_safe=False,
        )
