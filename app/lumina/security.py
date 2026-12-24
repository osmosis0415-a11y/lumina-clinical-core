"""Encryption, passwords, logins and the tamper-evident audit log."""
import datetime as dt
import hashlib
import hmac
import json
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import select

from .db import Audit, Institution, Login, User, now

_hasher = PasswordHasher()
_DUMMY = _hasher.hash(secrets.token_hex(16))
MAX_FAILED, LOCK_MINUTES = 5, 15


class Vault:
    """Encrypts with the first key and decrypts with any, so keys can be rotated."""

    def __init__(self, keys):
        self._f = MultiFernet([Fernet(k) for k in keys])

    def seal(self, value) -> bytes:
        return self._f.encrypt(json.dumps(value, ensure_ascii=False).encode())

    def open(self, blob, default=None):
        return default if blob is None else json.loads(self._f.decrypt(blob))

    def seal_bytes(self, data: bytes) -> bytes:
        return self._f.encrypt(data)

    def open_bytes(self, blob: bytes) -> bytes:
        return self._f.decrypt(blob)

    def rotate(self, blob):
        return None if blob is None else self._f.rotate(blob)


def hash_password(pw):
    return _hasher.hash(pw)


def password_ok(stored, pw):
    try:
        return _hasher.verify(stored, pw)
    except (VerificationError, InvalidHashError):
        return False


def password_problem(pw, username=""):
    if len(pw) < 12:
        return "Use at least 12 characters."
    if len(pw) > 200:
        return "Use at most 200 characters."
    if username and username.lower() in pw.lower():
        return "Leave your username out of the password."
    if len(set(pw)) < 5:
        return "Use a less repetitive password."
    return ""


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def try_password(db, user, pw):
    """Checks a password and counts failures. Returns True only for an active, unlocked user."""
    if user is None:
        password_ok(_DUMMY, pw)                       # same work, so a missing user looks the same
        return False
    if user.locked_until and user.locked_until > now():
        return False
    if password_ok(user.pw, pw) and user.active:
        user.failed, user.locked_until = 0, None
        return True
    user.failed += 1
    if user.failed >= MAX_FAILED:
        user.failed, user.locked_until = 0, now() + dt.timedelta(minutes=LOCK_MINUTES)
    return False


def start_login(db, user, hours):
    token = secrets.token_urlsafe(32)
    db.add(Login(token_hash=_digest(token), user_id=user.id, expires=now() + dt.timedelta(hours=hours)))
    return token


def find_login(db, token, idle_minutes):
    if not token:
        return None, None
    login = db.get(Login, _digest(token))
    if login is None:
        return None, None
    user = db.get(User, login.user_id)
    if login.expires < now() or login.seen < now() - dt.timedelta(minutes=idle_minutes) or not user.active:
        db.delete(login)
        return None, None
    if login.seen < now() - dt.timedelta(minutes=1):
        login.seen = now()
    return login, user


def _mac(key, row, prev):
    body = json.dumps([row.inst, row.user_id, row.at, row.action, row.target, prev])
    return hmac.new(key.encode(), body.encode(), hashlib.sha256).hexdigest()


def audit(db, key, inst, user_id, action, target=""):
    db.flush()
    db.scalar(select(Institution.id).where(Institution.id == inst).with_for_update())   # one at a time
    last = db.scalar(select(Audit.mac).where(Audit.inst == inst).order_by(Audit.id.desc()).limit(1)) or ""
    row = Audit(inst=inst, user_id=user_id, at=now().isoformat(), action=action, target=target, prev=last)
    row.mac = _mac(key, row, last)
    db.add(row)
    db.flush()


def audit_intact(db, key, inst):
    """Finds edits, reordering and deletions inside the log. It cannot see rows cut from the end."""
    prev = ""
    for row in db.scalars(select(Audit).where(Audit.inst == inst).order_by(Audit.id)):
        if row.prev != prev or not hmac.compare_digest(row.mac, _mac(key, row, prev)):
            return False
        prev = row.mac
    return True
