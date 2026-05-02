from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR
from typing import Iterable, List, Optional

from app.models.offer import Offer
from app.models.user_card import UserCard
from app.services.card_offer_engine import knowledge_layer_bonus
from app.services.offer_engine import apply_offer, get_applicable_offers
from app.services.reward_valuation import convert_rewards_to_cash


@dataclass(frozen=True)
class CardOfferPick:
    offer: Optional[Offer]
    savings: int


@dataclass(frozen=True)
class CardResult:
    card: Optional[UserCard]
    savings: int
    applied_offer: Optional[Offer]


def _as_decimal(value) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _category_bonus_percent(card: UserCard, category: str) -> Decimal:
    cat = card.category or {}
    if not isinstance(cat, dict):
        return Decimal("0")

    v = cat.get(category)
    if v is None:
        return Decimal("0")

    # Hackathon-simple mapping:
    # - numeric -> treat as extra %
    # - "bonus" -> +2%
    # - anything else -> 0
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    if isinstance(v, str) and v.lower() == "bonus":
        return Decimal("2")
    return Decimal("0")


def _intrinsic_card_savings(card: UserCard, amount: int, merchant: str, category: str) -> int:
    """
    Intrinsic savings from:
    - base cashback (percent)
    - reward points converted to INR (reward_valuation)
    - category bonus (percent)
    - issuer knowledge bonus (percent)
    """

    base_percent = _as_decimal(card.base_cashback)
    category_percent = _category_bonus_percent(card, category)
    knowledge = knowledge_layer_bonus(card=card, merchant=merchant, category=category)

    # Percent-based components
    percent_total = base_percent + category_percent + knowledge.extra_percent
    percent_savings = Decimal("0")
    if percent_total > 0 and amount > 0:
        percent_savings = (percent_total / Decimal("100")) * Decimal(str(amount))

    # Reward points -> INR
    rewards = convert_rewards_to_cash(card, amount)
    total = percent_savings + Decimal(str(rewards.inr_value))

    total = total.quantize(Decimal("1"), rounding=ROUND_FLOOR)
    total = min(total, Decimal(str(amount)))
    return int(total)


def _card_matches_offer(card: UserCard, offer: Offer) -> bool:
    issuer_req = (offer.card_issuer or "").strip().lower()
    network_req = (offer.card_network or "").strip().lower()

    if issuer_req and (card.issuer or "").strip().lower() != issuer_req:
        return False
    if network_req and (card.network or "").strip().lower() != network_req:
        return False
    return bool(issuer_req or network_req)


def best_card_for_checkout(
    *,
    user_cards: List[UserCard],
    offers: Iterable[Offer],
    amount: int,
    merchant: str,
    category: str,
    include_intrinsic: bool = False,
) -> CardResult:
    """
    Step 3:
    - Evaluate intrinsic card value (base_cashback + reward_rate + category bonus) as %.
    - Also consider card-linked offers (cashback/points/emi) that match issuer/network.
    - Return the best card + savings, plus the linked offer (if it is what drove the win).
    """

    if not user_cards:
        return CardResult(card=None, savings=0, applied_offer=None)

    # Consider only non-coupon offers here.
    card_linked_offers = [
        o
        for o in offers
        if (getattr(o, "offer_type", "") or "").lower() != "coupon"
        and (getattr(o, "category", "") or "").lower() == (category or "").lower()
    ]

    applicable_card_linked = get_applicable_offers(card_linked_offers, amount, merchant)

    best: Optional[UserCard] = None
    best_savings = 0
    best_applied_offer: Optional[Offer] = None
    best_sort_key: Optional[tuple] = None

    for card in user_cards:
        intrinsic = _intrinsic_card_savings(card, amount, merchant, category) if include_intrinsic else 0

        # Best linked offer for this specific card (optional).
        best_offer_for_card: Optional[Offer] = None
        best_offer_savings = 0
        for o in applicable_card_linked:
            if not _card_matches_offer(card, o):
                continue
            s = apply_offer(o, amount)
            if s > best_offer_savings:
                best_offer_for_card = o
                best_offer_savings = s

        # Choose whichever yields higher savings for the card choice.
        total = max(intrinsic, best_offer_savings)
        applied_offer = best_offer_for_card if best_offer_savings >= intrinsic else None

        sort_key = (
            total * 1_000_000,
            getattr(card, "id", 0),
            (getattr(card, "card_name", "") or ""),
        )
        if best_sort_key is None or sort_key[0] > best_sort_key[0] or (
            sort_key[0] == best_sort_key[0] and sort_key[1:] < best_sort_key[1:]
        ):
            best_sort_key = sort_key
            best = card
            best_savings = int(total)
            best_applied_offer = applied_offer

    return CardResult(card=best, savings=int(best_savings), applied_offer=best_applied_offer)

