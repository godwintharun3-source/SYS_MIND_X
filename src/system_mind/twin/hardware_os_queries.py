"""Hardware and OS state query engine for the Temporal Digital Twin."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from system_mind.twin.graph import DigitalTwinGraph
from system_mind.twin.models import TwinEntity, TwinEntityType


class HardwareCategory(str, Enum):
    """Categorization of hardware digital twin entities."""

    CPU = "CPU"
    MEMORY = "MEMORY"
    STORAGE = "STORAGE"
    BATTERY = "BATTERY"
    NETWORK = "NETWORK"
    GPU = "GPU"
    USB = "USB"
    DISPLAY = "DISPLAY"
    PERIPHERAL = "PERIPHERAL"
    OTHER = "OTHER"


@dataclass(frozen=True)
class OsSecurityPosture:
    """Platform security controls state as observed on host OS."""

    sip_status: str = "UNKNOWN"
    gatekeeper_status: str = "UNKNOWN"
    firewall_status: str = "UNKNOWN"
    filevault_status: str = "UNKNOWN"
    raw_posture: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sip_status": self.sip_status,
            "gatekeeper_status": self.gatekeeper_status,
            "firewall_status": self.firewall_status,
            "filevault_status": self.filevault_status,
            "raw_posture": dict(self.raw_posture),
        }


@dataclass(frozen=True)
class HardwareComponentState:
    """State snapshot of a specific hardware entity with temporal freshness and quality."""

    entity_urn: str
    device_id: str
    category: str
    model_name: str
    vendor: str
    serial_hash: str
    attributes: Dict[str, Any]
    observed_at_iso: str
    observed_at_epoch_ms: int
    freshness_state: str
    staleness_score: float
    is_stale: bool
    confidence_score: float
    confidence_tier: str
    provenance_source: str
    valid_until_epoch_ms: int = 0
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces schema constraints and inviolable charter invariants."""
        # Charter Invariant: Universal Scan != Safe (SC-03 / INV-QUERY-04)
        if self.scan_proves_safe:
            raise ValueError(
                "Violation of Charter Invariant SC-03: scan_proves_safe must be False. "
                "Hardware state queries reflect telemetry observations, never software safety."
            )
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"confidence_score must be in [0.0, 1.0], got {self.confidence_score}")
        if not (0.0 <= self.staleness_score <= 1.0):
            raise ValueError(f"staleness_score must be in [0.0, 1.0], got {self.staleness_score}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_urn": self.entity_urn,
            "device_id": self.device_id,
            "category": self.category,
            "model_name": self.model_name,
            "vendor": self.vendor,
            "serial_hash": self.serial_hash,
            "attributes": dict(self.attributes),
            "observed_at_iso": self.observed_at_iso,
            "observed_at_epoch_ms": self.observed_at_epoch_ms,
            "freshness_state": self.freshness_state,
            "staleness_score": round(self.staleness_score, 4),
            "is_stale": self.is_stale,
            "confidence_score": round(self.confidence_score, 4),
            "confidence_tier": self.confidence_tier,
            "provenance_source": self.provenance_source,
            "valid_until_epoch_ms": self.valid_until_epoch_ms,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class OsStateSnapshot:
    """State snapshot of host operating system, Darwin kernel, and platform security posture."""

    entity_urn: str
    device_id: str
    os_family: str
    product_version: str
    build_version: str
    kernel_release: str
    architecture: str
    security_posture: OsSecurityPosture
    observed_at_iso: str
    observed_at_epoch_ms: int
    freshness_state: str
    staleness_score: float
    is_stale: bool
    confidence_score: float
    confidence_tier: str
    provenance_source: str
    boot_epoch_ms: Optional[int] = None
    uptime_seconds: Optional[float] = None
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        """Enforces schema constraints and inviolable charter invariants."""
        # Charter Invariant: Universal Scan != Safe (SC-03 / INV-QUERY-04)
        if self.scan_proves_safe:
            raise ValueError(
                "Violation of Charter Invariant SC-03: scan_proves_safe must be False. "
                "OS posture queries reflect telemetry observations, never software safety."
            )
        if not (0.0 <= self.confidence_score <= 1.0):
            raise ValueError(f"confidence_score must be in [0.0, 1.0], got {self.confidence_score}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_urn": self.entity_urn,
            "device_id": self.device_id,
            "os_family": self.os_family,
            "product_version": self.product_version,
            "build_version": self.build_version,
            "kernel_release": self.kernel_release,
            "architecture": self.architecture,
            "security_posture": self.security_posture.to_dict(),
            "boot_epoch_ms": self.boot_epoch_ms,
            "uptime_seconds": self.uptime_seconds,
            "observed_at_iso": self.observed_at_iso,
            "observed_at_epoch_ms": self.observed_at_epoch_ms,
            "freshness_state": self.freshness_state,
            "staleness_score": round(self.staleness_score, 4),
            "is_stale": self.is_stale,
            "confidence_score": round(self.confidence_score, 4),
            "confidence_tier": self.confidence_tier,
            "provenance_source": self.provenance_source,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class HardwareComponentDetail:
    """Enriched component detail with atomic provenance facts and quality penalties."""

    component: HardwareComponentState
    facts: List[Dict[str, Any]] = field(default_factory=list)
    quality_assessment: Optional[Dict[str, Any]] = None
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "component": self.component.to_dict(),
            "facts": list(self.facts),
            "quality_assessment": dict(self.quality_assessment) if self.quality_assessment else None,
            "scan_proves_safe": self.scan_proves_safe,
        }


@dataclass(frozen=True)
class CurrentSystemState:
    """Unified system state representation encompassing current hardware inventory and OS posture."""

    device_id: str
    queried_at_iso: str
    queried_at_epoch_ms: int
    os_state: Optional[OsStateSnapshot]
    hardware_components: List[HardwareComponentState]
    cpu: Optional[HardwareComponentState] = None
    memory: Optional[HardwareComponentState] = None
    storage_volumes: List[HardwareComponentState] = field(default_factory=list)
    battery: Optional[HardwareComponentState] = None
    network_interfaces: List[HardwareComponentState] = field(default_factory=list)
    gpus: List[HardwareComponentState] = field(default_factory=list)
    usb_devices: List[HardwareComponentState] = field(default_factory=list)
    mean_hardware_confidence: float = 1.0
    all_fresh: bool = True
    stale_count: int = 0
    scan_proves_safe: bool = False

    def __post_init__(self) -> None:
        if self.scan_proves_safe:
            raise ValueError("Charter Invariant Violation (SC-03): scan_proves_safe must be False.")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "queried_at_iso": self.queried_at_iso,
            "queried_at_epoch_ms": self.queried_at_epoch_ms,
            "os_state": self.os_state.to_dict() if self.os_state else None,
            "hardware_components_count": len(self.hardware_components),
            "cpu": self.cpu.to_dict() if self.cpu else None,
            "memory": self.memory.to_dict() if self.memory else None,
            "storage_volumes": [v.to_dict() for v in self.storage_volumes],
            "battery": self.battery.to_dict() if self.battery else None,
            "network_interfaces": [n.to_dict() for n in self.network_interfaces],
            "gpus": [g.to_dict() for g in self.gpus],
            "usb_devices": [u.to_dict() for u in self.usb_devices],
            "mean_hardware_confidence": round(self.mean_hardware_confidence, 4),
            "all_fresh": self.all_fresh,
            "stale_count": self.stale_count,
            "scan_proves_safe": self.scan_proves_safe,
        }


class HardwareOsQueryEngine:
    """Transactional, in-memory query engine for current and point-in-time hardware & OS states."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        graph: Optional[DigitalTwinGraph] = None,
    ) -> None:
        self.conn = conn
        self.graph = graph

    # =========================================================================
    # Current OS State
    # =========================================================================

    def query_current_os_state(self, device_id: str) -> Optional[OsStateSnapshot]:
        """Resolves current operating system posture, Darwin kernel release, and security status."""
        sql = """
        SELECT entity_urn, device_id, os_family, product_version, build_version,
               kernel_release, architecture, security_posture_json, observed_at,
               provenance_source, freshness_state, staleness_score, is_stale,
               confidence_score, confidence_tier, scan_proves_safe
        FROM v_current_os_kernel_entities
        WHERE device_id = ?
        ORDER BY observed_at DESC
        LIMIT 1;
        """
        try:
            cursor = self.conn.execute(sql, (device_id,))
            row = cursor.fetchone()
            if row:
                return self._row_to_os_snapshot(row)
        except sqlite3.OperationalError:
            pass  # Fallback if view not present

        # Fallback to direct os_kernel_entities table
        sql_direct = """
        SELECT entity_urn, device_id, os_family, product_version, build_version,
               kernel_release, architecture, security_posture_json, observed_at,
               provenance_source, scan_proves_safe
        FROM os_kernel_entities
        WHERE device_id = ?
        ORDER BY observed_at DESC
        LIMIT 1;
        """
        cursor = self.conn.execute(sql_direct, (device_id,))
        row = cursor.fetchone()
        if not row:
            return None

        # Build full snapshot with defaults
        posture_raw = json.loads(row[7]) if row[7] else {}
        posture = OsSecurityPosture(
            sip_status=str(posture_raw.get("sip_status", "UNKNOWN")),
            gatekeeper_status=str(posture_raw.get("gatekeeper_status", "UNKNOWN")),
            firewall_status=str(posture_raw.get("firewall_status", "UNKNOWN")),
            filevault_status=str(posture_raw.get("filevault_status", "UNKNOWN")),
            raw_posture=posture_raw,
        )

        epoch_ms = self._iso_to_epoch_ms(row[8])
        return OsStateSnapshot(
            entity_urn=row[0],
            device_id=row[1],
            os_family=row[2],
            product_version=row[3],
            build_version=row[4],
            kernel_release=row[5],
            architecture=row[6],
            security_posture=posture,
            observed_at_iso=row[8],
            observed_at_epoch_ms=epoch_ms,
            freshness_state="FRESH",
            staleness_score=0.0,
            is_stale=False,
            confidence_score=0.98,
            confidence_tier="KERNEL_AUTHORITATIVE",
            provenance_source=row[9],
            boot_epoch_ms=posture_raw.get("boot_epoch_ms"),
            uptime_seconds=posture_raw.get("uptime_seconds"),
            scan_proves_safe=False,
        )

    # =========================================================================
    # Current Hardware Components
    # =========================================================================

    def query_current_hardware_components(
        self, device_id: str, category: Optional[str] = None
    ) -> List[HardwareComponentState]:
        """Resolves all active hardware components or filtered by category."""
        if category:
            sql = """
            SELECT entity_urn, device_id, category, model_name, vendor, serial_hash,
                   attributes_json, observed_at, provenance_source, freshness_state,
                   staleness_score, is_stale, valid_until_epoch_ms, confidence_score,
                   confidence_tier, scan_proves_safe
            FROM v_current_hardware_entities
            WHERE device_id = ? AND category = ?
            ORDER BY observed_at DESC;
            """
            params: Tuple[Any, ...] = (device_id, category)
        else:
            sql = """
            SELECT entity_urn, device_id, category, model_name, vendor, serial_hash,
                   attributes_json, observed_at, provenance_source, freshness_state,
                   staleness_score, is_stale, valid_until_epoch_ms, confidence_score,
                   confidence_tier, scan_proves_safe
            FROM v_current_hardware_entities
            WHERE device_id = ?
            ORDER BY observed_at DESC;
            """
            params = (device_id,)

        try:
            cursor = self.conn.execute(sql, params)
            rows = cursor.fetchall()
            return [self._row_to_hardware_state(r) for r in rows]
        except sqlite3.OperationalError:
            pass  # Fallback to direct table

        # Fallback to direct hardware_entities table
        if category:
            sql_direct = """
            SELECT entity_urn, device_id, category, model_name, vendor, serial_hash,
                   attributes_json, observed_at, provenance_source, scan_proves_safe
            FROM hardware_entities
            WHERE device_id = ? AND category = ?
            ORDER BY observed_at DESC;
            """
            cursor = self.conn.execute(sql_direct, (device_id, category))
        else:
            sql_direct = """
            SELECT entity_urn, device_id, category, model_name, vendor, serial_hash,
                   attributes_json, observed_at, provenance_source, scan_proves_safe
            FROM hardware_entities
            WHERE device_id = ?
            ORDER BY observed_at DESC;
            """
            cursor = self.conn.execute(sql_direct, (device_id,))

        components: List[HardwareComponentState] = []
        for r in cursor.fetchall():
            attrs = json.loads(r[6]) if r[6] else {}
            epoch_ms = self._iso_to_epoch_ms(r[7])
            components.append(
                HardwareComponentState(
                    entity_urn=r[0],
                    device_id=r[1],
                    category=r[2],
                    model_name=r[3],
                    vendor=r[4],
                    serial_hash=r[5],
                    attributes=attrs,
                    observed_at_iso=r[7],
                    observed_at_epoch_ms=epoch_ms,
                    freshness_state="FRESH",
                    staleness_score=0.0,
                    is_stale=False,
                    confidence_score=1.0,
                    confidence_tier="SUBSYSTEM_VERIFIED",
                    provenance_source=r[8],
                    valid_until_epoch_ms=0,
                    scan_proves_safe=False,
                )
            )
        return components

    # =========================================================================
    # Unified Current System State
    # =========================================================================

    def query_current_system_state(self, device_id: str) -> CurrentSystemState:
        """Aggregates unified hardware and OS state summary with freshness metrics."""
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        now_epoch_ms = int(now_dt.timestamp() * 1000)

        os_state = self.query_current_os_state(device_id)
        components = self.query_current_hardware_components(device_id)

        cpu: Optional[HardwareComponentState] = None
        memory: Optional[HardwareComponentState] = None
        storage_volumes: List[HardwareComponentState] = []
        battery: Optional[HardwareComponentState] = None
        network_interfaces: List[HardwareComponentState] = []
        gpus: List[HardwareComponentState] = []
        usb_devices: List[HardwareComponentState] = []

        conf_sum = 0.0
        stale_count = 0

        for comp in components:
            conf_sum += comp.confidence_score
            if comp.is_stale or comp.freshness_state in ("STALE", "EXPIRED"):
                stale_count += 1

            cat_upper = comp.category.upper()
            if cat_upper in ("CPU", "PROCESSOR"):
                if not cpu:
                    cpu = comp
            elif cat_upper in ("MEMORY", "RAM"):
                if not memory:
                    memory = comp
            elif cat_upper in ("STORAGE", "STORAGE_VOLUME", "DISK", "VOLUME"):
                storage_volumes.append(comp)
            elif cat_upper in ("BATTERY", "POWER"):
                if not battery:
                    battery = comp
            elif cat_upper in ("NETWORK", "NETWORK_INTERFACE", "NIC"):
                network_interfaces.append(comp)
            elif cat_upper in ("GPU", "DISPLAY", "GRAPHICS"):
                gpus.append(comp)
            elif cat_upper in ("USB", "PERIPHERAL"):
                usb_devices.append(comp)

        mean_conf = round(conf_sum / len(components), 4) if components else 1.0
        all_fresh = stale_count == 0

        return CurrentSystemState(
            device_id=device_id,
            queried_at_iso=now_iso,
            queried_at_epoch_ms=now_epoch_ms,
            os_state=os_state,
            hardware_components=components,
            cpu=cpu,
            memory=memory,
            storage_volumes=storage_volumes,
            battery=battery,
            network_interfaces=network_interfaces,
            gpus=gpus,
            usb_devices=usb_devices,
            mean_hardware_confidence=mean_conf,
            all_fresh=all_fresh,
            stale_count=stale_count,
            scan_proves_safe=False,
        )

    # =========================================================================
    # Detailed Component Query (Facts + Quality Assessment)
    # =========================================================================

    def query_hardware_component_detail(
        self, entity_urn: str, device_id: Optional[str] = None
    ) -> Optional[HardwareComponentDetail]:
        """Fetches component detail enriched with atomic provenance facts and quality penalties."""
        components = self.query_current_hardware_components(
            device_id=device_id or ""
        ) if device_id else []

        matching_comp: Optional[HardwareComponentState] = None
        if components:
            for c in components:
                if c.entity_urn == entity_urn:
                    matching_comp = c
                    break

        if not matching_comp:
            # Query single component directly
            sql = """
            SELECT entity_urn, device_id, category, model_name, vendor, serial_hash,
                   attributes_json, observed_at, provenance_source, freshness_state,
                   staleness_score, is_stale, valid_until_epoch_ms, confidence_score,
                   confidence_tier, scan_proves_safe
            FROM v_current_hardware_entities
            WHERE entity_urn = ?
            LIMIT 1;
            """
            try:
                cursor = self.conn.execute(sql, (entity_urn,))
                row = cursor.fetchone()
                if row:
                    matching_comp = self._row_to_hardware_state(row)
            except sqlite3.OperationalError:
                pass

        if not matching_comp:
            return None

        # Fetch atomic provenance facts from digital_twin_facts
        facts: List[Dict[str, Any]] = []
        try:
            sql_facts = """
            SELECT fact_id, subject_urn, predicate, object_value, verification_tier,
                   confidence_score, observed_at_iso, evidence_sha256
            FROM digital_twin_facts
            WHERE subject_urn = ?
            ORDER BY observed_at_epoch_ms ASC;
            """
            cursor = self.conn.execute(sql_facts, (entity_urn,))
            for f_row in cursor.fetchall():
                facts.append({
                    "fact_id": f_row[0],
                    "subject_urn": f_row[1],
                    "predicate": f_row[2],
                    "object_value": f_row[3],
                    "verification_tier": f_row[4],
                    "confidence_score": f_row[5],
                    "observed_at_iso": f_row[6],
                    "evidence_sha256": f_row[7],
                })
        except sqlite3.OperationalError:
            pass  # Facts table optional if not yet migrated

        # Fetch latest quality assessment
        assessment: Optional[Dict[str, Any]] = None
        try:
            sql_q = """
            SELECT score_id, collector_id, base_source_quality, final_confidence_score,
                   confidence_tier, latency_ms, penalties_json, corroborating_sources_json, rationale
            FROM observation_quality_scores
            WHERE entity_urn = ?
            ORDER BY evaluated_at_epoch_ms DESC
            LIMIT 1;
            """
            cursor = self.conn.execute(sql_q, (entity_urn,))
            q_row = cursor.fetchone()
            if q_row:
                assessment = {
                    "score_id": q_row[0],
                    "collector_id": q_row[1],
                    "base_source_quality": q_row[2],
                    "final_confidence_score": q_row[3],
                    "confidence_tier": q_row[4],
                    "latency_ms": q_row[5],
                    "penalties": json.loads(q_row[6]) if q_row[6] else {},
                    "corroborating_sources": json.loads(q_row[7]) if q_row[7] else [],
                    "rationale": q_row[8],
                }
        except sqlite3.OperationalError:
            pass

        return HardwareComponentDetail(
            component=matching_comp,
            facts=facts,
            quality_assessment=assessment,
            scan_proves_safe=False,
        )

    # =========================================================================
    # Point-in-Time Historical Reconstruction (INV-QUERY-05)
    # =========================================================================

    def query_hardware_state_at(
        self, target_epoch_ms: int, device_id: str
    ) -> List[HardwareComponentState]:
        """Reconstructs historical hardware topology at specific epoch millisecond."""
        # Query latest observation record for each entity up to target_epoch_ms
        sql = """
        SELECT r.entity_urn, r.device_id, r.observation_type, r.collector_id,
               r.observed_at_iso, r.observed_at_epoch_ms, r.confidence_score,
               r.confidence_tier, r.payload_json, r.ttl_seconds
        FROM system_observation_records r
        INNER JOIN (
            SELECT entity_urn, MAX(observed_at_epoch_ms) AS max_epoch
            FROM system_observation_records
            WHERE device_id = ?
              AND observed_at_epoch_ms <= ?
              AND observation_type IN ('cpu', 'memory', 'storage', 'battery', 'network', 'gpu', 'usb', 'display', 'hardware')
            GROUP BY entity_urn
        ) latest ON r.entity_urn = latest.entity_urn AND r.observed_at_epoch_ms = latest.max_epoch
        ORDER BY r.observed_at_epoch_ms DESC;
        """
        try:
            cursor = self.conn.execute(sql, (device_id, target_epoch_ms))
            rows = cursor.fetchall()
            components: List[HardwareComponentState] = []
            for r in rows:
                payload = json.loads(r[8]) if r[8] else {}
                obs_epoch = r[5]
                ttl_sec = float(r[9]) if r[9] else 60.0
                valid_until_ms = obs_epoch + int(ttl_sec * 1000)

                # Determine historical staleness at target_epoch_ms
                is_stale = target_epoch_ms > valid_until_ms
                freshness = "EXPIRED" if is_stale else "FRESH"
                staleness = 1.0 if is_stale else 0.0

                category = self._map_type_to_category(r[2])
                model_name = str(payload.get("model") or payload.get("name") or category)
                vendor = str(payload.get("vendor", "Apple Inc."))

                components.append(
                    HardwareComponentState(
                        entity_urn=r[0],
                        device_id=r[1],
                        category=category,
                        model_name=model_name,
                        vendor=vendor,
                        serial_hash=str(payload.get("serial_hash", "")),
                        attributes=payload,
                        observed_at_iso=r[4],
                        observed_at_epoch_ms=obs_epoch,
                        freshness_state=freshness,
                        staleness_score=staleness,
                        is_stale=is_stale,
                        confidence_score=float(r[6]),
                        confidence_tier=r[7],
                        provenance_source=r[3],
                        valid_until_epoch_ms=valid_until_ms,
                        scan_proves_safe=False,
                    )
                )
            return components
        except sqlite3.OperationalError:
            return []

    def query_os_state_at(
        self, target_epoch_ms: int, device_id: str
    ) -> Optional[OsStateSnapshot]:
        """Reconstructs historical OS state and security posture at specific epoch millisecond."""
        sql = """
        SELECT r.entity_urn, r.device_id, r.collector_id, r.observed_at_iso,
               r.observed_at_epoch_ms, r.confidence_score, r.confidence_tier,
               r.payload_json
        FROM system_observation_records r
        WHERE r.device_id = ?
          AND r.observed_at_epoch_ms <= ?
          AND r.observation_type IN ('identity', 'os')
        ORDER BY r.observed_at_epoch_ms DESC
        LIMIT 1;
        """
        try:
            cursor = self.conn.execute(sql, (device_id, target_epoch_ms))
            row = cursor.fetchone()
            if not row:
                return None

            payload = json.loads(row[7]) if row[7] else {}
            posture_raw = payload.get("security_posture", {})
            posture = OsSecurityPosture(
                sip_status=str(posture_raw.get("sip_status", payload.get("sip_status", "UNKNOWN"))),
                gatekeeper_status=str(posture_raw.get("gatekeeper_status", payload.get("gatekeeper_status", "UNKNOWN"))),
                firewall_status=str(posture_raw.get("firewall_status", payload.get("firewall_status", "UNKNOWN"))),
                filevault_status=str(posture_raw.get("filevault_status", payload.get("filevault_status", "UNKNOWN"))),
                raw_posture=posture_raw,
            )

            return OsStateSnapshot(
                entity_urn=row[0],
                device_id=row[1],
                os_family=str(payload.get("os_family", "macOS")),
                product_version=str(payload.get("os_version", payload.get("product_version", "15.0"))),
                build_version=str(payload.get("os_build", payload.get("build_version", "24A335"))),
                kernel_release=str(payload.get("kernel_release", "24.0.0")),
                architecture=str(payload.get("architecture", "arm64")),
                security_posture=posture,
                observed_at_iso=row[3],
                observed_at_epoch_ms=row[4],
                freshness_state="FRESH",
                staleness_score=0.0,
                is_stale=False,
                confidence_score=float(row[5]),
                confidence_tier=row[6],
                provenance_source=row[2],
                boot_epoch_ms=payload.get("boot_epoch_ms"),
                uptime_seconds=payload.get("uptime_seconds"),
                scan_proves_safe=False,
            )
        except sqlite3.OperationalError:
            return None

    # =========================================================================
    # Stale Component Filter (INV-QUERY-01)
    # =========================================================================

    def query_stale_components(self, device_id: str) -> List[HardwareComponentState]:
        """Returns hardware components whose observations have decayed or expired."""
        all_comps = self.query_current_hardware_components(device_id)
        return [c for c in all_comps if c.is_stale or c.freshness_state in ("STALE", "EXPIRED", "TOMBSTONED")]

    # =========================================================================
    # Synchronizers (In-Memory Graph & Observation Records)
    # =========================================================================

    def sync_from_graph(self, graph: DigitalTwinGraph, device_id: str) -> int:
        """Synchronizes graph hardware and OS nodes into persistent entity tables."""
        count = 0
        entities = getattr(graph, "entities", getattr(graph, "nodes", {}))
        nodes_list = entities.values() if isinstance(entities, dict) else entities
        for node in nodes_list:
            if node.entity_type in (TwinEntityType.OS_KERNEL, "OPERATING_SYSTEM", "OS_KERNEL"):
                attrs = node.attributes
                security_posture = {
                    "sip_status": attrs.get("sip_status", "ENABLED"),
                    "gatekeeper_status": attrs.get("gatekeeper_status", "ENABLED"),
                    "firewall_status": attrs.get("firewall_status", "ENABLED"),
                    "filevault_status": attrs.get("filevault_status", "ENABLED"),
                }
                sql = """
                INSERT OR REPLACE INTO os_kernel_entities (
                    entity_urn, device_id, os_family, product_version, build_version,
                    kernel_release, architecture, security_posture_json, observed_at,
                    provenance_source, scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                """
                self.conn.execute(
                    sql,
                    (
                        node.entity_id,
                        device_id,
                        str(attrs.get("os_family", "macOS")),
                        str(attrs.get("product_version", "15.0")),
                        str(attrs.get("build_version", "24A335")),
                        str(attrs.get("kernel_release", "24.0.0")),
                        str(attrs.get("architecture", "arm64")),
                        json.dumps(security_posture, sort_keys=True),
                        node.updated_at,
                        node.provenance_source or "graph_sync",
                    ),
                )
                count += 1

            elif node.entity_type in (TwinEntityType.HARDWARE_DEVICE, "HARDWARE_DEVICE"):
                cat = self._map_entity_type_to_category(node.entity_type, node.attributes)
                sql = """
                INSERT OR REPLACE INTO hardware_entities (
                    entity_urn, device_id, category, model_name, vendor,
                    serial_hash, attributes_json, observed_at, provenance_source,
                    scan_proves_safe
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0);
                """
                self.conn.execute(
                    sql,
                    (
                        node.entity_id,
                        device_id,
                        cat,
                        str(node.attributes.get("model", node.attributes.get("name", cat))),
                        str(node.attributes.get("vendor", "Apple Inc.")),
                        str(node.attributes.get("serial_hash", "")),
                        json.dumps(node.attributes, sort_keys=True),
                        node.updated_at,
                        node.provenance_source or "graph_sync",
                    ),
                )
                count += 1

        self.conn.commit()
        return count

    # =========================================================================
    # Internal Helpers
    # =========================================================================

    @staticmethod
    def _row_to_os_snapshot(row: Tuple[Any, ...]) -> OsStateSnapshot:
        posture_raw = json.loads(row[7]) if row[7] else {}
        posture = OsSecurityPosture(
            sip_status=str(posture_raw.get("sip_status", "UNKNOWN")),
            gatekeeper_status=str(posture_raw.get("gatekeeper_status", "UNKNOWN")),
            firewall_status=str(posture_raw.get("firewall_status", "UNKNOWN")),
            filevault_status=str(posture_raw.get("filevault_status", "UNKNOWN")),
            raw_posture=posture_raw,
        )
        epoch_ms = HardwareOsQueryEngine._iso_to_epoch_ms(row[8])

        return OsStateSnapshot(
            entity_urn=row[0],
            device_id=row[1],
            os_family=row[2],
            product_version=row[3],
            build_version=row[4],
            kernel_release=row[5],
            architecture=row[6],
            security_posture=posture,
            observed_at_iso=row[8],
            observed_at_epoch_ms=epoch_ms,
            freshness_state=row[10],
            staleness_score=float(row[11]),
            is_stale=bool(row[12]),
            confidence_score=float(row[13]),
            confidence_tier=row[14],
            provenance_source=row[9],
            boot_epoch_ms=posture_raw.get("boot_epoch_ms"),
            uptime_seconds=posture_raw.get("uptime_seconds"),
            scan_proves_safe=bool(row[15]),
        )

    @staticmethod
    def _row_to_hardware_state(row: Tuple[Any, ...]) -> HardwareComponentState:
        attrs = json.loads(row[6]) if row[6] else {}
        epoch_ms = HardwareOsQueryEngine._iso_to_epoch_ms(row[7])

        return HardwareComponentState(
            entity_urn=row[0],
            device_id=row[1],
            category=row[2],
            model_name=row[3],
            vendor=row[4],
            serial_hash=row[5],
            attributes=attrs,
            observed_at_iso=row[7],
            observed_at_epoch_ms=epoch_ms,
            freshness_state=row[9],
            staleness_score=float(row[10]),
            is_stale=bool(row[11]),
            valid_until_epoch_ms=int(row[12]) if row[12] else 0,
            confidence_score=float(row[13]),
            confidence_tier=row[14],
            provenance_source=row[8],
            scan_proves_safe=bool(row[15]),
        )

    @staticmethod
    def _iso_to_epoch_ms(iso_str: str) -> int:
        try:
            clean = iso_str.replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean)
            return int(dt.timestamp() * 1000)
        except Exception:
            return 0

    @staticmethod
    def _map_type_to_category(obs_type: str) -> str:
        mapping = {
            "cpu": "CPU",
            "memory": "MEMORY",
            "storage": "STORAGE",
            "battery": "BATTERY",
            "network": "NETWORK",
            "gpu": "GPU",
            "usb": "USB",
            "display": "DISPLAY",
        }
        return mapping.get(obs_type.lower(), "OTHER")

    @staticmethod
    def _map_entity_type_to_category(
        entity_type: Any, attrs: Dict[str, Any]
    ) -> str:
        cat_hint = str(attrs.get("category", "")).upper()
        if cat_hint in HardwareCategory.__members__:
            return cat_hint
        subsystem = str(attrs.get("subsystem", "")).upper()
        if subsystem in HardwareCategory.__members__:
            return subsystem
        return "HARDWARE"
