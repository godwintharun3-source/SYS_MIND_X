# DAY 112 — Documentation Ingestion with Source and Version Metadata Architecture

## 1. Objective & Scope
Build the documentation ingestion pipeline (`src/system_mind/knowledge/ingestion.py` and Migration `0039`) atop Day 111's five-tier knowledge trust policy firewall ([trust_policy.py](file:///Users/tharungodwin/Downloads/SYSTEM_MIND_ANTIGRAVITY_365_DAY_PACK/src/system_mind/knowledge/trust_policy.py)). Every ingested document carries verifiable source provenance, publisher/product attribution, platform scope, OS/product/document version lineage, SHA-256 integrity hash, and sanitized payload content while enforcing `SC-01`..`SC-05` and `ENG-11`.

## 2. Core Pipeline & Version Lineage
1. **Policy-First Admission Gate (Zero Unscreened Reads)**:
   - Before any local file is opened or any payload persisted, `DocumentationIngestor` validates metadata, URI/path (`SC-04`), format extensions, size bounds (`<= max_document_bytes`), and full-body risks (`KnowledgeIngestionPolicyEngine.evaluate_candidate()`).
   - If policy returns `DENY`, the decision is recorded in `knowledge_ingestion_decisions` (Migration `0038`) and zero document content enters `knowledge_documents`.
2. **HTML / Script Stripping & Secret Scrubbing**:
   - HTML inputs (`KnowledgeContentFormat.HTML_SANITIZED`) pass through a pure-Python `HTMLParser` extractor that discards `<script>` and `<style>` blocks cleanly and collapses markup into readable text.
   - Full-body text is screened via `KnowledgeIngestionPolicyEngine.screen_text_content()` so embedded secrets/tokens or prompt-injection directives anywhere in a large document are caught before storage.
3. **Immutable SHA-256 Deduplication & Version History**:
   - Content hash (`content_sha256`) + `(source_id, doc_version)` deduplicates repeat ingestions idempotently (`DEDUPLICATED`).
   - New document versions or modified digests record a new `DocumentVersionRecord` linking `supersedes_version_id` (`VERSION_UPDATED`), retaining historical versions for later Day 120 freshness and version-compatibility queries.

## 3. Core Invariants
- **`INV-INGEST-01` (Zero Unchecked Admission)**: Every document must hold a linked `decision_id` from `KnowledgeIngestionPolicyEngine`.
- **`INV-INGEST-02` (Zero Binary/Untrusted Execution, `SC-01` / `NG-04`)**: Local reads cap at `max_document_bytes + 1`, reject null bytes (`\x00`), never `exec()`/`eval()`/`shell=True`, and enforce `is_executable = False`.
- **`INV-INGEST-03` (Full-Body Injection Quarantine & Secret Denial, `THREAT-02`)**: Prompt-injection content sets `ingestion_status=QUARANTINED` (`can_ground_planner=False`, omitted from default `list_documents(include_quarantined=False)`). Raw secret leaks reject ingestion (`REJECTED`/`DENY`) with redacted previews.
- **`INV-INGEST-04` (Privacy & Policy Segregation, `SC-02` / `SC-03` / `SC-04`)**: Enforced via SQLite `CHECK (scan_proves_safe = 0)`, `CHECK (can_bypass_policy_gate = 0)`, `CHECK (is_executable = 0)`, and `SC-04` pre-open path blocks.

## 4. Explicit I/O, Error States, Permissions & Platform Behavior
| Input / Condition | Output / Status | Error / Fallback Semantics |
|---|---|---|
| Verified local/remote doc matching trust policy | `DocumentationIngestionResult(status=INGESTED)` | Stores doc + initial `DocumentVersionRecord` |
| Duplicate `(source_id, doc_version, content_sha256)` | `status=DEDUPLICATED` | Returns existing record without duplicating version row |
| Updated `doc_version` or `content_sha256` for `source_id` | `status=VERSION_UPDATED` | Links `supersedes_version_id` cleanly |
| Prompt-injection or untrusted web content | `status=QUARANTINED`, `can_ground_planner=False` | Excluded from trusted planner queries by default |
| `SC-04` personal folder/URI, executable binary/null bytes, secret leak, `PermissionError`, or missing file | `status=REJECTED` | Zero partial corruption; structured `warnings` surfaced (`FileNotFoundError`/`PermissionError` handled gracefully) |
| Platform requirements | Pure Python stdlib (`html.parser`, `hashlib`, `sqlite3`) | Identical behavior across macOS, Windows, and Linux; zero elevated privileges |
