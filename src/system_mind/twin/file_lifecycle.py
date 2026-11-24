"""Domain models, diffing engine, and persistence manager for file creation and modification tracking from monitored roots."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from system_mind.core.types import ComponentOwnership
from system_mind.files.models import FileCategory, FileTrustState
from system_mind.twin.event_store import SystemEventRecord, SystemEventStore, SystemEventType
from system_mind.twin.identity import EntityDomain, EntityUrn, StableEntityIdGenerator
from system_mind.twin.models import (
    TwinEntity,
    TwinEntityType,
    TwinRelationship,
    TwinRelationType,
)


class FileLifecycleEventType(str, Enum):
    """Categorical classification of filesystem lifecycle state transitions."""

    FILE_CREATED = "FILE_CREATED"
    FILE_MODIFIED = "FILE_MODIFIED"
    FILE_DELETED = "FILE_DELETED"
    FILE_RENAMED = "FILE_RENAMED"
    FILE_METADATA_MODIFIED = "FILE_METADATA_MODIFIED"


class FileDetectionSource(str, Enum):
    """Telemetry channel source for filesystem change observation."""

    FSEVENTS = "FSEVENTS"
    INOTIFY = "INOTIFY"
    FANOTIFY = "FANOTIFY"
    DIRECTORY_POLLING = "DIRECTORY_POLLING"
    ENDPOINT_SECURITY = "ENDPOINT_SECURITY"
    SYNTHETIC_SIMULATION = "SYNTHETIC_SIMULATION"


# Default privacy exclusions enforced across all monitored roots (SC-04)
DEFAULT_PRIVACY_EXCLUSIONS: List[str] = [
    ".ssh",
    "Keychains",
    ".gnupg",
    ".aws",
    ".env",
    ".pem",
    ".key",
    "Documents",
    "Downloads",
    "Desktop",
    "CloudStorage",
]

# Default monitored roots for SYSTEM MIND OS observation
DEFAULT_MONITORED_ROOTS: List[str] = [
    "/Applications",
    "/System/Applications",
    "/Library/LaunchDaemons",
    "/Library/LaunchAgents",
    "/etc",
    "/usr/local/etc",
    "/tmp",
]


@dataclass(frozen=True)
class MonitoredRootConfig:
    """Configuration boundary for a monitored root directory."""

    root_path: str
    description: str
    recursive: bool = True
    privacy_exclusions: List[str] = field(default_factory=lambda: list(DEFAULT_PRIVACY_EXCLUSIONS))
    allowed_categories: Optional[List[FileCategory]] = None
    scan_proves_safe: bool = False  # Mandatory charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation: scan_proves_safe must always be False")


@dataclass(frozen=True)
class FileLifecycleEvent:
    """Strongly typed atomic record of a filesystem node lifecycle transition."""

    event_id: str
    device_id: str
    entity_urn: str
    event_type: FileLifecycleEventType
    canonical_path: str
    monitored_root: str
    file_name: str
    previous_path: Optional[str] = None
    volume_id: str = "root"
    file_size_bytes: Optional[int] = None
    sha256_hash: Optional[str] = None
    mime_type: str = "application/octet-stream"
    file_category: FileCategory = FileCategory.PASSIVE_DOCUMENT_DATA
    trust_state: FileTrustState = FileTrustState.UNTRUSTED_UNKNOWN
    ownership: ComponentOwnership = ComponentOwnership.USER_MANAGED
    is_directory: bool = False
    is_symlink: bool = False
    is_quarantined: bool = False
    originating_pid: Optional[int] = None
    originating_proc_urn: Optional[str] = None
    originating_user: Optional[str] = None
    detection_source: FileDetectionSource = FileDetectionSource.FSEVENTS
    observed_at_iso: str = ""
    observed_at_epoch_ms: int = 0
    created_epoch_ms: int = 0
    deleted_epoch_ms: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    scan_proves_safe: bool = False  # Mandatory charter invariant SC-03

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation: scan_proves_safe must always be False")
        if not self.entity_urn.startswith("urn:systemmind:file:"):
            raise ValueError(f"Invalid file entity URN format: {self.entity_urn}")
        if self.created_epoch_ms < 0:
            raise ValueError(f"created_epoch_ms cannot be negative: {self.created_epoch_ms}")
        if self.deleted_epoch_ms is not None and self.deleted_epoch_ms < self.created_epoch_ms:
            raise ValueError(
                f"deleted_epoch_ms ({self.deleted_epoch_ms}) cannot precede created_epoch_ms ({self.created_epoch_ms})"
            )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize lifecycle event to JSON-compatible dictionary."""
        return {
            "event_id": self.event_id,
            "device_id": self.device_id,
            "entity_urn": self.entity_urn,
            "event_type": self.event_type.value,
            "canonical_path": self.canonical_path,
            "previous_path": self.previous_path,
            "monitored_root": self.monitored_root,
            "volume_id": self.volume_id,
            "file_name": self.file_name,
            "file_size_bytes": self.file_size_bytes,
            "sha256_hash": self.sha256_hash,
            "mime_type": self.mime_type,
            "file_category": self.file_category.value,
            "trust_state": self.trust_state.value,
            "ownership": self.ownership.value,
            "is_directory": self.is_directory,
            "is_symlink": self.is_symlink,
            "is_quarantined": self.is_quarantined,
            "originating_pid": self.originating_pid,
            "originating_proc_urn": self.originating_proc_urn,
            "originating_user": self.originating_user,
            "detection_source": self.detection_source.value,
            "observed_at_iso": self.observed_at_iso,
            "observed_at_epoch_ms": self.observed_at_epoch_ms,
            "created_epoch_ms": self.created_epoch_ms,
            "deleted_epoch_ms": self.deleted_epoch_ms,
            "metadata": dict(self.metadata),
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class FileLifecycleDiff:
    """Aggregated result of differential filesystem snapshot comparison."""

    created_events: List[FileLifecycleEvent] = field(default_factory=list)
    modified_events: List[FileLifecycleEvent] = field(default_factory=list)
    deleted_events: List[FileLifecycleEvent] = field(default_factory=list)
    renamed_events: List[FileLifecycleEvent] = field(default_factory=list)
    total_active_files: int = 0
    diff_timestamp_epoch_ms: int = 0
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe is not False:
            raise ValueError("Charter invariant violation: scan_proves_safe must always be False")

    @property
    def total_transitions(self) -> int:
        return (
            len(self.created_events)
            + len(self.modified_events)
            + len(self.deleted_events)
            + len(self.renamed_events)
        )

    @property
    def all_events(self) -> List[FileLifecycleEvent]:
        return [
            *self.created_events,
            *self.modified_events,
            *self.deleted_events,
            *self.renamed_events,
        ]


class FileLifecycleTracker:
    """Differential engine for tracking file creation, modification, and deletion in monitored roots."""

    @staticmethod
    def is_path_excluded(
        path: str,
        privacy_exclusions: Sequence[str] = DEFAULT_PRIVACY_EXCLUSIONS,
    ) -> bool:
        """Evaluates whether a filesystem path violates privacy perimeters (SC-04)."""
        norm = os.path.normpath(path)
        parts = norm.split(os.sep)

        for exc in privacy_exclusions:
            clean_exc = exc.strip()
            if not clean_exc:
                continue
            # Check segment match
            if clean_exc in parts:
                return True
            # Check suffix/extension match (e.g. .env, .pem, .key)
            if norm.endswith(clean_exc) or norm.endswith(f"/{clean_exc}"):
                return True
            # Check substring in path
            if f"/{clean_exc}/" in norm:
                return True

        return False

    @staticmethod
    def classify_ownership(path: str) -> ComponentOwnership:
        """Determines component ownership tier from filesystem location."""
        norm = os.path.normpath(path).lower()
        if (
            norm.startswith("/system/")
            or norm.startswith("/usr/lib")
            or norm.startswith("/usr/sbin")
            or norm.startswith("/sbin/")
            or norm.startswith("/usr/libexec")
        ):
            return ComponentOwnership.SYSTEM_MANAGED

        if (
            norm.startswith("/opt/homebrew")
            or norm.startswith("/library/")
            or norm.startswith("/usr/local")
        ):
            return ComponentOwnership.VENDOR_MANAGED

        return ComponentOwnership.USER_MANAGED

    @staticmethod
    def infer_file_category(path: str, is_dir: bool = False) -> FileCategory:
        """Infers the FileCategory from file extension and type."""
        if is_dir:
            return FileCategory.ARCHIVE_CONTAINER if path.endswith(".app") else FileCategory.PASSIVE_DOCUMENT_DATA

        norm = path.lower()
        if norm.endswith((".dylib", ".so", ".bin")) or "/contents/macos/" in norm:
            return FileCategory.EXECUTABLE_BINARY
        if norm.endswith((".py", ".sh", ".bash", ".zsh", ".rb", ".js", ".ts")):
            return FileCategory.SCRIPT_OR_INTERPRETER_PAYLOAD
        if norm.endswith((".plist", ".conf", ".cfg", ".json", ".yaml", ".yml", ".ini", ".toml")) or norm.startswith(("/etc/", "/private/etc/")):
            return FileCategory.SYSTEM_CONFIGURATION
        if norm.endswith((".zip", ".tar", ".gz", ".tgz", ".dmg", ".pkg")):
            return FileCategory.ARCHIVE_CONTAINER
        if norm.endswith((".pdf", ".docx", ".doc", ".xlsx", ".pptx")):
            return FileCategory.ACTIVE_DOCUMENT

        return FileCategory.PASSIVE_DOCUMENT_DATA

    @classmethod
    def diff_directory_snapshots(
        cls,
        baseline_snapshot: Sequence[Any],
        current_snapshot: Sequence[Any],
        monitored_root: str,
        device_id: str,
        volume_id: str = "root",
        privacy_exclusions: Sequence[str] = DEFAULT_PRIVACY_EXCLUSIONS,
        observed_at_epoch_ms: Optional[int] = None,
        detection_source: FileDetectionSource = FileDetectionSource.DIRECTORY_POLLING,
    ) -> FileLifecycleDiff:
        """Compares consecutive directory snapshots within a monitored root, detecting creations, modifications, and deletions."""
        now_ms = observed_at_epoch_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
        now_iso = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc).isoformat()

        def to_file_dict(item: Any) -> Dict[str, Any]:
            if hasattr(item, "__dict__"):
                return {
                    "path": getattr(item, "path", ""),
                    "size_bytes": getattr(item, "file_size_bytes", getattr(item, "size_bytes", 0)),
                    "sha256": getattr(item, "sha256_hash", getattr(item, "sha256", None)),
                    "is_dir": getattr(item, "is_directory", getattr(item, "is_dir", False)),
                    "is_symlink": getattr(item, "is_symlink", False),
                    "created_at_epoch_ms": getattr(item, "created_at_epoch_ms", now_ms),
                    "modified_at_epoch_ms": getattr(item, "modified_at_epoch_ms", now_ms),
                }
            elif isinstance(item, dict):
                return {
                    "path": str(item.get("path", "")),
                    "size_bytes": int(item.get("size_bytes") or item.get("file_size_bytes", 0)),
                    "sha256": item.get("sha256") or item.get("sha256_hash"),
                    "is_dir": bool(item.get("is_dir") or item.get("is_directory", False)),
                    "is_symlink": bool(item.get("is_symlink", False)),
                    "created_at_epoch_ms": int(item.get("created_at_epoch_ms", now_ms)),
                    "modified_at_epoch_ms": int(item.get("modified_at_epoch_ms", now_ms)),
                }
            return {}

        baseline_map: Dict[str, Dict[str, Any]] = {}
        for item in baseline_snapshot:
            d = to_file_dict(item)
            p = d.get("path", "")
            if p and not cls.is_path_excluded(p, privacy_exclusions):
                baseline_map[p] = d

        current_map: Dict[str, Dict[str, Any]] = {}
        for item in current_snapshot:
            d = to_file_dict(item)
            p = d.get("path", "")
            if p and not cls.is_path_excluded(p, privacy_exclusions):
                current_map[p] = d

        created_events: List[FileLifecycleEvent] = []
        modified_events: List[FileLifecycleEvent] = []
        deleted_events: List[FileLifecycleEvent] = []
        renamed_events: List[FileLifecycleEvent] = []

        # Find deleted items or items renamed (deleted from old path)
        deleted_paths = set(baseline_map.keys()) - set(current_map.keys())
        created_paths = set(current_map.keys()) - set(baseline_map.keys())

        # Check for renames via matching SHA-256 hash
        matched_renames: Dict[str, str] = {}  # old_path -> new_path
        for old_p in list(deleted_paths):
            old_hash = baseline_map[old_p].get("sha256")
            if old_hash:
                for new_p in list(created_paths):
                    new_hash = current_map[new_p].get("sha256")
                    if old_hash == new_hash:
                        matched_renames[old_p] = new_p
                        break

        for old_p, new_p in matched_renames.items():
            deleted_paths.remove(old_p)
            created_paths.remove(new_p)

            curr_data = current_map[new_p]
            f_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, new_p).urn
            ev_id = f"fevt_{hashlib.sha256(f'RENAME:{f_urn}:{now_ms}'.encode('utf-8')).hexdigest()[:16]}"
            renamed_events.append(
                FileLifecycleEvent(
                    event_id=ev_id,
                    device_id=device_id,
                    entity_urn=f_urn,
                    event_type=FileLifecycleEventType.FILE_RENAMED,
                    canonical_path=new_p,
                    previous_path=old_p,
                    monitored_root=monitored_root,
                    volume_id=volume_id,
                    file_name=os.path.basename(new_p),
                    file_size_bytes=curr_data.get("size_bytes"),
                    sha256_hash=curr_data.get("sha256"),
                    file_category=cls.infer_file_category(new_p, curr_data.get("is_dir", False)),
                    ownership=cls.classify_ownership(new_p),
                    is_directory=curr_data.get("is_dir", False),
                    is_symlink=curr_data.get("is_symlink", False),
                    detection_source=detection_source,
                    observed_at_iso=now_iso,
                    observed_at_epoch_ms=now_ms,
                    created_epoch_ms=curr_data.get("created_at_epoch_ms", now_ms),
                    metadata={"renamed_from": old_p},
                    scan_proves_safe=False,
                )
            )

        # 1. Deleted items
        for p in deleted_paths:
            base_data = baseline_map[p]
            f_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, p).urn
            ev_id = f"fevt_{hashlib.sha256(f'DELETE:{f_urn}:{now_ms}'.encode('utf-8')).hexdigest()[:16]}"
            c_epoch = base_data.get("created_at_epoch_ms", now_ms - 1000)
            deleted_events.append(
                FileLifecycleEvent(
                    event_id=ev_id,
                    device_id=device_id,
                    entity_urn=f_urn,
                    event_type=FileLifecycleEventType.FILE_DELETED,
                    canonical_path=p,
                    monitored_root=monitored_root,
                    volume_id=volume_id,
                    file_name=os.path.basename(p),
                    file_size_bytes=base_data.get("size_bytes"),
                    sha256_hash=base_data.get("sha256"),
                    file_category=cls.infer_file_category(p, base_data.get("is_dir", False)),
                    ownership=cls.classify_ownership(p),
                    is_directory=base_data.get("is_dir", False),
                    is_symlink=base_data.get("is_symlink", False),
                    detection_source=detection_source,
                    observed_at_iso=now_iso,
                    observed_at_epoch_ms=now_ms,
                    created_epoch_ms=c_epoch,
                    deleted_epoch_ms=now_ms,
                    scan_proves_safe=False,
                )
            )

        # 2. Created items
        for p in created_paths:
            curr_data = current_map[p]
            f_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, p).urn
            ev_id = f"fevt_{hashlib.sha256(f'CREATE:{f_urn}:{now_ms}'.encode('utf-8')).hexdigest()[:16]}"
            created_events.append(
                FileLifecycleEvent(
                    event_id=ev_id,
                    device_id=device_id,
                    entity_urn=f_urn,
                    event_type=FileLifecycleEventType.FILE_CREATED,
                    canonical_path=p,
                    monitored_root=monitored_root,
                    volume_id=volume_id,
                    file_name=os.path.basename(p),
                    file_size_bytes=curr_data.get("size_bytes"),
                    sha256_hash=curr_data.get("sha256"),
                    file_category=cls.infer_file_category(p, curr_data.get("is_dir", False)),
                    ownership=cls.classify_ownership(p),
                    is_directory=curr_data.get("is_dir", False),
                    is_symlink=curr_data.get("is_symlink", False),
                    detection_source=detection_source,
                    observed_at_iso=now_iso,
                    observed_at_epoch_ms=now_ms,
                    created_epoch_ms=now_ms,
                    scan_proves_safe=False,
                )
            )

        # 3. Modified items (present in both with size or sha256 changed)
        common_paths = set(baseline_map.keys()) & set(current_map.keys())
        for p in common_paths:
            base_data = baseline_map[p]
            curr_data = current_map[p]

            size_changed = base_data.get("size_bytes") != curr_data.get("size_bytes")
            hash_changed = (
                base_data.get("sha256") is not None
                and curr_data.get("sha256") is not None
                and base_data.get("sha256") != curr_data.get("sha256")
            )

            if size_changed or hash_changed:
                f_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, p).urn
                ev_id = f"fevt_{hashlib.sha256(f'MODIFY:{f_urn}:{now_ms}'.encode('utf-8')).hexdigest()[:16]}"
                modified_events.append(
                    FileLifecycleEvent(
                        event_id=ev_id,
                        device_id=device_id,
                        entity_urn=f_urn,
                        event_type=FileLifecycleEventType.FILE_MODIFIED,
                        canonical_path=p,
                        monitored_root=monitored_root,
                        volume_id=volume_id,
                        file_name=os.path.basename(p),
                        file_size_bytes=curr_data.get("size_bytes"),
                        sha256_hash=curr_data.get("sha256"),
                        file_category=cls.infer_file_category(p, curr_data.get("is_dir", False)),
                        ownership=cls.classify_ownership(p),
                        is_directory=curr_data.get("is_dir", False),
                        is_symlink=curr_data.get("is_symlink", False),
                        detection_source=detection_source,
                        observed_at_iso=now_iso,
                        observed_at_epoch_ms=now_ms,
                        created_epoch_ms=base_data.get("created_at_epoch_ms", now_ms),
                        metadata={
                            "previous_size": base_data.get("size_bytes"),
                            "previous_sha256": base_data.get("sha256"),
                        },
                        scan_proves_safe=False,
                    )
                )

        return FileLifecycleDiff(
            created_events=created_events,
            modified_events=modified_events,
            deleted_events=deleted_events,
            renamed_events=renamed_events,
            total_active_files=len(current_map),
            diff_timestamp_epoch_ms=now_ms,
            scan_proves_safe=False,
        )

    @classmethod
    def from_fsevent(
        cls,
        fsevent: Any,
        monitored_root: str,
        device_id: str,
        volume_id: str = "root",
        privacy_exclusions: Sequence[str] = DEFAULT_PRIVACY_EXCLUSIONS,
        observed_at_epoch_ms: Optional[int] = None,
        originating_pid: Optional[int] = None,
    ) -> Optional[FileLifecycleEvent]:
        """Translates an FsEventNotification into a strongly-typed FileLifecycleEvent."""
        now_ms = observed_at_epoch_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
        now_iso = datetime.fromtimestamp(now_ms / 1000.0, timezone.utc).isoformat()

        if hasattr(fsevent, "path"):
            path = getattr(fsevent, "path", "")
            is_created = getattr(fsevent, "is_created", False)
            is_modified = getattr(fsevent, "is_modified", False)
            is_removed = getattr(fsevent, "is_removed", False)
            is_renamed = getattr(fsevent, "is_renamed", False)
            is_dir = getattr(fsevent, "is_dir", False)
            is_symlink = getattr(fsevent, "is_symlink", False)
        elif isinstance(fsevent, dict):
            path = str(fsevent.get("path", ""))
            is_created = bool(fsevent.get("is_created", False))
            is_modified = bool(fsevent.get("is_modified", False))
            is_removed = bool(fsevent.get("is_removed", False))
            is_renamed = bool(fsevent.get("is_renamed", False))
            is_dir = bool(fsevent.get("is_dir", False))
            is_symlink = bool(fsevent.get("is_symlink", False))
        else:
            return None

        # Check privacy exclusion
        if cls.is_path_excluded(path, privacy_exclusions):
            return None

        # Ensure path is within monitored root
        norm_path = os.path.normpath(path)
        norm_root = os.path.normpath(monitored_root)
        if not norm_path.startswith(norm_root):
            return None

        if is_created:
            ev_type = FileLifecycleEventType.FILE_CREATED
            del_epoch = None
        elif is_removed:
            ev_type = FileLifecycleEventType.FILE_DELETED
            del_epoch = now_ms
        elif is_renamed:
            ev_type = FileLifecycleEventType.FILE_RENAMED
            del_epoch = None
        elif is_modified:
            ev_type = FileLifecycleEventType.FILE_MODIFIED
            del_epoch = None
        else:
            ev_type = FileLifecycleEventType.FILE_METADATA_MODIFIED
            del_epoch = None

        f_urn = StableEntityIdGenerator.generate_file_urn(device_id, volume_id, norm_path).urn
        ev_id = f"fevt_{hashlib.sha256(f'FSEVENT:{ev_type.value}:{f_urn}:{now_ms}'.encode('utf-8')).hexdigest()[:16]}"

        return FileLifecycleEvent(
            event_id=ev_id,
            device_id=device_id,
            entity_urn=f_urn,
            event_type=ev_type,
            canonical_path=norm_path,
            monitored_root=monitored_root,
            volume_id=volume_id,
            file_name=os.path.basename(norm_path),
            file_category=cls.infer_file_category(norm_path, is_dir),
            ownership=cls.classify_ownership(norm_path),
            is_directory=is_dir,
            is_symlink=is_symlink,
            originating_pid=originating_pid,
            detection_source=FileDetectionSource.FSEVENTS,
            observed_at_iso=now_iso,
            observed_at_epoch_ms=now_ms,
            created_epoch_ms=now_ms if is_created else now_ms - 1000,
            deleted_epoch_ms=del_epoch,
            scan_proves_safe=False,
        )

    @classmethod
    def sync_with_digital_twin(
        cls,
        graph: Any,
        events: List[FileLifecycleEvent],
        host_urn: Optional[str] = None,
    ) -> int:
        """Synchronizes file lifecycle events into the in-memory DigitalTwinGraph."""
        mutations = 0
        h_urn = host_urn or (
            f"urn:systemmind:host:{events[0].device_id}" if events else "urn:systemmind:host:local"
        )

        if not graph.get_entity(h_urn):
            graph.add_entity(
                TwinEntity(
                    entity_id=h_urn,
                    entity_type=TwinEntityType.HOST,
                    ownership=ComponentOwnership.SYSTEM_MANAGED,
                    created_at=datetime.now(timezone.utc).isoformat(),
                    updated_at=datetime.now(timezone.utc).isoformat(),
                    provenance_source="host:system",
                )
            )

        for ev in events:
            if ev.event_type in (
                FileLifecycleEventType.FILE_CREATED,
                FileLifecycleEventType.FILE_MODIFIED,
                FileLifecycleEventType.FILE_RENAMED,
                FileLifecycleEventType.FILE_METADATA_MODIFIED,
            ):
                file_entity = TwinEntity(
                    entity_id=ev.entity_urn,
                    entity_type=TwinEntityType.FILESYSTEM_NODE,
                    ownership=ev.ownership,
                    attributes={
                        "canonical_path": ev.canonical_path,
                        "monitored_root": ev.monitored_root,
                        "file_name": ev.file_name,
                        "file_size_bytes": ev.file_size_bytes,
                        "sha256_hash": ev.sha256_hash,
                        "mime_type": ev.mime_type,
                        "file_category": ev.file_category.value,
                        "trust_state": ev.trust_state.value,
                        "is_directory": ev.is_directory,
                        "is_symlink": ev.is_symlink,
                        "is_quarantined": ev.is_quarantined,
                    },
                    created_at=ev.observed_at_iso,
                    updated_at=ev.observed_at_iso,
                    provenance_source=f"file_lifecycle:{ev.detection_source.value.lower()}",
                    is_stale=False,
                )
                graph.add_entity(file_entity)
                mutations += 1

                # Connect HOST -> CONTAINS -> FILE
                contains_rel = TwinRelationship(
                    relation_id=f"rel_{hashlib.sha256(f'{h_urn}:CONTAINS:{ev.entity_urn}'.encode('utf-8')).hexdigest()[:16]}",
                    source_id=h_urn,
                    target_id=ev.entity_urn,
                    relation_type=TwinRelationType.CONTAINS,
                    confidence=1.0,
                    properties={"path": ev.canonical_path},
                )
                try:
                    graph.add_relationship(contains_rel)
                    mutations += 1
                except Exception:
                    pass

                # If originating process URN exists, link PROCESS -> WRITES_TO -> FILE
                if ev.originating_proc_urn and graph.get_entity(ev.originating_proc_urn):
                    writes_rel = TwinRelationship(
                        relation_id=f"rel_{hashlib.sha256(f'{ev.originating_proc_urn}:WRITES_TO:{ev.entity_urn}'.encode('utf-8')).hexdigest()[:16]}",
                        source_id=ev.originating_proc_urn,
                        target_id=ev.entity_urn,
                        relation_type=TwinRelationType.WRITES_TO,
                        confidence=0.9,
                        properties={"pid": ev.originating_pid},
                    )
                    try:
                        graph.add_relationship(writes_rel)
                        mutations += 1
                    except Exception:
                        pass

            elif ev.event_type == FileLifecycleEventType.FILE_DELETED:
                existing = graph.get_entity(ev.entity_urn)
                if existing:
                    updated_attrs = dict(existing.attributes)
                    updated_attrs["deleted_epoch_ms"] = ev.deleted_epoch_ms
                    updated_attrs["stale_reason"] = "FILE_DELETED"
                    updated_attrs["stale_since_epoch_ms"] = ev.deleted_epoch_ms

                    updated_entity = TwinEntity(
                        entity_id=existing.entity_id,
                        entity_type=existing.entity_type,
                        ownership=existing.ownership,
                        attributes=updated_attrs,
                        created_at=existing.created_at,
                        updated_at=ev.observed_at_iso,
                        provenance_source=existing.provenance_source,
                        is_stale=True,
                    )
                    graph.add_entity(updated_entity)
                    mutations += 1

        return mutations

    @classmethod
    def sync_with_event_store(
        cls,
        events: List[FileLifecycleEvent],
        event_store: SystemEventStore,
        correlation_id: Optional[str] = None,
    ) -> List[SystemEventRecord]:
        """Bridges file lifecycle transitions to append-only SystemEventStore with SHA-256 hash chaining."""
        event_records: List[SystemEventRecord] = []
        for ev in events:
            if ev.event_type == FileLifecycleEventType.FILE_CREATED:
                sys_type = SystemEventType.FILE_CREATED
            elif ev.event_type == FileLifecycleEventType.FILE_DELETED:
                sys_type = SystemEventType.FILE_DELETED
            else:
                sys_type = SystemEventType.FILE_MODIFIED

            payload = {
                "canonical_path": ev.canonical_path,
                "monitored_root": ev.monitored_root,
                "file_name": ev.file_name,
                "file_size_bytes": ev.file_size_bytes,
                "sha256_hash": ev.sha256_hash,
                "mime_type": ev.mime_type,
                "file_category": ev.file_category.value,
                "trust_state": ev.trust_state.value,
                "ownership": ev.ownership.value,
                "is_directory": ev.is_directory,
                "is_symlink": ev.is_symlink,
                "originating_pid": ev.originating_pid,
                "originating_proc_urn": ev.originating_proc_urn,
                "created_epoch_ms": ev.created_epoch_ms,
                "deleted_epoch_ms": ev.deleted_epoch_ms,
            }

            rec = event_store.append_event(
                device_id=ev.device_id,
                entity_urn=ev.entity_urn,
                event_type=sys_type,
                payload=payload,
                component_ownership=ev.ownership,
                correlation_id=correlation_id,
                timestamp_iso=ev.observed_at_iso,
                timestamp_epoch_ms=ev.observed_at_epoch_ms,
            )
            event_records.append(rec)
        return event_records


class FileLifecycleManager:
    """Relational repository manager for persistent file lifecycle events in SQLite."""

    @classmethod
    def record_event(cls, conn: sqlite3.Connection, event: FileLifecycleEvent) -> None:
        """Persists a single file lifecycle event into file_lifecycle_events."""
        cls.record_events(conn, [event])

    @classmethod
    def record_events(cls, conn: sqlite3.Connection, events: Sequence[FileLifecycleEvent]) -> None:
        """Atomically persists a collection of file lifecycle events and updates deleted markers."""
        if not events:
            return

        stmt = """
        INSERT OR REPLACE INTO file_lifecycle_events (
            event_id, device_id, entity_urn, event_type,
            canonical_path, previous_path, monitored_root, volume_id,
            file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory,
            is_symlink, is_quarantined, originating_pid, originating_proc_urn,
            originating_user, detection_source, observed_at_iso, observed_at_epoch_ms,
            created_epoch_ms, deleted_epoch_ms, metadata_json, scan_proves_safe
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """

        rows = []
        delete_updates = []
        for ev in events:
            rows.append((
                ev.event_id,
                ev.device_id,
                ev.entity_urn,
                ev.event_type.value,
                ev.canonical_path,
                ev.previous_path,
                ev.monitored_root,
                ev.volume_id,
                ev.file_name,
                ev.file_size_bytes,
                ev.sha256_hash,
                ev.mime_type,
                ev.file_category.value,
                ev.trust_state.value,
                ev.ownership.value,
                1 if ev.is_directory else 0,
                1 if ev.is_symlink else 0,
                1 if ev.is_quarantined else 0,
                ev.originating_pid,
                ev.originating_proc_urn,
                ev.originating_user,
                ev.detection_source.value,
                ev.observed_at_iso,
                ev.observed_at_epoch_ms,
                ev.created_epoch_ms,
                ev.deleted_epoch_ms,
                json.dumps(ev.metadata, sort_keys=True),
                0,
            ))
            if ev.deleted_epoch_ms is not None:
                delete_updates.append((ev.deleted_epoch_ms, ev.entity_urn))

        with conn:
            conn.executemany(stmt, rows)
            if delete_updates:
                conn.executemany(
                    """
                    UPDATE file_lifecycle_events
                    SET deleted_epoch_ms = ?
                    WHERE entity_urn = ? AND deleted_epoch_ms IS NULL
                    """,
                    delete_updates,
                )

    @classmethod
    def get_events(
        cls,
        conn: sqlite3.Connection,
        device_id: Optional[str] = None,
        entity_urn: Optional[str] = None,
        canonical_path: Optional[str] = None,
        monitored_root: Optional[str] = None,
        event_type: Optional[FileLifecycleEventType] = None,
        limit: int = 100,
    ) -> List[FileLifecycleEvent]:
        """Queries file lifecycle events with multi-criteria filtering."""
        clauses = []
        params: List[Any] = []

        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        if entity_urn:
            clauses.append("entity_urn = ?")
            params.append(entity_urn)
        if canonical_path:
            clauses.append("canonical_path = ?")
            params.append(canonical_path)
        if monitored_root:
            clauses.append("monitored_root = ?")
            params.append(monitored_root)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type.value)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
        SELECT
            event_id, device_id, entity_urn, event_type,
            canonical_path, previous_path, monitored_root, volume_id,
            file_name, file_size_bytes, sha256_hash, mime_type,
            file_category, trust_state, ownership, is_directory,
            is_symlink, is_quarantined, originating_pid, originating_proc_urn,
            originating_user, detection_source, observed_at_iso, observed_at_epoch_ms,
            created_epoch_ms, deleted_epoch_ms, metadata_json, scan_proves_safe
        FROM file_lifecycle_events
        {where_sql}
        ORDER BY observed_at_epoch_ms ASC
        LIMIT ?
        """
        params.append(limit)

        cursor = conn.cursor()
        cursor.execute(query, tuple(params))
        results: List[FileLifecycleEvent] = []

        for row in cursor.fetchall():
            results.append(
                FileLifecycleEvent(
                    event_id=row[0],
                    device_id=row[1],
                    entity_urn=row[2],
                    event_type=FileLifecycleEventType(row[3]),
                    canonical_path=row[4],
                    previous_path=row[5],
                    monitored_root=row[6],
                    volume_id=row[7],
                    file_name=row[8],
                    file_size_bytes=row[9],
                    sha256_hash=row[10],
                    mime_type=row[11],
                    file_category=FileCategory(row[12]),
                    trust_state=FileTrustState(row[13]),
                    ownership=ComponentOwnership(row[14]),
                    is_directory=bool(row[15]),
                    is_symlink=bool(row[16]),
                    is_quarantined=bool(row[17]),
                    originating_pid=row[18],
                    originating_proc_urn=row[19],
                    originating_user=row[20],
                    detection_source=FileDetectionSource(row[21]),
                    observed_at_iso=row[22],
                    observed_at_epoch_ms=row[23],
                    created_epoch_ms=row[24],
                    deleted_epoch_ms=row[25],
                    metadata=json.loads(row[26]) if row[26] else {},
                    scan_proves_safe=bool(row[27]),
                )
            )
        return results

    @classmethod
    def get_files_at(
        cls,
        conn: sqlite3.Connection,
        target_epoch_ms: int,
        monitored_root: Optional[str] = None,
        device_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Point-in-time filesystem reconstruction: returns active files existing at target historical epoch millisecond."""
        params: List[Any] = []
        where_clauses = []

        if monitored_root:
            where_clauses.append("monitored_root = ?")
            params.append(monitored_root)
        if device_id:
            where_clauses.append("device_id = ?")
            params.append(device_id)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        query = f"""
        SELECT
            entity_urn, canonical_path, monitored_root, file_name,
            file_size_bytes, sha256_hash, mime_type, file_category,
            trust_state, ownership, is_directory, is_symlink, is_quarantined,
            MIN(created_epoch_ms) as created_epoch_ms,
            MAX(deleted_epoch_ms) as deleted_epoch_ms
        FROM file_lifecycle_events
        {where_sql}
        GROUP BY entity_urn
        HAVING MIN(created_epoch_ms) <= ?
           AND (MAX(deleted_epoch_ms) IS NULL OR MAX(deleted_epoch_ms) > ?)
        ORDER BY canonical_path ASC
        """
        params.extend([target_epoch_ms, target_epoch_ms])
        cursor = conn.cursor()
        cursor.execute(query, tuple(params))
        active: List[Dict[str, Any]] = []

        for row in cursor.fetchall():
            active.append({
                "entity_urn": row[0],
                "canonical_path": row[1],
                "monitored_root": row[2],
                "file_name": row[3],
                "file_size_bytes": row[4],
                "sha256_hash": row[5],
                "mime_type": row[6],
                "file_category": row[7],
                "trust_state": row[8],
                "ownership": row[9],
                "is_directory": bool(row[10]),
                "is_symlink": bool(row[11]),
                "is_quarantined": bool(row[12]),
                "created_epoch_ms": row[13],
                "deleted_epoch_ms": row[14],
            })
        return active

    @classmethod
    def get_file_mutation_history(
        cls,
        conn: sqlite3.Connection,
        entity_urn: str,
    ) -> List[FileLifecycleEvent]:
        """Returns the full chronological mutation history for an individual file entity URN."""
        return cls.get_events(conn, entity_urn=entity_urn, limit=1000)
