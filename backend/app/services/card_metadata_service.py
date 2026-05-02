from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional


_METADATA_PATH = Path(__file__).resolve().parents[1] / "data" / "card_metadata.json"


def _normalize_name(value: str) -> str:
    return " ".join((value or "").strip().lower().split())


@lru_cache(maxsize=1)
def _load_metadata() -> Dict[str, Dict[str, Any]]:
    if not _METADATA_PATH.exists():
        return {}

    with _METADATA_PATH.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    out: Dict[str, Dict[str, Any]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        card_name = str(entry.get("card_name") or "").strip()
        if not card_name:
            continue
        key = _normalize_name(card_name)
        out[key] = dict(entry)
    return out


def get_card_metadata(card_name: str) -> Optional[Dict[str, Any]]:
    key = _normalize_name(card_name)
    if not key:
        return None

    metadata = _load_metadata()
    direct = metadata.get(key)
    if direct is not None:
        return dict(direct)

    # Fuzzy fallback: contains-match for slight naming variation while staying deterministic.
    for name_key, value in metadata.items():
        if key in name_key or name_key in key:
            return dict(value)

    return None
