"""Parsers that turn raw Zomato field strings into typed values."""

from __future__ import annotations

import math
import re
from typing import Optional

import pandas as pd

_MISSING_TOKENS = frozenset(
    {
        "",
        "-",
        "nan",
        "null",
        "none",
        "na",
        "n/a",
    }
)

_RATING_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:/\s*5)?\s*$", re.IGNORECASE)
_COST_NUMERIC_RE = re.compile(r"[^0-9.]")
_VOTES_DIGITS_RE = re.compile(r"[^0-9]")


def _as_text(value: object) -> Optional[str]:
    """Normalize a raw cell to stripped text, or None when missing."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    if text.lower() in _MISSING_TOKENS:
        return None
    return text


def parse_rating(value: object) -> Optional[float]:
    """Parse a Zomato rate string into a float in [0, 5], else None."""
    text = _as_text(value)
    if text is None:
        return None
    if text.lower() == "new":
        return None

    match = _RATING_RE.match(text)
    if not match:
        return None

    rating = float(match.group(1))
    if rating < 0 or rating > 5:
        return None
    return rating


def parse_cost(value: object) -> Optional[int]:
    """Parse approx cost for two into an integer rupee amount, else None.

    Commas and currency symbols are stripped. A decimal value keeps the
    integer part only (``800.5`` becomes ``800``). Unparseable values stay
    missing and do not raise.
    """
    text = _as_text(value)
    if text is None:
        return None

    cleaned = text.replace(",", "")
    cleaned = _COST_NUMERIC_RE.sub("", cleaned)
    if cleaned in {"", "."}:
        return None

    try:
        amount = int(float(cleaned))
    except ValueError:
        return None

    if amount < 0:
        return None
    return amount


def parse_votes(value: object) -> int:
    """Parse vote count as a non-negative int. Missing or negative becomes 0."""
    if value is None:
        return 0
    if isinstance(value, float) and math.isnan(value):
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return max(int(value), 0)

    text = _as_text(value)
    if text is None:
        return 0

    # A leading minus means a negative count; treat as 0 before stripping signs.
    if text.startswith("-"):
        return 0

    digits = _VOTES_DIGITS_RE.sub("", text.replace(",", ""))
    if not digits:
        return 0

    try:
        votes = int(digits)
    except ValueError:
        return 0
    return max(votes, 0)


def parse_list_field(value: object) -> list[str]:
    """Split a comma-separated cuisine or dish string into trimmed tokens."""
    text = _as_text(value)
    if text is None:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def parse_yes_no(value: object) -> bool:
    """Return True only when the value is Yes (case-insensitive)."""
    text = _as_text(value)
    if text is None:
        return False
    return text.lower() == "yes"


def repair_name(value: object) -> str:
    """Strip a name and repair obvious Latin-1/UTF-8 mojibake when possible."""
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""

    original = str(value).strip()
    if not original:
        return ""

    try:
        repaired = original.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return original

    if not repaired or repaired == original:
        return original

    # Keep the original when the round trip is still unreadable control noise.
    if any(ord(char) < 32 and char not in "\t\n\r" for char in repaired):
        return original

    return repaired


def _strip_optional_text(value: object) -> Optional[str]:
    """Strip a cell to optional text, treating blanks and null tokens as missing."""
    return _as_text(value)


def clean_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Apply Phase 1 parsers and rename source columns for dedupe.

    Source columns come from the Hugging Face Zomato train split. Phone numbers
    and menu dumps are dropped. ``reviews_list`` is kept until dedupe mines
    snippets.
    """
    if frame.empty:
        return pd.DataFrame(
            columns=[
                "name",
                "address",
                "url",
                "location",
                "listed_city",
                "cuisines",
                "cost_for_two",
                "rating",
                "votes",
                "rest_type",
                "online_order",
                "book_table",
                "dishes",
                "listed_type",
                "reviews_list",
            ]
        )

    source = frame

    def col(*names: str) -> pd.Series:
        for name in names:
            if name in source.columns:
                return source[name]
        return pd.Series([None] * len(source), index=source.index)

    # Assign list columns directly so missing cost/rating stay None. Series.map
    # would coerce those Nones to float NaN.
    cost_values = [
        parse_cost(value)
        for value in col("approx_cost(for two people)", "cost_for_two").tolist()
    ]
    rating_values = [
        parse_rating(value) for value in col("rate", "rating").tolist()
    ]
    listed_city_values = [
        _strip_optional_text(value)
        for value in col("listed_in(city)", "listed_city").tolist()
    ]
    rest_type_values = [
        _strip_optional_text(value) for value in col("rest_type").tolist()
    ]
    listed_type_values = [
        _strip_optional_text(value)
        for value in col("listed_in(type)", "listed_type").tolist()
    ]

    cleaned = pd.DataFrame(
        {
            "name": [repair_name(value) for value in col("name").tolist()],
            "address": [
                _strip_optional_text(value) or "" for value in col("address").tolist()
            ],
            "url": [_strip_optional_text(value) or "" for value in col("url").tolist()],
            "location": [
                _strip_optional_text(value) or "" for value in col("location").tolist()
            ],
            "cuisines": [parse_list_field(value) for value in col("cuisines").tolist()],
            "votes": [parse_votes(value) for value in col("votes").tolist()],
            "online_order": [
                parse_yes_no(value) for value in col("online_order").tolist()
            ],
            "book_table": [parse_yes_no(value) for value in col("book_table").tolist()],
            "dishes": [
                parse_list_field(value)
                for value in col("dish_liked", "dishes").tolist()
            ],
            "reviews_list": col("reviews_list").tolist(),
        }
    )
    # Assign nullable fields after construction so None is not coerced to NaN.
    cleaned["listed_city"] = pd.Series(listed_city_values, dtype=object)
    cleaned["cost_for_two"] = pd.Series(cost_values, dtype=object)
    cleaned["rating"] = pd.Series(rating_values, dtype=object)
    cleaned["rest_type"] = pd.Series(rest_type_values, dtype=object)
    cleaned["listed_type"] = pd.Series(listed_type_values, dtype=object)
    return cleaned.reset_index(drop=True)
