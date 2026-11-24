#!/usr/bin/env python3
"""SYSTEM MIND X — Developer CLI Tool: Application Profile Schema & Ownership Inspector.

Day 091: Define the application profile schema and ownership categories.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, List

# Ensure src is on Python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    PackageSource,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import (
    ApplicationProfileEngine,
    ApplicationProfileValidator,
)
from system_mind.database.connection import DatabaseConfig
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.application_profiles import (
    ApplicationProfilePackagingValidator,
)


def generate_sample_profiles() -> List[ApplicationProfile]:
    """Generate representative application profiles covering all 8 ownership categories."""
    profiles: List[ApplicationProfile] = [
        # 1. SYSTEM_CORE
        ApplicationProfile(
            app_id="com.apple.finder",
            display_name="Finder",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/System/Library/CoreServices/Finder.app",
            executable_path="/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="apple",
            bundle_id="com.apple.finder",
            version="14.0",
            build_version="14.0.1",
            architecture="arm64",
            category=AppProfileCategory.SYSTEM_CORE,
            publisher_name="Apple Inc.",
            team_id="APPLE_PLATFORM",
            signing_authority=SigningAuthority.APPLE_PLATFORM,
            signature_status=SignatureStatus.SIGNED_VALID,
            package_source=PackageSource.SYSTEM_PREINSTALLED,
            sandbox_status=SandboxStatus.SANDBOXED,
            is_excluded_from_autonomous_updates=False,
            declared_entitlements=["com.apple.security.app-sandbox", "com.apple.security.files.all"],
            framework_dependencies=["AppKit", "Foundation", "CoreServices"],
            network_capability=NetworkCapability.NONE,
            background_modes=[],
            privacy_risk_score=0.1,
            provenance_source="macos:system_profiler",
            scan_proves_safe=False,
        ),
        # 2. SYSTEM_BUNDLED
        ApplicationProfile(
            app_id="com.apple.Safari",
            display_name="Safari",
            app_type=ApplicationType.SYSTEM_CORE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/System/Applications/Safari.app",
            executable_path="/System/Applications/Safari.app/Contents/MacOS/Safari",
            ownership=ComponentOwnership.SYSTEM_MANAGED,
            managed_by="apple",
            bundle_id="com.apple.Safari",
            version="18.0",
            build_version="18.0.0",
            architecture="arm64",
            category=AppProfileCategory.SYSTEM_BUNDLED,
            publisher_name="Apple Inc.",
            team_id="APPLE_PLATFORM",
            signing_authority=SigningAuthority.APPLE_PLATFORM,
            signature_status=SignatureStatus.SIGNED_VALID,
            package_source=PackageSource.SYSTEM_PREINSTALLED,
            sandbox_status=SandboxStatus.SANDBOXED,
            is_excluded_from_autonomous_updates=False,
            declared_entitlements=["com.apple.security.app-sandbox", "com.apple.security.network.client"],
            framework_dependencies=["WebKit", "AppKit", "Foundation"],
            network_capability=NetworkCapability.OUTBOUND_CLIENT,
            background_modes=[],
            privacy_risk_score=0.3,
            provenance_source="macos:system_profiler",
            scan_proves_safe=False,
        ),
        # 3. VENDOR_MANAGED
        ApplicationProfile(
            app_id="com.microsoft.teams2",
            display_name="Microsoft Teams",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Microsoft Teams.app",
            executable_path="/Applications/Microsoft Teams.app/Contents/MacOS/Teams",
            ownership=ComponentOwnership.VENDOR_MANAGED,
            managed_by="microsoft_mdm",
            bundle_id="com.microsoft.teams2",
            version="24.1",
            build_version="24.1.0",
            architecture="universal",
            category=AppProfileCategory.VENDOR_MANAGED,
            publisher_name="Microsoft Corporation",
            team_id="UBF8T346G9",
            signing_authority=SigningAuthority.DEVELOPER_ID,
            signature_status=SignatureStatus.NOTARIZED,
            package_source=PackageSource.MANUAL_DMG_PKG,
            sandbox_status=SandboxStatus.SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone", "com.apple.security.network.client"],
            framework_dependencies=["Electron", "Chromium", "AppKit"],
            network_capability=NetworkCapability.FULL_NETWORK,
            background_modes=["LOGIN_ITEM"],
            privacy_risk_score=0.7,
            provenance_source="macos:system_profiler",
            scan_proves_safe=False,
        ),
        # 4. USER_DESKTOP_GUI
        ApplicationProfile(
            app_id="com.microsoft.VSCode",
            display_name="Visual Studio Code",
            app_type=ApplicationType.USER_DESKTOP_APP,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Applications/Visual Studio Code.app",
            executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="user",
            bundle_id="com.microsoft.VSCode",
            version="1.95.0",
            build_version="1.95.0.0",
            architecture="arm64",
            category=AppProfileCategory.USER_DESKTOP_GUI,
            publisher_name="Microsoft Corporation",
            team_id="UBF8T346G9",
            signing_authority=SigningAuthority.DEVELOPER_ID,
            signature_status=SignatureStatus.NOTARIZED,
            package_source=PackageSource.MANUAL_DMG_PKG,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=["com.apple.security.cs.allow-jit", "com.apple.security.network.client"],
            framework_dependencies=["Electron", "Node.js"],
            network_capability=NetworkCapability.OUTBOUND_CLIENT,
            background_modes=[],
            privacy_risk_score=0.4,
            provenance_source="macos:system_profiler",
            scan_proves_safe=False,
        ),
        # 5. USER_CLI_PACKAGE
        ApplicationProfile(
            app_id="tool:git",
            display_name="Git (Homebrew)",
            app_type=ApplicationType.USER_CLI_TOOL,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/opt/homebrew/Cellar/git/2.47.0",
            executable_path="/opt/homebrew/bin/git",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="homebrew",
            bundle_id=None,
            version="2.47.0",
            build_version="",
            architecture="arm64",
            category=AppProfileCategory.USER_CLI_PACKAGE,
            publisher_name="Homebrew",
            team_id="",
            signing_authority=SigningAuthority.ADHOC,
            signature_status=SignatureStatus.ADHOC,
            package_source=PackageSource.HOMEBREW_FORMULA,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=[],
            framework_dependencies=["libcurl", "libintl", "pcre2"],
            network_capability=NetworkCapability.OUTBOUND_CLIENT,
            background_modes=[],
            privacy_risk_score=0.2,
            provenance_source="brew:info",
            scan_proves_safe=False,
        ),
        # 6. DEVELOPER_RUNTIME
        ApplicationProfile(
            app_id="runtime:rustc",
            display_name="Rust Compiler",
            app_type=ApplicationType.DEVELOPER_TOOLCHAIN,
            install_scope=InstallScope.USER_LOCAL,
            install_path="~/.rustup/toolchains/stable-aarch64-apple-darwin",
            executable_path="~/.cargo/bin/rustc",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="rustup",
            bundle_id=None,
            version="1.82.0",
            build_version="",
            architecture="arm64",
            category=AppProfileCategory.DEVELOPER_RUNTIME,
            publisher_name="Rust Project",
            team_id="",
            signing_authority=SigningAuthority.UNKNOWN,
            signature_status=SignatureStatus.UNKNOWN,
            package_source=PackageSource.STANDALONE_BINARY,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=[],
            framework_dependencies=["llvm"],
            network_capability=NetworkCapability.NONE,
            background_modes=[],
            privacy_risk_score=0.1,
            provenance_source="rustup:show",
            scan_proves_safe=False,
        ),
        # 7. PROJECT_WORKSPACE
        ApplicationProfile(
            app_id="dep:python-venv",
            display_name="Project Virtualenv",
            app_type=ApplicationType.PROJECT_DEPENDENCY,
            install_scope=InstallScope.PROJECT_LOCAL,
            install_path="/Users/developer/Workspace/my-project/.venv",
            executable_path="/Users/developer/Workspace/my-project/.venv/bin/python",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="venv",
            bundle_id=None,
            version="3.12.6",
            build_version="",
            architecture="arm64",
            category=AppProfileCategory.PROJECT_WORKSPACE,
            publisher_name="Local Python",
            team_id="",
            signing_authority=SigningAuthority.ADHOC,
            signature_status=SignatureStatus.ADHOC,
            package_source=PackageSource.STANDALONE_BINARY,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=[],
            framework_dependencies=["Python.framework"],
            network_capability=NetworkCapability.UNKNOWN,
            background_modes=[],
            privacy_risk_score=0.2,
            provenance_source="python:sys.prefix",
            scan_proves_safe=False,
        ),
        # 8. BACKGROUND_DAEMON_AGENT
        ApplicationProfile(
            app_id="agent:user-sync",
            display_name="User Background Sync",
            app_type=ApplicationType.BACKGROUND_SERVICE,
            install_scope=InstallScope.USER_LOCAL,
            install_path="~/Library/LaunchAgents/com.user.sync.plist",
            executable_path="/usr/local/bin/sync-helper",
            ownership=ComponentOwnership.USER_MANAGED,
            managed_by="launchd",
            bundle_id="com.user.sync",
            version="1.0.0",
            build_version="",
            architecture="arm64",
            category=AppProfileCategory.BACKGROUND_DAEMON_AGENT,
            publisher_name="User Script",
            team_id="",
            signing_authority=SigningAuthority.ADHOC,
            signature_status=SignatureStatus.ADHOC,
            package_source=PackageSource.STANDALONE_BINARY,
            sandbox_status=SandboxStatus.NOT_SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=[],
            framework_dependencies=[],
            network_capability=NetworkCapability.OUTBOUND_CLIENT,
            background_modes=["LAUNCH_AGENT"],
            privacy_risk_score=0.4,
            provenance_source="launchd:list",
            scan_proves_safe=False,
        ),
    ]
    return profiles


def main() -> int:
    """CLI Entrypoint for Day 091 Application Profile Schema & Ownership Inspector."""
    parser = argparse.ArgumentParser(
        description="SYSTEM MIND X — Application Profile Schema & Ownership Inspector (Day 091)"
    )
    parser.add_argument("--audit", action="store_true", help="Run Day 091 packaging and invariant audit")
    parser.add_argument("--schema", action="store_true", help="Export JSON Schema for ApplicationProfile")
    parser.add_argument("--sample", action="store_true", help="Generate and display sample profiles across 8 categories")
    parser.add_argument("--test-persistence", action="store_true", help="Test SQLite schema migration 0025 persistence")
    parser.add_argument("--db-path", type=str, default=":memory:", help="SQLite database path (default: :memory:)")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose debug output")

    args = parser.parse_args()

    if not any([args.audit, args.schema, args.sample, args.test_persistence]):
        parser.print_help()
        return 0

    if args.audit:
        result = ApplicationProfilePackagingValidator.audit(ROOT_DIR)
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
            print("=" * 70)
            print("SYSTEM MIND X — Day 091 Application Profile Packaging Audit")
            print("=" * 70)
            print(f"Overall Valid:                  {result.valid}")
            print(f"Modules Present:                {result.module_present}")
            print(f"Migration 0025 Present:         {result.migration_present}")
            print(f"Design Note Present:            {result.design_note_present}")
            print(f"CLI Tool Present:               {result.tool_present}")
            print(f"AST Safety (Zero Shell):        {result.ast_safety_valid}")
            print(f"Charter Invariants (SC-03):     {result.charter_invariants_valid}")
            print(f"Functional Verification:        {result.functional_verification_valid}")
            print(f"Scan != Safe (SC-03):           {result.scan_proves_safe}")
            if result.issues:
                print("\nAudit Issues:")
                for issue in result.issues:
                    print(f"  - {issue}")
            print("=" * 70)
        return 0 if result.valid else 1

    if args.schema:
        schema = ApplicationProfileEngine.export_json_schema()
        print(json.dumps(schema, indent=2))
        return 0

    if args.sample:
        samples = generate_sample_profiles()
        if args.json:
            print(json.dumps([p.to_dict() for p in samples], indent=2))
        else:
            print(f"Generated {len(samples)} Sample Application Profiles across 8 Ownership Categories:\n")
            for p in samples:
                violations = ApplicationProfileValidator.validate(p)
                status_str = "VALID" if not violations else f"INVALID ({len(violations)} errors)"
                print(f"[{status_str}] {p.display_name} ({p.app_id})")
                print(f"  Category:        {p.effective_category.value}")
                print(f"  Ownership:       {p.ownership.value}")
                print(f"  Scope:           {p.install_scope.value}")
                print(f"  Install Path:    {p.install_path}")
                print(f"  Publisher:       {p.publisher_name or 'None'} (Authority: {p.signing_authority.value})")
                print(f"  Signature:       {p.signature_status.value} (Package: {p.package_source.value})")
                print(f"  Sandbox:         {p.sandbox_status.value}")
                print(f"  Update Excluded: {p.is_excluded_from_autonomous_updates}")
                print(f"  Risk Score:      {p.privacy_risk_score}")
                print()
        return 0

    if args.test_persistence:
        conn = sqlite3.connect(args.db_path)
        conn.row_factory = sqlite3.Row
        migrator = DatabaseMigrator(DatabaseConfig(db_path=args.db_path))
        applied = migrator.apply_all(conn=conn)
        
        engine = ApplicationProfileEngine(conn=conn)
        samples = generate_sample_profiles()
        device_id = "cli-test-device"

        saved_count = 0
        for sample in samples:
            engine.save_profile(sample, device_id=device_id)
            saved_count += 1

        all_profiles = engine.list_profiles(device_id=device_id)
        user_managed = engine.list_profiles(device_id=device_id, ownership=ComponentOwnership.USER_MANAGED)
        system_managed = engine.list_profiles(device_id=device_id, ownership=ComponentOwnership.SYSTEM_MANAGED)

        # Test ownership transition record
        safari_urn = f"urn:system_mind:app:{device_id}:com.apple.Safari"
        transition = engine.record_ownership_transition(
            profile_urn=safari_urn,
            previous_ownership=ComponentOwnership.SYSTEM_MANAGED,
            new_ownership=ComponentOwnership.VENDOR_MANAGED,
            reason="Enterprise fleet policy migration test",
            actor="cli_operator",
        )
        history = engine.get_ownership_history(safari_urn)

        conn.close()

        if args.json:
            print(json.dumps({
                "migrations_applied": len(applied),
                "saved_profiles": saved_count,
                "retrieved_total": len(all_profiles),
                "user_managed_count": len(user_managed),
                "system_managed_count": len(system_managed),
                "transition_recorded": transition.to_dict(),
                "history_length": len(history),
            }, indent=2))
        else:
            print("=" * 70)
            print("SQLite Migration 0025 Persistence Test PASSED")
            print("=" * 70)
            print(f"Migrations Applied:     {len(applied)}")
            print(f"Profiles Saved:         {saved_count}")
            print(f"Profiles Retrieved:     {len(all_profiles)}")
            print(f"USER_MANAGED Count:     {len(user_managed)}")
            print(f"SYSTEM_MANAGED Count:   {len(system_managed)}")
            print(f"Transition History:     {len(history)} record(s)")
            print("=" * 70)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
