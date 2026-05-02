from sqlalchemy import Column, DateTime, Integer, String, Boolean
from sqlalchemy.dialects.postgresql import JSONB

from app.db.database import Base


class Offer(Base):
    __tablename__ = "offers"

    id = Column(Integer, primary_key=True)

    title = Column(String, nullable=False)
    merchant = Column(String, nullable=False, index=True)
    category = Column(String, nullable=False, index=True)

    # coupon, cashback, emi, points
    offer_type = Column(String, nullable=False, index=True)

    # flat, percent
    discount_type = Column(String, nullable=False)
    discount_value = Column(Integer, nullable=False)

    max_discount = Column(Integer, nullable=False)
    min_spend = Column(Integer, nullable=False)

    card_issuer = Column(String, nullable=True)
    card_network = Column(String, nullable=True)

    stackable = Column(Boolean, nullable=False, default=False)

    valid_from = Column(DateTime(timezone=True), nullable=False)
    valid_to = Column(DateTime(timezone=True), nullable=False)

    # Extensible for future rule parameters.
    offer_metadata = Column("metadata", JSONB, nullable=False, default=dict)

