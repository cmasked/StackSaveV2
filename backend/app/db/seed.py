from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.db.database import get_session_local, init_db
from app.models.merchant import Merchant
from app.models.offer import Offer
from app.models.user_card import UserCard


def seed() -> None:
    init_db(force=False)
    SessionLocal = get_session_local()   # ✅ FIX
    db = SessionLocal()                  # ✅ FIX

    try:
        now = datetime.now(timezone.utc)
        valid_from = now - timedelta(days=1)
        valid_to = now + timedelta(days=30)

        # Merchants
        merchants = [
            {"name": "Flipkart", "domain": "flipkart.com", "category": "shopping"},
            {"name": "Swiggy", "domain": "swiggy.com", "category": "food"},
            {"name": "MakeMyTrip", "domain": "makemytrip.com", "category": "travel"},
        ]
        for m in merchants:
            existing = db.query(Merchant).filter(Merchant.domain == m["domain"]).first()
            if existing:
                continue
            db.add(Merchant(**m))

        # User cards (minimal set for Step 1 testing)
        user_cards = [
            {
                "user_id": 1,
                "card_name": "HDFC Millennia",
                "issuer": "HDFC",
                "network": "VISA",
                "base_cashback": "1.00",
                "reward_rate": "5.00",
                "category": {"shopping": "bonus", "food": "standard"},
            },
            {
                "user_id": 1,
                "card_name": "SBI Prime",
                "issuer": "SBI",
                "network": "MasterCard",
                "base_cashback": "2.00",
                "reward_rate": "3.00",
                "category": {"food": "bonus", "travel": "standard"},
            },
            {
                "user_id": 2,
                "card_name": "ICICI Platinum",
                "issuer": "ICICI",
                "network": "VISA",
                "base_cashback": "1.50",
                "reward_rate": "4.00",
                "category": {"travel": "bonus"},
            },
            {
                "user_id": 2,
                "card_name": "Axis Atlas",
                "issuer": "Axis",
                "network": "RuPay",
                "base_cashback": "1.00",
                "reward_rate": "2.00",
                "category": {"shopping": "standard"},
            },
        ]
        for c in user_cards:
            existing = (
                db.query(UserCard)
                .filter(UserCard.user_id == c["user_id"], UserCard.card_name == c["card_name"])
                .first()
            )
            if existing:
                continue
            db.add(UserCard(**c))

        # Offers (10 total: coupons + card offers)
        offers = [
            # Flipkart / shopping
            {
                "title": "SAVE200",
                "merchant": "Flipkart",
                "category": "shopping",
                "offer_type": "coupon",
                "discount_type": "flat",
                "discount_value": 200,
                "max_discount": 200,
                "min_spend": 1000,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "FLAT500",
                "merchant": "Flipkart",
                "category": "shopping",
                "offer_type": "coupon",
                "discount_type": "flat",
                "discount_value": 500,
                "max_discount": 500,
                "min_spend": 3000,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "PERCENT10",
                "merchant": "Flipkart",
                "category": "shopping",
                "offer_type": "coupon",
                "discount_type": "percent",
                "discount_value": 10,
                "max_discount": 300,
                "min_spend": 1500,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "HDFC-VISA-CB250",
                "merchant": "Flipkart",
                "category": "shopping",
                "offer_type": "cashback",
                "discount_type": "percent",
                "discount_value": 5,
                "max_discount": 250,
                "min_spend": 2000,
                "card_issuer": "HDFC",
                "card_network": "VISA",
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            # Swiggy / food
            {
                "title": "SWIGGYBITE100",
                "merchant": "Swiggy",
                "category": "food",
                "offer_type": "coupon",
                "discount_type": "flat",
                "discount_value": 100,
                "max_discount": 100,
                "min_spend": 500,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "SWIGGY10P",
                "merchant": "Swiggy",
                "category": "food",
                "offer_type": "coupon",
                "discount_type": "percent",
                "discount_value": 10,
                "max_discount": 150,
                "min_spend": 500,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "SBI-MC-CB200",
                "merchant": "Swiggy",
                "category": "food",
                "offer_type": "cashback",
                "discount_type": "percent",
                "discount_value": 4,
                "max_discount": 200,
                "min_spend": 1000,
                "card_issuer": "SBI",
                "card_network": "MasterCard",
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            # MakeMyTrip / travel
            {
                "title": "MMD500",
                "merchant": "MakeMyTrip",
                "category": "travel",
                "offer_type": "coupon",
                "discount_type": "flat",
                "discount_value": 500,
                "max_discount": 500,
                "min_spend": 8000,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "MMT8P",
                "merchant": "MakeMyTrip",
                "category": "travel",
                "offer_type": "coupon",
                "discount_type": "percent",
                "discount_value": 8,
                "max_discount": 600,
                "min_spend": 4000,
                "card_issuer": None,
                "card_network": None,
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
            {
                "title": "ICICI-VISA-EMI600",
                "merchant": "MakeMyTrip",
                "category": "travel",
                "offer_type": "emi",
                "discount_type": "flat",
                "discount_value": 600,
                "max_discount": 600,
                "min_spend": 15000,
                "card_issuer": "ICICI",
                "card_network": "VISA",
                "stackable": False,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "offer_metadata": {},
            },
        ]

        for o in offers:
            existing = (
                db.query(Offer)
                .filter(
                    Offer.title == o["title"],
                    Offer.merchant == o["merchant"],
                    Offer.category == o["category"],
                )
                .first()
            )
            if existing:
                continue
            db.add(Offer(**o))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()

