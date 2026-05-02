from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.db.database import Base


class ScrapedOfferRaw(Base):
    __tablename__ = "scraped_offers_raw"

    id = Column(Integer, primary_key=True)
    merchant = Column(String, nullable=False, index=True)
    product_id = Column(String, nullable=False, index=True)
    source_site = Column(String, nullable=False, index=True)
    source_url = Column(String, nullable=False)
    raw_text = Column(Text, nullable=False)
    extraction_method = Column(String, nullable=False)  # api | dom | section | regex
    parse_confidence = Column(Float, nullable=False, default=0.5)
    fingerprint = Column(String, nullable=False, unique=True, index=True)
    scraped_at = Column(DateTime(timezone=True), nullable=False, index=True)


class ScrapedOfferNormalized(Base):
    __tablename__ = "scraped_offers_normalized"

    id = Column(Integer, primary_key=True)
    merchant = Column(String, nullable=False, index=True)
    product_id = Column(String, nullable=False, index=True)
    source_site = Column(String, nullable=False, index=True)
    source_url = Column(String, nullable=False)

    offer_bucket = Column(String, nullable=False, index=True)
    offer_type = Column(String, nullable=False)
    discount_type = Column(String, nullable=False)
    discount_value = Column(Integer, nullable=False)
    max_discount = Column(Integer, nullable=False)
    min_spend = Column(Integer, nullable=False)

    issuer = Column(String, nullable=True, index=True)
    network = Column(String, nullable=True)
    card_type = Column(String, nullable=True)
    emi_only = Column(Boolean, nullable=False, default=False)
    tenure_months = Column(Integer, nullable=True)
    promo_code_required = Column(Boolean, nullable=False, default=False)
    stackable = Column(Boolean, nullable=False, default=False)

    valid_from = Column(DateTime(timezone=True), nullable=True)
    valid_to = Column(DateTime(timezone=True), nullable=True)
    constraints_text = Column(Text, nullable=True)
    raw_text = Column(Text, nullable=False)

    parse_confidence = Column(Float, nullable=False, default=0.5)
    fingerprint = Column(String, nullable=False, unique=True, index=True)
    scraped_at = Column(DateTime(timezone=True), nullable=False, index=True)


class ScrapeRun(Base):
    __tablename__ = "scrape_runs"

    id = Column(Integer, primary_key=True)
    merchant = Column(String, nullable=False, index=True)
    source_url = Column(String, nullable=False)
    product_id = Column(String, nullable=True, index=True)
    input_payload = Column(JSONB, nullable=False, default=dict)
    product_data = Column(JSONB, nullable=False, default=dict)
    normalized_offer_count = Column(Integer, nullable=False, default=0)
    selected_offer = Column(JSONB, nullable=True)
    total_savings = Column(Integer, nullable=False, default=0)
    confidence = Column(Float, nullable=False, default=0.0)
    status = Column(String, nullable=False, default="ok")
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, index=True)


class CardRule(Base):
    __tablename__ = "card_rules"

    id = Column(Integer, primary_key=True)
    issuer = Column(String, nullable=False, index=True)
    card_name = Column(String, nullable=True)
    merchant = Column(String, nullable=True, index=True)
    category = Column(String, nullable=True, index=True)

    base_cashback_percent = Column(Float, nullable=False, default=0.0)
    reward_rate_per_100 = Column(Float, nullable=False, default=0.0)
    point_value_inr = Column(Float, nullable=False, default=0.25)
    bonus_percent = Column(Float, nullable=False, default=0.0)

    constraints = Column(JSONB, nullable=False, default=dict)
    updated_at = Column(DateTime(timezone=True), nullable=False, index=True)
