from typing import Optional
from typing import List

from pydantic import AnyUrl, BaseModel, Field


class AnalyzeCheckoutRequest(BaseModel):
    url: AnyUrl
    amount: Optional[int] = Field(default=None, ge=0)
    category: str = Field(..., min_length=1)
    user_id: int = Field(..., ge=1)


class EvaluateCardValueRequest(BaseModel):
    product_url: AnyUrl
    user_cards: List[str] = Field(default_factory=list)
    product_price: Optional[int] = Field(default=None, ge=0)

