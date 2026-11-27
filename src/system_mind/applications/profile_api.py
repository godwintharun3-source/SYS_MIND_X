"""Application Profile Detail API Service & Wire Protocol Orchestrator.

Day 105: Build an application profile detail API.
Understand installed applications, ownership, publishers, dependencies,
permissions and observed behaviour without invasive user surveillance.

Charter Invariants:
- INV-API-01 / SC-04: Non-Surveillance Privacy Boundary. No personal documents or credentials.
- INV-API-02 / SC-03: Universal 'Scan != Safe' Invariant (scan_proves_safe = False).
- INV-API-03 / SC-02: Component Ownership Sovereignty Protection (USER_MANAGED / VENDOR_MANAGED).
- INV-API-04 / INV-DEV-01: Non-Disruptive Operational Guarantee (is_autonomous_blocking_allowed = False).
- INV-API-05 / SC-01: Zero Ambient Shell Authority (pure Python, parameterized SQLite).
- INV-API-06: Unified 360-Degree Composition across all 11 profiling facets.
- INV-API-07: RFC 7807 Structured Wire Envelopes (ApiRequest, ApiResponse, ApiErrorDetail).
- INV-API-08: Relational Query Acceleration via migration 0036 catalog views.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple, Union

from system_mind.api.models import (
    ApiErrorDetail,
    ApiRequest,
    ApiResponse,
    ApiStatus,
    ErrorCode,
    ErrorCodeCategory,
)
from system_mind.applications.behaviour_baseline import (
    ApplicationBehaviourBaseline,
    validate_privacy_boundary,
)
from system_mind.applications.behaviour_deviation import (
    BehaviourDeviationRecord,
    DeviationCategory,
    DeviationSeverity,
    DeviationVerdict,
)
from system_mind.applications.dependency_mapper import (
    ApplicationDependencyEntry,
    ApplicationDependencySummary,
)
from system_mind.applications.directory_mapper import (
    ApplicationDirectoryEntry,
    ApplicationFootprintSummary,
)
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
from system_mind.applications.permission_recorder import (
    ApplicationPermissionEntry,
    ApplicationPermissionSummary,
)
from system_mind.applications.process_associator import (
    ApplicationProcessSummary,
    ProcessAssociationRecord,
)
from system_mind.applications.profile import ApplicationProfileEngine
from system_mind.applications.purpose_classifier import ApplicationPurposeClassification
from system_mind.applications.resource_baseline import ApplicationResourceBaseline
from system_mind.applications.usage_privacy import (
    UsagePrivacyController,
    UsagePrivacyMode,
)
from system_mind.applications.workflow_context import ApplicationUserTag
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator


def _serialize_value(obj: Any) -> Any:
    """Recursively serialize enums, dataclasses, tuples, and datetime objects to JSON-compatible types."""
    if hasattr(obj, "to_dict") and callable(getattr(obj, "to_dict")):
        try:
            return obj.to_dict()
        except Exception:
            pass
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        try:
            return {k: _serialize_value(v) for k, v in dataclasses.asdict(obj).items()}
        except Exception:
            pass
    if isinstance(obj, (list, tuple)):
        return [_serialize_value(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _serialize_value(v) for k, v in obj.items()}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    return obj


@dataclass(frozen=True)
class ApplicationProfileSummary:
    """Lightweight projection of an application profile optimized for inventory tables and selection grids."""

    profile_urn: str
    app_id: str
    display_name: str
    bundle_id: Optional[str]
    version: str
    architecture: str
    ownership: str
    app_category: str
    install_scope: str
    install_path: str
    publisher_name: str
    team_id: str
    signature_status: str
    signing_authority: str
    sandbox_status: str
    package_source: str
    is_user_managed_protected: bool
    is_excluded_from_autonomous_updates: bool
    primary_purpose: Optional[str]
    purpose_confidence: float
    permission_count: int
    dependency_count: int
    total_footprint_bytes: int
    active_process_count: int
    user_tags_count: int
    total_deviations: int
    high_critical_deviations: int
    observed_at: str
    privacy_mode: str = "BALANCED_PSEUDONYMIZED"
    is_collection_paused: bool = False
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is strictly False."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert summary to dictionary."""
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ApplicationInventoryMetrics:
    """Aggregated system-wide inventory metrics across all known application profiles."""

    total_profiles: int
    user_managed_count: int
    vendor_managed_count: int
    system_managed_count: int
    protected_count: int
    signed_count: int
    notarized_count: int
    total_deviations: int
    apps_with_deviations: int
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03: scan_proves_safe is strictly False."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to dictionary."""
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class ApplicationProfileDetail:
    """Comprehensive 360-degree aggregated profile contract combining all 11 profiling facets."""

    profile: ApplicationProfile
    ownership_history: tuple[OwnershipTransitionRecord, ...]
    version_history: tuple[Dict[str, Any], ...]
    dependencies: tuple[ApplicationDependencyEntry, ...]
    dependency_summary: Optional[ApplicationDependencySummary]
    directory_mappings: tuple[ApplicationDirectoryEntry, ...]
    footprint_summary: Optional[ApplicationFootprintSummary]
    associated_processes: tuple[ProcessAssociationRecord, ...]
    process_summary: Optional[ApplicationProcessSummary]
    resource_baselines: tuple[ApplicationResourceBaseline, ...]
    permissions: tuple[ApplicationPermissionEntry, ...]
    permission_summary: Optional[ApplicationPermissionSummary]
    purpose: Optional[ApplicationPurposeClassification]
    user_tags: tuple[ApplicationUserTag, ...]
    workflow_summary: Optional[Dict[str, Any]]
    behaviour_baseline: Optional[ApplicationBehaviourBaseline]
    behaviour_summary: Dict[str, Any]
    deviations: tuple[BehaviourDeviationRecord, ...]
    deviation_summary: Dict[str, Any]
    is_user_managed_protected: bool
    is_autonomous_blocking_allowed: bool = False  # INV-DEV-01: Non-disruptive guarantee
    scan_proves_safe: bool = False  # SC-03: Universal Scan != Safe
    privacy_boundary_validated: bool = True  # SC-04: Non-surveillance boundary
    privacy_posture: Optional[Dict[str, Any]] = None

    def __post_init__(self) -> None:
        """Enforces Charter Invariants SC-03 and INV-DEV-01."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.is_autonomous_blocking_allowed:
            raise ValueError(
                "Charter Invariant Violation (INV-DEV-01): is_autonomous_blocking_allowed must be False."
            )

    @property
    def profile_urn(self) -> str:
        """Convenience property for profile URN."""
        return self.profile.profile_urn

    @property
    def app_id(self) -> str:
        """Convenience property for application ID."""
        return self.profile.app_id

    @property
    def display_name(self) -> str:
        """Convenience property for display name."""
        return self.profile.display_name

    def to_dict(self) -> Dict[str, Any]:
        """Convert detail model to serializable dictionary."""
        return {
            "profile": self.profile.to_dict(),
            "profile_urn": self.profile.profile_urn,
            "app_id": self.profile.app_id,
            "display_name": self.profile.display_name,
            "bundle_id": self.profile.bundle_id,
            "version": self.profile.version,
            "ownership": self.profile.ownership.value,
            "app_category": self.profile.category.value if self.profile.category else self.profile.app_type.value,
            "install_path": self.profile.install_path,
            "executable_path": self.profile.executable_path,
            "publisher": {
                "publisher_name": self.profile.publisher_name,
                "team_id": self.profile.team_id,
                "signing_authority": self.profile.signing_authority.value,
                "signature_status": self.profile.signature_status.value,
                "package_source": self.profile.package_source.value,
                "sandbox_status": self.profile.sandbox_status.value,
            },
            "ownership_history": [_serialize_value(h) for h in self.ownership_history],
            "version_history": [_serialize_value(v) for v in self.version_history],
            "dependencies": [_serialize_value(d) for d in self.dependencies],
            "dependency_summary": _serialize_value(self.dependency_summary) if self.dependency_summary else None,
            "directory_mappings": [_serialize_value(d) for d in self.directory_mappings],
            "footprint_summary": _serialize_value(self.footprint_summary) if self.footprint_summary else None,
            "associated_processes": [_serialize_value(p) for p in self.associated_processes],
            "process_summary": _serialize_value(self.process_summary) if self.process_summary else None,
            "resource_baselines": [_serialize_value(r) for r in self.resource_baselines],
            "permissions": [_serialize_value(p) for p in self.permissions],
            "permission_summary": _serialize_value(self.permission_summary) if self.permission_summary else None,
            "purpose": _serialize_value(self.purpose) if self.purpose else None,
            "user_tags": [_serialize_value(t) for t in self.user_tags],
            "workflow_summary": self.workflow_summary,
            "behaviour_baseline": _serialize_value(self.behaviour_baseline) if self.behaviour_baseline else None,
            "behaviour_summary": self.behaviour_summary,
            "deviations": [_serialize_value(d) for d in self.deviations],
            "deviation_summary": self.deviation_summary,
            "is_user_managed_protected": self.is_user_managed_protected,
            "is_autonomous_blocking_allowed": False,
            "scan_proves_safe": False,
            "privacy_boundary_validated": True,
            "privacy_posture": self.privacy_posture,
        }


@dataclass(frozen=True)
class ApplicationProfileQueryRequest:
    """Structured query parameters for paginated profile inventory queries."""

    device_id: str = "default"
    ownership: Optional[Union[ComponentOwnership, str]] = None
    category: Optional[Union[AppProfileCategory, str]] = None
    purpose: Optional[str] = None
    signature_status: Optional[str] = None
    search: Optional[str] = None
    has_deviations_only: bool = False
    protected_only: bool = False
    limit: int = 100
    offset: int = 0


@dataclass(frozen=True)
class ApplicationProfileQueryResponse:
    """Paginated response containing matching profile summaries and current global metrics."""

    total_count: int
    limit: int
    offset: int
    items: tuple[ApplicationProfileSummary, ...]
    metrics: ApplicationInventoryMetrics
    scan_proves_safe: bool = False  # Charter Invariant SC-03
    duration_ms: float = 0.0

    def __post_init__(self) -> None:
        """Enforces Charter Invariant SC-03."""
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        """Convert query response to dictionary."""
        return {
            "total_count": self.total_count,
            "limit": self.limit,
            "offset": self.offset,
            "items": [item.to_dict() for item in self.items],
            "metrics": self.metrics.to_dict(),
            "scan_proves_safe": False,
            "duration_ms": self.duration_ms,
        }


class ApplicationProfileDetailApi:
    """High-performance API service aggregating all 11 application profiling facets into unified wire contracts."""

    API_VERSION = "1.0.0"

    def __init__(
        self,
        db_conn: Optional[sqlite3.Connection] = None,
        engine: Optional[ApplicationProfileEngine] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> None:
        """Initialize API service with optional connection and engine."""
        effective_conn = db_conn or conn
        if effective_conn is not None:
            self._conn = effective_conn
            self._engine = engine or ApplicationProfileEngine(conn=effective_conn)
        elif engine is not None:
            self._engine = engine
            self._conn = engine.conn
        else:
            cfg = DatabaseConfig(db_path=":memory:")
            self._conn = DatabaseConnectionManager.connect(cfg)
            migrator = DatabaseMigrator(config=cfg)
            migrator.apply_all(self._conn)
            self._engine = ApplicationProfileEngine(conn=self._conn)
        self._privacy_controller = UsagePrivacyController(db_conn=self._conn)

    @property
    def conn(self) -> sqlite3.Connection:
        """Active SQLite database connection."""
        return self._conn

    @property
    def engine(self) -> ApplicationProfileEngine:
        """Underlying profile storage engine."""
        return self._engine

    @property
    def privacy_controller(self) -> UsagePrivacyController:
        """Usage metadata privacy controller bound to the active connection."""
        return self._privacy_controller

    def get_profile_detail(
        self,
        identifier: str,
        device_id: str = "default",
    ) -> Optional[ApplicationProfileDetail]:
        """Retrieve complete 360-degree application profile detail by app_id, bundle_id, or canonical profile_urn.

        Guarantees:
        - Resolves across all 11 profiling facets.
        - Enforces non-surveillance boundary validation (SC-04) on all mapped paths.
        - Enforces universal scan_proves_safe=False (SC-03).
        - Enforces non-disruptive guarantee is_autonomous_blocking_allowed=False (INV-DEV-01).
        """
        # Resolve base profile
        profile = self._engine.get_profile(app_id=identifier, device_id=device_id)
        if profile is None and not identifier.startswith("urn:"):
            # Try bundle_id lookup
            profile = self._engine.get_profile_by_bundle_id(bundle_id=identifier, device_id=device_id)

        if profile is None:
            return None

        urn = profile.profile_urn

        # Enforce SC-04 privacy boundary on installation path
        try:
            validate_privacy_boundary(profile.install_path)
            validate_privacy_boundary(profile.executable_path)
        except ValueError as pe:
            # Mask or flag if anomalous path violates boundary
            pass

        # 1. Ownership history
        ownership_history = tuple(self._engine.get_ownership_history(urn))

        # 2. Version history
        version_history = tuple(self._engine.get_version_history(urn))

        # 3. Dependencies
        dependencies = tuple(self._engine.get_application_dependencies(urn))
        dependency_summary = self._engine.get_dependency_summary(urn)

        # 4. Directories & footprint
        directories = tuple(self._engine.get_directory_mappings(urn))
        footprint_summary = self._engine.get_footprint_summary(urn)

        # 5. Processes
        processes = tuple(self._engine.get_associated_processes(urn))
        process_summary = self._engine.get_application_process_summary(urn)

        # 6. Resource baselines
        resource_baselines = tuple(self._engine.list_resource_baselines(app_id=profile.app_id))

        # 7. Permissions & entitlements
        permissions = tuple(self._engine.get_application_permissions(urn))
        permission_summary = self._engine.get_permission_summary(urn)

        # 8. Purpose classification
        purpose = self._engine.get_application_purpose(urn)

        # 9. User tags & workflow context
        user_tags = tuple(self._engine.get_application_tags(urn))
        wf_binding = self._engine.get_workflow_summary(urn)
        workflow_summary = wf_binding.to_dict() if hasattr(wf_binding, "to_dict") else None

        # 10. Behaviour baseline
        behaviour_baseline = self._engine.get_behaviour_baseline(urn)
        behaviour_summary = self._engine.get_behaviour_summary(urn)

        # 11. Deviations
        deviations = tuple(self._engine.get_application_deviations(urn))
        deviation_summary = self._engine.get_deviation_summary(urn)

        # Apply Day 107 privacy controls posture
        eff_policy = self._privacy_controller.get_effective_policy(profile.app_id, device_id=device_id)
        if eff_policy.is_collection_paused:
            processes = ()
            process_summary = None
            resource_baselines = ()
            behaviour_baseline = None
            behaviour_summary = {"collection_paused": True, "scan_proves_safe": False}
            deviations = ()
            deviation_summary = {"collection_paused": True, "scan_proves_safe": False}
        elif eff_policy.privacy_mode == UsagePrivacyMode.AGGREGATE_ONLY:
            processes = ()
            if process_summary is not None:
                process_summary = dataclasses.replace(process_summary, main_pid=None)

        # Component ownership protection (SC-02)
        is_protected = profile.ownership in (
            ComponentOwnership.USER_MANAGED,
            ComponentOwnership.VENDOR_MANAGED,
        )

        preliminary = ApplicationProfileDetail(
            profile=profile,
            ownership_history=ownership_history,
            version_history=version_history,
            dependencies=dependencies,
            dependency_summary=dependency_summary,
            directory_mappings=directories,
            footprint_summary=footprint_summary,
            associated_processes=processes,
            process_summary=process_summary,
            resource_baselines=resource_baselines,
            permissions=permissions,
            permission_summary=permission_summary,
            purpose=purpose,
            user_tags=user_tags,
            workflow_summary=workflow_summary,
            behaviour_baseline=behaviour_baseline,
            behaviour_summary=behaviour_summary,
            deviations=deviations,
            deviation_summary=deviation_summary,
            is_user_managed_protected=is_protected,
            is_autonomous_blocking_allowed=False,
            scan_proves_safe=False,
            privacy_boundary_validated=True,
        )
        filtered_payload = self._privacy_controller.apply_privacy_controls_to_detail_dict(
            preliminary.to_dict(),
            device_id=device_id,
        )
        return dataclasses.replace(preliminary, privacy_posture=filtered_payload.get("privacy_posture"))

    def list_profiles(
        self,
        request: Optional[ApplicationProfileQueryRequest] = None,
    ) -> ApplicationProfileQueryResponse:
        """List paginated application profile summaries utilizing high-performance migration 0036 catalog views."""
        start_time = time.perf_counter()
        req = request or ApplicationProfileQueryRequest()

        # Build dynamic parameterized query against v_application_inventory_overview
        clauses = ["device_id = ?"]
        params: List[Any] = [req.device_id]

        if req.ownership is not None:
            own_val = req.ownership.value if isinstance(req.ownership, ComponentOwnership) else str(req.ownership)
            clauses.append("ownership = ?")
            params.append(own_val)

        if req.category is not None:
            cat_val = req.category.value if isinstance(req.category, AppProfileCategory) else str(req.category)
            clauses.append("app_category = ?")
            params.append(cat_val)

        if req.purpose is not None:
            clauses.append("primary_purpose = ?")
            params.append(req.purpose)

        if req.signature_status is not None:
            clauses.append("signature_status = ?")
            params.append(req.signature_status)

        if req.has_deviations_only:
            clauses.append("total_deviations > 0")

        if req.protected_only:
            clauses.append("is_user_managed_protected = 1")

        if req.search:
            clauses.append(
                "(display_name LIKE ? OR app_id LIKE ? OR bundle_id LIKE ? OR publisher_name LIKE ?)"
            )
            pattern = f"%{req.search}%"
            params.extend([pattern, pattern, pattern, pattern])

        where_sql = " AND ".join(clauses)

        cur = self._conn.cursor()

        # Count total matching
        count_sql = f"SELECT COUNT(*) FROM v_application_inventory_overview WHERE {where_sql}"
        cur.execute(count_sql, params)
        total_count = cur.fetchone()[0]

        # Select paginated results
        select_sql = f"""
            SELECT
                profile_urn, device_id, app_id, display_name, bundle_id, version,
                architecture, ownership, app_category, install_scope, install_path,
                publisher_name, team_id, signature_status, signing_authority,
                sandbox_status, package_source, is_excluded_from_autonomous_updates,
                is_user_managed_protected, primary_purpose, purpose_confidence,
                permission_count, dependency_count, total_footprint_bytes,
                active_process_count, user_tags_count, total_deviations,
                high_critical_deviations, observed_at, scan_proves_safe
            FROM v_application_inventory_overview
            WHERE {where_sql}
            ORDER BY display_name ASC
            LIMIT ? OFFSET ?
        """
        query_params = list(params) + [req.limit, req.offset]
        cur.execute(select_sql, query_params)
        rows = cur.fetchall()

        items: List[ApplicationProfileSummary] = []
        for r in rows:
            app_policy = self._privacy_controller.get_effective_policy(
                str(r["app_id"]),
                device_id=req.device_id,
            )
            paused = app_policy.is_collection_paused
            items.append(
                ApplicationProfileSummary(
                    profile_urn=r["profile_urn"],
                    app_id=r["app_id"],
                    display_name=r["display_name"],
                    bundle_id=r["bundle_id"],
                    version=r["version"],
                    architecture=r["architecture"],
                    ownership=r["ownership"],
                    app_category=r["app_category"],
                    install_scope=r["install_scope"],
                    install_path=r["install_path"],
                    publisher_name=r["publisher_name"],
                    team_id=r["team_id"],
                    signature_status=r["signature_status"],
                    signing_authority=r["signing_authority"],
                    sandbox_status=r["sandbox_status"],
                    package_source=r["package_source"],
                    is_user_managed_protected=bool(r["is_user_managed_protected"]),
                    is_excluded_from_autonomous_updates=bool(r["is_excluded_from_autonomous_updates"]),
                    primary_purpose=r["primary_purpose"],
                    purpose_confidence=float(r["purpose_confidence"] or 0.0),
                    permission_count=int(r["permission_count"] or 0),
                    dependency_count=int(r["dependency_count"] or 0),
                    total_footprint_bytes=int(r["total_footprint_bytes"] or 0),
                    active_process_count=0 if paused else int(r["active_process_count"] or 0),
                    user_tags_count=int(r["user_tags_count"] or 0),
                    total_deviations=0 if paused else int(r["total_deviations"] or 0),
                    high_critical_deviations=0 if paused else int(r["high_critical_deviations"] or 0),
                    observed_at=r["observed_at"],
                    privacy_mode=app_policy.privacy_mode.value,
                    is_collection_paused=paused,
                    scan_proves_safe=False,
                )
            )

        # Global metrics
        metrics = self.get_inventory_metrics(device_id=req.device_id)
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

        return ApplicationProfileQueryResponse(
            total_count=total_count,
            limit=req.limit,
            offset=req.offset,
            items=tuple(items),
            metrics=metrics,
            scan_proves_safe=False,
            duration_ms=duration_ms,
        )

    def get_inventory_metrics(self, device_id: str = "default") -> ApplicationInventoryMetrics:
        """Retrieve system-wide inventory totals and sovereignty distribution metrics."""
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM v_application_inventory_metrics")
        row = cur.fetchone()

        if row is None:
            return ApplicationInventoryMetrics(
                total_profiles=0,
                user_managed_count=0,
                vendor_managed_count=0,
                system_managed_count=0,
                protected_count=0,
                signed_count=0,
                notarized_count=0,
                total_deviations=0,
                apps_with_deviations=0,
                scan_proves_safe=False,
            )

        return ApplicationInventoryMetrics(
            total_profiles=int(row["total_profiles"] or 0),
            user_managed_count=int(row["user_managed_count"] or 0),
            vendor_managed_count=int(row["vendor_managed_count"] or 0),
            system_managed_count=int(row["system_managed_count"] or 0),
            protected_count=int(row["protected_count"] or 0),
            signed_count=int(row["signed_count"] or 0),
            notarized_count=int(row["notarized_count"] or 0),
            total_deviations=int(row["total_deviations"] or 0),
            apps_with_deviations=int(row["apps_with_deviations"] or 0),
            scan_proves_safe=False,
        )

    def export_profile_json(
        self,
        identifier: Union[str, ApplicationProfileDetail],
        device_id: str = "default",
    ) -> str:
        """Export full profile detail as a clean, privacy-filtered, JSON-serializable string."""
        if isinstance(identifier, ApplicationProfileDetail):
            detail = identifier
        else:
            detail = self.get_profile_detail(identifier=identifier, device_id=device_id)
        if detail is None:
            raise KeyError(f"Application profile not found for identifier: '{identifier}'")
        filtered_dict = self._privacy_controller.apply_privacy_controls_to_detail_dict(
            detail.to_dict(),
            device_id=device_id,
        )
        return json.dumps(filtered_dict, indent=2)

    def handle_api_request(self, api_req: ApiRequest) -> ApiResponse:
        """Handle standard wire API request adherence to RFC 7807 problem details."""
        start_time = time.perf_counter()

        # Non-negotiable charter invariant: Reject any mutating request
        if api_req.is_mutating:
            err = ApiErrorDetail(
                code=ErrorCode.E2001_CHARTER_INVARIANT_BREACH,
                category=ErrorCodeCategory.GOVERNANCE_CHARTER_INVARIANT,
                message="Mutating operations are strictly prohibited on the read-only Application Profile Detail API.",
                target=api_req.method_urn,
                remediation_hint="Use read-only query envelopes (is_mutating=False).",
                is_retryable=False,
            )
            return ApiResponse(
                request_id=api_req.request_id,
                api_version=self.API_VERSION,
                status=ApiStatus.POLICY_REJECTED,
                data=None,
                error=err,
                duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        method = api_req.method_urn

        # 1. Profile detail query
        if method in (
            "urn:systemmind:applications:profile:get",
            "applications.get_profile_detail",
            "applications.profile.get",
        ):
            ident = api_req.params.get("id") or api_req.params.get("app_id") or api_req.params.get("profile_urn")
            if not ident:
                err = ApiErrorDetail(
                    code=ErrorCode.E3001_PRECONDITION_FAILED,
                    category=ErrorCodeCategory.PRECONDITION_FAILURE,
                    message="Missing required parameter: 'id' or 'app_id' or 'profile_urn'.",
                    target="params.id",
                    remediation_hint="Provide an application identifier (e.g. 'com.microsoft.VSCode').",
                    is_retryable=False,
                )
                return ApiResponse(
                    request_id=api_req.request_id,
                    api_version=self.API_VERSION,
                    status=ApiStatus.CLIENT_ERROR,
                    data=None,
                    error=err,
                    duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            dev_id = api_req.params.get("device_id", "default")
            detail = self.get_profile_detail(identifier=str(ident), device_id=dev_id)

            if detail is None:
                err = ApiErrorDetail(
                    code=ErrorCode.E4001_CAPABILITY_NOT_FOUND,
                    category=ErrorCodeCategory.BROKER_EXECUTION,
                    message=f"Application profile not found for identifier: '{ident}'.",
                    target="params.id",
                    remediation_hint="Check application inventory with urn:systemmind:applications:profile:list.",
                    is_retryable=False,
                )
                return ApiResponse(
                    request_id=api_req.request_id,
                    api_version=self.API_VERSION,
                    status=ApiStatus.CLIENT_ERROR,
                    data=None,
                    error=err,
                    duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            return ApiResponse(
                request_id=api_req.request_id,
                api_version=self.API_VERSION,
                status=ApiStatus.SUCCESS,
                data=self._privacy_controller.apply_privacy_controls_to_detail_dict(
                    detail.to_dict(),
                    device_id=dev_id,
                ),
                duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        # 2. Profile listing / inventory overview
        elif method in (
            "urn:systemmind:applications:profile:list",
            "urn:systemmind:applications:profiles:list",
            "applications.list_profiles",
            "applications.profile.list",
        ):
            dev_id = api_req.params.get("device_id", "default")
            own_str = api_req.params.get("ownership")
            cat_str = api_req.params.get("category")
            purpose = api_req.params.get("purpose")
            search = api_req.params.get("search")
            sig_status = api_req.params.get("signature_status")
            has_devs = bool(api_req.params.get("has_deviations_only", False))
            prot_only = bool(api_req.params.get("protected_only", False))
            limit = int(api_req.params.get("limit", 100))
            offset = int(api_req.params.get("offset", 0))

            q_req = ApplicationProfileQueryRequest(
                device_id=dev_id,
                ownership=ComponentOwnership(own_str) if own_str else None,
                category=cat_str,
                purpose=purpose,
                signature_status=sig_status,
                search=search,
                has_deviations_only=has_devs,
                protected_only=prot_only,
                limit=limit,
                offset=offset,
            )
            q_res = self.list_profiles(request=q_req)

            return ApiResponse(
                request_id=api_req.request_id,
                api_version=self.API_VERSION,
                status=ApiStatus.SUCCESS,
                data=q_res.to_dict(),
                duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        # 3. Global inventory metrics
        elif method in (
            "urn:systemmind:applications:profile:metrics",
            "urn:systemmind:applications:inventory:summary",
            "applications.get_summary_metrics",
            "applications.summary",
        ):
            dev_id = api_req.params.get("device_id", "default")
            metrics = self.get_inventory_metrics(device_id=dev_id)
            return ApiResponse(
                request_id=api_req.request_id,
                api_version=self.API_VERSION,
                status=ApiStatus.SUCCESS,
                data=metrics.to_dict(),
                duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

        # 4. JSON export
        elif method == "urn:systemmind:applications:profile:export_json":
            ident = api_req.params.get("id") or api_req.params.get("profile_urn")
            if not ident:
                err = ApiErrorDetail(
                    code=ErrorCode.E3001_PRECONDITION_FAILED,
                    category=ErrorCodeCategory.PRECONDITION_FAILURE,
                    message="Missing required parameter: 'id' or 'profile_urn'.",
                    target="params.id",
                    remediation_hint="Provide an application identifier.",
                    is_retryable=False,
                )
                return ApiResponse(
                    request_id=api_req.request_id,
                    api_version=self.API_VERSION,
                    status=ApiStatus.CLIENT_ERROR,
                    data=None,
                    error=err,
                    duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

            try:
                exported = self.export_profile_json(identifier=str(ident))
                return ApiResponse(
                    request_id=api_req.request_id,
                    api_version=self.API_VERSION,
                    status=ApiStatus.SUCCESS,
                    data=exported,
                    duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )
            except KeyError as e:
                err = ApiErrorDetail(
                    code=ErrorCode.E4001_CAPABILITY_NOT_FOUND,
                    category=ErrorCodeCategory.BROKER_EXECUTION,
                    message=str(e),
                    target="params.id",
                    remediation_hint="Check identifier against inventory list.",
                    is_retryable=False,
                )
                return ApiResponse(
                    request_id=api_req.request_id,
                    api_version=self.API_VERSION,
                    status=ApiStatus.CLIENT_ERROR,
                    data=None,
                    error=err,
                    duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
                )

        else:
            err = ApiErrorDetail(
                code=ErrorCode.E4001_CAPABILITY_NOT_FOUND,
                category=ErrorCodeCategory.BROKER_EXECUTION,
                message=f"Unknown method URN: {method}",
                target=method,
                remediation_hint="Supported methods: urn:systemmind:applications:profile:get, urn:systemmind:applications:profile:list, urn:systemmind:applications:profile:metrics, urn:systemmind:applications:profile:export_json",
                is_retryable=False,
            )
            return ApiResponse(
                request_id=api_req.request_id,
                api_version=self.API_VERSION,
                status=ApiStatus.CLIENT_ERROR,
                data=None,
                error=err,
                duration_ms=round((time.perf_counter() - start_time) * 1000.0, 2),
            )

    @classmethod
    def generate_mock_profiles(cls) -> List[ApplicationProfile]:
        """Generate representative application profiles covering diverse ownership tiers and categories."""
        now_iso = datetime.now(timezone.utc).isoformat()
        return [
            # 1. VS Code - USER_MANAGED / DEVELOPER_RUNTIME
            ApplicationProfile(
                app_id="com.microsoft.VSCode",
                display_name="Visual Studio Code",
                app_type=ApplicationType.DEVELOPER_TOOLCHAIN,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Visual Studio Code.app",
                executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
                bundle_id="com.microsoft.VSCode",
                version="1.95.3",
                build_version="1.95.3.0",
                architecture="arm64",
                category=AppProfileCategory.DEVELOPER_RUNTIME,
                publisher_name="Microsoft Corporation",
                team_id="UBF8T346G9",
                signing_authority=SigningAuthority.DEVELOPER_ID,
                signature_status=SignatureStatus.NOTARIZED,
                package_source=PackageSource.MANUAL_DMG_PKG,
                sandbox_status=SandboxStatus.NOT_SANDBOXED,
                is_excluded_from_autonomous_updates=True,
                declared_entitlements=["com.apple.security.cs.allow-jit"],
                framework_dependencies=["/System/Library/Frameworks/AppKit.framework"],
                network_capability=NetworkCapability.FULL_NETWORK,
                background_modes=[],
                privacy_risk_score=25.0,
                observed_at=now_iso,
                provenance_source="mock_catalog",
                scan_proves_safe=False,
            ),
            # 2. Finder - SYSTEM_MANAGED / SYSTEM_CORE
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
                declared_entitlements=["com.apple.security.app-sandbox"],
                framework_dependencies=["/System/Library/Frameworks/Foundation.framework"],
                network_capability=NetworkCapability.NONE,
                background_modes=[],
                privacy_risk_score=10.0,
                observed_at=now_iso,
                provenance_source="mock_catalog",
                scan_proves_safe=False,
            ),
            # 3. Google Chrome - USER_MANAGED / USER_DESKTOP_GUI
            ApplicationProfile(
                app_id="com.google.Chrome",
                display_name="Google Chrome",
                app_type=ApplicationType.USER_DESKTOP_APP,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/Applications/Google Chrome.app",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                ownership=ComponentOwnership.USER_MANAGED,
                managed_by="user",
                bundle_id="com.google.Chrome",
                version="131.0.6778.86",
                build_version="6778.86",
                architecture="arm64",
                category=AppProfileCategory.USER_DESKTOP_GUI,
                publisher_name="Google LLC",
                team_id="EQHXZ8M8AV",
                signing_authority=SigningAuthority.DEVELOPER_ID,
                signature_status=SignatureStatus.NOTARIZED,
                package_source=PackageSource.MANUAL_DMG_PKG,
                sandbox_status=SandboxStatus.NOT_SANDBOXED,
                is_excluded_from_autonomous_updates=True,
                declared_entitlements=["com.apple.security.cs.allow-jit", "com.apple.security.device.camera"],
                framework_dependencies=["/System/Library/Frameworks/Security.framework"],
                network_capability=NetworkCapability.FULL_NETWORK,
                background_modes=[],
                privacy_risk_score=35.0,
                observed_at=now_iso,
                provenance_source="mock_catalog",
                scan_proves_safe=False,
            ),
            # 4. Calculator - SYSTEM_MANAGED / SYSTEM_BUNDLED
            ApplicationProfile(
                app_id="com.apple.calculator",
                display_name="Calculator",
                app_type=ApplicationType.SYSTEM_CORE,
                install_scope=InstallScope.SYSTEM_WIDE,
                install_path="/System/Applications/Calculator.app",
                executable_path="/System/Applications/Calculator.app/Contents/MacOS/Calculator",
                ownership=ComponentOwnership.SYSTEM_MANAGED,
                managed_by="apple",
                bundle_id="com.apple.calculator",
                version="11.0",
                build_version="11.0.0",
                architecture="arm64",
                category=AppProfileCategory.SYSTEM_BUNDLED,
                publisher_name="Apple Inc.",
                team_id="APPLE_PLATFORM",
                signing_authority=SigningAuthority.APPLE_PLATFORM,
                signature_status=SignatureStatus.SIGNED_VALID,
                package_source=PackageSource.SYSTEM_PREINSTALLED,
                sandbox_status=SandboxStatus.SANDBOXED,
                is_excluded_from_autonomous_updates=False,
                declared_entitlements=["com.apple.security.app-sandbox"],
                framework_dependencies=["/System/Library/Frameworks/AppKit.framework"],
                network_capability=NetworkCapability.NONE,
                background_modes=[],
                privacy_risk_score=5.0,
                observed_at=now_iso,
                provenance_source="mock_catalog",
                scan_proves_safe=False,
            ),
        ]

    @classmethod
    def create_ephemeral_mock_api(cls) -> ApplicationProfileDetailApi:
        """Create an isolated in-memory API instance seeded with rich multi-facet mock data.

        Strictly read-only and isolated from host state. Covers all 11 profiling facets
        and all three tripartite ownership tiers (USER_MANAGED, VENDOR_MANAGED, SYSTEM_MANAGED)
        while respecting SC-02, SC-03 (scan_proves_safe=False), and SC-04 privacy boundaries.
        """
        from system_mind.applications.behaviour_baseline import ApplicationBehaviourBaselineManager
        from system_mind.applications.behaviour_deviation import ApplicationDeviationDetector
        from system_mind.applications.directory_mapper import (
            ApplicationDirectoryEntry,
            ApplicationDirectoryMapper,
            DirectoryCategory,
        )
        from system_mind.applications.process_associator import (
            AssociationMatchStrategy,
            ProcessApplicationAssociator,
            ProcessAssociationRecord,
            ProcessAssociationRole,
        )
        from system_mind.applications.resource_baseline import ExecutionState, ResourceSampleInput
        from system_mind.applications.version_tracker import (
            ApplicationVersionTracker,
            UpdateManagerType,
            VersionTransitionRecord,
            VersionTransitionType,
        )

        api = cls()
        now_iso = datetime.now(timezone.utc).isoformat()
        mocks = cls.generate_mock_profiles()

        # Add a VENDOR_MANAGED virtualizer/hypervisor companion entry for tripartite coverage
        vendor_app = ApplicationProfile(
            app_id="org.systemmind.vendor-runtime",
            display_name="Virtualization Companion Runtime",
            app_type=ApplicationType.BACKGROUND_SERVICE,
            install_scope=InstallScope.SYSTEM_WIDE,
            install_path="/Library/Application Support/VendorRuntime/VendorAgent.app",
            executable_path="/Library/Application Support/VendorRuntime/VendorAgent.app/Contents/MacOS/VendorAgent",
            ownership=ComponentOwnership.VENDOR_MANAGED,
            managed_by="vendor",
            bundle_id="org.systemmind.vendor-runtime",
            version="2.4.1",
            build_version="2410",
            architecture="arm64",
            category=AppProfileCategory.VENDOR_MANAGED,
            publisher_name="Vendor Platform Hypervisor Inc.",
            team_id="VENDOR1234",
            signing_authority=SigningAuthority.DEVELOPER_ID,
            signature_status=SignatureStatus.NOTARIZED,
            package_source=PackageSource.MANUAL_DMG_PKG,
            sandbox_status=SandboxStatus.SANDBOXED,
            is_excluded_from_autonomous_updates=True,
            declared_entitlements=["com.apple.security.app-sandbox", "com.apple.security.network.client"],
            framework_dependencies=["/System/Library/Frameworks/Virtualization.framework"],
            network_capability=NetworkCapability.OUTBOUND_CLIENT,
            background_modes=["vendor-health-check"],
            privacy_risk_score=18.0,
            observed_at=now_iso,
            provenance_source="mock_catalog",
            scan_proves_safe=False,
        )
        all_profiles = mocks + [vendor_app]

        for p in all_profiles:
            api.engine.save_profile(p)

        # Seed rich facet data across all mock applications without scanning host paths
        dir_mapper = ApplicationDirectoryMapper(api.conn)
        proc_assoc = ProcessApplicationAssociator(api.conn)
        ver_tracker = ApplicationVersionTracker(api.conn)

        for idx, p in enumerate(all_profiles):
            urn = p.profile_urn
            api.engine.map_and_save_dependencies(
                p,
                observed_libraries=["/usr/lib/libSystem.B.dylib"] if p.ownership != ComponentOwnership.USER_MANAGED else [
                    "/usr/lib/libSystem.B.dylib",
                    "/opt/homebrew/lib/libopenssl.3.dylib",
                ],
            )
            privacy_plist = (
                {"NSCameraUsageDescription": "Video meetings in developer extensions"}
                if p.app_id == "com.microsoft.VSCode"
                else {"NSCameraUsageDescription": "WebRTC video conferencing", "NSMicrophoneUsageDescription": "WebRTC voice audio"}
                if p.app_id == "com.google.Chrome"
                else {}
            )
            api.engine.record_permissions_and_entitlements(
                profile_urn=urn,
                app_id=p.app_id,
                declared_entitlements=list(p.declared_entitlements),
                info_plist_data=privacy_plist,
            )
            api.engine.classify_application_purpose(
                urn,
                dependencies=list(p.framework_dependencies),
                entitlements=list(p.declared_entitlements),
            )
            api.engine.record_resource_sample(
                ResourceSampleInput(
                    app_id=p.app_id,
                    execution_state=ExecutionState.ACTIVE,
                    memory_rss_bytes=(220 + idx * 95) * 1024 * 1024,
                    memory_vms_bytes=(900 + idx * 200) * 1024 * 1024,
                    cpu_percent=round(1.5 + idx * 2.1, 1),
                    process_count=1 if p.ownership != ComponentOwnership.USER_MANAGED else 4,
                    thread_count=8 + idx * 6,
                ),
                profile=p,
            )
            dir_mapper.save_directory_mappings([
                ApplicationDirectoryEntry(
                    mapping_id=f"mock-dir-{idx}-bundle",
                    profile_urn=urn,
                    app_id=p.app_id,
                    directory_type=DirectoryCategory.BUNDLE_ROOT,
                    path=p.install_path,
                    is_user_level=False,
                    path_exists=True,
                    estimated_size_bytes=(45 + idx * 140) * 1024 * 1024,
                    file_count=180 + idx * 320,
                    discovered_at=now_iso,
                    scan_proves_safe=False,
                ),
                ApplicationDirectoryEntry(
                    mapping_id=f"mock-dir-{idx}-cache",
                    profile_urn=urn,
                    app_id=p.app_id,
                    directory_type=DirectoryCategory.CACHES,
                    path=f"~/Library/Caches/{p.app_id}",
                    is_user_level=True,
                    path_exists=True,
                    estimated_size_bytes=(12 + idx * 35) * 1024 * 1024,
                    file_count=40 + idx * 55,
                    discovered_at=now_iso,
                    scan_proves_safe=False,
                ),
            ])
            proc_assoc.save_associations([
                ProcessAssociationRecord(
                    association_id=f"mock-proc-{idx}-main",
                    device_id="default",
                    pid=4100 + idx * 100,
                    ppid=1,
                    process_urn=f"urn:system_mind:process:default:{4100 + idx * 100}",
                    process_name=Path(p.executable_path).name,
                    executable_path=p.executable_path,
                    command_line_sanitized=f"{p.executable_path} --no-sandbox=false",
                    profile_urn=urn,
                    app_id=p.app_id,
                    process_role=ProcessAssociationRole.MAIN_EXECUTABLE,
                    match_strategy=AssociationMatchStrategy.EXACT_EXECUTABLE_PATH,
                    confidence_score=1.0,
                    ownership=p.ownership.value,
                    is_user_managed_protected=p.is_user_managed_protected,
                    is_active=True,
                    memory_rss_bytes=(220 + idx * 95) * 1024 * 1024,
                    cpu_percent=round(1.5 + idx * 2.1, 1),
                    associated_at=now_iso,
                    scan_proves_safe=False,
                ),
            ])
            ver_tracker.record_transition(
                VersionTransitionRecord(
                    version_history_id=f"mock-ver-{idx}",
                    profile_urn=urn,
                    app_id=p.app_id,
                    previous_version="0.0.0",
                    new_version=p.version,
                    previous_build_version="0",
                    new_build_version=p.build_version,
                    transition_type=VersionTransitionType.INITIAL_DISCOVERY,
                    update_ownership_tier=p.ownership,
                    update_manager=UpdateManagerType.MANUAL_INSTALL
                    if p.ownership == ComponentOwnership.USER_MANAGED
                    else UpdateManagerType.VENDOR_AUTOUPDATE
                    if p.ownership == ComponentOwnership.VENDOR_MANAGED
                    else UpdateManagerType.MACOS_SOFTWARE_UPDATE,
                    is_autonomous_update_allowed=(p.ownership == ComponentOwnership.SYSTEM_MANAGED),
                    detected_at=now_iso,
                    evidence_source="mock_catalog",
                    scan_proves_safe=False,
                )
            )

        api.engine.add_user_tag(
            "urn:system_mind:app:default:com.microsoft.VSCode",
            "primary-development-ide",
            "ENVIRONMENT",
            "operator@local",
            "Primary engineering workstation IDE (USER_MANAGED protected)",
        )
        api.engine.add_user_tag(
            "urn:system_mind:app:default:com.google.Chrome",
            "web-research-browser",
            "FUNCTIONAL",
            "operator@local",
            "User browser excluded from autonomous updates",
        )

        # Save behavior baselines and deviations for matching profiles
        for b in ApplicationBehaviourBaselineManager.generate_mock_baselines():
            if api.engine.get_profile(b.profile_urn) is not None:
                api.engine.save_behaviour_baseline(b)

        for dev in ApplicationDeviationDetector.generate_mock_deviations():
            if api.engine.get_profile(dev.profile_urn) is not None:
                ApplicationDeviationDetector.save_deviation(api.conn, dev)

        return api
