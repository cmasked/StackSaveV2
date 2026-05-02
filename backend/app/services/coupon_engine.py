from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

from app.services.offer_engine import apply_offer, get_applicable_offers


@dataclass(frozen=True)
class CouponResult:
    offer: Optional[object]
    savings: int


def best_coupon(
    *,
    offers: Iterable[object],
    amount: int,
    merchant: str,
    category: str,
) -> CouponResult:
    coupon_offers = [
        o
        for o in offers
        if (getattr(o, "offer_type", "") or "").lower() == "coupon"
        and (getattr(o, "category", "") or "").lower() == (category or "").lower()
    ]

    applicable = get_applicable_offers(coupon_offers, amount, merchant)

    best = None
    best_savings = 0
    for o in applicable:
        s = apply_offer(o, amount)
        if s > best_savings:
            best = o
            best_savings = s
        elif s == best_savings and s > 0:
            # Deterministic tie-break: lower id then title
            if getattr(o, "id", 0) < getattr(best, "id", 0):
                best = o
            elif getattr(o, "id", 0) == getattr(best, "id", 0) and (
                (getattr(o, "title", "") or "") < (getattr(best, "title", "") or "")
            ):
                best = o

    return CouponResult(offer=best, savings=int(best_savings))

