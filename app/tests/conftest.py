import io
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lumina.api import create_app            # noqa: E402
from lumina.config import Settings           # noqa: E402
from lumina.db import Institution, User, make_engine, make_sessions   # noqa: E402
from lumina.security import hash_password    # noqa: E402
from lumina.worker import Worker             # noqa: E402
from stub import Fake                        # noqa: E402

PG = os.environ.get("TEST_POSTGRES_URL")     # e.g. postgresql+psycopg://user@host/postgres
PW = "correct horse 42"


def photo(seed="page", size=(900, 1200)):
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).text((40, 40), seed, fill="black")
    out = io.BytesIO()
    im.save(out, "JPEG")
    return out.getvalue()


@pytest.fixture(params=["sqlite"] + (["postgres"] if PG else []))
def url(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{tmp_path}/t.db"
        return
    name = "t" + uuid.uuid4().hex
    admin = create_engine(PG, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"create database {name}"))
    yield PG.rsplit("/", 1)[0] + "/" + name
    with admin.connect() as c:
        c.execute(text(f"drop database {name} with (force)"))


class World:
    def __init__(self, url):
        env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(ROOT)}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
        self.settings = Settings(database_url=url, data_keys=(Fernet.generate_key().decode(),), audit_key="a" * 40, anthropic_key="k" * 30,
                                 cookie_secure=False)
        self.engine = make_engine(url)
        self.sessions = make_sessions(self.engine)
        self.app = create_app(self.settings, Fake(), self.sessions)
        self.worker = Worker(self.settings, self.sessions, Fake())
        hashed = hash_password(PW)
        with self.sessions.begin() as db:
            for h in ("a", "b"):
                db.add(Institution(id=h, name=f"Hospital {h.upper()}"))
                db.flush()
                for role in ("resident", "resident2", "consultant", "admin"):
                    db.add(User(id=f"{h}-{role}", inst=h, username=f"{h}-{role}", name=f"{role} {h}",
                                role=role.rstrip("2"), pw=hashed, must_change=False))

    def client(self, who=None):
        c = TestClient(self.app, headers={"x-lumina": "1"})
        if who:
            assert c.post("/api/login", json={"username": who, "password": PW}).status_code == 200
        return c

    def drain(self):
        while self.worker.step():
            pass

    def read_case(self, c, pages=1):
        case = c.post("/api/cases", json={"name": "Fictional Person", "ipno": "X1"}).json()["id"]
        for i in range(pages):
            assert c.post(f"/api/cases/{case}/pages", files={"photo": ("p.jpg", photo(f"p{i}"))}).status_code == 200
        assert c.post(f"/api/cases/{case}/read").status_code == 200
        self.drain()
        return case

    def check_all(self, c, case):
        d = c.get(f"/api/cases/{case}").json()
        for f in d["facts"]:
            if f["state"] == "todo":
                r = c.patch(f"/api/facts/{f['id']}", json={"ver": f["ver"], "state": "ok", "value": f["alt"] or f["value"]})
                assert r.status_code == 200, r.text
                d = r.json()
        return d


@pytest.fixture
def world(url):
    w = World(url)
    yield w
    w.engine.dispose()
