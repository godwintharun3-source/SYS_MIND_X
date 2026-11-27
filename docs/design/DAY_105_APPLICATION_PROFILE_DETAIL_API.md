# Architecture Design: Application Profile Detail API (Day 105)

## 1. Context & Purpose
Over Days 091 through 104, SYSTEM MIND X established eleven specialized facets of macOS application profiling and behavioral observation:
1. Application profile catalog schema and ownership classification (`0025_application_profiles_and_ownership.sql`).
2. Version history tracking and downgrade anomaly detection (`0026_application_version_history.sql`).
3. Application directory, cache, and state storage footprint mapping (`0027_application_directory_mappings.sql`).
4. Running process association and helper tool tracking (`0028_process_application_profile_associations.sql`).
5. Direct and dynamic shared library dependency mapping (`0029_application_dependency_mappings.sql`).
6. Discrete execution state resource baselines (`0030_application_resource_baselines.sql`).
7. Application permissions, entitlements, and TCC capability recording (`0031_application_permissions_and_entitlements.sql`).
8. Multi-signal purpose classification with evidence labels (`0032_application_purpose_classifications.sql`).
9. User-approved application tags and workflow context (`0033_application_tags_and_workflow_contexts.sql`).
10. Multi-facet empirical behavior baseline records (`0034_application_behaviour_baselines.sql`).
11. Non-disruptive behavioral deviation detection (`0035_application_behaviour_deviations.sql`).

Day 105 establishes the unified **Application Profile Detail API** (`ApplicationProfileDetailApi`). Its central objective is:
> **Build an application profile detail API.**
> Understand installed applications, ownership, publishers, dependencies, permissions, and observed behaviour without invasive user surveillance.

This API serves as the programmatic gateway for operator consoles, automated governance checks, and the Day 106 Application Inventory & Profile UI. It bridges lower-level SQLite relational schemas and higher-level presentation layers while strictly upholding non-negotiable safety and privacy invariants.

---

## 2. Invariants & Safety Constraints

- **`INV-API-01` (Non-Surveillance Privacy Boundary - `SC-04`):** The API exposes strictly structural, cryptographic, relational, and aggregated behavioral metadata. It is strictly prohibited from returning or indexing user document contents (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`, `.docx`, `.pdf`, `.pages`), keystrokes, screen captures, or packet payloads. All resolved paths are validated against `validate_privacy_boundary`.
- **`INV-API-02` (Universal 'Scan != Safe' Invariant - `SC-03`):** Every API response envelope, domain model, summary, and SQL view mandates `scan_proves_safe = False` / `CHECK (scan_proves_safe = 0)`. The absence of deviations or verified code signing records empirical observations, never inherent trustworthiness or immunity from exploitation.
- **`INV-API-03` (Component Ownership Sovereignty Protection - `SC-02`):** Applications in `USER_MANAGED` and `VENDOR_MANAGED` tiers inherit `is_user_managed_protected = True` and `is_excluded_from_autonomous_updates = True`. The API prominently surfaces these sovereignty properties to prevent autonomous agents from modifying, updating, or terminating user software.
- **`INV-API-04` (Non-Disruptive Operational Guarantee - `INV-DEV-01`):** The API is strictly read-only (`is_mutating = False`). Any mutating request submitted to inventory or profile detail endpoints is rejected with RFC 7807 error `E2001_CHARTER_INVARIANT_BREACH`. Autonomous process termination, suspension, and network throttling are barred (`is_autonomous_blocking_allowed = False`).
- **`INV-API-05` (Zero Ambient Shell Authority - `SC-01`):** All aggregation, filtering, serialization, and database queries execute in pure Python using parameterized SQL without spawning ambient shell processes (`lsof`, `kill`, `launchctl`, `sh`).
- **`INV-API-06` (Unified 360-Degree Composition):** Aggregates all eleven application profile facets into a cohesive, typed, immutable contract (`ApplicationProfileDetail`) resolvable by either canonical `profile_urn` or `app_id`.
- **`INV-API-07` (RFC 7807 Wire Envelopes & Error Taxonomy):** Wire requests adhere to `ApiRequest` and return `ApiResponse` envelopes with machine-readable error codes (`E5001_RESOURCE_NOT_FOUND`, `E3001_MISSING_REQUIRED_FIELD`, `E2001_CHARTER_INVARIANT_BREACH`) and actionable remediation hints.
- **`INV-API-08` (Relational Query Acceleration):** Migration 0036 defines consolidated relational catalog views (`v_application_inventory_overview`, `v_application_inventory_metrics`) enabling sub-millisecond paginated queries and multi-dimensional filtering across ownership, category, and purpose.

---

## 3. Data Taxonomy & Domain Models

### 3.1 Aggregated Profile Detail (`ApplicationProfileDetail`)
The primary composite model representing the complete 360-degree state of an application:
- **Identity & Metadata:** `profile_urn`, `app_id`, `display_name`, `bundle_id`, `install_path`, `executable_path`, `version`, `build_version`, `architecture`, `install_scope`, `observed_at`, `provenance_source`.
- **Ownership & Sovereignty:** `ownership` (`ComponentOwnership`), `app_category` (`AppProfileCategory`), `is_user_managed_protected` (`bool`), `is_excluded_from_autonomous_updates` (`bool`), `ownership_history` (`List[OwnershipTransitionRecord]`).
- **Publisher & Code Signing:** `publisher_name`, `team_id`, `signing_authority` (`SigningAuthority`), `signature_status` (`SignatureStatus`), `sandbox_status` (`SandboxStatus`), `package_source` (`PackageSource`).
- **Dependencies & Libraries:** `dependency_summary` (`Optional[ApplicationDependencySummary]`), `dependencies` (`List[ApplicationDependencyEntry]`).
- **Storage Footprint & Locations:** `footprint_summary` (`Optional[ApplicationFootprintSummary]`), `directory_mappings` (`List[ApplicationDirectoryEntry]`).
- **Processes & Runtime Lifecycle:** `process_summary` (`Optional[ApplicationProcessSummary]`), `associated_processes` (`List[ProcessAssociationRecord]`).
- **Resource Use Baselines:** `resource_baseline` (`Optional[ApplicationResourceBaseline]`), `resource_baselines` (`List[ApplicationResourceBaseline]`).
- **Permissions & Entitlements:** `permission_summary` (`Optional[ApplicationPermissionSummary]`), `permissions` (`List[ApplicationPermissionEntry]`).
- **Purpose Classification:** `purpose_classification` (`Optional[ApplicationPurposeClassification]`).
- **User Tags & Workflow Context:** `user_tags` (`List[ApplicationUserTag]`), `workflow_summary` (`Optional[ApplicationWorkflowBinding]`).
- **Observed Behaviour Baselines:** `behaviour_baseline` (`Optional[ApplicationBehaviourBaseline]`), `behaviour_summary` (`Dict[str, Any]`).
- **Behaviour Deviations:** `deviations` (`List[BehaviourDeviationRecord]`), `deviation_summary` (`Dict[str, Any]`).
- **Charter Guarantees:** `scan_proves_safe = False`, `is_autonomous_blocking_allowed = False`, `privacy_boundary_validated = True`.

### 3.2 Lightweight Inventory Summary (`ApplicationProfileSummary`)
High-performance projection for inventory grids and selection lists:
- `profile_urn`: str
- `app_id`: str
- `display_name`: str
- `bundle_id`: Optional[str]
- `version`: str
- `ownership`: str
- `app_category`: str
- `signature_status`: str
- `publisher_name`: str
- `primary_purpose`: Optional[str]
- `user_tags`: List[str]
- `permission_count`: int
- `dependency_count`: int
- `total_footprint_bytes`: int
- `active_process_count`: int
- `deviation_count`: int
- `is_user_managed_protected`: bool
- `is_excluded_from_autonomous_updates`: bool
- `scan_proves_safe`: bool = False

### 3.3 Inventory Overview Metrics (`ApplicationInventoryMetrics`)
Global system metrics across the application ecosystem:
- `total_profiles`: int
- `user_managed_count`: int
- `vendor_managed_count`: int
- `system_managed_count`: int
- `protected_count`: int
- `signed_count`: int
- `notarized_count`: int
- `total_deviations`: int
- `apps_with_deviations`: int
- `scan_proves_safe`: bool = False

---

## 4. Relational Schema Architecture (Migration 0036)

```sql
-- Migration: 0036_application_profile_detail_catalog
-- Description: Consolidated relational views for application inventory indexing and global metrics

CREATE VIEW IF NOT EXISTS v_application_inventory_overview AS
SELECT
    p.profile_urn,
    p.device_id,
    p.app_id,
    p.display_name,
    p.bundle_id,
    p.version,
    p.architecture,
    p.ownership,
    p.app_category,
    p.install_scope,
    p.install_path,
    p.publisher_name,
    p.team_id,
    p.signature_status,
    p.signing_authority,
    p.is_excluded_from_autonomous_updates,
    CASE WHEN p.ownership IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE 0 END AS is_user_managed_protected,
    purp.primary_purpose,
    purp.confidence_score AS purpose_confidence,
    COALESCE(perm.total_permissions_count, 0) AS permission_count,
    COALESCE(dep.total_dependencies, 0) AS dependency_count,
    COALESCE(foot.total_footprint_bytes, 0) AS total_footprint_bytes,
    (SELECT COUNT(DISTINCT a.pid) FROM process_application_associations a WHERE a.profile_urn = p.profile_urn AND a.is_active = 1) AS active_process_count,
    (SELECT COUNT(*) FROM application_user_tags t WHERE t.profile_urn = p.profile_urn) AS user_tags_count,
    COALESCE(dev.total_deviations, 0) AS total_deviations,
    COALESCE(dev.critical_deviations, 0) AS critical_deviations,
    COALESCE(dev.high_deviations, 0) AS high_deviations,
    0 AS scan_proves_safe,
    p.observed_at
FROM application_profiles p
LEFT JOIN v_application_purpose_summary purp ON p.profile_urn = purp.profile_urn
LEFT JOIN v_application_permission_summary perm ON p.profile_urn = perm.profile_urn
LEFT JOIN v_application_dependency_summary dep ON p.profile_urn = dep.profile_urn
LEFT JOIN v_application_footprint_summary foot ON p.profile_urn = foot.profile_urn
LEFT JOIN v_application_deviation_summary dev ON p.profile_urn = dev.profile_urn;

CREATE VIEW IF NOT EXISTS v_application_inventory_metrics AS
SELECT
    COUNT(p.profile_urn) AS total_profiles,
    SUM(CASE WHEN p.ownership = 'USER_MANAGED' THEN 1 ELSE 0 END) AS user_managed_count,
    SUM(CASE WHEN p.ownership = 'VENDOR_MANAGED' THEN 1 ELSE 0 END) AS vendor_managed_count,
    SUM(CASE WHEN p.ownership = 'SYSTEM_MANAGED' THEN 1 ELSE 0 END) AS system_managed_count,
    SUM(CASE WHEN p.ownership IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE 0 END) AS protected_count,
    SUM(CASE WHEN p.signature_status IN ('SIGNED', 'NOTARIZED') THEN 1 ELSE 0 END) AS signed_count,
    SUM(CASE WHEN p.signature_status = 'NOTARIZED' THEN 1 ELSE 0 END) AS notarized_count,
    (SELECT COUNT(*) FROM application_behaviour_deviations) AS total_deviations,
    (SELECT COUNT(DISTINCT profile_urn) FROM application_behaviour_deviations) AS apps_with_deviations,
    0 AS scan_proves_safe
FROM application_profiles p;
```

---

## 5. HTTP Presentation Server Wire Routes

| HTTP Verb | Path | Description | Query Parameters |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/applications/profiles` | List paginated application profile summaries | `ownership`, `category`, `purpose`, `search`, `limit`, `offset` |
| `GET` | `/api/v1/applications/profile` | Retrieve single complete 360-degree profile detail | `id` (or `urn`) |
| `GET` | `/api/v1/applications/summary` | Retrieve global inventory metrics and counts | `device_id` (optional) |
