from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote_plus


def _to_int(text: str) -> Optional[int]:
    m = re.search(r"([0-9][0-9,]*)", text or "")
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except Exception:
        return None


def _parse_discount_text(text: str) -> Dict[str, int | str]:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    lower = text.lower()

    discount_type = "flat"
    discount_value = 0
    max_discount = 0
    min_spend = 0

    m_percent = re.search(r"(\d{1,2})\s*%\s*(?:off|discount|cashback)?", lower)
    m_flat = re.search(r"(?:flat|save|get|extra)?\s*(?:rs\.?|inr|₹)\s*([0-9][0-9,]*)", lower)

    if m_percent:
        discount_type = "percent"
        discount_value = int(m_percent.group(1))
    elif m_flat:
        discount_type = "flat"
        discount_value = int(m_flat.group(1).replace(",", ""))

    m_max = re.search(
        r"(?:up to|upto|max(?:imum)?\s*(?:discount)?|capped\s*at)\s*(?:rs\.?|inr|₹)?\s*([0-9][0-9,]*)",
        lower,
    )
    if m_max:
        max_discount = int(m_max.group(1).replace(",", ""))

    m_min = re.search(
        r"(?:min(?:imum)?\s*(?:order|purchase|spend)?|on\s*orders?\s*above|above)\s*(?:rs\.?|inr|₹)?\s*([0-9][0-9,]*)",
        lower,
    )
    if m_min:
        min_spend = int(m_min.group(1).replace(",", ""))

    if discount_value <= 0:
        # Safe default when the text has coupon intent but no parseable number.
        discount_type = "percent"
        discount_value = 5

    if discount_type == "flat":
        if max_discount <= 0:
            max_discount = discount_value
    elif max_discount <= 0:
        # Conservative cap for unknown percent-coupon caps.
        max_discount = 500

    return {
        "discount_type": discount_type,
        "discount_value": discount_value,
        "max_discount": max_discount,
        "min_spend": min_spend,
    }


def _collect_candidate_texts(html: str) -> List[str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    candidates: List[str] = []
    seen = set()

    selectors: Iterable[str] = (
        "h1",
        "h2",
        "h3",
        "h4",
        "a",
        "li",
        "p",
        "span",
        "div",
    )

    for tag in selectors:
        for el in soup.find_all(tag):
            t = el.get_text(" ", strip=True)
            if not t:
                continue
            t = re.sub(r"\s+", " ", t).strip()
            if len(t) < 10 or len(t) > 220:
                continue

            lower = t.lower()
            if not any(k in lower for k in ["off", "discount", "coupon", "cashback", "save", "%", "₹", "rs", "inr"]):
                continue

            key = lower
            if key in seen:
                continue
            seen.add(key)
            candidates.append(t)

            if len(candidates) >= 80:
                return candidates

    return candidates


def _scrape_site(url: str, source: str, merchant: str, category: str) -> List[Dict[str, Any]]:
    try:
        import requests

        resp = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
                )
            },
            timeout=12,
        )
        if resp.status_code != 200 or not resp.text:
            return []

        now = datetime.now(timezone.utc)
        offers: List[Dict[str, Any]] = []
        seen_titles = set()

        for text in _collect_candidate_texts(resp.text):
            parsed = _parse_discount_text(text)
            d_type = str(parsed["discount_type"])
            d_value = int(parsed["discount_value"])
            max_discount = int(parsed["max_discount"])
            min_spend = int(parsed["min_spend"])

            if d_value <= 0:
                continue

            if d_type == "percent":
                title = f"{source.upper()}_{d_value}P"
            else:
                title = f"{source.upper()}_FLAT_{d_value}"

            if title in seen_titles:
                continue
            seen_titles.add(title)

            offers.append(
                {
                    "title": title,
                    "merchant": merchant,
                    "category": category,
                    "offer_type": "coupon",
                    "discount_type": d_type,
                    "discount_value": d_value,
                    "max_discount": max_discount,
                    "min_spend": min_spend,
                    "card_issuer": None,
                    "card_network": None,
                    "stackable": True,
                    "valid_from": now - timedelta(days=1),
                    "valid_to": now + timedelta(days=5),
                    "offer_metadata": {
                        "source": source,
                        "url": url,
                        "text": text[:180],
                    },
                }
            )

            if len(offers) >= 8:
                break

        return offers
    except Exception:
        return []


def scrape_coupondunia(merchant: str, category: str) -> List[Dict[str, Any]]:
    m = (merchant or "").strip().lower()
    if not m:
        return []
    slug = quote_plus(m)
    urls = [
        f"https://www.coupondunia.in/{slug}-coupons",
        f"https://www.coupondunia.in/search?q={slug}",
    ]

    offers: List[Dict[str, Any]] = []
    for u in urls:
        offers.extend(_scrape_site(u, "coupondunia", merchant, category))
        if offers:
            break
    return offers


def scrape_grabon(merchant: str, category: str) -> List[Dict[str, Any]]:
    m = (merchant or "").strip().lower()
    if not m:
        return []
    slug = quote_plus(m)
    urls = [
        f"https://www.grabon.in/{slug}-coupons/",
        f"https://www.grabon.in/search/?keyword={slug}",
    ]

    offers: List[Dict[str, Any]] = []
    for u in urls:
        offers.extend(_scrape_site(u, "grabon", merchant, category))
        if offers:
            break
    return offers


def scrape_grabcoupon(merchant: str, category: str) -> List[Dict[str, Any]]:
    m = (merchant or "").strip().lower()
    if not m:
        return []
    slug = quote_plus(m)
    urls = [
        f"https://grabcoupon.in/{slug}-coupons/",
        f"https://grabcoupon.in/?s={slug}",
    ]

    offers: List[Dict[str, Any]] = []
    for u in urls:
        offers.extend(_scrape_site(u, "grabcoupon", merchant, category))
        if offers:
            break
    return offers


def scrape_real_coupons(merchant: str, category: str) -> List[Dict[str, Any]]:
    """
    Aggregate coupons from CouponDunia, GrabOn, and GrabCoupon.
    Never raises and always returns a list.
    """

    try:
        all_offers: List[Dict[str, Any]] = []

        for fn in (scrape_coupondunia, scrape_grabon, scrape_grabcoupon):
            try:
                all_offers.extend(fn(merchant, category))
            except Exception:
                # Isolate source failures to keep the pipeline alive.
                continue

        if not all_offers:
            return []

        # De-duplicate by title + discount shape.
        deduped: List[Dict[str, Any]] = []
        seen = set()
        for o in all_offers:
            key = (
                str(o.get("title") or "").strip().lower(),
                str(o.get("discount_type") or "").strip().lower(),
                int(o.get("discount_value") or 0),
                int(o.get("max_discount") or 0),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(o)

        return deduped
    except Exception:
        return []
