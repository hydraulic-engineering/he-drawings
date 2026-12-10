"""Paths used by the engine (works on a PC and inside the browser engine)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "heagent" / "knowledge"
DATA = Path(os.environ.get("HE_DATA", "/tmp/he-data"))
DATA.mkdir(parents=True, exist_ok=True)
