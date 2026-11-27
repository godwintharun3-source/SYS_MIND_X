import React, { useState } from "react";
import type { ApplicationDetailFacetTab, ApplicationProfileDetail, UsagePrivacyMode } from "../types/api";
import {
  APPLICATION_DETAIL_TABS,
  USAGE_PRIVACY_MODES,
  evaluateScanNotSafeNotice,
  evaluateSovereigntyDisplay,
  formatBytes,
  formatConfidence,
  formatDeviationBadge,
  formatPrivacyModeBadge,
  formatSignatureProvenance,
  sanitizePathForDisplay,
  serializeDetailExportPayload,
} from "../services/applicationInventoryModel";

export interface ApplicationProfileDetailPanelProps {
  detail: ApplicationProfileDetail | null;
  loading: boolean;
  error: string | null;
  isMockMode: boolean;
  onUpdatePrivacyMode?: (appId: string, mode: UsagePrivacyMode) => void | Promise<void>;
  onPurgeUsageMetadata?: (appId: string) => void | Promise<void>;
  onClose: () => void;
}

export const ApplicationProfileDetailPanel: React.FC<ApplicationProfileDetailPanelProps> = ({
  detail,
  loading,
  error,
  isMockMode,
  onUpdatePrivacyMode,
  onPurgeUsageMetadata,
  onClose,
}) => {
  const [activeSubTab, setActiveSubTab] = useState<ApplicationDetailFacetTab>("overview");
  const [showRawJson, setShowRawJson] = useState<boolean>(false);

  if (loading) {
    return (
      <section className="card detail-panel" aria-busy="true" aria-label="Application profile detail">
        <div className="card-header">
          <span className="card-title">Loading 360-Degree Profile Detail...</span>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>
        <p style={{ color: "var(--text-secondary)" }}>
          Synthesizing structural catalog, permissions, dependencies, footprint, processes, and behavioral baselines...
        </p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="card detail-panel" aria-label="Application profile detail error">
        <div className="card-header">
          <span className="card-title" style={{ color: "var(--accent-red)" }}>
            Profile Inspection Unavailable
          </span>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>
        <p style={{ color: "var(--accent-red)" }}>{error}</p>
      </section>
    );
  }

  if (!detail) {
    return null;
  }

  const sovereignty = evaluateSovereigntyDisplay(detail.ownership);
  const scanNotice = evaluateScanNotSafeNotice(detail.scan_proves_safe);
  const signatureInfo = formatSignatureProvenance(
    detail.publisher?.signature_status || "UNKNOWN",
    detail.publisher?.signing_authority || "UNKNOWN"
  );
  const serializedJson = serializeDetailExportPayload(detail);

  const handleDownloadJson = () => {
    const blob = new Blob([serializedJson], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${detail.app_id.replace(/[^a-zA-Z0-9._-]/g, "_")}_profile.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <section className="card detail-panel" aria-label={`Profile detail for ${detail.display_name}`}>
      {/* Header */}
      <div className="detail-header">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
            <h2 style={{ fontSize: "18px", fontWeight: 700 }}>{detail.display_name}</h2>
            <span className={`badge ${sovereignty.badgeVariant}`}>{sovereignty.badgeLabel}</span>
            <span className={`badge ${signatureInfo.variant}`}>{signatureInfo.label}</span>
            {isMockMode && <span className="badge badge-pending">MOCK_ONLY PREVIEW</span>}
          </div>
          <div className="mono-text" style={{ color: "var(--text-secondary)", marginTop: "4px" }}>
            {detail.app_id} · v{detail.version || "unknown"} · {detail.app_category}
          </div>
          <div className="mono-text" style={{ color: "var(--text-muted)", fontSize: "11px" }}>
            URN: {detail.profile_urn}
          </div>
        </div>

        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setShowRawJson((prev) => !prev)}
            aria-expanded={showRawJson}
          >
            {showRawJson ? "Hide JSON Envelope" : "View JSON Envelope"}
          </button>
          <button type="button" className="btn btn-secondary" onClick={handleDownloadJson}>
            Export Profile JSON
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            aria-label="Close profile detail panel"
          >
            Close
          </button>
        </div>
      </div>

      {/* Mandatory Charter Invariant Strip (SC-02, SC-03, INV-API-04) */}
      <div className="detail-guardrails">
        <div className="guardrail-pill" title={scanNotice.explanation}>
          <strong>SC-03:</strong> scan_proves_safe = <code>false</code> ({scanNotice.headline})
        </div>
        <div className="guardrail-pill" title={sovereignty.policySummary}>
          <strong>SC-02 Sovereignty:</strong>{" "}
          {detail.is_user_managed_protected ? "Protected / No Auto-Updates" : "System Policy Managed"}
        </div>
        <div className="guardrail-pill">
          <strong>INV-DEV-01 Read-Only:</strong> Autonomous Blocking Disabled (
          <code>is_autonomous_blocking_allowed = false</code>)
        </div>
        <div className="guardrail-pill">
          <strong>SC-04 Privacy Posture:</strong>{" "}
          {(() => {
            const pBadge = formatPrivacyModeBadge(
              detail.privacy_posture?.privacy_mode,
              detail.privacy_posture?.is_collection_paused
            );
            return <span className={`badge ${pBadge.variant}`}>{pBadge.label}</span>;
          })()}
        </div>
      </div>

      {/* Per-Application Usage Privacy Controls (Day 107) */}
      {(onUpdatePrivacyMode || onPurgeUsageMetadata) && (
        <div className="subcard" style={{ marginBottom: "14px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
            <div>
              <strong>Per-Application Usage Privacy Control</strong>
              <div style={{ fontSize: "11px", color: "var(--text-secondary)" }}>
                Restrict usage metadata without weakening SC-02 ownership protection or executing app mutations.
              </div>
            </div>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
              {onUpdatePrivacyMode && (
                <select
                  aria-label={`Privacy tier for ${detail.display_name}`}
                  className="filter-select"
                  value={detail.privacy_posture?.privacy_mode || "BALANCED_PSEUDONYMIZED"}
                  onChange={(e) => onUpdatePrivacyMode(detail.app_id, e.target.value as UsagePrivacyMode)}
                >
                  {USAGE_PRIVACY_MODES.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
              )}
              {onPurgeUsageMetadata && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => onPurgeUsageMetadata(detail.app_id)}
                >
                  Purge Usage Telemetry
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {showRawJson && (
        <div style={{ marginBottom: "16px" }}>
          <div style={{ fontSize: "12px", color: "var(--text-secondary)", marginBottom: "6px" }}>
            Sanitized Wire JSON Payload (<code>SC-03</code> &amp; <code>SC-04</code> enforced):
          </div>
          <pre className="json-preview">{serializedJson}</pre>
        </div>
      )}

      {/* Facet Navigation Sub-Tabs */}
      <div className="subtab-bar" role="tablist" aria-label="Application profile inspection facets">
        {APPLICATION_DETAIL_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={activeSubTab === tab.id}
            aria-controls={`panel-${tab.id}`}
            className={`subtab-btn ${activeSubTab === tab.id ? "active" : ""}`}
            onClick={() => setActiveSubTab(tab.id)}
            title={tab.description}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Facet 1: Overview & Purpose */}
      {activeSubTab === "overview" && (
        <div id="panel-overview" role="tabpanel" aria-labelledby="tab-overview" className="detail-body">
          <div className="dashboard-grid">
            <div className="subcard">
              <h3 className="subcard-title">Publisher &amp; Cryptographic Origin</h3>
              <dl className="kv-list">
                <div>
                  <dt>Publisher</dt>
                  <dd>{detail.publisher?.publisher_name || "Unknown Publisher"}</dd>
                </div>
                <div>
                  <dt>Developer Team ID</dt>
                  <dd className="mono-text">{detail.publisher?.team_id || "NONE"}</dd>
                </div>
                <div>
                  <dt>Signing Authority</dt>
                  <dd>{detail.publisher?.signing_authority || "UNKNOWN"}</dd>
                </div>
                <div>
                  <dt>Signature Status</dt>
                  <dd>
                    <span className={`badge ${signatureInfo.variant}`}>
                      {detail.publisher?.signature_status || "UNKNOWN"}
                    </span>
                    <div style={{ fontSize: "11px", color: "var(--text-secondary)", marginTop: "4px" }}>
                      {signatureInfo.caveat}
                    </div>
                  </dd>
                </div>
                <div>
                  <dt>Sandbox Status</dt>
                  <dd>{detail.publisher?.sandbox_status || "UNKNOWN"}</dd>
                </div>
                <div>
                  <dt>Package Source</dt>
                  <dd>{detail.publisher?.package_source || "UNKNOWN"}</dd>
                </div>
              </dl>
            </div>

            <div className="subcard">
              <h3 className="subcard-title">Filesystem Identity &amp; Ownership Sovereignty</h3>
              <dl className="kv-list">
                <div>
                  <dt>Bundle ID</dt>
                  <dd className="mono-text">{detail.bundle_id || "N/A (CLI / Non-Bundle)"}</dd>
                </div>
                <div>
                  <dt>Install Path</dt>
                  <dd className="mono-text">{sanitizePathForDisplay(detail.install_path)}</dd>
                </div>
                <div>
                  <dt>Executable Path</dt>
                  <dd className="mono-text">{sanitizePathForDisplay(detail.executable_path)}</dd>
                </div>
                <div>
                  <dt>Ownership Boundary</dt>
                  <dd>{sovereignty.policySummary}</dd>
                </div>
                <div>
                  <dt>Privacy Boundary Status</dt>
                  <dd>
                    {detail.privacy_boundary_validated
                      ? "Validated (Personal folders ~/Documents, ~/Desktop, ~/.ssh excluded)"
                      : "Restricted"}
                  </dd>
                </div>
              </dl>
            </div>
          </div>

          <div className="subcard" style={{ marginTop: "14px" }}>
            <h3 className="subcard-title">Purpose Classification &amp; Deterministic Evidence Labels</h3>
            {detail.purpose ? (
              <div>
                <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", marginBottom: "12px" }}>
                  <div>
                    <strong>Primary Purpose:</strong>{" "}
                    <span className="badge badge-sandboxed">{detail.purpose.primary_purpose}</span>
                  </div>
                  <div>
                    <strong>Confidence:</strong>{" "}
                    <span className="mono-text">{formatConfidence(detail.purpose.confidence_score)}</span>
                  </div>
                  <div>
                    <strong>Method:</strong> <span>{detail.purpose.classification_method}</span>
                  </div>
                  {detail.purpose.secondary_purposes?.length > 0 && (
                    <div>
                      <strong>Secondary:</strong> {detail.purpose.secondary_purposes.join(", ")}
                    </div>
                  )}
                </div>
                {detail.purpose.evidence_labels?.length > 0 ? (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Source</th>
                        <th>Signal Tag</th>
                        <th>Indicator</th>
                        <th>Weight</th>
                        <th>Description</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.purpose.evidence_labels.map((ev) => (
                        <tr key={ev.label_id}>
                          <td><span className="badge badge-sandboxed">{ev.source}</span></td>
                          <td className="mono-text">{ev.tag}</td>
                          <td>{ev.category_indicator}</td>
                          <td className="mono-text">{formatConfidence(ev.confidence_weight)}</td>
                          <td>{ev.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p style={{ color: "var(--text-secondary)" }}>No granular evidence labels recorded.</p>
                )}
              </div>
            ) : (
              <p style={{ color: "var(--text-secondary)" }}>
                Purpose classification has not been executed for this application profile yet.
              </p>
            )}
          </div>
        </div>
      )}

      {/* Facet 2: Permissions & Entitlements */}
      {activeSubTab === "permissions" && (
        <div id="panel-permissions" role="tabpanel" aria-labelledby="tab-permissions" className="detail-body">
          {detail.permission_summary && (
            <div className="summary-strip" style={{ marginBottom: "14px" }}>
              <div className="mini-stat">
                <span>Total Capabilities</span>
                <strong>{detail.permission_summary.total_entries_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Entitlements</span>
                <strong>{detail.permission_summary.entitlements_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Info.plist Privacy</span>
                <strong>{detail.permission_summary.privacy_descriptions_count}</strong>
              </div>
              <div className="mini-stat">
                <span>TCC Authorizations</span>
                <strong>{detail.permission_summary.tcc_authorizations_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Hardened Runtime Exceptions</span>
                <strong>{detail.permission_summary.hardened_runtime_exceptions_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Composite Risk Score</span>
                <strong>{detail.permission_summary.composite_permission_risk_score} / 100</strong>
              </div>
            </div>
          )}
          <p style={{ color: "var(--text-secondary)", fontSize: "12px", marginBottom: "12px" }}>
            Protected system TCC databases are never bypassed; inaccessible entries appear as <code>RESTRICTED</code> or{" "}
            <code>NOT_DETERMINED</code>. Autonomous agent permission mutation is prohibited (SC-02).
          </p>
          {detail.permissions.length > 0 ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Source Type</th>
                  <th>Identifier / Entitlement Key</th>
                  <th>Category</th>
                  <th>Status</th>
                  <th>Risk Weight</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                {detail.permissions.map((perm) => (
                  <tr key={perm.entry_id}>
                    <td><span className="badge badge-sandboxed">{perm.permission_type}</span></td>
                    <td className="mono-text">{perm.identifier}</td>
                    <td>{perm.category}</td>
                    <td>
                      <span
                        className={`badge ${
                          perm.authorization_status === "GRANTED" || perm.authorization_status === "DECLARED"
                            ? "badge-verified"
                            : perm.authorization_status === "DENIED" || perm.authorization_status === "RESTRICTED"
                            ? "badge-quarantine"
                            : "badge-pending"
                        }`}
                      >
                        {perm.authorization_status}
                      </span>
                    </td>
                    <td className="mono-text">
                      {perm.risk_weight}
                      {perm.is_hardened_runtime_exception ? " (HR Exception)" : ""}
                    </td>
                    <td>{perm.declared_description || perm.display_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)" }}>No declared entitlements or privacy permissions recorded.</p>
          )}
        </div>
      )}

      {/* Facet 3: Dependencies */}
      {activeSubTab === "dependencies" && (
        <div id="panel-dependencies" role="tabpanel" aria-labelledby="tab-dependencies" className="detail-body">
          {detail.dependency_summary && (
            <div className="summary-strip" style={{ marginBottom: "14px" }}>
              <div className="mini-stat">
                <span>Total Linked</span>
                <strong>{detail.dependency_summary.total_dependency_count}</strong>
              </div>
              <div className="mini-stat">
                <span>System Frameworks</span>
                <strong>{detail.dependency_summary.system_framework_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Bundled Frameworks</span>
                <strong>{detail.dependency_summary.bundled_framework_count}</strong>
              </div>
              <div className="mini-stat">
                <span>User Shared Libs</span>
                <strong>{detail.dependency_summary.user_shared_library_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Missing Paths</span>
                <strong>{detail.dependency_summary.missing_dependency_count}</strong>
              </div>
            </div>
          )}
          {detail.dependencies.length > 0 ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Library</th>
                  <th>Category</th>
                  <th>Detection</th>
                  <th>Linkage</th>
                  <th>Resolved Path</th>
                  <th>On Disk</th>
                </tr>
              </thead>
              <tbody>
                {detail.dependencies.map((dep) => (
                  <tr key={dep.mapping_id}>
                    <td className="mono-text">{dep.dependency_name}</td>
                    <td><span className="badge badge-sandboxed">{dep.dependency_category}</span></td>
                    <td>{dep.detection_nature}</td>
                    <td>{dep.linkage_type}</td>
                    <td className="mono-text">
                      {sanitizePathForDisplay(dep.resolved_path || dep.dependency_path)}
                    </td>
                    <td>{dep.path_exists ? "Present" : "Unresolved"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)" }}>No declared or observed library dependencies recorded.</p>
          )}
        </div>
      )}

      {/* Facet 4: Directories & Footprint */}
      {activeSubTab === "footprint" && (
        <div id="panel-footprint" role="tabpanel" aria-labelledby="tab-footprint" className="detail-body">
          {detail.footprint_summary && (
            <div className="summary-strip" style={{ marginBottom: "14px" }}>
              <div className="mini-stat">
                <span>Mapped Locations</span>
                <strong>{detail.footprint_summary.total_directories_mapped}</strong>
              </div>
              <div className="mini-stat">
                <span>Existing on Disk</span>
                <strong>{detail.footprint_summary.existing_directories_count}</strong>
              </div>
              <div className="mini-stat">
                <span>Estimated Size</span>
                <strong>{formatBytes(detail.footprint_summary.total_estimated_size_bytes)}</strong>
              </div>
              <div className="mini-stat">
                <span>Indexed Structural Files</span>
                <strong>{detail.footprint_summary.total_file_count}</strong>
              </div>
            </div>
          )}
          {detail.directory_mappings.length > 0 ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Path (Sanitized SC-04)</th>
                  <th>Scope</th>
                  <th>Size</th>
                  <th>Files</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {detail.directory_mappings.map((dir) => (
                  <tr key={dir.mapping_id}>
                    <td><span className="badge badge-sandboxed">{dir.directory_type}</span></td>
                    <td className="mono-text">{sanitizePathForDisplay(dir.path)}</td>
                    <td>{dir.is_user_level ? "User Library" : "System"}</td>
                    <td className="mono-text">{formatBytes(dir.estimated_size_bytes)}</td>
                    <td className="mono-text">{dir.file_count}</td>
                    <td>{dir.path_exists ? "Present" : "Absent"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)" }}>No directory footprint entries mapped yet.</p>
          )}
        </div>
      )}

      {/* Facet 5: Processes & Resource Baselines */}
      {activeSubTab === "processes" && (
        <div id="panel-processes" role="tabpanel" aria-labelledby="tab-processes" className="detail-body">
          <h3 className="subcard-title" style={{ marginBottom: "8px" }}>
            Associated Running Processes (Read-Only Telemetry)
          </h3>
          {detail.associated_processes.length > 0 ? (
            <table className="data-table" style={{ marginBottom: "18px" }}>
              <thead>
                <tr>
                  <th>PID / PPID</th>
                  <th>Process</th>
                  <th>Role</th>
                  <th>Match Strategy</th>
                  <th>RSS Memory</th>
                  <th>CPU %</th>
                  <th>Sanitized Command</th>
                </tr>
              </thead>
              <tbody>
                {detail.associated_processes.map((proc) => (
                  <tr key={proc.association_id}>
                    <td className="mono-text">{proc.pid} / {proc.ppid}</td>
                    <td>{proc.process_name}</td>
                    <td><span className="badge badge-sandboxed">{proc.process_role}</span></td>
                    <td>{proc.match_strategy} ({Math.round(proc.confidence_score * 100)}%)</td>
                    <td className="mono-text">{formatBytes(proc.memory_rss_bytes)}</td>
                    <td className="mono-text">{proc.cpu_percent.toFixed(1)}%</td>
                    <td className="mono-text">{sanitizePathForDisplay(proc.command_line_sanitized)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)", marginBottom: "16px" }}>
              No active processes currently associated with this application.
            </p>
          )}

          <h3 className="subcard-title" style={{ marginBottom: "8px" }}>
            Empirical Resource-Use Baselines
          </h3>
          {detail.resource_baselines.length > 0 ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Execution State</th>
                  <th>Samples</th>
                  <th>Avg RSS</th>
                  <th>Peak RSS</th>
                  <th>Avg CPU %</th>
                  <th>Peak CPU %</th>
                  <th>Avg Procs / Threads</th>
                </tr>
              </thead>
              <tbody>
                {detail.resource_baselines.map((rb) => (
                  <tr key={rb.baseline_id}>
                    <td><span className="badge badge-verified">{rb.execution_state}</span></td>
                    <td className="mono-text">{rb.sample_count}</td>
                    <td className="mono-text">{formatBytes(rb.avg_memory_rss_bytes)}</td>
                    <td className="mono-text">{formatBytes(rb.peak_memory_rss_bytes)}</td>
                    <td className="mono-text">{rb.avg_cpu_percent.toFixed(1)}%</td>
                    <td className="mono-text">{rb.peak_cpu_percent.toFixed(1)}%</td>
                    <td className="mono-text">
                      {rb.avg_process_count} / {rb.avg_thread_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)" }}>No statistical resource baselines recorded yet.</p>
          )}
        </div>
      )}

      {/* Facet 6: Observed Behaviour & Deviations */}
      {activeSubTab === "behaviour" && (
        <div id="panel-behaviour" role="tabpanel" aria-labelledby="tab-behaviour" className="detail-body">
          <div className="subcard" style={{ marginBottom: "14px" }}>
            <h3 className="subcard-title">Multi-Facet Behavioural Baseline Record</h3>
            {detail.behaviour_baseline ? (
              <dl className="kv-list">
                <div>
                  <dt>Lifecycle State</dt>
                  <dd><span className="badge badge-verified">{detail.behaviour_baseline.lifecycle_state}</span></dd>
                </div>
                <div>
                  <dt>Confidence &amp; Samples</dt>
                  <dd>
                    {formatConfidence(detail.behaviour_baseline.confidence_score)} across{" "}
                    {detail.behaviour_baseline.sample_count} samples
                  </dd>
                </div>
                <div>
                  <dt>Network Scope &amp; Ports</dt>
                  <dd>
                    {detail.behaviour_baseline.network.network_scope} · Ports:{" "}
                    {detail.behaviour_baseline.network.standard_ports.length > 0
                      ? detail.behaviour_baseline.network.standard_ports.join(", ")
                      : "None"}
                  </dd>
                </div>
                <div>
                  <dt>Spawning Envelope</dt>
                  <dd>
                    Shells: {detail.behaviour_baseline.spawning.spawns_interactive_shells ? "Allowed" : "Unexpected"} ·
                    Interpreters: {detail.behaviour_baseline.spawning.spawns_interpreters ? "Allowed" : "Unexpected"} ·
                    Expected Children:{" "}
                    {detail.behaviour_baseline.spawning.expected_child_binaries.join(", ") || "None"}
                  </dd>
                </div>
                <div>
                  <dt>Allowed Write Roots</dt>
                  <dd className="mono-text">
                    {detail.behaviour_baseline.filesystem.allowed_write_locations
                      .map((p) => sanitizePathForDisplay(p))
                      .join(", ") || "None"}
                  </dd>
                </div>
                <div>
                  <dt>Behaviour Fingerprint (SHA-256)</dt>
                  <dd className="mono-text">{detail.behaviour_baseline.behavior_fingerprint}</dd>
                </div>
              </dl>
            ) : (
              <p style={{ color: "var(--text-secondary)" }}>No behaviour baseline established yet.</p>
            )}
          </div>

          <h3 className="subcard-title" style={{ marginBottom: "8px" }}>
            Observed Behavioural Deviations (Non-Blocking Triage — INV-DEV-01)
          </h3>
          {detail.deviations.length > 0 ? (
            <table className="data-table">
              <thead>
                <tr>
                  <th>Classification</th>
                  <th>Category</th>
                  <th>Observed Value</th>
                  <th>Baseline Expectation</th>
                  <th>Anomaly Score</th>
                  <th>Explanation &amp; Policy</th>
                </tr>
              </thead>
              <tbody>
                {detail.deviations.map((dev) => {
                  const badge = formatDeviationBadge(
                    dev.severity,
                    dev.verdict,
                    dev.is_benign_adaptation_candidate
                  );
                  return (
                    <tr key={dev.deviation_id}>
                      <td><span className={`badge ${badge.variant}`}>{badge.label}</span></td>
                      <td>{dev.category}</td>
                      <td className="mono-text">{sanitizePathForDisplay(dev.observed_value)}</td>
                      <td className="mono-text">{dev.baseline_expectation}</td>
                      <td className="mono-text">{dev.anomaly_score.toFixed(2)}</td>
                      <td>
                        <div>{dev.explanation}</div>
                        <div style={{ fontSize: "11px", color: "var(--text-secondary)", marginTop: "3px" }}>
                          {badge.blockingNotice}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : (
            <p style={{ color: "var(--text-secondary)" }}>
              No behavioural deviations recorded. Note (SC-03): Zero deviations does not prove safety.
            </p>
          )}
        </div>
      )}

      {/* Facet 7: User Tags & History */}
      {activeSubTab === "history" && (
        <div id="panel-history" role="tabpanel" aria-labelledby="tab-history" className="detail-body">
          <div className="subcard" style={{ marginBottom: "14px" }}>
            <h3 className="subcard-title">User-Approved Tags &amp; Workflow Contexts</h3>
            {detail.user_tags.length > 0 ? (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Tag</th>
                    <th>Domain</th>
                    <th>Approval State</th>
                    <th>Actor</th>
                    <th>Justification</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.user_tags.map((tag) => (
                    <tr key={tag.tag_id}>
                      <td className="mono-text">{tag.tag_name}</td>
                      <td>{tag.tag_domain}</td>
                      <td>
                        <span
                          className={`badge ${
                            tag.approval_state === "USER_CREATED" || tag.approval_state === "USER_APPROVED"
                              ? "badge-verified"
                              : tag.approval_state === "REJECTED"
                              ? "badge-quarantine"
                              : "badge-pending"
                          }`}
                        >
                          {tag.approval_state}
                        </span>
                      </td>
                      <td>{tag.actor}</td>
                      <td>{tag.justification}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p style={{ color: "var(--text-secondary)" }}>No user-approved application tags assigned.</p>
            )}
          </div>

          <div className="dashboard-grid">
            <div className="subcard">
              <h3 className="subcard-title">Version Transition History</h3>
              {detail.version_history.length > 0 ? (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Transition</th>
                      <th>Type</th>
                      <th>Update Manager</th>
                      <th>Downgrade Check</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.version_history.map((vh) => (
                      <tr key={vh.version_history_id}>
                        <td className="mono-text">
                          {vh.previous_version} → {vh.new_version}
                        </td>
                        <td>{vh.transition_type}</td>
                        <td>{vh.update_manager}</td>
                        <td>
                          {vh.is_downgrade ? (
                            <span className="badge badge-quarantine">DOWNGRADE: {vh.downgrade_reason}</span>
                          ) : (
                            <span className="badge badge-verified">Normal</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p style={{ color: "var(--text-secondary)" }}>No version transitions recorded.</p>
              )}
            </div>

            <div className="subcard">
              <h3 className="subcard-title">Ownership Audit History</h3>
              {detail.ownership_history.length > 0 ? (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Change</th>
                      <th>Actor</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.ownership_history.map((oh) => (
                      <tr key={oh.history_id}>
                        <td className="mono-text">
                          {oh.previous_ownership} → {oh.new_ownership}
                        </td>
                        <td>{oh.actor}</td>
                        <td>{oh.transition_reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p style={{ color: "var(--text-secondary)" }}>No ownership reclassifications recorded.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
};

export default ApplicationProfileDetailPanel;
