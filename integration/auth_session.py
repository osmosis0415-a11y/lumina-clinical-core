"""Single-session authentication, RBAC, Firebase Spark claim adapter, and audit log.

Security properties:
- One active session per user: a new login immediately revokes the prior session token.
- Constant-time token comparison via hmac.compare_digest.
- Deny-by-default authorization: requires active session, permitted role, matching
  institution, and explicit encounter assignment.
- Firebase Spark compatibility: validates minimal identity claims for a single Firebase
  project ID; Firebase is strictly identity infrastructure, NEVER clinical storage.
- Tamper-evident hash-chained audit log that stores ONLY identifiers and hashes,
  rejecting any clinical values or free-text PHI keys.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Callable

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "resident": frozenset({"view", "capture_page", "verify_fact", "draft", "benchmark"}),
    "treating_clinician": frozenset({"view", "capture_page", "verify_fact", "draft", "approve", "benchmark", "view_audit"}),
    "auditor": frozenset({"view_audit", "benchmark"}),
}

AUDIT_GENESIS = "0" * 64
ALLOWED_AUDIT_DETAIL_KEYS = frozenset(
    {
        "document_hash",
        "evidence_hash",
        "source_sha256",
        "fact_id",
        "reason",
        "role",
        "result",
        "session_revoked",
        "status",
    }
)


@dataclass(frozen=True)
class AuthSession:
    user_id: str
    institution: str
    roles: frozenset[str]
    token: str
    issued_at: float
    expires_at: float
    auth_provider: str = "local_pilot"


@dataclass
class EncounterAssignment:
    encounter_id: str
    institution: str
    assigned_users: set[str] = field(default_factory=set)


class SingleSessionStore:
    """Enforces exactly one active session per user with automatic TTL expiry."""

    def __init__(self, ttl_seconds: int = 8 * 3600, clock: Callable[[], float] | None = None):
        if not isinstance(ttl_seconds, int) or ttl_seconds < 60 or ttl_seconds > 24 * 3600:
            raise ValueError("ttl_seconds must be between 60 and 86400")
        self._ttl = ttl_seconds
        self._clock = clock or time.time
        self._by_user: dict[str, AuthSession] = {}
        self._token_to_user: dict[str, str] = {}

    def start_session(
        self,
        *,
        user_id: str,
        institution: str,
        roles: set[str] | frozenset[str] | list[str] | tuple[str, ...],
        auth_provider: str = "local_pilot",
    ) -> tuple[AuthSession, bool]:
        """Start a new session, revoking any existing active session for user_id.

        Returns (session, revoked_previous).
        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id required")
        if not isinstance(institution, str) or not institution.strip():
            raise ValueError("institution required")
        role_set = frozenset(roles)
        if not role_set or not role_set <= set(ROLE_PERMISSIONS):
            raise ValueError("Invalid or unknown role")

        revoked_previous = False
        previous = self._by_user.get(user_id)
        if previous is not None:
            self._token_to_user.pop(previous.token, None)
            revoked_previous = True

        now = self._clock()
        token = secrets.token_urlsafe(32)
        session = AuthSession(
            user_id=user_id.strip(),
            institution=institution.strip(),
            roles=role_set,
            token=token,
            issued_at=now,
            expires_at=now + self._ttl,
            auth_provider=auth_provider,
        )
        self._by_user[session.user_id] = session
        self._token_to_user[token] = session.user_id
        return session, revoked_previous

    def authenticate(self, token: str) -> AuthSession | None:
        """Return active AuthSession for token, or None if revoked/expired/unknown."""
        if not isinstance(token, str) or not token:
            return None
        user_id = self._token_to_user.get(token)
        if user_id is None:
            return None
        session = self._by_user.get(user_id)
        if session is None or not hmac.compare_digest(session.token, token):
            return None
        if self._clock() >= session.expires_at:
            self.revoke_token(token)
            return None
        return session

    def revoke_token(self, token: str) -> bool:
        user_id = self._token_to_user.pop(token, None)
        if user_id is None:
            return False
        current = self._by_user.get(user_id)
        if current is not None and hmac.compare_digest(current.token, token):
            del self._by_user[user_id]
        return True

    def active_session_count(self) -> int:
        now = self._clock()
        expired = [s.token for s in self._by_user.values() if now >= s.expires_at]
        for tok in expired:
            self.revoke_token(tok)
        return len(self._by_user)


def validate_firebase_spark_claims(
    claims: dict[str, Any],
    *,
    expected_project_id: str,
    now: float | None = None,
) -> dict[str, Any]:
    """Validate verified Firebase ID token claims for single-project Spark pilot.

    Note: Cryptographic JWT signature verification against Google/Firebase JWKS
    occurs at the identity boundary (or Firebase Admin SDK when online). This
    function strictly validates the claim envelope offline and rejects clinical data
    keys inside identity claims.
    """
    if not isinstance(expected_project_id, str) or not expected_project_id.strip():
        raise ValueError("expected_project_id required")
    if not isinstance(claims, dict):
        raise ValueError("claims must be a dict")

    forbidden_clinical_keys = {"patient", "uhid", "diagnosis", "clinical_notes", "facts", "discharge_summary"}
    if set(claims.keys()) & forbidden_clinical_keys:
        raise ValueError("Firebase Auth claims must never carry clinical or patient data")

    if claims.get("aud") != expected_project_id:
        raise ValueError("Firebase project audience mismatch")
    expected_iss = f"https://securetoken.google.com/{expected_project_id}"
    if claims.get("iss") != expected_iss:
        raise ValueError("Firebase issuer mismatch")
    if claims.get("email_verified") is not True:
        raise ValueError("Verified institutional email required")

    current = time.time() if now is None else now
    exp = claims.get("exp")
    iat = claims.get("iat")
    if not isinstance(exp, (int, float)) or not isinstance(iat, (int, float)):
        raise ValueError("Token timestamps missing")
    if exp <= current or iat > current + 60:
        raise ValueError("Firebase token expired or invalid iat")

    sub = claims.get("sub")
    institution = claims.get("institution")
    roles = claims.get("roles")
    if not isinstance(sub, str) or not sub.strip():
        raise ValueError("Missing Firebase subject (sub)")
    if not isinstance(institution, str) or not institution.strip():
        raise ValueError("Missing authorized institution claim")
    if not isinstance(roles, list) or not roles or not set(roles) <= set(ROLE_PERMISSIONS):
        raise ValueError("Invalid or missing authorized roles claim")

    return {
        "user_id": sub.strip(),
        "institution": institution.strip(),
        "roles": frozenset(roles),
        "auth_provider": f"firebase_spark:{expected_project_id}",
    }


def authorize_action(
    session: AuthSession | None,
    action: str,
    store: SingleSessionStore,
    encounter: EncounterAssignment | None = None,
) -> tuple[bool, str]:
    """Deny-by-default authorization check for session, role, institution, and assignment."""
    if session is None or store.authenticate(session.token) is None:
        return False, "SESSION_INACTIVE"
    if not any(action in ROLE_PERMISSIONS.get(role, ()) for role in session.roles):
        return False, "ROLE_NOT_PERMITTED"
    if encounter is not None:
        if encounter.institution != session.institution:
            return False, "WRONG_INSTITUTION"
        if "auditor" not in session.roles and session.user_id not in encounter.assigned_users:
            return False, "NOT_ASSIGNED"
    return True, "OK"


def _audit_digest(entry: dict[str, Any]) -> str:
    canonical = {
        key: entry[key]
        for key in ("seq", "timestamp", "actor", "action", "encounter", "detail", "prev_hash")
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()


class HashChainedAuditLog:
    """Append-only, hash-chained audit trail storing ONLY opaque IDs and hashes."""

    def __init__(self, entries: list[dict[str, Any]] | None = None):
        self._entries: list[dict[str, Any]] = [dict(e) for e in (entries or [])]
        if not self.verify_chain():
            raise ValueError("Audit log hash chain verification failed")

    def append(self, actor: str, action: str, encounter: str, **detail: Any) -> dict[str, Any]:
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor required")
        if not isinstance(action, str) or not action.strip():
            raise ValueError("action required")
        if not isinstance(encounter, str) or not encounter.strip():
            raise ValueError("encounter identifier required")
        if not set(detail.keys()) <= ALLOWED_AUDIT_DETAIL_KEYS:
            raise ValueError("Audit detail may only include approved identifier/hash keys")
        if not all(isinstance(v, (str, int, bool)) for v in detail.values()):
            raise ValueError("Audit detail values must be simple primitives")

        prev_hash = self._entries[-1]["hash"] if self._entries else AUDIT_GENESIS
        entry = {
            "seq": len(self._entries),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": actor.strip(),
            "action": action.strip(),
            "encounter": encounter.strip(),
            "detail": dict(detail),
            "prev_hash": prev_hash,
        }
        entry["hash"] = _audit_digest(entry)
        self._entries.append(entry)
        return dict(entry)

    def entries(self) -> list[dict[str, Any]]:
        return [dict(e) for e in self._entries]

    def verify_chain(self) -> bool:
        prev_hash = AUDIT_GENESIS
        for idx, entry in enumerate(self._entries):
            if entry.get("seq") != idx:
                return False
            if entry.get("prev_hash") != prev_hash:
                return False
            if _audit_digest(entry) != entry.get("hash"):
                return False
            prev_hash = entry["hash"]
        return True
