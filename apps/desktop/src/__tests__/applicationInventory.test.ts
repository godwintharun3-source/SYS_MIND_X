import { describe, it } from "node:test";
import assert from "node:assert";
import {
  APPLICATION_DETAIL_TABS,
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
  formatDeviationBadge,
  formatPrivacyModeBadge,
  formatSignatureProvenance,
  isPersonalSurveillancePath,
  sanitizePathForDisplay,
  serializeDetailExportPayload,
  sortProfiles,
} from "../services/applicationInventoryModel.ts";
import {
  MOCK_APPLICATION_METRICS,
  MOCK_APPLICATION_SUMMARIES,
  MOCK_USAGE_PRIVACY_STATE,
  getMockApplicationDetail,
} from "../services/mockCatalog.ts";
import { SystemMindApiClient } from "../services/client.ts";

describe("Application Inventory & Profile UI Model (Day 106)", () => {
  it("exposes all 7 inspection facet tabs and safe default filter", () => {
    assert.strictEqual(APPLICATION_DETAIL_TABS.length, 7);
    const ids = APPLICATION_DETAIL_TABS.map((t) => t.id);
    assert.deepStrictEqual(ids, [
      "overview",
      "permissions",
      "dependencies",
      "footprint",
      "processes",
      "behaviour",
      "history",
    ]);
    assert.strictEqual(DEFAULT_INVENTORY_FILTER.ownership, "ALL");
    assert.strictEqual(DEFAULT_INVENTORY_FILTER.limit, 25);
  });

  it("enforces SC-04 non-surveillance path redaction", () => {
    assert.strictEqual(isPersonalSurveillancePath("/Users/alice/Documents/tax.pdf"), true);
    assert.strictEqual(isPersonalSurveillancePath("~/Desktop/secrets.docx"), true);
    assert.strictEqual(isPersonalSurveillancePath("/Users/bob/.ssh/id_ed25519"), true);
    assert.strictEqual(isPersonalSurveillancePath("/Applications/Visual Studio Code.app"), false);
    assert.strictEqual(isPersonalSurveillancePath("~/Library/Caches/com.microsoft.VSCode"), false);

    assert.ok(
      sanitizePathForDisplay("/Users/alice/Downloads/invoice.pages").includes("REDACTED_USER_PRIVACY_PATH")
    );
    assert.strictEqual(
      sanitizePathForDisplay("/Applications/Visual Studio Code.app"),
      "/Applications/Visual Studio Code.app"
    );
  });

  it("enforces SC-02 component ownership sovereignty rules", () => {
    const userSov = evaluateSovereigntyDisplay("USER_MANAGED");
    assert.strictEqual(userSov.isProtected, true);
    assert.strictEqual(userSov.autonomousUpdatesPermitted, false);
    assert.strictEqual(userSov.autonomousBlockingPermitted, false);

    const vendorSov = evaluateSovereigntyDisplay("VENDOR_MANAGED");
    assert.strictEqual(vendorSov.isProtected, true);
    assert.strictEqual(vendorSov.autonomousUpdatesPermitted, false);

    const sysSov = evaluateSovereigntyDisplay("SYSTEM_MANAGED");
    assert.strictEqual(sysSov.isProtected, false);
    assert.strictEqual(sysSov.autonomousBlockingPermitted, false);
  });

  it("enforces SC-03 Scan != Safe invariant even on corrupted wire payloads", () => {
    const nominal = evaluateScanNotSafeNotice(false);
    assert.strictEqual(nominal.scanProvesSafe, false);
    assert.strictEqual(nominal.invariantViolationDetected, false);

    const tampered = evaluateScanNotSafeNotice(true);
    assert.strictEqual(tampered.scanProvesSafe, false);
    assert.strictEqual(tampered.invariantViolationDetected, true);
    assert.ok(tampered.headline.includes("SC-03 Override"));
  });

  it("formats signature provenance without false safety promises", () => {
    const notarized = formatSignatureProvenance("NOTARIZED", "DEVELOPER_ID");
    assert.ok(notarized.label.includes("NOTARIZED"));
    assert.ok(notarized.caveat.includes("does NOT prove runtime safety"));

    const unsigned = formatSignatureProvenance("UNSIGNED", "NONE");
    assert.strictEqual(unsigned.variant, "badge-quarantine");
  });

  it("distinguishes benign adaptations from suspicious anomalies cleanly", () => {
    const benign = formatDeviationBadge("LOW", "BENIGN_EXPANSION", true);
    assert.strictEqual(benign.variant, "badge-sandboxed");
    assert.ok(benign.blockingNotice.includes("non-disruptive"));

    const suspicious = formatDeviationBadge("CRITICAL", "SUSPICIOUS_ANOMALY", false);
    assert.strictEqual(suspicious.variant, "badge-quarantine");
    assert.ok(suspicious.blockingNotice.includes("Autonomous Blocking Disabled"));
  });

  it("filters and sorts profile summaries deterministically", () => {
    assert.strictEqual(MOCK_APPLICATION_METRICS.total_profiles, MOCK_APPLICATION_SUMMARIES.length);
    assert.strictEqual(MOCK_APPLICATION_METRICS.scan_proves_safe, false);

    const userApps = filterProfilesLocally(MOCK_APPLICATION_SUMMARIES, {
      ...DEFAULT_INVENTORY_FILTER,
      ownership: "USER_MANAGED",
    });
    assert.strictEqual(userApps.length, 2);
    assert.ok(userApps.every((a) => a.is_user_managed_protected));

    const devFiltered = filterProfilesLocally(MOCK_APPLICATION_SUMMARIES, {
      ...DEFAULT_INVENTORY_FILTER,
      has_deviations_only: true,
      search: "calc",
    });
    assert.strictEqual(devFiltered.length, 1);
    assert.strictEqual(devFiltered[0].app_id, "com.apple.calculator");

    const sortedDesc = sortProfiles(MOCK_APPLICATION_SUMMARIES, "total_footprint_bytes", "desc");
    assert.ok(sortedDesc[0].total_footprint_bytes >= sortedDesc[sortedDesc.length - 1].total_footprint_bytes);
  });

  it("builds query parameters and derives explicit offline/error/ready states", () => {
    const qp = buildProfileQueryParams(
      {
        ...DEFAULT_INVENTORY_FILTER,
        ownership: "USER_MANAGED",
        protected_only: true,
        search: "Code",
      },
      true
    );
    assert.strictEqual(qp.ownership, "USER_MANAGED");
    assert.strictEqual(qp.protected_only, true);
    assert.strictEqual(qp.search, "Code");
    assert.strictEqual(qp.mock, true);

    assert.strictEqual(
      deriveInventoryUiState({ loading: true, error: null, profilesCount: 0, metricsTotal: null, isMockMode: false }),
      "LOADING"
    );
    assert.strictEqual(
      deriveInventoryUiState({
        loading: false,
        error: { code: "E7001", message: "offline", timestamp: "" },
        profilesCount: 0,
        metricsTotal: null,
        isMockMode: false,
      }),
      "OFFLINE"
    );
    assert.strictEqual(
      deriveInventoryUiState({
        loading: false,
        error: { code: "E7002", message: "unsupported", timestamp: "" },
        profilesCount: 0,
        metricsTotal: null,
        isMockMode: false,
      }),
      "UNSUPPORTED_HOST"
    );
    assert.strictEqual(
      deriveInventoryUiState({ loading: false, error: null, profilesCount: 0, metricsTotal: 0, isMockMode: false }),
      "EMPTY"
    );
    assert.strictEqual(
      deriveInventoryUiState({ loading: false, error: null, profilesCount: 2, metricsTotal: 5, isMockMode: false }),
      "READY"
    );
  });

  it("formats bytes and confidence and enforces invariants on mock 360 detail export", () => {
    assert.strictEqual(formatBytes(0), "0 B");
    assert.strictEqual(formatBytes(2048), "2.0 KB");
    assert.strictEqual(formatConfidence(0.94), "94% (HIGH)");

    const detail = getMockApplicationDetail("com.microsoft.VSCode");
    assert.ok(detail !== null);
    assert.strictEqual(detail.scan_proves_safe, false);
    assert.strictEqual(detail.is_autonomous_blocking_allowed, false);
    assert.strictEqual(detail.is_user_managed_protected, true);
    assert.strictEqual(isPersonalSurveillancePath(detail.install_path), false);

    const exported = JSON.parse(serializeDetailExportPayload(detail));
    assert.strictEqual(exported.scan_proves_safe, false);
    assert.strictEqual(exported.is_autonomous_blocking_allowed, false);
  });

  it("preserves HTTP 404 RFC 7807 error envelope and builds full filter query string on SystemMindApiClient", async () => {
    const originalFetch = globalThis.fetch;
    let capturedUrl = "";
    try {
      globalThis.fetch = (async (input: string | URL) => {
        capturedUrl = String(input);
        return new Response(
          JSON.stringify({
            version: "1.0.0",
            request_id: "req-404",
            timestamp: "2026-11-25T12:00:00Z",
            status: "error",
            error: {
              code: "E5001",
              message: "Application profile not found",
              timestamp: "2026-11-25T12:00:00Z",
            },
          }),
          { status: 404, headers: { "Content-Type": "application/json" } }
        );
      }) as typeof fetch;

      const client = new SystemMindApiClient("http://127.0.0.1:8765/api/v1");
      const notFoundRes = await client.getApplicationProfileDetail("com.missing.app", { mock: true });
      assert.ok(capturedUrl.includes("/applications/profile?id=com.missing.app&mock=1"));
      assert.strictEqual(notFoundRes.status, "error");
      assert.strictEqual(notFoundRes.error?.code, "E5001");
      assert.ok(notFoundRes.error?.message.includes("not found"));

      const listRes = await client.getApplicationProfiles({
        ownership: "USER_MANAGED",
        protected_only: true,
        has_deviations_only: true,
        search: "VSCode",
        mock: true,
      });
      assert.ok(capturedUrl.includes("ownership=USER_MANAGED"));
      assert.ok(capturedUrl.includes("protected_only=1"));
      assert.ok(capturedUrl.includes("has_deviations_only=1"));
      assert.ok(capturedUrl.includes("mock=1"));
      assert.strictEqual(listRes.error?.code, "E5001");
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it("formats Day 107 privacy mode badges and hard-blocked surveillance labels cleanly", () => {
    assert.strictEqual(USAGE_PRIVACY_MODES.length, 4);
    assert.ok(PROHIBITED_SURVEILLANCE_LABELS.some((l) => l.includes("Keystroke")));
    assert.strictEqual(MOCK_USAGE_PRIVACY_STATE.summary.scan_proves_safe, false);

    const paused = formatPrivacyModeBadge("OFF_EXCLUDED", true);
    assert.strictEqual(paused.variant, "badge-pending");
    assert.ok(paused.label.includes("PAUSED"));

    const balanced = formatPrivacyModeBadge("BALANCED_PSEUDONYMIZED", false);
    assert.strictEqual(balanced.variant, "badge-verified");

    const strict = formatPrivacyModeBadge("STRICT_MINIMAL", false);
    assert.strictEqual(strict.variant, "badge-sandboxed");
  });

  it("sends idempotency_key on updateUsagePrivacy and preserves SC-04/E2001 errors", async () => {
    const originalFetch = globalThis.fetch;
    let capturedBody: Record<string, unknown> | null = null;
    try {
      globalThis.fetch = (async (_input: string | URL, init?: RequestInit) => {
        if (init?.method === "POST" && init.body) {
          capturedBody = JSON.parse(String(init.body)) as Record<string, unknown>;
          return new Response(
            JSON.stringify({
              version: "1.0.0",
              status: "error",
              error: {
                code: "E2001_CHARTER_INVARIANT_BREACH",
                message: "SC-04 Prohibited surveillance facet KEYSTROKES cannot be enabled.",
                timestamp: "2026-11-25T18:00:00Z",
              },
            }),
            { status: 403, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(
          JSON.stringify({
            version: "1.0.0",
            request_id: "req-priv-1",
            timestamp: "2026-11-25T18:00:00Z",
            status: "success",
            data: MOCK_USAGE_PRIVACY_STATE,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }) as typeof fetch;

      const client = new SystemMindApiClient("http://127.0.0.1:8765/api/v1");
      const getRes = await client.getUsagePrivacy({ mock: true });
      assert.strictEqual(getRes.status, "success");
      assert.strictEqual(getRes.data?.scan_proves_safe, false);

      const postRes = await client.updateUsagePrivacy(
        {
          action: "update_policy",
          app_id: "com.microsoft.VSCode",
          privacy_mode: "STRICT_MINIMAL",
        },
        { mock: true }
      );
      assert.ok(capturedBody !== null);
      assert.ok(typeof capturedBody["idempotency_key"] === "string");
      assert.strictEqual(postRes.status, "error");
      assert.strictEqual(postRes.error?.code, "E2001_CHARTER_INVARIANT_BREACH");
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
