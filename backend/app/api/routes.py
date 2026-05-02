from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.merchant import Merchant
from app.models.offer import Offer
from app.models.user_card import UserCard
from app.schemas.request import AnalyzeCheckoutRequest, EvaluateCardValueRequest
from app.schemas.response import (
    AnalyzeCheckoutResponse,
    BestCard,
    BestCoupon,
    CardValueBreakdown,
    CardValueResult,
    DiscoveredOffer,
    EvaluateCardValueResponse,
)
from app.services.amazon_scraper import scrape_amazon_page_data
from app.services.card_metadata_service import get_card_metadata
from app.services.coupon_scrapers import scrape_real_coupons
from app.services.ebay_scraper import scrape_ebay_offers
from app.services.flipkart_scraper import scrape_flipkart_page_data
from app.services.models.offer_schema import ScrapedOffer
from app.services.normalizer import normalize_offers
from app.services.price_scraper import scrape_product_price
from app.services.scrape_store import get_fresh_cached_offers, log_scrape_run, persist_scraped_offers
from app.services.stack_engine import best_stack
from app.services.value_engine import detect_category, evaluate_cards


router = APIRouter()
SCRAPE_CACHE_TTL_MINUTES = 30


@dataclass(frozen=True)
class MerchantContext:
    name: str
    category: str


DOMAIN_CATEGORY_MAP = {
    "amazon": ("Amazon", "shopping"),
    "flipkart": ("Flipkart", "shopping"),
    "swiggy": ("Swiggy", "food"),
    "makemytrip": ("MakeMyTrip", "travel"),
    "ebay": ("eBay", "shopping"),
}


def resolve_merchant_from_url(url: str, db: Session, requested_category: str) -> MerchantContext:
    """
    Resolve merchant and category from URL using:
    1) seeded merchant domain table
    2) explicit domain-to-category map
    3) safe generic fallback
    """

    parsed = urlparse(url)
    url_lower = (url or "").lower()
    hostname = (parsed.hostname or "").lower()
    requested_category_normalized = (requested_category or "").strip().lower()

    merchants: List[Merchant] = db.query(Merchant).all()
    for m in merchants:
        if not m.domain:
            continue
        domain_lower = m.domain.lower()
        if domain_lower and (domain_lower in url_lower or (hostname and hostname.endswith(domain_lower))):
            return MerchantContext(
                name=str(m.name),
                category=((m.category or "").strip().lower() or requested_category_normalized or "generic"),
            )

    for token, (merchant_name, inferred_category) in DOMAIN_CATEGORY_MAP.items():
        if token in hostname or token in url_lower:
            return MerchantContext(name=merchant_name, category=inferred_category)

    fallback_name = hostname.split(".")[0].strip().title() if hostname else "Generic"
    fallback_category = "generic"
    return MerchantContext(name=fallback_name, category=fallback_category)


def offer_compatible_with_user_cards(offer: Offer, user_cards: List[UserCard]) -> bool:
    """
    For Step 1, we include:
    - Offers that do not require a card (card_issuer/card_network are both NULL)
    - Card/EMI offers if the user has at least one card matching issuer and/or network.
    """

    issuer_req = (offer.card_issuer or "").strip().lower()
    network_req = (offer.card_network or "").strip().lower()
    requires_any_card_field = bool(issuer_req) or bool(network_req)
    if not requires_any_card_field:
        return True

    if not user_cards:
        return False

    for card in user_cards:
        issuer_ok = True
        network_ok = True
        if issuer_req:
            issuer_ok = (card.issuer or "").strip().lower() == issuer_req
        if network_req:
            network_ok = (card.network or "").strip().lower() == network_req
        if issuer_ok and network_ok:
            return True

    return False


def _build_discovered_offers(strict_offers: List[dict], limit: int = 20) -> List[DiscoveredOffer]:
    out: List[DiscoveredOffer] = []
    for offer in strict_offers[:limit]:
        out.append(
            DiscoveredOffer(
                offer_bucket=str(offer.get("offer_bucket") or "unknown"),
                offer_type=str(offer.get("offer_type") or "unknown"),
                discount_type=str(offer.get("discount_type") or "flat"),
                discount_value=int(offer.get("discount_value") or 0),
                issuer=(str(offer.get("issuer")) if offer.get("issuer") is not None else None),
                network=(str(offer.get("network")) if offer.get("network") is not None else None),
                parse_confidence=float(offer.get("parse_confidence") or 0.0),
                raw_text=str(offer.get("raw_text") or ""),
            )
        )
    return out


async def _ingest_product_and_offers(url: str, db: Session) -> tuple[MerchantContext, dict, List[dict], Optional[int], str]:
    merchant_context = resolve_merchant_from_url(url, db, "generic")
    merchant_lower = (merchant_context.name or "").lower()
    inferred_category = detect_category(url)

    product_data: dict = {
        "source_site": merchant_lower,
        "source_url": url,
        "merchant": merchant_context.name,
        "product_id": "unknown",
        "title": "",
        "current_price": None,
        "mrp_price": None,
        "deal_price": None,
        "currency": "INR",
    }
    strict_offers: List[dict] = []
    scraped_amount: Optional[int] = None

    if merchant_lower in {"amazon", "amazon.in"}:
        amazon_data = await asyncio.to_thread(scrape_amazon_page_data, url)
        if isinstance(amazon_data, dict):
            product_data = dict(amazon_data.get("product_data") or product_data)
            strict_offers = list(amazon_data.get("offers") or [])
            scraped_amount = product_data.get("current_price")
    elif merchant_lower == "flipkart":
        flipkart_data = await asyncio.to_thread(scrape_flipkart_page_data, url)
        if isinstance(flipkart_data, dict):
            product_data = dict(flipkart_data.get("product_data") or product_data)
            strict_offers = list(flipkart_data.get("offers") or [])
            scraped_amount = flipkart_data.get("price_inr")
            if scraped_amount is None:
                scraped_amount = (product_data or {}).get("current_price")
    else:
        ebay_offers = await asyncio.to_thread(scrape_ebay_offers, url)
        strict_offers = []
        for legacy in list(ebay_offers or []):
            strict_offers.append(
                {
                    "source_site": str(legacy.get("offer_metadata", {}).get("source") or "legacy"),
                    "source_url": str(legacy.get("offer_metadata", {}).get("url") or url),
                    "merchant": str(legacy.get("merchant") or merchant_context.name),
                    "product_id": str(product_data.get("product_id") or "unknown"),
                    "offer_bucket": "coupon" if str(legacy.get("offer_type") or "coupon") == "coupon" else "card_offer",
                    "offer_type": "instant_discount",
                    "discount_type": str(legacy.get("discount_type") or "flat"),
                    "discount_value": int(legacy.get("discount_value") or 0),
                    "max_discount": int(legacy.get("max_discount") or 0),
                    "min_spend": int(legacy.get("min_spend") or 0),
                    "issuer": legacy.get("card_issuer"),
                    "network": legacy.get("card_network"),
                    "card_type": None,
                    "emi_only": str(legacy.get("offer_type") or "").lower() == "emi",
                    "tenure_months": None,
                    "promo_code_required": False,
                    "stackable": bool(legacy.get("stackable")),
                    "constraints_text": str(legacy.get("offer_metadata", {}).get("text") or ""),
                    "raw_text": str(legacy.get("offer_metadata", {}).get("text") or legacy.get("title") or ""),
                    "parse_confidence": float(legacy.get("offer_metadata", {}).get("parse_confidence") or 0.6),
                }
            )

    coupon_offers = await asyncio.to_thread(scrape_real_coupons, merchant_context.name, inferred_category)
    for legacy in list(coupon_offers or []):
        strict_offers.append(
            {
                "source_site": str(legacy.get("offer_metadata", {}).get("source") or "legacy"),
                "source_url": str(legacy.get("offer_metadata", {}).get("url") or url),
                "merchant": str(legacy.get("merchant") or merchant_context.name),
                "product_id": str(product_data.get("product_id") or "unknown"),
                "offer_bucket": "coupon" if str(legacy.get("offer_type") or "coupon") == "coupon" else "card_offer",
                "offer_type": "instant_discount",
                "discount_type": str(legacy.get("discount_type") or "flat"),
                "discount_value": int(legacy.get("discount_value") or 0),
                "max_discount": int(legacy.get("max_discount") or 0),
                "min_spend": int(legacy.get("min_spend") or 0),
                "issuer": legacy.get("card_issuer"),
                "network": legacy.get("card_network"),
                "card_type": None,
                "emi_only": str(legacy.get("offer_type") or "").lower() == "emi",
                "tenure_months": None,
                "promo_code_required": False,
                "stackable": bool(legacy.get("stackable")),
                "constraints_text": str(legacy.get("offer_metadata", {}).get("text") or ""),
                "raw_text": str(legacy.get("offer_metadata", {}).get("text") or legacy.get("title") or ""),
                "parse_confidence": float(legacy.get("offer_metadata", {}).get("parse_confidence") or 0.6),
            }
        )

    if scraped_amount is None:
        scraped_amount = await asyncio.to_thread(scrape_product_price, url)

    return merchant_context, product_data, strict_offers, scraped_amount, inferred_category


@router.post("/evaluate-card-value", response_model=EvaluateCardValueResponse)
async def evaluate_card_value(payload: EvaluateCardValueRequest, db: Session = Depends(get_db)) -> EvaluateCardValueResponse:
    source_url = str(payload.product_url)
    try:
        merchant_context, product_data, strict_offers, scraped_amount, inferred_category = await _ingest_product_and_offers(
            source_url,
            db,
        )

        effective_amount = int(scraped_amount) if scraped_amount is not None else int(payload.product_price or 0)
        if effective_amount <= 0:
            return EvaluateCardValueResponse(
                recommended_card=None,
                total_value=0.0,
                breakdown=None,
                all_cards=[],
                reason="Could not determine product price from scrape or payload.",
            )

        strict_legacy_offers = []
        for strict_offer in strict_offers:
            parsed = ScrapedOffer(
                source_site=str(strict_offer.get("source_site") or "unknown"),
                source_url=str(strict_offer.get("source_url") or source_url),
                merchant=str(strict_offer.get("merchant") or merchant_context.name),
                product_id=str(strict_offer.get("product_id") or "unknown"),
                offer_bucket=str(strict_offer.get("offer_bucket") or "coupon"),
                offer_type=str(strict_offer.get("offer_type") or "instant_discount"),
                discount_type=str(strict_offer.get("discount_type") or "flat"),
                discount_value=int(strict_offer.get("discount_value") or 0),
                max_discount=int(strict_offer.get("max_discount") or 0),
                min_spend=int(strict_offer.get("min_spend") or 0),
                issuer=(str(strict_offer.get("issuer")) if strict_offer.get("issuer") is not None else None),
                network=(str(strict_offer.get("network")) if strict_offer.get("network") is not None else None),
                card_type=(str(strict_offer.get("card_type")) if strict_offer.get("card_type") is not None else None),
                emi_only=bool(strict_offer.get("emi_only")),
                tenure_months=strict_offer.get("tenure_months"),
                promo_code_required=bool(strict_offer.get("promo_code_required")),
                stackable=bool(strict_offer.get("stackable")),
                constraints_text=str(strict_offer.get("constraints_text") or ""),
                raw_text=str(strict_offer.get("raw_text") or ""),
                parse_confidence=float(strict_offer.get("parse_confidence") or 0.5),
            )
            strict_legacy_offers.append(parsed.to_offer_dict(category=inferred_category))

        normalized_offers = normalize_offers(strict_legacy_offers)

        cards = []
        skipped_cards = []
        for card_name in payload.user_cards:
            metadata = get_card_metadata(card_name)
            if metadata is None:
                skipped_cards.append(card_name)
                continue
            cards.append(metadata)

        best, all_results = evaluate_cards(
            cards=cards,
            amount=float(effective_amount),
            category=inferred_category,
            offers=normalized_offers,
        )

        persist_scraped_offers(
            db=db,
            merchant=merchant_context.name,
            source_url=source_url,
            product_id=str(product_data.get("product_id") or "unknown"),
            offers=strict_offers,
        )

        if best is None:
            reason = "No evaluable cards found in metadata."
            if skipped_cards:
                reason += f" Missing metadata for: {', '.join(skipped_cards)}"
            return EvaluateCardValueResponse(
                recommended_card=None,
                total_value=0.0,
                breakdown=None,
                all_cards=[],
                reason=reason,
            )

        response_cards = [
            CardValueResult(
                card=str(item.get("card") or ""),
                total_value=float(item.get("total_value") or 0.0),
                breakdown=CardValueBreakdown(**dict(item.get("breakdown") or {})),
            )
            for item in all_results
        ]

        reason = (
            f"{best['card']} gives the highest total value ({best['total_value']:.2f}) "
            f"for amount {effective_amount} in {inferred_category} category."
        )
        if skipped_cards:
            reason += f" Skipped cards without metadata: {', '.join(skipped_cards)}"

        return EvaluateCardValueResponse(
            recommended_card=str(best.get("card") or ""),
            total_value=float(best.get("total_value") or 0.0),
            breakdown=CardValueBreakdown(**dict(best.get("breakdown") or {})),
            all_cards=response_cards,
            reason=reason,
        )
    except Exception as exc:
        return EvaluateCardValueResponse(
            recommended_card=None,
            total_value=0.0,
            breakdown=None,
            all_cards=[],
            reason=f"Evaluation failed: {exc}",
        )


@router.post("/analyze-checkout", response_model=AnalyzeCheckoutResponse)
async def analyze_checkout(payload: AnalyzeCheckoutRequest, db: Session = Depends(get_db)) -> AnalyzeCheckoutResponse:
    try:
        merchant_context = resolve_merchant_from_url(str(payload.url), db, payload.category)
        effective_category = (merchant_context.category or payload.category or "generic").strip().lower()
        source_url = str(payload.url)

        user_cards: List[UserCard] = db.query(UserCard).filter(UserCard.user_id == payload.user_id).all()
        merchant_lower = (merchant_context.name or "").lower()

        def _strict_to_legacy(strict_offer: dict, category: str) -> dict:
            parsed = ScrapedOffer(
                source_site=str(strict_offer.get("source_site") or merchant_lower or "unknown"),
                source_url=str(strict_offer.get("source_url") or source_url),
                merchant=str(strict_offer.get("merchant") or merchant_context.name),
                product_id=str(strict_offer.get("product_id") or "unknown"),
                offer_bucket=str(strict_offer.get("offer_bucket") or "coupon"),
                offer_type=str(strict_offer.get("offer_type") or "instant_discount"),
                discount_type=str(strict_offer.get("discount_type") or "flat"),
                discount_value=int(strict_offer.get("discount_value") or 0),
                max_discount=int(strict_offer.get("max_discount") or 0),
                min_spend=int(strict_offer.get("min_spend") or 0),
                issuer=(str(strict_offer.get("issuer")) if strict_offer.get("issuer") is not None else None),
                network=(str(strict_offer.get("network")) if strict_offer.get("network") is not None else None),
                card_type=(str(strict_offer.get("card_type")) if strict_offer.get("card_type") is not None else None),
                emi_only=bool(strict_offer.get("emi_only")),
                tenure_months=strict_offer.get("tenure_months"),
                promo_code_required=bool(strict_offer.get("promo_code_required")),
                stackable=bool(strict_offer.get("stackable")),
                constraints_text=str(strict_offer.get("constraints_text") or ""),
                raw_text=str(strict_offer.get("raw_text") or ""),
                parse_confidence=float(strict_offer.get("parse_confidence") or 0.5),
            )
            return parsed.to_offer_dict(category=category)

        # --- Read-through cache: use fresh cached offers by merchant+product first.
        cached_merchant_product_id = "unknown"
        if merchant_lower == "flipkart":
            import re

            m = re.search(r"pid=([A-Z0-9]+)", source_url, flags=re.IGNORECASE)
            if m:
                cached_merchant_product_id = m.group(1).upper()
        elif merchant_lower in {"amazon", "amazon.in"}:
            import re

            m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{8,12})", source_url, flags=re.IGNORECASE)
            if m:
                cached_merchant_product_id = m.group(1).upper()

        cached_strict_offers = get_fresh_cached_offers(
            db=db,
            merchant=merchant_context.name,
            product_id=cached_merchant_product_id,
            max_age_minutes=SCRAPE_CACHE_TTL_MINUTES,
        )

        # Flipkart offer content is highly dynamic and stale cache can quickly become inaccurate.
        # Prefer fresh scraping for this merchant.
        if merchant_lower == "flipkart":
            cached_strict_offers = []

        product_data: dict = {
            "source_site": merchant_lower,
            "source_url": source_url,
            "merchant": merchant_context.name,
            "product_id": cached_merchant_product_id,
            "title": "",
            "current_price": None,
            "mrp_price": None,
            "deal_price": None,
            "currency": "INR",
        }

        strict_offers: List[dict] = []
        flipkart_data: dict = {"price_inr": None}

        if cached_strict_offers:
            strict_offers = list(cached_strict_offers)
        else:
            # Data ingestion pipeline (scrape + coupon websites).
            # Never fail the request due to source failures.
            ebay_task = (
                scrape_ebay_offers(source_url) if merchant_lower == "ebay" else asyncio.sleep(0, result=[])
            )
            amazon_task = (
                scrape_amazon_page_data(source_url)
                if merchant_lower in {"amazon", "amazon.in"}
                else asyncio.sleep(0, result={"product_data": {}, "offers": []})
            )
            flipkart_task = (
                asyncio.to_thread(scrape_flipkart_page_data, source_url)
                if merchant_lower == "flipkart"
                else asyncio.sleep(0, result={"product_data": {}, "price_inr": None, "offers": []})
            )

            coupon_sites_task = asyncio.to_thread(scrape_real_coupons, merchant_context.name, effective_category)

            ingest_results = await asyncio.gather(
                ebay_task,
                amazon_task,
                flipkart_task,
                coupon_sites_task,
                return_exceptions=True,
            )

            def _safe_list(value: object) -> List[object]:
                if isinstance(value, Exception):
                    return []
                if value is None:
                    return []
                return list(value)

            def _safe_dict(value: object, default: dict) -> dict:
                if isinstance(value, Exception) or value is None or not isinstance(value, dict):
                    return dict(default)
                return dict(value)

            ebay_offers_legacy = _safe_list(ingest_results[0])
            amazon_data = _safe_dict(ingest_results[1], {"product_data": {}, "offers": []})
            flipkart_data = _safe_dict(ingest_results[2], {"product_data": {}, "price_inr": None, "offers": []})
            coupon_site_offers_legacy = _safe_list(ingest_results[3])

            if merchant_lower in {"amazon", "amazon.in"}:
                product_data = _safe_dict(amazon_data.get("product_data"), product_data)
            elif merchant_lower == "flipkart":
                product_data = _safe_dict(flipkart_data.get("product_data"), product_data)

            strict_offers = list(_safe_list(amazon_data.get("offers"))) + list(_safe_list(flipkart_data.get("offers")))

            # Convert legacy scraper/coupon records into strict schema shape for persistence.
            for legacy in ebay_offers_legacy + coupon_site_offers_legacy:
                strict_offers.append(
                    {
                        "source_site": str(legacy.get("offer_metadata", {}).get("source") or "legacy"),
                        "source_url": str(legacy.get("offer_metadata", {}).get("url") or source_url),
                        "merchant": str(legacy.get("merchant") or merchant_context.name),
                        "product_id": str(product_data.get("product_id") or cached_merchant_product_id),
                        "offer_bucket": "coupon" if str(legacy.get("offer_type") or "coupon") == "coupon" else "card_offer",
                        "offer_type": "instant_discount",
                        "discount_type": str(legacy.get("discount_type") or "flat"),
                        "discount_value": int(legacy.get("discount_value") or 0),
                        "max_discount": int(legacy.get("max_discount") or 0),
                        "min_spend": int(legacy.get("min_spend") or 0),
                        "issuer": legacy.get("card_issuer"),
                        "network": legacy.get("card_network"),
                        "card_type": None,
                        "emi_only": str(legacy.get("offer_type") or "").lower() == "emi",
                        "tenure_months": None,
                        "promo_code_required": False,
                        "stackable": bool(legacy.get("stackable")),
                        "constraints_text": str(legacy.get("offer_metadata", {}).get("text") or ""),
                        "raw_text": str(legacy.get("offer_metadata", {}).get("text") or legacy.get("title") or ""),
                        "parse_confidence": float(legacy.get("offer_metadata", {}).get("parse_confidence") or 0.6),
                    }
                )

            # Persist raw+normalized scraped outputs for caching and analytics.
            persist_scraped_offers(
                db=db,
                merchant=merchant_context.name,
                source_url=source_url,
                product_id=str(product_data.get("product_id") or cached_merchant_product_id),
                offers=strict_offers,
            )

        # Convert strict offers into legacy Offer-shaped dictionaries for current engine.
        strict_legacy_offers = [_strict_to_legacy(o, effective_category) for o in strict_offers]

        scraped_amount = flipkart_data.get("price_inr") if merchant_lower == "flipkart" else None
        if scraped_amount is None:
            scraped_amount = product_data.get("current_price")
        if scraped_amount is None and merchant_lower == "flipkart":
            live_flipkart_data = await asyncio.to_thread(scrape_flipkart_page_data, source_url)
            if isinstance(live_flipkart_data, dict):
                scraped_amount = live_flipkart_data.get("price_inr")
                if scraped_amount is None:
                    scraped_amount = (live_flipkart_data.get("product_data") or {}).get("current_price")
        if scraped_amount is None:
            scraped_amount = await asyncio.to_thread(scrape_product_price, source_url)
        effective_amount = int(scraped_amount) if scraped_amount is not None else int(payload.amount or 0)

        if effective_amount <= 0:
            return AnalyzeCheckoutResponse(
                best_coupon=None,
                best_card=None,
                final_price=0,
                total_savings=0,
                breakdown=[
                    "Could not scrape a valid product price from the page.",
                    "No offers evaluated.",
                    "Total savings ₹0",
                ],
                discovered_offers=_build_discovered_offers(strict_offers),
            )

        # Scraped-only merge: merchant page offers + external coupon websites.
        all_raw = strict_legacy_offers
        normalized_offers = normalize_offers(all_raw)

        # Still ensure card-linked offers are only considered if user has matching cards.
        eligible_offers_for_user = [
            offer for offer in normalized_offers if offer_compatible_with_user_cards(offer, user_cards)
        ]

        result = best_stack(
            offers=eligible_offers_for_user,
            user_cards=user_cards,
            amount=effective_amount,
            merchant=merchant_context.name,
            category=effective_category,
            include_intrinsic_card=False,
        )

        best_coupon = None
        if result.best_coupon.offer is not None and result.best_coupon.savings > 0:
            best_coupon = BestCoupon(
                title=str(getattr(result.best_coupon.offer, "title", "")),
                savings=int(result.best_coupon.savings),
            )

        best_card = None
        if result.best_card.card is not None and result.best_card.savings > 0:
            c = result.best_card.card
            best_card = BestCard(
                card_name=str(c.card_name),
                issuer=str(c.issuer),
                network=str(c.network),
                savings=int(result.best_card.savings),
            )

        response = AnalyzeCheckoutResponse(
            best_coupon=best_coupon,
            best_card=best_card,
            final_price=int(result.final_price),
            total_savings=int(result.total_savings),
            breakdown=list(result.breakdown),
            discovered_offers=_build_discovered_offers(strict_offers),
        )

        selected_offer = None
        if best_coupon is not None:
            selected_offer = {"type": "coupon", "title": best_coupon.title, "savings": best_coupon.savings}
        elif best_card is not None:
            selected_offer = {
                "type": "card",
                "card_name": best_card.card_name,
                "issuer": best_card.issuer,
                "savings": best_card.savings,
            }

        confidence_values = [float(o.get("parse_confidence") or 0.0) for o in strict_offers]
        avg_confidence = (sum(confidence_values) / len(confidence_values)) if confidence_values else 0.0

        log_scrape_run(
            db=db,
            merchant=merchant_context.name,
            source_url=source_url,
            product_id=str(product_data.get("product_id") or cached_merchant_product_id),
            input_payload={
                "url": source_url,
                "amount": payload.amount,
                "category": payload.category,
                "user_id": payload.user_id,
            },
            product_data=product_data,
            normalized_offer_count=len(normalized_offers),
            selected_offer=selected_offer,
            total_savings=int(result.total_savings),
            confidence=avg_confidence,
            status="ok",
        )

        return response
    except Exception:
        safe_amount = int(payload.amount or 0)
        return AnalyzeCheckoutResponse(
            best_coupon=None,
            best_card=None,
            final_price=safe_amount,
            total_savings=0,
            breakdown=[
                "No eligible savings could be applied for this checkout.",
                "Total savings ₹0",
            ],
            discovered_offers=[],
        )

