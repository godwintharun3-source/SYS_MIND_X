# Architecture Design: Detecting Behaviour Deviations Without Blocking Benign Changes (Day 104)

## 1. Context & Purpose
In SYSTEM MIND X, Day 103 established comprehensive empirical behavior baseline records (`ApplicationBehaviourBaseline`) across five orthogonal operational facets: process spawning hierarchy, network communication scope, filesystem interaction boundaries, execution lifecycle patterns, and privilege/entitlement engagement.

Day 104 introduces the **Behavioural Deviation Detection Engine** (`ApplicationDeviationDetector`). Its central objective is:
> **Detect deviations from baseline without automatically blocking benign changes.**
> Understand installed applications, ownership, publishers, dependencies, permissions, and observed behaviour without invasive user surveillance.

A fundamental flaw of legacy endpoint protection and overzealous behavioral agents is disruption: automatically killing, blocking, or throttling benign software updates, developer workflows, local test runners, or legitimate feature additions when they deviate from historical patterns. In accordance with the SYSTEM MIND X Charter:
1. **The AI model is a planner and explainer, not an authoritative execution broker:** Deviations generate structured alerts, anomaly metrics, and explanatory evidence for human review, never unilateral destructive operations.
2. **Component Ownership Sovereignty (`SC-02`):** Applications managed by the user (`USER_MANAGED`) or vendors (`VENDOR_MANAGED`) must never be autonomously killed, suspended, throttled, or blocked (`is_autonomous_blocking_allowed = False`).
3. **Benign Adaptation vs. Suspicious Anomalies:** The engine distinguishes between routine evolutionary drift (e.g., an IDE spawning a newly installed compiler toolchain, or a dev server binding port 3001 instead of 3000) and suspicious operational divergence (e.g., a local calculator spawning interactive shells or establishing outbound network connections).
4. **Universal 'Scan != Safe' Invariant (`SC-03`):** Detecting zero deviations or classifying a change as benign records empirical consistency; it **never** proves that an application is benign, malware-free, or trustworthy. This is enforced at the SQLite schema level (`CHECK (scan_proves_safe = 0)`), view level, and Python dataclass level (`scan_proves_safe: bool = False`).
5. **Non-Surveillance Privacy Boundary (`SC-04`):** Deviation detection operates strictly on structural runtime metadata (process roles, port numbers, protocol classifications, bundle directories). It is **strictly prohibited** from inspecting user documents (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`, `.docx`, `.pdf`, `.pages`), capturing keystrokes, recording screens, or snooping network packet payloads.
6. **Zero Ambient Shell Authority (`SC-01`):** All deviation analysis, statistical comparison, anomaly scoring, and persistence execute in pure Python using parameterized SQL without spawning shell processes (`lsof`, `kill`, `pkill`, `launchctl`).

---

## 2. Invariants & Safety Constraints

- **`INV-DEV-01` (Non-Disruptive Operational Guarantee):** Autonomous blocking, process killing, or execution suspension is strictly prohibited (`is_autonomous_blocking_allowed = False`). Deviations surface structured, contextualized observations for human evaluation without interrupting running software.
- **`INV-DEV-02` (Component Ownership Sovereignty - `SC-02`):** Applications classified as `USER_MANAGED` and `VENDOR_MANAGED` inherit `is_user_managed_protected = True`. Autonomous agents are barred from taking disruptive enforcement actions against user software.
- **`INV-DEV-03` (Universal 'Scan != Safe' Invariant - `SC-03`):** Enforced at SQLite schema check constraint level (`CHECK (scan_proves_safe = 0)` on `application_behaviour_deviations`), view level (`0 AS scan_proves_safe` in `v_application_deviation_summary`), and Python dataclasses (`scan_proves_safe: bool = False`). Conforming to a baseline or having zero deviations never implies software safety or immunity from vulnerability.
- **`INV-DEV-04` (Non-Surveillance Privacy Boundary - `SC-04`):** `validate_privacy_boundary` restricts deviation evaluation strictly to application bundles, system frameworks, and application support directories. Telemetry targeting personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`) or user document formats (`.docx`, `.pdf`, `.pages`) is strictly prohibited and raises `ValueError`. Zero packet payload capture, screen capture, or keystroke recording.
- **`INV-DEV-05` (Zero Ambient Shell Authority - `SC-01`):** All deviation comparisons, rule evaluations, scoring, and database queries execute in pure Python using parameterized SQL without spawning shell processes (`lsof`, `netstat`, `ps`, `kill`).
- **`INV-DEV-06` (Multi-Facet Deviation Coverage):** Evaluates observations against all five behavioral baseline facets:
  - Process Spawning (unexpected child binaries, tree depth overflow, unauthorized shell/interpreter spawning).
  - Network Scope (isolated apps opening sockets, loopback escaping to external internet, unapproved ports).
  - Filesystem Interaction (writes targeting unapproved directories outside support/caches).
  - Execution Lifecycle (abnormal session duration, elevated crash frequency).
  - Privilege Use (unauthorized entitlement or TCC capability activation).
- **`INV-DEV-07` (Benign Adaptation Classification):** Classifies deviations into explicit verdicts (`BENIGN_EXPANSION`, `UNUSUAL_DRIFT`, `SUSPICIOUS_ANOMALY`) and computes whether an event is a candidate for baseline adaptation (`is_benign_adaptation_candidate: bool`), preventing alert fatigue.
- **`INV-DEV-08` (Relational Integrity & Cascade):** Foreign key references to `application_profiles(profile_urn)` with `ON DELETE CASCADE` guarantee that deleting an application profile cleanses all associated deviation records.

---

## 3. Data Taxonomy & Domain Models

### 3.1 Deviation Severity (`DeviationSeverity`)
| Severity | Description | Action Required |
| :--- | :--- | :--- |
| `INFO` | Minor novelty or routine update drift | Logged for statistical baseline adaptation |
| `LOW` | Minor deviation within plausible operational boundaries | Informative record in activity history |
| `MEDIUM` | Noticeable deviation from established baseline | Surfaced in operator security dashboard |
| `HIGH` | Significant departure from expected security boundaries | Highlighted for operator review (non-blocking) |
| `CRITICAL` | Severe boundary violation (e.g. isolated utility executing shells) | Urgent operator alert (non-blocking) |

### 3.2 Deviation Category (`DeviationCategory`)
| Category | Behavioral Facet Targeted | Example Trigger |
| :--- | :--- | :--- |
| `PROCESS_SPAWNING` | Child binaries, tree depth, shells, interpreters | Calculator spawning `/bin/sh` or `curl` |
| `NETWORK_ACTIVITY` | Sockets, ports, DNS, network scope | TextEdit opening outbound socket to external IP |
| `FILESYSTEM_ACCESS`| Directory write targets, temporary folders | Application writing directly to `/etc` or system roots |
| `EXECUTION_LIFECYCLE`| Session duration, crash rates | Background utility crashing repeatedly |
| `PRIVILEGE_USE` | Entitlements, TCC permissions | Camera TCC accessed by app without prior camera baseline |

### 3.3 Deviation Verdict (`DeviationVerdict`)
- `BENIGN_EXPANSION`: Natural software evolution (e.g. dev server opening port 3001 instead of 3000, or IDE running newly installed compiler). Candidate for baseline update.
- `UNUSUAL_DRIFT`: Mild divergence in timing, process depth, or connection patterns.
- `SUSPICIOUS_ANOMALY`: Definite divergence contrary to declared application purpose and baseline constraints.

---

## 4. Relational Schema Architecture (Migration 0035)

```sql
CREATE TABLE IF NOT EXISTS application_behaviour_deviations (
    deviation_id TEXT PRIMARY KEY,
    profile_urn TEXT NOT NULL,
    app_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'PROCESS_SPAWNING', 'NETWORK_ACTIVITY', 'FILESYSTEM_ACCESS',
        'EXECUTION_LIFECYCLE', 'PRIVILEGE_USE'
    )),
    severity TEXT NOT NULL CHECK (severity IN (
        'INFO', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'
    )),
    verdict TEXT NOT NULL CHECK (verdict IN (
        'BENIGN_EXPANSION', 'UNUSUAL_DRIFT', 'SUSPICIOUS_ANOMALY'
    )),
    observed_value TEXT NOT NULL,
    baseline_expectation TEXT NOT NULL,
    anomaly_score REAL NOT NULL CHECK (anomaly_score >= 0.0 AND anomaly_score <= 1.0),
    is_benign_adaptation_candidate INTEGER NOT NULL DEFAULT 0 CHECK (is_benign_adaptation_candidate IN (0, 1)),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    is_autonomous_blocking_allowed INTEGER NOT NULL DEFAULT 0 CHECK (is_autonomous_blocking_allowed = 0),
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    detected_at TEXT NOT NULL,
    explanation TEXT NOT NULL,
    FOREIGN KEY (profile_urn) REFERENCES application_profiles (profile_urn) ON DELETE CASCADE
);
```
