from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.services.models.offer_schema import ProductData
from app.services.parsers.offer_parser import (
    CONFIDENCE_API,
    CONFIDENCE_EXACT_DOM,
    CONFIDENCE_REGEX,
    CONFIDENCE_SECTION,
    parse_offer_text,
)


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def _safe_int(value: str) -> Optional[int]:
    try:
        return int(str(value).replace(",", "").strip())
    except Exception:
        return None


def _extract_product_id(url: str) -> str:
    m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{8,12})", url, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return "unknown"


def _extract_price_candidates_from_html(html: str) -> tuple[Optional[int], Optional[int], Optional[int]]:
    current = None
    mrp = None
    deal = None

    patterns_current = [
        r'"priceAmount"\s*:\s*"?([0-9]{3,8})"?',
        r'id="priceblock_ourprice"[^>]*>\s*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
        r'id="priceblock_dealprice"[^>]*>\s*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
    ]
    for p in patterns_current:
        m = re.search(p, html, flags=re.IGNORECASE)
        if not m:
            continue
        v = _safe_int(m.group(1))
        if v:
            current = v
            break

    m_mrp = re.search(
        r'(?:M\.R\.P\.|MRP|List Price)[^0-9₹]*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
        html,
        flags=re.IGNORECASE,
    )
    if m_mrp:
        mrp = _safe_int(m_mrp.group(1))

    m_deal = re.search(
        r'(?:Deal Price|Lightning Deal)[^0-9₹]*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
        html,
        flags=re.IGNORECASE,
    )
    if m_deal:
        deal = _safe_int(m_deal.group(1))

    return current, mrp, deal


def _fast_layer_product_data(url: str) -> ProductData:
    title = ""
    current = None
    mrp = None
    deal = None

    try:
        import requests
        from bs4 import BeautifulSoup

        resp = requests.get(
            url,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"},
            timeout=12,
        )
        if resp.status_code == 200 and resp.text:
            soup = BeautifulSoup(resp.text, "html.parser")
            h = soup.select_one("#productTitle") or soup.select_one("h1")
            if h:
                title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip()
            current, mrp, deal = _extract_price_candidates_from_html(resp.text)
    except Exception:
        pass

    return ProductData(
        source_site="amazon",
        source_url=url,
        merchant="Amazon",
        product_id=_extract_product_id(url),
        title=title,
        current_price=current,
        mrp_price=mrp,
        deal_price=deal,
    )


async def _click_expandables(page) -> None:
    labels = [
        "Bank Offers",
        "No Cost EMI",
        "Partner Offers",
        "View all offers",
        "See more",
        "Offers",
        "Coupons",
        "Payment Offers",
    ]
    selectors = [
        "text=Bank Offers",
        "text=No Cost EMI",
        "text=Partner Offers",
        "text=View all offers",
        "text=See more",
        "#offersDisplayFeatureTextContainer",
        "#quickPromoBucketContent",
        "#couponTextpctch",
    ]

    for label in labels:
        try:
            loc = page.get_by_text(label, exact=False)
            count = await loc.count()
            if count > 0:
                await loc.first.click(timeout=1200)
                await page.wait_for_timeout(250)
        except Exception:
            continue

    for sel in selectors:
        try:
            loc = page.locator(sel)
            count = await loc.count()
            if count > 0:
                await loc.first.click(timeout=1200)
                await page.wait_for_timeout(250)
        except Exception:
            continue


def _extract_offer_like_lines(text: str) -> List[str]:
    lines: List[str] = []
    seen = set()
    chunks = re.split(r"\n|\.|\||•", text or "")
    for c in chunks:
        t = re.sub(r"\s+", " ", c).strip()
        if len(t) < 12 or len(t) > 240:
            continue
        low = t.lower()
        if not any(k in low for k in ["offer", "off", "cashback", "coupon", "emi", "reward", "bank"]):
            continue
        if t in seen:
            continue
        seen.add(t)
        lines.append(t)
        if len(lines) >= 160:
            break
    return lines


async def scrape_amazon_page_data(url: str) -> Dict[str, Any]:
    """
    Two-layer Amazon scraper:
    - Fast layer (requests+BS4): title + price block
    - Browser layer (Playwright): coupons, bank/payment/reward offers, hidden sections, network offers

    Never raises. Returns:
    {
      "product_data": {...},
      "offers": [strict schema dicts]
    }
    """

    product = _fast_layer_product_data(url)
    structured_offers: List[dict] = []
    seen = set()

    try:
        from playwright.async_api import async_playwright

        network_texts: List[str] = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=DEFAULT_USER_AGENT)
            page = await context.new_page()

            async def _on_response(response):
                try:
                    ct = (response.headers.get("content-type") or "").lower()
                    if "json" not in ct:
                        return
                    resp_url = (response.url or "").lower()
                    if not any(k in resp_url for k in ["offer", "promot", "discount", "coupon"]):
                        return
                    payload = await response.text()
                    if payload:
                        network_texts.append(payload[:5000])
                except Exception:
                    return

            page.on("response", _on_response)

            await page.goto(url, wait_until="networkidle", timeout=25000)
            await _click_expandables(page)

            # Structured selectors first.
            selector_groups = [
                "#quickPromoBucketContent li",
                "#offersDisplayFeatureTextContainer li",
                "#itembox-InstantBankDiscount li",
                "#itembox-NoCostEMI li",
                "#itembox-Cashback li",
                "#itembox-PartnerOffers li",
                "#couponTextpctch",
                "[data-a-expander-name*='offers'] li",
                "[id*='offer'] li",
            ]

            for sel in selector_groups:
                try:
                    loc = page.locator(sel)
                    cnt = await loc.count()
                    for i in range(min(cnt, 40)):
                        t = await loc.nth(i).inner_text()
                        parsed = parse_offer_text(
                            raw_text=t,
                            source_site="amazon",
                            source_url=url,
                            merchant="Amazon",
                            product_id=product.product_id,
                            confidence=CONFIDENCE_EXACT_DOM,
                        )
                        if not parsed:
                            continue
                        key = (
                            parsed.raw_text.lower(),
                            parsed.offer_bucket,
                            parsed.discount_type,
                            parsed.discount_value,
                            parsed.issuer,
                            parsed.network,
                        )
                        if key in seen:
                            continue
                        seen.add(key)
                        structured_offers.append(parsed.to_json_dict())
                except Exception:
                    continue

            # Section text fallback.
            section_selectors = [
                "#quickPromoBucketContent",
                "#offersDisplayFeatureTextContainer",
                "#apf-desktop-feature",
                "#all-offers-display",
            ]
            section_text = ""
            for sel in section_selectors:
                try:
                    loc = page.locator(sel)
                    if await loc.count() > 0:
                        section_text += "\n" + (await loc.first.inner_text())
                except Exception:
                    continue

            for line in _extract_offer_like_lines(section_text):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="amazon",
                    source_url=url,
                    merchant="Amazon",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_SECTION,
                )
                if not parsed:
                    continue
                key = (
                    parsed.raw_text.lower(),
                    parsed.offer_bucket,
                    parsed.discount_type,
                    parsed.discount_value,
                    parsed.issuer,
                    parsed.network,
                )
                if key in seen:
                    continue
                seen.add(key)
                structured_offers.append(parsed.to_json_dict())

            # Full DOM fallback.
            dom_text = await page.content()
            for line in _extract_offer_like_lines(dom_text):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="amazon",
                    source_url=url,
                    merchant="Amazon",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_REGEX,
                )
                if not parsed:
                    continue
                key = (
                    parsed.raw_text.lower(),
                    parsed.offer_bucket,
                    parsed.discount_type,
                    parsed.discount_value,
                    parsed.issuer,
                    parsed.network,
                )
                if key in seen:
                    continue
                seen.add(key)
                structured_offers.append(parsed.to_json_dict())

            await context.close()
            await browser.close()

        # High-confidence API/network extraction.
        for raw in network_texts:
            for line in _extract_offer_like_lines(raw):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="amazon",
                    source_url=url,
                    merchant="Amazon",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_API,
                )
                if not parsed:
                    continue
                key = (
                    parsed.raw_text.lower(),
                    parsed.offer_bucket,
                    parsed.discount_type,
                    parsed.discount_value,
                    parsed.issuer,
                    parsed.network,
                )
                if key in seen:
                    continue
                seen.add(key)
                structured_offers.append(parsed.to_json_dict())
    except Exception:
        # Keep fast layer data even if browser layer fails.
        pass

    return {
        "product_data": product.to_json_dict(),
        "offers": structured_offers,
    }


def scrape_amazon_deals() -> List[Dict[str, Any]]:
    """
    Backward-compatible helper used by older code paths.
    It now calls the new Amazon page-data scraper for the deals page.
    """
    try:
        data = asyncio.run(scrape_amazon_page_data("https://www.amazon.in/deals"))
        out: List[Dict[str, Any]] = []
        for o in data.get("offers", []):
            from app.services.models.offer_schema import ScrapedOffer

            parsed = ScrapedOffer(
                source_site=o.get("source_site", "amazon"),
                source_url=o.get("source_url", "https://www.amazon.in/deals"),
                merchant=o.get("merchant", "Amazon"),
                product_id=o.get("product_id", "unknown"),
                offer_bucket=o.get("offer_bucket", "coupon"),
                offer_type=o.get("offer_type", "instant_discount"),
                discount_type=o.get("discount_type", "flat"),
                discount_value=int(o.get("discount_value") or 0),
                max_discount=int(o.get("max_discount") or 0),
                min_spend=int(o.get("min_spend") or 0),
                issuer=o.get("issuer"),
                network=o.get("network"),
                card_type=o.get("card_type"),
                emi_only=bool(o.get("emi_only")),
                tenure_months=o.get("tenure_months"),
                promo_code_required=bool(o.get("promo_code_required")),
                stackable=bool(o.get("stackable")),
                constraints_text=o.get("constraints_text", ""),
                raw_text=o.get("raw_text", ""),
                parse_confidence=float(o.get("parse_confidence") or 0.5),
            )
            out.append(parsed.to_offer_dict(category="shopping"))
        return out
    except Exception:
        return []

