"""Vercel entry point: serves the FastAPI app as a serverless function.

Background work (reminders, deadlines, inbox) runs through /api/tick instead of a thread,
so RUN_WORKER_IN_API must be false here and DATABASE_URL must point at PostgreSQL.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402,F401  (Vercel looks for `app`)

init_db()  # creates missing tables; a no-op once they exist
