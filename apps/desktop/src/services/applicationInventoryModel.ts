/**
 * SYSTEM MIND X - Pure Application Inventory & Profile UI View-Model Engine (Day 106)
 *
 * Implements deterministic filtering, sorting, formatting, state machine derivation,
 * ownership sovereignty badges (SC-02), universal Scan != Safe guards (SC-03),
 * and defense-in-depth non-surveillance privacy sanitization (SC-04).
 *
 * Compatible with Node 22 native TypeScript execution (`--experimental-strip-types`).
 */

import type {
  ApiErrorDetail,
  ApplicationDetailFacetTab,
  ApplicationInventoryFilterState,
  ApplicationInventoryMetrics,
  ApplicationProfileDetail,
  ApplicationProfileQueryParams,
  ApplicationProfileSummary,
  ApplicationSortDirection,
  ApplicationSortField,
  ComponentOwnership,
  InventoryUiViewState,
  UsagePrivacyMode,
} from "../types/api.ts";

export interface DetailTabDefinition {
  id: ApplicationDetailFacetTab;
  label: string;
  description: string;
}

export const APPLICATION_DETAIL_TABS: readonly DetailTabDefinition[] = [
  {
    id: "overview",
    label: "Overview & Purpose",
    description: "Identity, publisher signing provenance, ownership boundary, and purpose evidence",
  },
  {
    id: "permissions",
    label: "Permissions & Entitlements",
    description: "Declared Mach-O entitlements, Info.plist privacy descriptions, and sandbox state",
  },
  {
    id: "dependencies",
    label: "Dependencies",
    description: "Declared load commands and observed dynamic libraries with ABI protection",
  },
  {
    id: "footprint",
    label: "Directories & Footprint",
    description: "Bundles, support folders, containers, and disk counts within SC-04 boundary",
  },
  {
    id: "processes",
    label: "Processes & Baselines",
    description: "Associated PIDs, process roles, and statistical CPU/memory baselines",
  },
  {
    id: "behaviour",
    label: "Behaviour & Deviations",
    description: "Observed behaviour fingerprint and non-blocking anomaly triage",
  },
  {
    id: "history",
    label: "Tags & Audit History",
    description: "User-approved workflow tags, ownership transitions, and version changes",
  },
];

export const DEFAULT_INVENTORY_FILTER: ApplicationInventoryFilterState = {
  search: "",
  ownership: "ALL",
  signature_status: "ALL",
  has_deviations_only: false,
  protected_only: false,
  sort_field: "display_name",
  sort_direction: "asc",
  limit: 25,
  offset: 0,
};

const PERSONAL_FOLDER_SEGMENTS = [
  "documents",
  "desktop",
  "downloads",
  "pictures",
  "movies",
  "music",
  ".ssh",
  ".aws",
  ".gnupg",
  ".kube",
];

const PERSONAL_DOC_EXTENSIONS = [
  ".docx",
  ".doc",
  ".pdf",
  ".pages",
  ".xlsx",
  ".xls",
  ".pptx",
  ".ppt",
  ".numbers",
  ".key",
  ".txt",
  ".rtf",
];

/**
 * Defense-in-depth client check (SC-04): Detects paths inside private user folders or document formats.
 */
export function isPersonalSurveillancePath(rawPath: string): boolean {
  if (!rawPath) {
    return false;
  }
  const norm = rawPath.trim().replace(/\\/g, "/").toLowerCase();

  for (const ext of PERSONAL_DOC_EXTENSIONS) {
    if (norm.endsWith(ext)) {
      return true;
    }
  }

  for (const folder of PERSONAL_FOLDER_SEGMENTS) {
    if (
      norm === `~/${folder}` ||
      norm.startsWith(`~/${folder}/`) ||
      new RegExp(`^/(?:users|home)/[^/]+/${folder.replace(".", "\\.")}(?:/.*)?$`).test(norm)
    ) {
      return true;
    }
  }

  return false;
}

/**
 * Redacts private personal paths if an untrusted payload ever surfaced one (SC-04).
 */
export function sanitizePathForDisplay(rawPath: string): string {
  if (!rawPath) {
    return "N/A";
  }
  if (isPersonalSurveillancePath(rawPath)) {
    return "[REDACTED_USER_PRIVACY_PATH (SC-04)]";
  }
  return rawPath;
}

export interface SovereigntyDisplayInfo {
  ownership: ComponentOwnership;
  badgeLabel: string;
  badgeVariant: "badge-pending" | "badge-sandboxed" | "badge-verified";
  isProtected: boolean;
  autonomousUpdatesPermitted: boolean;
  autonomousBlockingPermitted: false;
  policySummary: string;
}

/**
 * Derives deterministic component ownership protection and sovereignty rules (SC-02 / INV-API-03).
 */
export function evaluateSovereigntyDisplay(ownership: ComponentOwnership): SovereigntyDisplayInfo {
  if (ownership === "USER_MANAGED") {
    return {
      ownership,
      badgeLabel: "USER_MANAGED (Protected)",
      badgeVariant: "badge-pending",
      isProtected: true,
      autonomousUpdatesPermitted: false,
      autonomousBlockingPermitted: false,
      policySummary:
        "Strictly excluded from autonomous updates and blocking (SC-02). Only user-initiated actions permitted.",
    };
  }
  if (ownership === "VENDOR_MANAGED") {
    return {
      ownership,
      badgeLabel: "VENDOR_MANAGED (Protected)",
      badgeVariant: "badge-sandboxed",
      isProtected: true,
      autonomousUpdatesPermitted: false,
      autonomousBlockingPermitted: false,
      policySummary:
        "Vendor software channel; advisory only with explicit confirmation and strictly excluded from autonomous kill/blocking.",
    };
  }
  return {
    ownership: "SYSTEM_MANAGED",
    badgeLabel: "SYSTEM_MANAGED",
    badgeVariant: "badge-verified",
    isProtected: false,
    autonomousUpdatesPermitted: false,
    autonomousBlockingPermitted: false,
    policySummary:
      "Core OS component governed by deterministic policy rules and SIP/Gatekeeper; read-only inspection active.",
  };
}

export interface ScanNotSafeNotice {
  scanProvesSafe: false;
  invariantViolationDetected: boolean;
  headline: string;
  explanation: string;
}

/**
 * Enforces universal Scan != Safe invariant across UI surfaces (SC-03 / INV-UI-02).
 */
export function evaluateScanNotSafeNotice(wireScanProvesSafe: unknown): ScanNotSafeNotice {
  const violation = wireScanProvesSafe !== false;
  return {
    scanProvesSafe: false,
    invariantViolationDetected: violation,
    headline: violation
      ? "Charter Invariant SC-03 Override Active (scan_proves_safe = false)"
      : "Zero-Trust Observation Boundary (scan_proves_safe = false)",
    explanation: violation
      ? "Received non-false scan_proves_safe flag from upstream payload; UI enforced SC-03 override to FALSE. No scan or metadata check proves software is safe."
      : "Code signing, notarization, and absence of behavioral deviations record structural and empirical provenance — never a guarantee of safety or benignity.",
  };
}

export interface SignatureProvenanceBadge {
  label: string;
  variant: "badge-sandboxed" | "badge-verified" | "badge-pending" | "badge-quarantine";
  caveat: string;
}

/**
 * Formats cryptographic signing metadata without ever claiming a binary is "Safe" (SC-03).
 */
export function formatSignatureProvenance(
  signatureStatus: string,
  signingAuthority: string
): SignatureProvenanceBadge {
  const normStatus = (signatureStatus || "UNKNOWN").toUpperCase();
  const normAuth = (signingAuthority || "UNKNOWN").toUpperCase();

  if (normStatus === "NOTARIZED") {
    return {
      label: `NOTARIZED (${normAuth})`,
      variant: "badge-verified",
      caveat: "Apple notarization verified origin; does NOT prove runtime safety (SC-03).",
    };
  }
  if (normStatus === "SIGNED_VALID" || normStatus === "SIGNED") {
    return {
      label: `SIGNED (${normAuth})`,
      variant: "badge-sandboxed",
      caveat: "Valid signature on disk; subject to baseline & sandbox policies.",
    };
  }
  if (normStatus === "ADHOC" || normStatus === "SELF_SIGNED") {
    return {
      label: `${normStatus}`,
      variant: "badge-pending",
      caveat: "Ad-hoc or self-signed binary without verified notarization chain.",
    };
  }
  return {
    label: normStatus,
    variant: "badge-quarantine",
    caveat: "Unsigned or unverified signature metadata; treat provenance as unconfirmed.",
  };
}

export interface DeviationBadgeInfo {
  label: string;
  variant: "badge-quarantine" | "badge-pending" | "badge-sandboxed";
  blockingNotice: string;
}

/**
 * Distinguishes benign evolutionary software adaptation from drift or anomalies without blocking (INV-DEV-01).
 */
export function formatDeviationBadge(
  severity: string,
  verdict: string,
  isBenignCandidate: boolean
): DeviationBadgeInfo {
  const v = (verdict || "").toUpperCase();
  const s = (severity || "INFO").toUpperCase();

  if (v === "SUSPICIOUS_ANOMALY" || s === "CRITICAL" || s === "HIGH") {
    return {
      label: `${s} · ${v || "ANOMALY"}`,
      variant: "badge-quarantine",
      blockingNotice: "Surface Alert Only — Autonomous Blocking Disabled (INV-DEV-01)",
    };
  }
  if (v === "UNUSUAL_DRIFT" || s === "MEDIUM") {
    return {
      label: `${s} · ${v || "DRIFT"}`,
      variant: "badge-pending",
      blockingNotice: isBenignCandidate
        ? "Possible benign adaptation — operator review only"
        : "Unusual drift — non-blocking observation",
    };
  }
  return {
    label: `${s} · ${v || "BENIGN_EXPANSION"}`,
    variant: "badge-sandboxed",
    blockingNotice: "Benign evolutionary expansion candidate — non-disruptive",
  };
}

/**
 * Formats byte counts deterministically for directory footprints and RSS baselines.
 */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "0 B";
  }
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  const formatted = unitIdx === 0 ? String(Math.round(value)) : value.toFixed(1);
  return `${formatted} ${units[unitIdx]}`;
}

/**
 * Formats 0.0-1.0 confidence scores as readable percentage + confidence tier.
 */
export function formatConfidence(score: number): string {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(score) ? score : 0));
  const pct = Math.round(clamped * 100);
  const band = pct >= 80 ? "HIGH" : pct >= 50 ? "MODERATE" : "LOW";
  return `${pct}% (${band})`;
}

/**
 * Converts UI filter state into wire query parameters for SystemMindApiClient.
 */
export function buildProfileQueryParams(
  filter: ApplicationInventoryFilterState,
  mock = false
): ApplicationProfileQueryParams {
  return {
    ownership: filter.ownership === "ALL" ? undefined : filter.ownership,
    signature_status: filter.signature_status === "ALL" ? undefined : filter.signature_status,
    search: filter.search.trim() ? filter.search.trim() : undefined,
    has_deviations_only: filter.has_deviations_only || undefined,
    protected_only: filter.protected_only || undefined,
    limit: filter.limit,
    offset: filter.offset,
    mock: mock || undefined,
  };
}

/**
 * Applies client-side filtering deterministically (useful for cached mock preview or instant narrowing).
 */
export function filterProfilesLocally(
  items: readonly ApplicationProfileSummary[],
  filter: ApplicationInventoryFilterState
): ApplicationProfileSummary[] {
  const needle = filter.search.trim().toLowerCase();

  return items.filter((item) => {
    if (filter.ownership !== "ALL" && item.ownership !== filter.ownership) {
      return false;
    }
    if (filter.signature_status !== "ALL" && item.signature_status !== filter.signature_status) {
      return false;
    }
    if (filter.has_deviations_only && item.total_deviations <= 0) {
      return false;
    }
    if (filter.protected_only && !item.is_user_managed_protected) {
      return false;
    }
    if (needle) {
      const hay = [
        item.display_name,
        item.app_id,
        item.bundle_id || "",
        item.publisher_name,
        item.primary_purpose || "",
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(needle)) {
        return false;
      }
    }
    return true;
  });
}

/**
 * Deterministic immutable sort across supported table columns.
 */
export function sortProfiles(
  items: readonly ApplicationProfileSummary[],
  field: ApplicationSortField,
  direction: ApplicationSortDirection
): ApplicationProfileSummary[] {
  const mul = direction === "asc" ? 1 : -1;
  return [...items].sort((a, b) => {
    let cmp = 0;
    if (field === "display_name") {
      cmp = a.display_name.localeCompare(b.display_name);
    } else if (field === "ownership") {
      cmp = a.ownership.localeCompare(b.ownership);
    } else {
      cmp = Number(a[field] ?? 0) - Number(b[field] ?? 0);
    }
    if (cmp === 0) {
      return a.app_id.localeCompare(b.app_id);
    }
    return cmp * mul;
  });
}

export interface InventoryUiStateInput {
  loading: boolean;
  error: ApiErrorDetail | null;
  profilesCount: number;
  metricsTotal: number | null;
  isMockMode: boolean;
}

/**
 * Explicit UI state machine preventing silent fake success states (INV-UI-06).
 */
export function deriveInventoryUiState(input: InventoryUiStateInput): InventoryUiViewState {
  if (input.loading) {
    return "LOADING";
  }
  if (input.error) {
    if (input.error.code === "E7001") {
      return "OFFLINE";
    }
    if (input.error.code === "E7002") {
      return "UNSUPPORTED_HOST";
    }
    return "ERROR";
  }
  if (input.profilesCount === 0 && (input.metricsTotal === null || input.metricsTotal === 0)) {
    return "EMPTY";
  }
  if (input.profilesCount === 0) {
    return "EMPTY";
  }
  return "READY";
}

/**
 * Builds sanitized, charter-compliant JSON payload for operator export (no raw host shell actions).
 */
export function serializeDetailExportPayload(detail: ApplicationProfileDetail): string {
  const safePayload = {
    exported_by: "@system-mind/desktop",
    scan_proves_safe: false,
    is_autonomous_blocking_allowed: false,
    privacy_boundary_validated: true,
    ...detail,
    install_path: sanitizePathForDisplay(detail.install_path),
    executable_path: sanitizePathForDisplay(detail.executable_path),
    scan_proves_safe_enforced: false,
  };
  return JSON.stringify(safePayload, null, 2);
}

export interface PrivacyModeOption {
  value: UsagePrivacyMode;
  label: string;
  summary: string;
}

export const USAGE_PRIVACY_MODES: readonly PrivacyModeOption[] = [
  {
    value: "BALANCED_PSEUDONYMIZED",
    label: "Balanced (Pseudonymized)",
    summary: "Collects runtime metrics & baselines with /Users/<user> pseudonymized and secrets/personal folders scrubbed.",
  },
  {
    value: "STRICT_MINIMAL",
    label: "Strict Minimal",
    summary: "Strips CLI args, user directories, network peers & window titles; 14-day default retention.",
  },
  {
    value: "AGGREGATE_ONLY",
    label: "Aggregate Only",
    summary: "Retains numerical counts and resource averages only; withholds PIDs, process args & paths.",
  },
  {
    value: "OFF_EXCLUDED",
    label: "Paused / Opted Out",
    summary: "Stops runtime usage collection for this app while preserving structural identity & SC-02 update protection.",
  },
];

export const PROHIBITED_SURVEILLANCE_LABELS: readonly string[] = [
  "Keystroke Logging (Permanently Blocked)",
  "Continuous Screen OCR / Screenshots (Permanently Blocked)",
  "Clipboard Contents (Permanently Blocked)",
  "Browser History & Cookies (Permanently Blocked)",
  "Raw Network Packet Payloads (Permanently Blocked)",
  "Personal Folders & Documents: ~/Documents, ~/Desktop, ~/Downloads, ~/.ssh (Permanently Blocked)",
];

export function formatPrivacyModeBadge(
  mode: string | undefined,
  isPaused?: boolean
): { label: string; variant: string; tooltip: string } {
  const effective = mode || "BALANCED_PSEUDONYMIZED";
  if (isPaused || effective === "OFF_EXCLUDED") {
    return {
      label: "PAUSED (OFF_EXCLUDED)",
      variant: "badge-pending",
      tooltip: "Usage metadata collection is paused; SC-02 ownership protection remains active.",
    };
  }
  if (effective === "STRICT_MINIMAL") {
    return {
      label: "STRICT MINIMAL",
      variant: "badge-sandboxed",
      tooltip: "CLI args, paths, network metadata & window titles stripped.",
    };
  }
  if (effective === "AGGREGATE_ONLY") {
    return {
      label: "AGGREGATE ONLY",
      variant: "badge-sandboxed",
      tooltip: "Only numerical totals and averages retained; PIDs and paths withheld.",
    };
  }
  return {
    label: "BALANCED (PSEUDONYMIZED)",
    variant: "badge-verified",
    tooltip: "Usernames pseudonymized & secrets/personal paths scrubbed via SC-04 filter.",
  };
}
