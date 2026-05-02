from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from app.services.perk_engine import compute_perk_value
from app.services.reward_engine import compute_reward_value


TRAVEL_TOKENS = {
    "makemytrip",
    "goibibo",
    "yatra",
    "ixigo",
    "booking",
    "agoda",
    "cleartrip",
    "airindia",
    "indigo",
}


def detect_category(product_url: str) -> str:
    text = (product_url or "").lower()
    host = (urlparse(product_url).hostname or "").lower()
    if "amazon" in text or "flipkart" in text:
        return "online"
    if any(token in text or token in host for token in TRAVEL_TOKENS):
        return "travel"
    return "general"


def _oget(offer: Any, key: str, default: Any = None) -> Any:
    if isinstance(offer, dict):
        return offer.get(key, default)
    return getattr(offer, key, default)


def _offer_metadata(offer: Any) -> Dict[str, Any]:
    if isinstance(offer, dict):
        md = offer.get("offer_metadata") or offer.get("metadata") or {}
    else:
        md = getattr(offer, "offer_metadata", {}) or {}
    return md if isinstance(md, dict) else {}


def get_applicable_offers(card: Dict, offers: Iterable[Any]) -> List[Any]:
    issuer = str(card.get("issuer") or "").strip().lower()
    network = str(card.get("network") or "").strip().lower()

    out: List[Any] = []
    for offer in offers:
        offer_type = str(_oget(offer, "offer_type", "") or "").strip().lower()
        if offer_type == "coupon":
            continue

        offer_issuer = str(_oget(offer, "card_issuer", "") or "").strip().lower()
        offer_network = str(_oget(offer, "card_network", "") or "").strip().lower()

        md = _offer_metadata(offer)
        card_type = str(md.get("card_type") or _oget(offer, "card_type", "") or "").strip().lower()

        if card_type and card_type != "credit":
            continue

        if offer_issuer and issuer != offer_issuer:
            continue
        if offer_network and network and network != offer_network:
            continue

        out.append(offer)

    # Deterministic ordering by explicit offer id/title where available.
    out.sort(key=lambda o: (int(_oget(o, "id", 0) or 0), str(_oget(o, "title", "") or "")))
    return out


def compute_cashback(card: Dict, amount: float, category: str) -> float:
    categories = card.get("category_cashback") or {}
    if not isinstance(categories, dict):
        categories = {}

    rate = categories.get(category)
    if rate is None:
        rate = card.get("base_cashback", 0.0)

    try:
        pct = float(rate or 0.0)
    except Exception:
        pct = 0.0

    if pct <= 0 or amount <= 0:
        return 0.0

    return float(amount) * (pct / 100.0)


def _offer_value(offer: Any, amount: float) -> float:
    discount_type = str(_oget(offer, "discount_type", "") or "").strip().lower()
    discount_value = float(_oget(offer, "discount_value", 0) or 0)
    max_discount = float(_oget(offer, "max_discount", 0) or 0)

    if discount_value <= 0 or amount <= 0:
        return 0.0

    if discount_type == "flat":
        value = discount_value
    elif discount_type == "percent":
        value = amount * (discount_value / 100.0)
    else:
        return 0.0

    if max_discount > 0:
        value = min(value, max_discount)

    return max(0.0, value)


def _apply_offer_components(card: Dict, amount: float, offers: Iterable[Any]) -> Tuple[float, float, List[Dict[str, Any]]]:
    applicable = get_applicable_offers(card, offers)

    stackable_instant = 0.0
    stackable_cashback = 0.0
    non_stackable_candidates: List[Tuple[float, str, Dict[str, Any]]] = []
    evidence: List[Dict[str, Any]] = []

    for offer in applicable:
        min_spend = float(_oget(offer, "min_spend", 0) or 0)
        if amount < min_spend:
            continue

        md = _offer_metadata(offer)
        emi_only = bool(md.get("emi_only") or _oget(offer, "emi_only", False))
        if emi_only:
            continue

        value = _offer_value(offer, amount)
        if value <= 0:
            continue

        offer_type = str(_oget(offer, "offer_type", "") or "").strip().lower()
        title = str(_oget(offer, "title", "") or "").strip()
        stackable = bool(_oget(offer, "stackable", False))

        kind = "offer_cashback" if offer_type in {"cashback", "points"} else "instant_discount"

        evidence.append(
            {
                "title": title,
                "offer_type": offer_type,
                "stackable": stackable,
                "value": round(value, 2),
                "kind": kind,
            }
        )

        if stackable:
            if kind == "offer_cashback":
                stackable_cashback += value
            else:
                stackable_instant += value
        else:
            non_stackable_candidates.append((value, kind, {"title": title, "offer_type": offer_type}))

    non_stackable_instant = 0.0
    non_stackable_cashback = 0.0
    if non_stackable_candidates:
        # Pick single best non-stackable offer.
        best_value, best_kind, _ = max(non_stackable_candidates, key=lambda x: (x[0], x[1]))
        if best_kind == "offer_cashback":
            non_stackable_cashback = best_value
        else:
            non_stackable_instant = best_value

    instant_discount = stackable_instant + non_stackable_instant
    offer_cashback = stackable_cashback + non_stackable_cashback

    return instant_discount, offer_cashback, evidence


def compute_card_value(card: Dict, amount: float, category: str, offers: Iterable[Any]) -> Dict[str, Any]:
    instant_discount, offer_cashback, offer_evidence = _apply_offer_components(card, amount, offers)

    cashback = compute_cashback(card, amount, category)
    reward_value = compute_reward_value(card, amount, category)
    perk_value = compute_perk_value(card, category)

    total_value = instant_discount + offer_cashback + cashback + reward_value + perk_value

    return {
        "total_value": round(total_value, 2),
        "breakdown": {
            "instant_discount": round(instant_discount, 2),
            "offer_cashback": round(offer_cashback, 2),
            "card_cashback": round(cashback, 2),
            "reward_value": round(reward_value, 2),
            "perk_value": round(perk_value, 2),
        },
        "evidence": offer_evidence,
    }


def evaluate_cards(cards: List[Dict[str, Any]], amount: float, category: str, offers: Iterable[Any]) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    results: List[Dict[str, Any]] = []

    for card in cards:
        card_name = str(card.get("card_name") or "").strip()
        if not card_name:
            continue

        value_data = compute_card_value(card, amount, category, offers)
        results.append(
            {
                "card": card_name,
                "issuer": str(card.get("issuer") or ""),
                "network": str(card.get("network") or ""),
                "total_value": float(value_data["total_value"]),
                "breakdown": value_data["breakdown"],
                "evidence": value_data.get("evidence", []),
            }
        )

    if not results:
        return None, []

    # Deterministic tie-break by card name.
    best = max(results, key=lambda x: (x["total_value"], x["card"]))
    return best, results
