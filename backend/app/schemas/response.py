from typing import List, Optional

from pydantic import BaseModel, Field


class BestCoupon(BaseModel):
    title: str
    savings: int


class BestCard(BaseModel):
    card_name: str
    issuer: str
    network: str
    savings: int


class DiscoveredOffer(BaseModel):
    offer_bucket: str
    offer_type: str
    discount_type: str
    discount_value: int
    issuer: Optional[str] = None
    network: Optional[str] = None
    parse_confidence: float
    raw_text: str


class AnalyzeCheckoutResponse(BaseModel):
    best_coupon: Optional[BestCoupon] = None
    best_card: Optional[BestCard] = None
    final_price: int
    total_savings: int
    breakdown: List[str] = Field(default_factory=list)
    discovered_offers: List[DiscoveredOffer] = Field(default_factory=list)


class CardValueBreakdown(BaseModel):
    instant_discount: float
    offer_cashback: float
    card_cashback: float
    reward_value: float
    perk_value: float


class CardValueResult(BaseModel):
    card: str
    total_value: float
    breakdown: CardValueBreakdown


class EvaluateCardValueResponse(BaseModel):
    recommended_card: Optional[str] = None
    total_value: float = 0.0
    breakdown: Optional[CardValueBreakdown] = None
    all_cards: List[CardValueResult] = Field(default_factory=list)
    reason: str

