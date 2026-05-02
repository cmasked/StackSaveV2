from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR
from typing import Optional

from app.models.user_card import UserCard


@dataclass(frozen=True)
class RewardValuation:
    points: int
    inr_value: int
    effective_percent: Decimal


DEFAULT_VALUE_PER_POINT_INR = Decimal("0.25")


def convert_rewards_to_cash(
    card: UserCard,
    amount: int,
    *,
    value_per_point_inr: Decimal = DEFAULT_VALUE_PER_POINT_INR,
) -> RewardValuation:
    """
    Step 4: Convert reward points into INR.

    Assumption (hackathon-safe, deterministic):
    - `card.reward_rate` is points earned per ₹100 spend.
    - Each point has a fixed INR value (default ₹0.25).

    Example:
    - reward_rate=5 → 5 points / ₹100 → ₹1.25 / ₹100 → 1.25% effective
    """

    if amount <= 0:
        return RewardValuation(points=0, inr_value=0, effective_percent=Decimal("0"))

    rr = card.reward_rate
    if rr is None:
        return RewardValuation(points=0, inr_value=0, effective_percent=Decimal("0"))

    reward_rate = Decimal(str(rr))
    if reward_rate <= 0:
        return RewardValuation(points=0, inr_value=0, effective_percent=Decimal("0"))

    # points per ₹100
    points = (reward_rate * (Decimal(str(amount)) / Decimal("100"))).quantize(
        Decimal("1"), rounding=ROUND_FLOOR
    )
    points_int = max(int(points), 0)

    inr = (Decimal(points_int) * value_per_point_inr).quantize(Decimal("1"), rounding=ROUND_FLOOR)
    inr_int = max(int(inr), 0)

    effective_percent = (Decimal(inr_int) / Decimal(str(amount))) * Decimal("100")
    return RewardValuation(points=points_int, inr_value=inr_int, effective_percent=effective_percent)

