"""Comprehensive unit, contract, and safety-critical tests for Day 101 Application Purpose Classification.

Verifies:
- INV-PURPOSE-01: Multi-signal deterministic synthesis (no LLM hallucination).
- INV-PURPOSE-02: Granular evidence label attribution.
- INV-PURPOSE-03 / SC-02: Component ownership sovereignty protection.
- INV-PURPOSE-04 / SC-03: Universal 'scan_proves_safe = False' invariant.
- INV-PURPOSE-05 / SC-04: Non-surveillance privacy boundary rejection.
- INV-PURPOSE-06 / SC-01: Zero ambient shell authority (pure Python / parameterized SQL).
- INV-PURPOSE-07: Multi-category resolution (primary + secondary purposes).
- INV-PURPOSE-08: Relational integrity with foreign key cascade.
- Migration 0032 apply, rollback, and re-apply.
- Packaging validator and developer CLI tool execution.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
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

ROOT_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_conn() -> sqlite3.Connection:
    """Fixture providing an in-memory SQLite database with all migrations applied through 0032."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    migrator = DatabaseMigrator(migrations_dir=ROOT_DIR / "src/system_mind/database/migrations")
    migrator.apply_all(conn=conn)
    return conn


@pytest.fixture
def classifier() -> ApplicationPurposeClassifier:
    """Fixture providing an ApplicationPurposeClassifier instance."""
    return ApplicationPurposeClassifier()


# ---------------------------------------------------------------------------
# 1. Domain Taxonomy & Dataclass Contract Tests
# ---------------------------------------------------------------------------

def test_purpose_category_taxonomy() -> None:
    """Verify all 11 required purpose categories are defined in taxonomy."""
    expected = {
        "DEVELOPER_TOOL",
        "WEB_BROWSER",
        "COMMUNICATION",
        "PRODUCTIVITY",
        "CREATIVE_MEDIA",
        "SYSTEM_UTILITY",
        "SECURITY_ADMINISTRATION",
        "DATABASE_BACKEND",
        "GAMING_ENTERTAINMENT",
        "BACKGROUND_SERVICE",
        "UNKNOWN_UNCLASSIFIED",
    }
    actual = {c.value for c in PurposeCategory}
    assert actual == expected


def test_evidence_source_taxonomy() -> None:
    """Verify all 9 evidence sources are defined in taxonomy."""
    expected = {
        "BUNDLE_METADATA",
        "CODE_SIGNING",
        "BUNDLE_IDENTIFIER",
        "FILE_SYSTEM_LOCATION",
        "DECLARED_ENTITLEMENT",
        "DEPENDENCY_LINKAGE",
        "PROCESS_HIERARCHY",
        "PACKAGE_ECOSYSTEM",
        "USER_SPECIFIED",
    }
    actual = {s.value for s in EvidenceSource}
    assert actual == expected


def test_evidence_label_contract_and_sc03_violation() -> None:
    """Verify PurposeEvidenceLabel constructor constraints and SC-03 invariant."""
    lbl = PurposeEvidenceLabel(
        label_id="lbl_test_1",
        profile_urn="urn:system_mind:app:default:com.test.app",
        app_id="com.test.app",
        source=EvidenceSource.BUNDLE_METADATA,
        category_indicator=PurposeCategory.DEVELOPER_TOOL,
        tag="test:tag",
        description="Test description",
        confidence_weight=0.90,
        observed_at="2026-11-24T18:00:00Z",
        scan_proves_safe=False,
    )
    assert lbl.confidence_weight == 0.90
    assert lbl.scan_proves_safe is False

    # Attempting to set scan_proves_safe=True must raise ValueError (SC-03)
    with pytest.raises(ValueError, match="SC-03 Invariant Violation"):
        PurposeEvidenceLabel(
            label_id="lbl_invalid",
            profile_urn="urn:system_mind:app:default:com.test.app",
            app_id="com.test.app",
            source=EvidenceSource.BUNDLE_METADATA,
            category_indicator=PurposeCategory.DEVELOPER_TOOL,
            tag="test:tag",
            description="Test description",
            confidence_weight=0.90,
            observed_at="2026-11-24T18:00:00Z",
            scan_proves_safe=True,
        )

    # Invalid confidence weight
    with pytest.raises(ValueError, match="confidence_weight must be between"):
        PurposeEvidenceLabel(
            label_id="lbl_invalid_weight",
            profile_urn="urn:system_mind:app:default:com.test.app",
            app_id="com.test.app",
            source=EvidenceSource.BUNDLE_METADATA,
            category_indicator=PurposeCategory.DEVELOPER_TOOL,
            tag="test:tag",
            description="Test description",
            confidence_weight=1.5,
            observed_at="2026-11-24T18:00:00Z",
        )


def test_classification_contract_and_invariants() -> None:
    """Verify ApplicationPurposeClassification invariants for SC-02 and SC-03."""
    cls_rec = ApplicationPurposeClassification(
        classification_urn="urn:system_mind:purpose:urn:system_mind:app:default:com.test.app",
        profile_urn="urn:system_mind:app:default:com.test.app",
        app_id="com.test.app",
        primary_purpose=PurposeCategory.WEB_BROWSER,
        secondary_purposes=[PurposeCategory.DEVELOPER_TOOL],
        confidence_score=0.95,
        classification_method=ClassificationMethod.DETERMINISTIC_MULTI_SIGNAL,
        ownership=ComponentOwnership.USER_MANAGED,
        is_user_managed_protected=True,
        is_autonomous_mutation_allowed=False,
        scan_proves_safe=False,
    )
    assert cls_rec.primary_purpose == PurposeCategory.WEB_BROWSER
    assert cls_rec.is_user_managed_protected is True
    assert cls_rec.is_autonomous_mutation_allowed is False
    assert cls_rec.scan_proves_safe is False

    # SC-03 invariant violation
    with pytest.raises(ValueError, match="SC-03 Invariant Violation"):
        ApplicationPurposeClassification(
            classification_urn="urn:test",
            profile_urn="urn:test",
            app_id="com.test.app",
            primary_purpose=PurposeCategory.WEB_BROWSER,
            secondary_purposes=[],
            confidence_score=0.95,
            classification_method=ClassificationMethod.DETERMINISTIC_MULTI_SIGNAL,
            ownership=ComponentOwnership.USER_MANAGED,
            scan_proves_safe=True,
        )

    # SC-02 invariant violation: is_autonomous_mutation_allowed must not be True
    with pytest.raises(ValueError, match="SC-02 Invariant Violation"):
        ApplicationPurposeClassification(
            classification_urn="urn:test",
            profile_urn="urn:test",
            app_id="com.test.app",
            primary_purpose=PurposeCategory.WEB_BROWSER,
            secondary_purposes=[],
            confidence_score=0.95,
            classification_method=ClassificationMethod.DETERMINISTIC_MULTI_SIGNAL,
            ownership=ComponentOwnership.USER_MANAGED,
            is_autonomous_mutation_allowed=True,
        )


# ---------------------------------------------------------------------------
# 2. Multi-Signal Deterministic Classification Tests
# ---------------------------------------------------------------------------

def test_developer_tool_classification(classifier: ApplicationPurposeClassifier) -> None:
    """Verify VS Code is classified as DEVELOPER_TOOL with high confidence and evidence labels."""
    profile = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.microsoft.VSCode",
        metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
        declared_entitlements=["com.apple.security.cs.allow-jit"],
        framework_dependencies=["/System/Library/Frameworks/WebKit.framework/WebKit"],
    )
    res = classifier.classify_profile(profile, process_roles=["RENDERER_PROCESS"])

    assert res.primary_purpose == PurposeCategory.DEVELOPER_TOOL
    assert res.confidence_score >= 0.95
    assert res.classification_method == ClassificationMethod.DETERMINISTIC_MULTI_SIGNAL
    assert PurposeCategory.WEB_BROWSER in res.secondary_purposes  # WebKit + Renderer process

    # Verify evidence attribution (INV-PURPOSE-02)
    sources = {e.source for e in res.evidence_labels}
    assert EvidenceSource.BUNDLE_METADATA in sources
    assert EvidenceSource.BUNDLE_IDENTIFIER in sources
    assert EvidenceSource.DECLARED_ENTITLEMENT in sources
    assert EvidenceSource.PROCESS_HIERARCHY in sources


def test_web_browser_classification(classifier: ApplicationPurposeClassifier) -> None:
    """Verify Google Chrome is classified primarily as WEB_BROWSER with secondary categories."""
    profile = ApplicationProfile(
        app_id="com.google.Chrome",
        display_name="Google Chrome",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Google Chrome.app",
        executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="vendor",
        bundle_id="com.google.Chrome",
        metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
        declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone"],
        framework_dependencies=["/System/Library/Frameworks/WebKit.framework/WebKit"],
    )
    res = classifier.classify_profile(profile, process_roles=["WEB_CONTENT_WORKER", "RENDERER_PROCESS"])

    assert res.primary_purpose == PurposeCategory.WEB_BROWSER
    assert res.confidence_score >= 0.95
    assert PurposeCategory.DEVELOPER_TOOL in res.secondary_purposes
    assert PurposeCategory.COMMUNICATION in res.secondary_purposes


def test_communication_classification(classifier: ApplicationPurposeClassifier) -> None:
    """Verify Slack is classified as COMMUNICATION."""
    profile = ApplicationProfile(
        app_id="com.tinyspeck.slackmacgap",
        display_name="Slack",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Slack.app",
        executable_path="/Applications/Slack.app/Contents/MacOS/Slack",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.tinyspeck.slackmacgap",
        metadata={"LSApplicationCategoryType": "public.app-category.social-networking"},
        declared_entitlements=["com.apple.security.device.camera", "com.apple.security.device.microphone"],
    )
    res = classifier.classify_profile(profile)

    assert res.primary_purpose == PurposeCategory.COMMUNICATION
    assert res.confidence_score >= 0.95


def test_system_utility_path_classification(classifier: ApplicationPurposeClassifier) -> None:
    """Verify application in Utilities folder is classified as SYSTEM_UTILITY."""
    profile = ApplicationProfile(
        app_id="com.apple.ActivityMonitor",
        display_name="Activity Monitor",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Utilities/Activity Monitor.app",
        executable_path="/System/Applications/Utilities/Activity Monitor.app/Contents/MacOS/Activity Monitor",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="system",
        bundle_id="com.apple.ActivityMonitor",
        metadata={"LSApplicationCategoryType": "public.app-category.utilities"},
    )
    res = classifier.classify_profile(profile)

    assert res.primary_purpose == PurposeCategory.SYSTEM_UTILITY
    assert res.confidence_score >= 0.90
    assert any(e.source == EvidenceSource.FILE_SYSTEM_LOCATION for e in res.evidence_labels)


def test_cargo_bin_classification(classifier: ApplicationPurposeClassifier) -> None:
    """Verify CLI binary in cargo bin folder is classified as DEVELOPER_TOOL."""
    profile = ApplicationProfile(
        app_id="cli.ripgrep",
        display_name="ripgrep",
        app_type=ApplicationType.USER_CLI_TOOL,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/Users/developer/.cargo/bin/rg",
        executable_path="/Users/developer/.cargo/bin/rg",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    res = classifier.classify_profile(profile)

    assert res.primary_purpose == PurposeCategory.DEVELOPER_TOOL
    assert res.confidence_score >= 0.80
    assert any(e.tag == "path:cargo_bin" for e in res.evidence_labels)


def test_unclassified_fallback(classifier: ApplicationPurposeClassifier) -> None:
    """Verify unknown binary without evidence gracefully defaults to UNKNOWN_UNCLASSIFIED."""
    profile = ApplicationProfile(
        app_id="com.obscure.unknown",
        display_name="Obscure Binary",
        app_type=ApplicationType.USER_CLI_TOOL,
        install_scope=InstallScope.USER_LOCAL,
        install_path="/opt/local/bin/obscure",
        executable_path="/opt/local/bin/obscure",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    res = classifier.classify_profile(profile)

    assert res.primary_purpose == PurposeCategory.UNKNOWN_UNCLASSIFIED
    assert res.confidence_score == 0.0
    assert res.classification_method == ClassificationMethod.FALLBACK_HEURISTIC
    assert len(res.evidence_labels) == 0


# ---------------------------------------------------------------------------
# 3. Safety & Charter Constraints (SC-01, SC-02, SC-03, SC-04)
# ---------------------------------------------------------------------------

def test_component_ownership_sovereignty_sc02(classifier: ApplicationPurposeClassifier) -> None:
    """Verify SC-02 sovereignty protection bars autonomous mutation of user-app purpose."""
    user_prof = ApplicationProfile(
        app_id="com.google.Chrome",
        display_name="Google Chrome",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Google Chrome.app",
        executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="vendor",
    )
    prot = classifier.evaluate_purpose_protection(user_prof)
    assert prot["is_user_managed_protected"] is True
    assert prot["is_autonomous_mutation_allowed"] is False
    assert prot["sovereignty_verdict"] == "PROTECTED_USER_SOVEREIGNTY"

    sys_prof = ApplicationProfile(
        app_id="com.apple.ActivityMonitor",
        display_name="Activity Monitor",
        app_type=ApplicationType.SYSTEM_CORE,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/System/Applications/Utilities/Activity Monitor.app",
        executable_path="/System/Applications/Utilities/Activity Monitor.app/Contents/MacOS/Activity Monitor",
        ownership=ComponentOwnership.SYSTEM_MANAGED,
        managed_by="system",
    )
    sys_prot = classifier.evaluate_purpose_protection(sys_prof)
    assert sys_prot["is_user_managed_protected"] is False
    assert sys_prot["is_autonomous_mutation_allowed"] is False
    assert sys_prot["sovereignty_verdict"] == "SYSTEM_CONTROLLED"


def test_privacy_boundary_validation_sc04() -> None:
    """Verify non-surveillance privacy boundary strictly forbids inspecting personal folders/documents."""
    home = Path.home()

    # Forbidden directories
    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*Documents"):
        validate_privacy_boundary(str(home / "Documents" / "Notes.txt"))

    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*Desktop"):
        validate_privacy_boundary(str(home / "Desktop" / "Screenshot.png"))

    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*.ssh"):
        validate_privacy_boundary(str(home / ".ssh" / "id_rsa"))

    with pytest.raises(ValueError, match="SC-04 Privacy Boundary Violation.*Downloads"):
        validate_privacy_boundary(str(home / "Downloads" / "setup.exe"))

    # Forbidden document extensions
    with pytest.raises(ValueError, match="Cannot inspect user document format '.docx'"):
        validate_privacy_boundary("/tmp/my_resume.docx")

    with pytest.raises(ValueError, match="Cannot inspect user document format '.pdf'"):
        validate_privacy_boundary("/Applications/Helper.app/Contents/doc.pdf")

    # Allowed paths
    assert validate_privacy_boundary("/Applications/Google Chrome.app") is True
    assert validate_privacy_boundary("/System/Applications/Utilities/Terminal.app") is True
    assert validate_privacy_boundary("/usr/local/bin/node") is True


def test_ast_safety_zero_ambient_shell_sc01() -> None:
    """Verify AST safety across Day 101 codebase (zero os.system or shell=True)."""
    target_files = [
        ROOT_DIR / "src/system_mind/applications/purpose_classifier.py",
        ROOT_DIR / "src/system_mind/packaging/application_purpose.py",
        ROOT_DIR / "tools/detect_application_purpose.py",
    ]
    for p_file in target_files:
        assert p_file.is_file(), f"Target file missing: {p_file}"
        tree = ast.parse(p_file.read_text(encoding="utf-8"), filename=str(p_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "system" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                    pytest.fail(f"AST Safety Violation (SC-01): os.system call detected in {p_file.name}:{node.lineno}")
                if node.func.attr in ("run", "Popen", "check_output", "call") and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess":
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            pytest.fail(f"AST Safety Violation (SC-01): shell=True detected in {p_file.name}:{node.lineno}")


# ---------------------------------------------------------------------------
# 4. Database Persistence, Migration, and Foreign Key Cascade Tests
# ---------------------------------------------------------------------------

def test_database_persistence_and_retrieval(db_conn: sqlite3.Connection, classifier: ApplicationPurposeClassifier) -> None:
    """Verify saving and retrieving application purpose classification in SQLite."""
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn

    profile = ApplicationProfile(
        app_id="com.microsoft.VSCode",
        display_name="Visual Studio Code",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Visual Studio Code.app",
        executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.microsoft.VSCode",
        metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
    )
    engine.save_profile(profile)

    cls_record = classifier.classify_profile(profile)
    classifier.save_classification(db_conn, cls_record)

    # Retrieve from DB
    retrieved = classifier.get_classification(db_conn, profile.profile_urn)
    assert retrieved is not None
    assert retrieved.app_id == "com.microsoft.VSCode"
    assert retrieved.primary_purpose == PurposeCategory.DEVELOPER_TOOL
    assert retrieved.confidence_score == cls_record.confidence_score
    assert len(retrieved.evidence_labels) == len(cls_record.evidence_labels)
    assert retrieved.scan_proves_safe is False

    # Check view v_application_purpose_summary
    cur = db_conn.execute(
        "SELECT * FROM v_application_purpose_summary WHERE profile_urn = ?",
        (profile.profile_urn,),
    )
    row = cur.fetchone()
    assert row is not None
    assert row["primary_purpose"] == "DEVELOPER_TOOL"
    assert row["scan_proves_safe"] == 0
    assert row["total_evidence_count"] >= 1


def test_schema_check_constraints_sc03(db_conn: sqlite3.Connection, classifier: ApplicationPurposeClassifier) -> None:
    """Verify SQLite CHECK constraints enforce scan_proves_safe = 0 and is_autonomous_mutation_allowed = 0."""
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn

    profile = ApplicationProfile(
        app_id="com.test.app",
        display_name="Test App",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Test.app",
        executable_path="/Applications/Test.app/Contents/MacOS/Test",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
    )
    engine.save_profile(profile)

    # Violate scan_proves_safe = 0 on application_purpose_classifications
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO application_purpose_classifications (
                classification_urn, profile_urn, app_id, primary_purpose,
                secondary_purposes_json, confidence_score, classification_method,
                ownership, is_user_managed_protected, is_autonomous_mutation_allowed,
                scan_proves_safe, privacy_boundary_validated, classified_at, provenance_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "urn:invalid:safe",
                profile.profile_urn,
                profile.app_id,
                "DEVELOPER_TOOL",
                "[]",
                0.95,
                "DETERMINISTIC_MULTI_SIGNAL",
                "USER_MANAGED",
                1,
                0,
                1,  # scan_proves_safe = 1 VIOLATES CHECK CONSTRAINT
                1,
                "2026-11-24T18:00:00Z",
                "system_mind:test",
            ),
        )

    # Violate is_autonomous_mutation_allowed = 0 on application_purpose_classifications
    with pytest.raises(sqlite3.IntegrityError):
        db_conn.execute(
            """
            INSERT INTO application_purpose_classifications (
                classification_urn, profile_urn, app_id, primary_purpose,
                secondary_purposes_json, confidence_score, classification_method,
                ownership, is_user_managed_protected, is_autonomous_mutation_allowed,
                scan_proves_safe, privacy_boundary_validated, classified_at, provenance_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "urn:invalid:mutation",
                profile.profile_urn,
                profile.app_id,
                "DEVELOPER_TOOL",
                "[]",
                0.95,
                "DETERMINISTIC_MULTI_SIGNAL",
                "USER_MANAGED",
                1,
                1,  # is_autonomous_mutation_allowed = 1 VIOLATES CHECK CONSTRAINT
                0,
                1,
                "2026-11-24T18:00:00Z",
                "system_mind:test",
            ),
        )


def test_foreign_key_cascade_deletion(db_conn: sqlite3.Connection, classifier: ApplicationPurposeClassifier) -> None:
    """Verify that deleting an application_profile cleanly cascades to purpose records and evidence labels."""
    engine = ApplicationProfileEngine(db_path=":memory:")
    engine._conn = db_conn

    profile = ApplicationProfile(
        app_id="com.cascade.test",
        display_name="Cascade Test",
        app_type=ApplicationType.USER_DESKTOP_APP,
        install_scope=InstallScope.SYSTEM_WIDE,
        install_path="/Applications/Cascade.app",
        executable_path="/Applications/Cascade.app/Contents/MacOS/Cascade",
        ownership=ComponentOwnership.USER_MANAGED,
        managed_by="user",
        bundle_id="com.cascade.test",
        metadata={"LSApplicationCategoryType": "public.app-category.developer-tools"},
    )
    engine.save_profile(profile)

    cls_record = classifier.classify_profile(profile)
    classifier.save_classification(db_conn, cls_record)

    # Confirm inserted
    assert classifier.get_classification(db_conn, profile.profile_urn) is not None
    cur = db_conn.execute(
        "SELECT COUNT(*) FROM application_purpose_evidence_labels WHERE profile_urn = ?",
        (profile.profile_urn,),
    )
    assert cur.fetchone()[0] > 0

    # Delete the profile
    db_conn.execute("DELETE FROM application_profiles WHERE profile_urn = ?", (profile.profile_urn,))
    db_conn.commit()

    # Classification and evidence labels must be cascade deleted
    assert classifier.get_classification(db_conn, profile.profile_urn) is None
    cur = db_conn.execute(
        "SELECT COUNT(*) FROM application_purpose_evidence_labels WHERE profile_urn = ?",
        (profile.profile_urn,),
    )
    assert cur.fetchone()[0] == 0


def test_migration_0032_rollback_and_reapply(db_conn: sqlite3.Connection) -> None:
    """Verify clean rollback and re-apply of migration 0032."""
    migration_file = ROOT_DIR / "src/system_mind/database/migrations/0032_application_purpose_classifications.sql"
    assert migration_file.is_file()
    sql = migration_file.read_text(encoding="utf-8")

    up_sql = sql.split("-- DOWN")[0]
    down_sql = sql.split("-- DOWN")[1]

    # Rollback
    db_conn.executescript(down_sql)

    # Tables and views should no longer exist
    cur = db_conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type IN ('table', 'view') AND name LIKE 'application_purpose_%'"
    )
    assert cur.fetchone()[0] == 0

    # Re-apply
    db_conn.executescript(up_sql)
    cur = db_conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type IN ('table', 'view') AND name LIKE 'application_purpose_%'"
    )
    assert cur.fetchone()[0] == 2  # 2 tables


# ---------------------------------------------------------------------------
# 5. Packaging Validator & CLI Tool Tests
# ---------------------------------------------------------------------------

def test_packaging_validator_audit() -> None:
    """Verify that ApplicationPurposeValidator passes all packaging checks."""
    result = ApplicationPurposeValidator.audit(ROOT_DIR)
    assert result.valid is True
    assert result.module_present is True
    assert result.migration_present is True
    assert result.design_note_present is True
    assert result.tool_present is True
    assert result.ast_safety_valid is True
    assert result.charter_invariants_valid is True
    assert result.functional_verification_valid is True
    assert result.scan_proves_safe is False
    assert len(result.issues) == 0


def test_cli_audit_command() -> None:
    """Verify running detect_application_purpose.py --audit succeeds."""
    proc = subprocess.run(
        [sys.executable, str(ROOT_DIR / "tools/detect_application_purpose.py"), "--audit", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["valid"] is True
    assert data["scan_proves_safe"] is False


def test_cli_mock_command() -> None:
    """Verify running detect_application_purpose.py --mock succeeds and outputs classifications."""
    proc = subprocess.run(
        [sys.executable, str(ROOT_DIR / "tools/detect_application_purpose.py"), "--mock", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert isinstance(data, list)
    assert len(data) >= 4
    for item in data:
        assert item["scan_proves_safe"] is False
        assert "evidence_labels" in item
