# Architecture Design: Application Behaviour Baseline Records (Day 103)

## 1. Context & Purpose
In SYSTEM MIND X, understanding installed applications without invasive surveillance requires synthesizing empirical runtime observations into structured, verifiable behavioral profiles. While earlier milestones catalog bundle metadata, code signatures, dependencies, permissions, purpose categories, and resource-use statistics (Days 091–102), the system also requires an empirical **behavioral baseline** to understand what constitutes normal, non-anomalous operational conduct for any installed application.

Application behavior baselines answer critical operational questions:
- Does this application normally spawn interactive shell processes (`/bin/zsh`, `/bin/sh`), compiler toolchains, or renderer helper processes?
- What is its normal network footprint (isolated, loopback development server, standard HTTPS outbound client, or listening server daemon)?
- What structural filesystem directories (e.g. `Application Support`, `Caches`, temporary run directories) does it legitimately manipulate?
- What is its normal execution lifecycle (interactive GUI, long-running daemon, ephemeral CLI invocation)?
- What permissions and entitlements does it actively exercise during standard operation?

In accordance with the System Charter and Core Rules:
1. **The AI model is a planner and explainer, not an authoritative execution environment:** The behavior baseline engine is deterministic, rule-grounded, and auditable.
2. **Component ownership sovereignty (`SC-02`):** Baselines for `USER_MANAGED` and `VENDOR_MANAGED` applications are sovereign. Autonomous AI agents are strictly barred from unilaterally modifying, resetting, or loosening user application baselines (`is_autonomous_mutation_allowed = False`).
3. **Universal 'Scan != Safe' Invariant (`SC-03`):** An application behavior baseline captures empirical normalcy; it **never** proves that an application is benign, malware-free, or trustworthy. This is enforced at the SQLite schema level (`CHECK (scan_proves_safe = 0)`), view level, and Python dataclass level (`scan_proves_safe: bool = False`).
4. **Non-surveillance privacy boundary (`SC-04`):** Behavior tracking must strictly observe privacy boundaries. It operates exclusively on coarse process roles, protocol/port metadata, and application-specific support folders. It is **strictly prohibited** from inspecting user documents (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`, `.docx`, `.pdf`, `.pages`), capturing keystrokes, recording screens, or snooping network packet payloads.
5. **Zero ambient shell authority (`SC-01`):** All baseline accumulation, statistical modeling, fingerprinting, and persistence execute in pure Python using parameterized SQL without spawning shell processes (`lsof`, `netstat`, `ps`, `bash`).

---

## 2. Invariants & Safety Constraints

- **`INV-BEHAV-01` (Comprehensive Multi-Facet Behavioral Modeling):** Baselines model five discrete empirical behavioral facets: process spawning topology, network scope, filesystem interaction boundaries, execution lifecycle, and hardware/privilege engagement.
- **`INV-BEHAV-02` (Baseline Lifecycle State Machine):** Baselines progress through explicit states: `LEARNING` (initial observation accumulation), `ESTABLISHED` (statistically confident baseline), `FROZEN` (explicitly locked by user/administrator), `DRIFTING` (observed deviations warranting review), and `RETIRED`. Autonomous agents cannot bypass state transitions.
- **`INV-BEHAV-03` (Component Ownership Sovereignty - `SC-02`):** Behavior baselines for `USER_MANAGED` and `VENDOR_MANAGED` applications inherit `is_user_managed_protected = True`. `evaluate_baseline_protection` strictly enforces `is_autonomous_mutation_allowed = False`, ensuring autonomous agents are barred from unilaterally overwriting, loosening, or deleting user application baselines.
- **`INV-BEHAV-04` (Universal 'Scan != Safe' Invariant - `SC-03`):** Enforced at SQLite schema check constraint level (`CHECK (scan_proves_safe = 0)` on `application_behaviour_baselines` and `application_behaviour_observations`), view level (`0 AS scan_proves_safe` in `v_application_behaviour_summary`), and Python dataclasses (`scan_proves_safe: bool = False`). A behavioral baseline records empirical operational characteristics; it NEVER guarantees safety, benign intent, or freedom from vulnerability.
- **`INV-BEHAV-05` (Non-Surveillance Privacy Boundary - `SC-04`):** `validate_privacy_boundary` restricts behavioral tracking to system paths, bundles, and application support directories. Telemetry targeting personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) or user document formats (`.docx`, `.pdf`, `.pages`) is strictly prohibited and raises `ValueError`. No packet payload capture, keystroke logging, or URL inspection.
- **`INV-BEHAV-06` (Zero Ambient Shell Authority - `SC-01`):** All baseline accumulation, statistical modeling, fingerprinting, and persistence execute in pure Python using parameterized SQL without spawning shell processes (`lsof`, `netstat`, `ps`, `bash`).
- **`INV-BEHAV-07` (Deterministic Behavioral Fingerprinting):** Each baseline generates a SHA-256 `behavior_fingerprint` over its sorted, normalized behavioral properties, enabling verifiable drift detection and baseline integrity without ambient inspection.
- **`INV-BEHAV-08` (Relational Referential Integrity & Cascade):** Foreign key references to `application_profiles(profile_urn)` with `ON DELETE CASCADE` guarantee that decommissioning or uninstallation of an application automatically cascades cleanly across its behavior baselines and observations.

---

## 3. Data Taxonomy & Domain Models

### 3.1 Baseline Lifecycle States (`BaselineLifecycleState`)
| State | Description | Ingestion Behavior |
| :--- | :--- | :--- |
| `LEARNING` | Initial observation window; gathering empirical samples | Actively updates averages and facet bounds |
| `ESTABLISHED` | Sufficient sample threshold reached; baseline represents steady state | Incremental updates with drift checking |
| `FROZEN` | Explicitly approved and locked by user or security policy | Read-only; new observations do not alter baseline |
| `DRIFTING` | Statistically significant deviations observed | Flagged for operator review |
| `RETIRED` | Application removed or major version overhaul | Archived, non-active |

### 3.2 Network Scope Taxonomy (`NetworkScope`)
| Scope | Description | Typical Applications |
| :--- | :--- | :--- |
| `NETWORK_ISOLATED` | No outbound or inbound network sockets opened | Calculator, TextEdit, Preview, local utilities |
| `LOOPBACK_ONLY` | Communicates strictly via loopback (`127.0.0.1`, `::1`) | Local test runners, Jupyter notebooks, IPC daemons |
| `OUTBOUND_CLIENT` | Initiates external outbound connections (HTTP/HTTPS, SSH) | Web browsers, Slack, Git, curl, package managers |
| `LISTEN_INBOUND` | Binds to non-loopback ports and accepts inbound connections | SSH daemon, web servers, database listeners |
| `HYBRID` | Both inbound listening and outbound client communication | P2P tools, distributed build workers |

### 3.3 Execution Lifecycle Type (`LifecycleType`)
| Type | Description | Session Profile |
| :--- | :--- | :--- |
| `INTERACTIVE_GUI` | Standard foreground desktop application with windowing event loop | Hours, user-driven |
| `DAEMON_BACKGROUND` | Background service managed by `launchd` or system supervisor | Persistent (days/weeks) |
| `EPHEMERAL_CLI` | Short-lived command-line tool or compiler invocation | Seconds to minutes |
| `SCHEDULED_TASK` | Periodic cron or launchd timer task | Ephemeral, recurring |
| `HELPER_UTILITY` | Subordinate worker or renderer spawned by parent app | Linked to parent lifecycle |

### 3.4 Behavioral Facets
1. **`ProcessSpawningBaseline`**:
   - `typical_process_roles`: Set of observed process roles (`MAIN_EXECUTABLE`, `HELPER`, `RENDERER`, `WORKER`).
   - `max_process_depth`: Maximum depth of legitimate child hierarchy.
   - `expected_child_binaries`: Set of known safe child executable names (e.g. `['git', 'rg', 'node']`).
   - `spawns_interactive_shells`: Boolean flag indicating whether launching shells (`sh`, `zsh`, `bash`) is normal.
   - `spawns_interpreters`: Boolean flag indicating whether launching scripting engines (`python`, `node`, `ruby`) is normal.
2. **`NetworkActivityBaseline`**:
   - `network_scope`: Enum (`NETWORK_ISOLATED`, `LOOPBACK_ONLY`, etc.).
   - `standard_ports`: Sorted list of typical target or bound port numbers (e.g. `[80, 443]`).
   - `uses_dns`: Boolean flag indicating active hostname resolution.
   - `transfers_data`: Boolean flag indicating payload throughput.
3. **`FilesystemInteractionBaseline`**:
   - `allowed_write_locations`: Set of legitimate directory paths for writes (e.g. `~/Library/Application Support/<id>`).
   - `expected_temporary_dirs`: Known temporary working directory prefixes (e.g. `/tmp`, `/var/folders/...`).
   - `monitors_filesystem`: Boolean flag indicating active FSEvents or directory watching.
4. **`ExecutionLifecycleBaseline`**:
   - `lifecycle_type`: Enum (`INTERACTIVE_GUI`, `DAEMON_BACKGROUND`, etc.).
   - `typical_session_duration_sec`: Float indicating median runtime in seconds.
   - `clean_exit_rate`: Ratio ($0.0$ to $1.0$) of zero-exit-code terminations.
   - `crash_frequency_per_week`: Estimated weekly unhandled exception frequency.
5. **`PrivilegeBaseline`**:
   - `active_entitlements`: Set of actively exercised entitlement strings.
   - `active_tcc_services`: Set of actively exercised TCC service names.
   - `hardened_runtime_active`: Boolean flag indicating Hardened Runtime enforcement.
   - `app_sandbox_active`: Boolean flag indicating App Sandbox containment.

---

## 4. Relational Schema Architecture (Migration 0034)

```sql
CREATE TABLE IF NOT EXISTS application_behaviour_baselines (
    baseline_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (lifecycle_state IN (
        'LEARNING', 'ESTABLISHED', 'FROZEN', 'DRIFTING', 'RETIRED'
    )),
    sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count >= 1),
    observation_window_seconds REAL NOT NULL DEFAULT 0.0 CHECK (observation_window_seconds >= 0.0),
    confidence_score REAL NOT NULL DEFAULT 0.0 CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    typical_process_roles TEXT NOT NULL DEFAULT '[]',
    max_process_depth INTEGER NOT NULL DEFAULT 1 CHECK (max_process_depth >= 1),
    expected_child_binaries TEXT NOT NULL DEFAULT '[]',
    spawns_interactive_shells INTEGER NOT NULL DEFAULT 0 CHECK (spawns_interactive_shells IN (0, 1)),
    spawns_interpreters INTEGER NOT NULL DEFAULT 0 CHECK (spawns_interpreters IN (0, 1)),
    network_scope TEXT NOT NULL CHECK (network_scope IN (
        'NETWORK_ISOLATED', 'LOOPBACK_ONLY', 'OUTBOUND_CLIENT', 'LISTEN_INBOUND', 'HYBRID'
    )),
    standard_ports TEXT NOT NULL DEFAULT '[]',
    allowed_write_locations TEXT NOT NULL DEFAULT '[]',
    expected_temporary_dirs TEXT NOT NULL DEFAULT '[]',
    monitors_filesystem INTEGER NOT NULL DEFAULT 0 CHECK (monitors_filesystem IN (0, 1)),
    lifecycle_type TEXT NOT NULL CHECK (lifecycle_type IN (
        'INTERACTIVE_GUI', 'DAEMON_BACKGROUND', 'EPHEMERAL_CLI', 'SCHEDULED_TASK', 'HELPER_UTILITY'
    )),
    typical_session_duration_sec REAL NOT NULL DEFAULT 0.0 CHECK (typical_session_duration_sec >= 0.0),
    clean_exit_rate REAL NOT NULL DEFAULT 1.0 CHECK (clean_exit_rate >= 0.0 AND clean_exit_rate <= 1.0),
    active_entitlements TEXT NOT NULL DEFAULT '[]',
    active_tcc_services TEXT NOT NULL DEFAULT '[]',
    behavior_fingerprint TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    provenance_source TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE,
    CONSTRAINT uq_app_behaviour_baseline UNIQUE (profile_urn)
);

CREATE TABLE IF NOT EXISTS application_behaviour_observations (
    observation_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    observation_type TEXT NOT NULL CHECK (observation_type IN (
        'PROCESS_SPAWN', 'NETWORK_SOCKET', 'FILESYSTEM_ACCESS', 'LIFECYCLE_EVENT', 'ENTITLEMENT_EXERCISED'
    )),
    observed_value TEXT NOT NULL,
    process_role TEXT,
    target_path TEXT,
    network_endpoint TEXT,
    timestamp TEXT NOT NULL,
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_mutation_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_mutation_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);
```
