"""Set-up and maintenance commands: python -m lumina.cli <command>"""
import argparse
import getpass
import secrets
import sys

from sqlalchemy import select

from . import config
from .db import Case, Fact, FactEvent, Institution, Page, User, make_engine, make_sessions
from .security import Vault, audit, audit_intact, hash_password, password_problem


def main(argv=None):
    p = argparse.ArgumentParser(prog="lumina")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keys", help="print new encryption and audit keys")
    c = sub.add_parser("create-hospital", help="add a hospital and its first administrator")
    c.add_argument("--hospital", required=True)
    c.add_argument("--username", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--daily-pages", type=int, default=100)
    c.add_argument("--password-stdin", action="store_true")
    sub.add_parser("rotate-keys", help="re-encrypt everything with the first key in LUMINA_DATA_KEYS")
    sub.add_parser("check-audit", help="check that the audit log has not been edited")
    a = p.parse_args(argv)
    if a.cmd == "keys":
        from cryptography.fernet import Fernet
        print("LUMINA_DATA_KEYS=" + Fernet.generate_key().decode())
        print("LUMINA_AUDIT_KEY=" + secrets.token_hex(32))
        return 0
    s = config.from_env()
    sessions = make_sessions(make_engine(s.database_url))
    if a.cmd == "create-hospital":
        username = a.username.strip().lower()
        pw = sys.stdin.readline().rstrip("\n") if a.password_stdin else getpass.getpass("Password: ")
        if password_problem(pw, username):
            print(password_problem(pw, username), file=sys.stderr)
            return 1
        with sessions.begin() as db:
            inst = Institution(name=a.hospital, daily_pages=a.daily_pages)
            db.add(inst)
            db.flush()
            user = User(inst=inst.id, username=username, name=a.name, role="admin", pw=hash_password(pw),
                        must_change=False)
            db.add(user)
            audit(db, s.audit_key, inst.id, "system", "hospital.created", inst.id)
        print("Created.")
    elif a.cmd == "rotate-keys":
        vault, n = Vault(s.data_keys), 0
        columns = {Case: ("identity_enc", "course_enc", "note_enc", "final_enc"), Page: ("image_enc", "patient_enc"),
                   Fact: ("data_enc",), FactEvent: ("before_enc",)}
        for table, names in columns.items():
            with sessions() as db:
                ids = db.scalars(select(table.id)).all()
            for i in ids:
                with sessions.begin() as db:
                    row = db.get(table, i, with_for_update=True)
                    if row is not None:
                        for name in names:
                            setattr(row, name, vault.rotate(getattr(row, name)))
                        n += 1
        print(f"Re-encrypted {n} records.")
    else:
        bad = 0
        with sessions() as db:
            for inst in db.scalars(select(Institution)):
                good = audit_intact(db, s.audit_key, inst.id)
                bad += not good
                print(f"{inst.name}: {'intact' if good else 'CHANGED'}")
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
