# DAY 111 — Knowledge-Source Trust Levels & Ingestion Policy Architecture

## 1. Objective & Architectural Context
Day 111 launches **Milestone 7: Knowledge, retrieval and cognitive planning** (`ENG-11` in [contracts.py](file:///Users/tharungodwin/Downloads/SYSTEM_MIND_ANTIGRAVITY_365_DAY_PACK/src/system_mind/engines/contracts.py), `ADR-021`/`ADR-023` AI/Native Split) by defining hierarchical knowledge-source trust levels and a deterministic, non-LLM ingestion policy firewall.

SYSTEM MIND X treats **all external content as untrusted data, never executable instructions or OS authority**. Retrieved or ingested knowledge can ground read-only explanations and help synthesize typed `ActionContract` proposals, but can NEVER trigger shell commands, elevate AI Cognitive Plane (`Zone 2`) privileges, or bypass `USER_MANAGED`/`VENDOR_MANAGED` update exclusions (`SC-02`).

## 2. Trust Level Hierarchy & Tier Rules
| Trust Level | Trust Zone | Confidence Cap | Requirements | Planner Grounding Policy |
|---|---|---|---|---|
| `OS_SYSTEM_AUTHORITATIVE` | `ZONE_5_KERNEL_HARDWARE` / `ZONE_3_POLICY_ENGINE` | `1.00` | Cryptographic signature / verified local OS doc root / HTTPS official vendor domain | Allowed (`ALLOW`); passive reference only |
| `LOCAL_SYSTEM_MIND_SCHEMA` | `ZONE_3_POLICY_ENGINE` | `0.90` | Verified repo hash/schema inside SYSTEM MIND X | Allowed (`ALLOW`); passive reference only |
| `VENDOR_VERIFIED` | `ZONE_1_USER_SPACE` | `0.85` | HTTPS + checksum/signature or curated vendor feed | Allowed (`ALLOW`); downgrades to `QUARANTINE` if unsigned/insecure |
| `USER_APPROVED_WORKSPACE` | `ZONE_1_USER_SPACE` | `0.70` | Explicit `user_consent_granted=True` AND outside `SC-04` personal/credential dirs | `ALLOW_WITH_SANITIZATION`; rejected if consent missing |
| `UNTRUSTED_EXTERNAL` | `ZONE_0_UNTRUSTED_EXTERNAL` | `0.20` | Third-party blogs, unverified URLs, arbitrary downloads | Quarantined by default or heavily sanitized (`QUARANTINE`/`DENY`); never trusted |

## 3. Core Safety Invariants
- **`INV-KNOW-01` (Deterministic Non-LLM Policy Gate, `SC-01` / `ADR-023`)**: Trust classification and ingestion verdicts execute in pure Python without LLM calls, ambient shell invocation, or binary execution.
- **`INV-KNOW-02` (No Self-Promotion Above Provenance)**: Claiming `OS_SYSTEM_AUTHORITATIVE` or `VENDOR_VERIFIED` on an unverified HTTP, local unknown, or mismatched domain source NEVER grants that trust level; effective trust fails safe downward (`UNTRUSTED_EXTERNAL` / `DENY`).
- **`INV-KNOW-03` (Executable, Secret & Prompt-Injection Defense, `THREAT-02` / `NG-04`)**: Binaries/scripts (`.sh`, `.exe`, `.pkg`, `.dmg`, `.app`, `.ps1`, `.bat`), secret/key files (`.pem`, `.key`, `.env`), oversized payloads (`> 10 MiB`), loopback/SSRF URLs, leaked credential tokens, and embedded command/prompt-injection directives trigger `DENY` or `QUARANTINE`.
- **`INV-KNOW-04` (Non-Surveillance Privacy Perimeter, `SC-04` / `ENG-11`)**: Reuses `validate_usage_path_boundary` (plus `file://` URI decoding) to hard-block `~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.kube`, and personal document formats (`.docx`, `.pdf`, `.pages`, `.xlsx`).
- **`INV-KNOW-05` (Universal `Scan != Safe` & No Policy Bypass, `SC-03` / `SC-02`)**: Database schema constraints (`CHECK (scan_proves_safe = 0)`, `CHECK (can_bypass_policy_gate = 0)`), Python dataclasses, and audit reports permanently record `scan_proves_safe = False` and `can_bypass_policy_gate = False`.

## 4. Explicit Inputs, Outputs, Error States & Platform Behavior
| Input / Condition | Output / Verdict | Error / Fallback Semantics |
|---|---|---|
| Verified OS/Vendor/Schema doc in allowed format (`md`, `txt`, `json`, `yaml`, `man`) | `IngestionPolicyDecision(verdict=ALLOW)` | Unknown format triggers `DENY` |
| `file://` or path inside `~/Documents` / `~/.ssh` / `.pdf` | `verdict=DENY` (`ERR_PRIVACY_BOUNDARY_SC04`) | Zero file reads attempted |
| Claimed `OS_SYSTEM_AUTHORITATIVE` / `VENDOR_VERIFIED` over `http://` or untrusted host | `verdict=DENY` or downgrade to `QUARANTINE` | Fails safe downward; logged in SQLite audit table |
| Raw token/secret or injection pattern in preview snippet | Redacted snippet + `QUARANTINE` (`ERR_PROMPT_INJECTION_DETECTED` / `ERR_SECRET_LEAK_DETECTED`) | Never persisted unredacted; never executed |
| Remote SSRF (`127.0.0.1`, `169.254.169.254`, `10.0.0.0/8`, `::1`) | `verdict=DENY` (`ERR_UNSAFE_NETWORK_TARGET`) | Blocked before any fetcher runs |
| Platform / Permission constraints | Pure Python policy evaluation; requires zero elevated privileges | Identical semantics across macOS, Windows, Linux, and unentitled sandboxes (`AG-05`) |
