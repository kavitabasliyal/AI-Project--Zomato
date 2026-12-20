"""Deduplicate Zomato listings into one serving row per restaurant.

Group key and stable id both use ``lower(name)|lower(address)``. The pipe is
the field separator in that string; a pipe character inside the name or
address is part of that field and does not start a new group. Query strings
on ``url`` are stripped from the stored link and are not part of the id.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import pandas as pd

from app.ingestion.snippets import cap_dishes, extract_review_snippets

# Id material: first 16 hex chars of SHA-256 over this exact pattern.
ID_KEY_TEMPLATE = "{name}|{address}"

OUTPUT_COLUMNS = [
    "id",
    "name",
    "url",
    "address",
    "location",
    "listed_areas",
    "cuisines",
    "cost_for_two",
    "rating",
    "votes",
    "rest_type",
    "online_order",
    "book_table",
    "dishes",
    "listed_types",
    "review_snippets",
]

# Never carried into the serving catalog.
_DROP_COLUMNS = frozenset({"phone", "menu_item", "reviews_list"})


def make_restaurant_id(name: str, address: str) -> str:
    """Return the stable 16-hex restaurant id for a name and address."""
    key = ID_KEY_TEMPLATE.format(name=name.lower(), address=address.lower())
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def normalize_group_key(name: str, address: str) -> str:
    """Return the dedupe group key for a name and address."""
    return ID_KEY_TEMPLATE.format(
        name=str(name).strip().lower(),
        address=str(address).strip().lower(),
    )


def strip_url_query(url: object) -> str:
    """Remove the query string and fragment from a restaurant URL."""
    if url is None or (isinstance(url, float) and pd.isna(url)):
        return ""
    text = str(url).strip()
    if not text:
        return ""
    parts = urlsplit(text)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def dedupe_restaurants(frame: pd.DataFrame) -> pd.DataFrame:
    """Collapse duplicate listings into one row per restaurant.

    Expected columns (after Phase 1 cleaning): ``name``, ``address``, ``url``,
    ``location``, ``listed_city`` (or ``listed_in(city)``), ``cuisines``,
    ``cost_for_two``, ``rating``, ``votes``, ``rest_type``, ``online_order``,
    ``book_table``, ``dishes``, ``listed_type`` (or ``listed_in(type)``),
    and optional ``reviews_list``.

    Phone numbers, menu dumps, and the raw ``reviews_list`` are absent from
    the returned frame.
    """
    if frame.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    working = _normalize_input(frame)
    working["_group"] = [
        normalize_group_key(name, address)
        for name, address in zip(working["name"], working["address"], strict=True)
    ]
    working["_order"] = range(len(working))

    merged_rows = [
        _merge_group(group)
        for _, group in working.groupby("_group", sort=False)
    ]
    result = pd.DataFrame(merged_rows, columns=OUTPUT_COLUMNS)
    return result.reset_index(drop=True)


def _normalize_input(frame: pd.DataFrame) -> pd.DataFrame:
    working = frame.copy()
    renames = {
        "listed_in(city)": "listed_city",
        "listed_in(type)": "listed_type",
    }
    working = working.rename(columns={src: dst for src, dst in renames.items() if src in working.columns})

    defaults: dict[str, Any] = {
        "name": "",
        "address": "",
        "url": "",
        "location": "",
        "listed_city": "",
        "cuisines": None,
        "cost_for_two": None,
        "rating": None,
        "votes": 0,
        "rest_type": None,
        "online_order": False,
        "book_table": False,
        "dishes": None,
        "listed_type": "",
        "reviews_list": None,
    }
    for column, default in defaults.items():
        if column not in working.columns:
            working[column] = default

    working["name"] = working["name"].fillna("").astype(str)
    working["address"] = working["address"].fillna("").astype(str)
    working["url"] = working["url"].map(strip_url_query)
    working["location"] = working["location"].fillna("").astype(str)
    working["listed_city"] = working["listed_city"].fillna("").map(_as_optional_str)
    working["listed_type"] = working["listed_type"].fillna("").map(_as_optional_str)
    working["cuisines"] = working["cuisines"].map(_as_str_list)
    working["dishes"] = working["dishes"].map(_as_str_list)
    working["votes"] = pd.to_numeric(working["votes"], errors="coerce").fillna(0).astype(int)
    working["online_order"] = working["online_order"].fillna(False).astype(bool)
    working["book_table"] = working["book_table"].fillna(False).astype(bool)
    return working


def _merge_group(group: pd.DataFrame) -> dict[str, Any]:
    ordered = group.sort_values(
        by=["votes", "rating", "_order"],
        ascending=[False, False, True],
        na_position="last",
        kind="mergesort",
    )
    base = ordered.iloc[0]

    cuisines = _union_lists(ordered["cuisines"])
    dishes = cap_dishes(_union_lists(ordered["dishes"]))
    listed_types = _union_lists(
        [[value] for value in ordered["listed_type"].tolist() if value]
    )
    listed_areas = _union_lists(
        [[value] for value in ordered["listed_city"].tolist() if value]
    )

    name = str(base["name"])
    address = str(base["address"])
    snippets = extract_review_snippets(base.get("reviews_list"))

    return {
        "id": make_restaurant_id(name, address),
        "name": name,
        "url": strip_url_query(base.get("url", "")),
        "address": address,
        "location": str(base.get("location") or ""),
        "listed_areas": listed_areas,
        "cuisines": cuisines,
        "cost_for_two": _first_not_null(ordered["cost_for_two"]),
        "rating": _max_rating(ordered["rating"]),
        "votes": int(base["votes"]),
        "rest_type": _as_optional_str(base.get("rest_type")),
        "online_order": bool(ordered["online_order"].astype(bool).any()),
        "book_table": bool(ordered["book_table"].astype(bool).any()),
        "dishes": dishes,
        "listed_types": listed_types,
        "review_snippets": snippets,
    }


def _as_str_list(value: object) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [text]


def _as_optional_str(value: object) -> Optional[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


def _union_lists(values: Any) -> list[str]:
    seen: list[str] = []
    membership: set[str] = set()
    for value in values:
        items = value if isinstance(value, list) else _as_str_list(value)
        for item in items:
            if item not in membership:
                membership.add(item)
                seen.append(item)
    return seen


def _first_not_null(series: pd.Series) -> Optional[int]:
    for value in series:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _max_rating(series: pd.Series) -> Optional[float]:
    best: Optional[float] = None
    for value in series:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            continue
        try:
            rating = float(value)
        except (TypeError, ValueError):
            continue
        if best is None or rating > best:
            best = rating
    return best
