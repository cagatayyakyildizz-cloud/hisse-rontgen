"""Brif ayarları: .env (varsa) + ortam değişkenleri; ortam değişkeni önceliklidir."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEFAULTS: dict[str, str | None] = {
    "GEMINI_API_KEY": None,
    "GEMINI_MODEL": "gemini-flash-latest",
    "EVDS_API_KEY": None,
    "BRIEF_TIME": "18:30",
}


def _parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def load_settings(root: Path = ROOT) -> dict:
    file_vals = _parse_env_file(Path(root) / ".env")
    settings: dict[str, str | None] = {}
    for key, default in DEFAULTS.items():
        val = os.environ.get(key)
        if val is None or val == "":
            val = file_vals.get(key)
        settings[key] = val if val else default
    return settings
