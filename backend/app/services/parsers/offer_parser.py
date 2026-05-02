from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.services.models.offer_schema import ScrapedOffer


CONFIDENCE_API = 1.0
CONFIDENCE_EXACT_DOM = 0.9
CONFIDENCE_SECTION = 0.7
CONFIDENCE_REGEX = 0.5


ISSUER_PATTERNS = [
    ("hdfc", "HDFC"),
    ("icici", "ICICI"),
    ("sbi", "SBI"),
    ("axis", "AXIS"),
    ("kotak", "KOTAK"),
    ("idfc", "IDFC"),
    ("amex", "AMEX"),
    ("yes bank", "YES"),
    ("indusind", "INDUSIND"),
]


def _safe_int(value: str) -> Optional[int]:
    try:
        return int(str(value).replace(",", "").strip())
    except Exception:
        return None


def _issuer(raw: str) -> Optional[str]:
    text = (raw or "").lower()
    for token, issuer in ISSUER_PATTERNS:
        if token in text:
            return issuer
    return None


def _network(raw: str) -> Optional[str]:
    text = (raw or "").lower()
    if "mastercard" in text or "master card" in text:
        return "MasterCard"
    if "visa" in text:
        return "VISA"
    if "rupay" in text:
        return "RuPay"
    if "amex" in text or "american express" in text:
        return "AMEX"
    return None


def _card_type(raw: str) -> Optional[str]:
    text = (raw or "").lower()
    if "credit" in text:
        return "credit"
    if "debit" in text:
        return "debit"
    return None


def _discount(raw: str) -> tuple[str, int]:
    text = (raw or "").lower()
    m_pct = re.search(r"(\d{1,2})\s*%\s*(?:off|discount|cashback|instant)?", text)
    if m_pct:
        return "percent", int(m_pct.group(1))

    # Flat amounts should be tied to explicit offer cues, not arbitrary prices.
    m_flat = re.search(
        r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]{1,8})\s*(?:off|discount|cashback|instant|save)"
        r"|(?:off|discount|cashback|instant|save)\s*(?:of\s*)?(?:₹|rs\.?|inr)\s*([0-9][0-9,]{1,8})",
        text,
    )
    if m_flat:
        val = m_flat.group(1) or m_flat.group(2)
        return "flat", int(val.replace(",", ""))

    return "flat", 0


def _max_discount(raw: str, discount_type: str, discount_value: int) -> int:
    text = (raw or "").lower()
    m = re.search(
        r"(?:up to|upto|max(?:imum)?\s*(?:discount)?|capped\s*at)\s*(?:₹|rs\.?|inr)?\s*([0-9][0-9,]{1,8})",
        text,
    )
    if m:
        parsed = _safe_int(m.group(1))
        if parsed:
            return parsed

    if discount_type == "flat":
        return max(discount_value, 0)
    return 500


def _min_spend(raw: str) -> int:
    text = (raw or "").lower()
    m = re.search(
        r"(?:min(?:imum)?\s*(?:order|purchase|spend|transaction)?|on\s*(?:orders?|transactions?)\s*(?:above|of)|above)\s*(?:₹|rs\.?|inr)?\s*([0-9][0-9,]{1,8})",
        text,
    )
    if not m:
        return 0

    parsed = _safe_int(m.group(1))
    return parsed or 0


def parse_offer_text(
    *,
    raw_text: str,
    source_site: str,
    source_url: str,
    merchant: str,
    product_id: str,
    confidence: float,
) -> Optional[ScrapedOffer]:
    text = re.sub(r"\s+", " ", (raw_text or "")).strip()
    if len(text) < 8:
        return None

    # For very long blocks, isolate a likely offer sentence to avoid parsing product prices as offers.
    if len(text) > 280:
        m_offer = re.search(
            r"((?:flipkart\s+)?(?:axis|sbi|hdfc|icici|kotak|idfc|yes|indusind)[^.]{0,140}?"
            r"(?:\d{1,2}%\s*(?:off|cashback|discount)|(?:₹|rs\.?|inr)\s*[0-9][0-9,]{1,8}\s*(?:off|cashback|discount)))",
            text,
            flags=re.IGNORECASE,
        )
        if m_offer:
            text = re.sub(r"\s+", " ", m_offer.group(1)).strip()
        else:
            return None

    lower = text.lower()
    if not any(
        k in lower
        for k in ["offer", "bank", "cashback", "coupon", "emi", "card", "discount", "instant", "reward", "points", "upi", "wallet", "off"]
    ):
        return None

    discount_type, discount_value = _discount(text)
    if discount_value <= 0:
        return None

    issuer = _issuer(text)
    network = _network(text)
    card_type = _card_type(text)
    emi_only = "emi" in lower
    tenure_months = None
    m_tenure = re.search(r"(\d{1,2})\s*(?:months?|mo)\b", lower)
    if m_tenure:
        tenure_months = int(m_tenure.group(1))

    promo_code_required = any(k in lower for k in ["use code", "coupon code", "promo code"])

    if any(k in lower for k in ["coupon", "apply coupon", "promo code"]):
        offer_bucket = "coupon"
        offer_type = "instant_discount"
        stackable = True
    elif any(k in lower for k in ["reward", "points", "5x", "10x", "milestone"]):
        offer_bucket = "rewards_offer"
        offer_type = "points"
        stackable = False
    elif any(k in lower for k in ["upi", "wallet", "amazon pay", "paytm", "phonepe", "gpay"]):
        offer_bucket = "payment_offer"
        offer_type = "cashback"
        stackable = False
    else:
        offer_bucket = "card_offer"
        offer_type = "emi_discount" if emi_only else "cashback"
        stackable = False

    max_discount = _max_discount(text, discount_type, discount_value)
    min_spend = _min_spend(text)

    now = datetime.now(timezone.utc)

    return ScrapedOffer(
        source_site=source_site,
        source_url=source_url,
        merchant=merchant,
        product_id=product_id,
        offer_bucket=offer_bucket,
        offer_type=offer_type,
        discount_type=discount_type,
        discount_value=discount_value,
        max_discount=max_discount,
        min_spend=min_spend,
        issuer=issuer,
        network=network,
        card_type=card_type,
        emi_only=emi_only,
        tenure_months=tenure_months,
        promo_code_required=promo_code_required,
        stackable=stackable,
        valid_from=now,
        valid_to=now + timedelta(days=3),
        constraints_text=text,
        raw_text=text,
        parse_confidence=float(confidence),
    )
