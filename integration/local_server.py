"""Offline-first, loopback-only local HTTP server for Lumina Clinical workbench & API.

Security and governance invariants:
- Refuses to bind any non-loopback host (only 127.0.0.1, localhost, ::1).
- Enforces single active authentication session per user.
- Enforces server-side RBAC, institution isolation, and encounter assignment.
- Never trusts client-supplied reviewer identity; verified_by comes from the active session.
- Enforces contracts/extraction-v1.schema.json on every extraction payload.
- Permanently blocks clinical export (BUILD stage) and logs attempts in hash-chained audit log.
- Zero external network calls, zero paid AI APIs, zero clinical writes to Git repository.
"""
from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass, field
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any, Callable
from urllib.parse import urlparse

from dsa.benchmark import evaluate as evaluate_benchmark
from dsa.evidence_ledger import Fact
from dsa.local_vision import MAX_IMAGE_BYTES
from dsa.quality_gate import assess_quality
from integration.auth_session import (
    AuthSession,
    EncounterAssignment,
    HashChainedAuditLog,
    SingleSessionStore,
    authorize_action,
    validate_firebase_spark_claims,
)
from integration.contract_bridge import (
    build_draft_summary,
    prepare_and_extract_page,
    promote_candidate,
)
from integration.security_headers import (
    build_security_headers,
    ensure_loopback_host,
    is_allowed_origin,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
INTEGRATION_VERSION = "antigravity-integration/0.1.0-build"
MAX_JSON_BODY_BYTES = 18 * 1024 * 1024  # Accommodates base64-encoded 12 MiB image


@dataclass
class PilotAccount:
    user_id: str
    passcode: str
    institution: str
    roles: frozenset[str]


@dataclass
class EncounterState:
    assignment: EncounterAssignment
    pages_by_hash: dict[str, dict[str, Any]] = field(default_factory=dict)
    page_order: list[str] = field(default_factory=list)
    verified_facts: list[Fact] = field(default_factory=list)
    promoted_keys: set[tuple[str, int]] = field(default_factory=set)
    quarantined: list[dict[str, Any]] = field(default_factory=list)


class LuminaLocalApp:
    """Thread-safe local application state for synthetic development & pilot testing."""

    def __init__(
        self,
        *,
        accounts: list[PilotAccount] | None = None,
        encounters: list[EncounterAssignment] | None = None,
        extractor: Callable[[bytes], dict[str, Any]] | None = None,
        firebase_project_id: str | None = None,
        session_ttl_seconds: int = 8 * 3600,
    ):
        self._lock = threading.RLock()
        self.sessions = SingleSessionStore(ttl_seconds=session_ttl_seconds)
        self.audit = HashChainedAuditLog()
        self.extractor = extractor
        self.firebase_project_id = firebase_project_id
        self._accounts: dict[str, PilotAccount] = {}
        self._encounters: dict[str, EncounterState] = {}

        for acc in accounts or []:
            self.register_account(acc)
        for enc in encounters or []:
            self.register_encounter(enc)

    def register_account(self, account: PilotAccount) -> None:
        with self._lock:
            self._accounts[account.user_id] = account

    def register_encounter(self, assignment: EncounterAssignment) -> None:
        with self._lock:
            self._encounters[assignment.encounter_id] = EncounterState(assignment=assignment)

    def login_local(self, user_id: str, passcode: str) -> tuple[AuthSession, bool]:
        with self._lock:
            account = self._accounts.get(user_id)
            if account is None or not isinstance(passcode, str) or not hmac.compare_digest(account.passcode, passcode):
                raise PermissionError("INVALID_CREDENTIALS")
            session, revoked = self.sessions.start_session(
                user_id=account.user_id,
                institution=account.institution,
                roles=account.roles,
                auth_provider="local_pilot",
            )
            self.audit.append(
                session.user_id,
                "session_started",
                "AUTH",
                session_revoked=revoked,
                result="OK",
            )
            return session, revoked

    def login_firebase_claims(self, claims: dict[str, Any]) -> tuple[AuthSession, bool]:
        with self._lock:
            if not self.firebase_project_id:
                raise PermissionError("FIREBASE_AUTH_NOT_CONFIGURED")
            identity = validate_firebase_spark_claims(
                claims,
                expected_project_id=self.firebase_project_id,
            )
            session, revoked = self.sessions.start_session(
                user_id=identity["user_id"],
                institution=identity["institution"],
                roles=identity["roles"],
                auth_provider=identity["auth_provider"],
            )
            self.audit.append(
                session.user_id,
                "session_started",
                "AUTH",
                session_revoked=revoked,
                result="OK",
            )
            return session, revoked

    def logout(self, token: str) -> bool:
        with self._lock:
            session = self.sessions.authenticate(token)
            if session is None:
                return False
            self.sessions.revoke_token(token)
            self.audit.append(session.user_id, "session_ended", "AUTH", result="OK")
            return True

    def list_encounters(self, session: AuthSession) -> list[dict[str, Any]]:
        with self._lock:
            allowed, reason = authorize_action(session, "view", self.sessions)
            if not allowed:
                raise PermissionError(reason)
            visible = []
            for state in self._encounters.values():
                enc = state.assignment
                if enc.institution != session.institution:
                    continue
                if "auditor" not in session.roles and session.user_id not in enc.assigned_users:
                    continue
                visible.append(
                    {
                        "encounter_id": enc.encounter_id,
                        "institution": enc.institution,
                        "page_count": len(state.page_order),
                        "verified_fact_count": len(state.verified_facts),
                        "quarantined_count": len(state.quarantined),
                    }
                )
            return visible

    def submit_page(
        self,
        session: AuthSession,
        encounter_id: str,
        raw_bytes: bytes,
        *,
        manual_candidates: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            state = self._encounters.get(encounter_id)
            if state is None:
                raise KeyError("ENCOUNTER_NOT_FOUND")
            allowed, reason = authorize_action(session, "capture_page", self.sessions, state.assignment)
            if not allowed:
                raise PermissionError(reason)

            extractor = self.extractor
            if manual_candidates is not None:
                def _manual_extractor(_raw: bytes) -> dict[str, Any]:
                    return {"document_type": "unknown", "candidates": manual_candidates}
                extractor = _manual_extractor

            page_record = prepare_and_extract_page(
                raw_bytes,
                encounter_id=encounter_id,
                extractor=extractor,
            )
            digest = page_record["source_sha256"]
            if digest in state.pages_by_hash:
                self.audit.append(
                    session.user_id,
                    "page_duplicate",
                    encounter_id,
                    source_sha256=digest,
                    status="EXACT_DUPLICATE",
                )
                return {
                    "requested_encounter": encounter_id,
                    "source_sha256": digest,
                    "status": "EXACT_DUPLICATE",
                    "final_export_allowed": False,
                }

            page_record["page_number"] = len(state.page_order) + 1
            state.pages_by_hash[digest] = page_record
            state.page_order.append(digest)
            self.audit.append(
                session.user_id,
                "page_captured",
                encounter_id,
                source_sha256=digest,
                status=page_record["status"],
            )
            return dict(page_record)

    def get_pages(self, session: AuthSession, encounter_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._encounters.get(encounter_id)
            if state is None:
                raise KeyError("ENCOUNTER_NOT_FOUND")
            allowed, reason = authorize_action(session, "view", self.sessions, state.assignment)
            if not allowed:
                raise PermissionError(reason)
            pages = []
            for digest in state.page_order:
                page = dict(state.pages_by_hash[digest])
                promoted = [idx for (h, idx) in state.promoted_keys if h == digest]
                page["promoted_indices"] = sorted(promoted)
                pages.append(page)
            return {
                "encounter_id": encounter_id,
                "pages": pages,
                "quarantined": list(state.quarantined),
                "final_export_allowed": False,
            }

    def verify_candidate(
        self,
        session: AuthSession,
        encounter_id: str,
        *,
        source_sha256: str,
        candidate_index: int,
        fact_id: str,
        confirmed_encounter: str,
        page: int,
        field: str,
        value: Any,
        clinical_date: str,
        region: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            state = self._encounters.get(encounter_id)
            if state is None:
                raise KeyError("ENCOUNTER_NOT_FOUND")
            allowed, reason = authorize_action(session, "verify_fact", self.sessions, state.assignment)
            if not allowed:
                raise PermissionError(reason)
            page_record = state.pages_by_hash.get(source_sha256)
            if page_record is None:
                raise KeyError("PAGE_NOT_FOUND")

            result = promote_candidate(
                page_record["extraction"],
                candidate_index,
                fact_id=fact_id,
                confirmed_encounter=confirmed_encounter,
                verified_by=session.user_id,
                page=page,
                field=field,
                value=value,
                clinical_date=clinical_date,
                region=region,
            )

            if result["status"] == "QUARANTINED_IDENTITY_MISMATCH":
                state.quarantined.append(result)
                self.audit.append(
                    session.user_id,
                    "candidate_quarantined",
                    encounter_id,
                    source_sha256=source_sha256,
                    reason="IDENTITY_MISMATCH",
                )
                return result

            fact: Fact = result["fact"]
            state.verified_facts.append(fact)
            state.promoted_keys.add((source_sha256, candidate_index))
            self.audit.append(
                session.user_id,
                "fact_verified",
                encounter_id,
                source_sha256=source_sha256,
                fact_id=fact.id,
                result="VERIFIED",
            )
            return {
                "status": "VERIFIED",
                "fact": fact.__dict__,
                "verbatim": result["verbatim"],
                "date_as_written": result["date_as_written"],
                "source_sha256": source_sha256,
                "final_export_allowed": False,
            }

    def get_draft(self, session: AuthSession, encounter_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._encounters.get(encounter_id)
            if state is None:
                raise KeyError("ENCOUNTER_NOT_FOUND")
            allowed, reason = authorize_action(session, "draft", self.sessions, state.assignment)
            if not allowed:
                raise PermissionError(reason)
            packet = build_draft_summary(encounter_id, state.verified_facts)
            self.audit.append(
                session.user_id,
                "draft_generated",
                encounter_id,
                evidence_hash=packet["evidence_hash"],
                status=packet["status"],
            )
            return packet

    def block_export(self, session: AuthSession, encounter_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._encounters.get(encounter_id)
            if state is None:
                raise KeyError("ENCOUNTER_NOT_FOUND")
            allowed, reason = authorize_action(session, "view", self.sessions, state.assignment)
            if not allowed:
                raise PermissionError(reason)
            self.audit.append(
                session.user_id,
                "export_blocked",
                encounter_id,
                reason="BUILD_STAGE_RELEASE_BLOCKED",
            )
            return {
                "error": "EXPORT_BLOCKED",
                "final_export_allowed": False,
                "clinical_release_allowed": False,
                "reason": "BUILD stage: clinical release gates not passed",
            }

    def score_benchmark(self, session: AuthSession, reference: dict[str, Any], predictions: dict[str, Any], version: str) -> dict[str, Any]:
        with self._lock:
            allowed, reason = authorize_action(session, "benchmark", self.sessions)
            if not allowed:
                raise PermissionError(reason)
            metrics = evaluate_benchmark(reference, predictions, version)
            self.audit.append(
                session.user_id,
                "benchmark_scored",
                "BENCHMARK",
                document_hash=metrics["reference_hash"],
                result="OK",
            )
            return metrics

    def assess_quality_gate(
        self,
        session: AuthSession,
        *,
        scores: dict[str, float],
        critical_errors: int,
        unseen_evaluated: bool,
        reference_reviewed: bool,
    ) -> dict[str, Any]:
        with self._lock:
            allowed, reason = authorize_action(session, "benchmark", self.sessions)
            if not allowed:
                raise PermissionError(reason)
            report = assess_quality(scores, critical_errors, unseen_evaluated, reference_reviewed)
            self.audit.append(
                session.user_id,
                "quality_gate_assessed",
                "BENCHMARK",
                result="TARGET_MET" if report["engineering_target_met"] else "BLOCKED",
            )
            return report

    def get_audit(self, session: AuthSession) -> dict[str, Any]:
        with self._lock:
            allowed, reason = authorize_action(session, "view_audit", self.sessions)
            if not allowed:
                raise PermissionError(reason)
            return {
                "chain_valid": self.audit.verify_chain(),
                "entries": self.audit.entries(),
                "final_export_allowed": False,
            }


def create_synthetic_demo_app(extractor: Callable[[bytes], dict[str, Any]] | None = None) -> LuminaLocalApp:
    """Create a synthetic-only demo app for local testing. Never contains real patient data."""
    return LuminaLocalApp(
        accounts=[
            PilotAccount("res_demo_01", "synthetic-resident-pass", "HOSP_SYNTH_A", frozenset({"resident"})),
            PilotAccount("clin_demo_01", "synthetic-clinician-pass", "HOSP_SYNTH_A", frozenset({"treating_clinician"})),
            PilotAccount("aud_demo_01", "synthetic-auditor-pass", "HOSP_SYNTH_A", frozenset({"auditor"})),
        ],
        encounters=[
            EncounterAssignment(
                encounter_id="SYNTH-ENC-001",
                institution="HOSP_SYNTH_A",
                assigned_users={"res_demo_01", "clin_demo_01"},
            )
        ],
        extractor=extractor,
    )


class LuminaHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        app: LuminaLocalApp,
        static_root: Path = REPO_ROOT,
    ):
        host, port = server_address
        safe_host = ensure_loopback_host(host)
        self.app = app
        self.static_root = Path(static_root)
        super().__init__((safe_host, port), _LuminaRequestHandler)


class _LuminaRequestHandler(BaseHTTPRequestHandler):
    server: LuminaHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress default stdout logging so request bodies/headers are never printed.
        return

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        headers = build_security_headers(content_type)
        headers["Content-Length"] = str(len(body))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _send_static_asset(self, rel_path: str, content_type: str) -> None:
        root = self.server.static_root.resolve()
        target = (root / rel_path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND"})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND"})
            return
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), content_type)

    def _send_html_file(self, filename: str) -> None:
        self._send_static_asset(filename, "text/html; charset=utf-8")

    def _check_origin(self) -> bool:
        origin = self.headers.get("Origin")
        return is_allowed_origin(origin, self.server.server_port)

    def _read_json(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            raise ValueError("Content-Length required")
        try:
            length = int(length_header)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length") from exc
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            raise OverflowError("Payload exceeds maximum allowed size")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"), parse_constant=self._reject_json_constant)
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    @staticmethod
    def _reject_json_constant(token: str) -> None:
        raise ValueError(f"Non-standard JSON constant refused: {token}")

    def _extract_bearer(self) -> str:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return ""
        return auth[len("Bearer "):].strip()

    def _require_session(self) -> AuthSession | None:
        token = self._extract_bearer()
        session = self.server.app.sessions.authenticate(token)
        if session is None:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "SESSION_INACTIVE"})
            return None
        return session

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in {"/frontend", "/frontend/", "/frontend/index.html", "/hub"}:
            self._send_html_file("frontend/index.html")
            return
        if path in {"/manifest.json", "/frontend/manifest.json"}:
            self._send_static_asset("frontend/manifest.json", "application/manifest+json; charset=utf-8")
            return
        if path in {"/sw.js", "/frontend/sw.js"}:
            self._send_static_asset("frontend/sw.js", "application/javascript; charset=utf-8")
            return
        if path in {"/icon.svg", "/frontend/icon.svg"}:
            self._send_static_asset("frontend/icon.svg", "image/svg+xml; charset=utf-8")
            return
        if path in {"/icon-192.png", "/frontend/icon-192.png"}:
            self._send_static_asset("frontend/icon-192.png", "image/png")
            return
        if path in {"/icon-512.png", "/frontend/icon-512.png"}:
            self._send_static_asset("frontend/icon-512.png", "image/png")
            return
        if path in {"/", "/index.html", "/workbench", "/clinical-workbench.html"}:
            self._send_html_file("clinical-workbench.html")
            return
        if path in {"/dashboard", "/benchmark-dashboard.html"}:
            self._send_html_file("benchmark-dashboard.html")
            return
        if path == "/api/v1/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "OK",
                    "version": INTEGRATION_VERSION,
                    "stage": "BUILD_ONLY",
                    "offline_local_only": True,
                    "clinical_release_allowed": False,
                    "final_export_allowed": False,
                },
            )
            return

        session = self._require_session()
        if session is None:
            return

        try:
            if path == "/api/v1/encounters":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "encounters": self.server.app.list_encounters(session),
                        "final_export_allowed": False,
                    },
                )
                return
            if path == "/api/v1/audit":
                self._send_json(HTTPStatus.OK, self.server.app.get_audit(session))
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 5 and parts[:3] == ["api", "v1", "encounters"]:
                encounter_id, sub = parts[3], parts[4]
                if sub == "pages":
                    self._send_json(HTTPStatus.OK, self.server.app.get_pages(session, encounter_id))
                    return
                if sub == "draft":
                    self._send_json(HTTPStatus.OK, self.server.app.get_draft(session, encounter_id))
                    return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND"})
        except PermissionError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc).strip("'")})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        if not self._check_origin():
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                if length > 0:
                    self.rfile.read(length)
            except Exception:
                pass
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "CROSS_ORIGIN_REFUSED"})
            return

        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except OverflowError as exc:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
            return
        except (ValueError, UnicodeDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/v1/auth/session":
            try:
                if "firebase_claims" in body:
                    session, revoked = self.server.app.login_firebase_claims(body["firebase_claims"])
                else:
                    session, revoked = self.server.app.login_local(
                        str(body.get("user_id", "")),
                        str(body.get("passcode", "")),
                    )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "token": session.token,
                        "user_id": session.user_id,
                        "institution": session.institution,
                        "roles": sorted(session.roles),
                        "auth_provider": session.auth_provider,
                        "revoked_previous_session": revoked,
                        "final_export_allowed": False,
                    },
                )
            except PermissionError as exc:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        session = self._require_session()
        if session is None:
            return

        try:
            if path == "/api/v1/benchmark/score":
                metrics = self.server.app.score_benchmark(
                    session,
                    body.get("reference"),
                    body.get("predictions"),
                    str(body.get("version", "")),
                )
                self._send_json(HTTPStatus.OK, metrics)
                return

            if path == "/api/v1/quality-gate/assess":
                report = self.server.app.assess_quality_gate(
                    session,
                    scores=body.get("scores"),
                    critical_errors=body.get("critical_errors"),
                    unseen_evaluated=body.get("unseen_evaluated"),
                    reference_reviewed=body.get("reference_reviewed"),
                )
                self._send_json(HTTPStatus.OK, report)
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 5 and parts[:3] == ["api", "v1", "encounters"]:
                encounter_id, sub = parts[3], parts[4]
                if sub == "pages":
                    b64 = body.get("image_base64")
                    if not isinstance(b64, str) or not b64:
                        raise ValueError("image_base64 is required")
                    raw = base64.b64decode(b64, validate=True)
                    if len(raw) > MAX_IMAGE_BYTES:
                        raise OverflowError("Image exceeds MAX_IMAGE_BYTES")
                    result = self.server.app.submit_page(
                        session,
                        encounter_id,
                        raw,
                        manual_candidates=body.get("manual_candidates"),
                    )
                    self._send_json(HTTPStatus.OK, result)
                    return

                if sub == "verify":
                    result = self.server.app.verify_candidate(
                        session,
                        encounter_id,
                        source_sha256=body.get("source_sha256"),
                        candidate_index=body.get("candidate_index"),
                        fact_id=body.get("fact_id"),
                        confirmed_encounter=body.get("confirmed_encounter"),
                        page=body.get("page"),
                        field=body.get("field"),
                        value=body.get("value"),
                        clinical_date=body.get("clinical_date"),
                        region=body.get("region"),
                    )
                    self._send_json(HTTPStatus.OK, result)
                    return

                if sub == "export":
                    blocked = self.server.app.block_export(session, encounter_id)
                    self._send_json(HTTPStatus.FORBIDDEN, blocked)
                    return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND"})
        except OverflowError as exc:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
        except PermissionError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc).strip("'")})
        except (ValueError, TypeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._check_origin():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "CROSS_ORIGIN_REFUSED"})
            return
        path = urlparse(self.path).path
        if path == "/api/v1/auth/session":
            token = self._extract_bearer()
            revoked = self.server.app.logout(token)
            if not revoked:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "SESSION_INACTIVE"})
                return
            self._send_json(HTTPStatus.OK, {"status": "SESSION_REVOKED"})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "NOT_FOUND"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Lumina Clinical local-only workbench server (BUILD stage).")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback bind host (127.0.0.1 or localhost only)")
    parser.add_argument("--port", type=int, default=8765, help="Local TCP port")
    args = parser.parse_args()

    app = create_synthetic_demo_app()
    server = LuminaHTTPServer((args.host, args.port), app)
    print(f"Lumina Clinical local workbench (BUILD ONLY) listening on http://{args.host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
