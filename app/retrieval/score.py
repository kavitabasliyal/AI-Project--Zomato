"""Deterministic candidate scoring and soft-preference bonuses."""

from __future__ import annotations

import math
import re
from typing import Any, Iterable, Optional, Union

from app.catalog.store import restaurant_from_row
from app.models import Restaurant

SOFT_BONUS_CAP = 0.4

_QUICK_RE = re.compile(r"\b(quick|fast|takeaway)\b", re.IGNORECASE)
_FAMILY_RE = re.compile(r"\b(family|group|kids)\b", re.IGNORECASE)
_BUFFET_RE = re.compile(r"\bbuffet\b", re.IGNORECASE)


def soft_bonus(notes: str, restaurant: Restaurant) -> float:
    """Compute the soft-preference bonus for one restaurant, capped at 0.4."""
    text = notes or ""
    bonus = 0.0

    if _QUICK_RE.search(text) and _matches_quick(restaurant):
        bonus += 0.15
    if _FAMILY_RE.search(text) and _matches_family(restaurant):
        bonus += 0.15
    if _BUFFET_RE.search(text) and _has_listed_type(restaurant, "Buffet"):
        bonus += 0.10

    return min(bonus, SOFT_BONUS_CAP)


def score_restaurant(restaurant: Restaurant, notes: str = "") -> float:
    """``(rating or 0) * log(1 + votes) + soft_bonus``."""
    rating = restaurant.rating if restaurant.rating is not None else 0.0
    votes = restaurant.votes if restaurant.votes is not None else 0
    return rating * math.log(1 + max(votes, 0)) + soft_bonus(notes, restaurant)


def rank_candidates(
    restaurants: Iterable[Union[Restaurant, dict[str, Any]]],
    notes: str = "",
    *,
    limit: Optional[int] = None,
) -> list[Restaurant]:
    """Sort restaurants by score descending. Ties keep input order (stable)."""
    items: list[tuple[int, float, Restaurant]] = []
    for index, raw in enumerate(restaurants):
        restaurant = (
            raw if isinstance(raw, Restaurant) else restaurant_from_row(raw)
        )
        items.append((index, score_restaurant(restaurant, notes), restaurant))

    items.sort(key=lambda item: (-item[1], item[0]))
    ranked = [item[2] for item in items]
    if limit is None:
        return ranked
    if limit <= 0:
        return []
    return ranked[:limit]


def _matches_quick(restaurant: Restaurant) -> bool:
    if restaurant.online_order:
        return True
    if restaurant.rest_type and "quick bites" in restaurant.rest_type.casefold():
        return True
    return _has_listed_type(restaurant, "Delivery")


def _matches_family(restaurant: Restaurant) -> bool:
    if restaurant.book_table:
        return True
    if restaurant.rest_type and "casual dining" in restaurant.rest_type.casefold():
        return True
    return _has_listed_type(restaurant, "Buffet")


def _has_listed_type(restaurant: Restaurant, needle: str) -> bool:
    target = needle.casefold()
    return any(str(item).casefold() == target for item in restaurant.listed_types)
