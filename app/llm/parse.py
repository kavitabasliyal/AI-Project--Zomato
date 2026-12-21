"""Validate and normalize LLM ranking JSON against the candidate shortlist."""

from __future__ import annotations

import json
from typing import Any, Union

from pydantic import BaseModel, Field

from app.models import Restaurant

SUMMARY_MAX = 600
EXPLANATION_MAX = 500

FALLBACK_SUMMARY = (
    "Ranked from rating and number of votes in the filtered catalog. "
    "The language model did not return a usable ranking."
)


class ParsedItem(BaseModel):
    """One ranked recommendation after parse validation."""

    restaurant_id: str
    rank: int
    explanation: str
    from_model: bool = True


class ParseResult(BaseModel):
    """Parsed ranking ready for card hydration."""

    summary: str = ""
    recommendations: list[ParsedItem] = Field(default_factory=list)
    model_kept: int = 0


def _catalog_facts(restaurant: Restaurant) -> str:
    rating_text = (
        f"{restaurant.rating:.1f}"
        if restaurant.rating is not None
        else "Not rated"
    )
    if restaurant.cost_for_two is not None:
        cost_part = f"about ₹{restaurant.cost_for_two} for two"
    else:
        cost_part = "cost not listed"
    return f"Rating {rating_text} from {restaurant.votes} votes, {cost_part}."


def fill_explanation(restaurant: Restaurant) -> str:
    """Template explanation used when the model ranking is unusable."""
    return (
        "Included from the catalog ranking because the model response omitted it. "
        f"{_catalog_facts(restaurant)}"
    )


def cuisine_fill_explanation(restaurant: Restaurant) -> str:
    """Catalog facts for a cuisine match the model left out of a full shortlist."""
    cuisines = ", ".join(restaurant.cuisines) if restaurant.cuisines else "the selected cuisine"
    return f"Matches the selected filters. {cuisines}. {_catalog_facts(restaurant)}"


def _cap(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip()


def _as_mapping(raw: Union[str, dict[str, Any]]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("LLM JSON root must be an object")
    return data


def parse_llm_response(
    raw: Union[str, dict[str, Any]],
    candidates: list[Restaurant],
    top_k: int,
) -> ParseResult:
    """Keep known ids, drop duplicates, and cut to top_k.

    A shorter model list is kept as-is. Places the model left out are not
    added back. The deterministic shortlist is used only when the model
    returned no known restaurant id.
    """
    if top_k <= 0:
        return ParseResult(summary=FALLBACK_SUMMARY, recommendations=[], model_kept=0)

    by_id = {item.id: item for item in candidates}
    det_index = {item.id: index for index, item in enumerate(candidates)}

    try:
        data = _as_mapping(raw)
    except (json.JSONDecodeError, ValueError, TypeError):
        return _deterministic_result(candidates, top_k)

    summary_raw = data.get("summary", "")
    if not isinstance(summary_raw, str):
        summary_raw = ""
    summary = _cap(summary_raw, SUMMARY_MAX)

    recommendations_raw = data.get("recommendations", [])
    if not isinstance(recommendations_raw, list):
        recommendations_raw = []

    kept: list[ParsedItem] = []
    seen: set[str] = set()
    for entry in recommendations_raw:
        if not isinstance(entry, dict):
            continue
        restaurant_id = entry.get("restaurant_id")
        if not isinstance(restaurant_id, str) or restaurant_id not in by_id:
            continue
        if restaurant_id in seen:
            continue
        seen.add(restaurant_id)

        rank_val = entry.get("rank", len(kept) + 1)
        try:
            rank = int(rank_val)
        except (TypeError, ValueError):
            rank = len(kept) + 1

        explanation_raw = entry.get("explanation", "")
        if not isinstance(explanation_raw, str) or not explanation_raw.strip():
            explanation = fill_explanation(by_id[restaurant_id])
        else:
            explanation = _cap(explanation_raw, EXPLANATION_MAX)
            if not explanation:
                explanation = fill_explanation(by_id[restaurant_id])

        kept.append(
            ParsedItem(
                restaurant_id=restaurant_id,
                rank=rank,
                explanation=explanation,
                from_model=True,
            )
        )

    model_kept = len(kept)
    kept.sort(
        key=lambda item: (item.rank, det_index.get(item.restaurant_id, 10**9))
    )

    # Only a failed ranking is filled from score order. A deliberate short
    # list (for example two dosa places, and not the ice-cream shops) stays short.
    if model_kept == 0:
        for candidate in candidates:
            if len(kept) >= top_k:
                break
            if candidate.id in seen:
                continue
            seen.add(candidate.id)
            kept.append(
                ParsedItem(
                    restaurant_id=candidate.id,
                    rank=len(kept) + 1,
                    explanation=fill_explanation(candidate),
                    from_model=False,
                )
            )

    final = kept[:top_k]
    for index, item in enumerate(final, start=1):
        item.rank = index

    if not summary:
        summary = FALLBACK_SUMMARY if model_kept == 0 else (
            "Recommendations selected from the filtered catalog."
        )
        summary = _cap(summary, SUMMARY_MAX)

    return ParseResult(
        summary=summary,
        recommendations=final,
        model_kept=model_kept,
    )


def _deterministic_result(
    candidates: list[Restaurant],
    top_k: int,
) -> ParseResult:
    items = [
        ParsedItem(
            restaurant_id=candidate.id,
            rank=index,
            explanation=fill_explanation(candidate),
            from_model=False,
        )
        for index, candidate in enumerate(candidates[:top_k], start=1)
    ]
    return ParseResult(
        summary=FALLBACK_SUMMARY,
        recommendations=items,
        model_kept=0,
    )
