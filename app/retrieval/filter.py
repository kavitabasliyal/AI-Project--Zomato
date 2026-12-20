"""Hard filters and ordered relaxation to build a scored shortlist."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import pandas as pd

from app.catalog.store import restaurant_from_row
from app.ingestion.budget import assign_budget_band
from app.models import BudgetBand, Preferences, Restaurant
from app.retrieval.score import rank_candidates

BudgetCuts = tuple[int, int]

NOTE_CUISINE_WIDENED = "Cuisine was widened"
NOTE_CUISINE_DROPPED = "Cuisine filter was dropped"
NOTE_RATING_LOWERED = "Minimum rating was lowered by 0.3"
NOTE_BUDGET_WIDENED = "Budget was widened to a neighbouring band"

_NEIGHBOR_BANDS: dict[str, set[str]] = {
    BudgetBand.LOW.value: {BudgetBand.LOW.value, BudgetBand.MEDIUM.value},
    BudgetBand.MEDIUM.value: {
        BudgetBand.LOW.value,
        BudgetBand.MEDIUM.value,
        BudgetBand.HIGH.value,
    },
    BudgetBand.HIGH.value: {BudgetBand.MEDIUM.value, BudgetBand.HIGH.value},
}


@dataclass
class RetrievalResult:
    """Scored shortlist plus relaxation notes that actually ran."""

    candidates: list[Restaurant] = field(default_factory=list)
    relaxations: list[str] = field(default_factory=list)


def retrieve_candidates(
    frame: pd.DataFrame,
    preferences: Preferences,
    *,
    candidate_limit: int = 15,
    relax_until: Optional[int] = None,
    budget_cuts: Optional[BudgetCuts] = None,
) -> RetrievalResult:
    """Filter, relax until the shortlist target, then score and truncate.

    ``relax_until`` is how many matches are enough to keep the user's budget
    and cuisine. It defaults to ``candidate_limit``. The scored list is still
    cut to ``candidate_limit``.
    """
    if frame is None or frame.empty or candidate_limit <= 0:
        return RetrievalResult()

    target = candidate_limit if relax_until is None else max(0, relax_until)
    relaxations: list[str] = []
    cuisine_mode: str = "exact" if preferences.cuisines else "any"
    min_rating = preferences.min_rating
    budget_bands = _initial_budget_bands(preferences.budget)

    pool = _apply_filters(
        frame,
        preferences,
        cuisine_mode=cuisine_mode,
        min_rating=min_rating,
        budget_bands=budget_bands,
        budget_cuts=budget_cuts,
    )

    if len(pool) < target and preferences.cuisines:
        cuisine_mode = "substring"
        relaxations.append(NOTE_CUISINE_WIDENED)
        pool = _apply_filters(
            frame,
            preferences,
            cuisine_mode=cuisine_mode,
            min_rating=min_rating,
            budget_bands=budget_bands,
            budget_cuts=budget_cuts,
        )

    # A chosen cuisine stays on. A short pool is returned as-is rather than
    # filled with other food. Rating and budget may still loosen inside it.
    if len(pool) < target:
        min_rating = max(0.0, round(preferences.min_rating - 0.3, 10))
        relaxations.append(NOTE_RATING_LOWERED)
        pool = _apply_filters(
            frame,
            preferences,
            cuisine_mode=cuisine_mode,
            min_rating=min_rating,
            budget_bands=budget_bands,
            budget_cuts=budget_cuts,
        )

    if len(pool) < target and preferences.budget is not None:
        widened = _neighbor_bands(preferences.budget)
        if widened != budget_bands:
            budget_bands = widened
            relaxations.append(NOTE_BUDGET_WIDENED)
            pool = _apply_filters(
                frame,
                preferences,
                cuisine_mode=cuisine_mode,
                min_rating=min_rating,
                budget_bands=budget_bands,
                budget_cuts=budget_cuts,
            )

    if pool.empty:
        return RetrievalResult(candidates=[], relaxations=relaxations)

    restaurants = [restaurant_from_row(row) for row in pool.to_dict(orient="records")]
    ranked = rank_candidates(
        restaurants,
        preferences.notes,
        limit=candidate_limit,
    )
    return RetrievalResult(candidates=ranked, relaxations=relaxations)


def _apply_filters(
    frame: pd.DataFrame,
    preferences: Preferences,
    *,
    cuisine_mode: str,
    min_rating: float,
    budget_bands: Optional[set[str]],
    budget_cuts: Optional[BudgetCuts],
) -> pd.DataFrame:
    mask = frame.apply(
        lambda row: _row_matches(
            row,
            preferences,
            cuisine_mode=cuisine_mode,
            min_rating=min_rating,
            budget_bands=budget_bands,
            budget_cuts=budget_cuts,
        ),
        axis=1,
    )
    return frame.loc[mask].copy()


def _row_matches(
    row: pd.Series,
    preferences: Preferences,
    *,
    cuisine_mode: str,
    min_rating: float,
    budget_bands: Optional[set[str]],
    budget_cuts: Optional[BudgetCuts],
) -> bool:
    if not _matches_locality(row, preferences.location):
        return False
    if not _matches_cuisine(row.get("cuisines"), preferences.cuisines, cuisine_mode):
        return False
    if not _matches_rating(
        row.get("rating"),
        min_rating,
        include_unrated=preferences.include_unrated,
    ):
        return False
    if not _matches_budget(row.get("cost_for_two"), budget_bands, budget_cuts):
        return False
    return True


def _matches_locality(row: pd.Series, location: str) -> bool:
    """Match the locality, or a more specific name under it.

    ``Koramangala`` also covers ``Koramangala 5th Block``. A block name does
    not cover its siblings, and a shared prefix without a word break does
    not count (``BTM`` does not cover ``BTMLayout``).
    """
    if _same_or_more_specific(_as_text(row.get("location")), location):
        return True
    return any(
        _same_or_more_specific(area, location)
        for area in _as_str_list(row.get("listed_areas"))
    )


def _same_or_more_specific(candidate: str, selected: str) -> bool:
    folded = candidate.casefold()
    target = selected.casefold()
    if not folded or not target:
        return False
    return folded == target or folded.startswith(target + " ")


def _matches_cuisine(
    raw_cuisines: object,
    selected: Sequence[str],
    mode: str,
) -> bool:
    if mode == "any" or not selected:
        return True
    tokens = _as_str_list(raw_cuisines)
    if not tokens:
        return False
    selected_folded = [item.casefold() for item in selected if item and item.strip()]
    if not selected_folded:
        return True
    token_folded = [token.casefold() for token in tokens]

    if mode == "exact":
        token_set = set(token_folded)
        return any(item in token_set for item in selected_folded)

    # Word match: "Indian" fits "North Indian". "Thai" does not fit "Mithai".
    for needle in selected_folded:
        needle_words = _cuisine_words(needle)
        if not needle_words:
            continue
        for token in token_folded:
            token_words = _cuisine_words(token)
            if not token_words:
                continue
            if needle_words <= token_words or token_words <= needle_words:
                return True
    return False


def _matches_rating(
    rating: object,
    min_rating: float,
    *,
    include_unrated: bool,
) -> bool:
    parsed = _as_optional_float(rating)
    if parsed is None:
        return include_unrated
    return parsed >= min_rating


def _matches_budget(
    cost: object,
    budget_bands: Optional[set[str]],
    budget_cuts: Optional[BudgetCuts],
) -> bool:
    if budget_bands is None:
        return True
    band = assign_budget_band(cost, budget_cuts)
    if band is None:
        return False
    return band in budget_bands


def _initial_budget_bands(budget: Optional[BudgetBand]) -> Optional[set[str]]:
    if budget is None:
        return None
    return {budget.value}


def _neighbor_bands(budget: BudgetBand) -> set[str]:
    return set(_NEIGHBOR_BANDS[budget.value])


def _cuisine_words(text: str) -> set[str]:
    words: list[str] = []
    current: list[str] = []
    for char in text.casefold():
        if char.isalnum():
            current.append(char)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return set(words)


def _as_text(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def _as_str_list(value: object) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        try:
            value = value.tolist()
        except (TypeError, AttributeError, ValueError):
            pass
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = _as_text(value)
    return [text] if text else []


def _as_optional_float(value: object) -> Optional[float]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
