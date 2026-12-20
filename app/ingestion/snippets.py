"""Review-snippet mining and dish capping for the serving catalog."""

from __future__ import annotations

import ast
import math
import re
from typing import Optional

_RATED_PREFIX_RE = re.compile(r"^RATED\s*\n?\s*", re.IGNORECASE)
_RATED_LABEL_RE = re.compile(r"Rated\s+([0-9.]+)", re.IGNORECASE)
_MISSING_TOKENS = frozenset({"", "-", "nan", "null", "none", "na", "n/a", "[]"})

DEFAULT_MAX_SNIPPETS = 2
DEFAULT_MAX_SNIPPET_LEN = 240
DEFAULT_MAX_DISHES = 8


def cap_dishes(dishes: list[str], max_dishes: int = DEFAULT_MAX_DISHES) -> list[str]:
    """Keep at most ``max_dishes`` dish names, preserving order."""
    if not dishes:
        return []
    return list(dishes)[:max_dishes]


def extract_review_snippets(
    value: object,
    *,
    max_snippets: int = DEFAULT_MAX_SNIPPETS,
    max_len: int = DEFAULT_MAX_SNIPPET_LEN,
) -> list[str]:
    """Mine short review texts from a Zomato ``reviews_list`` cell.

    Accepts a Python list of ``(rating_label, text)`` pairs or the same value
    stored as a string. Malformed or empty input yields an empty list and
    never raises. Snippets are ordered by review rating descending, truncated
    to ``max_len``, with the ``RATED`` prefix removed.
    """
    pairs = _parse_review_pairs(value)
    if not pairs:
        return []

    ranked: list[tuple[float, int, str]] = []
    for index, (rating, text) in enumerate(pairs):
        cleaned = _clean_review_text(text, max_len=max_len)
        if not cleaned:
            continue
        ranked.append((rating, index, cleaned))

    ranked.sort(key=lambda item: (-item[0], item[1]))

    snippets: list[str] = []
    seen: set[str] = set()
    for _, _, text in ranked:
        if text in seen:
            continue
        seen.add(text)
        snippets.append(text)
        if len(snippets) >= max_snippets:
            break
    return snippets


def _parse_review_pairs(value: object) -> list[tuple[float, str]]:
    if value is None:
        return []
    if isinstance(value, float) and math.isnan(value):
        return []

    parsed: object = value
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in _MISSING_TOKENS:
            return []
        try:
            parsed = ast.literal_eval(text)
        except (SyntaxError, ValueError, MemoryError):
            return []

    if not isinstance(parsed, (list, tuple)):
        return []

    pairs: list[tuple[float, str]] = []
    for item in parsed:
        rating, text = _coerce_pair(item)
        if text is None:
            continue
        pairs.append((rating, text))
    return pairs


def _coerce_pair(item: object) -> tuple[float, Optional[str]]:
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        label, text = item[0], item[1]
        return _rating_from_label(label), str(text) if text is not None else None

    if isinstance(item, dict):
        label = item.get("rating") or item.get("rate") or item.get(0)
        text = item.get("review") or item.get("text") or item.get(1)
        if text is None:
            return 0.0, None
        return _rating_from_label(label), str(text)

    return 0.0, None


def _rating_from_label(label: object) -> float:
    if isinstance(label, (int, float)) and not isinstance(label, bool):
        if isinstance(label, float) and math.isnan(label):
            return 0.0
        return float(label)

    text = "" if label is None else str(label).strip()
    if not text:
        return 0.0

    match = _RATED_LABEL_RE.search(text)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return 0.0

    try:
        return float(text)
    except ValueError:
        return 0.0


def _clean_review_text(text: str, *, max_len: int) -> str:
    cleaned = _RATED_PREFIX_RE.sub("", text).strip()
    if not cleaned:
        return ""
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[:max_len]
