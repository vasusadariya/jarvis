import os
import tomllib
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
MEMORY = ROOT / "data" / "memory.db"
REPORTS = ROOT / "data" / "reports"


def load() -> dict:
    load_dotenv(ROOT / ".env")
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


def usable_models(cfg: dict) -> list[dict]:
    """Configured models whose API key is present, in order."""
    out = []
    for m in cfg["brain"]["models"]:
        key = os.environ.get(m["key"], "").strip()
        if key:
            out.append({**m, "api_key": key})
    return out
