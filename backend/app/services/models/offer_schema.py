from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class ScrapedOffer:
    source_site: str
    source_url: str
    merchant: str
    product_id: str
    offer_bucket: str  # coupon | card_offer | payment_offer | rewards_offer
    offer_type: str  # cashback | instant_discount | emi_discount | points
    discount_type: str  # flat | percent | multiplier
    discount_value: int
    max_discount: int
    min_spend: int
    issuer: Optional[str] = None
    network: Optional[str] = None
    card_type: Optional[str] = None  # credit | debit
    emi_only: bool = False
    tenure_months: Optional[int] = None
    promo_code_required: bool = False
    stackable: bool = False
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    constraints_text: str = ""
    raw_text: str = ""
    parse_confidence: float = 0.5

    def to_offer_dict(self, *, category: str) -> Dict[str, Any]:
        """
        Convert strict scraped-offer schema into existing Offer-shaped dicts
        used by the current offer engine.
        """

        if self.offer_bucket == "coupon":
            offer_type = "coupon"
        elif self.offer_type == "emi_discount" or self.emi_only:
            offer_type = "emi"
        else:
            offer_type = "cashback"

        title_parts = [self.source_site.upper(), self.offer_bucket.upper(), str(self.discount_value)]
        if self.discount_type == "percent":
            title_parts.append("P")
        title = "_".join(title_parts)

        now = datetime.now(timezone.utc)
        vf = self.valid_from or (now.replace(microsecond=0))
        vt = self.valid_to or ((now + timedelta(days=3)).replace(microsecond=0))

        return {
            "title": title,
            "merchant": self.merchant,
            "category": category,
            "offer_type": offer_type,
            "discount_type": self.discount_type,
            "discount_value": int(self.discount_value),
            "max_discount": int(self.max_discount),
            "min_spend": int(self.min_spend),
            "card_issuer": self.issuer,
            "card_network": self.network,
            "stackable": bool(self.stackable),
            "valid_from": vf,
            "valid_to": vt,
            "offer_metadata": {
                "source_site": self.source_site,
                "source_url": self.source_url,
                "product_id": self.product_id,
                "offer_bucket": self.offer_bucket,
                "offer_type": self.offer_type,
                "card_type": self.card_type,
                "emi_only": self.emi_only,
                "tenure_months": self.tenure_months,
                "promo_code_required": self.promo_code_required,
                "constraints_text": self.constraints_text,
                "raw_text": self.raw_text,
                "parse_confidence": self.parse_confidence,
            },
        }

    def to_json_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.valid_from is not None:
            data["valid_from"] = self.valid_from.isoformat()
        if self.valid_to is not None:
            data["valid_to"] = self.valid_to.isoformat()
        return data


@dataclass(frozen=True)
class ProductData:
    source_site: str
    source_url: str
    merchant: str
    product_id: str
    title: str
    current_price: Optional[int]
    mrp_price: Optional[int]
    deal_price: Optional[int]
    currency: str = "INR"

    def to_json_dict(self) -> Dict[str, Any]:
        return asdict(self)
