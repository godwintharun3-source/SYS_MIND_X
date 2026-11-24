# Design Note: Day 078 — Track File Creation and Modification Events from Monitored Roots

## 1. Architectural Objective & Context

SYSTEM MIND X maintains a persistent, temporal, provenance-aware digital twin of host computing state. Filesystem nodes represent the static data and executable assets residing on storage volumes. Every application bundle, system service configuration, user document, script, and dynamic library exists as a filesystem entity.

Tracking file creation, modification, deletion, and relocation events within explicitly bounded monitored roots is critical for:
1. **Software & Configuration Change Intelligence**: Detecting when new executables, scripts, or configuration files (`/Applications`, `/Library/LaunchDaemons`, `/etc`) are created or altered.
2. **Strict Privacy Boundary Enforcement (`SC-04`)**: SYSTEM MIND X operates under a strict privacy perimeter. Monitored roots are explicitly declared (e.g. system binaries, application roots, service definitions). Personal user directories (`~/Documents`, `~/.ssh`, `~/.gnupg`, `~/Downloads`, keychains) are strictly excluded by default from automated collection.
3. **Privacy-Preserving Entity Identification (`INV-FILE-01`)**: Entity identifiers for filesystem nodes employ deterministic cryptographic path digests (`urn:systemmind:file:<device_id_8>:<volume_id_8>:<path_hash_16>`), ensuring unique identification while protecting file path privacy.
4. **Integration with File Trust Policy (`SC-03`)**: Every detected file event captures `FileTrustState` (`UNTRUSTED_UNKNOWN`, `QUARANTINED`, `SYSTEM_CORE_IMMUTABLE`, etc.) and `FileCategory` (`EXECUTABLE_BINARY`, `SYSTEM_CONFIGURATION`, etc.). The digital twin records factual existence; "Scan != Safe" is strictly enforced.
5. **Point-in-Time Filesystem Reconstruction (`INV-FILE-07`)**: Allowing operators and governance engines to query the exact set and version of files existing within any monitored root at any historical epoch timestamp $T$.

---

## 2. Telemetry Channels & Observation Strategies

File mutations are observed through two complementary telemetry channels:

```
+--------------------------------------------------------------------------------+
|                            FILE TELEMETRY CHANNELS                             |
+--------------------------------------------------------------------------------+
             |                                                  |
             v                                                  v
+-------------------------------+              +---------------------------------+
|  Channel A: Periodic Root     |              |  Channel B: Real-Time Event     |
|  Snapshot Diffing (Polling)   |              |  Stream (macOS FSEvents/inotify)|
+-------------------------------+              +---------------------------------+
             |                                                  |
             +------------------------+-------------------------+
                                      |
                                      v
+--------------------------------------------------------------------------------+
|                           FILE LIFECYCLE TRACKER                               |
|        (Monitored Root Filtering, Privacy Exclusions, Hash Computation)        |
+--------------------------------------------------------------------------------+
                                      |
     +--------------------------------+--------------------------------+
     |                                |                                |
     v                                v                                v
+--------------------------+   +--------------------------+   +------------------+
| Relational Lifecycle Log |   | Append-Only Event Store  |   | In-Memory Digital|
| (file_lifecycle_         |   | (SystemEventStore with   |   | Twin Graph       |
|  events table, mig 0013) |   |  SHA-256 Hash Chaining)  |   | (DigitalTwinGraph|
+--------------------------+   +--------------------------+   +------------------+
```

### Channel A: Periodic Root Snapshot Diffing
- Scans configured monitored roots (e.g. `/Applications`, `/Library/LaunchDaemons`, `/etc/system-mind`).
- Diffs file metadata (path, size, mtime, sha256) across consecutive scans $S_t$ and $S_{t+1}$:
  - **Created**: Path present in $S_{t+1}$ but absent in $S_t$.
  - **Modified**: Path present in both, but `file_size_bytes`, `mtime`, or `sha256_hash` has mutated.
  - **Deleted**: Path present in $S_t$ but absent in $S_{t+1}$.
  - **Renamed / Moved**: Content hash matches across an unlinked path in $S_t$ and a new path in $S_{t+1}$.

### Channel B: Real-Time Filesystem Change Notifications (FSEvents / inotify)
- Consumes real-time notifications from native kernel subsystems:
  - macOS: Apple FSEvents stream with item-level flags (`ITEM_CREATED`, `ITEM_MODIFIED`, `ITEM_REMOVED`, `ITEM_RENAMED`, `ITEM_INODE_META_MOD`).
  - Linux: `fanotify` or `inotify` watches.
- Filters paths against `monitored_roots` and `privacy_exclusions` before emitting events.

---

## 3. Monitored Roots & Privacy Perimeters

SYSTEM MIND X enforces strict boundary rules:
- **Default Monitored Roots**:
  - `/Applications` and `/System/Applications` (Application bundles)
  - `/Library/LaunchDaemons` and `/Library/LaunchAgents` (System services)
  - `/etc` and `/usr/local/etc` (System configurations)
  - `/tmp` (Transient execution payloads)
- **Default Privacy Exclusions**:
  - `~/.ssh` (SSH private keys and known hosts)
  - `~/.gnupg` (GPG keyrings)
  - `~/Library/Keychains` (Credential databases)
  - `~/.aws`, `~/.config/gcloud`, `~/.azure` (Cloud credentials)
  - `~/Documents`, `~/Downloads`, `~/Desktop` (Personal documents)
  - `**/.env`, `**/*.pem`, `**/*.key` (Secrets and certificates)

---

## 4. File Lifecycle Event Taxonomy

| Event Type | Description | Digital Twin Action |
|---|---|---|
| `FILE_CREATED` | New file or directory materialized in monitored root | Register new `TwinEntity` (`TwinEntityType.FILESYSTEM_NODE`), link `HOST -> CONTAINS -> FILE` |
| `FILE_MODIFIED` | File content, size, or cryptographic hash mutated | Update `TwinEntity` attributes (size, sha256, mtime), record mutation history |
| `FILE_DELETED` | File unlinked or removed from monitored root | Mark entity stale (`is_stale = True`, `stale_reason = "FILE_DELETED"`), never delete from graph history |
| `FILE_RENAMED` | File path renamed or relocated | Update canonical path attribute, link previous path in event |
| `FILE_METADATA_MODIFIED` | Permissions, flags, or extended attributes mutated | Update metadata attributes while retaining content hash |

---

## 5. Mathematical & Data Invariants

1. **Privacy-Preserving Canonical URN Derivation (`INV-FILE-01`)**:
   - Every file entity references a canonical URN derived via:
     $$\text{URN} = \text{urn:systemmind:file:}\langle\text{device\_id}_{:8}\rangle{:}\langle\text{volume\_id}_{:8}\rangle{:}\langle\text{sha256}(\text{normpath}(\text{canonical\_path}))_{:16}\rangle$$
   - Path hashing ensures globally unique entity identification without exposing full path details in raw identifiers.
2. **Monitored Root Containment (`INV-FILE-02`)**:
   - Every file lifecycle event must strictly originate from a declared `monitored_root`.
   - Any path matching configured `privacy_exclusions` is rejected prior to ingestion.
3. **Component Ownership Isolation (`SC-02` / `INV-FILE-03`)**:
   - All file events categorize ownership into `SYSTEM_MANAGED`, `VENDOR_MANAGED`, or `USER_MANAGED`.
   - User files are tracked in read-only observation mode with zero autonomous modification or deletion.
4. **Universal "Scan != Safe" Invariant (`SC-03` / `INV-FILE-04`)**:
   - Strictly enforced at SQLite database constraint level (`CHECK (scan_proves_safe = 0)`) and in Python dataclasses (`scan_proves_safe: bool = False`).
   - Logging a file event records physical modification, never safety or benign intent.
5. **Cryptographic Event-Store Hash Chaining (`INV-FILE-05`)**:
   - Every file lifecycle transition bridges to `SystemEventStore`, maintaining SHA-256 hash chaining across consecutive blocks.
6. **Non-Destructive Graph History (`INV-FILE-06`)**:
   - Deleted files are marked stale (`is_stale = True`), retaining their mutation history and deletion timestamp, and are **never deleted from graph history**.
7. **Point-in-Time Reconstruction Invariant (`INV-FILE-07`)**:
   - For any query timestamp $T$, a file is present in a monitored root if and only if:
     $$\text{created\_epoch\_ms} \le T \land (\text{deleted\_epoch\_ms} \text{ IS NULL} \lor \text{deleted\_epoch\_ms} > T)$$
8. **Zero Ambient Shell Authority (`SC-01` / `INV-FILE-08`)**:
   - All file tracking, diffing, and database operations execute purely in-memory via parameterized SQL with `shell=False`.
