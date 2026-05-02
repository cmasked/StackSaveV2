from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


def fetch_api_coupons(merchant: str, category: str) -> List[Dict[str, Any]]:
    """
    Mock coupon API integration layer.
    Returns Offer-shaped dicts.

    Later: replace internals with real affiliate/coupon APIs.
    """

    try:
        now = datetime.now(timezone.utc)
        m = (merchant or "").lower()
        c = (category or "").lower()

        offers: List[Dict[str, Any]] = []

        if m in {"amazon", "amazon.in"} and c == "shopping":
            offers.append(
                {
                    "title": "API_AMZ_5P",
                    "merchant": "Amazon",
                    "category": "shopping",
                    "offer_type": "coupon",
                    "discount_type": "percent",
                    "discount_value": 5,
                    "max_discount": 300,
                    "min_spend": 1500,
                    "card_issuer": None,
                    "card_network": None,
                    "stackable": True,
                    "valid_from": now - timedelta(days=1),
                    "valid_to": now + timedelta(days=2),
                    "offer_metadata": {"source": "api_mock"},
                }
            )

        if m == "flipkart" and c == "shopping":
            offers.append(
                {
                    "title": "API_FK_FLAT150",
                    "merchant": "Flipkart",
                    "category": "shopping",
                    "offer_type": "coupon",
                    "discount_type": "flat",
                    "discount_value": 150,
                    "max_discount": 150,
                    "min_spend": 999,
                    "card_issuer": None,
                    "card_network": None,
                    "stackable": True,
                    "valid_from": now - timedelta(days=1),
                    "valid_to": now + timedelta(days=2),
                    "offer_metadata": {"source": "api_mock"},
                }
            )

        if m in {"ebay", "eBay".lower()} and c == "shopping":
            offers.append(
                {
                    "title": "API_EBAY_7P",
                    "merchant": "eBay",
                    "category": "shopping",
                    "offer_type": "coupon",
                    "discount_type": "percent",
                    "discount_value": 7,
                    "max_discount": 250,
                    "min_spend": 0,
                    "card_issuer": None,
                    "card_network": None,
                    "stackable": True,
                    "valid_from": now - timedelta(days=1),
                    "valid_to": now + timedelta(days=2),
                    "offer_metadata": {"source": "api_mock"},
                }
            )

        return offers
    except Exception:
        return []

