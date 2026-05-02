from __future__ import annotations

from typing import Dict


def compute_perk_value(card: Dict, category: str) -> float:
    perk_type = str(card.get("perk_type") or "").strip().lower()
    perk_value_estimate = float(card.get("perk_value_estimate") or 0.0)

    if perk_value_estimate <= 0:
        return 0.0

    if perk_type and perk_type == str(category or "").strip().lower():
        return perk_value_estimate

    return 0.0
