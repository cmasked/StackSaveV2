from __future__ import annotations

from typing import Dict


def compute_reward_value(card: Dict, amount: float, category: str) -> float:
    if str(card.get("reward_type") or "").lower() != "points":
        return 0.0

    reward_rate = float(card.get("reward_rate") or 0.0)
    point_value = float(card.get("point_value") or 0.0)

    if reward_rate <= 0 or point_value <= 0 or amount <= 0:
        return 0.0

    points = (float(amount) / 100.0) * reward_rate
    return points * point_value
