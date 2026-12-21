"""Build chat messages for the ranking LLM."""

from __future__ import annotations

import json
from typing import Any

from app.models import Preferences, Restaurant

SYSTEM_MESSAGE = """You are a restaurant recommendation assistant.
Rank only the supplied candidates.
Return JSON only, matching this schema:
{
  "summary": "One or two sentences comparing the set.",
  "recommendations": [
    {
      "restaurant_id": "<id from a candidate>",
      "rank": 1,
      "explanation": "Why this place fits these preferences."
    }
  ]
}
Copy restaurant_id from the candidate id field. Do not invent ids.
Write two or three sentences per explanation. Mention cuisine, cost, rating, votes, rest type, dishes, or a review snippet.
For a soft preference in notes, cite a supporting catalog field, or say the listing does not show evidence for it.
Leave out invented discounts, opening hours, distance, and awards.
"""

_CUISINE_RANKING = """The candidates already match the selected cuisine and the other hard filters.
Return exactly top_k recommendations, or every candidate when fewer than top_k are supplied.
Use the notes to order the list and to write explanations.
Do not stop short of top_k because a note is only a partial match."""

_NOTE_RANKING = """Return at most top_k recommendations.
Include a place only when it fits the preferences, especially the notes.
Fewer than top_k is correct when the other candidates do not fit. Do not add places just to fill the list."""


def compact_candidate(restaurant: Restaurant) -> dict[str, Any]:
    """Serialize a restaurant for the prompt. Omit address, URL, and phone."""
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "location": restaurant.location,
        "cuisines": list(restaurant.cuisines),
        "cost_for_two": restaurant.cost_for_two,
        "rating": restaurant.rating,
        "votes": restaurant.votes,
        "rest_type": restaurant.rest_type,
        "online_order": restaurant.online_order,
        "book_table": restaurant.book_table,
        "listed_types": list(restaurant.listed_types),
        "dishes": list(restaurant.dishes[:5]),
        "review_snippets": list(restaurant.review_snippets[:1]),
    }


def build_messages(
    preferences: Preferences,
    candidates: list[Restaurant],
    top_k: int,
) -> list[dict[str, str]]:
    """Build system and user messages for LLMClient.complete."""
    payload = {
        "preferences": preferences.model_dump(mode="json"),
        "top_k": top_k,
        "candidates": [compact_candidate(item) for item in candidates],
    }
    ranking = _CUISINE_RANKING if preferences.cuisines else _NOTE_RANKING
    return [
        {"role": "system", "content": f"{SYSTEM_MESSAGE}{ranking}"},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
