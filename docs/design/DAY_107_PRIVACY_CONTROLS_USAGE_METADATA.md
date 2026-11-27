# DAY 107 — Architecture Design Note: Privacy Controls for Usage Metadata Collection

**Component:** Application Usage Metadata Privacy Controller (`UsagePrivacyController`), Relational Policy & Redaction Store (`0037`), HTTP Wire Endpoints, and Desktop UI Controls  
**Layer:** Layer 2 / Layer 4 / Layer 6 / Layer 7 (Telemetry Filtering, Persistent Control Plane & Sandboxed Desktop Presentation)  
**Date:** 2026-11-25  
**Status:** Approved for Implementation

---

## 1. Context & Purpose

Days 091–106 established the 11-facet `ApplicationProfileDetail` ecosystem (`process_associator`, `resource_baseline`, `directory_mapper`, `permission_recorder`, `behaviour_baseline`, `behaviour_deviation`, `profile_api`, and the Day 106 desktop UI). Day 059 previously created `MacPrivacyFilter` (`src/system_mind/macos/privacy_filter.py`) for stateless macOS telemetry scrubbing.

Day 107 delivers **Privacy Controls for Usage Metadata Collection**:
> **Add privacy controls for usage metadata collection.**  
> Understand installed applications, ownership, publishers, dependencies, permissions and observed behaviour without invasive user surveillance.

Previously, application engines relied on static path rejection checks (`validate_privacy_boundary`) with no operator-configurable collection consent, no per-application opt-out/exclusion, no `AGGREGATE_ONLY` / `STRICT_MINIMAL` / `BALANCED_PSEUDONYMIZED` / `OFF_EXCLUDED` collection modes, no centralized enforcement at the Application Profile Detail API boundary, no usage metadata retention/purge mechanism, and no UI surface to inspect or adjust privacy posture.

---

## 2. Invariants & Safety Constraints

- **`INV-PRIV-APP-01` (Zero Ambient Shell Authority — `SC-01`)**: All policy evaluation, scrubbing, redaction, and retention/purge operations execute purely in Python with parameterized SQLite queries and `MacPrivacyFilter` string transformations. Zero subprocesses or OS preference mutations occur.
- **`INV-PRIV-APP-02` (Component Ownership Sovereignty Preserved — `SC-02`)**: Pausing collection (`OFF_EXCLUDED`) or purging usage metadata (`purge_app_usage_metadata`) operates exclusively on collected telemetry/policy rows. It never touches binaries, never removes `is_excluded_from_autonomous_updates`, and preserves `is_user_managed_protected` across `USER_MANAGED` and `VENDOR_MANAGED` software.
- **`INV-PRIV-APP-03` (Universal 'Scan != Safe' Invariant — `SC-03`)**: Enforced across all Python models (`scan_proves_safe: bool = False`), SQLite constraints (`CHECK (scan_proves_safe = 0)`), SQL views (`0 AS scan_proves_safe`), HTTP envelopes, TypeScript contracts, and UI notices. Redacting usage metadata limits privacy exposure; it never certifies software safety.
- **`INV-PRIV-APP-04` (Hard-Blocked Non-Surveillance Perimeter — `SC-04` / `NG-02` / `NG-06`)**: `ProhibitedSurveillanceCategory` items (`KEYSTROKES`, `SCREEN_CAPTURE_OCR`, `CLIPBOARD`, `BROWSER_HISTORY`, `RAW_PACKET_PAYLOAD`, `PERSONAL_DOCUMENTS`, `CREDENTIAL_VAULT`) are unconditionally disallowed (`is_permanently_prohibited = True`). Any attempt to enable them in a policy raises `ValueError` (HTTP `403 E2001_CHARTER_INVARIANT_BREACH`).
- **`INV-PRIV-APP-05` (Explicit Collection Modes & Per-Facet Granularity)**:
  - `OFF_EXCLUDED`: Halts runtime usage metadata collection (`PROCESS_TELEMETRY`, `COMMAND_LINE_ARGS`, `RESOURCE_BASELINES`, `BEHAVIOUR_OBSERVATIONS`, `DEVIATION_EVENTS`, `NETWORK_METADATA`, `WINDOW_TITLES`), while retaining read-only structural identity (`app_id`, `ownership`, `publisher`, code-signing status, static permissions).
  - `AGGREGATE_ONLY`: Emits numerical summary metrics only (e.g., process count, RSS/CPU summary, deviation counts), stripping individual PIDs, command lines, paths, child binaries, and peer sockets.
  - `STRICT_MINIMAL`: Enforces `PrivacyScrubbingLevel.STRICT` via `MacPrivacyFilter`, stripping command-line arguments, directory paths, network metadata, and window titles while pseudonymizing usernames.
  - `BALANCED_PSEUDONYMIZED` *(default)*: Enforces `PrivacyScrubbingLevel.BALANCED` via `MacPrivacyFilter` — pseudonymizes `/Users/<name>`, masks personal folders and document filenames (`DOC_EXT_REGEX`), scrubs CLI credentials/tokens (`sanitize_command_line`), and preserves system paths (`/Applications`, `/System`, `/Library`).
- **`INV-PRIV-APP-06` (Right-to-Purge & Immutable Privacy Audit Ledger)**:
  - `purge_app_usage_metadata(app_id)` transactionally removes volatile runtime telemetry (`process_profile_associations`, `application_resource_baselines`, `application_behaviour_baselines`, `application_behaviour_deviations`) while keeping structural identity (`application_profiles`, `application_ownership_history`) intact.
  - Policy updates, redactions, blocks, and purges append an auditable row to `usage_privacy_redaction_events`.
  - `prune_expired_usage_metadata()` prunes expired usage rows honoring configured `retention_days`.
- **`INV-PRIV-APP-07` (Honest Platform Capability & Permission Boundaries — `AG-05`)**:
  - `evaluate_collection_permission()` inspects platform (`darwin`, `linux`, `windows`) and TCC authorization flags (`tcc_authorized`). Missing TCC permissions degrade gracefully to `DENIED_TCC` / `PARTIAL` and non-Darwin platforms report `UNSUPPORTED` for macOS TCC probes without bypassing OS controls or fabricating data.
- **`INV-PRIV-APP-08` (Wire API & Desktop UI Integration)**:
  - `ApplicationProfileDetailApi` applies `UsagePrivacyController` posture rules when projecting `list_profiles()` and `get_profile_detail()`.
  - `GET /api/v1/applications/privacy` exposes global/per-app policies, audit events, platform status, and prohibited categories (`?mock=1` supported).
  - `POST /api/v1/applications/privacy` strictly requires `idempotency_key` (`400 E3003` if missing) for updating policies or purging app usage metadata.

---

## 3. Architecture & File Layout

```
src/system_mind/
├── database/migrations/0037_application_usage_privacy_controls.sql  # Tables, indexes, v_application_privacy_posture view
├── applications/
│   ├── usage_privacy.py            # UsagePrivacyMode, UsagePrivacyPolicy, UsagePrivacyController, shared validate_usage_path_boundary
│   ├── profile_api.py              # Enforces effective UsagePrivacyPolicy across get_profile_detail / list_profiles & detail.privacy_posture
│   └── __init__.py                 # Exports Day 107 privacy controls contracts
├── api/server.py                   # GET & POST /api/v1/applications/privacy routes
└── packaging/usage_privacy.py      # UsagePrivacyValidator & UsagePrivacyAuditResult

apps/desktop/src/
├── types/api.ts                    # UsagePrivacyMode, UsagePrivacyPolicy, UsagePrivacySummary, UsagePrivacyResponse
├── services/client.ts              # getUsagePrivacy(), updateUsagePrivacy() with idempotency_key
├── services/applicationInventoryModel.ts  # formatPrivacyModeBadge(), prohibited category constants
├── services/mockCatalog.ts         # Deterministic MOCK_ONLY usage privacy state
└── components/
    ├── ApplicationInventoryView.tsx        # Usage Metadata Privacy Controls strip + policy badge column
    └── ApplicationProfileDetailPanel.tsx   # Per-app privacy tier selector, purge usage action, and redaction posture banner
```

---

## 4. Inputs, Outputs, Error States, Permission Requirements & Unsupported Behaviour

| Dimension | Specification |
| :--- | :--- |
| **Inputs** | Global/per-app `UsagePrivacyPolicy` configuration (`app_id`, `privacy_mode`, per-facet toggles, `retention_days`), telemetry payloads/dicts for scrubbing, `GET /api/v1/applications/privacy`, `POST /api/v1/applications/privacy` (`action`: `"update_policy"` \| `"purge_usage_metadata"`, `idempotency_key`). |
| **Outputs** | `UsagePrivacyPolicy`, `UsageCollectionDecision`, `UsagePrivacyFilterResult` (wrapped `PrivacyFilterAuditRecord` + stripped fields), `UsageMetadataPurgeResult`, `UsagePrivacySummary`, privacy-filtered `ApplicationProfileDetail` / `ApplicationProfileSummary` (`privacy_posture`), and JSON wire envelopes with `scan_proves_safe = false`. |
| **Permissions Required** | Unprivileged user-space execution (`0` root/sudo). Reads/writes only local SYSTEM MIND X SQLite store. Unavailable host TCC entitlements produce `DENIED_TCC` decisions cleanly without privilege escalation. |
| **Error States** | Missing `idempotency_key` -> `400 E3003`; unknown `privacy_mode`/negative `retention_days`/missing `app_id` -> `400 E3002`/`E3001`; attempt to enable prohibited surveillance facet (`keystroke`, `screen_capture`, `clipboard`, `browser_history`, `packet_payload`, personal document paths/extensions) -> `403 E2001_CHARTER_INVARIANT_BREACH`; offline daemon in UI -> `OFFLINE` (`E7001`) + opt-in `MOCK_ONLY` notice. |
| **Unsupported Platform** | Non-macOS targets (`linux`, `windows`) calling macOS TCC window/directory metadata probes return `PlatformPrivacyCapabilityStatus.UNSUPPORTED` (`allowed = False`, explicit remediation explanation) without faking support or throwing uncaught exceptions. |

---

## 5. Verification Plan
- **Python (`tests/test_usage_privacy_controls.py`):** Test all 4 privacy modes, prohibited surveillance rejection (`SC-04` / `NG-02`), `SC-02` ownership preservation during opt-out/purge, `SC-03` (`scan_proves_safe = False`), reuse of `MacPrivacyFilter`, `AGGREGATE_ONLY` & `OFF_EXCLUDED` enforcement in `ApplicationProfileDetailApi`, migration `0037` up/down rollback, `retention_days` pruning, `DENIED_TCC` & `UNSUPPORTED` platform states, live HTTP `GET`/`POST` `/api/v1/applications/privacy`, `UsagePrivacyValidator`, and `tools/detect_usage_privacy.py`.
- **TypeScript (`apps/desktop/src/__tests__/applicationInventory.test.ts`):** Test privacy mode badge formatting, client `getUsagePrivacy` & `updateUsagePrivacy` idempotency key & RFC 7807 offline/rejected handling.
- **Full Repo Gate:** Run `python3 tools/ci_runner.py all`, `python3 tools/lint.py --all`, `python3 tools/check_secrets.py`, `cargo test --workspace`, `cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml`, and `python3 tools/test_runner.py --frontend --verbose`.
