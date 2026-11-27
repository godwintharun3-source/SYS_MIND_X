# DAY 113 — OS Documentation Connector Interfaces

## 1. Objective & Scope
Define strongly typed, platform-segregated **OS documentation connector interfaces** (`src/system_mind/knowledge/os_connectors.py`) and reversible catalog/sync persistence (`Migration 0040`), continuing Milestone 7 (`ENG-11`) atop Day 111 (`trust_policy.py`) and Day 112 (`ingestion.py`).

Every supported first-release platform target from `PlatformMatrixRegistry` (`MACOS_APPLE_SILICON`, `WINDOWS_11_X64`, `UBUNTU_LTS_X64`, `NIXOS_VM`) exposes an explicit read-only connector implementing the abstract `OSDocumentationConnector` interface, producing `DocumentationSourceMetadata` descriptors that flow **strictly through** `DocumentationIngestor` and `KnowledgeIngestionPolicyEngine`.

## 2. Interface Architecture
1. **Abstract Base Contract (`OSDocumentationConnector`)**:
   - `connector_id`, `target_platform` (`DocumentPlatformScope`), `platform_target_id` (`PlatformTargetId`), `display_name`, `mock_mode`.
   - `probe_capability(host_platform=..., root_override=...) -> OSConnectorCapabilityReport`: Explicitly reports `CapabilityStatus` (`SUPPORTED`, `PARTIAL`, `UNSUPPORTED`, `MOCK_ONLY`), native doc API/roots, permission requirements, limitations, and structured `OSConnectorErrorCode`.
   - `discover_sources(limit=100, root_override=...) -> OSConnectorDiscoveryResult`: Returns discovered `OSDocConnectorSourceDescriptor` entries (or an explicit unsupported/permission/privacy error state) via pure-Python static inspection without invoking shells (`man`, `apropos`, `powershell`, `nix-doc`).
   - `fetch_document(source_id, root_override=...) -> OSDocFetchOutcome`: Returns read-only documentation payloads with byte limits, NUL-byte checks, `SC-04` path validation, and explicit failure codes.
   - `sync_into_ingestor(ingestor, limit=50, root_override=...) -> OSConnectorSyncSummary`: Bridges discovery + fetch into `DocumentationIngestor.ingest_local_file` / `ingest_text`, ensuring every document receives a `KnowledgeIngestionPolicyEngine` verdict (`decision_id`) and SHA-256 version lineage.
2. **Concrete Platform & Mock Connectors**:
   - `MacOSDocumentationConnector` (`MACOS_APPLE_SILICON` / `MACOS`): Reads passive system manuals (`/usr/share/man`) or verified `root_override` fixtures on macOS; reports `MOCK_ONLY` in mock mode or `UNSUPPORTED` on non-Darwin hosts.
   - `WindowsDocumentationConnector` (`WINDOWS_11_X64` / `WINDOWS`): Models Windows reference/module help roots and `learn.microsoft.com` OS specs; reports `UNSUPPORTED` on non-Windows hosts unless `mock_mode=True` (`MOCK_ONLY`) or test fixture `root_override` is supplied for static parsing.
   - `UbuntuDocumentationConnector` (`UBUNTU_LTS_X64` / `LINUX`): Models `/usr/share/man`, `/usr/share/doc`, `ubuntu.com`, `kernel.org`, `man7.org`; reports `UNSUPPORTED` on non-Linux hosts unless `mock_mode=True` (`MOCK_ONLY`) or controlled `root_override`.
   - `NixOSDocumentationConnector` (`NIXOS_VM` / `NIXOS`): Models `/run/current-system/sw/share/doc`, `nixos.org` declarative OS manual specs; reports `UNSUPPORTED` on non-NixOS hosts unless `mock_mode=True` (`MOCK_ONLY`) or controlled `root_override`.
3. **Central Registry (`OSDocumentationConnectorRegistry`)**:
   - Registers platform connectors, runs non-privileged capability probes across all 4 matrix targets (`probe_all`), and coordinates policy-gated synchronization into `DocumentationIngestor` + `OSConnectorStore` (Migration `0040`).

## 3. Invariants
- **`INV-OSCONN-01` (Zero Ambient Shell / Static Read-Only, `SC-01`)**: No `subprocess`, `os.system`, `man`, `curl`, `powershell`, or binary execution during probe, discovery, fetch, or sync.
- **`INV-OSCONN-02` (Mandatory Policy & Ingestion Funnel, `SC-02`)**: Connectors never bypass `KnowledgeIngestionPolicyEngine` or `DocumentationIngestor`; `can_bypass_policy_gate = False` and `can_execute_untrusted = False` are invariant at Python dataclass, SQLite table, and SQLite view levels.
- **`INV-OSCONN-03` (Universal `Scan != Safe`, `SC-03`)**: All capability reports, descriptors, fetch outcomes, and sync summaries enforce `scan_proves_safe = False` (`CHECK (scan_proves_safe = 0)`).
- **`INV-OSCONN-04` (Privacy Perimeter, `SC-04`)**: `root_override` or discovered local paths targeting `~/Documents`, `~/Desktop`, `~/Downloads`, `~/.ssh`, etc. fail immediately with `OSConnectorErrorCode.PRIVACY_BOUNDARY_BLOCKED`.
- **`INV-OSCONN-05` (Honest Platform Matrix Parity, `AG-05`)**: Non-matching host platforms must return `CapabilityStatus.UNSUPPORTED` (or `MOCK_ONLY` only when explicitly instantiated in mock simulation mode), never spoofing `SUPPORTED`.

## 4. Explicit I/O, Error States, Permission Requirements & Platform Matrix
| Scenario | Capability / Error State | Behavior |
|---|---|---|
| Native OS matching connector host (non-privileged read of system docs) | `SUPPORTED` / `PARTIAL`, `error=NONE` | Static directory/file read within `max_document_bytes`, standard FS read permission only |
| Explicit `mock_mode=True` simulation connector | `MOCK_ONLY`, `error=NONE` | Deterministic offline OS manual fixtures tagged `MOCK_ONLY` |
| Connector queried on mismatched host without `mock_mode` or fixture override | `UNSUPPORTED`, `error=UNSUPPORTED_HOST` | Graceful empty discovery, no fake OS docs |
| Missing system manual root | `PARTIAL` or `UNSUPPORTED`, `error=ROOT_NOT_FOUND` | Structured error report without crash |
| Unreadable file/directory (`PermissionError`) | `PARTIAL`, `error=PERMISSION_DENIED` | Records error explicitly; continues without privilege escalation |
| `root_override` in excluded personal path (`SC-04`) | `UNSUPPORTED`, `error=PRIVACY_BOUNDARY_BLOCKED` | Zero filesystem traversal or file reads performed |
| Binary/NUL payload or oversized file | Fetch `status=BINARY_REJECTED` / `SIZE_EXCEEDED` | Rejected before ingestion without execution |
