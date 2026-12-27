"""Reads queued pages twice, and deletes old cases. Run one or more of these beside the web server."""
import datetime as dt
import logging
import signal
import threading

from sqlalchemy import and_, delete, or_, select

from . import ai, config, images
from .clinical import SECTIONS, norm, readings_agree
from .db import Case, Fact, Login, Page, Usage, make_engine, make_sessions, new_id, now
from .security import Vault, audit

log = logging.getLogger("lumina.worker")
LEASE, TRIES = dt.timedelta(minutes=15), 3


def _clean(value, limit):
    return "" if value is None else str(value).strip()[:limit]


def _fact(raw):
    if not isinstance(raw, dict) or raw.get("section") not in SECTIONS or not _clean(raw.get("value"), 600):
        return None
    value = _clean(raw["value"], 600)
    return {"section": raw["section"], "label": _clean(raw.get("label"), 80), "value": value, "original": value,
            "date": _clean(raw.get("date"), 40), "where": _clean(raw.get("where"), 120), "alt": "",
            "part": raw.get("part") if raw.get("part") in (1, 2, 3) else 0,
            "sure": raw.get("sure") is True and "[?]" not in value, "second": "none"}


def _third(provider, strips, facts, usage):
    """Where two readings differ, a third looks again without seeing either. Two against one names the likelier answer."""
    left = [f for f in facts if f["second"] == "differs"][:40]
    if not left:
        return
    try:
        answer, used = provider.third(strips, [{"id": i, "section": SECTIONS[f["section"]], "label": f["label"], "date": f["date"] or None,
                                                "where": f["where"]} for i, f in enumerate(left)])
    except ai.AIError:
        return                                                           # it only helps; the page is already read
    usage.append(used)
    for item in answer.get("items") or []:
        i, value = (item.get("id"), _clean(item.get("value"), 600)) if isinstance(item, dict) else (None, "")
        if not value or not isinstance(i, int) or not 0 <= i < len(left):
            continue
        f = left[i]
        if readings_agree(f["section"], f["label"], f["value"], value):
            f.update({"vote": "first"} if f["alt"] else {"second": "same"})
        elif f["alt"] and readings_agree(f["section"], f["label"], f["alt"], value):
            f["vote"] = "second"


def read(provider, jpeg):
    """Two readings of one page, and a third where they differ. Returns (patient, facts, usage). The second never sees the first's values."""
    strips = [images.strip(jpeg, p) for p in (1, 2, 3)]
    lit = [images.even(s) for s in strips]                               # shadows lifted
    first, used = provider.first(jpeg, lit)
    usage = [used]
    if not isinstance(first, dict):
        raise ai.AIError("The reading came back incomplete.", retry=True)
    facts = [f for f in map(_fact, first.get("facts") or []) if f]
    if not facts:
        raise ai.AIError("No clinical writing was found. Take a closer, brighter photo.")
    asked = [{"id": i, "section": SECTIONS[f["section"]], "label": f["label"], "date": f["date"] or None,
              "where": f["where"]} for i, f in enumerate(facts)]
    try:
        second, used = provider.second(lit, asked)
        usage.append(used)
        answers = {i.get("id"): i.get("value") for i in second.get("items") or [] if isinstance(i, dict)}
        for i, f in enumerate(facts):
            if i in answers:
                other = _clean(answers[i], 600)
                same = bool(other) and readings_agree(f["section"], f["label"], f["value"], other)
                f["second"], f["alt"] = ("same", "") if same else ("differs", other)
        _third(provider, strips, facts, usage)
        for f in filter(None, map(_fact, second.get("missed") or [])):
            if not any(g["section"] == f["section"] and readings_agree(f["section"], f["label"], g["value"], f["value"])
                       for g in facts):
                facts.append(f | {"second": "only", "sure": False})
    except ai.AIError as exc:
        if exc.retry:
            raise
        log.warning("second reading unavailable; facts are marked as read once")
    patient = first.get("patient") if isinstance(first.get("patient"), dict) else {}
    return {k: _clean(patient.get(k), 8) for k in ("initials", "age", "sex")}, facts, usage


class Worker:
    def __init__(self, settings, sessions, provider=None):
        self.s, self.sessions, self.vault = settings, sessions, Vault(settings.data_keys)
        self.provider = provider or ai.make(settings)

    def claim(self):
        with self.sessions.begin() as db:
            ready = or_(and_(Page.status == "queued", or_(Page.due.is_(None), Page.due <= now())),
                        and_(Page.status == "reading", Page.due < now()))      # its worker died
            page = db.scalar(select(Page).where(ready).order_by(Page.due).limit(1).with_for_update(skip_locked=True))
            if page is None:
                return None
            if page.attempts >= TRIES:
                page.status, page.error, page.claim = "failed", "This page could not be read. Try again.", None
                return ()
            page.status, page.claim, page.due = "reading", new_id(), now() + LEASE
            page.attempts += 1
            return page.id, page.claim, self.vault.open_bytes(page.image_enc)

    def _mine(self, db, page_id, token):
        return db.scalar(select(Page).where(Page.id == page_id, Page.claim == token).with_for_update())

    def step(self):
        """Handles one page. Returns False when there is nothing to do."""
        job = self.claim()
        if not job:
            return job is not None
        page_id, token, jpeg = job
        try:
            patient, facts, usage = read(self.provider, jpeg)
        except Exception as exc:
            known = isinstance(exc, ai.AIError)
            if not known:
                log.error("page failed: %s", type(exc).__name__)      # never log content
            with self.sessions.begin() as db:
                page = self._mine(db, page_id, token)
                if page:
                    page.claim = None
                    if (exc.retry if known else True) and page.attempts < TRIES:
                        page.status = "queued"
                        page.due = now() + dt.timedelta(seconds=max(exc.wait if known else 0, 20 * 3 ** (page.attempts - 1)))
                    else:
                        page.status = "failed"
                        page.error = exc.message if known else "This page could not be read. Try again."
            return True
        with self.sessions.begin() as db:
            page = self._mine(db, page_id, token)
            if page is None:
                return True                                          # removed, or taken by another worker
            case = db.scalar(select(Case).where(Case.id == page.case_id).with_for_update())
            db.execute(delete(Fact).where(Fact.page_id == page.id))
            known_facts = {(f.section, norm(d["label"]), norm(d["date"]), norm(d["value"]))
                           for f in db.scalars(select(Fact).where(Fact.case_id == case.id, Fact.state != "no"))
                           for d in [self.vault.open(f.data_enc)]}
            for i, f in enumerate(facts):
                key = (f["section"], norm(f["label"]), norm(f["date"]), norm(f["value"]))
                if key in known_facts and f["second"] == "same" and f["section"] != "course":
                    continue                                         # the same thing written on another page
                db.add(Fact(case_id=case.id, page_id=page.id, seq=page.n * 1000 + i, section=f["section"],
                            part=f["part"], sure=f["sure"], second=f["second"], data_enc=self.vault.seal(
                                {k: f.get(k, "") for k in ("label", "value", "original", "date", "alt", "vote")})))
            page.status, page.error, page.claim, page.due = "done", "", None, None
            page.patient_enc = self.vault.seal(patient)
            case.rev += 1
            case.same_patient, case.updated = False, now()
            for model, tin, tout in usage:
                db.add(Usage(inst=case.inst, kind="read", model=model, tokens_in=tin, tokens_out=tout))
        return True

    def purge(self):
        """Deletes cases untouched for the retention period, and expired logins."""
        old = now() - dt.timedelta(days=self.s.retention_days)
        with self.sessions.begin() as db:
            for case_id, inst in db.execute(select(Case.id, Case.inst).where(Case.updated < old)).all():
                db.execute(delete(Case).where(Case.id == case_id))
                audit(db, self.s.audit_key, inst, "system", "case.expired", case_id)
            db.execute(delete(Login).where(Login.expires < now()))

    def run(self, stop):
        next_purge = now()
        while not stop.is_set():
            try:
                if now() >= next_purge:
                    self.purge()
                    next_purge = now() + dt.timedelta(hours=1)
                busy = self.step()
            except Exception as exc:
                log.error("worker error: %s", type(exc).__name__)
                busy = False
            if not busy:
                stop.wait(2)


def main():
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings, stop = config.from_env(), threading.Event()
    if not settings.reader:
        raise SystemExit("ANTHROPIC_API_KEY is missing, so no page can be read")
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    Worker(settings, make_sessions(make_engine(settings.database_url))).run(stop)


if __name__ == "__main__":
    main()
