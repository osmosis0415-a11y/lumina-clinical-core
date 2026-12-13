"""Storage-growth baseline for PersistentEncounterStore (synthetic). Run: python3 tests/bench_storage_growth.py

Not a unit test (no pass/fail threshold). Results recorded in docs/CLAUDE-HANDOFF.md section 0h.
"""
import os, sys, tempfile, time, sqlite3
sys.path.insert(0, os.getcwd())
from contextlib import closing
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.evidence_ledger import Fact
from dsa.persistent_records import PersistentEncounterStore
def run(n, key):
    d = tempfile.mkdtemp(); p = os.path.join(d, "g.db")
    reg = SessionRegistry(); rec = EncounterRecord("case", "hosp", {"res"}); u = reg.start("res", "hosp", {"resident"})
    s = PersistentEncounterStore(p, rec, reg, audit_key=key)
    times = []
    for i in range(n):
        day = f"2026-12-{1 + i % 28:02d}"
        f = Fact(f"f{i}", "case", "lab.hemoglobin", {"value": 9 + (i % 30) / 10, "unit": "g/dL"},
                 "sha256:" + "a" * 64, 1, "row", day, "Hb", "present", "hosp")
        t = time.perf_counter(); s.add_fact(u, f); times.append(time.perf_counter() - t)
    with closing(sqlite3.connect(p)) as db:
        last = db.execute("select length(payload) from encounter_snapshots order by revision desc limit 1").fetchone()[0]
        total = db.execute("select sum(length(payload)) from encounter_snapshots").fetchone()[0]
    t = time.perf_counter(); s.facts(u); read = time.perf_counter() - t
    return n, last, total, os.path.getsize(p) + (os.path.getsize(p + "-wal") if os.path.exists(p + "-wal") else 0), \
        sum(times[-10:]) / 10 * 1000, read * 1000
print("facts | head payload KB | all payloads KB | file KB | write ms (last 10 avg) | read ms")
for n in (25, 50, 100, 200, 400):
    r = run(n, os.urandom(32))
    print(f"{r[0]:5} | {r[1]/1024:8.1f} | {r[2]/1024:9.1f} | {r[3]/1024:8.1f} | {r[4]:7.2f} | {r[5]:6.2f}")
