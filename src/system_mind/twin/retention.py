"""Database retention, compaction, and online hot backup engine for the Digital Twin.

Enforces:
- INV-RET-01: Deterministic tiered retention per telemetry domain
- INV-RET-02: Active state preservation (active processes and files are never purged)
- INV-RET-03: Cryptographic immutability of append-only ledgers (system_events hash chain intact)
- INV-RET-04: Non-blocking online hot backup via native SQLite backup API
- INV-RET-05: Cryptographic integrity verification via SHA-256 digests and PRAGMA integrity_check
- INV-RET-06: Compaction and freelist reclamation via WAL checkpoint and VACUUM
- INV-RET-07: Auditability and charter safety invariants (SC-03: scan_proves_safe = False)
- INV-RET-08: Zero ambient shell authority (SC-01: purely in-memory / C API bindings)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import uuid

from system_mind.core.types import ComponentOwnership

logger = logging.getLogger(__name__)


class MaintenanceRunType(str, Enum):
    """Categorization of database maintenance operations."""

    RETENTION_PRUNE = "RETENTION_PRUNE"
    COMPACTION_VACUUM = "COMPACTION_VACUUM"
    BACKUP_SNAPSHOT = "BACKUP_SNAPSHOT"
    INTEGRITY_CHECK = "INTEGRITY_CHECK"
    FULL_MAINTENANCE = "FULL_MAINTENANCE"


class MaintenanceStatus(str, Enum):
    """Execution status of a database maintenance run."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"


class BackupType(str, Enum):
    """Categorization of database backups."""

    FULL_ONLINE = "FULL_ONLINE"
    SCHEDULED_HOT = "SCHEDULED_HOT"
    MANUAL_SNAPSHOT = "MANUAL_SNAPSHOT"


@dataclass(frozen=True)
class RetentionPolicyConfig:
    """Strongly typed configuration for a domain retention policy."""

    policy_id: str
    domain_name: str
    target_table: str
    retention_days: int
    is_enabled: bool = True
    last_pruned_epoch_ms: Optional[int] = None
    description: str = ""
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")
        if self.retention_days <= 0:
            raise ValueError(f"Retention days must be positive; received {self.retention_days}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "domain_name": self.domain_name,
            "target_table": self.target_table,
            "retention_days": self.retention_days,
            "is_enabled": self.is_enabled,
            "last_pruned_epoch_ms": self.last_pruned_epoch_ms,
            "description": self.description,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_sqlite_row(cls, row: Union[sqlite3.Row, Dict[str, Any], tuple[Any, ...]]) -> RetentionPolicyConfig:
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            d = dict(row)
            return cls(
                policy_id=str(d.get("policy_id", "")),
                domain_name=str(d.get("domain_name", "")),
                target_table=str(d.get("target_table", "")),
                retention_days=int(d.get("retention_days", 30)),
                is_enabled=bool(d.get("is_enabled", True)),
                last_pruned_epoch_ms=int(d["last_pruned_epoch_ms"]) if d.get("last_pruned_epoch_ms") is not None else None,
                description=str(d.get("description", "")),
                scan_proves_safe=bool(d.get("scan_proves_safe", False)),
            )
        else:
            return cls(
                policy_id=str(row[0]),
                domain_name=str(row[1]),
                target_table=str(row[2]),
                retention_days=int(row[3]),
                is_enabled=bool(row[4]),
                last_pruned_epoch_ms=int(row[5]) if row[5] is not None else None,
                description=str(row[6]),
                scan_proves_safe=bool(row[7]) if len(row) > 7 else False,
            )


@dataclass(frozen=True)
class PruneResult:
    """Outcome of applying retention policies to prune expired records."""

    run_id: str
    dry_run: bool
    total_records_pruned: int
    records_pruned_by_table: Dict[str, int]
    duration_ms: float
    success: bool
    error: Optional[str] = None
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "dry_run": self.dry_run,
            "total_records_pruned": self.total_records_pruned,
            "records_pruned_by_table": self.records_pruned_by_table,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error": self.error,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class CompactionResult:
    """Outcome of SQLite WAL checkpoint and page vacuuming."""

    run_id: str
    initial_size_bytes: int
    final_size_bytes: int
    bytes_freed: int
    reclaimed_ratio: float
    integrity_verified: bool
    duration_ms: float
    success: bool
    error: Optional[str] = None
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "initial_size_bytes": self.initial_size_bytes,
            "final_size_bytes": self.final_size_bytes,
            "bytes_freed": self.bytes_freed,
            "reclaimed_ratio": self.reclaimed_ratio,
            "integrity_verified": self.integrity_verified,
            "duration_ms": self.duration_ms,
            "success": self.success,
            "error": self.error,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class BackupRecord:
    """Verified online hot backup record."""

    backup_id: str
    device_id: str
    backup_type: str
    source_db_path: str
    backup_file_path: str
    size_bytes: int
    sha256_hash: str
    created_at_iso: str
    created_at_epoch_ms: int
    wal_checkpointed: bool
    integrity_verified: bool
    metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Charter Invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "device_id": self.device_id,
            "backup_type": self.backup_type,
            "source_db_path": self.source_db_path,
            "backup_file_path": self.backup_file_path,
            "size_bytes": self.size_bytes,
            "sha256_hash": self.sha256_hash,
            "created_at_iso": self.created_at_iso,
            "created_at_epoch_ms": self.created_at_epoch_ms,
            "wal_checkpointed": self.wal_checkpointed,
            "integrity_verified": self.integrity_verified,
            "metadata": self.metadata,
            "scan_proves_safe": self.scan_proves_safe,
        }

    @classmethod
    def from_sqlite_row(cls, row: Union[sqlite3.Row, Dict[str, Any], tuple[Any, ...]]) -> BackupRecord:
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            d = dict(row)
            meta_raw = d.get("metadata_json", "{}")
            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
            return cls(
                backup_id=str(d.get("backup_id", "")),
                device_id=str(d.get("device_id", "")),
                backup_type=str(d.get("backup_type", "")),
                source_db_path=str(d.get("source_db_path", "")),
                backup_file_path=str(d.get("backup_file_path", "")),
                size_bytes=int(d.get("size_bytes", 0)),
                sha256_hash=str(d.get("sha256_hash", "")),
                created_at_iso=str(d.get("created_at_iso", "")),
                created_at_epoch_ms=int(d.get("created_at_epoch_ms", 0)),
                wal_checkpointed=bool(d.get("wal_checkpointed", False)),
                integrity_verified=bool(d.get("integrity_verified", False)),
                metadata=meta,
                scan_proves_safe=bool(d.get("scan_proves_safe", False)),
            )
        else:
            meta_raw = row[11] if len(row) > 11 else "{}"
            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
            return cls(
                backup_id=str(row[0]),
                device_id=str(row[1]),
                backup_type=str(row[2]),
                source_db_path=str(row[3]),
                backup_file_path=str(row[4]),
                size_bytes=int(row[5]),
                sha256_hash=str(row[6]),
                created_at_iso=str(row[7]),
                created_at_epoch_ms=int(row[8]),
                wal_checkpointed=bool(row[9]),
                integrity_verified=bool(row[10]),
                metadata=meta,
                scan_proves_safe=bool(row[12]) if len(row) > 12 else False,
            )


@dataclass(frozen=True)
class BackupVerificationResult:
    """Outcome of verifying a database backup's integrity and cryptographic digest."""

    backup_file_path: str
    sha256_hash: str
    expected_hash: Optional[str]
    hash_matches: bool
    integrity_ok: bool
    integrity_message: str
    valid: bool
    backup_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "backup_file_path": self.backup_file_path,
            "sha256_hash": self.sha256_hash,
            "expected_hash": self.expected_hash,
            "hash_matches": self.hash_matches,
            "integrity_ok": self.integrity_ok,
            "integrity_message": self.integrity_message,
            "valid": self.valid,
        }


def compute_file_sha256(file_path: Union[str, Path]) -> str:
    """Computes the SHA-256 digest of a file in 64KB blocks."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class DatabaseMaintenanceManager:
    """Database retention pruning, vacuum compaction, and online hot backup engine.

    Executes all operations purely via native SQLite APIs without shell commands (SC-01).
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        db_path: Optional[str] = None,
        device_id: str = "local-host",
    ) -> None:
        self.conn = conn
        self.db_path = db_path
        self.device_id = device_id

    def _get_database_size_bytes(self) -> int:
        """Returns the database file size in bytes, or calculates from SQLite pages for in-memory DBs."""
        if self.db_path and os.path.isfile(self.db_path):
            return os.path.getsize(self.db_path)
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA page_count;")
        page_count = cursor.fetchone()[0]
        cursor.execute("PRAGMA page_size;")
        page_size = cursor.fetchone()[0]
        return int(page_count * page_size)

    def get_policies(self) -> List[RetentionPolicyConfig]:
        """Retrieves all defined retention policies from database_retention_policies."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT policy_id, domain_name, target_table, retention_days,
                   is_enabled, last_pruned_epoch_ms, description, scan_proves_safe
            FROM database_retention_policies
            ORDER BY domain_name ASC;
            """
        )
        return [RetentionPolicyConfig.from_sqlite_row(r) for r in cursor.fetchall()]

    def update_policy(
        self,
        domain_name: str,
        retention_days: int,
        is_enabled: bool = True,
    ) -> bool:
        """Updates retention parameters for a given domain."""
        if retention_days <= 0:
            raise ValueError(f"Retention days must be positive; received {retention_days}")

        cursor = self.conn.cursor()
        cursor.execute(
            """
            UPDATE database_retention_policies
            SET retention_days = ?, is_enabled = ?
            WHERE domain_name = ?;
            """,
            (retention_days, 1 if is_enabled else 0, domain_name),
        )
        self.conn.commit()
        return cursor.rowcount > 0

    def apply_retention_pruning(
        self,
        current_epoch_ms: Optional[int] = None,
        dry_run: bool = False,
    ) -> PruneResult:
        """Applies configured retention policies to prune expired records.

        Enforces INV-RET-02: Active processes (exit_epoch_ms IS NULL) and active files
        (deleted_epoch_ms IS NULL) are strictly protected and never purged.
        """
        run_id = f"prune-{uuid.uuid4().hex[:12]}"
        now_ms = current_epoch_ms if current_epoch_ms is not None else int(time.time() * 1000)
        now_iso = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc).isoformat()
        start_time = time.perf_counter()

        policies = self.get_policies()
        records_pruned: Dict[str, int] = {}
        total_pruned = 0
        error_msg: Optional[str] = None
        cursor = self.conn.cursor()

        try:
            for pol in policies:
                if not pol.is_enabled:
                    continue

                threshold_ms = now_ms - (pol.retention_days * 86_400_000)
                table = pol.target_table
                pruned_count = 0

                if table == "system_observation_records":
                    # Prune observations older than threshold
                    if dry_run:
                        cursor.execute(
                            "SELECT COUNT(*) FROM system_observation_records WHERE observed_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            "DELETE FROM system_observation_records WHERE observed_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "observation_quality_scores":
                    if dry_run:
                        cursor.execute(
                            "SELECT COUNT(*) FROM observation_quality_scores WHERE evaluated_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            "DELETE FROM observation_quality_scores WHERE evaluated_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "observation_deltas":
                    if dry_run:
                        cursor.execute(
                            "SELECT COUNT(*) FROM observation_deltas WHERE to_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            "DELETE FROM observation_deltas WHERE to_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "process_lifecycle_events":
                    # INV-RET-02: Only prune processes that have exited!
                    if dry_run:
                        cursor.execute(
                            """
                            SELECT COUNT(*) FROM process_lifecycle_events 
                            WHERE exit_epoch_ms IS NOT NULL AND exit_epoch_ms < ?;
                            """,
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            """
                            DELETE FROM process_lifecycle_events 
                            WHERE exit_epoch_ms IS NOT NULL AND exit_epoch_ms < ?;
                            """,
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "file_lifecycle_events":
                    # INV-RET-02: Only prune files that have been confirmed deleted!
                    if dry_run:
                        cursor.execute(
                            """
                            SELECT COUNT(*) FROM file_lifecycle_events 
                            WHERE deleted_epoch_ms IS NOT NULL AND deleted_epoch_ms < ?;
                            """,
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            """
                            DELETE FROM file_lifecycle_events 
                            WHERE deleted_epoch_ms IS NOT NULL AND deleted_epoch_ms < ?;
                            """,
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "digital_twin_snapshots":
                    if dry_run:
                        cursor.execute(
                            "SELECT COUNT(*) FROM digital_twin_snapshots WHERE captured_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            "DELETE FROM digital_twin_snapshots WHERE captured_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                elif table == "database_maintenance_runs":
                    if dry_run:
                        cursor.execute(
                            "SELECT COUNT(*) FROM database_maintenance_runs WHERE completed_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.fetchone()[0]
                    else:
                        cursor.execute(
                            "DELETE FROM database_maintenance_runs WHERE completed_at_epoch_ms < ?;",
                            (threshold_ms,),
                        )
                        pruned_count = cursor.rowcount

                records_pruned[table] = int(pruned_count)
                total_pruned += int(pruned_count)

            if not dry_run:
                # Update last_pruned_epoch_ms for enabled policies
                cursor.execute(
                    """
                    UPDATE database_retention_policies
                    SET last_pruned_epoch_ms = ?
                    WHERE is_enabled = 1;
                    """,
                    (now_ms,),
                )
                self.conn.commit()

        except Exception as exc:
            error_msg = str(exc)
            logger.error("Retention pruning error: %s", exc)

        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        status = MaintenanceStatus.SUCCESS.value if not error_msg else MaintenanceStatus.FAILED.value

        # Log maintenance run if not a dry-run
        if not dry_run:
            try:
                end_ms = int(time.time() * 1000)
                end_iso = datetime.fromtimestamp(end_ms / 1000.0, timezone.utc).isoformat()
                cursor.execute(
                    """
                    INSERT INTO database_maintenance_runs (
                        run_id, device_id, run_type, started_at_iso, started_at_epoch_ms,
                        completed_at_iso, completed_at_epoch_ms, status, initial_size_bytes,
                        final_size_bytes, bytes_freed, records_pruned_json, details_json,
                        error_message, scan_proves_safe
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                    """,
                    (
                        run_id,
                        self.device_id,
                        MaintenanceRunType.RETENTION_PRUNE.value,
                        now_iso,
                        now_ms,
                        end_iso,
                        end_ms,
                        status,
                        0,
                        0,
                        0,
                        json.dumps(records_pruned),
                        json.dumps({"dry_run": dry_run, "policies_checked": len(policies)}),
                        error_msg,
                    ),
                )
                self.conn.commit()
            except Exception as log_exc:
                logger.warning("Could not log maintenance run to database: %s", log_exc)

        return PruneResult(
            run_id=run_id,
            dry_run=dry_run,
            total_records_pruned=total_pruned,
            records_pruned_by_table=records_pruned,
            duration_ms=duration_ms,
            success=(error_msg is None),
            error=error_msg,
            scan_proves_safe=False,
        )

    def execute_compaction(self, vacuum: bool = True) -> CompactionResult:
        """Executes safe WAL checkpoint and page vacuuming to reclaim disk space."""
        run_id = f"compact-{uuid.uuid4().hex[:12]}"
        now_ms = int(time.time() * 1000)
        now_iso = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc).isoformat()
        start_time = time.perf_counter()

        initial_size = self._get_database_size_bytes()
        error_msg: Optional[str] = None
        integrity_ok = False

        try:
            # 1. Truncate WAL to flush dirty pages into main db
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

            # 2. Reclaim free pages if requested
            if vacuum:
                self.conn.execute("VACUUM;")

            # 3. Check integrity
            cursor = self.conn.cursor()
            cursor.execute("PRAGMA integrity_check;")
            res = cursor.fetchone()
            integrity_ok = (res and res[0] == "ok")

        except Exception as exc:
            error_msg = str(exc)
            logger.error("Compaction failure: %s", exc)

        final_size = self._get_database_size_bytes()
        bytes_freed = max(0, initial_size - final_size)
        reclaimed_ratio = round((bytes_freed / initial_size), 4) if initial_size > 0 else 0.0
        duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        status = MaintenanceStatus.SUCCESS.value if (not error_msg and integrity_ok) else MaintenanceStatus.FAILED.value

        try:
            end_ms = int(time.time() * 1000)
            end_iso = datetime.fromtimestamp(end_ms / 1000.0, timezone.utc).isoformat()
            self.conn.execute(
                """
                INSERT INTO database_maintenance_runs (
                    run_id, device_id, run_type, started_at_iso, started_at_epoch_ms,
                    completed_at_iso, completed_at_epoch_ms, status, initial_size_bytes,
                    final_size_bytes, bytes_freed, records_pruned_json, details_json,
                    error_message, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    run_id,
                    self.device_id,
                    MaintenanceRunType.COMPACTION_VACUUM.value,
                    now_iso,
                    now_ms,
                    end_iso,
                    end_ms,
                    status,
                    initial_size,
                    final_size,
                    bytes_freed,
                    "{}",
                    json.dumps({"vacuum": vacuum, "reclaimed_ratio": reclaimed_ratio}),
                    error_msg,
                ),
            )
            self.conn.commit()
        except Exception as log_exc:
            logger.warning("Could not log compaction run: %s", log_exc)

        return CompactionResult(
            run_id=run_id,
            initial_size_bytes=initial_size,
            final_size_bytes=final_size,
            bytes_freed=bytes_freed,
            reclaimed_ratio=reclaimed_ratio,
            integrity_verified=integrity_ok,
            duration_ms=duration_ms,
            success=(error_msg is None and integrity_ok),
            error=error_msg,
            scan_proves_safe=False,
        )

    def create_online_backup(
        self,
        destination_file_path: Union[str, Path],
        backup_type: BackupType = BackupType.FULL_ONLINE,
        verify_integrity: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> BackupRecord:
        """Creates a non-blocking hot online backup using SQLite's native backup API.

        Computes SHA-256 digest and performs PRAGMA integrity_check on the generated snapshot.
        """
        dest_path = Path(destination_file_path).resolve()
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        backup_id = f"bkp-{uuid.uuid4().hex[:12]}"
        now_ms = int(time.time() * 1000)
        now_iso = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc).isoformat()

        # Step 1: Checkpoint WAL to flush pages
        try:
            self.conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            wal_checkpointed = True
        except Exception:
            wal_checkpointed = False

        # Step 2: Native SQLite Online Hot Backup
        dest_conn = sqlite3.connect(str(dest_path))
        try:
            self.conn.backup(dest_conn, pages=0)
        finally:
            dest_conn.close()

        # Step 3: Compute deterministic SHA-256 digest of backup file
        sha256_digest = compute_file_sha256(dest_path)
        size_bytes = os.path.getsize(dest_path)

        # Step 4: Verify integrity on target file
        integrity_ok = False
        if verify_integrity:
            chk_conn = sqlite3.connect(str(dest_path))
            try:
                cursor = chk_conn.cursor()
                cursor.execute("PRAGMA integrity_check;")
                row = cursor.fetchone()
                integrity_ok = bool(row and row[0] == "ok")
            finally:
                chk_conn.close()
        else:
            integrity_ok = True

        if not integrity_ok:
            raise RuntimeError(f"Backup verification failed: '{dest_path}' failed integrity check.")

        # Step 5: Register backup in database_backups ledger
        record = BackupRecord(
            backup_id=backup_id,
            device_id=self.device_id,
            backup_type=backup_type.value if isinstance(backup_type, BackupType) else str(backup_type),
            source_db_path=self.db_path or ":memory:",
            backup_file_path=str(dest_path),
            size_bytes=size_bytes,
            sha256_hash=sha256_digest,
            created_at_iso=now_iso,
            created_at_epoch_ms=now_ms,
            wal_checkpointed=wal_checkpointed,
            integrity_verified=integrity_ok,
            metadata=metadata or {},
            scan_proves_safe=False,
        )

        try:
            self.conn.execute(
                """
                INSERT INTO database_backups (
                    backup_id, device_id, backup_type, source_db_path, backup_file_path,
                    size_bytes, sha256_hash, created_at_iso, created_at_epoch_ms,
                    wal_checkpointed, integrity_verified, metadata_json, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    record.backup_id,
                    record.device_id,
                    record.backup_type,
                    record.source_db_path,
                    record.backup_file_path,
                    record.size_bytes,
                    record.sha256_hash,
                    record.created_at_iso,
                    record.created_at_epoch_ms,
                    1 if record.wal_checkpointed else 0,
                    1 if record.integrity_verified else 0,
                    json.dumps(record.metadata),
                ),
            )
            self.conn.commit()
        except Exception as reg_exc:
            logger.warning("Could not register backup record: %s", reg_exc)

        return record

    def verify_backup(
        self,
        backup_file_path: Union[str, Path],
        expected_sha256: Optional[str] = None,
    ) -> BackupVerificationResult:
        """Verifies the SHA-256 digest and database page integrity of a backup snapshot."""
        path = Path(backup_file_path).resolve()
        if not path.is_file():
            return BackupVerificationResult(
                backup_file_path=str(path),
                sha256_hash="",
                expected_hash=expected_sha256,
                hash_matches=False,
                integrity_ok=False,
                integrity_message=f"Backup file not found: {path}",
                valid=False,
            )

        actual_hash = compute_file_sha256(path)
        hash_matches = (expected_sha256 is None or actual_hash == expected_sha256)

        integrity_ok = False
        integrity_msg = "unknown"
        try:
            conn = sqlite3.connect(str(path))
            cursor = conn.cursor()
            cursor.execute("PRAGMA integrity_check;")
            res = cursor.fetchone()
            integrity_ok = bool(res and res[0] == "ok")
            integrity_msg = str(res[0]) if res else "empty response"
            conn.close()
        except Exception as exc:
            integrity_msg = f"Exception opening backup: {exc}"

        # Resolve backup_id if registered
        backup_id = None
        try:
            cursor = self.conn.cursor()
            cursor.execute(
                "SELECT backup_id FROM database_backups WHERE backup_file_path = ? OR sha256_hash = ? LIMIT 1;",
                (str(path), actual_hash),
            )
            r = cursor.fetchone()
            if r:
                backup_id = r[0]
        except Exception:
            pass

        return BackupVerificationResult(
            backup_id=backup_id,
            backup_file_path=str(path),
            sha256_hash=actual_hash,
            expected_hash=expected_sha256,
            hash_matches=hash_matches,
            integrity_ok=integrity_ok,
            integrity_message=integrity_msg,
            valid=(hash_matches and integrity_ok),
        )

    def list_backups(self) -> List[BackupRecord]:
        """Lists all registered backups from database_backups ordered newest first."""
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT backup_id, device_id, backup_type, source_db_path, backup_file_path,
                   size_bytes, sha256_hash, created_at_iso, created_at_epoch_ms,
                   wal_checkpointed, integrity_verified, metadata_json, scan_proves_safe
            FROM database_backups
            ORDER BY created_at_epoch_ms DESC;
            """
        )
        return [BackupRecord.from_sqlite_row(r) for r in cursor.fetchall()]

    def prune_old_backups(
        self,
        backup_dir: Union[str, Path],
        max_backups: int = 5,
        max_age_days: int = 30,
    ) -> List[str]:
        """Rotates backup files according to count and age retention thresholds.

        Returns list of deleted backup file paths.
        """
        b_dir = Path(backup_dir).resolve()
        if not b_dir.is_dir():
            return []

        now_ms = int(time.time() * 1000)
        age_threshold_ms = now_ms - (max_age_days * 86_400_000)

        # Find backup files (.db or .sqlite)
        backup_files = sorted(
            [f for f in b_dir.glob("*.db")] + [f for f in b_dir.glob("*.sqlite")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,  # newest first
        )

        deleted: List[str] = []
        # Keep at most max_backups, and purge older than age_threshold
        for idx, b_file in enumerate(backup_files):
            mtime_ms = int(b_file.stat().st_mtime * 1000)
            should_delete = (idx >= max_backups) or (mtime_ms < age_threshold_ms)
            if should_delete:
                try:
                    b_file.unlink()
                    deleted.append(str(b_file))
                    # Remove from registry if exists
                    self.conn.execute(
                        "DELETE FROM database_backups WHERE backup_file_path = ?;",
                        (str(b_file),),
                    )
                except Exception as exc:
                    logger.warning("Could not delete old backup file %s: %s", b_file, exc)

        if deleted:
            self.conn.commit()

        return deleted

    def verify_database_integrity(self) -> Tuple[bool, str]:
        """Runs PRAGMA integrity_check on active database connection."""
        cursor = self.conn.cursor()
        cursor.execute("PRAGMA integrity_check;")
        res = cursor.fetchone()
        ok = bool(res and res[0] == "ok")
        return ok, str(res[0]) if res else "empty response"

    def run_full_maintenance_cycle(
        self,
        backup_destination: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Coordinates a complete maintenance cycle: Backup -> Prune -> Compaction -> Verification."""
        results: Dict[str, Any] = {}

        # 1. Online Backup if destination provided
        if backup_destination:
            backup_rec = self.create_online_backup(
                backup_destination,
                backup_type=BackupType.SCHEDULED_HOT,
                verify_integrity=True,
            )
            results["backup"] = backup_rec.to_dict()

        # 2. Apply Retention Prune
        prune_res = self.apply_retention_pruning(dry_run=False)
        results["retention_prune"] = prune_res.to_dict()

        # 3. Compact & Vacuum
        compact_res = self.execute_compaction(vacuum=True)
        results["compaction"] = compact_res.to_dict()

        # 4. Final Integrity Check
        ok, msg = self.verify_database_integrity()
        results["final_integrity_check"] = {"ok": ok, "message": msg}

        return results
