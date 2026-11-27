/**
 * SYSTEM MIND X - Desktop Frontend Wire Protocol & Architectural Types
 * 
 * Invariants:
 * 1. Strictly conforms to Day 024 API Wire Envelopes (ApiRequest, ApiResponse, ApiErrorDetail).
 * 2. Mirrors the 8-state File Trust lifecycle (SC-03: Scan != Safe).
 * 3. Enforces Component Ownership boundaries (SYSTEM_MANAGED, VENDOR_MANAGED, USER_MANAGED).
 */

export type ApiStatus = "success" | "error" | "pending" | "accepted";

export type BackendConnectionState =
  | "LIVE"
  | "MOCK"
  | "SIMULATED"
  | "DEGRADED"
  | "OFFLINE"
  | "UNSUPPORTED";

export type ErrorCode =
  // E1000..E1999: System & Runtime Failures
  | "E1000" // Internal Error
  | "E1001" // Service Unavailable
  | "E1002" // Timeout
  // E2000..E2999: Authentication, Identity & Permissions
  | "E2001" // Unauthorized
  | "E2002" // Forbidden / Insufficient Privileges
  | "E2003" // Token Expired
  // E3000..E3999: Validation & Envelope Invariants
  | "E3001" // Missing Required Field
  | "E3002" // Invalid Format / Schema Mismatch
  | "E3003" // Missing Mutating Idempotency Key
  // E4000..E4999: Deterministic Policy Engine Violations
  | "E4001" // Policy Denied
  | "E4002" // Boundary Violation
  | "E4003" // Quarantined File Execution Attempt
  // E5000..E5999: Resource & Entity States
  | "E5001" // Resource Not Found
  | "E5002" // Resource Conflict / Stale State
  // E6000..E6999: Concurrency & Idempotency
  | "E6001" // Idempotency Conflict
  | "E6002" // Concurrent Mutation In Progress
  // E7000..E7999: Upstream & OS Platform Failures
  | "E7001" // Upstream Daemon Unreachable
  | "E7002"; // Unsupported OS Capability

/**
 * Inviolable 8-State File Trust Lifecycle.
 * SC-03: A static or AI scan NEVER proves a file is safe.
 */
export type FileTrustState =
  | "UNTRUSTED_UNKNOWN"
  | "QUARANTINED"
  | "STATICALLY_INSPECTED"
  | "SANDBOX_VERIFIED"
  | "USER_ATTESTED"
  | "VENDOR_SIGNED_VERIFIED"
  | "SYSTEM_CORE_IMMUTABLE"
  | "BLOCKED_MALICIOUS"
  // Presentation & lifecycle aliases:
  | "VERIFIED"
  | "SANDBOXED"
  | "BLOCKED"
  | "ALLOWLISTED"
  | "PROVENANCE_PENDING"
  | "SECURITY_REVOKED"
  | "STATIC_ANALYSIS_FAILED";

/**
 * Tripartite Component Ownership Boundary.
 * USER_MANAGED components and project dependencies are outside automatic system updates.
 */
export type ComponentOwnership =
  | "SYSTEM_MANAGED"
  | "VENDOR_MANAGED"
  | "USER_MANAGED";

/**
 * Standard RFC 7807 problem detail envelope.
 */
export interface ApiErrorDetail {
  code: ErrorCode;
  message: string;
  target?: string;
  details?: Record<string, unknown>;
  timestamp: string;
  request_id?: string;
}

/**
 * Unified API Request Envelope.
 * Mutating operations strictly require a unique idempotency_key.
 */
export interface ApiRequest<T = unknown> {
  version: string;
  request_id: string;
  timestamp: string;
  caller_identity: string;
  operation: string;
  payload: T;
  idempotency_key?: string;
}

/**
 * Unified API Response Envelope.
 */
export interface ApiResponse<T = unknown> {
  version: string;
  request_id: string;
  timestamp: string;
  status: ApiStatus;
  mock_mode?: boolean;
  data?: T;
  error?: ApiErrorDetail;
  execution_duration_ms?: number;
}

/**
 * Hardware Telemetry & Sensor State.
 */
export interface SystemSensorMetrics {
  cpu_usage_pct: number;
  memory_used_mb: number;
  memory_total_mb: number;
  active_processes: number;
  quarantined_files_count: number;
  broker_connected: boolean;
  mock_mode: boolean;
  last_sampled: string;
}

/**
 * Digital Twin State Summary.
 */
export interface DigitalTwinSummary {
  node_count: number;
  edge_count: number;
  temporal_epoch: number;
  is_consistent: boolean;
  unresolved_drift: boolean;
}

/**
 * Audit Hash-Chain Ledger Entry.
 */
export interface AuditRecordSummary {
  sequence_id: number;
  timestamp: string;
  actor: string;
  action_name: string;
  status: "AUTHORIZED" | "DENIED" | "EXECUTED" | "FAILED";
  sha256_hash: string;
  previous_hash: string;
}

/**
 * Operator Governance Action Prompt.
 */
export interface GovernanceActionRequest {
  action_id: string;
  action_type: string;
  target_resource: string;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  component_ownership: ComponentOwnership;
  justification: string;
  requires_biometric: boolean;
  status: "PENDING_REVIEW" | "APPROVED" | "REJECTED";
}

/**
 * Lightweight projection of an application profile for tables and grids (Day 105).
 */
export interface ApplicationProfileSummary {
  profile_urn: string;
  app_id: string;
  display_name: string;
  bundle_id: string | null;
  version: string;
  architecture: string;
  ownership: ComponentOwnership;
  app_category: string;
  install_scope: string;
  install_path: string;
  publisher_name: string;
  team_id: string;
  signature_status: string;
  signing_authority: string;
  sandbox_status: string;
  package_source: string;
  is_user_managed_protected: boolean;
  is_excluded_from_autonomous_updates: boolean;
  primary_purpose: string | null;
  purpose_confidence: number;
  permission_count: number;
  dependency_count: number;
  total_footprint_bytes: number;
  active_process_count: number;
  user_tags_count: number;
  total_deviations: number;
  high_critical_deviations: number;
  observed_at: string;
  privacy_mode?: UsagePrivacyMode | string;
  is_collection_paused?: boolean;
  scan_proves_safe: false;
}

/**
 * Aggregated system-wide inventory metrics (Day 105).
 */
export interface ApplicationInventoryMetrics {
  total_profiles: number;
  user_managed_count: number;
  vendor_managed_count: number;
  system_managed_count: number;
  protected_count: number;
  signed_count: number;
  notarized_count: number;
  total_deviations: number;
  apps_with_deviations: number;
  scan_proves_safe: false;
}

export interface ApplicationPublisherInfo {
  publisher_name: string;
  team_id: string;
  signing_authority: string;
  signature_status: string;
  package_source: string;
  sandbox_status: string;
}

export interface OwnershipTransitionRecordDto {
  history_id: string;
  profile_urn: string;
  previous_ownership: ComponentOwnership | string;
  new_ownership: ComponentOwnership | string;
  transition_reason: string;
  actor: string;
  transitioned_at: string;
  scan_proves_safe: false;
}

export interface VersionTransitionRecordDto {
  version_history_id: string;
  profile_urn: string;
  app_id: string;
  previous_version: string;
  new_version: string;
  previous_build_version: string;
  new_build_version: string;
  transition_type: string;
  is_downgrade: boolean;
  downgrade_reason: string;
  update_ownership_tier: ComponentOwnership | string;
  update_manager: string;
  is_autonomous_update_allowed: boolean;
  detected_at: string;
  evidence_source: string;
  scan_proves_safe: false;
}

export interface ApplicationDependencyEntryDto {
  mapping_id: string;
  device_id: string;
  profile_urn: string;
  app_id: string;
  dependency_name: string;
  dependency_path: string;
  resolved_path: string | null;
  dependency_category: string;
  detection_nature: string;
  linkage_type: string;
  is_system_provided: boolean;
  is_user_managed_protected: boolean;
  path_exists: boolean;
  version_compatibility: string;
  mapped_at: string;
  scan_proves_safe: false;
}

export interface ApplicationDependencySummaryDto {
  profile_urn: string;
  app_id: string;
  total_dependency_count: number;
  system_framework_count: number;
  bundled_framework_count: number;
  user_shared_library_count: number;
  package_dependency_count: number;
  declared_count: number;
  observed_count: number;
  missing_dependency_count: number;
  is_user_managed_protected: boolean;
  last_mapped_at: string;
  scan_proves_safe: false;
}

export interface ApplicationDirectoryEntryDto {
  mapping_id: string;
  profile_urn: string;
  app_id: string;
  directory_type: string;
  path: string;
  is_user_level: boolean;
  path_exists: boolean;
  estimated_size_bytes: number;
  file_count: number;
  discovered_at: string;
  scan_proves_safe: false;
}

export interface ApplicationFootprintSummaryDto {
  profile_urn: string;
  app_id: string;
  total_directories_mapped: number;
  existing_directories_count: number;
  total_estimated_size_bytes: number;
  total_file_count: number;
  last_mapped_at: string;
  scan_proves_safe: false;
}

export interface ProcessAssociationRecordDto {
  association_id: string;
  device_id: string;
  pid: number;
  ppid: number;
  process_urn: string;
  process_name: string;
  executable_path: string;
  command_line_sanitized: string;
  profile_urn: string | null;
  app_id: string | null;
  process_role: string;
  match_strategy: string;
  confidence_score: number;
  ownership: string;
  is_user_managed_protected: boolean;
  is_active: boolean;
  memory_rss_bytes: number;
  cpu_percent: number;
  associated_at: string;
  scan_proves_safe: false;
}

export interface ApplicationProcessSummaryDto {
  profile_urn: string;
  app_id: string;
  ownership: string;
  is_user_managed_protected: boolean;
  total_process_count: number;
  main_process_count: number;
  helper_process_count: number;
  worker_process_count: number;
  total_memory_rss_bytes: number;
  total_cpu_percent: number;
  main_pid: number | null;
  last_associated_at: string;
  scan_proves_safe: false;
}

export interface ApplicationResourceBaselineDto {
  baseline_id: string;
  device_id: string;
  profile_urn: string;
  app_id: string;
  execution_state: string;
  sample_count: number;
  observation_window_seconds: number;
  avg_memory_rss_bytes: number;
  peak_memory_rss_bytes: number;
  min_memory_rss_bytes: number;
  avg_memory_vms_bytes: number;
  avg_cpu_percent: number;
  peak_cpu_percent: number;
  avg_process_count: number;
  peak_process_count: number;
  avg_thread_count: number;
  is_user_managed_protected: boolean;
  first_sampled_at: string;
  last_sampled_at: string;
  scan_proves_safe: false;
}

export interface ApplicationPermissionEntryDto {
  entry_id: string;
  profile_urn: string;
  app_id: string;
  permission_type: string;
  identifier: string;
  category: string;
  display_name: string;
  declared_description: string;
  authorization_status: string;
  risk_weight: number;
  is_hardened_runtime_exception: boolean;
  is_user_managed_protected: boolean;
  is_autonomous_mutation_allowed: boolean;
  observed_at: string;
  scan_proves_safe: false;
}

export interface ApplicationPermissionSummaryDto {
  profile_urn: string;
  app_id: string;
  display_name: string;
  ownership: string;
  app_category: string;
  total_entries_count: number;
  entitlements_count: number;
  privacy_descriptions_count: number;
  tcc_authorizations_count: number;
  is_sandboxed: boolean;
  hardened_runtime_exceptions_count: number;
  high_risk_entries_count: number;
  composite_permission_risk_score: number;
  scan_proves_safe: false;
}

export interface PurposeEvidenceLabelDto {
  label_id: string;
  profile_urn: string;
  app_id: string;
  source: string;
  category_indicator: string;
  tag: string;
  description: string;
  confidence_weight: number;
  scan_proves_safe: false;
  observed_at: string;
  provenance_source: string;
}

export interface ApplicationPurposeClassificationDto {
  classification_urn: string;
  profile_urn: string;
  app_id: string;
  primary_purpose: string;
  secondary_purposes: string[];
  confidence_score: number;
  classification_method: string;
  ownership: ComponentOwnership | string;
  is_user_managed_protected: boolean;
  is_autonomous_mutation_allowed: false;
  scan_proves_safe: false;
  privacy_boundary_validated: boolean;
  evidence_count: number;
  evidence_labels: PurposeEvidenceLabelDto[];
  classified_at: string;
  provenance_source: string;
}

export interface ApplicationUserTagDto {
  tag_id: string;
  profile_urn: string;
  app_id: string;
  tag_name: string;
  tag_domain: string;
  approval_state: string;
  actor: string;
  justification: string;
  is_user_managed_protected: boolean;
  is_autonomous_mutation_allowed: false;
  scan_proves_safe: false;
  created_at: string;
  approved_at: string | null;
  provenance_source: string;
  is_active: boolean;
}

export interface ApplicationWorkflowSummaryDto {
  profile_urn: string;
  app_id: string;
  display_name: string;
  ownership: string;
  total_tags_count: number;
  active_tags_count: number;
  proposed_tags_count: number;
  total_workflows_count: number;
  active_tags: string[];
  scan_proves_safe: false;
}

export interface ApplicationBehaviourBaselineDto {
  baseline_id: string;
  device_id: string;
  profile_urn: string;
  app_id: string;
  lifecycle_state: string;
  sample_count: number;
  observation_window_seconds: number;
  confidence_score: number;
  spawning: {
    typical_process_roles: string[];
    max_process_depth: number;
    expected_child_binaries: string[];
    spawns_interactive_shells: boolean;
    spawns_interpreters: boolean;
  };
  network: {
    network_scope: string;
    standard_ports: number[];
    uses_dns: boolean;
    transfers_data: boolean;
  };
  filesystem: {
    allowed_write_locations: string[];
    expected_temporary_dirs: string[];
    monitors_filesystem: boolean;
  };
  execution: {
    lifecycle_type: string;
    typical_session_duration_sec: number;
    clean_exit_rate: number;
  };
  privilege: {
    active_entitlements: string[];
    active_tcc_services: string[];
  };
  behavior_fingerprint: string;
  is_user_managed_protected: boolean;
  is_autonomous_mutation_allowed: false;
  scan_proves_safe: false;
  created_at: string;
  updated_at: string;
  provenance_source: string;
}

export interface BehaviourDeviationRecordDto {
  deviation_id: string;
  profile_urn: string;
  app_id: string;
  category: string;
  severity: string;
  verdict: string;
  observed_value: string;
  baseline_expectation: string;
  anomaly_score: number;
  is_benign_adaptation_candidate: boolean;
  is_user_managed_protected: boolean;
  is_autonomous_blocking_allowed: false;
  scan_proves_safe: false;
  detected_at: string;
  explanation: string;
}

/**
 * 360-degree aggregated application profile combining all 11 profiling facets (Day 105/106).
 */
export interface ApplicationProfileDetail {
  profile: Record<string, unknown>;
  profile_urn: string;
  app_id: string;
  display_name: string;
  bundle_id: string | null;
  version: string;
  ownership: ComponentOwnership;
  app_category: string;
  install_path: string;
  executable_path: string;
  publisher: ApplicationPublisherInfo;
  ownership_history: OwnershipTransitionRecordDto[];
  version_history: VersionTransitionRecordDto[];
  dependencies: ApplicationDependencyEntryDto[];
  dependency_summary: ApplicationDependencySummaryDto | null;
  directory_mappings: ApplicationDirectoryEntryDto[];
  footprint_summary: ApplicationFootprintSummaryDto | null;
  associated_processes: ProcessAssociationRecordDto[];
  process_summary: ApplicationProcessSummaryDto | null;
  resource_baselines: ApplicationResourceBaselineDto[];
  permissions: ApplicationPermissionEntryDto[];
  permission_summary: ApplicationPermissionSummaryDto | null;
  purpose: ApplicationPurposeClassificationDto | null;
  user_tags: ApplicationUserTagDto[];
  workflow_summary: ApplicationWorkflowSummaryDto | null;
  behaviour_baseline: ApplicationBehaviourBaselineDto | null;
  behaviour_summary: Record<string, unknown>;
  deviations: BehaviourDeviationRecordDto[];
  deviation_summary: Record<string, unknown>;
  is_user_managed_protected: boolean;
  is_autonomous_blocking_allowed: false;
  scan_proves_safe: false;
  privacy_boundary_validated: boolean;
  privacy_posture?: {
    privacy_mode: UsagePrivacyMode | string;
    is_collection_paused: boolean;
    consent_granted: boolean;
    retention_days: number;
    platform_status: PlatformPrivacyCapabilityStatus | string;
    fields_stripped: string[];
    redaction_audit: Record<string, unknown>;
    is_permanently_prohibited_surveillance: boolean;
    scan_proves_safe: false;
  } | null;
}

export type UsagePrivacyMode =
  | "OFF_EXCLUDED"
  | "AGGREGATE_ONLY"
  | "STRICT_MINIMAL"
  | "BALANCED_PSEUDONYMIZED";

export type PlatformPrivacyCapabilityStatus =
  | "SUPPORTED"
  | "PARTIAL"
  | "DENIED_TCC"
  | "UNSUPPORTED";

export interface UsagePrivacyPolicyDto {
  policy_id: string;
  device_id: string;
  scope: "GLOBAL" | "APP";
  app_id: string;
  profile_urn: string | null;
  privacy_mode: UsagePrivacyMode;
  is_collection_paused: boolean;
  collect_process_telemetry: boolean;
  collect_command_line_args: boolean;
  collect_resource_baselines: boolean;
  collect_behaviour_observations: boolean;
  collect_network_metadata: boolean;
  retain_raw_paths: boolean;
  strip_window_titles: boolean;
  pseudonymize_usernames: boolean;
  retention_days: number;
  consent_granted: boolean;
  is_user_managed_protected: boolean;
  is_autonomous_blocking_allowed: false;
  is_permanently_prohibited_surveillance: boolean;
  updated_by: string;
  reason: string;
  created_at: string;
  updated_at: string;
  scan_proves_safe: false;
}

export interface UsagePrivacySummaryDto {
  device_id: string;
  global_mode: UsagePrivacyMode;
  global_retention_days: number;
  total_profiles: number;
  excluded_apps_count: number;
  aggregate_only_apps_count: number;
  strict_minimal_apps_count: number;
  balanced_apps_count: number;
  custom_overrides_count: number;
  total_redactions_recorded: number;
  total_purged_records: number;
  platform_status: PlatformPrivacyCapabilityStatus;
  prohibited_categories: string[];
  scan_proves_safe: false;
}

export interface UsagePrivacyAuditEventDto {
  event_id: string;
  device_id: string;
  app_id: string;
  profile_urn: string | null;
  action_type: string;
  privacy_mode: UsagePrivacyMode;
  sanitized_usernames_count: number;
  sanitized_paths_count: number;
  sanitized_metadata_count: number;
  redacted_secrets_count: number;
  purged_records_count: number;
  details: Record<string, unknown>;
  actor: string;
  idempotency_key: string | null;
  recorded_at: string;
  scan_proves_safe: false;
}

export interface UsageMetadataPurgeResultDto {
  app_id: string;
  device_id: string;
  deleted_processes: number;
  deleted_resource_baselines: number;
  deleted_behaviour_baselines: number;
  deleted_deviations: number;
  total_deleted: number;
  structural_profile_preserved: boolean;
  ownership_protection_preserved: boolean;
  purged_at: string;
  scan_proves_safe: false;
}

export interface UsagePrivacyStateResponse {
  summary: UsagePrivacySummaryDto;
  policy: UsagePrivacyPolicyDto;
  policies: UsagePrivacyPolicyDto[];
  recent_events: UsagePrivacyAuditEventDto[];
  prohibited_categories: string[];
  platform_status: PlatformPrivacyCapabilityStatus;
  scan_proves_safe: false;
}

export interface UsagePrivacyUpdatePayload {
  action: "update_policy" | "purge_usage_metadata";
  app_id?: string;
  device_id?: string;
  privacy_mode?: UsagePrivacyMode;
  retention_days?: number;
  reason?: string;
}

/**
 * Query parameters for listing application profiles (Day 105/106).
 */
export interface ApplicationProfileQueryParams {
  device_id?: string;
  ownership?: ComponentOwnership | "";
  category?: string;
  purpose?: string;
  signature_status?: string;
  search?: string;
  has_deviations_only?: boolean;
  protected_only?: boolean;
  limit?: number;
  offset?: number;
  mock?: boolean;
}

export type ApplicationSortField =
  | "display_name"
  | "ownership"
  | "total_footprint_bytes"
  | "dependency_count"
  | "permission_count"
  | "active_process_count"
  | "total_deviations";

export type ApplicationSortDirection = "asc" | "desc";

export interface ApplicationInventoryFilterState {
  search: string;
  ownership: ComponentOwnership | "ALL";
  signature_status: string;
  has_deviations_only: boolean;
  protected_only: boolean;
  sort_field: ApplicationSortField;
  sort_direction: ApplicationSortDirection;
  limit: number;
  offset: number;
}

export type ApplicationDetailFacetTab =
  | "overview"
  | "permissions"
  | "dependencies"
  | "footprint"
  | "processes"
  | "behaviour"
  | "history";

export type InventoryUiViewState =
  | "LOADING"
  | "OFFLINE"
  | "ERROR"
  | "UNSUPPORTED_HOST"
  | "EMPTY"
  | "READY";

/**
 * Paginated application profile list response (Day 105).
 */
export interface ApplicationProfileQueryResponse {
  total_count: number;
  limit: number;
  offset: number;
  items: ApplicationProfileSummary[];
  metrics: ApplicationInventoryMetrics;
  scan_proves_safe: false;
  duration_ms: number;
}
