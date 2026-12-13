"""Append-only, hash-chained audit trail.

Stores identifiers and hashes only, never clinical values, so the log itself
holds no patient content. Persisting it to protected storage is the caller's job.
"""
from datetime import datetime, timezone
import hashlib
import hmac
import json

GENESIS = "0" * 64
ALLOWED_DETAIL_KEYS = frozenset({"document_hash", "evidence_hash", "fact_id", "reason", "engine_version", "result",
                                 "version", "supersedes", "department"})


def _digest(entry, key=None):
    body = {k: entry[k] for k in ("seq", "timestamp", "actor", "action", "encounter", "detail", "prev_hash")}
    raw = json.dumps(body, sort_keys=True).encode()
    if key:
        # Keyed chain: someone with file access but without the server key cannot re-forge it.
        return hmac.new(key, raw, hashlib.sha256).hexdigest()
    return hashlib.sha256(raw).hexdigest()


class AuditLog:
    def __init__(self, entries=None, key=None):
        """key: optional bytes from server configuration (never from source code)."""
        if key is not None and (not isinstance(key, bytes) or len(key) < 32):
            raise ValueError("Audit key must be at least 32 bytes")
        self._key = key
        self._entries = []
        for e in entries or []:
            self._entries.append(dict(e))
        if not self.verify():
            raise ValueError("Audit chain invalid")

    def append(self, actor, action, encounter, **detail):
        if not all(isinstance(x, str) and x and len(x) <= 200 for x in (actor, action, encounter)):
            raise ValueError("Audit actor, action and encounter must be short identifiers")
        if not set(detail) <= ALLOWED_DETAIL_KEYS:
            raise ValueError("Audit detail may only hold identifiers and hashes")
        if not all(isinstance(v, (str, int, bool)) for v in detail.values()):
            raise ValueError("Audit detail values must be simple")
        prev = self._entries[-1]["hash"] if self._entries else GENESIS
        entry = {"seq": len(self._entries), "timestamp": datetime.now(timezone.utc).isoformat(),
                 "actor": actor, "action": action, "encounter": encounter, "detail": detail, "prev_hash": prev}
        entry["hash"] = _digest(entry, self._key)
        self._entries.append(entry)
        return dict(entry)

    def entries(self):
        return [dict(e) for e in self._entries]

    def verify(self):
        prev = GENESIS
        for i, e in enumerate(self._entries):
            if e.get("seq") != i or e.get("prev_hash") != prev or not hmac.compare_digest(_digest(e, self._key), str(e.get("hash"))):
                return False
            prev = e["hash"]
        return True
