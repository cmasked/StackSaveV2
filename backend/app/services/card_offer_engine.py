from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

from app.models.user_card import UserCard


@dataclass(frozen=True)
class CardKnowledgeBonus:
    extra_percent: Decimal
    reason: str


def knowledge_layer_bonus(
    *,
    card: UserCard,
    merchant: str,
    category: str,
    now: Optional[datetime] = None,
) -> CardKnowledgeBonus:
    """
    Step 3 (knowledge layer): deterministic, hand-modeled issuer/category perks.
    This is NOT scraping or API-based; it's a local rules layer.
    """

    issuer = (card.issuer or "").strip().lower()
    m = (merchant or "").strip().lower()
    c = (category or "").strip().lower()

    # Default no bonus.
    bonus = Decimal("0")
    reason = ""

    # Examples requested by user:
    if issuer == "hdfc" and c == "shopping":
        bonus = Decimal("5")
        reason = "HDFC shopping bonus (knowledge layer)"
    elif issuer == "sbi" and c == "food":
        # Weekend rule if date provided; otherwise apply small deterministic bonus.
        if now is not None:
            # Python weekday: Mon=0 ... Sun=6
            if now.weekday() in {5, 6}:
                bonus = Decimal("10")
                reason = "SBI food weekend bonus (knowledge layer)"
            else:
                bonus = Decimal("3")
                reason = "SBI food weekday bonus (knowledge layer)"
        else:
            bonus = Decimal("3")
            reason = "SBI food bonus (knowledge layer)"
    elif issuer == "icici" and c == "travel":
        bonus = Decimal("4")
        reason = "ICICI travel benefit (knowledge layer)"

    # Merchant-specific nudges (optional, simple)
    if bonus == 0 and issuer == "hdfc" and m in {"amazon", "flipkart", "ebay"}:
        bonus = Decimal("2")
        reason = "HDFC online merchant bonus (knowledge layer)"

    return CardKnowledgeBonus(extra_percent=bonus, reason=reason)

