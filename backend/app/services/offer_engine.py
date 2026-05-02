from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from typing import Iterable, Optional, Tuple, TypeVar


OfferT = TypeVar("OfferT")


def get_applicable_offers(
    offers: Iterable[OfferT],
    amount: int,
    merchant: str,
) -> list[OfferT]:
    """
    Filter offers by merchant match, min_spend, and validity window.
    """

    now = datetime.now(timezone.utc)
    merchant_lower = (merchant or "").lower()

    applicable: list[OfferT] = []
    for offer in offers:
        offer_merchant = getattr(offer, "merchant", "") or ""
        if offer_merchant.lower() != merchant_lower:
            continue

        min_spend = getattr(offer, "min_spend", 0) or 0
        if amount < int(min_spend):
            continue

        valid_from = getattr(offer, "valid_from", None)
        valid_to = getattr(offer, "valid_to", None)

        # Be tolerant of naive datetimes stored by the DB.
        if valid_from is not None and getattr(valid_from, "tzinfo", None) is None:
            valid_from = valid_from.replace(tzinfo=timezone.utc)
        if valid_to is not None and getattr(valid_to, "tzinfo", None) is None:
            valid_to = valid_to.replace(tzinfo=timezone.utc)

        if valid_from is not None and now < valid_from:
            continue
        if valid_to is not None and now > valid_to:
            continue

        applicable.append(offer)

    return applicable


def apply_offer(offer: OfferT, amount: int) -> int:
    """
    Apply an offer to an order amount and return the savings (in the same unit as amount).
    """

    discount_type = (getattr(offer, "discount_type", "") or "").lower()
    discount_value_raw = getattr(offer, "discount_value", 0) or 0
    max_discount_raw = getattr(offer, "max_discount", None)

    discount_value = Decimal(str(discount_value_raw))
    max_discount = Decimal(str(max_discount_raw)) if max_discount_raw is not None else None

    savings = Decimal("0")

    if discount_type == "flat":
        savings = discount_value
        if max_discount is not None:
            savings = min(savings, max_discount)
    elif discount_type == "percent":
        # discount_value is a percent integer (e.g. 10 means 10%).
        savings = (discount_value / Decimal("100")) * Decimal(str(amount))
        savings = savings if max_discount is None else min(savings, max_discount)
    else:
        # Unknown discount type -> no savings
        return 0

    if savings <= 0:
        return 0

    # Deterministic floor to an integer savings.
    savings_int = savings.quantize(Decimal("1"), rounding=ROUND_FLOOR)

    # Savings can never exceed the amount.
    savings_int = min(savings_int, Decimal(str(amount)))
    return int(savings_int)


def evaluate_offers(offers: Iterable[OfferT], amount: int) -> Tuple[Optional[OfferT], int]:
    """
    Apply each offer and return the best single-offer savings.

    Note: stacking is intentionally not implemented in Step 1; this returns the best offer only.
    """

    best_offer: Optional[OfferT] = None
    best_savings = 0
    best_sort_key: Optional[tuple] = None

    for offer in offers:
        savings = apply_offer(offer, amount)
        if savings <= 0:
            continue

        # Deterministic tie-breaking:
        # Prefer smallest `id`, then lexicographically by `title`.
        offer_id = getattr(offer, "id", None)
        offer_title = getattr(offer, "title", "") or ""
        sort_key = (savings * 1_000_000, offer_id if offer_id is not None else 0, offer_title)

        if best_sort_key is None:
            best_sort_key = sort_key
            best_offer = offer
            best_savings = savings
            continue

        # Higher savings is more valuable (encoded as savings*1_000_000 in sort key).
        if sort_key[0] > best_sort_key[0]:
            best_sort_key = sort_key
            best_offer = offer
            best_savings = savings
        elif sort_key[0] == best_sort_key[0]:
            # Same savings -> deterministic selection by offer_id then title
            if sort_key[1:] < best_sort_key[1:]:
                best_sort_key = sort_key
                best_offer = offer
                best_savings = savings

    return best_offer, best_savings

