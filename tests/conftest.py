"""Pytest session isolation: force a dedicated temp SQLite DB so production data/hospital_insight.db is never touched."""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

_PYTEST_TMP_DIR = Path(tempfile.mkdtemp(prefix="hi_pytest_"))
_PYTEST_DB_FILE = _PYTEST_TMP_DIR / "test_hospital_insight.db"

# Only override if the caller did not already explicitly point DATABASE_URL to a test/temp path.
_existing_url = os.environ.get("DATABASE_URL", "")
if not _existing_url or "hospital_insight.db" in _existing_url and str(_PYTEST_TMP_DIR) not in _existing_url:
    os.environ["DATABASE_URL"] = f"sqlite:///{_PYTEST_DB_FILE.as_posix()}"

os.environ.setdefault("AUTO_SEED_DEMO", "true")


def _cleanup_pytest_tmp() -> None:
    try:
        from app.core.database import engine

        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(_PYTEST_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_pytest_tmp)
