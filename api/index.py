"""Vercel entry point: every request goes to the same FastAPI app the Windows version runs (server.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import app  # noqa: E402,F401
