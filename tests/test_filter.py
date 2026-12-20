"""Phase 5: hard filters, relaxation order, and soft-bonus scoring."""

from __future__ import annotations

import pandas as pd

from app.models import BudgetBand, Preferences
from app.retrieval.filter import (
    NOTE_BUDGET_WIDENED,
    NOTE_CUISINE_DROPPED,
    NOTE_CUISINE_WIDENED,
    NOTE_RATING_LOWERED,
    _matches_cuisine,
    retrieve_candidates,
)
from app.retrieval.score import rank_candidates, score_restaurant, soft_bonus
from app.catalog.store import restaurant_from_row


CUTS = (400, 700)


def _row(
    restaurant_id: str,
    *,
    location: str = "Banashankari",
    listed_areas: list[str] | None = None,
    cuisines: list[str] | None = None,
    cost_for_two: int | None = 500,
    rating: float | None = 4.0,
    votes: int = 100,
    rest_type: str | None = "Casual Dining",
    online_order: bool = False,
    book_table: bool = False,
    listed_types: list[str] | None = None,
) -> dict[str, object]:
    return {
        "id": restaurant_id,
        "name": f"Place {restaurant_id}",
        "url": "",
        "address": f"{restaurant_id} street",
        "location": location,
        "listed_areas": listed_areas if listed_areas is not None else [location],
        "cuisines": cuisines if cuisines is not None else ["Italian"],
        "cost_for_two": cost_for_two,
        "rating": rating,
        "votes": votes,
        "rest_type": rest_type,
        "online_order": online_order,
        "book_table": book_table,
        "dishes": [],
        "listed_types": listed_types if listed_types is not None else ["Dine-out"],
        "review_snippets": [],
    }


def _frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_locality_case_insensitive_and_listed_areas() -> None:
    frame = _frame(
        [
            _row("loc1", location="Banashankari"),
            _row(
                "loc2",
                location="BTM",
                listed_areas=["Banashankari", "BTM"],
            ),
            _row("loc3", location="Jayanagar"),
        ]
    )
    prefs = Preferences(location="banashankari", cuisines=[])
    result = retrieve_candidates(frame, prefs, candidate_limit=15, budget_cuts=CUTS)
    ids = {item.id for item in result.candidates}
    assert ids == {"loc1", "loc2"}


def test_parent_locality_includes_its_blocks() -> None:
    frame = _frame(
        [
            _row("plain", location="Koramangala", cuisines=["Ice Cream"]),
            _row("fifth", location="Koramangala 5th Block", cuisines=["Ice Cream"]),
            _row("seventh", location="Koramangala 7th Block", cuisines=["Ice Cream"]),
            _row("elsewhere", location="Indiranagar", cuisines=["Ice Cream"]),
        ]
    )
    parent = retrieve_candidates(
        frame,
        Preferences(location="Koramangala", cuisines=["Ice Cream"]),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert {item.id for item in parent.candidates} == {"plain", "fifth", "seventh"}

    block = retrieve_candidates(
        frame,
        Preferences(location="Koramangala 5th Block", cuisines=["Ice Cream"]),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert {item.id for item in block.candidates} == {"fifth"}


def test_cuisine_intersection_and_any() -> None:
    frame = _frame(
        [
            _row("c1", cuisines=["Cafe", "Italian"]),
            _row("c2", cuisines=["Thai"]),
            _row("c3", cuisines=["Italian"]),
        ]
    )
    # Limit equals the exact-match pool so relaxation does not widen cuisine.
    with_cuisine = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", cuisines=["Italian"]),
        candidate_limit=2,
        budget_cuts=CUTS,
    )
    assert {item.id for item in with_cuisine.candidates} == {"c1", "c3"}
    assert with_cuisine.relaxations == []

    any_cuisine = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", cuisines=[]),
        candidate_limit=3,
        budget_cuts=CUTS,
    )
    assert {item.id for item in any_cuisine.candidates} == {"c1", "c2", "c3"}


def test_rating_floor_and_include_unrated() -> None:
    frame = _frame(
        [
            _row("r1", rating=3.5),
            _row("r2", rating=3.4),
            _row("r3", rating=None),
        ]
    )
    strict = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", min_rating=3.5, include_unrated=False),
        candidate_limit=1,
        budget_cuts=CUTS,
    )
    assert [item.id for item in strict.candidates] == ["r1"]
    assert strict.relaxations == []

    with_unrated = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", min_rating=3.5, include_unrated=True),
        candidate_limit=2,
        budget_cuts=CUTS,
    )
    assert {item.id for item in with_unrated.candidates} == {"r1", "r3"}


def test_budget_edges_and_missing_cost() -> None:
    # low: <=400, medium: 401-700, high: >700
    frame = _frame(
        [
            _row("b1", cost_for_two=400),
            _row("b2", cost_for_two=401),
            _row("b3", cost_for_two=700),
            _row("b4", cost_for_two=701),
            _row("b5", cost_for_two=None),
        ]
    )
    low = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", budget=BudgetBand.LOW),
        candidate_limit=1,
        budget_cuts=CUTS,
    )
    assert [item.id for item in low.candidates] == ["b1"]
    assert low.relaxations == []

    medium = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", budget=BudgetBand.MEDIUM),
        candidate_limit=2,
        budget_cuts=CUTS,
    )
    assert {item.id for item in medium.candidates} == {"b2", "b3"}

    high = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", budget=BudgetBand.HIGH),
        candidate_limit=1,
        budget_cuts=CUTS,
    )
    assert [item.id for item in high.candidates] == ["b4"]

    any_budget = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", budget=None),
        candidate_limit=5,
        budget_cuts=CUTS,
    )
    assert {item.id for item in any_budget.candidates} == {
        "b1",
        "b2",
        "b3",
        "b4",
        "b5",
    }


def test_thai_does_not_widen_to_mithai() -> None:
    assert _matches_cuisine(["Mithai"], ["Thai"], "substring") is False
    assert _matches_cuisine(["North Indian"], ["Indian"], "substring") is True
    assert _matches_cuisine(["Thai", "Chinese"], ["Thai"], "exact") is True


def test_cuisine_widens_before_locality_is_abandoned() -> None:
    rows = [
        _row("exact", cuisines=["Italian"], rating=4.5, votes=200),
        _row("sub", cuisines=["North Indian"], rating=4.4, votes=180),
        _row("other_cuisine", cuisines=["Thai"], rating=4.3, votes=160),
        _row("elsewhere", location="BTM", cuisines=["Italian"], rating=4.9, votes=900),
    ]
    # Pad so exact Italian alone is under the limit and forces widening.
    for index in range(20):
        rows.append(
            _row(
                f"pad{index}",
                location="Jayanagar",
                cuisines=["Italian"],
                rating=4.0,
                votes=10,
            )
        )
    frame = _frame(rows)
    result = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", cuisines=["Indian"], min_rating=3.5),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    ids = {item.id for item in result.candidates}
    assert "elsewhere" not in ids
    assert NOTE_CUISINE_WIDENED in result.relaxations
    assert "sub" in ids


def test_relaxation_stops_when_pool_is_large_enough() -> None:
    rows = [
        _row(f"n{index}", cuisines=["North Indian"], rating=4.0, votes=50 + index)
        for index in range(15)
    ]
    rows.append(_row("thai", cuisines=["Thai"], rating=4.9, votes=900))
    frame = _frame(rows)
    result = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", cuisines=["Indian"]),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert NOTE_CUISINE_WIDENED in result.relaxations
    assert NOTE_CUISINE_DROPPED not in result.relaxations
    assert NOTE_RATING_LOWERED not in result.relaxations
    assert "thai" not in {item.id for item in result.candidates}


def test_chosen_cuisine_stays_when_the_pool_is_short() -> None:
    frame = _frame(
        [
            _row(
                "gelato",
                cuisines=["Ice Cream"],
                rating=3.2,
                cost_for_two=500,
                votes=40,
            ),
            _row(
                "thai",
                cuisines=["Thai"],
                rating=4.8,
                cost_for_two=200,
                votes=400,
            ),
        ]
    )
    result = retrieve_candidates(
        frame,
        Preferences(
            location="Banashankari",
            cuisines=["Ice Cream"],
            min_rating=3.5,
            budget=BudgetBand.LOW,
        ),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert [item.id for item in result.candidates] == ["gelato"]
    assert result.relaxations == [
        NOTE_CUISINE_WIDENED,
        NOTE_RATING_LOWERED,
        NOTE_BUDGET_WIDENED,
    ]


def test_empty_pool_keeps_locality_fixed() -> None:
    frame = _frame([_row("x", location="BTM", cuisines=["Italian"])])
    result = retrieve_candidates(
        frame,
        Preferences(location="Banashankari", cuisines=["Italian"]),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert result.candidates == []


def test_soft_bonus_capped_and_applied_once() -> None:
    restaurant = restaurant_from_row(
        _row(
            "soft",
            rest_type="Quick Bites",
            online_order=True,
            book_table=True,
            listed_types=["Delivery", "Buffet"],
        )
    )
    bonus = soft_bonus("QUICK service for family buffet night", restaurant)
    assert bonus == 0.4


def test_soft_bonus_does_not_leapfrog_large_rating_gap() -> None:
    high = restaurant_from_row(
        _row("high", rating=4.8, votes=100, rest_type="Fine Dining")
    )
    low = restaurant_from_row(
        _row(
            "low",
            rating=3.1,
            votes=100,
            rest_type="Quick Bites",
            online_order=True,
            book_table=True,
            listed_types=["Delivery", "Buffet"],
        )
    )
    notes = "quick family buffet"
    assert soft_bonus(notes, low) == 0.4
    assert soft_bonus(notes, high) == 0.0
    ranked = rank_candidates([low, high], notes)
    assert [item.id for item in ranked] == ["high", "low"]
    assert score_restaurant(high, notes) > score_restaurant(low, notes)


def test_candidate_limit_truncates_by_score() -> None:
    rows = [
        _row(f"s{index}", rating=4.0, votes=index * 10)
        for index in range(1, 21)
    ]
    frame = _frame(rows)
    result = retrieve_candidates(
        frame,
        Preferences(location="Banashankari"),
        candidate_limit=15,
        budget_cuts=CUTS,
    )
    assert len(result.candidates) == 15
    assert result.candidates[0].id == "s20"
    assert result.relaxations == []
