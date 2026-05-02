from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.models.scrape_intel import ScrapeRun, ScrapedOfferNormalized, ScrapedOfferRaw


def _stable_fingerprint(*parts: str) -> str:
    joined = "|".join([str(p or "").strip().lower() for p in parts])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _method_from_confidence(confidence: float) -> str:
    if confidence >= 0.99:
        return "api"
    if confidence >= 0.89:
        return "dom"
    if confidence >= 0.69:
        return "section"
    return "regex"


def persist_scraped_offers(
    *,
    db: Session,
    merchant: str,
    source_url: str,
    product_id: str,
    offers: Iterable[Dict[str, Any]],
    scraped_at: Optional[datetime] = None,
) -> int:
    ts = scraped_at or datetime.now(timezone.utc)
    inserted = 0
    touched_existing = False

    for o in offers:
        raw_text = str(o.get("raw_text") or o.get("constraints_text") or "")
        offer_bucket = str(o.get("offer_bucket") or "")
        discount_type = str(o.get("discount_type") or "")
        discount_value = int(o.get("discount_value") or 0)
        issuer = str(o.get("issuer") or "")
        network = str(o.get("network") or "")

        fingerprint = _stable_fingerprint(
            merchant,
            product_id,
            source_url,
            offer_bucket,
            discount_type,
            str(discount_value),
            issuer,
            network,
            raw_text,
        )

        exists = (
            db.query(ScrapedOfferNormalized)
            .filter(ScrapedOfferNormalized.fingerprint == fingerprint)
            .first()
        )
        if exists is not None:
            # Refresh scrape timestamp.
            exists.scraped_at = ts
            touched_existing = True
            continue

        conf = float(o.get("parse_confidence") or 0.5)

        raw = ScrapedOfferRaw(
            merchant=merchant,
            product_id=product_id,
            source_site=str(o.get("source_site") or merchant.lower()),
            source_url=str(o.get("source_url") or source_url),
            raw_text=raw_text or "<empty>",
            extraction_method=_method_from_confidence(conf),
            parse_confidence=conf,
            fingerprint=f"raw-{fingerprint}",
            scraped_at=ts,
        )
        db.add(raw)

        norm = ScrapedOfferNormalized(
            merchant=merchant,
            product_id=product_id,
            source_site=str(o.get("source_site") or merchant.lower()),
            source_url=str(o.get("source_url") or source_url),
            offer_bucket=offer_bucket or "coupon",
            offer_type=str(o.get("offer_type") or "instant_discount"),
            discount_type=discount_type or "flat",
            discount_value=discount_value,
            max_discount=int(o.get("max_discount") or 0),
            min_spend=int(o.get("min_spend") or 0),
            issuer=(str(o.get("issuer")) if o.get("issuer") is not None else None),
            network=(str(o.get("network")) if o.get("network") is not None else None),
            card_type=(str(o.get("card_type")) if o.get("card_type") is not None else None),
            emi_only=bool(o.get("emi_only")),
            tenure_months=o.get("tenure_months"),
            promo_code_required=bool(o.get("promo_code_required")),
            stackable=bool(o.get("stackable")),
            valid_from=o.get("valid_from"),
            valid_to=o.get("valid_to"),
            constraints_text=(str(o.get("constraints_text")) if o.get("constraints_text") is not None else None),
            raw_text=raw_text or "<empty>",
            parse_confidence=conf,
            fingerprint=fingerprint,
            scraped_at=ts,
        )
        db.add(norm)
        inserted += 1

    if inserted > 0 or touched_existing:
        db.commit()

    return inserted


def get_fresh_cached_offers(
    *,
    db: Session,
    merchant: str,
    product_id: str,
    max_age_minutes: int,
) -> List[Dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    rows = (
        db.query(ScrapedOfferNormalized)
        .filter(
            ScrapedOfferNormalized.merchant == merchant,
            ScrapedOfferNormalized.product_id == product_id,
            ScrapedOfferNormalized.scraped_at >= cutoff,
        )
        .order_by(ScrapedOfferNormalized.scraped_at.desc())
        .all()
    )

    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "source_site": r.source_site,
                "source_url": r.source_url,
                "merchant": r.merchant,
                "product_id": r.product_id,
                "offer_bucket": r.offer_bucket,
                "offer_type": r.offer_type,
                "discount_type": r.discount_type,
                "discount_value": int(r.discount_value or 0),
                "max_discount": int(r.max_discount or 0),
                "min_spend": int(r.min_spend or 0),
                "issuer": r.issuer,
                "network": r.network,
                "card_type": r.card_type,
                "emi_only": bool(r.emi_only),
                "tenure_months": r.tenure_months,
                "promo_code_required": bool(r.promo_code_required),
                "stackable": bool(r.stackable),
                "valid_from": r.valid_from.isoformat() if r.valid_from else None,
                "valid_to": r.valid_to.isoformat() if r.valid_to else None,
                "constraints_text": r.constraints_text or "",
                "raw_text": r.raw_text,
                "parse_confidence": float(r.parse_confidence or 0),
                "scraped_at": r.scraped_at.isoformat() if r.scraped_at else None,
            }
        )
    return out


def log_scrape_run(
    *,
    db: Session,
    merchant: str,
    source_url: str,
    product_id: str,
    input_payload: Dict[str, Any],
    product_data: Dict[str, Any],
    normalized_offer_count: int,
    selected_offer: Optional[Dict[str, Any]],
    total_savings: int,
    confidence: float,
    status: str = "ok",
    error_message: Optional[str] = None,
) -> None:
    row = ScrapeRun(
        merchant=merchant,
        source_url=source_url,
        product_id=product_id,
        input_payload=input_payload,
        product_data=product_data,
        normalized_offer_count=normalized_offer_count,
        selected_offer=selected_offer,
        total_savings=int(total_savings),
        confidence=float(confidence),
        status=status,
        error_message=error_message,
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
