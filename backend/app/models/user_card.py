from sqlalchemy import Column, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Numeric

from app.db.database import Base


class UserCard(Base):
    __tablename__ = "user_cards"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)

    card_name = Column(String, nullable=False)
    issuer = Column(String, nullable=False)
    network = Column(String, nullable=False)

    base_cashback = Column(Numeric(12, 2), nullable=True)
    reward_rate = Column(Numeric(12, 2), nullable=True)

    # Flexible structure to support card category based reward multipliers later.
    category = Column(JSONB, nullable=True)

