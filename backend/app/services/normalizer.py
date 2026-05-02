from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, Iterable, List, Optional


@dataclass(frozen=True)
class NormalizedOffer:
    id: int
    title: str
    merchant: str
    category: str
    offer_type: str
    discount_type: str
    discount_value: int
    max_discount: int
    min_spend: int
    card_issuer: Optional[str]
    card_network: Optional[str]
    stackable: bool
    valid_from: datetime
    valid_to: datetime
    offer_metadata: Dict[str, Any]


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)

    text = str(value).strip()
    if not text:
        return default

    text = text.replace(",", "")
    m = re.search(r"-?\d+", text)
    if not m:
        return default
    try:
        return int(m.group(0))
    except Exception:
        return default


def _safe_datetime(value: Any, default_dt: datetime) -> datetime:
    if value is None:
        return default_dt
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return default_dt
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            return default_dt

    if getattr(dt, "tzinfo", None) is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _infer_discount_fields(title: str, discount_type: str, discount_value: int) -> tuple[str, int]:
    d_type = (discount_type or "").strip().lower()
    d_value = int(discount_value or 0)

    if d_type in {"percent", "flat"} and d_value > 0:
        return d_type, d_value

    title_lower = (title or "").lower()

    m_percent = re.search(r"(\d{1,2})\s*%\s*(?:off|discount|cashback)?", title_lower)
    if m_percent:
        return "percent", int(m_percent.group(1))

    m_flat = re.search(r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*)", title_lower)
    if m_flat:
        return "flat", int(m_flat.group(1).replace(",", ""))

    if d_value > 0:
        return "flat", d_value

    return "percent", 5


def normalize_offers(raw_offers: Iterable[Any]) -> List[NormalizedOffer]:
    """
    Convert any incoming offer representation (dicts, SQLAlchemy Offer rows, etc.)
    into a unified in-memory object with attribute access expected by engines.
    """

    now = datetime.now(timezone.utc)
    norm: List[NormalizedOffer] = []
    next_id = 1

    for o in raw_offers:
        # SQLAlchemy Offer row or dataclass-like object
        if not isinstance(o, dict):
            title = str(getattr(o, "title", "") or "").strip() or f"AUTO_OFFER_{next_id}"
            merchant = str(getattr(o, "merchant", "") or "").strip() or "Generic"
            category = str(getattr(o, "category", "") or "").strip().lower() or "generic"
            offer_type = str(getattr(o, "offer_type", "") or "coupon").strip().lower() or "coupon"
            raw_discount_type = str(getattr(o, "discount_type", "") or "").strip().lower()
            raw_discount_value = _safe_int(getattr(o, "discount_value", 0), 0)
            discount_type, discount_value = _infer_discount_fields(title, raw_discount_type, raw_discount_value)
            max_discount = _safe_int(getattr(o, "max_discount", 0), 0)
            min_spend = _safe_int(getattr(o, "min_spend", 0), 0)
            card_issuer = getattr(o, "card_issuer", None)
            card_network = getattr(o, "card_network", None)
            stackable = bool(getattr(o, "stackable", False))
            valid_from = _safe_datetime(getattr(o, "valid_from", None), now - timedelta(days=365))
            valid_to = _safe_datetime(getattr(o, "valid_to", None), now + timedelta(days=365))
            offer_metadata = getattr(o, "offer_metadata", None) or {}

            if max_discount <= 0:
                max_discount = discount_value if discount_type == "flat" else 500
            min_spend = max(min_spend, 0)
            if discount_value <= 0:
                discount_type = "percent"
                discount_value = 5
                if max_discount <= 0:
                    max_discount = 500

            norm.append(
                NormalizedOffer(
                    id=int(getattr(o, "id", 0) or next_id),
                    title=title,
                    merchant=merchant,
                    category=category,
                    offer_type=offer_type,
                    discount_type=discount_type,
                    discount_value=discount_value,
                    max_discount=max_discount,
                    min_spend=min_spend,
                    card_issuer=card_issuer,
                    card_network=card_network,
                    stackable=stackable,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    offer_metadata=dict(offer_metadata) if isinstance(offer_metadata, dict) else {},
                )
            )
            next_id += 1
            continue

        # dict input
        title = str(o.get("title") or "").strip() or f"AUTO_OFFER_{next_id}"
        merchant = str(o.get("merchant") or "").strip() or "Generic"
        category = str(o.get("category") or "").strip().lower() or "generic"
        offer_type = str(o.get("offer_type") or "coupon").strip().lower() or "coupon"
        raw_discount_type = str(o.get("discount_type") or "").strip().lower()
        raw_discount_value = _safe_int(o.get("discount_value"), 0)
        discount_type, discount_value = _infer_discount_fields(title, raw_discount_type, raw_discount_value)
        max_discount = _safe_int(o.get("max_discount"), 0)
        min_spend = _safe_int(o.get("min_spend"), 0)
        card_issuer = o.get("card_issuer")
        card_network = o.get("card_network")
        stackable = bool(o.get("stackable") if o.get("stackable") is not None else False)
        valid_from = _safe_datetime(o.get("valid_from"), now - timedelta(days=365))
        valid_to = _safe_datetime(o.get("valid_to"), now + timedelta(days=365))
        offer_metadata = o.get("offer_metadata") or o.get("metadata") or {}

        if max_discount <= 0:
            max_discount = discount_value if discount_type == "flat" else 500
        min_spend = max(min_spend, 0)
        if discount_value <= 0:
            discount_type = "percent"
            discount_value = 5
            if max_discount <= 0:
                max_discount = 500

        norm.append(
            NormalizedOffer(
                id=next_id,
                title=title,
                merchant=merchant,
                category=category,
                offer_type=offer_type,
                discount_type=discount_type,
                discount_value=discount_value,
                max_discount=max_discount,
                min_spend=min_spend,
                card_issuer=card_issuer,
                card_network=card_network,
                stackable=stackable,
                valid_from=valid_from,
                valid_to=valid_to,
                offer_metadata=dict(offer_metadata) if isinstance(offer_metadata, dict) else {},
            )
        )
        next_id += 1

    return norm

