"""Phase 2 dedupe and review-snippet tests. No Hugging Face download."""

from __future__ import annotations

import pandas as pd

from app.ingestion.dedupe import (
    OUTPUT_COLUMNS,
    dedupe_restaurants,
    make_restaurant_id,
    normalize_group_key,
    strip_url_query,
)
from app.ingestion.snippets import cap_dishes, extract_review_snippets


def _row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "name": "Spice Elephant",
        "address": "2nd Floor, Banashankari, Bangalore",
        "url": "https://www.zomato.com/bangalore/spice-elephant",
        "location": "Banashankari",
        "listed_city": "Banashankari",
        "cuisines": ["Chinese"],
        "cost_for_two": 800,
        "rating": 4.1,
        "votes": 100,
        "rest_type": "Casual Dining",
        "online_order": False,
        "book_table": False,
        "dishes": ["Momos"],
        "listed_type": "Dine-out",
        "reviews_list": [],
        "phone": "080 12345678",
        "menu_item": ["Soup"],
    }
    base.update(overrides)
    return base


def test_three_listings_become_one_with_unioned_types() -> None:
    frame = pd.DataFrame(
        [
            _row(listed_type="Buffet", votes=50, cuisines=["Chinese"]),
            _row(listed_type="Dine-out", votes=800, cuisines=["North Indian"]),
            _row(listed_type="Delivery", votes=10, cuisines=["Thai"]),
        ]
    )
    result = dedupe_restaurants(frame)
    assert len(result) == 1
    restaurant = result.iloc[0]
    assert restaurant["votes"] == 800
    assert set(restaurant["listed_types"]) == {"Buffet", "Dine-out", "Delivery"}
    assert set(restaurant["cuisines"]) == {"Chinese", "North Indian", "Thai"}


def test_case_and_space_variants_group_together() -> None:
    frame = pd.DataFrame(
        [
            _row(name="Spice Elephant", votes=10),
            _row(name=" spice elephant ", votes=20),
        ]
    )
    result = dedupe_restaurants(frame)
    assert len(result) == 1
    assert result.iloc[0]["votes"] == 20


def test_same_name_different_addresses_stay_separate() -> None:
    frame = pd.DataFrame(
        [
            _row(address="Address A", votes=10),
            _row(address="Address B", votes=20),
        ]
    )
    result = dedupe_restaurants(frame)
    assert len(result) == 2


def test_vote_winner_is_base_row() -> None:
    frame = pd.DataFrame(
        [
            _row(votes=10, rest_type="Cafe"),
            _row(votes=800, rest_type="Casual Dining"),
            _row(votes=50, rest_type="Quick Bites"),
        ]
    )
    result = dedupe_restaurants(frame)
    assert result.iloc[0]["votes"] == 800
    assert result.iloc[0]["rest_type"] == "Casual Dining"


def test_vote_tie_prefers_higher_rating_then_stable_order() -> None:
    frame = pd.DataFrame(
        [
            _row(votes=100, rating=3.2, rest_type="A"),
            _row(votes=100, rating=4.6, rest_type="B"),
        ]
    )
    first = dedupe_restaurants(frame)
    second = dedupe_restaurants(frame)
    assert first.iloc[0]["rating"] == 4.6
    assert first.iloc[0]["rest_type"] == "B"
    assert first.iloc[0]["id"] == second.iloc[0]["id"]

    tied = pd.DataFrame(
        [
            _row(votes=100, rating=4.0, rest_type="First"),
            _row(votes=100, rating=4.0, rest_type="Second"),
        ]
    )
    assert dedupe_restaurants(tied).iloc[0]["rest_type"] == "First"
    assert dedupe_restaurants(tied).iloc[0]["rest_type"] == "First"


def test_split_facts_and_conflicting_flags() -> None:
    frame = pd.DataFrame(
        [
            _row(votes=800, cost_for_two=None, online_order=False, book_table=False),
            _row(votes=10, cost_for_two=600, online_order=True, book_table=False),
            _row(votes=5, cost_for_two=None, online_order=False, book_table=True),
        ]
    )
    restaurant = dedupe_restaurants(frame).iloc[0]
    assert restaurant["cost_for_two"] == 600
    assert bool(restaurant["online_order"]) is True
    assert bool(restaurant["book_table"]) is True


def test_conflicting_yes_no_true_wins() -> None:
    frame = pd.DataFrame(
        [
            _row(votes=100, online_order=True),
            _row(votes=90, online_order=False),
        ]
    )
    assert bool(dedupe_restaurants(frame).iloc[0]["online_order"]) is True


def test_ratings_keep_higher_or_missing() -> None:
    frame = pd.DataFrame(
        [
            _row(votes=50, rating=3.2),
            _row(votes=40, rating=4.6),
        ]
    )
    assert dedupe_restaurants(frame).iloc[0]["rating"] == 4.6

    missing = pd.DataFrame(
        [
            _row(votes=50, rating=None),
            _row(votes=40, rating=None),
        ]
    )
    assert pd.isna(dedupe_restaurants(missing).iloc[0]["rating"]) or (
        dedupe_restaurants(missing).iloc[0]["rating"] is None
    )


def test_cuisine_overlap_and_dish_cap() -> None:
    dishes = [f"Dish {index}" for index in range(12)]
    frame = pd.DataFrame(
        [
            _row(cuisines=["Italian", "Cafe"], dishes=dishes[:6], votes=10),
            _row(cuisines=["Cafe", "Chinese"], dishes=dishes[6:], votes=5),
        ]
    )
    restaurant = dedupe_restaurants(frame).iloc[0]
    assert restaurant["cuisines"] == ["Italian", "Cafe", "Chinese"]
    assert len(restaurant["dishes"]) == 8
    assert restaurant["dishes"] == dishes[:8]


def test_id_stable_across_runs_and_pipe_in_name() -> None:
    frame = pd.DataFrame([_row(name="Spice|Elephant", address="Main Road")])
    first = dedupe_restaurants(frame).iloc[0]["id"]
    second = dedupe_restaurants(frame).iloc[0]["id"]
    assert first == second
    assert len(first) == 16
    assert first == make_restaurant_id("Spice|Elephant", "Main Road")
    assert normalize_group_key("Spice|Elephant", "Main Road") == "spice|elephant|main road"


def test_missing_address_groups_together() -> None:
    frame = pd.DataFrame(
        [
            _row(address="", votes=10),
            _row(address="  ", votes=20),
        ]
    )
    result = dedupe_restaurants(frame)
    assert len(result) == 1
    assert result.iloc[0]["votes"] == 20


def test_url_query_stripped_and_not_part_of_id() -> None:
    frame = pd.DataFrame(
        [
            _row(
                url="https://www.zomato.com/bangalore/spice-elephant?context=abc",
                votes=10,
            ),
            _row(
                url="https://www.zomato.com/bangalore/spice-elephant?context=xyz",
                votes=20,
            ),
        ]
    )
    result = dedupe_restaurants(frame)
    assert len(result) == 1
    assert "?" not in result.iloc[0]["url"]
    assert result.iloc[0]["url"] == strip_url_query(
        "https://www.zomato.com/bangalore/spice-elephant?context=abc"
    )


def test_phone_menu_and_reviews_list_absent_from_output() -> None:
    frame = pd.DataFrame([_row()])
    result = dedupe_restaurants(frame)
    assert list(result.columns) == OUTPUT_COLUMNS
    assert "phone" not in result.columns
    assert "menu_item" not in result.columns
    assert "reviews_list" not in result.columns


def test_extract_review_snippets_empty_and_malformed() -> None:
    assert extract_review_snippets([]) == []
    assert extract_review_snippets("") == []
    assert extract_review_snippets("nan") == []
    assert extract_review_snippets(float("nan")) == []
    assert extract_review_snippets("not a list") == []
    assert extract_review_snippets({"rating": 4}) == []


def test_extract_review_snippets_prefix_length_and_ranking() -> None:
    short = "Great food and polite staff nearby."
    assert len(short) < 240
    long_text = "A" * 500
    exact = "B" * 240

    snippets = extract_review_snippets(
        [
            ("Rated 3.0", f"RATED\n {short}"),
            ("Rated 5.0", f"RATED\n {long_text}"),
            ("Rated 4.0", exact),
            ("Rated 4.5", "RATED\n Mid review text here."),
            ("Rated 2.0", "RATED\n Low review."),
        ]
    )
    assert len(snippets) == 2
    assert snippets[0] == "A" * 240
    assert snippets[1] == "Mid review text here."

    one = extract_review_snippets([("Rated 4.0", "RATED\n Only one review.")])
    assert one == ["Only one review."]

    tied = extract_review_snippets(
        [
            ("Rated 4.0", "RATED\n First tied review."),
            ("Rated 4.0", "RATED\n Second tied review."),
        ]
    )
    assert tied == ["First tied review.", "Second tied review."]


def test_extract_review_snippets_from_stringified_list() -> None:
    raw = (
        "[('Rated 4.0', 'RATED\\n A beautiful place to dine in.'), "
        "('Rated 5.0', 'RATED\\n Best buffet in the area.')]"
    )
    snippets = extract_review_snippets(raw)
    assert snippets == [
        "Best buffet in the area.",
        "A beautiful place to dine in.",
    ]


def test_cap_dishes() -> None:
    assert cap_dishes([f"d{i}" for i in range(12)]) == [f"d{i}" for i in range(8)]
    assert cap_dishes([]) == []


def test_dedupe_uses_base_row_snippets() -> None:
    frame = pd.DataFrame(
        [
            _row(
                votes=10,
                reviews_list=[("Rated 5.0", "RATED\n Low vote but high review.")],
            ),
            _row(
                votes=800,
                reviews_list=[("Rated 4.0", "RATED\n Base row review text.")],
            ),
        ]
    )
    snippets = dedupe_restaurants(frame).iloc[0]["review_snippets"]
    assert snippets == ["Base row review text."]
