"""Comprehensive unit, safety-invariant, and cross-engine integration tests for Day 108:
Test renamed, unsigned and partially installed applications.
"""

from __future__ import annotations

import json
from pathlib import Path
import plistlib
import sqlite3
import struct
import subprocess
import sys
from unittest.mock import patch
import pytest

from system_mind.applications.anomalous_apps import (
    AnomalousApplicationFinding,
    AnomalousApplicationReport,
    AnomalySeverity,
    ApplicationAnomalyCategory,
    ApplicationAnomalyInspector,
)
from system_mind.applications.behaviour_baseline import (
    ApplicationBehaviourBaseline,
    BaselineLifecycleState,
    BehaviourObservationInput,
    ExecutionLifecycleBaseline,
    FilesystemInteractionBaseline,
    LifecycleType,
    NetworkActivityBaseline,
    NetworkScope,
    ObservationType,
    PrivilegeBaseline,
    ProcessSpawningBaseline,
    compute_behavior_fingerprint,
)
from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector
from system_mind.applications.dependency_mapper import (
    ApplicationDependencyMapper,
    parse_macho_load_commands,
    resolve_rpath_variable,
)
from system_mind.applications.exclusion import UserAppExclusionEnforcer
from system_mind.applications.gui_inventory import GuiAppInventoryCollector
from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    PackageSource,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.profile_api import ApplicationProfileDetailApi
from system_mind.applications.signing_evidence import NotarizationStatus, SigningEvidenceExtractor
from system_mind.applications.usage_privacy import UsagePrivacyMode
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.packaging.anomalous_apps import AnomalousAppsValidator

ROOT_DIR = Path(__file__).resolve().parent.parent


def _write_synthetic_bundle(
    root: Path,
    folder_name: str,
    *,
    bundle_id: str | None = "com.example.TestTool",
    display_name: str | None = "TestTool",
    executable_name: str | None = "TestTool",
    create_executable: bool = True,
    executable_bytes: bytes = b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000C) + b"\x00" * 32,
    create_codesign: bool = False,
    create_plist: bool = True,
) -> Path:
    """Build an isolated synthetic .app bundle on tmp_path without host side effects."""
    bundle_dir = root / folder_name
    contents = bundle_dir / "Contents"
    macos_dir = contents / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)

    if create_plist:
        plist_payload: dict[str, str] = {"CFBundleShortVersionString": "1.2.3", "CFBundleVersion": "123"}
        if bundle_id is not None:
            plist_payload["CFBundleIdentifier"] = bundle_id
        if display_name is not None:
            plist_payload["CFBundleDisplayName"] = display_name
            plist_payload["CFBundleName"] = display_name
        if executable_name is not None:
            plist_payload["CFBundleExecutable"] = executable_name
        with open(contents / "Info.plist", "wb") as fp:
            plistlib.dump(plist_payload, fp)

    if create_executable and executable_name:
        (macos_dir / executable_name).write_bytes(executable_bytes)

    if create_codesign:
        cs_dir = contents / "_CodeSignature"
        cs_dir.mkdir(parents=True, exist_ok=True)
        (cs_dir / "CodeResources").write_text("<plist/>", encoding="utf-8")

    return bundle_dir


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    cfg = DatabaseConfig(db_path=":memory:")
    conn = DatabaseConnectionManager.connect(cfg)
    DatabaseMigrator(
        config=cfg,
        migrations_dir=ROOT_DIR / "src/system_mind/database/migrations",
    ).apply_all(conn)
    return conn


# ==============================================================================
# 1. Renamed Applications Tests
# ==============================================================================


@pytest.mark.unit
def test_renamed_bundle_detection_delta_and_db_persistence(tmp_path: Path, db_conn: sqlite3.Connection) -> None:
    """Renamed .app bundles retain canonical identity, trigger delta updates, and remain SC-02 protected."""
    original_bundle = _write_synthetic_bundle(
        tmp_path,
        "OriginalEditor.app",
        bundle_id="com.vendor.CodeEditor",
        display_name="Code Editor",
        executable_name="CodeEditor",
        create_codesign=True,
    )
    orig_profile = GuiAppInventoryCollector.scan_single_bundle(original_bundle)
    assert orig_profile is not None
    assert orig_profile.ownership == ComponentOwnership.USER_MANAGED
    assert orig_profile.is_excluded_from_autonomous_updates is True

    engine = ApplicationProfileEngine(conn=db_conn)
    engine.save_profile(orig_profile)

    # Rename the bundle folder on disk while keeping internal Info.plist intact
    renamed_bundle = tmp_path / "CustomNamedEditor.app"
    original_bundle.rename(renamed_bundle)

    # Inspect directly and verify folder-vs-plist rename detection
    prof_renamed, findings = ApplicationAnomalyInspector.inspect_bundle(
        renamed_bundle,
        baseline_profiles=[orig_profile],
    )
    assert prof_renamed is not None
    assert prof_renamed.app_id == "com.vendor.CodeEditor"
    assert prof_renamed.metadata["is_renamed_bundle"] is True
    assert prof_renamed.metadata["bundle_folder_name"] == "CustomNamedEditor.app"
    assert any(f.category == ApplicationAnomalyCategory.RENAMED_BUNDLE for f in findings)

    # Delta tracker detects install_path change in updated list (not silently ignored!)
    delta = GuiAppInventoryCollector.compute_deltas([orig_profile], [prof_renamed])
    assert len(delta.added) == 0
    assert len(delta.removed) == 0
    assert len(delta.updated) == 1
    assert delta.updated[0].install_path == str(renamed_bundle)

    # Upserting renamed profile updates existing profile_urn cleanly without duplicating rows
    engine.save_profile(prof_renamed)
    all_rows = engine.list_profiles(device_id="default")
    assert len(all_rows) == 1
    assert all_rows[0].install_path == str(renamed_bundle)

    # Profile API reflects new install path and keeps SC-02 + SC-03 invariants
    api = ApplicationProfileDetailApi(db_conn=db_conn)
    detail = api.get_profile_detail("com.vendor.CodeEditor")
    assert detail is not None
    assert detail.profile.install_path == str(renamed_bundle)
    assert detail.is_user_managed_protected is True
    assert detail.scan_proves_safe is False


@pytest.mark.safety_critical
def test_spoofed_apple_bundle_id_outside_system_fails_safe_to_user_managed(tmp_path: Path) -> None:
    """A renamed or copied bundle claiming com.apple.* outside /System/ must fail-safe to USER_MANAGED."""
    spoof_dir = _write_synthetic_bundle(
        tmp_path,
        "SafariClone.app",
        bundle_id="com.apple.Safari",
        display_name="Safari",
        executable_name="Safari",
        create_codesign=False,
    )
    profile, findings = ApplicationAnomalyInspector.inspect_bundle(spoof_dir)
    assert profile is not None
    assert profile.ownership == ComponentOwnership.USER_MANAGED
    assert profile.is_excluded_from_autonomous_updates is True
    assert profile.signature_status == SignatureStatus.UNSIGNED
    assert profile.metadata["spoofed_system_bundle_id"] is True
    assert any(f.category == ApplicationAnomalyCategory.SPOOFED_SYSTEM_BUNDLE_ID for f in findings)

    # Exclusion model rejects autonomous updates on spoofed/renamed app
    verdict = UserAppExclusionEnforcer.evaluate_profile(profile)
    assert verdict.is_excluded is True
    assert verdict.ownership == ComponentOwnership.USER_MANAGED


# ==============================================================================
# 2. Unsigned, Ad-Hoc & Tampered Signature Tests
# ==============================================================================


@pytest.mark.safety_critical
def test_unsigned_bundle_never_claimed_notarized_or_trusted(tmp_path: Path) -> None:
    """Unsigned third-party bundles must default honestly to UNSIGNED / UNKNOWN, never NOTARIZED."""
    unsigned_dir = _write_synthetic_bundle(
        tmp_path,
        "LocalScriptApp.app",
        bundle_id=None,  # Missing CFBundleIdentifier too
        display_name="LocalScriptApp",
        executable_name="LocalScriptApp",
        create_codesign=False,
    )
    profile, findings = ApplicationAnomalyInspector.inspect_bundle(unsigned_dir)
    assert profile is not None
    assert profile.app_id == "local.localscriptapp"
    assert profile.signature_status == SignatureStatus.UNSIGNED
    assert profile.signing_authority == SigningAuthority.UNKNOWN
    assert profile.ownership == ComponentOwnership.USER_MANAGED
    assert profile.is_excluded_from_autonomous_updates is True
    assert profile.scan_proves_safe is False

    cats = {f.category for f in findings}
    assert ApplicationAnomalyCategory.UNSIGNED_BUNDLE in cats
    assert ApplicationAnomalyCategory.MISSING_DECLARED_BUNDLE_ID in cats


@pytest.mark.unit
def test_unsigned_adhoc_and_broken_codesign_extraction_paths(tmp_path: Path) -> None:
    """SigningEvidenceExtractor accurately identifies UNSIGNED, ADHOC, and SIGNED_INVALID seals."""
    extractor = SigningEvidenceExtractor()
    bundle = _write_synthetic_bundle(tmp_path, "AdHocTool.app", create_codesign=True)

    # 1. UNSIGNED parsed output
    details_unsigned = extractor.parse_codesign_details("code object is not signed at all")
    assert details_unsigned["is_unsigned"] is True
    auth_u, pub_u = extractor.classify_signing_authority([], False, True)
    assert auth_u == SigningAuthority.UNKNOWN
    assert pub_u == ""

    # 2. ADHOC parsed output
    details_adhoc = extractor.parse_codesign_details(
        "Identifier=local.adhoc.tool\nSignature=adhoc\nCDHash=deadbeef\n"
    )
    assert details_adhoc["is_adhoc"] is True
    auth_a, _ = extractor.classify_signing_authority([], True, False)
    assert auth_a == SigningAuthority.ADHOC

    # 3. Tampered / BROKEN signature (codesign -dv sees Authority, verify_strict returns False)
    tampered_ev = SigningEvidenceExtractor().extract_signing_evidence(tmp_path / "NonExistent.app")
    assert tampered_ev.status == SignatureStatus.UNKNOWN
    assert tampered_ev.scan_proves_safe is False

    with patch("system_mind.applications.signing_evidence.platform.system", return_value="Darwin"), patch.object(
        extractor, "verify_strict_signature", return_value=False
    ), patch.object(
        extractor, "assess_gatekeeper", return_value=NotarizationStatus.REJECTED
    ), patch.object(
        extractor, "extract_entitlements", return_value=[]
    ):
        fake_res = type(
            "CP",
            (),
            {
                "stdout": "",
                "stderr": "Identifier=com.example.Tampered\nAuthority=Developer ID Application: Example Corp (TEAM123)\nTeamIdentifier=TEAM123\n",
            },
        )()
        with patch("system_mind.applications.signing_evidence.subprocess.run", return_value=fake_res), patch(
            "pathlib.Path.exists", return_value=True
        ):
            base_prof = GuiAppInventoryCollector.scan_single_bundle(bundle)
            assert base_prof is not None
            ev = extractor.extract_signing_evidence(bundle)
            assert ev.status == SignatureStatus.SIGNED_INVALID
            assert ev.is_signed is False
            enriched = extractor.enrich_application_profile(base_prof, ev)
            assert enriched.signature_status == SignatureStatus.SIGNED_INVALID

            _, broken_findings = ApplicationAnomalyInspector.inspect_bundle(bundle, signing_extractor=extractor)
            assert any(f.category == ApplicationAnomalyCategory.BROKEN_SIGNATURE for f in broken_findings)


@pytest.mark.unit
def test_unsigned_app_non_blocking_deviation_and_privacy_controls(db_conn: sqlite3.Connection, tmp_path: Path) -> None:
    """Unsigned apps remain non-blocked on deviations and support SC-04 usage privacy opt-out & purge."""
    unsigned_bundle = _write_synthetic_bundle(
        tmp_path,
        "UnsignedDev.app",
        bundle_id="com.local.unsigneddev",
        display_name="UnsignedDev",
        create_codesign=False,
    )
    prof = GuiAppInventoryCollector.scan_single_bundle(unsigned_bundle)
    assert prof is not None

    api = ApplicationProfileDetailApi(db_conn=db_conn)
    api.engine.save_profile(prof)

    spawning_facet = ProcessSpawningBaseline(typical_process_roles=["MAIN"], spawns_interactive_shells=False)
    network_facet = NetworkActivityBaseline(network_scope=NetworkScope.LOOPBACK_ONLY)
    fs_facet = FilesystemInteractionBaseline(allowed_write_locations=["~/Library/Caches/com.local.unsigneddev"])
    exec_facet = ExecutionLifecycleBaseline(lifecycle_type=LifecycleType.INTERACTIVE_GUI)
    priv_facet = PrivilegeBaseline()

    baseline = ApplicationBehaviourBaseline(
        baseline_id="base_unsigned_1",
        device_id="default",
        profile_urn=prof.profile_urn,
        app_id=prof.app_id,
        lifecycle_state=BaselineLifecycleState.ESTABLISHED,
        sample_count=5,
        observation_window_seconds=3600.0,
        confidence_score=0.85,
        spawning=spawning_facet,
        network=network_facet,
        filesystem=fs_facet,
        execution=exec_facet,
        privilege=priv_facet,
        behavior_fingerprint=compute_behavior_fingerprint(
            spawning_facet, network_facet, fs_facet, exec_facet, priv_facet
        ),
        is_user_managed_protected=True,
        scan_proves_safe=False,
    )
    api.engine.save_behaviour_baseline(baseline)
    obs = BehaviourObservationInput(
        profile_urn=prof.profile_urn,
        app_id=prof.app_id,
        observation_type=ObservationType.PROCESS_SPAWN,
        observed_value="zsh",
    )
    dev = ApplicationDeviationDetector.evaluate_observation(baseline, obs, is_user_managed=True)
    assert dev is not None
    assert dev.is_autonomous_blocking_allowed is False  # INV-DEV-01
    assert dev.scan_proves_safe is False
    ApplicationDeviationDetector.save_deviation(db_conn, dev)

    # Privacy controller opt-out and purge must preserve structural identity & SC-02 flag
    api.privacy_controller.set_policy(app_id=prof.app_id, privacy_mode=UsagePrivacyMode.OFF_EXCLUDED)
    detail_off = api.get_profile_detail(prof.app_id)
    assert detail_off is not None
    assert detail_off.deviations == ()
    assert detail_off.is_user_managed_protected is True

    purge = api.privacy_controller.purge_app_usage_metadata(prof.app_id)
    assert purge.deleted_behaviour_baselines == 1
    assert purge.deleted_deviations == 1
    assert purge.structural_profile_preserved is True
    assert purge.ownership_protection_preserved is True


# ==============================================================================
# 3. Partially Installed Applications Tests
# ==============================================================================


@pytest.mark.unit
def test_partially_installed_bundles_and_staging_stubs(tmp_path: Path) -> None:
    """Inspects missing plist, corrupt plist, staging directories, missing binary, and truncated binary."""
    # 1. Staging bundle (.appdownload)
    staging = tmp_path / "BigSuite.appdownload"
    staging.mkdir()

    # 2. Missing Info.plist stub
    no_plist = tmp_path / "NoPlistStub.app"
    (no_plist / "Contents" / "MacOS").mkdir(parents=True)
    assert GuiAppInventoryCollector.scan_single_bundle(no_plist) is None  # Contract preserved

    # 3. Corrupt Info.plist
    corrupt_plist = tmp_path / "CorruptPlist.app"
    (corrupt_plist / "Contents").mkdir(parents=True)
    (corrupt_plist / "Contents" / "Info.plist").write_bytes(b"NOT_A_VALID_PLIST")
    assert GuiAppInventoryCollector.scan_single_bundle(corrupt_plist) is None

    # 4. Valid Info.plist, missing declared executable binary
    missing_exec = _write_synthetic_bundle(
        tmp_path,
        "MissingExec.app",
        bundle_id="com.partial.missingexec",
        display_name="MissingExec",
        executable_name="AbsentBinary",
        create_executable=False,
    )
    prof_missing_exec = GuiAppInventoryCollector.scan_single_bundle(missing_exec)
    assert prof_missing_exec is not None
    assert prof_missing_exec.metadata["is_partial_install"] is True
    assert prof_missing_exec.metadata["install_completeness"] == "PARTIAL_MISSING_EXECUTABLE"
    assert prof_missing_exec.metadata["executable_exists"] is False

    # 5. Truncated executable binary (< 4 bytes Mach-O header)
    trunc_exec = _write_synthetic_bundle(
        tmp_path,
        "TruncatedExec.app",
        bundle_id="com.partial.truncated",
        display_name="TruncatedExec",
        executable_name="TruncBin",
        create_executable=True,
        executable_bytes=b"\xcf\xfa",
    )
    prof_trunc = GuiAppInventoryCollector.scan_single_bundle(trunc_exec)
    assert prof_trunc is not None
    assert prof_trunc.architecture == "unknown"
    assert prof_trunc.metadata["is_partial_install"] is True
    assert prof_trunc.metadata["install_completeness"] == "PARTIAL_TRUNCATED_BINARY"

    # Parse truncated Mach-O dependencies cleanly without crashing
    deps, rpaths = parse_macho_load_commands(str(trunc_exec / "Contents" / "MacOS" / "TruncBin"))
    assert deps == []
    assert rpaths == []
    missing_rpath = resolve_rpath_variable("@rpath/MissingLib.dylib", prof_missing_exec.executable_path, bundle_root=str(missing_exec))
    assert missing_rpath is not None

    # Consolidated scan captures all partial anomalies cleanly
    report = ApplicationAnomalyInspector.inspect_roots([tmp_path])
    assert isinstance(report, AnomalousApplicationReport)
    assert report.scan_proves_safe is False
    assert report.scanned_bundles_count == 5
    assert report.partial_count >= 5

    found_cats = {f.category for f in report.findings}
    assert ApplicationAnomalyCategory.PARTIAL_STAGING_BUNDLE in found_cats
    assert ApplicationAnomalyCategory.PARTIAL_MISSING_PLIST in found_cats
    assert ApplicationAnomalyCategory.PARTIAL_CORRUPT_PLIST in found_cats
    assert ApplicationAnomalyCategory.PARTIAL_MISSING_EXECUTABLE in found_cats
    assert ApplicationAnomalyCategory.PARTIAL_TRUNCATED_BINARY in found_cats

    # Dependency mapper records missing dependency paths gracefully for partial bundle
    dep_mapper = ApplicationDependencyMapper()
    mapped_entries = dep_mapper.map_application_dependencies(
        prof_missing_exec,
        observed_libraries=["/Applications/NonExistentFramework.framework/Missing"],
        save=False,
    )
    assert len(mapped_entries) == 1
    assert mapped_entries[0].path_exists is False
    assert mapped_entries[0].scan_proves_safe is False


# ==============================================================================
# 4. Invariants, Privacy Boundary, Validator & CLI Tests
# ==============================================================================


@pytest.mark.safety_critical
def test_anomalous_inspector_privacy_and_permission_boundaries(tmp_path: Path) -> None:
    """Enforces SC-04 private-folder rejection and clean PermissionError degradation."""
    for forbidden in (
        Path.home() / "Documents" / "Private.app",
        Path.home() / "Downloads" / "Sketchy.app",
        Path.home() / ".ssh",
    ):
        with pytest.raises(ValueError, match="SC-04"):
            ApplicationAnomalyInspector.inspect_roots([forbidden])

    # Unreadable Info.plist permission failure degrades gracefully to UNREADABLE_BUNDLE
    locked_bundle = tmp_path / "LockedApp.app"
    (locked_bundle / "Contents").mkdir(parents=True)
    with patch("pathlib.Path.is_file", side_effect=PermissionError("Operation not permitted")):
        prof, findings = ApplicationAnomalyInspector.inspect_bundle(locked_bundle)
        assert prof is None
        assert len(findings) == 1
        assert findings[0].category == ApplicationAnomalyCategory.UNREADABLE_BUNDLE
        assert findings[0].scan_proves_safe is False


@pytest.mark.unit
def test_day_108_validator_and_cli_subprocess(tmp_path: Path) -> None:
    """Verify AnomalousAppsValidator and tools/detect_anomalous_applications.py execution."""
    res = AnomalousAppsValidator(project_root=ROOT_DIR).validate()
    assert res.valid is True
    assert res.passed is True
    assert res.scan_proves_safe is False
    assert res.issues == ()

    # Prepare synthetic bundle for --inspect-dir CLI test
    _write_synthetic_bundle(
        tmp_path,
        "RenamedCliTest.app",
        bundle_id="com.cli.Renamed",
        display_name="OriginalCliApp",
        executable_name="MissingCliBin",
        create_executable=False,
    )

    cli = ROOT_DIR / "tools/detect_anomalous_applications.py"
    assert cli.is_file()
    proc = subprocess.run(
        [sys.executable, str(cli), "--audit", "--mock", "--inspect-dir", str(tmp_path), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["scan_proves_safe"] is False
    assert data["audit"]["valid"] is True
    assert data["mock_report"]["renamed_count"] >= 1
    assert data["inspect_report"]["renamed_count"] >= 1
    assert data["inspect_report"]["unsigned_count"] >= 1
    assert data["inspect_report"]["partial_count"] >= 1
