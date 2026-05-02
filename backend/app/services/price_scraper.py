from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse


def _safe_int(value: str) -> Optional[int]:
    try:
        v = int(str(value).replace(",", "").strip())
        if v <= 0:
            return None
        return v
    except Exception:
        return None


def scrape_product_price(url: str) -> Optional[int]:
    """
    Best-effort price extraction from a product page.
    Never raises; returns None when no reliable price is found.
    """

    try:
        import requests
        from bs4 import BeautifulSoup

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
            return None

        html = resp.text
        soup = BeautifulSoup(html, "html.parser")
        page_text = soup.get_text(" ", strip=True)
        host = (urlparse(url).hostname or "").lower()

        # Merchant-specific JSON/script patterns.
        patterns = []
        if "flipkart" in host:
            patterns.extend(
                [
                    r'"sellingPrice"\s*:\s*\{\s*"amount"\s*:\s*([0-9]{3,8})',
                    r'"finalPrice"\s*:\s*\{\s*"amount"\s*:\s*([0-9]{3,8})',
                ]
            )
        if "amazon" in host:
            patterns.extend(
                [
                    r'"priceAmount"\s*:\s*"?([0-9]{3,8})"?',
                    r'id="priceblock_ourprice"[^>]*>\s*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
                    r'id="priceblock_dealprice"[^>]*>\s*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]{2,8})',
                ]
            )
        if "ebay" in host:
            patterns.extend(
                [
                    r'"price"\s*:\s*"([0-9]{3,8})"',
                    r'class="x-price-primary"[^>]*>\s*[^0-9]*([0-9][0-9,]{2,8})',
                ]
            )

        patterns.extend(
            [
                r'"price"\s*:\s*"?([0-9]{3,8})"?',
                r'"currentPrice"\s*:\s*"?([0-9]{3,8})"?',
            ]
        )

        for p in patterns:
            m = re.search(p, html, flags=re.IGNORECASE)
            if not m:
                continue
            parsed = _safe_int(m.group(1))
            if parsed:
                return parsed

        # Text fallback: choose first plausible INR value.
        for m in re.finditer(r"₹\s*([0-9][0-9,]{2,8})", page_text):
            parsed = _safe_int(m.group(1))
            if parsed and 100 <= parsed <= 2_000_000:
                return parsed

        return None
    except Exception:
        return None
