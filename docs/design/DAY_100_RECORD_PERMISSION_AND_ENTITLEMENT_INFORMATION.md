# Day 100 Engineering Design Note: Record Permission and Entitlement Information Where Accessible

**Milestone:** Milestone 6: Application profiling and runtime boundaries (Days 091–115)  
**Day:** 100  
**Status:** Approved / Active  
**Author:** SYSTEM MIND X Engineering Agent  
**Date:** 2026-11-24  

---

## 1. Objective and Problem Statement

On macOS, applications operate within a complex capability and privacy matrix composed of:
1. **Declared Mach-O Code Signing Entitlements**: Embedded XML property lists defining sandboxing, network access, hardware devices, and Hardened Runtime security exceptions.
2. **Declared Privacy Usage Descriptions (`Info.plist`)**: Declarative strings explaining why an application requests access to user privacy domains (Camera, Microphone, Screen Capture, Location, AppleEvents/Automation, Contacts, Photos, Files & Folders).
3. **Observed Runtime TCC Authorizations**: System Transparency, Consent, and Control (TCC) records that grant, deny, or restrict access to protected resources.

Historically, naive agent architectures or unmediated utilities attempt to inspect permissions by running ambient shell scripts (`tccutil`, `sudo sqlite3 /Library/Application Support/com.apple.TCC/TCC.db`), violating macOS System Integrity Protection (SIP), triggering scary user prompts, or executing intrusive scans that breach user privacy. Furthermore, conventional security scanners falsely equate an application having minimal permissions or enabling App Sandbox with verified safety (`scan_proves_safe = True`).

### Core Purpose of Day 100
Build an unprivileged, read-only, non-invasive permission and entitlement recording engine (`ApplicationPermissionRecorder`) that:
- Ingests declared entitlements from Mach-O code signatures without executing binaries or invoking ambient shell tools (`SC-01`).
- Extracts declarative privacy usage descriptions from application `Contents/Info.plist` files using pure Python `plistlib`.
- Records accessible runtime authorization states gracefully without attempting privilege escalation, root elevation, or SIP bypasses.
- Computes deterministic, bounded privilege risk scores and flags high-risk capabilities (e.g., Hardened Runtime exceptions like `disable-library-validation` and `allow-unsigned-executable-memory`).
- Preserves user component sovereignty (`SC-02`): autonomous agents are barred from modifying, revoking, or granting permissions for `USER_MANAGED` and `VENDOR_MANAGED` applications.
- Enforces the non-negotiable invariant `scan_proves_safe = False` (`SC-03`): recording permissions catalogs capabilities, never benign intent or freedom from vulnerability.
- Enforces strict non-surveillance privacy boundaries (`SC-04`): personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) and user document contents are never inspected.

---

## 2. Cardinal Architecture Invariants

| Invariant ID | Name | Description |
| :--- | :--- | :--- |
| `INV-PERM-01` | Multi-Source Capability Taxonomy | Captures permissions across 3 orthogonal sources: `ENTITLEMENT`, `PRIVACY_USAGE_DESCRIPTION`, and `TCC_AUTHORIZATION`. |
| `INV-PERM-02` | Unprivileged & Accessible Introspection | Extraction operates strictly on unprivileged, read-only filesystem metadata (`Info.plist` and parsed code directory entitlements). If system TCC databases are restricted, the state is recorded as `RESTRICTED` or `NOT_DETERMINED` without attempting privilege escalation. |
| `INV-PERM-03` | Component Ownership Protection (`SC-02`) | Application permissions for `USER_MANAGED` and `VENDOR_MANAGED` components inherit `is_user_managed_protected = True`. Autonomous agents are barred from altering application permissions (`is_autonomous_mutation_allowed = False`). |
| `INV-PERM-04` | Universal 'Scan != Safe' Invariant (`SC-03`) | Every record, schema, and view enforces `scan_proves_safe = False` (`CHECK (scan_proves_safe = 0)` in SQLite). Having few permissions or being sandboxed does not prove an application is safe. |
| `INV-PERM-05` | Non-Surveillance Privacy Boundary (`SC-04`) | Prohibits scanning or reading files inside personal user directories (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/.ssh`). Does not inspect document contents. |
| `INV-PERM-06` | Zero Ambient Shell Authority (`SC-01`) | All plist parsing, entitlement categorization, risk scoring, and database queries execute in pure Python using parameterized SQLite without spawning shell processes (`tccutil`, `sudo`, `sqlite3`). |
| `INV-PERM-07` | Deterministic Risk Scoring | Computes a normalized risk score ($0.0$ to $100.0$) using deterministic category weights and Hardened Runtime exception multipliers. |
| `INV-PERM-08` | Relational Referential Integrity | Migration 0031 establishes `application_permissions_and_entitlements` with `REFERENCES application_profiles(profile_urn) ON DELETE CASCADE` and view `v_application_permission_summary`. |

---

## 3. Data Contracts & Domain Models

### Enums
- **`PermissionType`**:
  - `ENTITLEMENT`: Declared Mach-O code signing entitlement key.
  - `PRIVACY_USAGE_DESCRIPTION`: Declared `NS*UsageDescription` in `Info.plist`.
  - `TCC_AUTHORIZATION`: Observed or reported TCC authorization state.
- **`PermissionCategory`**:
  - `SANDBOX`: App Sandbox containment and user-selected file access bookmarks.
  - `HARDENED_RUNTIME`: Hardened Runtime exception flags.
  - `NETWORK`: Inbound or outbound network socket capability.
  - `PRIVACY_CAMERA`: Camera device capture.
  - `PRIVACY_MICROPHONE`: Microphone audio capture.
  - `PRIVACY_LOCATION`: Geographic positioning.
  - `PRIVACY_FILES`: Files and folders access (Desktop, Documents, Downloads, Volumes).
  - `PRIVACY_MEDIA`: Photos library, Apple Music.
  - `AUTOMATION_CONTROL`: AppleEvents, ScriptingBridge, Accessibility control.
  - `INPUT_MONITORING`: Ambient keystroke and event listening (Banned Non-Goal `NG-02`).
  - `SYSTEM_ADMINISTRATION`: System extension, Endpoint security, admin access.
  - `OTHER`: Unclassified capability.
- **`AuthorizationStatus`**:
  - `DECLARED`: Declared in binary signature or `Info.plist`.
  - `GRANTED`: Positively confirmed authorized.
  - `DENIED`: Positively confirmed denied or rejected.
  - `NOT_DETERMINED`: Prompt has not been triggered or user has not yet decided.
  - `RESTRICTED`: System policy, MDM, parental control, or SIP blocks access.
  - `UNKNOWN`: Status cannot be determined safely.

### Dataclasses
- **`ApplicationPermissionEntry`**:
  - `entry_id: str`: Deterministic hash or UUID.
  - `profile_urn: str`: URN of parent application profile.
  - `app_id: str`: Normalized application identifier.
  - `permission_type: PermissionType`: `ENTITLEMENT`, `PRIVACY_USAGE_DESCRIPTION`, or `TCC_AUTHORIZATION`.
  - `identifier: str`: Raw key string (e.g. `com.apple.security.app-sandbox`, `NSCameraUsageDescription`, `kTCCServiceMicrophone`).
  - `category: PermissionCategory`: Capability domain.
  - `display_name: str`: Human-readable label (e.g., "App Sandbox", "Camera Access").
  - `declared_description: str`: Text from Info.plist or entitlement definition.
  - `authorization_status: AuthorizationStatus`: Current status.
  - `risk_weight: float`: Bounded sensitivity weight ($0.0$ to $10.0$).
  - `is_hardened_runtime_exception: bool`: True if an exception flag is set.
  - `is_user_managed_protected: bool = True`: Sovereignty protection flag (`SC-02`).
  - `is_autonomous_mutation_allowed: bool = False`: Sovereignty mutation restriction (`SC-02`).
  - `observed_at: str`: ISO 8601 UTC timestamp.
  - `scan_proves_safe: bool = False`: Charter invariant (`SC-03`).

- **`ApplicationPermissionSummary`**:
  - `profile_urn: str`
  - `app_id: str`
  - `total_entries_count: int`
  - `entitlements_count: int`
  - `privacy_descriptions_count: int`
  - `tcc_authorizations_count: int`
  - `is_sandboxed: bool`
  - `hardened_runtime_exceptions_count: int`
  - `high_risk_entries_count: int` (entries with `risk_weight >= 7.0`)
  - `composite_permission_risk_score: float` (normalized $0.0$ to $100.0$)
  - `scan_proves_safe: bool = False`

---

## 4. Database Schema (Migration 0031)

```sql
CREATE TABLE IF NOT EXISTS application_permissions_and_entitlements (
    entry_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    permission_type TEXT NOT NULL CHECK (permission_type IN (
        'ENTITLEMENT',
        'PRIVACY_USAGE_DESCRIPTION',
        'TCC_AUTHORIZATION'
    )),
    identifier TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'SANDBOX',
        'HARDENED_RUNTIME',
        'NETWORK',
        'PRIVACY_CAMERA',
        'PRIVACY_MICROPHONE',
        'PRIVACY_LOCATION',
        'PRIVACY_FILES',
        'PRIVACY_MEDIA',
        'AUTOMATION_CONTROL',
        'INPUT_MONITORING',
        'SYSTEM_ADMINISTRATION',
        'OTHER'
    )),
    display_name TEXT NOT NULL,
    declared_description TEXT NOT NULL DEFAULT '',
    authorization_status TEXT NOT NULL CHECK (authorization_status IN (
        'DECLARED',
        'GRANTED',
        'DENIED',
        'NOT_DETERMINED',
        'RESTRICTED',
        'UNKNOWN'
    )),
    risk_weight REAL NOT NULL DEFAULT 1.0 CHECK (risk_weight >= 0.0 AND risk_weight <= 10.0),
    is_hardened_runtime_exception INTEGER NOT NULL DEFAULT 0 CHECK (is_hardened_runtime_exception IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed IN (0, 1)),
    observed_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_perm_entry UNIQUE (profile_urn, permission_type, identifier)
);

CREATE INDEX IF NOT EXISTS idx_app_perms_profile 
ON application_permissions_and_entitlements (profile_urn);

CREATE INDEX IF NOT EXISTS idx_app_perms_cat 
ON application_permissions_and_entitlements (category);

CREATE INDEX IF NOT EXISTS idx_app_perms_type 
ON application_permissions_and_entitlements (permission_type);

CREATE VIEW IF NOT EXISTS v_application_permission_summary AS
SELECT
    p.profile_urn,
    p.app_id,
    p.display_name,
    p.ownership,
    p.app_category,
    COUNT(pe.entry_id) AS total_entries_count,
    SUM(CASE WHEN pe.permission_type = 'ENTITLEMENT' THEN 1 ELSE 0 END) AS entitlements_count,
    SUM(CASE WHEN pe.permission_type = 'PRIVACY_USAGE_DESCRIPTION' THEN 1 ELSE 0 END) AS privacy_descriptions_count,
    SUM(CASE WHEN pe.permission_type = 'TCC_AUTHORIZATION' THEN 1 ELSE 0 END) AS tcc_authorizations_count,
    MAX(CASE WHEN pe.identifier = 'com.apple.security.app-sandbox' THEN 1 ELSE 0 END) AS is_sandboxed,
    SUM(CASE WHEN pe.is_hardened_runtime_exception = 1 THEN 1 ELSE 0 END) AS hardened_runtime_exceptions_count,
    SUM(CASE WHEN pe.risk_weight >= 7.0 THEN 1 ELSE 0 END) AS high_risk_entries_count,
    ROUND(MIN(100.0, TOTAL(pe.risk_weight) * 3.5), 1) AS composite_permission_risk_score,
    0 AS scan_proves_safe
FROM application_profiles p
LEFT JOIN application_permissions_and_entitlements pe ON p.profile_urn = pe.profile_urn
GROUP BY p.profile_urn, p.app_id, p.display_name, p.ownership, p.app_category;
```

---

## 5. Developer CLI & Verification Tooling

Developer CLI `tools/detect_application_permissions.py` provides:
- `--audit`: Audits packaging, AST safety, schema alignment, and charter invariants.
- `--mock`: Generates deterministic permission profiles across various application categories (sandboxed browser, developer IDE, system utility, media editor).
- `--scan <bundle_or_executable_path>`: Safely inspects an application bundle, extracting declared `Info.plist` usage descriptions and Mach-O signature entitlements.
- `--app <profile_urn>`: Retrieves stored permissions and summary from SQLite database.
- `--list-all`: Lists all recorded application permission summaries.
- `--check-protection <profile_urn>`: Evaluates permission mutation permissions under `SC-02`.
- `--json`: Formats output as machine-readable JSON.

---

## 6. Implementation & Safety Checkpoints

1. Zero Ambient Shell Authority (`SC-01`): Pure Python plist decoding and parameterized SQL.
2. User Sovereignty & Component Protection (`SC-02`): User-managed permissions are immutable to autonomous agents.
3. Universal 'Scan != Safe' (`SC-03`): Schema check constraint, view constant, and dataclass validation.
4. Privacy Boundary (`SC-04`): Rejects path targeting personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`).
