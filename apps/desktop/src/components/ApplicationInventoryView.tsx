import React, { useCallback, useEffect, useMemo, useState } from "react";
import type {
  ApiErrorDetail,
  ApplicationInventoryFilterState,
  ApplicationInventoryMetrics,
  ApplicationProfileDetail,
  ApplicationProfileSummary,
  ApplicationSortField,
  BackendConnectionState,
  ComponentOwnership,
  UsagePrivacyMode,
  UsagePrivacyStateResponse,
} from "../types/api";
import { apiClient } from "../services/client";
import {
  DEFAULT_INVENTORY_FILTER,
  PROHIBITED_SURVEILLANCE_LABELS,
  USAGE_PRIVACY_MODES,
  buildProfileQueryParams,
  deriveInventoryUiState,
  evaluateScanNotSafeNotice,
  evaluateSovereigntyDisplay,
  filterProfilesLocally,
  formatBytes,
  formatConfidence,
  formatPrivacyModeBadge,
  formatSignatureProvenance,
  sanitizePathForDisplay,
  sortProfiles,
} from "../services/applicationInventoryModel";
import {
  MOCK_APPLICATION_METRICS,
  MOCK_APPLICATION_SUMMARIES,
  MOCK_USAGE_PRIVACY_STATE,
  getMockApplicationDetail,
} from "../services/mockCatalog";
import { ApplicationProfileDetailPanel } from "./ApplicationProfileDetailPanel";

export interface ApplicationInventoryViewProps {
  backendStatus: BackendConnectionState;
}

export const ApplicationInventoryView: React.FC<ApplicationInventoryViewProps> = ({
  backendStatus,
}) => {
  const [filter, setFilter] = useState<ApplicationInventoryFilterState>(DEFAULT_INVENTORY_FILTER);
  const [profiles, setProfiles] = useState<ApplicationProfileSummary[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [metrics, setMetrics] = useState<ApplicationInventoryMetrics | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiErrorDetail | null>(null);
  const [useServerMock, setUseServerMock] = useState<boolean>(false);
  const [offlineMockPreview, setOfflineMockPreview] = useState<boolean>(false);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<ApplicationProfileDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [privacyState, setPrivacyState] = useState<UsagePrivacyStateResponse>(MOCK_USAGE_PRIVACY_STATE);
  const [globalPrivacyMode, setGlobalPrivacyMode] = useState<UsagePrivacyMode>("BALANCED_PSEUDONYMIZED");
  const [globalRetentionDays, setGlobalRetentionDays] = useState<number>(30);
  const [privacyNotice, setPrivacyNotice] = useState<string | null>(null);
  const [mockOverrides, setMockOverrides] = useState<Record<string, UsagePrivacyMode>>({});

  const fetchInventory = useCallback(async () => {
    if (offlineMockPreview) {
      const decorated = MOCK_APPLICATION_SUMMARIES.map((item) => {
        const mode = mockOverrides[item.app_id] || globalPrivacyMode;
        const paused = mode === "OFF_EXCLUDED";
        return {
          ...item,
          privacy_mode: mode,
          is_collection_paused: paused,
          active_process_count: paused ? 0 : item.active_process_count,
          total_deviations: paused ? 0 : item.total_deviations,
        };
      });
      const filtered = filterProfilesLocally(decorated, filter);
      const sorted = sortProfiles(filtered, filter.sort_field, filter.sort_direction);
      const pageItems = sorted.slice(filter.offset, filter.offset + filter.limit);
      setProfiles(pageItems);
      setTotalCount(sorted.length);
      setMetrics(MOCK_APPLICATION_METRICS);
      setError(null);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    const queryParams = buildProfileQueryParams(filter, useServerMock);
    const [res, privRes] = await Promise.all([
      apiClient.getApplicationProfiles(queryParams),
      apiClient.getUsagePrivacy({ mock: useServerMock || undefined }),
    ]);
    if (res.status === "success" && res.data) {
      setProfiles(res.data.items);
      setTotalCount(res.data.total_count);
      setMetrics(res.data.metrics);
      setError(null);
    } else {
      setProfiles([]);
      setTotalCount(0);
      setMetrics(null);
      setError(
        res.error || {
          code: "E7001",
          message: "Unable to fetch application inventory from control plane daemon.",
          timestamp: new Date().toISOString(),
        }
      );
    }
    if (privRes.status === "success" && privRes.data) {
      setPrivacyState(privRes.data);
      setGlobalPrivacyMode(privRes.data.summary.global_mode);
      setGlobalRetentionDays(privRes.data.summary.global_retention_days);
    }
    setLoading(false);
  }, [filter, useServerMock, offlineMockPreview, globalPrivacyMode, mockOverrides]);

  useEffect(() => {
    fetchInventory();
  }, [fetchInventory]);

  const handleSelectProfile = async (item: ApplicationProfileSummary) => {
    setSelectedId(item.profile_urn);
    setDetailError(null);

    if (offlineMockPreview) {
      setDetailLoading(false);
      const mockDetail = getMockApplicationDetail(item.app_id);
      if (mockDetail) {
        setSelectedDetail(mockDetail);
      } else {
        setSelectedDetail(null);
        setDetailError(`Simulated profile not found for ${item.app_id}`);
      }
      return;
    }

    setDetailLoading(true);
    const res = await apiClient.getApplicationProfileDetail(item.profile_urn, {
      mock: useServerMock || undefined,
    });
    if (res.status === "success" && res.data) {
      setSelectedDetail(res.data);
      setDetailError(null);
    } else {
      setSelectedDetail(null);
      setDetailError(res.error?.message || "Failed to load application profile detail.");
    }
    setDetailLoading(false);
  };

  const handleSort = (field: ApplicationSortField) => {
    setFilter((prev) => ({
      ...prev,
      sort_field: field,
      sort_direction:
        prev.sort_field === field && prev.sort_direction === "asc" ? "desc" : "asc",
    }));
  };

  const handleResetFilters = () => {
    setFilter(DEFAULT_INVENTORY_FILTER);
  };

  const handleApplyGlobalPrivacy = async () => {
    if (offlineMockPreview) {
      setPrivacyState((prev) => ({
        ...prev,
        summary: {
          ...prev.summary,
          global_mode: globalPrivacyMode,
          global_retention_days: globalRetentionDays,
        },
      }));
      setPrivacyNotice(
        `MOCK_ONLY simulated privacy policy updated to ${globalPrivacyMode} (${globalRetentionDays}d retention).`
      );
      return;
    }
    const res = await apiClient.updateUsagePrivacy(
      {
        action: "update_policy",
        privacy_mode: globalPrivacyMode,
        retention_days: globalRetentionDays,
        reason: "Updated from Application Inventory Privacy Controls",
      },
      { mock: useServerMock || undefined }
    );
    if (res.status === "success") {
      setPrivacyNotice(
        `Global usage metadata privacy policy updated to ${globalPrivacyMode} (${globalRetentionDays}d retention).`
      );
      await fetchInventory();
    } else {
      setPrivacyNotice(res.error?.message || "Failed to update global privacy policy.");
    }
  };

  const handleUpdateAppPrivacy = async (appId: string, mode: UsagePrivacyMode) => {
    if (offlineMockPreview) {
      setMockOverrides((prev) => ({ ...prev, [appId]: mode }));
      setPrivacyNotice(`MOCK_ONLY per-app privacy override for ${appId} set to ${mode}.`);
      const refreshed = getMockApplicationDetail(appId);
      if (refreshed) {
        setSelectedDetail({
          ...refreshed,
          associated_processes: mode === "OFF_EXCLUDED" || mode === "AGGREGATE_ONLY" ? [] : refreshed.associated_processes,
          deviations: mode === "OFF_EXCLUDED" ? [] : refreshed.deviations,
          privacy_posture: {
            privacy_mode: mode,
            is_collection_paused: mode === "OFF_EXCLUDED",
            consent_granted: mode !== "OFF_EXCLUDED",
            retention_days: mode === "STRICT_MINIMAL" ? 14 : 30,
            platform_status: "SUPPORTED",
            fields_stripped: mode === "BALANCED_PSEUDONYMIZED" ? ["window_title"] : ["command_line", "paths"],
            redaction_audit: { scan_proves_safe: false },
            is_permanently_prohibited_surveillance: true,
            scan_proves_safe: false,
          },
        });
      }
      return;
    }

    const res = await apiClient.updateUsagePrivacy(
      {
        action: "update_policy",
        app_id: appId,
        privacy_mode: mode,
        reason: "Per-application privacy override via Profile Inspector",
      },
      { mock: useServerMock || undefined }
    );
    if (res.status === "success") {
      setPrivacyNotice(`Updated usage privacy tier for ${appId} to ${mode}.`);
      await fetchInventory();
      const refreshed = await apiClient.getApplicationProfileDetail(appId, {
        mock: useServerMock || undefined,
      });
      if (refreshed.status === "success" && refreshed.data) {
        setSelectedDetail(refreshed.data);
      }
    } else {
      setPrivacyNotice(res.error?.message || `Failed to update privacy policy for ${appId}.`);
    }
  };

  const handlePurgeAppUsage = async (appId: string) => {
    if (offlineMockPreview) {
      setMockOverrides((prev) => ({ ...prev, [appId]: "OFF_EXCLUDED" }));
      setPrivacyNotice(`MOCK_ONLY simulated purge executed for ${appId} (structural SC-02 profile preserved).`);
      if (selectedDetail && selectedDetail.app_id === appId) {
        setSelectedDetail({
          ...selectedDetail,
          associated_processes: [],
          resource_baselines: [],
          behaviour_baseline: null,
          deviations: [],
        });
      }
      return;
    }

    const res = await apiClient.updateUsagePrivacy(
      {
        action: "purge_usage_metadata",
        app_id: appId,
        reason: "Operator purged collected runtime usage metadata",
      },
      { mock: useServerMock || undefined }
    );
    if (res.status === "success") {
      setPrivacyNotice(`Purged collected usage telemetry for ${appId}; structural identity & SC-02 ownership preserved.`);
      await fetchInventory();
      const refreshed = await apiClient.getApplicationProfileDetail(appId, {
        mock: useServerMock || undefined,
      });
      if (refreshed.status === "success" && refreshed.data) {
        setSelectedDetail(refreshed.data);
      }
    } else {
      setPrivacyNotice(res.error?.message || `Failed to purge usage metadata for ${appId}.`);
    }
  };

  const displayedProfiles = useMemo(() => {
    return sortProfiles(profiles, filter.sort_field, filter.sort_direction);
  }, [profiles, filter.sort_field, filter.sort_direction]);

  const uiState = deriveInventoryUiState({
    loading,
    error,
    profilesCount: displayedProfiles.length,
    metricsTotal: metrics?.total_profiles ?? null,
    isMockMode: useServerMock || offlineMockPreview,
  });

  const scanNotice = evaluateScanNotSafeNotice(metrics?.scan_proves_safe ?? false);

  return (
    <div>
      {/* Data Source & Mock Transparency Banner */}
      {(useServerMock || offlineMockPreview) && (
        <div
          className="invariant-banner"
          style={{
            backgroundColor: "rgba(88, 166, 255, 0.12)",
            borderColor: "var(--accent-blue)",
            color: "#79c0ff",
          }}
        >
          <span>🧪</span>
          <div style={{ flex: 1 }}>
            <strong>MOCK_ONLY / Simulated Catalog Active:</strong>{" "}
            {offlineMockPreview
              ? "Viewing built-in simulated application profiles while backend daemon is offline. Data is deterministic fixture telemetry, NOT live host state."
              : "Querying isolated read-only mock endpoints (?mock=1) on the control plane daemon."}
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              setOfflineMockPreview(false);
              setUseServerMock(false);
              setSelectedId(null);
              setSelectedDetail(null);
            }}
          >
            Return to Live Daemon Data
          </button>
        </div>
      )}

      {/* System-Wide Inventory Summary Metrics */}
      <div className="summary-strip" style={{ marginBottom: "18px" }}>
        <div className="card">
          <div className="card-header">
            <span className="card-title">Total Applications</span>
          </div>
          <div className="metric-value">{metrics ? metrics.total_profiles : "--"}</div>
          <div className="metric-sub">
            {offlineMockPreview
              ? "MOCK_ONLY offline preview"
              : useServerMock
              ? "Backend ?mock=1 catalog"
              : `Backend ${backendStatus}`}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <span className="card-title">Protected Ownership (SC-02)</span>
          </div>
          <div className="metric-value" style={{ color: "var(--accent-amber)" }}>
            {metrics ? metrics.protected_count : "--"}
          </div>
          <div className="metric-sub">
            {metrics
              ? `${metrics.user_managed_count} User · ${metrics.vendor_managed_count} Vendor · ${metrics.system_managed_count} System`
              : "USER_MANAGED excluded from auto-updates"}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <span className="card-title">Signed / Notarized</span>
          </div>
          <div className="metric-value" style={{ color: "var(--accent-green)" }}>
            {metrics ? metrics.notarized_count : "--"}
          </div>
          <div className="metric-sub">
            {metrics ? `${metrics.signed_count} total signed · Scan != Safe` : scanNotice.headline}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <span className="card-title">Observed Deviations</span>
          </div>
          <div
            className="metric-value"
            style={{ color: metrics && metrics.total_deviations > 0 ? "var(--accent-red)" : "var(--text-primary)" }}
          >
            {metrics ? metrics.total_deviations : "--"}
          </div>
          <div className="metric-sub">
            {metrics
              ? `${metrics.apps_with_deviations} apps flagged · Non-blocking (INV-DEV-01)`
              : "Non-disruptive anomaly monitoring"}
          </div>
        </div>
      </div>

      {/* Main Inventory Card */}
      <div className="card">
        <div className="card-header" style={{ flexWrap: "wrap", gap: "10px" }}>
          <div>
            <span className="card-title">Installed Application Inventory &amp; Provenance</span>
            <div style={{ fontSize: "12px", color: "var(--text-secondary)", marginTop: "2px" }}>
              Select any application to inspect all 11 profiling facets (dependencies, permissions, footprint, processes, baselines, and deviations).
            </div>
          </div>
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <button type="button" className="btn btn-secondary" onClick={fetchInventory}>
              Refresh Inventory
            </button>
            {!offlineMockPreview && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  setUseServerMock((prev) => !prev);
                  setSelectedId(null);
                  setSelectedDetail(null);
                }}
              >
                {useServerMock ? "Use Live Database" : "Load Backend ?mock=1"}
              </button>
            )}
          </div>
        </div>

        {/* Search & Filter Toolbar */}
        <div className="filter-toolbar" role="search" aria-label="Filter application inventory">
          <input
            type="search"
            aria-label="Search applications by name, bundle ID, or publisher"
            placeholder="Search name, bundle ID, or publisher..."
            value={filter.search}
            onChange={(e) =>
              setFilter((prev) => ({ ...prev, search: e.target.value, offset: 0 }))
            }
            className="filter-input"
          />

          <select
            aria-label="Filter by component ownership"
            value={filter.ownership}
            onChange={(e) =>
              setFilter((prev) => ({
                ...prev,
                ownership: e.target.value as ComponentOwnership | "ALL",
                offset: 0,
              }))
            }
            className="filter-select"
          >
            <option value="ALL">All Ownership Tiers</option>
            <option value="USER_MANAGED">USER_MANAGED (Protected)</option>
            <option value="VENDOR_MANAGED">VENDOR_MANAGED (Protected)</option>
            <option value="SYSTEM_MANAGED">SYSTEM_MANAGED (OS Core)</option>
          </select>

          <select
            aria-label="Filter by signature status"
            value={filter.signature_status}
            onChange={(e) =>
              setFilter((prev) => ({ ...prev, signature_status: e.target.value, offset: 0 }))
            }
            className="filter-select"
          >
            <option value="ALL">All Signatures</option>
            <option value="NOTARIZED">Notarized</option>
            <option value="SIGNED_VALID">Signed Valid</option>
            <option value="ADHOC">Ad-hoc / Self-Signed</option>
            <option value="UNSIGNED">Unsigned</option>
          </select>

          <label className="filter-check">
            <input
              type="checkbox"
              checked={filter.protected_only}
              onChange={(e) =>
                setFilter((prev) => ({ ...prev, protected_only: e.target.checked, offset: 0 }))
              }
            />
            <span>Protected Only (SC-02)</span>
          </label>

          <label className="filter-check">
            <input
              type="checkbox"
              checked={filter.has_deviations_only}
              onChange={(e) =>
                setFilter((prev) => ({ ...prev, has_deviations_only: e.target.checked, offset: 0 }))
              }
            />
            <span>Has Deviations Only</span>
          </label>

          <button type="button" className="btn btn-secondary" onClick={handleResetFilters}>
            Clear Filters
          </button>
        </div>

        {/* Usage Metadata Privacy Controls Bar (Day 107 / SC-04) */}
        <div className="subcard" style={{ marginBottom: "14px" }} aria-label="Usage metadata privacy controls">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
            <div>
              <strong style={{ fontSize: "13px" }}>Usage Metadata Collection Privacy Controls (SC-04)</strong>
              <div style={{ fontSize: "11px", color: "var(--text-secondary)", marginTop: "2px" }}>
                Platform Status: <code>{privacyState.platform_status}</code> · Excluded Apps:{" "}
                <strong>{privacyState.summary.excluded_apps_count}</strong> · Redactions Logged:{" "}
                <strong>{privacyState.summary.total_redactions_recorded}</strong> ·{" "}
                <code>scan_proves_safe = false</code>
              </div>
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
              <select
                aria-label="Global usage metadata privacy mode"
                className="filter-select"
                value={globalPrivacyMode}
                onChange={(e) => setGlobalPrivacyMode(e.target.value as UsagePrivacyMode)}
              >
                {USAGE_PRIVACY_MODES.map((opt) => (
                  <option key={opt.value} value={opt.value} title={opt.summary}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <select
                aria-label="Usage metadata retention days"
                className="filter-select"
                value={globalRetentionDays}
                onChange={(e) => setGlobalRetentionDays(Number(e.target.value))}
              >
                <option value={0}>0d (Zero Retention)</option>
                <option value={7}>7d Retention</option>
                <option value={14}>14d Retention</option>
                <option value={30}>30d Retention</option>
                <option value={90}>90d Retention</option>
              </select>
              <button type="button" className="btn btn-secondary" onClick={handleApplyGlobalPrivacy}>
                Apply Global Privacy Policy
              </button>
            </div>
          </div>
          {privacyNotice && (
            <div style={{ marginTop: "8px", fontSize: "12px", color: "#79c0ff" }}>
              {privacyNotice}
            </div>
          )}
          <div style={{ marginTop: "8px", fontSize: "11px", color: "var(--text-muted)" }}>
            <strong>Hard-Blocked Always (NG-02):</strong> {PROHIBITED_SURVEILLANCE_LABELS.slice(0, 4).join(" · ")}
          </div>
        </div>

        {/* Non-Surveillance Privacy Perimeter Notice (SC-04) */}
        <div className="privacy-strip">
          <strong>Privacy Perimeter (SC-04):</strong> Only structural app bundles, entitlements, libraries, and
          process metrics are shown. Personal folders (<code>~/Documents</code>, <code>~/Desktop</code>,{" "}
          <code>~/Downloads</code>, <code>~/.ssh</code>) and document contents are excluded.
        </div>

        {/* State-Driven Rendering */}
        {uiState === "LOADING" && (
          <p style={{ color: "var(--text-secondary)", padding: "18px 0" }}>
            Loading application inventory catalog...
          </p>
        )}

        {uiState === "OFFLINE" && (
          <div className="empty-state-box">
            <strong style={{ color: "var(--accent-red)" }}>
              Backend Control Plane Offline ({error?.code || "E7001"})
            </strong>
            <p style={{ color: "var(--text-secondary)", margin: "6px 0 12px" }}>
              {error?.message || "Control plane daemon unreachable."} Live application telemetry cannot be
              queried until the daemon is running. You may retry or preview the explicitly labeled simulated
              fixture catalog (`MOCK_ONLY`).
            </p>
            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-secondary" onClick={fetchInventory}>
                Retry Daemon Connection
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setOfflineMockPreview(true);
                  setSelectedId(null);
                  setSelectedDetail(null);
                }}
              >
                Preview Simulated Catalog (MOCK_ONLY)
              </button>
            </div>
          </div>
        )}

        {(uiState === "ERROR" || uiState === "UNSUPPORTED_HOST") && (
          <div className="empty-state-box">
            <strong style={{ color: "var(--accent-red)" }}>
              {uiState === "UNSUPPORTED_HOST"
                ? `Unsupported Platform Capability (${error?.code})`
                : `Inventory Query Failed (${error?.code || "ERROR"})`}
            </strong>
            <p style={{ color: "var(--text-secondary)", margin: "6px 0 12px" }}>
              {error?.message}
            </p>
            <button type="button" className="btn btn-secondary" onClick={fetchInventory}>
              Retry
            </button>
          </div>
        )}

        {uiState === "EMPTY" && (
          <div className="empty-state-box">
            <strong>No Matching Application Profiles</strong>
            <p style={{ color: "var(--text-secondary)", margin: "6px 0 12px" }}>
              No indexed application profiles match the active filters in the catalog.
              You can clear filters or inspect the read-only mock catalog (<code>?mock=1</code>).
            </p>
            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-secondary" onClick={handleResetFilters}>
                Clear Filters
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setUseServerMock(true)}
              >
                Load Backend ?mock=1 Catalog
              </button>
            </div>
          </div>
        )}

        {uiState === "READY" && (
          <>
            <div style={{ overflowX: "auto" }}>
              <table className="data-table" aria-label="Application inventory profiles">
                <thead>
                  <tr>
                    <th aria-sort={filter.sort_field === "display_name" ? (filter.sort_direction === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" className="sort-header-btn" onClick={() => handleSort("display_name")}>
                        Application {filter.sort_field === "display_name" ? (filter.sort_direction === "asc" ? "▲" : "▼") : ""}
                      </button>
                    </th>
                    <th>Publisher &amp; Origin Provenance</th>
                    <th aria-sort={filter.sort_field === "ownership" ? (filter.sort_direction === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" className="sort-header-btn" onClick={() => handleSort("ownership")}>
                        Ownership (SC-02) {filter.sort_field === "ownership" ? (filter.sort_direction === "asc" ? "▲" : "▼") : ""}
                      </button>
                    </th>
                    <th>Purpose</th>
                    <th aria-sort={filter.sort_field === "total_footprint_bytes" ? (filter.sort_direction === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" className="sort-header-btn" onClick={() => handleSort("total_footprint_bytes")}>
                        Footprint / Deps / Perms
                      </button>
                    </th>
                    <th aria-sort={filter.sort_field === "total_deviations" ? (filter.sort_direction === "asc" ? "ascending" : "descending") : "none"}>
                      <button type="button" className="sort-header-btn" onClick={() => handleSort("total_deviations")}>
                        Behaviour
                      </button>
                    </th>
                    <th>Inspect</th>
                  </tr>
                </thead>
                <tbody>
                  {displayedProfiles.map((item) => {
                    const sov = evaluateSovereigntyDisplay(item.ownership);
                    const sig = formatSignatureProvenance(
                      item.signature_status,
                      item.signing_authority
                    );
                    const isSelected = selectedId === item.profile_urn;
                    return (
                      <tr
                        key={item.profile_urn}
                        tabIndex={0}
                        aria-selected={isSelected}
                        className={`table-row-interactive ${isSelected ? "row-selected" : ""}`}
                        onClick={() => handleSelectProfile(item)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            handleSelectProfile(item);
                          }
                        }}
                      >
                        <td>
                          <div style={{ fontWeight: 600 }}>{item.display_name}</div>
                          <div className="mono-text" style={{ color: "var(--text-secondary)", fontSize: "11px" }}>
                            {item.bundle_id || item.app_id} · v{item.version || "?"} ({item.architecture})
                          </div>
                          <div className="mono-text" style={{ color: "var(--text-muted)", fontSize: "11px" }}>
                            {sanitizePathForDisplay(item.install_path)}
                          </div>
                        </td>
                        <td>
                          <div>{item.publisher_name || "Unknown"}</div>
                          <div style={{ marginTop: "3px" }}>
                            <span className={`badge ${sig.variant}`} title={sig.caveat}>
                              {sig.label}
                            </span>
                          </div>
                        </td>
                        <td>
                          <span className={`badge ${sov.badgeVariant}`} title={sov.policySummary}>
                            {sov.badgeLabel}
                          </span>
                          <div style={{ marginTop: "4px" }}>
                            {(() => {
                              const privBadge = formatPrivacyModeBadge(
                                item.privacy_mode,
                                item.is_collection_paused
                              );
                              return (
                                <span className={`badge ${privBadge.variant}`} title={privBadge.tooltip}>
                                  {privBadge.label}
                                </span>
                              );
                            })()}
                          </div>
                          <div style={{ fontSize: "11px", color: "var(--text-secondary)", marginTop: "3px" }}>
                            {item.is_excluded_from_autonomous_updates
                              ? "Auto-updates blocked"
                              : "OS policy governed"}
                          </div>
                        </td>
                        <td>
                          <div>{item.primary_purpose || "UNCLASSIFIED"}</div>
                          <div style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
                            {formatConfidence(item.purpose_confidence)}
                          </div>
                        </td>
                        <td className="mono-text">
                          <div>{formatBytes(item.total_footprint_bytes)}</div>
                          <div style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
                            {item.dependency_count} deps · {item.permission_count} perms · {item.active_process_count} PIDs
                          </div>
                        </td>
                        <td>
                          {item.total_deviations > 0 ? (
                            <span
                              className={`badge ${
                                item.high_critical_deviations > 0 ? "badge-quarantine" : "badge-pending"
                              }`}
                            >
                              {item.total_deviations} deviation{item.total_deviations > 1 ? "s" : ""} (Non-Blocking)
                            </span>
                          ) : (
                            <span className="badge badge-sandboxed" title={scanNotice.explanation}>
                              0 drift (Scan != Safe)
                            </span>
                          )}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleSelectProfile(item);
                            }}
                          >
                            {isSelected ? "Inspecting" : "Inspect"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Pagination Footer */}
            <div className="pagination-bar">
              <span style={{ color: "var(--text-secondary)", fontSize: "12px" }}>
                Showing {filter.offset + 1}–{filter.offset + displayedProfiles.length} of {totalCount} application profiles
                {" · "}scan_proves_safe = <code>false</code>
              </span>
              <div style={{ display: "flex", gap: "8px" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={filter.offset === 0}
                  onClick={() =>
                    setFilter((prev) => ({
                      ...prev,
                      offset: Math.max(0, prev.offset - prev.limit),
                    }))
                  }
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={filter.offset + filter.limit >= totalCount}
                  onClick={() =>
                    setFilter((prev) => ({
                      ...prev,
                      offset: prev.offset + prev.limit,
                    }))
                  }
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {/* Selected Application 360-Degree Detail Inspector */}
      {(selectedId || detailLoading || detailError) && (
        <ApplicationProfileDetailPanel
          detail={selectedDetail}
          loading={detailLoading}
          error={detailError}
          isMockMode={offlineMockPreview || useServerMock}
          onUpdatePrivacyMode={handleUpdateAppPrivacy}
          onPurgeUsageMetadata={handlePurgeAppUsage}
          onClose={() => {
            setSelectedId(null);
            setSelectedDetail(null);
            setDetailError(null);
          }}
        />
      )}
    </div>
  );
};

export default ApplicationInventoryView;
