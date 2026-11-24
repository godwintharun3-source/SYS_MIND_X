#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Code Signing & Notarization Evidence Inspector.

Day 094: Extract publisher, signing and notarization evidence where available.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.gui_inventory import GuiAppInventoryCollector
from system_mind.applications.models import ApplicationProfile, ComponentOwnership
from system_mind.applications.signing_evidence import (
    NotarizationStatus,
    SigningEvidence,
    SigningEvidenceExtractor,
    SigningEvidenceReport,
)
from system_mind.packaging.signing_evidence import SigningEvidenceValidator


def main() -> int:
    """CLI Entrypoint for Day 094 Code Signing & Notarization Evidence Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Code Signing & Notarization Evidence Inspector (Day 094)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 094 packaging and invariant audit")
    parser.add_argument("--scan", type=str, metavar="PATH", help="Inspect bundle or binary path for signing evidence")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock signing evidence snapshot")
    parser.add_argument("--enrich", type=str, metavar="PATH", help="Generate profile for path and enrich with signing evidence")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.scan, args.mock, args.enrich]):
        parser.print_help()
        return 0

    if args.audit:
        result = SigningEvidenceValidator.audit(ROOT_DIR)
        if args.json:
            print(json.dumps({
                "valid": result.valid,
                "issues": list(result.issues),
                "module_present": result.module_present,
                "design_note_present": result.design_note_present,
                "tool_present": result.tool_present,
                "ast_safety_valid": result.ast_safety_valid,
                "charter_invariants_valid": result.charter_invariants_valid,
                "functional_verification_valid": result.functional_verification_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=" * 70)
            print("SYSTEM MIND X — Day 094 Signing & Notarization Evidence Packaging Audit")
            print("=" * 70)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-03/04):  {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 70)
        return 0 if result.valid else 1

    extractor = SigningEvidenceExtractor()

    if args.mock:
        mock_targets = ["com.apple.Safari", "com.microsoft.VSCode", "unsigned_cli_tool", "adhoc_cli_tool"]
        items = [extractor.generate_mock_evidence(t) for t in mock_targets]
        report = SigningEvidenceReport(
            collection_timestamp="2026-11-24T00:00:00Z",
            target_count=len(items),
            items=items,
            valid_signed_count=sum(1 for i in items if i.is_signed),
            notarized_count=sum(1 for i in items if i.is_notarized),
            unsigned_count=sum(1 for i in items if i.status.value == "UNSIGNED"),
            adhoc_count=sum(1 for i in items if i.status.value == "ADHOC"),
            scan_proves_safe=False,
        )
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            print("=" * 70)
            print("SYSTEM MIND X — Mock Signing Evidence Snapshot")
            print("=" * 70)
            print(f"Target Count:       {report.target_count}")
            print(f"Signed Valid:       {report.valid_signed_count}")
            print(f"Notarized:          {report.notarized_count}")
            print(f"Unsigned:           {report.unsigned_count}")
            print(f"Ad-hoc:             {report.adhoc_count}")
            print(f"Scan != Safe:       {report.scan_proves_safe}")
            print("-" * 70)
            for item in report.items:
                print(f"[{item.target_type}] {item.bundle_id or item.target_path}")
                print(f"  Authority:       {item.authority.value}")
                print(f"  Status:          {item.status.value}")
                print(f"  Publisher:       {item.publisher_name or '(none)'}")
                print(f"  Team ID:         {item.team_id or '(none)'}")
                print(f"  Notarization:    {item.notarization_status.value}")
                print(f"  Hardened:        {item.is_hardened_runtime}")
                print(f"  Entitlements:    {len(item.declared_entitlements)}")
            print("=" * 70)
        return 0

    if args.scan:
        target = Path(args.scan).expanduser()
        try:
            evidence = extractor.extract_signing_evidence(target)
        except ValueError as err:
            print(f"Error (Privacy Boundary SC-04): {err}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"Error extracting signing evidence: {exc}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(evidence.to_dict(), indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Signing Evidence: {target.name}")
            print("=" * 70)
            print(f"Target Path:        {evidence.target_path}")
            print(f"Target Type:        {evidence.target_type}")
            print(f"Bundle ID:          {evidence.bundle_id or '(none)'}")
            print(f"Executable:         {evidence.executable_path or '(none)'}")
            print(f"Authority:          {evidence.authority.value}")
            print(f"Status:             {evidence.status.value}")
            print(f"Publisher Name:     {evidence.publisher_name or '(none)'}")
            print(f"Team Identifier:    {evidence.team_id or '(none)'}")
            print(f"CDHash:             {evidence.cdhash or '(none)'}")
            print(f"Hardened Runtime:   {evidence.is_hardened_runtime}")
            print(f"Notarization:       {evidence.notarization_status.value}")
            print(f"Signature Valid:    {evidence.is_valid}")
            print(f"Scan != Safe:       {evidence.scan_proves_safe}")
            if evidence.authorities:
                print("\nCertificate Chain:")
                for auth in evidence.authorities:
                    print(f"  - {auth}")
            if evidence.declared_entitlements:
                print(f"\nDeclared Entitlements ({len(evidence.declared_entitlements)}):")
                for ent in evidence.declared_entitlements:
                    print(f"  - {ent}")
            print("=" * 70)
        return 0

    if args.enrich:
        target = Path(args.enrich).expanduser()
        try:
            # Check if bundle or binary
            if target.is_dir() and target.suffix == ".app":
                profile = GuiAppInventoryCollector.scan_single_bundle(target)
            else:
                profile = None

            if profile is None:
                print(f"Could not construct profile for target: {target}", file=sys.stderr)
                return 1

            enriched = extractor.enrich_application_profile(profile)
        except ValueError as err:
            print(f"Error (Privacy Boundary SC-04): {err}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"Error enriching application profile: {exc}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(enriched.to_dict(), indent=2))
        else:
            print("=" * 70)
            print(f"SYSTEM MIND X — Enriched Application Profile: {enriched.display_name}")
            print("=" * 70)
            print(f"App ID:             {enriched.app_id}")
            print(f"Bundle ID:          {enriched.bundle_id}")
            print(f"Ownership:          {enriched.ownership.value}")
            print(f"Excluded Updates:   {enriched.is_excluded_from_autonomous_updates}")
            print(f"Publisher:          {enriched.publisher_name or '(none)'}")
            print(f"Team ID:            {enriched.team_id or '(none)'}")
            print(f"Signing Authority:  {enriched.signing_authority.value}")
            print(f"Signature Status:   {enriched.signature_status.value}")
            print(f"Entitlements:       {len(enriched.declared_entitlements)}")
            print(f"Metadata Keys:      {list(enriched.metadata.keys())}")
            print(f"Scan != Safe:       {enriched.scan_proves_safe}")
            print("=" * 70)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
