-- Migration: 0036_application_profile_detail_catalog
-- Description: Consolidated relational catalog views for application inventory indexing, fast projection, and global metrics
-- Invariants: SC-02 (ownership protection), SC-03 (scan_proves_safe = 0), SC-04 (non-surveillance boundary)

-- UP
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
    p.executable_path,
    p.publisher_name,
    p.team_id,
    p.signature_status,
    p.signing_authority,
    p.sandbox_status,
    p.package_source,
    p.is_excluded_from_autonomous_updates,
    CASE WHEN p.ownership IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE 0 END AS is_user_managed_protected,
    purp.primary_purpose,
    purp.confidence_score AS purpose_confidence,
    COALESCE(perm.total_entries_count, 0) AS permission_count,
    COALESCE(dep.total_dependency_count, 0) AS dependency_count,
    COALESCE(foot.total_estimated_size_bytes, 0) AS total_footprint_bytes,
    (SELECT COUNT(DISTINCT a.pid) FROM process_profile_associations a WHERE a.profile_urn = p.profile_urn AND a.is_active = 1) AS active_process_count,
    (SELECT COUNT(*) FROM application_user_tags t WHERE t.profile_urn = p.profile_urn) AS user_tags_count,
    COALESCE(dev.total_deviations, 0) AS total_deviations,
    COALESCE(dev.high_critical_count, 0) AS high_critical_deviations,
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
    COALESCE(SUM(CASE WHEN p.ownership = 'USER_MANAGED' THEN 1 ELSE 0 END), 0) AS user_managed_count,
    COALESCE(SUM(CASE WHEN p.ownership = 'VENDOR_MANAGED' THEN 1 ELSE 0 END), 0) AS vendor_managed_count,
    COALESCE(SUM(CASE WHEN p.ownership = 'SYSTEM_MANAGED' THEN 1 ELSE 0 END), 0) AS system_managed_count,
    COALESCE(SUM(CASE WHEN p.ownership IN ('USER_MANAGED', 'VENDOR_MANAGED') THEN 1 ELSE 0 END), 0) AS protected_count,
    COALESCE(SUM(CASE WHEN p.signature_status IN ('SIGNED', 'NOTARIZED') THEN 1 ELSE 0 END), 0) AS signed_count,
    COALESCE(SUM(CASE WHEN p.signature_status = 'NOTARIZED' THEN 1 ELSE 0 END), 0) AS notarized_count,
    (SELECT COUNT(*) FROM application_behaviour_deviations) AS total_deviations,
    (SELECT COUNT(DISTINCT profile_urn) FROM application_behaviour_deviations) AS apps_with_deviations,
    0 AS scan_proves_safe
FROM application_profiles p;

-- DOWN
DROP VIEW IF EXISTS v_application_inventory_metrics;
DROP VIEW IF EXISTS v_application_inventory_overview;
