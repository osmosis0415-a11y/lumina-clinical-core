"""Tables. Clinical text, patient identity and photos are stored only in encrypted *_enc columns."""
import datetime as dt
import uuid

from sqlalchemy import (JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, LargeBinary,
                        String, create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def new_id():
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


ID = lambda: mapped_column(String(32), primary_key=True, default=new_id)
CASE = lambda: mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)


class Institution(Base):
    __tablename__ = "institutions"
    id: Mapped[str] = ID()
    name: Mapped[str] = mapped_column(String(200))
    daily_pages: Mapped[int] = mapped_column(Integer, default=100)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = ID()
    inst: Mapped[str] = mapped_column(ForeignKey("institutions.id"), index=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))          # admin | resident | consultant
    pw: Mapped[str] = mapped_column(String(300))
    must_change: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime)


class Login(Base):
    __tablename__ = "logins"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires: Mapped[dt.datetime] = mapped_column(DateTime)
    seen: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = ID()
    inst: Mapped[str] = mapped_column(ForeignKey("institutions.id"), index=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"))
    consultant: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(12), default="open")   # open | submitted | approved
    rev: Mapped[int] = mapped_column(Integer, default=1)
    identity_enc: Mapped[bytes] = mapped_column(LargeBinary)
    course_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    none: Mapped[list] = mapped_column(JSON, default=list)            # sections marked "not documented"
    same_patient: Mapped[bool] = mapped_column(Boolean, default=False)
    note_enc: Mapped[bytes | None] = mapped_column(LargeBinary)       # consultant's reason for returning
    final_enc: Mapped[bytes | None] = mapped_column(LargeBinary)      # exact summary that was approved
    final_hash: Mapped[str | None] = mapped_column(String(64))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    created: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class Member(Base):
    __tablename__ = "case_members"
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[str] = ID()
    case_id: Mapped[str] = CASE()
    n: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    w: Mapped[int] = mapped_column(Integer)
    h: Mapped[int] = mapped_column(Integer)
    image_enc: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[str] = mapped_column(String(10), default="new")    # new | queued | reading | done | failed
    error: Mapped[str] = mapped_column(String(300), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    claim: Mapped[str | None] = mapped_column(String(32))
    due: Mapped[dt.datetime | None] = mapped_column(DateTime)         # not before / lease ends
    asked_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    patient_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    __table_args__ = (Index("ix_pages_queue", "status", "due"),)


class Fact(Base):
    __tablename__ = "facts"
    id: Mapped[str] = ID()
    case_id: Mapped[str] = CASE()
    page_id: Mapped[str | None] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    section: Mapped[str] = mapped_column(String(20))
    data_enc: Mapped[bytes] = mapped_column(LargeBinary)              # label, value, original, date, alternative
    part: Mapped[int] = mapped_column(Integer, default=0)
    sure: Mapped[bool] = mapped_column(Boolean, default=True)
    second: Mapped[str] = mapped_column(String(8), default="none")    # same | differs | only | none | hand
    state: Mapped[str] = mapped_column(String(8), default="todo")     # todo | ok | no
    ver: Mapped[int] = mapped_column(Integer, default=1)
    by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[dt.datetime | None] = mapped_column(DateTime)


class FactEvent(Base):
    """Every change a person makes to a fact, with what it said before."""
    __tablename__ = "fact_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = CASE()
    fact_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    state: Mapped[str] = mapped_column(String(8))
    before_enc: Mapped[bytes] = mapped_column(LargeBinary)


class Quota(Base):
    __tablename__ = "quota"
    inst: Mapped[str] = mapped_column(ForeignKey("institutions.id"), primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    pages: Mapped[int] = mapped_column(Integer, default=0)


class Usage(Base):
    __tablename__ = "usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inst: Mapped[str] = mapped_column(ForeignKey("institutions.id"), index=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    kind: Mapped[str] = mapped_column(String(12))
    model: Mapped[str] = mapped_column(String(80))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)


class Audit(Base):
    """Chained log. Holds ids and actions, never clinical text."""
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inst: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str] = mapped_column(String(32))
    at: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(80), default="")
    prev: Mapped[str] = mapped_column(String(64))
    mac: Mapped[str] = mapped_column(String(64))


def make_engine(url):
    if not url.startswith("sqlite"):
        # no server-side prepared statements, so pooled addresses (as Neon gives out) work
        return create_engine(url, pool_pre_ping=True, pool_size=5, pool_recycle=240, connect_args={"prepare_threshold": None})
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 20})

    @event.listens_for(engine, "connect")
    def _connect(conn, _):
        conn.isolation_level = None
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(engine, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")      # one writer at a time, so read-then-write is safe
    return engine


def make_sessions(engine):
    return sessionmaker(engine, expire_on_commit=False)
