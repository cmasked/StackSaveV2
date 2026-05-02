from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


async def scrape_ebay_offers(product_url: str) -> List[Dict[str, Any]]:
    """
    Dynamic scraper (Playwright).
    Returns Offer-shaped dicts (not DB objects).

    Rules:
    - Must never raise (returns [] on any failure)
    - Lightweight selectors only (no heavy anti-bot)
    """

    try:
        from playwright.async_api import async_playwright  # local import to keep optional dependency

        offers: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(product_url, wait_until="domcontentloaded", timeout=15000)

            title = ""
            for sel in ["h1", "#itemTitle"]:
                el = await page.query_selector(sel)
                if el:
                    title = (await el.inner_text()) or ""
                    title = re.sub(r"\s+", " ", title).strip()
                    if title:
                        break

            # Price selectors vary heavily. We attempt multiple.
            def _parse_money(text: str) -> float | None:
                if not text:
                    return None
                m = re.search(r"([0-9][0-9,]*\.?[0-9]*)", text.replace(",", ""))
                if not m:
                    return None
                try:
                    return float(m.group(1))
                except Exception:
                    return None

            price_text = ""
            original_text = ""
            for sel in ["#prcIsum", "[itemprop='price']", ".x-price-primary span"]:
                el = await page.query_selector(sel)
                if el:
                    price_text = (await el.inner_text()) or ""
                    if price_text:
                        break
            for sel in ["#orgPrc", ".x-price-approx__originalPrice", ".x-strike-through-price"]:
                el = await page.query_selector(sel)
                if el:
                    original_text = (await el.inner_text()) or ""
                    if original_text:
                        break

            await browser.close()

        price = _parse_money(price_text)
        original = _parse_money(original_text)

        discount_percent = None
        if price and original and original > price:
            discount_percent = int(round(((original - price) / original) * 100))

        # Fallback: try reading percent from title if present
        if discount_percent is None:
            m = re.search(r"(\d{1,2})%\s*off", (title or "").lower())
            if m:
                discount_percent = int(m.group(1))

        if discount_percent is None or discount_percent <= 0:
            return []

        offers.append(
            {
                "title": f"EBAY_DEAL_{discount_percent}P",
                "merchant": "eBay",
                "category": "shopping",
                "offer_type": "coupon",
                "discount_type": "percent",
                "discount_value": discount_percent,
                "max_discount": 500,  # safe default cap
                "min_spend": 0,
                "card_issuer": None,
                "card_network": None,
                "stackable": True,
                "valid_from": now - timedelta(days=1),
                "valid_to": now + timedelta(days=7),
                "offer_metadata": {"source": "scrape", "url": product_url, "title": title},
            }
        )

        return offers
    except Exception:
        return []

