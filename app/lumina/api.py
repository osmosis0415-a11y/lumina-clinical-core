"""The web server: sign-in, cases, review, approval and administration."""
import datetime as dt
import hashlib
import hmac
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from . import ai, clinical, config, images, word
from .db import (Case, Fact, FactEvent, Institution, Login, Member, Page, Quota, Usage, User, make_engine,
                 make_sessions, new_id, now)
from .worker import Worker
from .security import (Vault, audit, audit_intact, find_login, hash_password, password_problem, start_login,
                       try_password)

WEB = Path(__file__).resolve().parent.parent / "web"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' blob:; connect-src 'self'; "
       "manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
           "X-Frame-Options": "DENY", "Permissions-Policy": "geolocation=(), microphone=()",
           "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin"}
COOKIE = "lumina"


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SignIn(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


class Setup(BaseModel):
    code: str = Field(max_length=200)
    hospital: str = Field(min_length=2, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9._@-]+$")
    password: str = Field(max_length=200)


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class Identity(Body):
    name: str = Field("", max_length=200)
    ipno: str = Field("", max_length=80)
    uhid: str = Field("", max_length=80)
    ward: str = Field("", max_length=80)
    dod: str = Field("", max_length=40)
    guardian: str = Field("", max_length=200)
    dept: str = Field("", max_length=120)
    chief: str = Field("", max_length=200)
    consultant: str = Field("", max_length=400)
    pgs: str = Field("", max_length=400)
    emergency: str = Field("", max_length=80)
    explained_by: str = Field("", max_length=200)
    explained_to: str = Field("", max_length=200)
    mobile: str = Field("", max_length=80)
    dob: str = Field("", max_length=80)
    abha: str = Field("", max_length=80)
    abha_addr: str = Field("", max_length=80)
    doatime: str = Field("", max_length=80)
    dodtime: str = Field("", max_length=80)
    mlc: str = Field("", max_length=80)
    payer: str = Field("", max_length=200)
    policy: str = Field("", max_length=80)
    icd: str = Field("", max_length=80)
    regno: str = Field("", max_length=80)
    hfr: str = Field("", max_length=80)
    abha_name: str = Field("", max_length=200)
    abha_sex: str = Field("", max_length=80)
    pmjay: str = Field("", max_length=80)
    pmcase: str = Field("", max_length=80)
    package: str = Field("", max_length=200)
    address: str = Field("", max_length=200)
    qual: str = Field("", max_length=80)
    hosp: str = Field("", max_length=200)


class CaseEdit(Body):
    identity: Identity | None = None
    course: str | None = Field(None, max_length=6000)
    none: list[str] | None = Field(None, max_length=20)
    same_patient: bool | None = None


class FactNew(Body):
    section: str
    label: str = Field("", max_length=80)
    value: str = Field(min_length=1, max_length=600)
    date: str = Field("", max_length=40)


class FactEdit(Body):
    ver: int
    state: str = Field(pattern="^(todo|ok|no)$")
    value: str | None = Field(None, max_length=600)
    label: str | None = Field(None, max_length=80)
    date: str | None = Field(None, max_length=40)


class FactRef(Body):
    id: str
    ver: int


class Together(Body):
    facts: list[FactRef] = Field(min_length=1, max_length=300)


class Submit(Body):
    rev: int
    consultant: str


class Approve(BaseModel):
    rev: int
    password: str = Field(max_length=200)


class Return(Body):
    note: str = Field("", max_length=1000)


class NewUser(Body):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9._@-]+$")
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(pattern="^(admin|resident|consultant)$")


class UserEdit(Body):
    active: bool | None = None
    reset: bool = False


class Limit(Body):
    daily_pages: int = Field(ge=0, le=100000)


def create_app(settings=None, provider=None, sessions=None):
    s = settings or config.from_env()
    sessions = sessions or make_sessions(make_engine(s.database_url))
    vault, provider = Vault(s.data_keys), provider or ai.make(s)

    @asynccontextmanager
    async def lifespan(_):
        stop, thread = threading.Event(), None
        if s.worker_inside and s.reader:
            thread = threading.Thread(target=Worker(s, sessions, provider).run, args=(stop,), daemon=True)
            thread.start()
        yield
        stop.set()
        if thread:
            thread.join(20)              # an unfinished page is picked up again after its lease ends

    app = FastAPI(title="Lumina Clinical", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        api = request.url.path.startswith("/api/")
        # Browsers cannot add this header from another site, so forged requests stop here
        if request.method not in ("GET", "HEAD") and request.headers.get("x-lumina") != "1":
            response = JSONResponse({"detail": "Request refused."}, 403)
        elif int(request.headers.get("content-length") or 0) > images.MAX_BYTES + 65536:
            response = JSONResponse({"detail": "This photo is over 12 MB."}, 413)
        else:
            response = await call_next(request)
        for k, v in HEADERS.items():
            response.headers[k] = v
        response.headers["Cache-Control"] = "no-store" if api else "no-cache"
        if s.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def fail(code, message):
        raise HTTPException(code, message)

    def database():
        with sessions.begin() as db:
            yield db

    def signed_in(request: Request):
        with sessions.begin() as db:
            _, user = find_login(db, request.cookies.get(COOKIE), s.idle_minutes)
        return user or fail(401, "Sign in to continue.")

    def ready(user=Depends(signed_in)):
        return fail(403, "Choose a new password first.") if user.must_change else user

    def clinician(user=Depends(ready)):
        return user if user.role in ("resident", "consultant") else fail(403, "Administrators cannot open cases.")

    def admin(user=Depends(ready)):
        return user if user.role == "admin" else fail(403, "Only administrators can do this.")

    def record(db, user, action, target=""):
        audit(db, s.audit_key, user.inst, user.id, action, target)

    def get_case(db, user, case_id, lock=False, edit=False):
        q = select(Case).join(Member, Member.case_id == Case.id).where(
            Case.id == case_id, Case.inst == user.inst, Member.user_id == user.id)
        case = db.scalar(q.with_for_update(of=Case) if lock or edit else q)
        if case is None:
            fail(404, "This case was not found.")          # same answer whether missing or not yours
        if edit and case.status != "open":
            fail(409, "This case is locked. Reopen it to make changes.")
        return case

    def need_reader():
        if not s.reader:
            fail(503, "The AI reader is not connected yet. You can still type the facts from the photos.")

    def touch(case):
        case.rev += 1
        case.updated = now()

    def fact_out(f):
        d = vault.open(f.data_enc)
        out = {"id": f.id, "page": f.page_id, "section": f.section, "part": f.part, "sure": f.sure,
               "second": f.second, "state": f.state, "ver": f.ver, **d}
        out["own_check"] = clinical.needs_own_check(out)
        return out

    def load(db, case):
        facts = [fact_out(f) for f in db.scalars(select(Fact).where(Fact.case_id == case.id).order_by(Fact.seq, Fact.id))]
        pages = [{"id": p.id, "n": p.n, "status": p.status, "error": p.error, "small": min(p.w, p.h) < 1200,
                  "patient": vault.open(p.patient_enc)}
                 for p in db.scalars(select(Page).where(Page.case_id == case.id).order_by(Page.n))]
        course = vault.open(case.course_enc, "")
        # without a reader, photos are only for the person typing and checking, so they need not be "read"
        judged = pages if s.reader else [p | {"status": "done"} for p in pages if p["status"] == "new"] + [
            p for p in pages if p["status"] != "new"]
        return facts, pages, course, clinical.blockers(facts, judged, course, case.none, case.same_patient)

    def summary_of(db, case, facts, course):
        return clinical.build(vault.open(case.identity_enc), facts, course, db.get(Institution, case.inst).name)

    def approval_of(db, case):
        when = (case.approved_at + dt.timedelta(hours=5, minutes=30)).strftime("%d/%m/%Y %H:%M IST")
        return {"name": db.get(User, case.approved_by).name, "at": when}

    def case_out(db, case, user):
        facts, pages, course, stop = load(db, case)
        final = vault.open(case.final_enc)
        people = db.scalars(select(User).where(User.inst == case.inst, User.role == "consultant", User.active))
        return {"id": case.id, "status": case.status, "rev": case.rev, "identity": vault.open(case.identity_enc),
                "course": course, "none": case.none, "same_patient": case.same_patient, "note": vault.open(case.note_enc, ""),
                "facts": facts, "blockers": stop, "missing": clinical.missing_sections(facts, case.none),
                "different_patients": clinical.patients_differ([p["patient"] for p in pages]) and not case.same_patient,
                "pages": [{k: v for k, v in p.items() if k != "patient"} for p in pages],
                "summary": final or summary_of(db, case, facts, course), "accuracy": clinical.accuracy(facts),
                "approval": approval_of(db, case) if case.status == "approved" else None,
                "consultants": [{"id": u.id, "name": u.name} for u in people], "consultant": case.consultant,
                "can_approve": case.status == "submitted" and case.consultant == user.id, "owner": case.owner == user.id}

    def spend(db, inst_id, n):
        """Reserves pages from today's limit. The row lock makes this safe with several requests at once."""
        inst = db.scalar(select(Institution).where(Institution.id == inst_id).with_for_update())
        day = (now() + dt.timedelta(hours=5, minutes=30)).date()
        q = db.get(Quota, (inst.id, day))
        if q is None:
            q = Quota(inst=inst.id, day=day, pages=0)
            db.add(q)
        if q.pages + n > inst.daily_pages:
            fail(429, f"Your hospital's limit for today is {inst.daily_pages} pages, and {q.pages} are used.")
        q.pages += n

    # ---- sign-in
    @app.get("/api/health")
    def health(db=Depends(database)):
        db.execute(text("select 1"))
        return {"ok": True}

    def me_out(db, user):
        return {"id": user.id, "name": user.name, "role": user.role, "must_change": user.must_change,
                "hospital": db.get(Institution, user.inst).name, "cleared": s.cleared, "reader": s.reader}

    def set_cookie(response, token):
        response.set_cookie(COOKIE, token, max_age=s.session_hours * 3600, httponly=True, secure=s.cookie_secure,
                            samesite="strict", path="/")

    @app.get("/api/setup")
    def setup_needed(db=Depends(database)):
        return {"needed": bool(s.setup_code) and db.scalar(select(func.count()).select_from(Institution)) == 0}

    setup_tries = {"left": 10}           # then a restart is needed, so the code cannot be guessed

    @app.post("/api/setup")
    def setup(body: Setup, response: Response):
        if not s.setup_code or setup_tries["left"] <= 0:
            fail(403, "Setup is closed.")
        if not hmac.compare_digest(body.code.strip().encode(), s.setup_code.encode()):
            setup_tries["left"] -= 1
            fail(403, "That setup code is wrong.")
        username = body.username.lower()
        problem = password_problem(body.password, username)
        if problem:
            fail(422, problem)
        try:
            with sessions.begin() as db:
                if db.scalar(select(func.count()).select_from(Institution)):
                    fail(409, "Setup is already done. Sign in instead.")
                # a fixed id: if two people finish at the same moment, the second one is refused
                db.add(Institution(id="first", name=body.hospital.strip()))
                db.flush()
                user = User(id=new_id(), inst="first", username=username, name=body.name.strip(), role="admin",
                            pw=hash_password(body.password), must_change=False)
                db.add(user)
                db.flush()
                record(db, user, "hospital.created", "first")
                set_cookie(response, start_login(db, user, s.session_hours))
                return me_out(db, user)
        except IntegrityError:
            fail(409, "Setup is already done. Sign in instead.")

    @app.post("/api/login")
    def login(body: SignIn, response: Response):
        with sessions.begin() as db:                        # commits the failure count before refusing
            user = db.scalar(select(User).where(User.username == body.username.strip().lower()).with_for_update())
            good = try_password(db, user, body.password)
            if user:
                record(db, user, "login" if good else "login.failed")
            if good:
                set_cookie(response, start_login(db, user, s.session_hours))
                return me_out(db, user)
        fail(401, "The username or password is wrong, or the account is locked for 15 minutes.")

    @app.post("/api/logout")
    def logout(request: Request, response: Response, db=Depends(database)):
        found, _ = find_login(db, request.cookies.get(COOKIE), s.idle_minutes)
        if found:
            db.delete(found)
        response.delete_cookie(COOKIE, path="/")
        return {}

    @app.get("/api/me")
    def me(user=Depends(signed_in), db=Depends(database)):
        return me_out(db, user)

    def confirm_password(user_id, pw):
        with sessions.begin() as db:
            if try_password(db, db.get(User, user_id, with_for_update=True), pw):
                return
        fail(403, "That password is wrong, or the account is locked for 15 minutes.")

    @app.post("/api/password")
    def password(body: NewPassword, response: Response, user=Depends(signed_in)):
        confirm_password(user.id, body.current)
        problem = password_problem(body.new, user.username) or ("Choose a different password." if body.new == body.current else "")
        if problem:
            fail(422, problem)
        with sessions.begin() as db:
            u = db.get(User, user.id, with_for_update=True)
            u.pw, u.must_change = hash_password(body.new), False
            db.execute(delete(Login).where(Login.user_id == u.id))
            set_cookie(response, start_login(db, u, s.session_hours))
            record(db, u, "password.changed")
            return me_out(db, u)

    # ---- cases
    @app.get("/api/cases")
    def cases(user=Depends(clinician), db=Depends(database)):
        rows = db.scalars(select(Case).join(Member, Member.case_id == Case.id).where(
            Member.user_id == user.id, Case.inst == user.inst).order_by(Case.updated.desc()).limit(200)).all()
        counts = {c: (t, left) for c, t, left in db.execute(
            select(Fact.case_id, func.count(), func.count().filter(Fact.state == "todo"))
            .where(Fact.case_id.in_([c.id for c in rows])).group_by(Fact.case_id))}
        out = []
        for c in rows:
            who = vault.open(c.identity_enc)
            total, left = counts.get(c.id, (0, 0))
            out.append({"id": c.id, "name": who["name"], "ipno": who["ipno"], "status": c.status, "facts": total,
                        "left": left, "updated": c.updated.isoformat() + "Z",
                        "yours": c.status == "submitted" and c.consultant == user.id})
        return out

    @app.post("/api/cases")
    def add_case(body: Identity, user=Depends(clinician), db=Depends(database)):
        last = db.scalar(select(Case.identity_enc).where(Case.owner == user.id).order_by(Case.updated.desc()).limit(1))
        usual, identity = vault.open(last, {}), body.model_dump()
        for k in clinical.USUAL:
            identity[k] = identity[k] or usual.get(k, "")
        case = Case(id=new_id(), inst=user.inst, owner=user.id, identity_enc=vault.seal(identity))
        db.add(case)
        db.flush()
        db.add(Member(case_id=case.id, user_id=user.id))
        record(db, user, "case.created", case.id)
        return {"id": case.id}

    @app.get("/api/cases/{case_id}")
    def show(case_id: str, user=Depends(clinician), db=Depends(database)):
        return case_out(db, get_case(db, user, case_id), user)

    @app.patch("/api/cases/{case_id}")
    def edit(case_id: str, body: CaseEdit, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, edit=True)
        if body.identity is not None:
            case.identity_enc = vault.seal(body.identity.model_dump())
        if body.course is not None:
            case.course_enc = vault.seal(body.course)
        if body.none is not None:
            if set(body.none) - set(clinical.ESSENTIAL):
                fail(422, "Unknown section.")
            case.none = sorted(set(body.none))
        if body.same_patient is not None:
            case.same_patient = body.same_patient
            record(db, user, "case.same_patient", case.id)
        touch(case)
        db.flush()
        return case_out(db, case, user)

    @app.delete("/api/cases/{case_id}")
    def remove(case_id: str, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, edit=True)
        if case.owner != user.id:
            fail(403, "Only the person who created this case can delete it.")
        db.execute(delete(Case).where(Case.id == case.id))
        record(db, user, "case.deleted", case_id)
        return {}

    # ---- pages
    @app.post("/api/cases/{case_id}/pages")
    def upload(case_id: str, photo: UploadFile, user=Depends(clinician)):
        try:
            jpeg, w, h = images.clean(photo.file.read(images.MAX_BYTES + 1))
        except images.BadImage as exc:
            fail(422, str(exc))
        with sessions.begin() as db:
            case = get_case(db, user, case_id, edit=True)
            sha = hashlib.sha256(jpeg).hexdigest()
            if db.scalar(select(Page.id).where(Page.case_id == case.id, Page.sha256 == sha)):
                fail(409, "This photo is already in the case.")
            last, count = db.execute(select(func.max(Page.n), func.count()).where(Page.case_id == case.id)).one()
            if count >= s.max_pages:
                fail(422, f"A case can have {s.max_pages} pages.")
            page = Page(id=new_id(), case_id=case.id, n=(last or 0) + 1, sha256=sha, w=w, h=h,
                        image_enc=vault.seal_bytes(jpeg))
            db.add(page)
            touch(case)
            record(db, user, "page.added", page.id)
            return {"id": page.id}

    def get_page(db, user, page_id, edit=False):
        case_id = db.scalar(select(Page.case_id).where(Page.id == page_id)) or fail(404, "This page was not found.")
        case = get_case(db, user, case_id, edit=edit)
        return case, db.get(Page, page_id)

    @app.get("/api/pages/{page_id}/image")
    def image(page_id: str, part: int = 0, user=Depends(clinician), db=Depends(database)):
        _, page = get_page(db, user, page_id)
        return Response(images.strip(vault.open_bytes(page.image_enc), part), media_type="image/jpeg")

    @app.delete("/api/pages/{page_id}")
    def drop_page(page_id: str, user=Depends(clinician), db=Depends(database)):
        case, page = get_page(db, user, page_id, edit=True)
        db.delete(page)
        case.same_patient = False
        touch(case)
        record(db, user, "page.removed", page_id)
        return {}

    @app.post("/api/cases/{case_id}/read")
    def read(case_id: str, user=Depends(clinician), db=Depends(database)):
        need_reader()
        case = get_case(db, user, case_id, edit=True)
        waiting = db.scalars(select(Page).where(Page.case_id == case.id, Page.status.in_(("new", "failed")))).all()
        if waiting:
            spend(db, user.inst, len(waiting))
            for p in waiting:
                p.status, p.error, p.attempts, p.due, p.asked_by = "queued", "", 0, now(), user.id
            touch(case)
            record(db, user, "pages.read", f"{case.id}:{len(waiting)}")
        return {"queued": len(waiting)}

    # ---- facts
    def change(db, user, f, state, **new):
        db.add(FactEvent(case_id=f.case_id, fact_id=f.id, user_id=user.id, state=state, before_enc=f.data_enc))
        data = vault.open(f.data_enc)
        data.update({k: v.strip() for k, v in new.items() if v is not None})
        if state == "ok" and (not data["value"] or "[?]" in data["value"]):
            fail(422, "Part of this could not be read. Type what the sheet says, or remove it.")
        f.data_enc, f.state, f.by, f.at = vault.seal(data), state, user.id, now()
        f.ver += 1

    @app.post("/api/cases/{case_id}/facts")
    def add_fact(case_id: str, body: FactNew, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, edit=True)
        if body.section not in clinical.SECTIONS:
            fail(422, "Unknown section.")
        if "[?]" in body.value:
            fail(422, "Type what the sheet says in place of [?].")
        db.add(Fact(id=new_id(), case_id=case.id, seq=10 ** 6, section=body.section, second="hand", state="ok",
                    by=user.id, at=now(), data_enc=vault.seal({"label": body.label, "value": body.value,
                                                             "date": body.date, "original": None, "alt": ""})))
        case.none = [x for x in case.none if x != body.section]
        touch(case)
        db.flush()
        return case_out(db, case, user)

    @app.patch("/api/facts/{fact_id}")
    def edit_fact(fact_id: str, body: FactEdit, user=Depends(clinician), db=Depends(database)):
        case_id = db.scalar(select(Fact.case_id).where(Fact.id == fact_id)) or fail(404, "This fact was not found.")
        case = get_case(db, user, case_id, edit=True)
        f = db.get(Fact, fact_id, populate_existing=True) or fail(404, "This fact was not found.")
        if f.ver != body.ver:
            fail(409, "Someone else changed this. The latest version is now shown.")
        change(db, user, f, body.state, value=body.value, label=body.label, date=body.date)
        touch(case)
        db.flush()
        return case_out(db, case, user)

    @app.post("/api/cases/{case_id}/confirm")
    def confirm_together(case_id: str, body: Together, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, edit=True)
        for ref in body.facts:
            f = db.get(Fact, ref.id, populate_existing=True)
            if f is None or f.case_id != case.id:
                fail(404, "This fact was not found.")
            if f.ver != ref.ver or f.state != "todo":
                fail(409, "Something changed. The latest version is now shown.")
            if fact_out(f)["own_check"]:
                fail(422, "Allergies, discharge medicines and doubtful readings are checked one at a time.")
            change(db, user, f, "ok")
        touch(case)
        db.flush()
        return case_out(db, case, user)

    # ---- summary
    @app.post("/api/cases/{case_id}/course")
    def write_course(case_id: str, user=Depends(clinician)):
        need_reader()
        with sessions.begin() as db:
            case = get_case(db, user, case_id, edit=True)
            facts = load(db, case)[0]
            if any(f["state"] == "todo" for f in facts):
                fail(422, "Check every fact first.")
            use = [{"section": clinical.SECTIONS[k], "date": f["date"] or None, "label": f["label"], "text": f["value"]}
                   for k in ("complaints", "investigations", "procedures", "treatment", "course", "condition")
                   for f in clinical.confirmed(facts, k)]
            if not use:
                fail(422, "There are no confirmed facts to write from.")
            spend(db, user.inst, 1)
        try:
            words, (model, tin, tout) = provider.course(use)
        except ai.AIError as exc:
            fail(502, exc.message)
        with sessions.begin() as db:
            db.add(Usage(inst=user.inst, kind="course", model=model, tokens_in=tin, tokens_out=tout))
        return {"text": words, "stray": clinical.stray_numbers(words, facts)}   # a suggestion; saved only if accepted

    @app.post("/api/cases/{case_id}/submit")
    def submit(case_id: str, body: Submit, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, edit=True)
        if case.rev != body.rev:
            fail(409, "This case changed since you opened it. Check it again.")
        who = db.get(User, body.consultant)
        if not who or who.inst != user.inst or who.role != "consultant" or not who.active:
            fail(422, "Choose a consultant.")
        stop = load(db, case)[3]
        if not vault.open(case.identity_enc)["name"]:
            stop.append("The patient's name is missing.")
        if stop:
            fail(422, " ".join(stop))
        if db.get(Member, (case.id, who.id)) is None:
            db.add(Member(case_id=case.id, user_id=who.id))
        case.status, case.consultant, case.note_enc = "submitted", who.id, None
        touch(case)
        record(db, user, "case.submitted", case.id)
        db.flush()
        return case_out(db, case, user)

    @app.post("/api/cases/{case_id}/approve")
    def approve(case_id: str, body: Approve, user=Depends(clinician)):
        confirm_password(user.id, body.password)
        with sessions.begin() as db:
            case = get_case(db, user, case_id, lock=True)
            if user.role != "consultant" or case.consultant != user.id:
                fail(403, "Only the consultant it was sent to can approve this summary.")
            if case.status != "submitted" or case.rev != body.rev:
                fail(409, "This case changed since you opened it. Check it again.")
            facts, _, course, stop = load(db, case)
            if stop:
                fail(422, " ".join(stop))
            final = summary_of(db, case, facts, course)
            case.final_enc, case.final_hash = vault.seal(final), clinical.fingerprint(final)
            case.status, case.approved_by, case.approved_at = "approved", user.id, now()
            touch(case)
            record(db, user, "case.approved", f"{case.id}:{case.final_hash[:32]}")
            db.flush()
            return case_out(db, case, user)

    @app.post("/api/cases/{case_id}/reopen")
    def reopen(case_id: str, body: Return, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id, lock=True)
        if case.status == "open":
            fail(409, "This case is already open.")
        case.status, case.note_enc = "open", vault.seal(body.note) if body.note else None
        case.final_enc = case.final_hash = case.approved_by = case.approved_at = None
        touch(case)
        record(db, user, "case.reopened", case.id)
        db.flush()
        return case_out(db, case, user)

    @app.get("/api/cases/{case_id}/word")
    def download(case_id: str, user=Depends(clinician), db=Depends(database)):
        case = get_case(db, user, case_id)
        if case.status == "approved":
            final = vault.open(case.final_enc)
            if clinical.fingerprint(final) != case.final_hash:
                fail(500, "This summary does not match what was approved. Tell your administrator.")
            data = word.render(final, approval_of(db, case), case.final_hash, not s.cleared)
        else:
            facts, _, course, stop = load(db, case)
            if stop:
                fail(422, "Finish checking before you download. " + stop[0])
            final = summary_of(db, case, facts, course)
            data = word.render(final, None, clinical.fingerprint(final), not s.cleared)
        record(db, user, "case.downloaded", case.id)
        name = ("" if case.status == "approved" else "DRAFT ") + "Discharge summary.docx"
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ---- administration (no clinical content)
    @app.get("/api/admin")
    def overview(user=Depends(admin), db=Depends(database)):
        inst = db.get(Institution, user.inst)
        since = now() - dt.timedelta(days=30)
        day = (now() + dt.timedelta(hours=5, minutes=30)).date()
        used = db.get(Quota, (inst.id, day))
        return {"daily_pages": inst.daily_pages, "today": used.pages if used else 0,
                "users": [{"id": u.id, "username": u.username, "name": u.name, "role": u.role, "active": u.active}
                          for u in db.scalars(select(User).where(User.inst == inst.id).order_by(User.name))],
                "usage": [{"model": m, "calls": c, "tokens_in": i, "tokens_out": o} for m, c, i, o in db.execute(
                    select(Usage.model, func.count(), func.sum(Usage.tokens_in), func.sum(Usage.tokens_out))
                    .where(Usage.inst == inst.id, Usage.at >= since).group_by(Usage.model))],
                "audit_intact": audit_intact(db, s.audit_key, inst.id)}

    @app.post("/api/admin/users")
    def add_user(body: NewUser, user=Depends(admin), db=Depends(database)):
        username = body.username.lower()
        if db.scalar(select(User.id).where(User.username == username)):
            fail(409, "That username is taken.")
        pw = secrets.token_urlsafe(12)
        new = User(id=new_id(), inst=user.inst, username=username, name=body.name, role=body.role, pw=hash_password(pw))
        db.add(new)
        record(db, user, "user.created", new.id)
        return {"username": username, "password": pw}          # shown once; must be changed at first sign-in

    @app.patch("/api/admin/users/{user_id}")
    def edit_user(user_id: str, body: UserEdit, user=Depends(admin), db=Depends(database)):
        u = db.get(User, user_id, with_for_update=True)
        if u is None or u.inst != user.inst:
            fail(404, "This user was not found.")
        if u.id == user.id:
            fail(422, "You cannot change your own account here.")
        out = {}
        if body.active is not None:
            u.active = body.active
            record(db, user, "user.enabled" if body.active else "user.disabled", u.id)
        if body.reset:
            out = {"username": u.username, "password": secrets.token_urlsafe(12)}
            u.pw, u.must_change, u.failed, u.locked_until = hash_password(out["password"]), True, 0, None
            record(db, user, "user.password_reset", u.id)
        db.execute(delete(Login).where(Login.user_id == u.id))
        return out

    @app.put("/api/admin/limit")
    def limit(body: Limit, user=Depends(admin), db=Depends(database)):
        db.get(Institution, user.inst, with_for_update=True).daily_pages = body.daily_pages
        record(db, user, "limit.changed", str(body.daily_pages))
        return {}

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html")

    app.mount("/", StaticFiles(directory=WEB), name="web")
    return app
