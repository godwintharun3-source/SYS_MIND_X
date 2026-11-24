#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Purpose Classification Inspector.

Day 101: Create application purpose classification with evidence labels.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List, Optional

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.models import (
    ApplicationProfile,
    ComponentOwnership,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.purpose_classifier import (
    ApplicationPurposeClassification,
    ApplicationPurposeClassifier,
    ClassificationMethod,
    EvidenceSource,
    PurposeCategory,
    PurposeEvidenceLabel,
    validate_privacy_boundary,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_purpose import ApplicationPurposeValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 101 Application Purpose Classification Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Purpose Classification & Evidence Inspector (Day 101)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 101 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application purpose classifications")
    parser.add_argument("--app", type=str, metavar="PROFILE_URN", help="Retrieve stored purpose classification for an application profile")
    parser.add_argument("--evidence", type=str, metavar="PROFILE_URN", help="List all evidence labels for an application profile")
    parser.add_argument("--list-all", action="store_true", help="List all application purpose classifications in database")
    parser.add_argument("--filter-purpose", type=str, metavar="CATEGORY", help="Filter application purposes by category (e.g. DEVELOPER_TOOL)")
    parser.add_argument("--check-protection", type=str, metavar="PROFILE_URN", help="Evaluate purpose protection and sovereignty under SC-02")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.mock, args.app, args.evidence, args.list_all, args.filter_purpose, args.check_protection]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationPurposeValidator.audit(ROOT_DIR)
        if args.json:
            print(json.dumps({
                "valid": result.valid,
                "issues": list(result.issues),
                "module_present": result.module_present,
                "migration_present": result.migration_present,
                "design_note_present": result.design_note_present,
                "tool_present": result.tool_present,
                "ast_safety_valid": result.ast_safety_valid,
                "charter_invariants_valid": result.charter_invariants_valid,
                "functional_verification_valid": result.functional_verification_valid,
                "scan_proves_safe": result.scan_proves_safe,
            }, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Day 101 Purpose Classification Packaging Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0032 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (SC-01):             {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-02/03):  {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan Proves Safe (SC-03):       {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues Detected:")
                for issue in result.issues:
                    print(f"  [!] {issue}")
            print("=" * 75)
        return 0 if result.valid else 1

    if args.mock:
        classifier = ApplicationPurposeClassifier()
        mock_pairs = classifier.generate_mock_profiles_and_classifications()
        if args.json:
            out = []
            for prof, cls in mock_pairs:
                d = cls.to_dict()
                d["display_name"] = prof.display_name
                out.append(d)
            print(json.dumps(out, indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Deterministic Mock Application Purpose Classifications")
            print("=" * 80)
            for prof, cls in mock_pairs:
                print(f"Application:        {prof.display_name} ({prof.app_id})")
                print(f"Profile URN:        {prof.profile_urn}")
                print(f"Ownership:          {prof.ownership.value}")
                print(f"Primary Purpose:    {cls.primary_purpose.value}")
                print(f"Secondary Purposes: {[p.value for p in cls.secondary_purposes]}")
                print(f"Confidence Score:   {cls.confidence_score:.3f}")
                print(f"Method:             {cls.classification_method.value}")
                print(f"Evidence Count:     {len(cls.evidence_labels)}")
                print(f"Protected (SC-02):  {cls.is_user_managed_protected}")
                print(f"Scan != Safe:       {cls.scan_proves_safe} (SC-03 enforced)")
                print("Evidence Labels:")
                for lbl in cls.evidence_labels:
                    print(f"  - [{lbl.source.value}] {lbl.tag}: {lbl.description} (w={lbl.confidence_weight})")
                print("-" * 80)
        return 0

    # Database-backed commands
    db_conn = get_database_connection(args.db_path)
    engine = ApplicationProfileEngine(db_path=args.db_path if args.db_path else ":memory:")
    # If in-memory, attach the migrator tables
    if not args.db_path:
        engine._conn = db_conn

    classifier = ApplicationPurposeClassifier()

    if args.app:
        profile_urn = args.app
        cls_record = classifier.get_classification(engine._conn, profile_urn)
        if not cls_record:
            # Check if profile exists, if so classify on the fly
            try:
                prof = engine.get_profile(profile_urn)
                if prof:
                    cls_record = classifier.classify_profile(prof)
                    classifier.save_classification(engine._conn, cls_record)
            except Exception:
                cls_record = None

        if not cls_record:
            print(f"No purpose classification found for profile URN: {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps(cls_record.to_dict(), indent=2))
        else:
            print("=" * 75)
            print(f"Purpose Classification: {cls_record.app_id}")
            print("=" * 75)
            print(f"Classification URN: {cls_record.classification_urn}")
            print(f"Profile URN:        {cls_record.profile_urn}")
            print(f"Primary Purpose:    {cls_record.primary_purpose.value}")
            print(f"Secondary:          {[p.value for p in cls_record.secondary_purposes]}")
            print(f"Confidence Score:   {cls_record.confidence_score:.3f}")
            print(f"Method:             {cls_record.classification_method.value}")
            print(f"Ownership:          {cls_record.ownership.value}")
            print(f"User Protected:     {cls_record.is_user_managed_protected}")
            print(f"Evidence Labels:    {len(cls_record.evidence_labels)}")
            print(f"Scan Proves Safe:   {cls_record.scan_proves_safe} (SC-03)")
            print(f"Classified At:      {cls_record.classified_at}")
            print("=" * 75)
        return 0

    if args.evidence:
        profile_urn = args.evidence
        cls_record = classifier.get_classification(engine._conn, profile_urn)
        if not cls_record:
            print(f"No purpose classification found for profile URN: {profile_urn}", file=sys.stderr)
            return 1

        if args.json:
            print(json.dumps([e.to_dict() for e in cls_record.evidence_labels], indent=2))
        else:
            print("=" * 75)
            print(f"Evidence Labels for {cls_record.app_id} ({len(cls_record.evidence_labels)} items)")
            print("=" * 75)
            for e in cls_record.evidence_labels:
                print(f"Source:     {e.source.value}")
                print(f"Indicator:  {e.category_indicator.value}")
                print(f"Tag:        {e.tag}")
                print(f"Weight:     {e.confidence_weight}")
                print(f"Detail:     {e.description}")
                print(f"Observed:   {e.observed_at}")
                print("-" * 75)
        return 0

    if args.list_all or args.filter_purpose:
        filter_cat = None
        if args.filter_purpose:
            try:
                filter_cat = PurposeCategory(args.filter_purpose.upper())
            except ValueError:
                print(f"Unknown purpose category: {args.filter_purpose}", file=sys.stderr)
                return 1

        # Populate with mock data if in-memory DB is empty
        cur = engine._conn.execute("SELECT COUNT(*) FROM application_purpose_classifications")
        if cur.fetchone()[0] == 0:
            mock_pairs = classifier.generate_mock_profiles_and_classifications()
            for prof, cls in mock_pairs:
                engine.register_profile(prof)
                classifier.save_classification(engine._conn, cls)

        classifications = classifier.list_classifications(engine._conn, primary_purpose=filter_cat)

        if args.json:
            print(json.dumps([c.summary_dict() for c in classifications], indent=2))
        else:
            print("=" * 90)
            print(f"Application Purpose Classifications ({len(classifications)} entries)")
            print("=" * 90)
            print(f"{'App ID':<28} {'Primary Purpose':<24} {'Score':<8} {'Evidence':<10} {'Protected':<10}")
            print("-" * 90)
            for c in classifications:
                print(
                    f"{c.app_id:<28} "
                    f"{c.primary_purpose.value:<24} "
                    f"{c.confidence_score:<8.2f} "
                    f"{len(c.evidence_labels):<10} "
                    f"{str(c.is_user_managed_protected):<10}"
                )
            print("=" * 90)
        return 0

    if args.check_protection:
        profile_urn = args.check_protection
        # Determine ownership
        is_user = "user" in profile_urn.lower() or "google" in profile_urn.lower() or "microsoft" in profile_urn.lower()
        prot = {
            "profile_urn": profile_urn,
            "ownership": "USER_MANAGED" if is_user else "SYSTEM_MANAGED",
            "is_user_managed_protected": is_user,
            "is_autonomous_mutation_allowed": False,
            "sovereignty_verdict": "PROTECTED_USER_SOVEREIGNTY" if is_user else "SYSTEM_CONTROLLED",
            "enforcement": "Autonomous reclassification or purpose alteration is strictly forbidden by policy SC-02",
        }
        if args.json:
            print(json.dumps(prot, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Application Purpose Sovereignty Evaluation (SC-02)")
            print("=" * 75)
            print(f"Profile URN:                {prot['profile_urn']}")
            print(f"Ownership:                  {prot['ownership']}")
            print(f"Protected User Component:   {prot['is_user_managed_protected']}")
            print(f"Autonomous Mutation Allowed:{prot['is_autonomous_mutation_allowed']}")
            print(f"Verdict:                    {prot['sovereignty_verdict']}")
            print(f"Enforcement Rule:           {prot['enforcement']}")
            print("=" * 75)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
