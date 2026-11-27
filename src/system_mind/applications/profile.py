"""Application profile engine, schema validator, and non-surveillance boundary enforcer."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

from system_mind.applications.models import (
    ApplicationProfile,
    ApplicationType,
    AppProfileCategory,
    ComponentOwnership,
    InstallScope,
    NetworkCapability,
    OwnershipTransitionRecord,
    PackageSource,
    PublisherIdentity,
    SandboxStatus,
    SignatureStatus,
    SigningAuthority,
)
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.logging import get_logger

logger = get_logger("system_mind.applications.profile")


class ApplicationProfileValidator:
    """Validates application profiles against schema contracts, safety invariants, and the non-surveillance boundary."""

    # Explicit prohibited patterns indicating invasive user surveillance or private personal data
    FORBIDDEN_PATH_PATTERNS = (
        r"/users/[^/]+/documents(/.*)?$",
        r"/users/[^/]+/desktop(/.*)?$",
        r"/users/[^/]+/downloads(/.*)?$",
        r"/users/[^/]+/pictures(/.*)?$",
        r"/users/[^/]+/movies(/.*)?$",
        r"/users/[^/]+/music(/.*)?$",
        r"/home/[^/]+/documents(/.*)?$",
        r"/home/[^/]+/desktop(/.*)?$",
        r"/home/[^/]+/downloads(/.*)?$",
        r"c:\\users\\[^\\]+\\documents(\\.*)?$",
        r"c:\\users\\[^\\]+\\desktop(\\.*)?$",
        r"c:\\users\\[^\\]+\\downloads(\\.*)?$",
        r"(^|/)\.ssh(/.*)?$",
        r"(^|/)\.aws(/.*)?$",
        r"(^|/)\.gnupg(/.*)?$",
        r"(^|/)\.kube(/.*)?$",
    )

    # Prohibited metadata keys indicating surveillance or private user content scraping
    FORBIDDEN_METADATA_KEYS = (
        "keystroke",
        "keystrokes",
        "screen_capture",
        "screen_content",
        "browser_history",
        "browsing_history",
        "clipboard",
        "clipboard_content",
        "audio_stream",
        "audio_buffer",
        "document_content",
        "file_content",
        "password",
        "secret",
        "private_key",
        "token",
        "cookie",
    )

    # Personal document file extensions that must not be tracked as application executables
    PROHIBITED_FILE_EXTENSIONS = (
        ".docx", ".xlsx", ".pptx", ".pdf", ".txt", ".pages", ".numbers",
        ".key", ".rtf", ".odt", ".jpg", ".png", ".mp4", ".mov", ".zip"
    )

    @classmethod
    def validate(cls, profile: ApplicationProfile) -> List[str]:
        """Validate an ApplicationProfile against schema, invariants, and privacy boundaries."""
        violations: List[str] = []

        # 1. Non-negotiable charter invariant SC-03: Scan != Safe
        if profile.scan_proves_safe is not False:
            violations.append("SC-03 Invariant Violation: scan_proves_safe must be False.")

        # 2. Basic structural schema validity
        if not profile.app_id or not profile.app_id.strip():
            violations.append("Schema Error: app_id cannot be empty.")
        if not profile.display_name or not profile.display_name.strip():
            violations.append("Schema Error: display_name cannot be empty.")
        if not profile.install_path or not profile.install_path.strip():
            violations.append("Schema Error: install_path cannot be empty.")
        if not profile.executable_path or not profile.executable_path.strip():
            violations.append("Schema Error: executable_path cannot be empty.")

        # 3. Component ownership consistency
        effective_category = profile.effective_category
        if effective_category in (AppProfileCategory.SYSTEM_CORE, AppProfileCategory.SYSTEM_BUNDLED):
            if profile.ownership != ComponentOwnership.SYSTEM_MANAGED:
                violations.append(
                    f"Ownership Invariant Violation: Category '{effective_category.value}' "
                    f"must be SYSTEM_MANAGED, got '{profile.ownership.value}'."
                )

        # 4. Autonomous update exclusion for USER_MANAGED
        if profile.ownership == ComponentOwnership.USER_MANAGED:
            if not profile.is_excluded_from_autonomous_updates:
                violations.append(
                    "Safety Invariant Violation: USER_MANAGED application must have "
                    "is_excluded_from_autonomous_updates = True."
                )

        # 5. Non-Surveillance & Privacy Boundary Enforcement
        norm_install = profile.install_path.lower().replace("\\", "/")
        norm_exec = profile.executable_path.lower().replace("\\", "/")

        for pattern in cls.FORBIDDEN_PATH_PATTERNS:
            if re.search(pattern, norm_install) or re.search(pattern, norm_exec):
                violations.append(
                    f"Privacy Violation: Application path violates non-surveillance boundary "
                    f"by referencing personal user folders: '{profile.install_path}'."
                )
                break

        # Check for user document extensions mistakenly configured as executables
        for ext in cls.PROHIBITED_FILE_EXTENSIONS:
            if norm_exec.endswith(ext):
                violations.append(
                    f"Privacy Violation: Executable path points to user document with extension '{ext}': '{profile.executable_path}'."
                )
                break

        # Check metadata keys for surveillance or credential scraping
        for key in profile.metadata.keys():
            k_lower = key.lower()
            if any(forbidden in k_lower for forbidden in cls.FORBIDDEN_METADATA_KEYS):
                violations.append(
                    f"Surveillance Violation: Metadata key '{key}' violates non-surveillance boundary."
                )

        return violations

    @classmethod
    def is_valid(cls, profile: ApplicationProfile) -> bool:
        """Check if an ApplicationProfile is completely valid without violations."""
        return len(cls.validate(profile)) == 0


class ApplicationProfileEngine:
    """Domain engine for managing application profiles, ownership categorization, and persistent schema operations."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> None:
        self._db_path = db_path or ":memory:"
        self._conn = conn
        self._own_conn = False

        if self._conn is None:
            self._conn = sqlite3.connect(self._db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._own_conn = True
        else:
            self._conn.row_factory = sqlite3.Row

    @property
    def conn(self) -> sqlite3.Connection:
        """Return the underlying SQLite connection."""
        return self._conn

    def close(self) -> None:
        """Close connection if owned."""
        if self._own_conn and self._conn:
            self._conn.close()

    def ensure_schema(self) -> None:
        """Apply all database migrations up through 0025."""
        migrator = DatabaseMigrator(DatabaseConfig(db_path=self._db_path))
        migrator.apply_all(conn=self._conn)

    def save_profile(
        self,
        profile: ApplicationProfile,
        device_id: str = "default",
        track_version: bool = False,
        evidence_source: str = "inventory:scan",
    ) -> Optional[Any]:
        """Validate and upsert an ApplicationProfile into persistent storage with optional version tracking."""
        violations = ApplicationProfileValidator.validate(profile)
        if violations:
            raise ValueError(f"ApplicationProfile validation failed: {'; '.join(violations)}")

        previous_profile = None
        is_initial = False
        if track_version:
            previous_profile = self.get_profile(profile.app_id, device_id=device_id)
            if previous_profile is None:
                is_initial = True

        row = profile.to_db_row(device_id=device_id)

        sql = """
        INSERT INTO application_profiles (
            profile_urn, device_id, app_id, display_name, bundle_id,
            version, build_version, architecture, ownership, app_category,
            install_scope, install_path, executable_path, publisher_name,
            team_id, signing_authority, signature_status, package_source,
            sandbox_status, is_excluded_from_autonomous_updates,
            declared_entitlements_json, framework_dependencies_json,
            network_capability, background_modes_json, privacy_risk_score,
            metadata_json, observed_at, provenance_source, scan_proves_safe
        ) VALUES (
            :profile_urn, :device_id, :app_id, :display_name, :bundle_id,
            :version, :build_version, :architecture, :ownership, :app_category,
            :install_scope, :install_path, :executable_path, :publisher_name,
            :team_id, :signing_authority, :signature_status, :package_source,
            :sandbox_status, :is_excluded_from_autonomous_updates,
            :declared_entitlements_json, :framework_dependencies_json,
            :network_capability, :background_modes_json, :privacy_risk_score,
            :metadata_json, :observed_at, :provenance_source, :scan_proves_safe
        )
        ON CONFLICT(profile_urn) DO UPDATE SET
            display_name = excluded.display_name,
            bundle_id = excluded.bundle_id,
            version = excluded.version,
            build_version = excluded.build_version,
            architecture = excluded.architecture,
            ownership = excluded.ownership,
            app_category = excluded.app_category,
            install_scope = excluded.install_scope,
            install_path = excluded.install_path,
            executable_path = excluded.executable_path,
            publisher_name = excluded.publisher_name,
            team_id = excluded.team_id,
            signing_authority = excluded.signing_authority,
            signature_status = excluded.signature_status,
            package_source = excluded.package_source,
            sandbox_status = excluded.sandbox_status,
            is_excluded_from_autonomous_updates = excluded.is_excluded_from_autonomous_updates,
            declared_entitlements_json = excluded.declared_entitlements_json,
            framework_dependencies_json = excluded.framework_dependencies_json,
            network_capability = excluded.network_capability,
            background_modes_json = excluded.background_modes_json,
            privacy_risk_score = excluded.privacy_risk_score,
            metadata_json = excluded.metadata_json,
            observed_at = excluded.observed_at,
            provenance_source = excluded.provenance_source,
            scan_proves_safe = excluded.scan_proves_safe;
        """
        self._conn.execute(sql, row)
        self._conn.commit()

        transition_record = None
        if track_version:
            from system_mind.applications.version_tracker import ApplicationVersionTracker
            tracker = ApplicationVersionTracker(self._conn)
            transition_record = tracker.track_profile_update(
                current_profile=profile,
                previous_profile=previous_profile,
                device_id=device_id,
                evidence_source=evidence_source,
                is_initial=is_initial,
            )
        return transition_record

    def get_profile(self, app_id: str, device_id: str = "default") -> Optional[ApplicationProfile]:
        """Retrieve an ApplicationProfile by app_id and device_id, or by profile_urn."""
        if app_id.startswith("urn:"):
            sql = "SELECT * FROM application_profiles WHERE profile_urn = ? LIMIT 1;"
            cursor = self._conn.execute(sql, (app_id,))
        else:
            sql = """
            SELECT * FROM application_profiles
            WHERE device_id = ? AND app_id = ?
            LIMIT 1;
            """
            cursor = self._conn.execute(sql, (device_id, app_id))
        row = cursor.fetchone()
        if not row:
            return None
        return self._row_to_profile(row)

    def get_profile_by_bundle_id(self, bundle_id: str, device_id: str = "default") -> Optional[ApplicationProfile]:
        """Retrieve an ApplicationProfile by reverse-DNS bundle_id and device_id."""
        sql = """
        SELECT * FROM application_profiles
        WHERE device_id = ? AND LOWER(bundle_id) = LOWER(?)
        LIMIT 1;
        """
        cursor = self._conn.execute(sql, (device_id, bundle_id))
        row = cursor.fetchone()
        if not row:
            return None
        return self._row_to_profile(row)

    def list_profiles(
        self,
        device_id: Optional[str] = None,
        ownership: Optional[ComponentOwnership] = None,
        category: Optional[AppProfileCategory] = None,
    ) -> List[ApplicationProfile]:
        """List application profiles matching optional filter predicates."""
        conditions: List[str] = []
        params: List[Any] = []

        if device_id:
            conditions.append("device_id = ?")
            params.append(device_id)
        if ownership:
            conditions.append("ownership = ?")
            params.append(ownership.value)
        if category:
            conditions.append("app_category = ?")
            params.append(category.value)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"SELECT * FROM application_profiles {where_clause} ORDER BY observed_at DESC;"

        cursor = self._conn.execute(sql, params)
        return [self._row_to_profile(row) for row in cursor.fetchall()]

    def record_ownership_transition(
        self,
        profile_urn: str,
        previous_ownership: ComponentOwnership,
        new_ownership: ComponentOwnership,
        reason: str,
        actor: str = "operator",
    ) -> OwnershipTransitionRecord:
        """Record an ownership transition in the immutable audit history table."""
        history_id = f"hist:{uuid.uuid4().hex[:16]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        record = OwnershipTransitionRecord(
            history_id=history_id,
            profile_urn=profile_urn,
            previous_ownership=previous_ownership,
            new_ownership=new_ownership,
            transition_reason=reason,
            actor=actor,
            transitioned_at=now_iso,
            scan_proves_safe=False,
        )

        sql = """
        INSERT INTO application_ownership_history (
            history_id, profile_urn, previous_ownership, new_ownership,
            transition_reason, actor, transitioned_at, scan_proves_safe
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, 0
        );
        """
        self._conn.execute(
            sql,
            (
                record.history_id,
                record.profile_urn,
                record.previous_ownership.value,
                record.new_ownership.value,
                record.transition_reason,
                record.actor,
                record.transitioned_at,
            ),
        )

        # Also update the profile's current ownership in application_profiles
        update_sql = """
        UPDATE application_profiles
        SET ownership = ?,
            is_excluded_from_autonomous_updates = CASE WHEN ? IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE is_excluded_from_autonomous_updates END
        WHERE profile_urn = ?;
        """
        self._conn.execute(update_sql, (new_ownership.value, new_ownership.value, profile_urn))
        self._conn.commit()

        return record

    def get_ownership_history(self, profile_urn: str) -> List[OwnershipTransitionRecord]:
        """Retrieve audit history of ownership transitions for a given profile."""
        sql = """
        SELECT * FROM application_ownership_history
        WHERE profile_urn = ?
        ORDER BY transitioned_at DESC;
        """
        cursor = self._conn.execute(sql, (profile_urn,))
        records: List[OwnershipTransitionRecord] = []
        for row in cursor.fetchall():
            records.append(
                OwnershipTransitionRecord(
                    history_id=row["history_id"],
                    profile_urn=row["profile_urn"],
                    previous_ownership=ComponentOwnership(row["previous_ownership"]),
                    new_ownership=ComponentOwnership(row["new_ownership"]),
                    transition_reason=row["transition_reason"],
                    actor=row["actor"],
                    transitioned_at=row["transitioned_at"],
                    scan_proves_safe=False,
                )
            )
        return records

    def get_version_history(self, profile_urn: str) -> List[Any]:
        """Retrieve audit history of version transitions for a given profile."""
        from system_mind.applications.version_tracker import ApplicationVersionTracker

        tracker = ApplicationVersionTracker(self._conn)
        return tracker.get_version_history(profile_urn)

    def get_version_downgrades(self, device_id: Optional[str] = None) -> List[Any]:
        """Retrieve all recorded DOWNGRADE transition events for forensic auditing."""
        from system_mind.applications.version_tracker import ApplicationVersionTracker

        tracker = ApplicationVersionTracker(self._conn)
        return tracker.get_downgrades(device_id)

    def map_and_save_directories(
        self,
        profile: ApplicationProfile,
        user_home: Optional[Path] = None,
        calculate_sizes: bool = True,
        only_existing: bool = False,
        device_id: str = "default",
    ) -> List[Any]:
        """Map and persist directory mappings for an application profile."""
        from system_mind.applications.directory_mapper import ApplicationDirectoryMapper

        mapper = ApplicationDirectoryMapper(self._conn)
        mappings = mapper.map_application(
            profile=profile,
            user_home=user_home,
            calculate_sizes=calculate_sizes,
            only_existing=only_existing,
            device_id=device_id,
        )
        mapper.save_directory_mappings(mappings)
        return mappings

    def get_directory_mappings(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        directory_type: Optional[Any] = None,
        only_existing: bool = False,
    ) -> List[Any]:
        """Retrieve directory mappings for a profile or app_id."""
        from system_mind.applications.directory_mapper import ApplicationDirectoryMapper

        mapper = ApplicationDirectoryMapper(self._conn)
        return mapper.get_directory_mappings(
            profile_urn=profile_urn,
            app_id=app_id,
            directory_type=directory_type,
            only_existing=only_existing,
        )

    def get_footprint_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
    ) -> Optional[Any]:
        """Retrieve footprint summary for an application profile."""
        from system_mind.applications.directory_mapper import ApplicationDirectoryMapper

        mapper = ApplicationDirectoryMapper(self._conn)
        return mapper.get_footprint_summary(profile_urn=profile_urn, app_id=app_id)

    def associate_and_save_processes(
        self,
        processes: List[Any],
    ) -> List[Any]:
        """Associate a batch of running processes with stored application profiles and persist."""
        from system_mind.applications.process_associator import ProcessApplicationAssociator

        associator = ProcessApplicationAssociator(self._conn)
        profiles = self.list_profiles()
        records = associator.associate_batch(processes, profiles)
        associator.save_associations(records)
        return records

    def get_associated_processes(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        only_active: bool = True,
    ) -> List[Any]:
        """Retrieve associated running processes for an application."""
        from system_mind.applications.process_associator import ProcessApplicationAssociator

        associator = ProcessApplicationAssociator(self._conn)
        return associator.get_associations(
            profile_urn=profile_urn,
            app_id=app_id,
            only_active=only_active,
        )

    def get_application_process_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
    ) -> Optional[Any]:
        """Retrieve aggregated active process summary for an application profile."""
        from system_mind.applications.process_associator import ProcessApplicationAssociator

        associator = ProcessApplicationAssociator(self._conn)
        return associator.get_application_process_summary(profile_urn=profile_urn, app_id=app_id)

    def map_and_save_dependencies(
        self,
        profile: ApplicationProfile,
        observed_libraries: Optional[List[str]] = None,
    ) -> List[Any]:
        """Map statically declared and dynamically observed dependencies for an application profile and persist."""
        from system_mind.applications.dependency_mapper import ApplicationDependencyMapper

        mapper = ApplicationDependencyMapper(self._conn)
        return mapper.map_application_dependencies(
            profile=profile,
            observed_libraries=observed_libraries,
            save=True,
        )

    def get_application_dependencies(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
        dependency_category: Optional[Any] = None,
        missing_only: bool = False,
    ) -> List[Any]:
        """Retrieve stored dependency mappings for an application profile."""
        from system_mind.applications.dependency_mapper import ApplicationDependencyMapper

        mapper = ApplicationDependencyMapper(self._conn)
        return mapper.get_dependency_mappings(
            profile_urn=profile_urn,
            app_id=app_id,
            dependency_category=dependency_category,
            missing_only=missing_only,
        )

    def get_dependency_summary(
        self,
        profile_urn: Optional[str] = None,
        app_id: Optional[str] = None,
    ) -> Optional[Any]:
        """Retrieve aggregated dependency summary for an application profile."""
        from system_mind.applications.dependency_mapper import ApplicationDependencyMapper

        mapper = ApplicationDependencyMapper(self._conn)
        return mapper.get_dependency_summary(profile_urn=profile_urn, app_id=app_id)

    def record_resource_sample(
        self,
        sample: Any,
        profile: Optional[ApplicationProfile] = None,
    ) -> Any:
        """Incorporate an instantaneous resource sample into the application's statistical baseline."""
        from system_mind.applications.resource_baseline import ApplicationResourceBaselineCollector

        collector = ApplicationResourceBaselineCollector(self._conn)
        return collector.record_sample(sample=sample, profile=profile, save=True)

    def get_resource_baseline(
        self,
        app_id: str,
        execution_state: Optional[Any] = None,
    ) -> Optional[Any]:
        """Retrieve stored resource baseline for an application."""
        from system_mind.applications.resource_baseline import (
            ApplicationResourceBaselineCollector,
            ExecutionState,
        )

        collector = ApplicationResourceBaselineCollector(self._conn)
        state = execution_state or ExecutionState.ACTIVE
        return collector.get_baseline(app_id=app_id, execution_state=state)

    def list_resource_baselines(
        self,
        app_id: Optional[str] = None,
    ) -> List[Any]:
        """List stored resource baselines, optionally filtered by application."""
        from system_mind.applications.resource_baseline import ApplicationResourceBaselineCollector

        collector = ApplicationResourceBaselineCollector(self._conn)
        return collector.list_baselines(app_id=app_id)

    def evaluate_resource_deviation(
        self,
        sample: Any,
    ) -> Any:
        """Evaluate an instantaneous resource sample against historical baseline."""
        from system_mind.applications.resource_baseline import ApplicationResourceBaselineCollector

        collector = ApplicationResourceBaselineCollector(self._conn)
        return collector.evaluate_resource_deviation(sample=sample)

    def record_permissions_and_entitlements(
        self,
        profile_urn: str,
        app_id: str,
        bundle_path: Optional[Any] = None,
        declared_entitlements: Optional[List[str]] = None,
        info_plist_data: Optional[Dict[str, Any]] = None,
    ) -> List[Any]:
        """Record and persist declared entitlements and Info.plist privacy descriptions."""
        from system_mind.applications.permission_recorder import ApplicationPermissionRecorder

        return ApplicationPermissionRecorder.record_application_capabilities(
            profile_urn=profile_urn,
            app_id=app_id,
            bundle_path=bundle_path,
            declared_entitlements=declared_entitlements,
            info_plist_data=info_plist_data,
            db_conn=self._conn,
        )

    def get_application_permissions(
        self,
        profile_urn: str,
    ) -> List[Any]:
        """Retrieve stored permission entries for an application profile."""
        from system_mind.applications.permission_recorder import ApplicationPermissionRecorder

        return ApplicationPermissionRecorder.get_application_permissions(
            profile_urn=profile_urn,
            db_conn=self._conn,
        )

    def get_permission_summary(
        self,
        profile_urn: str,
    ) -> Optional[Any]:
        """Retrieve aggregated permission summary from v_application_permission_summary."""
        from system_mind.applications.permission_recorder import ApplicationPermissionRecorder

        return ApplicationPermissionRecorder.get_application_permission_summary(
            profile_urn=profile_urn,
            db_conn=self._conn,
        )

    def evaluate_permission_protection(
        self,
        profile_urn: str,
        ownership: Union[ComponentOwnership, str],
        requested_mutation: str = "MODIFY_PERMISSION",
    ) -> Dict[str, Any]:
        """Evaluate permission protection under SC-02."""
        from system_mind.applications.permission_recorder import ApplicationPermissionRecorder

        return ApplicationPermissionRecorder.evaluate_permission_protection(
            profile_urn=profile_urn,
            ownership=ownership,
            requested_mutation=requested_mutation,
        )

    def classify_application_purpose(
        self,
        profile_urn: str,
        bundle_metadata: Optional[Dict[str, Any]] = None,
        dependencies: Optional[List[str]] = None,
        entitlements: Optional[List[str]] = None,
        process_roles: Optional[List[str]] = None,
        save: bool = True,
    ) -> Any:
        """Classify purpose of an application profile and optionally persist to SQLite."""
        from system_mind.applications.purpose_classifier import ApplicationPurposeClassifier

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        classifier = ApplicationPurposeClassifier()
        classification = classifier.classify_profile(
            profile=profile,
            bundle_metadata=bundle_metadata,
            dependencies=dependencies,
            entitlements=entitlements,
            process_roles=process_roles,
        )

        if save:
            classifier.save_classification(self._conn, classification)

        return classification

    def get_application_purpose(
        self,
        profile_urn: str,
    ) -> Optional[Any]:
        """Fetch purpose classification record for an application profile."""
        from system_mind.applications.purpose_classifier import ApplicationPurposeClassifier

        classifier = ApplicationPurposeClassifier()
        return classifier.get_classification(self._conn, profile_urn)

    def list_application_purposes(
        self,
        primary_purpose: Optional[Any] = None,
    ) -> List[Any]:
        """List purpose classifications, optionally filtered by primary purpose."""
        from system_mind.applications.purpose_classifier import ApplicationPurposeClassifier

        classifier = ApplicationPurposeClassifier()
        return classifier.list_classifications(self._conn, primary_purpose=primary_purpose)

    def evaluate_purpose_protection(
        self,
        profile_urn: str,
    ) -> Dict[str, Any]:
        """Evaluate SC-02 purpose protection for an application profile."""
        from system_mind.applications.purpose_classifier import ApplicationPurposeClassifier

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        classifier = ApplicationPurposeClassifier()
        return classifier.evaluate_purpose_protection(profile)

    def add_user_tag(
        self,
        profile_urn: str,
        tag_name: str,
        tag_domain: Any = "ORGANIZATIONAL",
        actor: str = "user",
        justification: str = "User defined tag",
    ) -> Any:
        """Create and persist an active user-created tag for an application profile."""
        from system_mind.applications.workflow_context import (
            ApplicationTagWorkflowManager,
            TagDomain,
        )

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        domain = TagDomain(tag_domain) if isinstance(tag_domain, str) else tag_domain
        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.create_user_tag(
            profile_urn=profile_urn,
            app_id=profile.app_id,
            tag_name=tag_name,
            tag_domain=domain,
            actor=actor,
            justification=justification,
        )

    def propose_user_tag(
        self,
        profile_urn: str,
        tag_name: str,
        tag_domain: Any = "FUNCTIONAL",
        actor: str = "agent_proposal",
        justification: str = "Heuristic proposal awaiting approval",
    ) -> Any:
        """Propose a tag for an application profile awaiting human confirmation."""
        from system_mind.applications.workflow_context import (
            ApplicationTagWorkflowManager,
            TagDomain,
        )

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        domain = TagDomain(tag_domain) if isinstance(tag_domain, str) else tag_domain
        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.propose_tag(
            profile_urn=profile_urn,
            app_id=profile.app_id,
            tag_name=tag_name,
            tag_domain=domain,
            actor=actor,
            justification=justification,
        )

    def approve_user_tag(
        self,
        profile_urn: str,
        tag_name: str,
        actor: str = "user",
    ) -> Any:
        """Approve a previously proposed tag, making it active for policy."""
        from system_mind.applications.workflow_context import ApplicationTagWorkflowManager

        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.approve_tag(profile_urn=profile_urn, tag_name=tag_name, actor=actor)

    def get_application_tags(
        self,
        profile_urn: str,
        only_active: bool = False,
    ) -> List[Any]:
        """Fetch all tags for an application profile."""
        from system_mind.applications.workflow_context import ApplicationTagWorkflowManager

        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.get_tags_for_profile(profile_urn=profile_urn, only_active=only_active)

    def get_workflow_summary(
        self,
        profile_urn: str,
    ) -> Optional[Dict[str, Any]]:
        """Fetch aggregated workflow summary from v_application_workflow_summary."""
        from system_mind.applications.workflow_context import ApplicationTagWorkflowManager

        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.get_workflow_summary(profile_urn=profile_urn)

    def evaluate_tag_protection(
        self,
        profile_urn: str,
    ) -> Dict[str, Any]:
        """Evaluate SC-02 tag protection for an application profile."""
        from system_mind.applications.workflow_context import ApplicationTagWorkflowManager

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        manager = ApplicationTagWorkflowManager(db_conn=self._conn)
        return manager.evaluate_tag_protection(profile)

    def save_behaviour_baseline(
        self,
        baseline: Any,
    ) -> None:
        """Persist or update an application behavior baseline in the database."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        ApplicationBehaviourBaselineManager.save_baseline(self._conn, baseline)

    def get_behaviour_baseline(
        self,
        profile_urn: str,
    ) -> Optional[Any]:
        """Fetch an application behavior baseline by profile URN."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        return ApplicationBehaviourBaselineManager.get_baseline(self._conn, profile_urn)

    def list_behaviour_baselines(
        self,
    ) -> List[Any]:
        """List all application behavior baselines."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        return ApplicationBehaviourBaselineManager.list_baselines(self._conn)

    def record_behaviour_observation(
        self,
        obs: Any,
    ) -> str:
        """Record an empirical behavioral observation for an application profile."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        profile = self.get_profile(obs.profile_urn)
        is_user = profile.is_user_managed_protected if profile else True
        return ApplicationBehaviourBaselineManager.record_observation(self._conn, obs, is_user_managed=is_user)

    def get_behaviour_observations(
        self,
        profile_urn: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Retrieve recent empirical observations for an application profile."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        return ApplicationBehaviourBaselineManager.get_observations(self._conn, profile_urn, limit=limit)

    def get_behaviour_summary(
        self,
        profile_urn: str,
    ) -> Optional[Dict[str, Any]]:
        """Fetch aggregated behavioral metrics from v_application_behaviour_summary."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        return ApplicationBehaviourBaselineManager.get_behaviour_summary(self._conn, profile_urn)

    def freeze_behaviour_baseline(
        self,
        profile_urn: str,
    ) -> Optional[Any]:
        """Freeze an application behavior baseline to prevent autonomous changes."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        return ApplicationBehaviourBaselineManager.freeze_baseline(self._conn, profile_urn)

    def evaluate_behaviour_protection(
        self,
        profile_urn: str,
    ) -> Dict[str, Any]:
        """Evaluate SC-02 baseline protection for an application profile."""
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        return ApplicationBehaviourBaselineManager.evaluate_baseline_protection(
            profile_urn=profile.profile_urn,
            ownership=profile.ownership,
        )

    def evaluate_behaviour_deviation(
        self,
        observation: Any,
    ) -> Optional[Any]:
        """Evaluate an empirical observation against historical behavioral baseline."""
        from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector

        baseline = self.get_behaviour_baseline(observation.profile_urn)
        if not baseline:
            return None

        profile = self.get_profile(observation.profile_urn)
        is_user = profile.is_user_managed_protected if profile else True

        record = ApplicationDeviationDetector.evaluate_observation(
            baseline=baseline,
            observation=observation,
            is_user_managed=is_user,
        )
        if record:
            ApplicationDeviationDetector.save_deviation(self._conn, record)
        return record

    def get_application_deviations(
        self,
        profile_urn: str,
    ) -> List[Any]:
        """Retrieve all recorded behavioral deviations for an application profile."""
        from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector

        return ApplicationDeviationDetector.get_deviations_for_profile(self._conn, profile_urn)

    def get_deviation_summary(
        self,
        profile_urn: str,
    ) -> Optional[Dict[str, Any]]:
        """Fetch summarized deviation metrics from v_application_deviation_summary."""
        from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector

        return ApplicationDeviationDetector.get_deviation_summary(self._conn, profile_urn)

    def evaluate_blocking_sovereignty(
        self,
        profile_urn: str,
    ) -> Dict[str, Any]:
        """Confirm non-disruptive guarantee and SC-02 blocking prohibition."""
        from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector

        profile = self.get_profile(profile_urn)
        if not profile:
            raise KeyError(f"Application profile not found for URN: {profile_urn}")

        return ApplicationDeviationDetector.evaluate_blocking_sovereignty(
            profile_urn=profile.profile_urn,
            ownership=profile.ownership,
        )

    def get_profile_detail(
        self,
        identifier: str,
        device_id: str = "default",
    ) -> Optional[Any]:
        """Fetch unified 360-degree application profile detail contract."""
        from system_mind.applications.profile_api import ApplicationProfileDetailApi

        api = ApplicationProfileDetailApi(engine=self)
        return api.get_profile_detail(identifier=identifier, device_id=device_id)

    def list_inventory_overview(
        self,
        ownership: Optional[ComponentOwnership] = None,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
        device_id: str = "default",
    ) -> Any:
        """Query paginated application inventory overview using migration 0036 catalog views."""
        from system_mind.applications.profile_api import (
            ApplicationProfileDetailApi,
            ApplicationProfileQueryRequest,
        )

        api = ApplicationProfileDetailApi(engine=self)
        req = ApplicationProfileQueryRequest(
            device_id=device_id,
            ownership=ownership,
            category=category,
            search=search,
            limit=limit,
            offset=offset,
        )
        return api.list_profiles(request=req)

    def get_inventory_metrics(
        self,
        device_id: str = "default",
    ) -> Any:
        """Fetch system-wide application inventory metrics from v_application_inventory_metrics."""
        from system_mind.applications.profile_api import ApplicationProfileDetailApi

        api = ApplicationProfileDetailApi(engine=self)
        return api.get_inventory_metrics(device_id=device_id)

    def _row_to_profile(self, row: sqlite3.Row) -> ApplicationProfile:
        """Convert a database row to an ApplicationProfile dataclass instance."""
        app_category = AppProfileCategory(row["app_category"])
        
        # Derive legacy ApplicationType from category
        if app_category in (AppProfileCategory.SYSTEM_CORE, AppProfileCategory.SYSTEM_BUNDLED):
            app_type = ApplicationType.SYSTEM_CORE
        elif app_category == AppProfileCategory.DEVELOPER_RUNTIME:
            app_type = ApplicationType.DEVELOPER_TOOLCHAIN
        elif app_category == AppProfileCategory.PROJECT_WORKSPACE:
            app_type = ApplicationType.PROJECT_DEPENDENCY
        elif app_category == AppProfileCategory.USER_CLI_PACKAGE:
            app_type = ApplicationType.USER_CLI_TOOL
        elif app_category == AppProfileCategory.BACKGROUND_DAEMON_AGENT:
            app_type = ApplicationType.BACKGROUND_SERVICE
        else:
            app_type = ApplicationType.USER_DESKTOP_APP

        metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
        declared_entitlements = json.loads(row["declared_entitlements_json"]) if row["declared_entitlements_json"] else []
        framework_dependencies = json.loads(row["framework_dependencies_json"]) if row["framework_dependencies_json"] else []
        background_modes = json.loads(row["background_modes_json"]) if row["background_modes_json"] else []

        return ApplicationProfile(
            app_id=row["app_id"],
            display_name=row["display_name"],
            app_type=app_type,
            install_scope=InstallScope(row["install_scope"]),
            install_path=row["install_path"],
            executable_path=row["executable_path"],
            ownership=ComponentOwnership(row["ownership"]),
            managed_by=row["package_source"],
            is_excluded_from_autonomous_updates=bool(row["is_excluded_from_autonomous_updates"]),
            metadata=metadata,
            bundle_id=row["bundle_id"],
            version=row["version"],
            build_version=row["build_version"],
            architecture=row["architecture"],
            category=app_category,
            publisher_name=row["publisher_name"],
            team_id=row["team_id"],
            signing_authority=SigningAuthority(row["signing_authority"]),
            signature_status=SignatureStatus(row["signature_status"]),
            package_source=PackageSource(row["package_source"]),
            sandbox_status=SandboxStatus(row["sandbox_status"]),
            declared_entitlements=declared_entitlements,
            framework_dependencies=framework_dependencies,
            network_capability=NetworkCapability(row["network_capability"]),
            background_modes=background_modes,
            privacy_risk_score=float(row["privacy_risk_score"]),
            observed_at=row["observed_at"],
            provenance_source=row["provenance_source"],
            scan_proves_safe=False,
        )

    @classmethod
    def export_json_schema(cls) -> Dict[str, Any]:
        """Export JSON Schema specification for ApplicationProfile."""
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "ApplicationProfileSchema",
            "description": "Authoritative structural schema and ownership taxonomy for software applications in SYSTEM MIND X",
            "type": "object",
            "required": [
                "app_id",
                "display_name",
                "ownership",
                "category",
                "install_scope",
                "install_path",
                "executable_path",
                "scan_proves_safe"
            ],
            "properties": {
                "app_id": {
                    "type": "string",
                    "description": "Canonical identifier or URN for the application"
                },
                "display_name": {
                    "type": "string",
                    "description": "Human-readable application name"
                },
                "bundle_id": {
                    "type": ["string", "null"],
                    "description": "Reverse-DNS bundle identifier (e.g., com.apple.Safari)"
                },
                "version": {
                    "type": "string",
                    "description": "Marketing or semantic version"
                },
                "build_version": {
                    "type": "string",
                    "description": "Internal build number or bundle version"
                },
                "architecture": {
                    "type": "string",
                    "enum": ["arm64", "x86_64", "universal", "unknown"]
                },
                "ownership": {
                    "type": "string",
                    "enum": [o.value for o in ComponentOwnership]
                },
                "category": {
                    "type": "string",
                    "enum": [c.value for c in AppProfileCategory]
                },
                "install_scope": {
                    "type": "string",
                    "enum": [s.value for s in InstallScope]
                },
                "install_path": {
                    "type": "string",
                    "description": "Filesystem path to the application bundle"
                },
                "executable_path": {
                    "type": "string",
                    "description": "Filesystem path to the primary binary executable"
                },
                "publisher_name": {
                    "type": "string"
                },
                "team_id": {
                    "type": "string"
                },
                "signing_authority": {
                    "type": "string",
                    "enum": [a.value for a in SigningAuthority]
                },
                "signature_status": {
                    "type": "string",
                    "enum": [s.value for s in SignatureStatus]
                },
                "package_source": {
                    "type": "string",
                    "enum": [p.value for p in PackageSource]
                },
                "sandbox_status": {
                    "type": "string",
                    "enum": [s.value for s in SandboxStatus]
                },
                "is_excluded_from_autonomous_updates": {
                    "type": "boolean",
                    "description": "Mandatory True for USER_MANAGED components"
                },
                "declared_entitlements": {
                    "type": "array",
                    "items": {"type": "string"}
                },
                "framework_dependencies": {
                    "type": "array",
                    "items": {"type": "string"}
                },
                "network_capability": {
                    "type": "string",
                    "enum": [n.value for n in NetworkCapability]
                },
                "background_modes": {
                    "type": "array",
                    "items": {"type": "string"}
                },
                "privacy_risk_score": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0
                },
                "scan_proves_safe": {
                    "type": "boolean",
                    "const": False,
                    "description": "Charter invariant SC-03: scan_proves_safe must always be False"
                }
            }
        }
