"""Server-side authorization for the clinical backend. Deny by default.

Identity verification (e.g. checking a Firebase ID token) happens before this
module; callers pass the already-verified resident id and institution claims.
The session registry is in-memory for the prototype and must be persisted
server-side before any pilot.
"""
from dataclasses import dataclass, field
import secrets

ROLE_PERMISSIONS = {
    "resident": frozenset({"view", "verify_fact", "draft"}),
    "treating_clinician": frozenset({"view", "verify_fact", "draft", "approve"}),
    "auditor": frozenset({"view_audit"}),
}


@dataclass(frozen=True)
class Principal:
    user_id: str
    institution: str
    roles: frozenset
    session_id: str


@dataclass
class EncounterRecord:
    encounter: str
    institution: str
    assigned_users: set = field(default_factory=set)


class SessionRegistry:
    """One active session per user: a new login revokes the previous session."""

    def __init__(self):
        self._active = {}

    def start(self, user_id, institution, roles):
        if not isinstance(user_id, str) or not user_id.strip() or not isinstance(institution, str) or not institution:
            raise ValueError("Verified user and institution required")
        roles = frozenset(roles)
        if not roles or not roles <= set(ROLE_PERMISSIONS):
            raise ValueError("Unknown role")
        session_id = secrets.token_urlsafe(32)
        self._active[user_id] = session_id
        return Principal(user_id, institution, roles, session_id)

    def end(self, principal):
        if self._active.get(principal.user_id) == principal.session_id:
            del self._active[principal.user_id]

    def is_active(self, principal):
        current = self._active.get(principal.user_id)
        return current is not None and secrets.compare_digest(current, principal.session_id)


def authorize(principal, action, record, registry):
    """Return (allowed, reason). Every condition must pass."""
    if not isinstance(principal, Principal) or not registry.is_active(principal):
        return False, "SESSION_INACTIVE"
    if not any(action in ROLE_PERMISSIONS.get(r, ()) for r in principal.roles):
        return False, "ROLE_NOT_PERMITTED"
    if record is None or record.institution != principal.institution:
        return False, "WRONG_INSTITUTION"
    if principal.user_id not in record.assigned_users:
        return False, "NOT_ASSIGNED"
    return True, "OK"


def require(principal, action, record, registry):
    allowed, reason = authorize(principal, action, record, registry)
    if not allowed:
        raise PermissionError(reason)
