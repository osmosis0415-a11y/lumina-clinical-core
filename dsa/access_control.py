"""Server-side authorization for the clinical backend. Deny by default.

Identity verification (e.g. checking a Firebase ID token) happens before this
module; callers pass the already-verified resident id and institution claims.
The session registry is in-memory for the prototype and must be persisted
server-side before any pilot.
"""
from dataclasses import dataclass, field
import secrets

ROLE_PERMISSIONS = {
    "resident": frozenset({"view", "verify_fact", "draft", "ai_request"}),
    "treating_clinician": frozenset({"view", "verify_fact", "draft", "approve", "ai_request"}),
    "auditor": frozenset({"view_audit"}),
    "usage_operator": frozenset({"reconcile_usage"}),  # no clinical access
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
        # Roles and institution are bound to the session server-side; the Principal
        # object a caller holds is only a handle and cannot grant itself more.
        self._active[user_id] = (session_id, institution, roles)
        return Principal(user_id, institution, roles, session_id)

    def end(self, principal):
        if self.is_active(principal):
            del self._active[principal.user_id]

    def is_active(self, principal):
        current = self._active.get(getattr(principal, "user_id", None))
        return (current is not None and isinstance(principal.session_id, str)
                and secrets.compare_digest(current[0], principal.session_id))

    def bound(self, principal):
        """Server-side (institution, roles) for an active session, else None."""
        if not self.is_active(principal):
            return None
        _, institution, roles = self._active[principal.user_id]
        return institution, roles


def authorize(principal, action, record, registry):
    """Return (allowed, reason). Every condition must pass."""
    if not isinstance(principal, Principal) or not registry.is_active(principal):
        return False, "SESSION_INACTIVE"
    institution, roles = registry.bound(principal)
    if principal.institution != institution or frozenset(principal.roles) != roles:
        return False, "SESSION_MISMATCH"
    if not any(action in ROLE_PERMISSIONS.get(r, ()) for r in roles):
        return False, "ROLE_NOT_PERMITTED"
    if record is None or record.institution != institution:
        return False, "WRONG_INSTITUTION"
    if principal.user_id not in record.assigned_users:
        return False, "NOT_ASSIGNED"
    return True, "OK"


def require(principal, action, record, registry):
    allowed, reason = authorize(principal, action, record, registry)
    if not allowed:
        raise PermissionError(reason)
