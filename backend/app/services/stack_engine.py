from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

from app.models.offer import Offer
from app.models.user_card import UserCard
from app.services.card_engine import CardResult, best_card_for_checkout
from app.services.coupon_engine import CouponResult, best_coupon


@dataclass(frozen=True)
class StackResult:
    best_coupon: CouponResult
    best_card: CardResult
    total_savings: int
    final_price: int
    breakdown: List[str]


def _inr(amount: int) -> str:
    return f"₹{int(amount)}"


def best_stack(
    *,
    offers: Iterable[Offer],
    user_cards: List[UserCard],
    amount: int,
    merchant: str,
    category: str,
    include_intrinsic_card: bool = False,
) -> StackResult:
    """
    Evaluate:
      1) coupon only
      2) card only
      3) coupon + card (if allowed by stackable flag)
    """

    coupon = best_coupon(offers=offers, amount=amount, merchant=merchant, category=category)
    card = best_card_for_checkout(
        user_cards=user_cards,
        offers=offers,
        amount=amount,
        merchant=merchant,
        category=category,
        include_intrinsic=include_intrinsic_card,
    )

    # Option 1: coupon only
    best_total = coupon.savings
    best_final = max(amount - best_total, 0)
    best_coupon_pick = coupon
    best_card_pick = CardResult(card=None, savings=0, applied_offer=None)
    best_breakdown = []
    if coupon.offer is not None and coupon.savings > 0:
        best_breakdown = [
            f"Applied coupon {coupon.offer.title} ({_inr(coupon.savings)} off).",
        ]

    # Option 2: card only
    if card.savings > best_total:
        best_total = card.savings
        best_final = max(amount - best_total, 0)
        best_coupon_pick = CouponResult(offer=None, savings=0)
        best_card_pick = card
        if card.card is None:
            best_breakdown = []
        elif card.applied_offer is not None:
            best_breakdown = [
                f"Used {card.card.card_name} ({card.card.issuer}/{card.card.network}) for {_inr(card.savings)} savings.",
                f"Card-linked benefit: {card.applied_offer.title}.",
            ]
        else:
            best_breakdown = [
                f"Used {card.card.card_name} ({card.card.issuer}/{card.card.network}) for {_inr(card.savings)} cashback/reward value.",
            ]

    # Option 3: coupon + card
    # Allowed when coupon.stackable == True OR when coupon doesn't exist.
    if coupon.offer is not None and coupon.savings > 0:
        coupon_stackable = bool(getattr(coupon.offer, "stackable", False))
        if coupon_stackable and card.card is not None and card.savings > 0:
            amount_after_coupon = max(amount - coupon.savings, 0)
            card_after = best_card_for_checkout(
                user_cards=user_cards,
                offers=offers,
                amount=amount_after_coupon,
                merchant=merchant,
                category=category,
                include_intrinsic=include_intrinsic_card,
            )
            combo_total = coupon.savings + card_after.savings
            if combo_total > best_total:
                best_total = combo_total
                best_final = max(amount - best_total, 0)
                best_coupon_pick = coupon
                best_card_pick = card_after
                combo_breakdown = [
                    f"Applied coupon {coupon.offer.title} ({_inr(coupon.savings)} off)."
                ]
                if card_after.card is not None:
                    if card_after.applied_offer is not None:
                        combo_breakdown.append(
                            f"Used {card_after.card.card_name} for {_inr(card_after.savings)} additional card savings ({card_after.applied_offer.title})."
                        )
                    else:
                        combo_breakdown.append(
                            f"Used {card_after.card.card_name} for {_inr(card_after.savings)} additional cashback/reward value."
                        )
                best_breakdown = combo_breakdown

    if best_total <= 0 and not best_breakdown:
        best_breakdown = [
            "No eligible coupon or card offer was applicable.",
        ]

    best_breakdown.append(f"Total savings {_inr(best_total)}")

    return StackResult(
        best_coupon=best_coupon_pick,
        best_card=best_card_pick,
        total_savings=int(best_total),
        final_price=int(best_final),
        breakdown=best_breakdown,
    )

