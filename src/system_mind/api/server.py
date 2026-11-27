"""HTTP Presentation & Wire API Server for SYSTEM MIND X control plane."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
import sqlite3
import time
from typing import Any, Dict, Optional
import urllib.parse
import uuid

from system_mind.api.models import ApiStatus, ErrorCode
from system_mind.database.connection import DatabaseConfig, DatabaseConnectionManager
from system_mind.database.migrator import DatabaseMigrator
from system_mind.database.telemetry_repo import TelemetryRepository
from system_mind.macos.inventory_api import MacOsInventoryApi
from system_mind.macos.inventory_models import InventorySection, MacOsInventoryRequest
from system_mind.applications.models import ComponentOwnership
from system_mind.applications.profile_api import (
    ApplicationProfileDetailApi,
    ApplicationProfileQueryRequest,
)
from system_mind.applications.usage_privacy import (
    GLOBAL_APP_SENTINEL,
    ProhibitedSurveillanceCategory,
    UsagePrivacyMode,
)

logger = logging.getLogger(__name__)


class SystemMindHttpHandler(BaseHTTPRequestHandler):
    """HTTP request handler implementing canonical API envelopes and RFC 7807 errors."""

    # Bound repository and inventory API (injected by server)
    repo: TelemetryRepository
    inventory_api: MacOsInventoryApi
    profile_api: ApplicationProfileDetailApi
    _mock_profile_api: Optional[ApplicationProfileDetailApi] = None

    @classmethod
    def _get_profile_api(cls, use_mock: bool) -> ApplicationProfileDetailApi:
        """Select either live persistence API or isolated read-only mock catalog."""
        if use_mock:
            if cls._mock_profile_api is None:
                cls._mock_profile_api = ApplicationProfileDetailApi.create_ephemeral_mock_api()
            return cls._mock_profile_api
        return cls.profile_api

    def _send_json_response(self, status_code: int, payload: Dict[str, Any]) -> None:
        """Send formatted JSON response with standard CORS headers."""
        response_bytes = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(response_bytes)

    def do_OPTIONS(self) -> None:
        """Handle CORS preflight requests."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_GET(self) -> None:
        """Handle GET requests for sensor metrics, digital twin summary, and audit ledger."""
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path == "/api/v1/sensors/metrics":
            start_t = time.perf_counter()
            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            summary = self.inventory_api.get_summary(use_mock=use_mock)

            # Record observation in SQLite database
            obs_payload = summary.to_dict()
            obs_id = f"obs-metrics-{uuid.uuid4().hex[:8]}"
            self.repo.record_observation(
                observation_id=obs_id,
                observation_type="HARDWARE_METRICS",
                source="mock_companion" if use_mock else "darwin_companion",
                payload=obs_payload,
            )

            cpu_usage = 10.0
            total_mem = max(summary.total_memory_bytes // (1024 * 1024), 8192)
            used_mem = int(total_mem * (summary.memory_pressure_pct / 100.0)) if summary.memory_pressure_pct > 0 else total_mem // 4

            response_data = {
                "cpu_usage_pct": cpu_usage,
                "memory_used_mb": used_mem,
                "memory_total_mb": total_mem,
                "active_processes": summary.running_process_count,
                "quarantined_files_count": 0,
                "broker_connected": True,
                "mock_mode": use_mock,
                "last_sampled": datetime.now(timezone.utc).isoformat(),
            }

            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "data": response_data,
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/twin/summary":
            start_t = time.perf_counter()
            twin_data = self.repo.get_digital_twin_summary()
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "data": twin_data,
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/audit/ledger":
            start_t = time.perf_counter()
            ledger = self.repo.get_audit_ledger(limit=20)
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "data": ledger,
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/applications/profiles":
            start_t = time.perf_counter()
            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            device_id = query_params.get("device_id", ["default"])[0]
            ownership = query_params.get("ownership", [None])[0]
            category = query_params.get("category", [None])[0]
            purpose = query_params.get("purpose", [None])[0]
            search = query_params.get("search", [None])[0]
            sig_status = query_params.get("signature_status", [None])[0]
            has_devs = query_params.get("has_deviations_only", ["0"])[0] in ("1", "true")
            prot_only = query_params.get("protected_only", ["0"])[0] in ("1", "true")
            limit = int(query_params.get("limit", ["100"])[0])
            offset = int(query_params.get("offset", ["0"])[0])

            q_req = ApplicationProfileQueryRequest(
                device_id=device_id,
                ownership=ComponentOwnership(ownership) if ownership else None,
                category=category,
                purpose=purpose,
                signature_status=sig_status,
                search=search,
                has_deviations_only=has_devs,
                protected_only=prot_only,
                limit=limit,
                offset=offset,
            )
            active_api = self._get_profile_api(use_mock=use_mock)
            q_res = active_api.list_profiles(request=q_req)
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "mock_mode": use_mock,
                "data": q_res.to_dict(),
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/applications/profile":
            start_t = time.perf_counter()
            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            ident = query_params.get("id", [None])[0] or query_params.get("urn", [None])[0]
            if not ident:
                self._send_json_response(400, {
                    "version": "1.0.0",
                    "status": "error",
                    "error": {
                        "code": "E3001",
                        "message": "Missing required query parameter: 'id' or 'urn'",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                })
                return

            device_id = query_params.get("device_id", ["default"])[0]
            active_api = self._get_profile_api(use_mock=use_mock)
            detail = active_api.get_profile_detail(identifier=ident, device_id=device_id)
            if detail is None:
                self._send_json_response(404, {
                    "version": "1.0.0",
                    "status": "error",
                    "error": {
                        "code": "E5001",
                        "message": f"Application profile not found for identifier: '{ident}'",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                })
                return

            filtered_detail = active_api.privacy_controller.apply_privacy_controls_to_detail_dict(
                detail.to_dict(),
                device_id=device_id,
            )
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "mock_mode": use_mock,
                "data": filtered_detail,
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/applications/summary":
            start_t = time.perf_counter()
            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            device_id = query_params.get("device_id", ["default"])[0]
            active_api = self._get_profile_api(use_mock=use_mock)
            metrics = active_api.get_inventory_metrics(device_id=device_id)
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "mock_mode": use_mock,
                "data": metrics.to_dict(),
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/applications/privacy":
            start_t = time.perf_counter()
            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            device_id = query_params.get("device_id", ["default"])[0]
            app_id = query_params.get("app_id", [None])[0]
            active_api = self._get_profile_api(use_mock=use_mock)
            ctrl = active_api.privacy_controller

            selected_policy = (
                ctrl.get_effective_policy(app_id=app_id, device_id=device_id)
                if app_id
                else ctrl.get_global_policy(device_id=device_id)
            )
            envelope = {
                "version": "1.0.0",
                "request_id": f"req-{uuid.uuid4().hex[:8]}",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "mock_mode": use_mock,
                "data": {
                    "summary": ctrl.get_privacy_summary(device_id=device_id).to_dict(),
                    "policy": selected_policy.to_dict(),
                    "policies": [p.to_dict() for p in ctrl.list_policies(device_id=device_id)],
                    "recent_events": ctrl.list_audit_events(device_id=device_id, limit=25),
                    "prohibited_categories": [c.value for c in ProhibitedSurveillanceCategory],
                    "platform_status": ctrl.platform_status.value,
                    "scan_proves_safe": False,
                },
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        else:
            self._send_json_response(404, {
                "version": "1.0.0",
                "status": "error",
                "error": {
                    "code": "E5001",
                    "message": f"Endpoint not found: {path}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            })

    def do_POST(self) -> None:
        """Handle POST requests for governance approvals and file trust inspection."""
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b"{}"

        try:
            req_data = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json_response(400, {
                "version": "1.0.0",
                "status": "error",
                "error": {
                    "code": "E3002",
                    "message": "Malformed JSON body",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            })
            return

        if path == "/api/v1/governance/approvals":
            start_t = time.perf_counter()
            # Invariant: Mutating operations strictly require a unique idempotency key
            idempotency_key = req_data.get("idempotency_key")
            if not idempotency_key:
                self._send_json_response(400, {
                    "version": "1.0.0",
                    "status": "error",
                    "error": {
                        "code": "E3003",
                        "message": "Missing required idempotency_key for mutating governance operation",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                })
                return

            payload = req_data.get("payload", {})
            action_id = payload.get("action_id", "unknown_action")
            verdict = payload.get("verdict", "REJECTED")
            justification = payload.get("justification", "")
            caller = req_data.get("caller_identity", "operator:console")

            # Persist immutable audit event to SQLite hash-chain
            audit_record = self.repo.record_audit_event(
                actor_urn=caller,
                action_urn="governance.submit_approval",
                risk_tier="HIGH",
                payload={
                    "action_id": action_id,
                    "verdict": verdict,
                    "justification": justification,
                    "idempotency_key": idempotency_key,
                },
            )

            envelope = {
                "version": "1.0.0",
                "request_id": req_data.get("request_id", f"req-{uuid.uuid4().hex[:8]}"),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "data": {
                    "action_id": action_id,
                    "verdict": verdict,
                    "recorded_at": audit_record["timestamp"],
                    "sequence_id": audit_record["sequence_id"],
                },
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/filetrust/inspect":
            start_t = time.perf_counter()
            file_path = req_data.get("path") or req_data.get("payload", {}).get("path", "")
            state = "QUARANTINED"
            reason = "Untrusted external payload; quarantine enforced until provenance and micro-VM verification complete."

            envelope = {
                "version": "1.0.0",
                "request_id": req_data.get("request_id", f"req-{uuid.uuid4().hex[:8]}"),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "success",
                "data": {
                    "path": file_path,
                    "state": state,
                    "reason": reason,
                },
                "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }
            self._send_json_response(200, envelope)

        elif path == "/api/v1/applications/privacy":
            start_t = time.perf_counter()
            idempotency_key = req_data.get("idempotency_key")
            if not idempotency_key:
                self._send_json_response(400, {
                    "version": "1.0.0",
                    "status": "error",
                    "error": {
                        "code": "E3003",
                        "message": "Missing required idempotency_key for privacy control mutation",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                })
                return

            query_params = urllib.parse.parse_qs(parsed_url.query)
            use_mock = query_params.get("mock", ["0"])[0] in ("1", "true")
            active_api = self._get_profile_api(use_mock=use_mock)
            ctrl = active_api.privacy_controller

            payload = req_data.get("payload", req_data)
            action = str(payload.get("action", "update_policy"))
            device_id = str(payload.get("device_id", "default"))
            app_id = str(payload.get("app_id") or GLOBAL_APP_SENTINEL)
            actor = str(req_data.get("caller_identity", "operator:console"))

            try:
                if action == "update_policy":
                    mode_raw = payload.get("privacy_mode", UsagePrivacyMode.BALANCED_PSEUDONYMIZED.value)
                    mode = UsagePrivacyMode(str(mode_raw))
                    policy = ctrl.set_policy(
                        app_id=app_id,
                        privacy_mode=mode,
                        device_id=device_id,
                        collect_process_telemetry=payload.get("collect_process_telemetry"),
                        collect_command_line_args=payload.get("collect_command_line_args"),
                        collect_resource_baselines=payload.get("collect_resource_baselines"),
                        collect_behaviour_observations=payload.get("collect_behaviour_observations"),
                        collect_network_metadata=payload.get("collect_network_metadata"),
                        retain_raw_paths=payload.get("retain_raw_paths"),
                        strip_window_titles=payload.get("strip_window_titles"),
                        pseudonymize_usernames=payload.get("pseudonymize_usernames"),
                        retention_days=payload.get("retention_days"),
                        consent_granted=payload.get("consent_granted"),
                        updated_by=actor,
                        reason=str(payload.get("reason", "Updated via HTTP API")),
                        idempotency_key=str(idempotency_key),
                        requested_facets=payload.get("requested_facets"),
                    )
                    resp_data: Dict[str, Any] = {
                        "policy": policy.to_dict(),
                        "summary": ctrl.get_privacy_summary(device_id=device_id).to_dict(),
                        "policies": [p.to_dict() for p in ctrl.list_policies(device_id=device_id)],
                        "recent_events": ctrl.list_audit_events(device_id=device_id, limit=25),
                        "scan_proves_safe": False,
                    }
                elif action == "purge_usage_metadata":
                    if not payload.get("app_id") or payload.get("app_id") == GLOBAL_APP_SENTINEL:
                        self._send_json_response(400, {
                            "version": "1.0.0",
                            "status": "error",
                            "error": {
                                "code": "E3001",
                                "message": "Missing required specific 'app_id' for purge_usage_metadata",
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            },
                        })
                        return
                    purge_res = ctrl.purge_app_usage_metadata(
                        app_id=app_id,
                        device_id=device_id,
                        actor=actor,
                        idempotency_key=str(idempotency_key),
                    )
                    resp_data = {
                        "purge_result": purge_res.to_dict(),
                        "summary": ctrl.get_privacy_summary(device_id=device_id).to_dict(),
                        "policies": [p.to_dict() for p in ctrl.list_policies(device_id=device_id)],
                        "recent_events": ctrl.list_audit_events(device_id=device_id, limit=25),
                        "scan_proves_safe": False,
                    }
                else:
                    self._send_json_response(400, {
                        "version": "1.0.0",
                        "status": "error",
                        "error": {
                            "code": "E3002",
                            "message": f"Unsupported privacy action: '{action}'",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        },
                    })
                    return

                self._send_json_response(200, {
                    "version": "1.0.0",
                    "request_id": req_data.get("request_id", f"req-{uuid.uuid4().hex[:8]}"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": "success",
                    "mock_mode": use_mock,
                    "data": resp_data,
                    "execution_duration_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
                })
            except ValueError as err:
                err_msg = str(err)
                is_charter = "SC-04" in err_msg or "SC-03" in err_msg or "SC-02" in err_msg or "NG-02" in err_msg
                self._send_json_response(403 if is_charter else 400, {
                    "version": "1.0.0",
                    "status": "error",
                    "error": {
                        "code": "E2001_CHARTER_INVARIANT_BREACH" if is_charter else "E3002",
                        "message": err_msg,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                })

        else:
            self._send_json_response(404, {
                "version": "1.0.0",
                "status": "error",
                "error": {
                    "code": "E5001",
                    "message": f"Endpoint not found: {path}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            })

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress default HTTP server stderr console output."""
        return


def create_api_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    db_conn: Optional[sqlite3.Connection] = None,
    profile_api: Optional[ApplicationProfileDetailApi] = None,
) -> HTTPServer:
    """Create and configure the SYSTEM MIND X HTTP server."""
    if db_conn is None:
        cfg = DatabaseConfig(db_path=":memory:")
        db_conn = DatabaseConnectionManager.connect(cfg)
        migrator = DatabaseMigrator(config=cfg)
        migrator.apply_all(db_conn)

    repo = TelemetryRepository(db_conn)
    inventory_api = MacOsInventoryApi()
    effective_profile_api = profile_api or ApplicationProfileDetailApi(db_conn=db_conn)

    class BoundHandler(SystemMindHttpHandler):
        pass

    BoundHandler.repo = repo
    BoundHandler.inventory_api = inventory_api
    BoundHandler.profile_api = effective_profile_api

    return HTTPServer((host, port), BoundHandler)
