from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional

from app.services.models.offer_schema import ProductData, ScrapedOffer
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
    m = re.search(r"pid=([A-Z0-9]+)", url, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return "unknown"


def _extract_price(html: str, page_text: str) -> Optional[int]:
    patterns = [
        r'"sellingPrice"\s*:\s*\{\s*"amount"\s*:\s*([0-9]{3,8})',
        r'"finalPrice"\s*:\s*\{\s*"amount"\s*:\s*([0-9]{3,8})',
        r'"price"\s*:\s*"?([0-9]{3,8})"?',
    ]

    for p in patterns:
        m = re.search(p, html, flags=re.IGNORECASE)
        if not m:
            continue
        parsed = _safe_int(m.group(1))
        if parsed and parsed > 0:
            return parsed

    # Fallback: first plausible INR amount from rendered text.
    for m in re.finditer(r"₹\s*([0-9][0-9,]{2,7})", page_text):
        parsed = _safe_int(m.group(1))
        if parsed and 100 <= parsed <= 2_000_000:
            return parsed

    return None


def _extract_offer_lines(page_text: str) -> List[str]:
    lines: List[str] = []
    seen = set()

    # Normalize separators and split noisy long page text into offer-like segments.
    cleaned = page_text.replace("\n", " ")
    chunks = re.split(r"[|•]|\s{2,}", cleaned)

    for chunk in chunks:
        t = re.sub(r"\s+", " ", chunk).strip()
        if len(t) < 10 or len(t) > 300:
            continue
        lower = t.lower()
        if not any(
            k in lower
            for k in [
                "off",
                "discount",
                "cashback",
                "coupon",
                "card",
                "emi",
                "bank",
                "offer",
                "partner",
                "reward",
                "special price",
                "instant",
            ]
        ):
            continue
        if t in seen:
            continue
        seen.add(t)
        lines.append(t)
        if len(lines) >= 150:
            break

    return lines


def _extract_known_card_offer_lines(text_blob: str) -> List[str]:
    """
    Targeted fallback for high-value card phrases commonly shown on Flipkart pages.
    """

    text = re.sub(r"\s+", " ", (text_blob or "")).strip()
    if not text:
        return []

    patterns = [
        r"(\d{1,2}%\s*cashback[^.]{0,140}?flipkart\s*axis\s*bank\s*card)",
        r"(\d{1,2}%\s*instant\s*discount[^.]{0,160}?(?:hdfc|icici|axis|sbi)[^.]{0,80}?card)",
        r"((?:up\s*to|upto)\s*₹\s*[0-9][0-9,]{2,7}[^.]{0,160}?(?:bank|card|emi|cashback))",
        r"((?:no\s*cost\s*emi)[^.]{0,180})",
        r"((?:bank\s*offer)[^.]{0,220})",
        r"((?:partner\s*offer)[^.]{0,220})",
        r"((?:payment\s*offer)[^.]{0,220})",
        r"((?:special\s*price)[^.]{0,220})",
    ]

    out: List[str] = []
    seen = set()
    for p in patterns:
        for m in re.finditer(p, text, flags=re.IGNORECASE):
            snippet = re.sub(r"\s+", " ", m.group(1)).strip(" .:-")
            if len(snippet) < 12:
                continue
            key = snippet.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(snippet)
            if len(out) >= 12:
                return out
    return out


def _extract_json_offer_lines(payload: str) -> List[str]:
    """
    Pull offer-like strings from JSON responses / embedded JSON blobs.
    """

    out: List[str] = []
    seen = set()

    def _maybe_add(v: str) -> None:
        t = re.sub(r"\s+", " ", str(v or "")).strip()
        if len(t) < 10 or len(t) > 400:
            return
        low = t.lower()
        if not any(k in low for k in ["offer", "discount", "cashback", "coupon", "emi", "bank", "reward", "%", "₹"]):
            return
        if t in seen:
            return
        seen.add(t)
        out.append(t)

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                _maybe_add(k)
                _walk(v)
        elif isinstance(node, list):
            for x in node:
                _walk(x)
        elif isinstance(node, str):
            _maybe_add(node)

    # Try strict JSON parse first.
    try:
        parsed = json.loads(payload)
        _walk(parsed)
    except Exception:
        # Fallback to regex line extraction from non-JSON payloads.
        for line in _extract_offer_lines(payload):
            _maybe_add(line)

    # Targeted enrichment for common card phrases.
    for line in _extract_known_card_offer_lines(payload):
        _maybe_add(line)

    return out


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
            h = soup.select_one("span.B_NuCI") or soup.select_one("h1")
            if h:
                title = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip()

            page_text = soup.get_text(" ", strip=True)
            current = _extract_price(resp.text, page_text)

            m_mrp = re.search(r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]{2,8})", resp.text)
            if m_mrp:
                mrp = _safe_int(m_mrp.group(1))
            deal = current
    except Exception:
        pass

    return ProductData(
        source_site="flipkart",
        source_url=url,
        merchant="Flipkart",
        product_id=_extract_product_id(url),
        title=title,
        current_price=current,
        mrp_price=mrp,
        deal_price=deal,
    )


async def _click_expandables(page) -> None:
    labels = [
        "Available offers",
        "View all",
        "See more",
        "Bank Offer",
        "No cost EMI",
    ]
    selectors = [
        "text=Available offers",
        "text=View all",
        "text=See more",
        "text=All offers",
        "text=View Details",
        "div._3TT44I",
        "div._2MJMLX",
        "div[data-testid*='offer']",
        "button:has-text('View all')",
        "button:has-text('See more')",
        "a:has-text('View all')",
    ]

    for text in labels:
        try:
            loc = page.get_by_text(text, exact=False)
            if await loc.count() > 0:
                await loc.first.click(timeout=1200)
                await page.wait_for_timeout(250)
        except Exception:
            continue

    for sel in selectors:
        try:
            loc = page.locator(sel)
            if await loc.count() > 0:
                await loc.first.click(timeout=1200)
                await page.wait_for_timeout(250)
        except Exception:
            continue


def scrape_flipkart_page_data(url: str) -> Dict[str, Any]:
    """
    Scrape Flipkart product/cart page for live price and visible offer snippets.
    Returns: {"price_inr": Optional[int], "offers": List[Offer-shaped-dicts]}
    Never raises.
    """

    product = _fast_layer_product_data(url)
    offers: List[Dict[str, Any]] = []
    seen = set()
    browser_price: Optional[int] = None
    browser_title: str = ""

    def _add_offer(parsed_offer: ScrapedOffer) -> None:
        # Semantic signature prevents duplicate variants from long DOM/network blobs.
        normalized_text = re.sub(r"\s+", " ", (parsed_offer.raw_text or "")).strip().lower()
        short_text_key = ""
        if parsed_offer.offer_bucket == "coupon" and normalized_text:
            short_text_key = normalized_text[:80]

        key = (
            parsed_offer.offer_bucket,
            parsed_offer.offer_type,
            parsed_offer.discount_type,
            int(parsed_offer.discount_value or 0),
            int(parsed_offer.max_discount or 0),
            int(parsed_offer.min_spend or 0),
            (parsed_offer.issuer or "").upper(),
            (parsed_offer.network or "").upper(),
            bool(parsed_offer.emi_only),
            bool(parsed_offer.promo_code_required),
            short_text_key,
        )
        if key in seen:
            return
        seen.add(key)
        offers.append(parsed_offer.to_json_dict())

    try:
        from playwright.async_api import async_playwright

        network_texts: List[str] = []

        async def _run_browser_layer() -> None:
            nonlocal browser_price, browser_title
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(user_agent=DEFAULT_USER_AGENT)
                page = await context.new_page()

                async def _on_response(response):
                    try:
                        ct = (response.headers.get("content-type") or "").lower()
                        payload = await response.text()
                        if not payload:
                            return
                        resp_url = (response.url or "").lower()
                        payload_low = payload.lower()
                        if "json" in ct:
                            if any(k in resp_url for k in ["offer", "promot", "discount", "coupon", "payment", "bank"]):
                                network_texts.append(payload[:20000])
                            elif any(k in payload_low for k in ["offer", "discount", "cashback", "coupon", "emi", "bank"]):
                                network_texts.append(payload[:20000])
                    except Exception:
                        return

                page.on("response", _on_response)

                await page.goto(url, wait_until="networkidle", timeout=25000)
                await page.wait_for_timeout(1200)
                await _click_expandables(page)
                await page.mouse.wheel(0, 2000)
                await page.wait_for_timeout(600)
                await _click_expandables(page)

                # Extract browser-rendered product title and price (critical fallback when static HTML is sparse/blocked).
                try:
                    title_loc = page.locator("span.B_NuCI, h1")
                    if await title_loc.count() > 0:
                        browser_title = re.sub(r"\s+", " ", await title_loc.first.inner_text()).strip()
                except Exception:
                    pass

                try:
                    # Prefer known price selectors first.
                    price_selectors = [
                        "div._30jeq3",
                        "div.Nx9bqj",
                        "div[class*='price']",
                        "span[class*='price']",
                    ]
                    for sel in price_selectors:
                        loc = page.locator(sel)
                        if await loc.count() <= 0:
                            continue
                        txt = await loc.first.inner_text()
                        m = re.search(r"₹\s*([0-9][0-9,]{2,8})", txt)
                        if m:
                            parsed = _safe_int(m.group(1))
                            if parsed and parsed > 0:
                                browser_price = parsed
                                break
                except Exception:
                    pass

                try:
                    # Script + body fallback for dynamic pages where selectors are unstable.
                    html = await page.content()
                    body_text = await page.locator("body").inner_text()
                    parsed = _extract_price(html, body_text)
                    if parsed and parsed > 0:
                        browser_price = parsed if browser_price is None else browser_price
                except Exception:
                    pass

                structured_selectors = [
                    "div._1AtVbE div._16Jk6d",
                    "div._3TT44I div",
                    "div[data-testid*='offer']",
                    "div[class*='offer'] li",
                    "div[class*='offer'] div",
                    "div[class*='Offer'] li",
                    "div[class*='Offer'] div",
                    "div:has-text('Bank Offer')",
                    "div:has-text('No Cost EMI')",
                    "div:has-text('Cashback')",
                ]

                for sel in structured_selectors:
                    try:
                        loc = page.locator(sel)
                        count = await loc.count()
                        for i in range(min(count, 60)):
                            raw = await loc.nth(i).inner_text()
                            parsed = parse_offer_text(
                                raw_text=raw,
                                source_site="flipkart",
                                source_url=url,
                                merchant="Flipkart",
                                product_id=product.product_id,
                                confidence=CONFIDENCE_EXACT_DOM,
                            )
                            if parsed:
                                _add_offer(parsed)
                    except Exception:
                        continue

                section_text = ""
                for sel in [
                    "div._1AtVbE",
                    "div._3I9_wc",
                    "div._3xFhiH",
                    "div[class*='offers']",
                    "section:has-text('Offer')",
                    "div:has-text('Available offers')",
                ]:
                    try:
                        loc = page.locator(sel)
                        if await loc.count() > 0:
                            section_text += "\n" + (await loc.first.inner_text())
                    except Exception:
                        continue

                # Try common modal/dialog containers where "View all offers" content appears.
                for sel in [
                    "div[role='dialog']",
                    "div[class*='modal']",
                    "div[class*='drawer']",
                ]:
                    try:
                        loc = page.locator(sel)
                        if await loc.count() > 0:
                            section_text += "\n" + (await loc.first.inner_text())
                    except Exception:
                        continue

                for line in _extract_offer_lines(section_text):
                    parsed = parse_offer_text(
                        raw_text=line,
                        source_site="flipkart",
                        source_url=url,
                        merchant="Flipkart",
                        product_id=product.product_id,
                        confidence=CONFIDENCE_SECTION,
                    )
                    if parsed:
                        _add_offer(parsed)

                html = await page.content()
                for line in _extract_offer_lines(html):
                    parsed = parse_offer_text(
                        raw_text=line,
                        source_site="flipkart",
                        source_url=url,
                        merchant="Flipkart",
                        product_id=product.product_id,
                        confidence=CONFIDENCE_REGEX,
                    )
                    if parsed:
                        _add_offer(parsed)

                # Targeted fallback patterns for common Flipkart card banners.
                merged_blob = section_text + "\n" + html
                for line in _extract_known_card_offer_lines(merged_blob):
                    parsed = parse_offer_text(
                        raw_text=line,
                        source_site="flipkart",
                        source_url=url,
                        merchant="Flipkart",
                        product_id=product.product_id,
                        confidence=CONFIDENCE_SECTION,
                    )
                    if parsed:
                        _add_offer(parsed)

                await context.close()
                await browser.close()

        try:
            asyncio.run(_run_browser_layer())
        except RuntimeError:
            # If already inside an event loop, browser-layer remains best-effort.
            pass

        for payload in network_texts:
            for line in _extract_json_offer_lines(payload):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="flipkart",
                    source_url=url,
                    merchant="Flipkart",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_API,
                )
                if parsed:
                    _add_offer(parsed)
            for line in _extract_known_card_offer_lines(payload):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="flipkart",
                    source_url=url,
                    merchant="Flipkart",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_API,
                )
                if parsed:
                    _add_offer(parsed)
            for line in _extract_offer_lines(payload):
                parsed = parse_offer_text(
                    raw_text=line,
                    source_site="flipkart",
                    source_url=url,
                    merchant="Flipkart",
                    product_id=product.product_id,
                    confidence=CONFIDENCE_API,
                )
                if parsed:
                    _add_offer(parsed)
    except Exception:
        pass

    final_price = browser_price if browser_price is not None else product.current_price
    final_title = browser_title or product.title

    # Last-resort fallback for common Flipkart Axis cashback if no card/coupon text was extractable.
    # Marked as low confidence so downstream logic can treat it cautiously.
    if final_price is not None and len(offers) == 0:
        inferred = ScrapedOffer(
            source_site="flipkart_inferred",
            source_url=url,
            merchant="Flipkart",
            product_id=product.product_id,
            offer_bucket="card_offer",
            offer_type="cashback",
            discount_type="percent",
            discount_value=5,
            max_discount=500,
            min_spend=0,
            issuer="AXIS",
            network=None,
            card_type="credit",
            emi_only=False,
            tenure_months=None,
            promo_code_required=False,
            stackable=False,
            constraints_text="Heuristic fallback: common Flipkart Axis Bank cashback when explicit offer block is hidden.",
            raw_text="5% cashback on Flipkart Axis Bank Credit Card",
            parse_confidence=0.35,
        )
        _add_offer(inferred)

    final_product = ProductData(
        source_site=product.source_site,
        source_url=product.source_url,
        merchant=product.merchant,
        product_id=product.product_id,
        title=final_title,
        current_price=final_price,
        mrp_price=product.mrp_price,
        deal_price=final_price if final_price is not None else product.deal_price,
        currency=product.currency,
    )

    return {
        "product_data": final_product.to_json_dict(),
        "price_inr": final_price,
        "offers": offers,
    }


def scrape_flipkart_promos(url: str) -> List[Dict[str, Any]]:
    """
    Backward-compatible wrapper that returns only offers.
    """
    out = []
    for o in scrape_flipkart_page_data(url).get("offers", []):
        try:
            parsed = ScrapedOffer(
                source_site=o.get("source_site", "flipkart"),
                source_url=o.get("source_url", url),
                merchant=o.get("merchant", "Flipkart"),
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
        except Exception:
            continue
    return out

