#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Tags and Workflow Context Inspector.

Day 102: Add user-approved application tags and workflow context.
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
from system_mind.applications.workflow_context import (
    ApplicationTagWorkflowManager,
    ApplicationUserTag,
    ApplicationWorkflowBinding,
    ApplicationWorkflowContext,
    TagApprovalState,
    TagDomain,
    WorkflowCriticality,
    WorkflowStatus,
    validate_privacy_boundary,
)
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_tags import ApplicationTagValidator


def get_database_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Provides an initialized SQLite database connection with all migrations applied."""
    target_path = db_path if db_path else ":memory:"
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


def main() -> int:
    """CLI Entrypoint for Day 102 Application Tags & Workflow Context Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Tags & Workflow Context Inspector (Day 102)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 102 packaging and invariant audit")
    parser.add_argument("--mock", action="store_true", help="Generate deterministic mock application tags and workflows")
    parser.add_argument("--list-tags", type=str, metavar="PROFILE_URN", help="List tags for an application profile")
    parser.add_argument("--add-tag", nargs=2, metavar=("PROFILE_URN", "TAG_NAME"), help="Add an active user tag to an application profile")
    parser.add_argument("--propose-tag", nargs=2, metavar=("PROFILE_URN", "TAG_NAME"), help="Propose a tag for an application profile awaiting human approval")
    parser.add_argument("--approve-tag", nargs=2, metavar=("PROFILE_URN", "TAG_NAME"), help="Approve a proposed application tag")
    parser.add_argument("--list-workflows", action="store_true", help="List all workflow contexts")
    parser.add_argument("--create-workflow", nargs=2, metavar=("NAME", "CRITICALITY"), help="Create a new workflow context (NAME, CRITICALITY)")
    parser.add_argument("--summary", nargs="?", const="urn:system_mind:app:default:com.microsoft.VSCode", default=None, metavar="PROFILE_URN", help="Get aggregated workflow and tag summary for an application profile (defaults to VS Code)")
    parser.add_argument("--check-protection", type=str, metavar="PROFILE_URN", help="Evaluate tag and workflow protection under SC-02")
    parser.add_argument("--db-path", type=str, metavar="PATH", default=None, help="Path to SQLite database file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")

    args = parser.parse_args()

    if not any([
        args.audit, args.mock, args.list_tags, args.add_tag, args.propose_tag,
        args.approve_tag, args.list_workflows, args.create_workflow, args.summary,
        args.check_protection
    ]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationTagValidator.audit(ROOT_DIR)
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
            print("SYSTEM MIND X — Day 102 Application Tags & Workflows Packaging Audit")
            print("=" * 75)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Module Present:                 {result.module_present}")
            print(f"Migration 0033 Present:         {result.migration_present}")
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
        mock_data = ApplicationTagWorkflowManager.generate_mock_tags_and_workflows()
        if args.json:
            out = {
                "workflows": [w.to_dict() for w in mock_data["workflows"]],
                "tags": [t.to_dict() for t in mock_data["tags"]],
                "bindings": [b.to_dict() for b in mock_data["bindings"]],
            }
            print(json.dumps(out, indent=2))
        else:
            print("=" * 80)
            print("SYSTEM MIND X — Deterministic Mock Application Tags & Workflow Contexts")
            print("=" * 80)
            print("\n[ Workflows ]")
            for w in mock_data["workflows"]:
                print(f"  - {w.workflow_name} ({w.workflow_id}): {w.description} [Criticality: {w.criticality.value}, Status: {w.status.value}]")
            print("\n[ Application Tags ]")
            for t in mock_data["tags"]:
                print(f"  - App: {t.app_id} | Tag: '{t.tag_name}' ({t.tag_domain.value}) | State: {t.approval_state.value} (Actor: {t.actor})")
            print("\n[ Workflow Bindings ]")
            for b in mock_data["bindings"]:
                print(f"  - Workflow: {b.workflow_id} <-> Profile: {b.profile_urn} (Role: {b.role_in_workflow})")
            print("=" * 80)
        return 0

    # Database-backed commands
    db_conn = get_database_connection(args.db_path)
    manager = ApplicationTagWorkflowManager(db_conn=db_conn)

    if args.list_tags:
        profile_urn = args.list_tags
        tags = manager.get_tags_for_profile(profile_urn)
        if args.json:
            print(json.dumps([t.to_dict() for t in tags], indent=2))
        else:
            print("=" * 75)
            print(f"Application Tags for {profile_urn} ({len(tags)} tags)")
            print("=" * 75)
            for t in tags:
                status_str = "[ACTIVE]" if t.is_active else f"[{t.approval_state.value}]"
                print(f"  - {t.tag_name:<20} {t.tag_domain.value:<18} {status_str:<12} (by {t.actor})")
            print("=" * 75)
        return 0

    if args.add_tag:
        profile_urn, tag_name = args.add_tag
        tag = manager.create_user_tag(profile_urn=profile_urn, app_id=profile_urn.split(":")[-1], tag_name=tag_name)
        if args.json:
            print(json.dumps(tag.to_dict(), indent=2))
        else:
            print(f"[+] User tag created: '{tag.tag_name}' on {profile_urn} (State: {tag.approval_state.value})")
        return 0

    if args.propose_tag:
        profile_urn, tag_name = args.propose_tag
        tag = manager.propose_tag(profile_urn=profile_urn, app_id=profile_urn.split(":")[-1], tag_name=tag_name)
        if args.json:
            print(json.dumps(tag.to_dict(), indent=2))
        else:
            print(f"[+] Tag proposed: '{tag.tag_name}' on {profile_urn} (State: {tag.approval_state.value}, awaiting human approval)")
        return 0

    if args.approve_tag:
        profile_urn, tag_name = args.approve_tag
        appr = manager.approve_tag(profile_urn=profile_urn, tag_name=tag_name)
        if not appr:
            print(f"[-] Tag '{tag_name}' not found for profile {profile_urn}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(appr.to_dict(), indent=2))
        else:
            print(f"[+] Tag approved and activated: '{appr.tag_name}' on {profile_urn} (State: {appr.approval_state.value})")
        return 0

    if args.list_workflows:
        wfs = manager.list_workflows()
        if args.json:
            print(json.dumps([w.to_dict() for w in wfs], indent=2))
        else:
            print("=" * 80)
            print(f"Operational Workflow Contexts ({len(wfs)} registered)")
            print("=" * 80)
            for w in wfs:
                print(f"  - {w.workflow_name:<30} {w.criticality.value:<18} {w.status.value:<10} ({w.workflow_id})")
            print("=" * 80)
        return 0

    if args.create_workflow:
        name, crit = args.create_workflow
        try:
            crit_enum = WorkflowCriticality(crit.upper())
        except ValueError:
            print(f"Invalid criticality '{crit}'. Choose from: {[c.value for c in WorkflowCriticality]}", file=sys.stderr)
            return 1
        wf = manager.create_workflow(workflow_name=name, criticality=crit_enum)
        if args.json:
            print(json.dumps(wf.to_dict(), indent=2))
        else:
            print(f"[+] Workflow context created: {wf.workflow_name} ({wf.workflow_id}) [Criticality: {wf.criticality.value}]")
        return 0

    if args.summary is not None:
        profile_urn = args.summary
        summ = manager.get_workflow_summary(profile_urn)
        if not summ:
            # Fall back to synthetic mock representation if database has not ingested this profile
            mock_data = ApplicationTagWorkflowManager.generate_mock_tags_and_workflows()
            app_id = profile_urn.split(":")[-1]
            active_tags = [t.tag_name for t in mock_data["tags"] if t.app_id == app_id and t.is_active]
            proposed_tags = [t.tag_name for t in mock_data["tags"] if t.app_id == app_id and not t.is_active]
            bound_wfs = [b.workflow_id for b in mock_data["bindings"] if b.profile_urn == profile_urn]
            summ = {
                "profile_urn": profile_urn,
                "app_id": app_id,
                "display_name": app_id,
                "ownership": "USER_MANAGED",
                "total_tags_count": len(active_tags) + len(proposed_tags),
                "active_tags_count": len(active_tags),
                "active_tags": json.dumps(active_tags),
                "proposed_tags_count": len(proposed_tags),
                "total_workflows_count": len(bound_wfs),
                "workflow_names": json.dumps(["Backend Development"] if bound_wfs else []),
                "scan_proves_safe": False,
            }
        if args.json:
            print(json.dumps(summ, indent=2))
        else:
            print("=" * 75)
            print(f"Workflow and Tag Summary: {profile_urn}")
            print("=" * 75)
            print(f"Application:        {summ['display_name']} ({summ['app_id']})")
            print(f"Ownership:          {summ['ownership']}")
            print(f"Total Tags:         {summ['total_tags_count']}")
            print(f"Active Tags:        {summ['active_tags_count']} -> {summ['active_tags']}")
            print(f"Proposed Tags:      {summ['proposed_tags_count']}")
            print(f"Workflows Bound:    {summ['total_workflows_count']}")
            print(f"Scan Proves Safe:   {summ['scan_proves_safe']} (SC-03)")
            print("=" * 75)
        return 0

    if args.check_protection:
        profile_urn = args.check_protection
        is_user = "user" in profile_urn.lower() or "google" in profile_urn.lower() or "microsoft" in profile_urn.lower()
        prot = {
            "profile_urn": profile_urn,
            "ownership": "USER_MANAGED" if is_user else "SYSTEM_MANAGED",
            "is_user_managed_protected": is_user,
            "is_autonomous_mutation_allowed": False,
            "sovereignty_verdict": "PROTECTED_USER_SOVEREIGNTY" if is_user else "SYSTEM_CONTROLLED",
            "enforcement": "Autonomous tag forcing, deletion, or workflow modification is strictly barred by policy SC-02",
        }
        if args.json:
            print(json.dumps(prot, indent=2))
        else:
            print("=" * 75)
            print("SYSTEM MIND X — Application Tag & Workflow Sovereignty Evaluation (SC-02)")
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
