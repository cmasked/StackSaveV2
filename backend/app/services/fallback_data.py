from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


def fallback_offers(merchant: str, category: str) -> List[Dict[str, Any]]:
    """
    # HARDCODED FALLBACK
    Guaranteed offers used when scraping / API layers return nothing.
    """

    now = datetime.now(timezone.utc)
    m = (merchant or "").lower()
    c = (category or "").lower()

    def _base(merchant_name: str) -> Dict[str, Any]:
        return {
            "merchant": merchant_name,
            "category": category,
            "offer_type": "coupon",
            "discount_type": "percent",
            "discount_value": 3,
            "max_discount": 200,
            "min_spend": 0,
            "card_issuer": None,
            "card_network": None,
            "stackable": True,
            "valid_from": now - timedelta(days=1),
            "valid_to": now + timedelta(days=30),
            "offer_metadata": {"source": "fallback"},
        }

    if c != "shopping":
        return []

    if m == "amazon":
        return [{"title": "FALLBACK_AMZ_3P", **_base("Amazon")}]
    if m == "flipkart":
        return [{"title": "FALLBACK_FK_3P", **_base("Flipkart")}]
    if m == "ebay":
        return [{"title": "FALLBACK_EBAY_3P", **_base("eBay")}]

    return []

