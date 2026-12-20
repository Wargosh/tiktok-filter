import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_config() -> dict:
    base_path = ROOT / "config.example.json"
    cfg = {}
    if base_path.exists():
        with open(base_path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    user_path = ROOT / "config.json"
    if user_path.exists():
        with open(user_path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg
