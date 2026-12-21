"""Recommendation service: retrieve, rank with the LLM, hydrate cards."""

from __future__ import annotations

import logging
from typing import Callable, Optional, Protocol

from app.catalog.store import CatalogStore
from app.config import Settings, get_settings
from app.llm.client import LLMClient
from app.llm.parse import (
    FALLBACK_SUMMARY,
    cuisine_fill_explanation,
    fill_explanation,
    parse_llm_response,
)
from app.llm.prompt import build_messages
from app.models import Card, Preferences, RecommendationResult, Restaurant
from app.retrieval.filter import retrieve_candidates

logger = logging.getLogger(__name__)


class PreferenceValidationError(ValueError):
    """Raised when a preference field is not present in the catalog."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        super().__init__(message)


class SupportsComplete(Protocol):
    """Minimal LLM client surface used by the service."""

    def complete(self, messages: list[dict[str, str]]) -> str: ...


class RecommendationService:
    """Owns filter, prompt, parse, and card assembly for one request."""

    def __init__(
        self,
        catalog: CatalogStore,
        llm: Optional[SupportsComplete] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.catalog = catalog
        self.settings = settings if settings is not None else get_settings()
        self.llm: SupportsComplete = (
            llm if llm is not None else LLMClient(settings=self.settings)
        )

    def recommend(self, preferences: Preferences) -> RecommendationResult:
        """Run the architecture request path and return hydrated cards."""
        self._validate_preferences(preferences)

        budget_cuts = self._budget_cuts()
        retrieval = retrieve_candidates(
            self.catalog.frame,
            preferences,
            candidate_limit=self.settings.candidate_limit,
            relax_until=self.settings.top_k,
            budget_cuts=budget_cuts,
        )

        if not retrieval.candidates:
            return RecommendationResult(
                summary=_empty_pool_summary(preferences),
                relaxations=list(retrieval.relaxations),
                used_fallback=False,
                recommendations=[],
            )

        used_fallback = False
        try:
            messages = build_messages(
                preferences,
                retrieval.candidates,
                self.settings.top_k,
            )
            raw = self.llm.complete(messages)
            parsed = parse_llm_response(
                raw,
                retrieval.candidates,
                self.settings.top_k,
            )
            if parsed.model_kept == 0:
                used_fallback = True
                logger.warning(
                    "Catalog ranking used: the model returned no known restaurant ids"
                )
        except Exception as exc:  # noqa: BLE001 - any client failure uses deterministic cards
            # LLMClient already retries once; fakes may raise other errors.
            logger.warning(
                "Catalog ranking used: language model call failed (%s: %s)",
                type(exc).__name__,
                exc,
            )
            used_fallback = True
            parsed = parse_llm_response(
                {"summary": "", "recommendations": []},
                retrieval.candidates,
                self.settings.top_k,
            )

        # A chosen cuisine already limited the pool, so a short model list is
        # topped up to TOP_K from that same pool. Notes without a cuisine can
        # stay short, which keeps a specific craving from being padded.
        top_up_cuisine = bool(preferences.cuisines) and parsed.model_kept > 0
        cards = self._hydrate(
            parsed.recommendations,
            retrieval.candidates,
            fill_shortfall=parsed.model_kept == 0 or top_up_cuisine,
            fill_text=(
                cuisine_fill_explanation if top_up_cuisine else fill_explanation
            ),
        )
        summary = parsed.summary if cards else FALLBACK_SUMMARY
        if used_fallback:
            summary = FALLBACK_SUMMARY

        return RecommendationResult(
            summary=summary,
            relaxations=list(retrieval.relaxations),
            used_fallback=used_fallback,
            recommendations=cards,
        )

    def _validate_preferences(self, preferences: Preferences) -> None:
        location_key = preferences.location.casefold()
        known_locations = {
            item.casefold(): item for item in self.catalog.locations()
        }
        if location_key not in known_locations:
            raise PreferenceValidationError(
                "location",
                f"Unknown locality: {preferences.location!r}",
            )

        known_cuisines = {
            str(item.get("name", "")).casefold(): str(item.get("name", ""))
            for item in self.catalog.cuisines()
            if isinstance(item, dict) and item.get("name")
        }
        for cuisine in preferences.cuisines:
            if cuisine.casefold() not in known_cuisines:
                raise PreferenceValidationError(
                    "cuisines",
                    f"Unknown cuisine: {cuisine!r}",
                )

    def _budget_cuts(self) -> Optional[tuple[int, int]]:
        bands = self.catalog.budget_bands()
        cuts = bands.get("cuts")
        if (
            isinstance(cuts, list)
            and len(cuts) == 2
            and all(isinstance(value, (int, float)) for value in cuts)
        ):
            return int(cuts[0]), int(cuts[1])
        return None

    def _hydrate(
        self,
        parsed_items: list,
        candidates: list[Restaurant],
        *,
        fill_shortfall: bool = False,
        fill_text: Callable[[Restaurant], str] = fill_explanation,
    ) -> list[Card]:
        by_id = {item.id: item for item in candidates}
        cards: list[Card] = []
        used_ids: set[str] = set()

        for item in parsed_items:
            restaurant = self.catalog.get_by_id(item.restaurant_id)
            if restaurant is None:
                restaurant = by_id.get(item.restaurant_id)
            if restaurant is None:
                continue
            used_ids.add(restaurant.id)
            cards.append(_card_from_restaurant(restaurant, item.rank, item.explanation))

        if fill_shortfall and len(cards) < self.settings.top_k:
            next_rank = len(cards) + 1
            for candidate in candidates:
                if len(cards) >= self.settings.top_k:
                    break
                if candidate.id in used_ids:
                    continue
                restaurant = self.catalog.get_by_id(candidate.id) or candidate
                used_ids.add(restaurant.id)
                cards.append(
                    _card_from_restaurant(
                        restaurant,
                        next_rank,
                        fill_text(restaurant),
                    )
                )
                next_rank += 1

        for index, card in enumerate(cards, start=1):
            card.rank = index
        return cards[: self.settings.top_k]


def _card_from_restaurant(
    restaurant: Restaurant,
    rank: int,
    explanation: str,
) -> Card:
    return Card(
        rank=rank,
        id=restaurant.id,
        name=restaurant.name,
        url=restaurant.url,
        address=restaurant.address,
        location=restaurant.location,
        cuisines=", ".join(restaurant.cuisines),
        rating=restaurant.rating,
        votes=restaurant.votes,
        cost_for_two=restaurant.cost_for_two,
        cost_label=_cost_label(restaurant.cost_for_two),
        explanation=explanation,
    )


def _cost_label(cost_for_two: Optional[int]) -> str:
    if cost_for_two is None:
        return "Cost not listed"
    return f"₹{cost_for_two} for two"


def _empty_pool_summary(preferences: Preferences) -> str:
    cuisine_part = (
        ", ".join(preferences.cuisines)
        if preferences.cuisines
        else "any cuisine"
    )
    budget_part = (
        preferences.budget.value if preferences.budget is not None else "any budget"
    )
    return (
        "No restaurants matched the filters: "
        f"location {preferences.location}, "
        f"cuisine {cuisine_part}, "
        f"minimum rating {preferences.min_rating:g}, "
        f"budget {budget_part}."
    )
