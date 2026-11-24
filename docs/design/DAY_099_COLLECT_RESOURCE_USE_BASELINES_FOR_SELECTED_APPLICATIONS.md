# DAY 099 — Collect Resource-Use Baselines for Selected Applications

## 1. Architectural Purpose & Context
In modern desktop operating systems, applications display highly diverse resource consumption patterns. A lightweight utility daemon may consume 15 MB RSS and 0.1% CPU, whereas a multi-process web browser (e.g. Google Chrome) or an integrated development environment (e.g. VS Code, Xcode) frequently spans dozens of helper/renderer processes and allocates gigabytes of RAM.

To detect performance degradation, memory leaks, runaway loops, or anomalous process behaviour without disrupting the user, SYSTEM MIND X establishes **resource-use baselines** for profiled applications. These baselines record empirical statistical footprints (average RSS, peak RSS, average CPU, peak CPU, process count, thread count) across discrete execution states (`IDLE`, `ACTIVE`, `BACKGROUND`, `PEAK`, `AGGREGATE`).

### Architectural Challenges & Charter Guardrails
- **The Autonomous Kill/Throttle Trap (`SC-02`)**: Naive system maintenance tools often observe a spike in CPU or RAM and aggressively terminate or throttle user applications. Under charter invariant `SC-02`, all `USER_MANAGED` applications maintain sovereignty: resource baselines are strictly observational and diagnostic. Autonomous agents are forbidden from killing, suspending, or throttling user applications without explicit human approval.
- **The "Scan != Safe" Invariant (`SC-03`)**: An application operating within standard resource baselines is **not** inherently benign. Covert spyware, keyloggers, or dormant backdoors often intentionally consume negligible resources. Conversely, a legitimate compiler or video encoder will spike CPU to 100%. Resource baselines record physical consumption facts, never execution trustworthiness.
- **The Surveillance Threat (`SC-04`)**: Resource baseline collection must never be used as a pretext to inspect process memory buffers, capture window screenshots, log keystrokes, or inspect files in personal user folders (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`).
- **Zero Ambient Shell Authority (`SC-01`)**: All process metrics calculation, statistical updates, and database persistence execute purely in typed Python memory and parameterized SQLite without shell subprocess pipelines (`top -l 1 | grep ...`).

---

## 2. Core Architectural Invariants

| Invariant ID | Rule Name | Description |
|---|---|---|
| **INV-BASE-01** | Multi-State Baseline Taxonomy | Records resource metrics across discrete execution states (`IDLE`, `ACTIVE`, `BACKGROUND`, `PEAK`, `AGGREGATE`). |
| **INV-BASE-02** | Multi-Facet Statistical Baseline Metrics | Tracks average, peak, and minimum memory RSS, virtual memory, average and peak CPU %, average process count, and average thread count across a recorded sample window. |
| **INV-BASE-03** | Component Ownership & Sovereignty Protection (`SC-02`) | Baselines of `USER_MANAGED` and `VENDOR_MANAGED` applications inherit `is_user_managed_protected = True`. Autonomous agents are barred from throttling, terminating, or modifying user applications based on resource metrics (`is_autonomous_throttling_allowed = False`, `is_autonomous_termination_allowed = False`). |
| **INV-BASE-04** | Universal "Scan != Safe" Invariant (`SC-03`) | Enforced at SQLite schema level (`CHECK (scan_proves_safe = 0)` on `application_resource_baselines`), view level (`0 as scan_proves_safe` in `v_application_resource_baselines`), and Python dataclasses (`scan_proves_safe: bool = False`). Operating within baseline parameters never implies software safety or benign intent. |
| **INV-BASE-05** | Non-Surveillance Privacy Boundary (`SC-04`) | Collects only coarse numerical process metrics (PID, memory bytes, CPU %, thread count). Prohibits memory scraping, keystroke logging, screen capture, and inspection of user documents (`~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`). |
| **INV-BASE-06** | Zero Ambient Shell Authority (`SC-01`) | Pure Python telemetry ingestion and statistical calculation without invoking ambient shell tools (`top`, `ps`, `kill`). |
| **INV-BASE-07** | Incremental Baseline Accumulation | Computes running statistical baselines over empirical sample observations, tracking `sample_count`, `observation_window_seconds`, `first_sampled_at`, and `last_sampled_at`. |
| **INV-BASE-08** | Non-Blocking Forensic Deviation Analysis | Evaluates current resource usage against established baselines (`evaluate_resource_deviation`), returning deviation ratios and forensic descriptions without automatically killing or blocking benign user processes. |
| **INV-BASE-09** | Relational Persistence & Aggregation (Migration 0030) | Table `application_resource_baselines` with foreign key cascade to `application_profiles(profile_urn)` and covering indexes on `(app_id, execution_state)`. |

---

## 3. Data Contracts & Enums

### 3.1 `ExecutionState`
```python
class ExecutionState(str, Enum):
    """Discrete execution operational state for baseline classification."""
    IDLE = "IDLE"              # Quiescent state, background or idle foreground
    ACTIVE = "ACTIVE"          # Normal interactive user foreground execution
    BACKGROUND = "BACKGROUND"  # Minimized or running without user interaction
    PEAK = "PEAK"              # Heavy burst computation or high load
    AGGREGATE = "AGGREGATE"    # Multi-state composite average
```

### 3.2 `ApplicationResourceBaseline`
```python
@dataclass(frozen=True)
class ApplicationResourceBaseline:
    """Strongly typed resource-use baseline for an application in a specific execution state."""
    baseline_id: str
    device_id: str
    profile_urn: str
    app_id: str
    execution_state: ExecutionState
    sample_count: int
    observation_window_seconds: float
    avg_memory_rss_bytes: int
    peak_memory_rss_bytes: int
    min_memory_rss_bytes: int
    avg_memory_vms_bytes: int
    avg_cpu_percent: float
    peak_cpu_percent: float
    avg_process_count: float
    peak_process_count: int
    avg_thread_count: float
    is_user_managed_protected: bool
    first_sampled_at: str
    last_sampled_at: str
    scan_proves_safe: bool = False  # Charter Invariant SC-03: Scan != Safe
```

### 3.3 `ResourceSampleInput`
```python
@dataclass(frozen=True)
class ResourceSampleInput:
    """Telemetry sample input representing an instantaneous application resource observation."""
    app_id: str
    execution_state: ExecutionState = ExecutionState.ACTIVE
    memory_rss_bytes: int = 0
    memory_vms_bytes: int = 0
    cpu_percent: float = 0.0
    process_count: int = 1
    thread_count: int = 1
    sampled_at: Optional[str] = None
```

### 3.4 `ResourceDeviationResult`
```python
@dataclass(frozen=True)
class ResourceDeviationResult:
    """Outcome of evaluating current resource usage against established baseline."""
    app_id: str
    execution_state: ExecutionState
    is_anomalous: bool
    memory_deviation_factor: float
    cpu_deviation_factor: float
    process_deviation_factor: float
    is_user_managed_protected: bool
    is_autonomous_throttling_allowed: bool  # Strictly False for USER_MANAGED (SC-02)
    is_autonomous_termination_allowed: bool # Strictly False for USER_MANAGED (SC-02)
    rationale: str
    scan_proves_safe: bool = False          # Charter Invariant SC-03
```

---

## 4. Database Schema (Migration 0030)

```sql
CREATE TABLE IF NOT EXISTS application_resource_baselines (
    baseline_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    profile_urn TEXT NOT NULL REFERENCES application_profiles(profile_urn) ON DELETE CASCADE,
    app_id TEXT NOT NULL,
    execution_state TEXT NOT NULL CHECK (execution_state IN ('IDLE', 'ACTIVE', 'BACKGROUND', 'PEAK', 'AGGREGATE')),
    sample_count INTEGER NOT NULL DEFAULT 1 CHECK (sample_count >= 1),
    observation_window_seconds REAL NOT NULL DEFAULT 0.0 CHECK (observation_window_seconds >= 0.0),
    avg_memory_rss_bytes INTEGER NOT NULL CHECK (avg_memory_rss_bytes >= 0),
    peak_memory_rss_bytes INTEGER NOT NULL CHECK (peak_memory_rss_bytes >= 0),
    min_memory_rss_bytes INTEGER NOT NULL CHECK (min_memory_rss_bytes >= 0),
    avg_memory_vms_bytes INTEGER NOT NULL DEFAULT 0 CHECK (avg_memory_vms_bytes >= 0),
    avg_cpu_percent REAL NOT NULL CHECK (avg_cpu_percent >= 0.0),
    peak_cpu_percent REAL NOT NULL CHECK (peak_cpu_percent >= 0.0),
    avg_process_count REAL NOT NULL DEFAULT 1.0 CHECK (avg_process_count >= 1.0),
    peak_process_count INTEGER NOT NULL DEFAULT 1 CHECK (peak_process_count >= 1),
    avg_thread_count REAL NOT NULL DEFAULT 1.0 CHECK (avg_thread_count >= 1.0),
    is_user_managed_protected INTEGER NOT NULL DEFAULT 1 CHECK (is_user_managed_protected IN (0, 1)),
    first_sampled_at TEXT NOT NULL,
    last_sampled_at TEXT NOT NULL,
    scan_proves_safe INTEGER NOT NULL DEFAULT 0 CHECK (scan_proves_safe = 0),
    CONSTRAINT uq_app_baseline_state UNIQUE (profile_urn, execution_state)
);
```
