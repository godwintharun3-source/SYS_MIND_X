# DAY 106 — Architecture Design Note: Application Inventory and Profile UI

**Component:** Layer 7 Presentation Layer (`@system-mind/desktop`), Inventory Explorer & 360-Degree Profile Inspector  
**Layer:** Layer 1 / Layer 7 (Sandboxed Desktop Presentation & Operator Interface)  
**Date:** 2026-11-25  
**Status:** Approved for Implementation

---

## 1. Context & Purpose

Day 105 established the read-only **Application Profile Detail API** (`ApplicationProfileDetailApi`, migration `0036_application_profile_detail_catalog.sql`, and HTTP routes `/api/v1/applications/profiles`, `/api/v1/applications/profile`, and `/api/v1/applications/summary`), aggregating all eleven application profiling facets across ownership, publishers, code signing, dependencies, storage footprints, running processes, resource baselines, permissions, purpose classification, user-approved tags/workflows, behavioral baselines, and non-blocking deviations.

Day 106 delivers the **Application Inventory and Profile UI**:
> **Build application inventory and profile UI.**  
> Understand installed applications, ownership, publishers, dependencies, permissions and observed behaviour without invasive user surveillance.

The UI renders this 360-degree visibility safely in the Tauri v2 sandboxed React/TypeScript operator console without direct shell execution, kernel privilege escalation, deceptive safety badges, or invasive personal folder inspection.

---

## 2. Invariants & Safety Constraints

- **`INV-UI-01` (Zero Ambient Shell & Sandboxed Presentation - `SC-01`)**: Components execute purely inside the webview sandbox. Banned packages (`child_process`, `execa`, `shelljs`, `sudo-prompt`, `node-pty`) and unsafe sinks (`eval`, `dangerouslySetInnerHTML`) are strictly prohibited. All backend communication flows through typed `SystemMindApiClient` HTTP wire envelopes.
- **`INV-UI-02` (Universal 'Scan != Safe' Presentation Guard - `SC-03`)**: Every summary table, detail header, signature badge, and deviation panel explicitly renders `scan_proves_safe = false`. Notarization, Apple signatures, or zero observed deviations are labeled **Origin Verified / No Observed Drift — Not Safety Proof**, preventing false-confidence security claims. Even if a malformed response carries `scan_proves_safe !== false`, `evaluateScanNotSafeNotice` blocks any "Safe" indicator and raises a charter invariant alert.
- **`INV-UI-03` (Component Ownership Sovereignty Badges - `SC-02`)**: Applications belonging to `USER_MANAGED` or `VENDOR_MANAGED` display explicit protection shields (`PROTECTED — Excluded from Autonomous Updates`), visually communicating that neither the AI planner nor maintenance daemons can auto-update, modify, or terminate them.
- **`INV-UI-04` (Non-Disruptive Read-Only Inspection - `INV-API-04` / `INV-DEV-01`)**: UI controls never expose unmediated "Kill Process", "Block App", or "Force Update" buttons. Deviation tables prominently render `is_autonomous_blocking_allowed = false` and classify benign evolutionary changes (`BENIGN_EXPANSION`) distinctly from `UNUSUAL_DRIFT` and `SUSPICIOUS_ANOMALY`.
- **`INV-UI-05` (Defense-in-Depth Privacy Boundary Rendering - `SC-04`)**: The UI displays application bundle, framework, support directory, and structural baseline metadata only. `sanitizePathForDisplay` and `isPersonalSurveillancePath` act as client-side defense-in-depth redacting any path touching personal folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`) or document files (`.docx`, `.pdf`, `.pages`, `.xlsx`, `.pptx`, `.key`) if ever surfaced unexpectedly. No keystroke logs, screen captures, or raw packet payloads exist in any view.
- **`INV-UI-06` (Honest Connectivity, Error & Unsupported States)**:
  - `OFFLINE`: When the Python control plane daemon at `http://127.0.0.1:8765` is unreachable (`E7001`), the UI displays an explicit offline notice with a working **Retry Connection** button and an explicit, opt-in **Preview Simulated Catalog (MOCK_ONLY)** mode that stays clearly badged `MOCK_ONLY / SIMULATED` and never masquerades as live host telemetry.
  - `ERROR`: Preserves RFC 7807 backend error codes (`E3001`, `E5001`, `E6001_PLATFORM_NOT_SUPPORTED`) with human-readable remediation hints.
  - `UNSUPPORTED` / Restricted Capabilities: Unavailable TCC permission stores or non-Darwin collectors render `RESTRICTED` / `NOT_DETERMINED` / `UNSUPPORTED` capability notices gracefully without faking values.
- **`INV-UI-07` (Functional & Accessible Controls)**: Every control (search input, ownership/signature/deviation filters, sortable column headers, pagination controls, tablist sub-views, JSON envelope viewer/download) performs a deterministic action with semantic HTML, keyboard navigation (`Enter`/`Space` row activation, ARIA tab roles), and clear contrast. Zero decorative or dead buttons exist.

---

## 3. UI Architecture & Data Contracts

```
apps/desktop/src/
├── types/api.ts                              # Typed DTOs for all 11 Day 105 facets + UI filter/state types
├── services/
│   ├── client.ts                             # Extended GET methods preserving RFC 7807 backend error envelopes
│   ├── applicationInventoryModel.ts          # Pure TS filtering, sorting, formatting, privacy guard & safety invariants
│   └── mockCatalog.ts                        # Deterministic opt-in MOCK_ONLY catalog preview (SC-02/SC-03/SC-04 compliant)
├── components/
│   ├── ApplicationInventoryView.tsx          # Metrics bar, filter toolbar, accessible grid, pagination & privacy perimeter strip
│   └── ApplicationProfileDetailPanel.tsx     # 7-tab 360-degree inspector across all 11 facets + raw JSON export viewer
├── styles/index.css                          # Accessible dark-mode styles for inventory grid, badges, tabs & detail drawer
└── App.tsx                                   # Integrates "Applications & Profiles" navigation tab & Overview summary card
```

### 3.1 Inputs, Outputs, Permissions, and Error States

| Aspect | Contract |
| :--- | :--- |
| **Inputs** | `GET /api/v1/applications/summary`, `GET /api/v1/applications/profiles` (`ownership`, `category`, `purpose`, `signature_status`, `search`, `has_deviations_only`, `protected_only`, `limit`, `offset`, `mock`), `GET /api/v1/applications/profile?id=<id_or_urn>&mock=<0\|1>` |
| **Outputs** | Accessible metrics summary cards, filterable & sortable paginated `ApplicationProfileSummary[]` table, and 7-tab `ApplicationProfileDetail` inspector + JSON download/view |
| **Permissions Required** | Zero elevated or root privileges. Operates entirely inside sandboxed user-space webview (`127.0.0.1` loopback HTTP only via CSP `connect-src 'self' http://127.0.0.1:*`). Protected TCC/signing fields gracefully display `RESTRICTED` or `UNKNOWN` when unentitled. |
| **Error & Unsupported States** | `E7001` daemon offline (retry + explicit `MOCK_ONLY` preview toggle); `E3001`/`E5001` RFC 7807 inline alert; `E6001` unsupported platform banner with degraded read-only fallback. |

---

## 4. Verification Strategy
- **TypeScript Unit & Contract Tests (`apps/desktop/src/__tests__/`)**: Executed natively via Node 22 `--experimental-strip-types` (`python3 tools/test_runner.py --frontend`) verifying filtering, sorting, byte/confidence formatting, ownership sovereignty guards, `scan_proves_safe = false` enforcement, client-side `SC-04` privacy redaction, state transitions (`LOADING` -> `OFFLINE` -> `MOCK_ONLY` -> `READY`), and HTTP error preservation in `SystemMindApiClient`.
- **Python Packaging & Integration Tests (`tests/test_application_inventory_ui.py`)**: Executed via `pytest`, auditing `ApplicationInventoryUiValidator`, AST/JS safety boundaries (`lint.py`), wire JSON payload round-trips across all 11 facets with `/api/v1/applications/*?mock=1`, and developer CLI inspector `tools/detect_application_inventory_ui.py`.
