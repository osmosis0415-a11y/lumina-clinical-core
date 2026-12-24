"""Test server for browser_check.py: the real app and worker on a test database, with stubbed reading."""
import os
import sys
import threading
from pathlib import Path

import uvicorn

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
from conftest import World   # noqa: E402

w = World(os.environ["TEST_DB"])
threading.Thread(target=w.worker.run, args=(threading.Event(),), daemon=True).start()
uvicorn.run(w.app, port=8123, log_level="warning")
