"""Loads the shared JSON config (categories, tag mappings, columns, limits, messages)."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from pathlib import Path

# In a source checkout the config lives in <repo>/shared/; an installed wheel
# carries a copy inside the package (see pyproject.toml force-include).
_REPO_CONFIG = Path(__file__).resolve().parents[2] / "shared" / "config.json"


@lru_cache(maxsize=1)
def load_config() -> dict:
    try:
        text = resources.files(__package__).joinpath("config.json").read_text("utf-8")
    except FileNotFoundError:
        text = _REPO_CONFIG.read_text("utf-8")
    return json.loads(text)


def msg(key: str, lang: str = "tr", **kwargs) -> str:
    """Return a user-facing message from the config in the given language."""
    entry = load_config()["messages"][key]
    return entry.get(lang, entry["en"]).format(**kwargs)
