# DAY 095 — Design Specification: Track Application Versions and Update Ownership

## 1. Overview and Engineering Objective

Continuing **Milestone 6: Application profiling and runtime boundaries (Days 091–115)**, Day 095 establishes the comprehensive application version tracking and update ownership engine (`ApplicationVersionTracker`), database migration `0026` (`application_version_history`), packaging validator, developer CLI tool, and test suite.

Modern desktop operating systems lack explicit, unified visibility into application version transitions and component update ownership. As applications are upgraded via diverse channels (macOS Software Update, Mac App Store, Homebrew, Cargo, vendor auto-updaters, or manual installers), systems risk:
1. **Dependency clobbering and unauthorized mutations**: Autonomous agents or maintenance scripts updating user-installed applications, violating component ownership boundaries (`SC-02`).
2. **Undetected version rollbacks and downgrades**: Downgrades often introduce known vulnerabilities or indicate binary tampering; without persistent version history, downgrades remain silent.
3. **Ambiguous update authority**: When an application update fails or causes breakage, identifying which manager owned the update lifecycle is critical for automated containment and auditability.

Day 095 solves this by introducing append-only version transition logging, semantic version comparison, downgrade anomaly detection, and deterministic update ownership validation.

---

## 2. Invariants and Architectural Guarantees

| Invariant ID | Name | Architectural Guarantee |
|---|---|---|
| `INV-VER-01` | Safe Version Ordering & Comparison | Version strings are parsed into numeric tuple segments for deterministic comparison, distinguishing `UPGRADE`, `DOWNGRADE`, `BUILD_UPDATE`, `INITIAL_DISCOVERY`, and `REINSTALL_SAME_VERSION`. |
| `INV-VER-02` | Immutable Version History Tracking | Every observed version transition is persisted in `application_version_history` with unique history ID, previous version, new version, transition type, and timestamp. |
| `INV-VER-03` | Universal 'Scan != Safe' Invariant | Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)`) and in Python dataclasses (`scan_proves_safe: bool = False`). Tracking version history models state transitions, never software safety or benign intent. |
| `INV-VER-04` | Update Ownership Segregation | All `USER_MANAGED` and `VENDOR_MANAGED` applications are strictly barred from autonomous system patching (`is_autonomous_update_allowed = False`). Only `SYSTEM_MANAGED` core OS components can permit autonomous updates (`SC-02`). |
| `INV-VER-05` | Downgrade Anomaly Flagging | Any transition where $V_{\text{new}} < V_{\text{prev}}$ is categorized as `DOWNGRADE` with anomaly indicators to alert operators to potential binary rollbacks or tampering. |
| `INV-VER-06` | Update Manager Attribution | Each transition accurately records the distribution channel or manager responsible for the change (`macOS_Software_Update`, `Mac_App_Store`, `Homebrew_Cask`, `Homebrew_Formula`, `Cargo`, `Pipx`, `Vendor_Updater`, `Manual_Install`). |
| `INV-VER-07` | Non-Surveillance Privacy Boundary | Version tracking inspects only bundle plists and binary headers across approved application roots; personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) are strictly rejected (`SC-04`). |
| `INV-VER-08` | Relational Referential Integrity | `application_version_history` references `application_profiles(profile_urn)` with `ON DELETE CASCADE` and covering indices for fast reverse-chronological timeline reconstruction. |

---

## 3. Data Contracts and Schema

### 3.1 Migration 0026: `application_version_history`

```sql
CREATE TABLE IF NOT EXISTS application_version_history (
    version_history_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    previous_version TEXT NOT NULL,
    new_version TEXT NOT NULL,
    previous_build_version TEXT NOT NULL DEFAULT '',
    new_build_version TEXT NOT NULL DEFAULT '',
    transition_type TEXT NOT NULL CHECK (transition_type IN (
        'INITIAL_DISCOVERY',
        'UPGRADE',
        'DOWNGRADE',
        'BUILD_UPDATE',
        'REINSTALL_SAME_VERSION'
    )),
    update_ownership_tier TEXT NOT NULL CHECK (update_ownership_tier IN (
        'SYSTEM_MANAGED',
        'VENDOR_MANAGED',
        'USER_MANAGED'
    )),
    update_manager TEXT NOT NULL DEFAULT 'UNKNOWN',
    is_autonomous_update_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_update_allowed IN (0, 1)),
    detected_at TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_app_ver_hist_profile 
ON application_version_history (profile_urn, detected_at DESC);

CREATE INDEX IF NOT EXISTS idx_app_ver_hist_transition 
ON application_version_history (transition_type, update_ownership_tier);
```

### 3.2 Domain Models

```python
class VersionTransitionType(str, Enum):
    INITIAL_DISCOVERY = "INITIAL_DISCOVERY"
    UPGRADE = "UPGRADE"
    DOWNGRADE = "DOWNGRADE"
    BUILD_UPDATE = "BUILD_UPDATE"
    REINSTALL_SAME_VERSION = "REINSTALL_SAME_VERSION"

class UpdateManagerType(str, Enum):
    MACOS_SOFTWARE_UPDATE = "MACOS_SOFTWARE_UPDATE"
    MAC_APP_STORE = "MAC_APP_STORE"
    HOMEBREW_CASK = "HOMEBREW_CASK"
    HOMEBREW_FORMULA = "HOMEBREW_FORMULA"
    CARGO = "CARGO"
    PIPX = "PIPX"
    NPM_GLOBAL = "NPM_GLOBAL"
    VENDOR_AUTOUPDATE = "VENDOR_AUTOUPDATE"
    MANUAL_INSTALL = "MANUAL_INSTALL"
    UNKNOWN = "UNKNOWN"

@dataclass(frozen=True)
class VersionTransitionRecord:
    version_history_id: str
    profile_urn: str
    app_id: str
    previous_version: str
    new_version: str
    previous_build_version: str = ""
    new_build_version: str = ""
    transition_type: VersionTransitionType = VersionTransitionType.INITIAL_DISCOVERY
    update_ownership_tier: ComponentOwnership = ComponentOwnership.USER_MANAGED
    update_manager: UpdateManagerType = UpdateManagerType.UNKNOWN
    is_autonomous_update_allowed: bool = False
    detected_at: str = field(default_factory=...)
    evidence_source: str = "inventory:scan"
    scan_proves_safe: bool = False
```

---

## 4. Pipeline Flow and Update Ownership Evaluation

```
+-------------------------------------------------------------------------------+
|                       Application Inventory Scan                             |
|          (GuiAppInventoryCollector or CliToolInventoryCollector)             |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                        ApplicationVersionTracker                              |
|   1. Query current stored profile in SQLite (migration 0025)                 |
|   2. Compare (prev_version, prev_build) vs (curr_version, curr_build)         |
|   3. Determine VersionTransitionType (UPGRADE / DOWNGRADE / BUILD_UPDATE)     |
|   4. Determine UpdateManagerType (Homebrew / App Store / OS Update / etc.)    |
|   5. Enforce SC-02: evaluate is_autonomous_update_allowed (USER_MANAGED=0)   |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                     Record VersionTransitionRecord                            |
|     - Persist to application_version_history table (migration 0026)          |
|     - Update application_profiles with current version & observed_at          |
+-------------------------------------------------------------------------------+
                                        |
                                        v
+-------------------------------------------------------------------------------+
|                       ApplicationVersionDelta Report                          |
|       (upgrades, downgrades, new_installs, reinstalls, unchanged_count)       |
+-------------------------------------------------------------------------------+
```

---

## 5. Verification and Acceptance

1. **Unit & Contract Tests (`tests/test_application_version_tracking.py`)**:
   - Version comparison logic tests across SemVer, CalVer, and build strings.
   - Upgrade vs Downgrade classification tests.
   - Update ownership tier segregation tests (`SC-02`): `USER_MANAGED` barred from autonomous updates.
   - Database migration 0026 lifecycle tests (UP and DOWN idempotency and foreign key cascading).
   - Universal `scan_proves_safe = False` checks (`SC-03`).
   - Privacy boundary non-surveillance checks (`SC-04`).
2. **Packaging Validator (`src/system_mind/packaging/version_tracking.py`)**:
   - Programmatic verification of all 8 design invariants (`INV-VER-01` to `INV-VER-08`).
3. **Developer CLI (`tools/detect_version_tracking.py`)**:
   - Audits, inspects version transition history, and evaluates update permission.
