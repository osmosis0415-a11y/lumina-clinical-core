"""Loopback-only Python API client for Lumina Clinical local server.

Security properties:
- Refuses any non-loopback base_url (no cloud/external transmission).
- Disables HTTP proxies and HTTP redirects so clinical bytes cannot be forwarded.
- Uses stdlib urllib only; zero external dependencies.
"""
from __future__ import annotations

import base64
import json
from typing import Any
import urllib.error
import urllib.request

from integration.security_headers import ensure_loopback_url

MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class ApiError(RuntimeError):
    def __init__(self, status: int, payload: dict[str, Any]):
        self.status = status
        self.payload = payload
        super().__init__(f"HTTP {status}: {payload.get('error', payload)}")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class LuminaApiClient:
    """Typed client for Lumina Clinical's local loopback REST API."""

    def __init__(self, base_url: str, *, timeout: float = 30.0):
        self.base_url = ensure_loopback_url(base_url)
        self.timeout = timeout
        self.token: str | None = None
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        origin: str | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if origin is not None:
            headers["Origin"] = origin

        data: bytes | None = None
        if body is not None:
            data = json.dumps(body, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES)
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, resp_headers, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as err:
            raw = err.read(MAX_RESPONSE_BYTES)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = {"error": raw.decode("utf-8", errors="replace")}
            raise ApiError(err.code, payload) from err

    def health(self) -> dict[str, Any]:
        _, _, payload = self._request("GET", "/api/v1/health")
        return payload

    def login(self, user_id: str, passcode: str) -> dict[str, Any]:
        _, _, payload = self._request(
            "POST",
            "/api/v1/auth/session",
            {"user_id": user_id, "passcode": passcode},
        )
        self.token = payload["token"]
        return payload

    def login_firebase_claims(self, claims: dict[str, Any]) -> dict[str, Any]:
        _, _, payload = self._request(
            "POST",
            "/api/v1/auth/session",
            {"firebase_claims": claims},
        )
        self.token = payload["token"]
        return payload

    def logout(self) -> dict[str, Any]:
        _, _, payload = self._request("DELETE", "/api/v1/auth/session")
        self.token = None
        return payload

    def list_encounters(self) -> dict[str, Any]:
        _, _, payload = self._request("GET", "/api/v1/encounters")
        return payload

    def submit_page(
        self,
        encounter_id: str,
        image_bytes: bytes,
        *,
        manual_candidates: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "image_base64": base64.b64encode(image_bytes).decode("ascii"),
        }
        if manual_candidates is not None:
            body["manual_candidates"] = manual_candidates
        _, _, payload = self._request("POST", f"/api/v1/encounters/{encounter_id}/pages", body)
        return payload

    def get_pages(self, encounter_id: str) -> dict[str, Any]:
        _, _, payload = self._request("GET", f"/api/v1/encounters/{encounter_id}/pages")
        return payload

    def verify_candidate(
        self,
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
        _, _, payload = self._request(
            "POST",
            f"/api/v1/encounters/{encounter_id}/verify",
            {
                "source_sha256": source_sha256,
                "candidate_index": candidate_index,
                "fact_id": fact_id,
                "confirmed_encounter": confirmed_encounter,
                "page": page,
                "field": field,
                "value": value,
                "clinical_date": clinical_date,
                "region": region,
            },
        )
        return payload

    def get_draft(self, encounter_id: str) -> dict[str, Any]:
        _, _, payload = self._request("GET", f"/api/v1/encounters/{encounter_id}/draft")
        return payload

    def attempt_export(self, encounter_id: str) -> dict[str, Any]:
        _, _, payload = self._request("POST", f"/api/v1/encounters/{encounter_id}/export", {})
        return payload

    def score_benchmark(
        self,
        reference: dict[str, Any],
        predictions: dict[str, Any],
        version: str,
    ) -> dict[str, Any]:
        _, _, payload = self._request(
            "POST",
            "/api/v1/benchmark/score",
            {"reference": reference, "predictions": predictions, "version": version},
        )
        return payload

    def assess_quality_gate(
        self,
        *,
        scores: dict[str, float],
        critical_errors: int,
        unseen_evaluated: bool,
        reference_reviewed: bool,
    ) -> dict[str, Any]:
        _, _, payload = self._request(
            "POST",
            "/api/v1/quality-gate/assess",
            {
                "scores": scores,
                "critical_errors": critical_errors,
                "unseen_evaluated": unseen_evaluated,
                "reference_reviewed": reference_reviewed,
            },
        )
        return payload

    def get_audit(self) -> dict[str, Any]:
        _, _, payload = self._request("GET", "/api/v1/audit")
        return payload
