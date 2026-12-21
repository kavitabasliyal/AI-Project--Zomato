"""Phase 7: RecommendationService with a fake LLM client."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.catalog.store import CatalogStore
from app.config import Settings
from app.ingestion.build_catalog import build_metadata
from app.ingestion.dedupe import OUTPUT_COLUMNS
from app.llm.parse import FALLBACK_SUMMARY
from app.models import Preferences
from app.service import PreferenceValidationError, RecommendationService


class FakeLLM:
    """Deterministic stand-in for LLMClient.complete."""

    def __init__(self, payload: object | None = None, *, error: Exception | None = None):
        self.payload = payload
        self.error = error
        self.calls = 0
        self.messages: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        self.messages.append(messages)
        if self.error is not None:
            raise self.error
        if isinstance(self.payload, str):
            return self.payload
        return json.dumps(self.payload)


def _rows() -> list[dict[str, object]]:
    return [
        {
            "id": "aaaaaaaaaaaaaaaa",
            "name": "Spice Elephant",
            "url": "https://example.com/spice",
            "address": "2nd Floor, Banashankari",
            "location": "Banashankari",
            "listed_areas": ["Banashankari"],
            "cuisines": ["Chinese", "Thai"],
            "cost_for_two": 800,
            "rating": 4.1,
            "votes": 255,
            "rest_type": "Casual Dining",
            "online_order": True,
            "book_table": False,
            "dishes": ["Momos"],
            "listed_types": ["Dine-out"],
            "review_snippets": ["Great food"],
        },
        {
            "id": "bbbbbbbbbbbbbbbb",
            "name": "Pasta House",
            "url": "https://example.com/pasta",
            "address": "Near park",
            "location": "Banashankari",
            "listed_areas": ["Banashankari"],
            "cuisines": ["Italian"],
            "cost_for_two": 600,
            "rating": 4.0,
            "votes": 120,
            "rest_type": "Casual Dining",
            "online_order": False,
            "book_table": True,
            "dishes": ["Pasta"],
            "listed_types": ["Dine-out"],
            "review_snippets": ["Family dinner"],
        },
        {
            "id": "cccccccccccccccc",
            "name": "Quick Noodles",
            "url": "https://example.com/noodles",
            "address": "Main road",
            "location": "Banashankari",
            "listed_areas": ["Banashankari"],
            "cuisines": ["Chinese"],
            "cost_for_two": 300,
            "rating": 3.8,
            "votes": 90,
            "rest_type": "Quick Bites",
            "online_order": True,
            "book_table": False,
            "dishes": ["Noodles"],
            "listed_types": ["Delivery"],
            "review_snippets": [],
        },
        {
            "id": "dddddddddddddddd",
            "name": "BTM Biryani",
            "url": "https://example.com/biryani",
            "address": "BTM Layout",
            "location": "BTM",
            "listed_areas": ["BTM"],
            "cuisines": ["Biryani"],
            "cost_for_two": 450,
            "rating": 4.5,
            "votes": 400,
            "rest_type": "Casual Dining",
            "online_order": True,
            "book_table": False,
            "dishes": ["Biryani"],
            "listed_types": ["Dine-out"],
            "review_snippets": [],
        },
        {
            "id": "eeeeeeeeeeeeeeee",
            "name": "Unrated Cafe",
            "url": "",
            "address": "Lane 1",
            "location": "Banashankari",
            "listed_areas": ["Banashankari"],
            "cuisines": ["Cafe"],
            "cost_for_two": None,
            "rating": None,
            "votes": 5,
            "rest_type": "Cafe",
            "online_order": False,
            "book_table": False,
            "dishes": [],
            "listed_types": ["Cafes"],
            "review_snippets": [],
        },
    ]


def _write_catalog(catalog_dir: Path, rows: list[dict[str, object]] | None = None) -> CatalogStore:
    rows = rows if rows is not None else _rows()
    catalog_dir.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows).reindex(columns=OUTPUT_COLUMNS)
    frame.to_parquet(catalog_dir / "restaurants.parquet", index=False)
    metadata = build_metadata(
        frame,
        raw_rows=len(rows),
        dropped_missing_name=0,
        cuts=(400, 700),
    )
    (catalog_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )
    return CatalogStore(catalog_dir)


def _settings(**overrides: object) -> Settings:
    values = {
        "LLM_BASE_URL": "https://api.groq.com/openai/v1",
        "LLM_API_KEY": "test-key",
        "LLM_MODEL": "openai/gpt-oss-120b",
        "CANDIDATE_LIMIT": 15,
        "TOP_K": 5,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_valid_json_puts_catalog_facts_on_card(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Chinese picks for Banashankari.",
            "recommendations": [
                {
                    "restaurant_id": "aaaaaaaaaaaaaaaa",
                    "rank": 1,
                    "explanation": "Spice Elephant fits Chinese and rating well.",
                },
                {
                    "restaurant_id": "cccccccccccccccc",
                    "rank": 2,
                    "explanation": "Quick Noodles is a solid cheaper Chinese option.",
                },
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=3))
    result = service.recommend(
        Preferences(location="Banashankari", cuisines=["Chinese"], min_rating=3.5)
    )

    assert fake.calls == 1
    assert result.used_fallback is False
    assert result.summary == "Chinese picks for Banashankari."
    # Only the two Chinese restaurants stay. The shortlist is not padded with other cuisines.
    assert len(result.recommendations) == 2

    top = result.recommendations[0]
    assert top.id == "aaaaaaaaaaaaaaaa"
    assert top.name == "Spice Elephant"
    assert top.cuisines == "Chinese, Thai"
    assert top.rating == 4.1
    assert top.cost_for_two == 800
    assert top.cost_label == "₹800 for two"
    assert "Spice Elephant fits" in top.explanation
    # Model text must not override catalog cost/name.
    assert top.cost_label != "₹200 for two"


def test_client_raise_sets_used_fallback(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(error=RuntimeError("timeout after retry"))
    service = RecommendationService(
        store,
        llm=fake,
        settings=_settings(TOP_K=3, CANDIDATE_LIMIT=3),
    )
    result = service.recommend(Preferences(location="Banashankari", cuisines=[]))

    assert fake.calls == 1
    assert result.used_fallback is True
    assert result.summary == FALLBACK_SUMMARY
    assert len(result.recommendations) == 3
    card = result.recommendations[0]
    assert card.id == "aaaaaaaaaaaaaaaa"
    assert card.name == "Spice Elephant"
    assert card.rating == 4.1
    assert card.cost_label == "₹800 for two"
    assert "catalog ranking" in card.explanation


def test_unknown_locality_rejected_before_model(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM({"summary": "x", "recommendations": []})
    service = RecommendationService(store, llm=fake, settings=_settings())
    with pytest.raises(PreferenceValidationError, match="Unknown locality") as exc_info:
        service.recommend(Preferences(location="Delhi", cuisines=["Italian"]))
    assert exc_info.value.field == "location"
    assert fake.calls == 0


def test_unknown_cuisine_rejected_before_model(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM({"summary": "x", "recommendations": []})
    service = RecommendationService(store, llm=fake, settings=_settings())
    with pytest.raises(PreferenceValidationError, match="Unknown cuisine") as exc_info:
        service.recommend(Preferences(location="Banashankari", cuisines=["Martian"]))
    assert exc_info.value.field == "cuisines"
    assert fake.calls == 0


def test_empty_pool_skips_model_and_states_filters(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM({"summary": "should not run", "recommendations": []})
    service = RecommendationService(store, llm=fake, settings=_settings())
    result = service.recommend(
        Preferences(
            location="Banashankari",
            cuisines=["Italian"],
            min_rating=4.9,
        )
    )
    assert fake.calls == 0
    assert result.used_fallback is False
    assert result.recommendations == []
    assert "Banashankari" in result.summary
    assert "Italian" in result.summary
    assert "4.9" in result.summary


def test_zero_known_ids_uses_fallback(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Invented ranking.",
            "recommendations": [
                {
                    "restaurant_id": "unknown000000000",
                    "rank": 1,
                    "explanation": "Not in the catalog.",
                }
            ],
        }
    )
    service = RecommendationService(
        store,
        llm=fake,
        settings=_settings(TOP_K=2, CANDIDATE_LIMIT=2),
    )
    result = service.recommend(Preferences(location="Banashankari", cuisines=["Chinese"]))

    assert result.used_fallback is True
    assert result.summary == FALLBACK_SUMMARY
    assert len(result.recommendations) == 2
    assert all("catalog ranking" in card.explanation for card in result.recommendations)
    assert [card.name for card in result.recommendations] == [
        "Spice Elephant",
        "Quick Noodles",
    ]


def test_card_facts_never_come_from_model_prose(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Ignore invented facts.",
            "recommendations": [
                {
                    "restaurant_id": "aaaaaaaaaaaaaaaa",
                    "rank": 1,
                    "explanation": (
                        "Try Fake Name for ₹200 Italian food with a 1.0 rating."
                    ),
                }
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=1))
    result = service.recommend(Preferences(location="Banashankari", cuisines=["Chinese"]))
    card = result.recommendations[0]
    assert card.name == "Spice Elephant"
    assert card.cuisines == "Chinese, Thai"
    assert card.rating == 4.1
    assert card.cost_for_two == 800
    assert card.cost_label == "₹800 for two"


def test_missing_cost_and_rating_labels(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Cafe option.",
            "recommendations": [
                {
                    "restaurant_id": "eeeeeeeeeeeeeeee",
                    "rank": 1,
                    "explanation": "Cafe with incomplete listing fields.",
                }
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=1))
    result = service.recommend(
        Preferences(
            location="Banashankari",
            cuisines=["Cafe"],
            min_rating=0,
            include_unrated=True,
        )
    )
    card = result.recommendations[0]
    assert card.rating is None
    assert card.cost_for_two is None
    assert card.cost_label == "Cost not listed"


def test_relaxations_are_returned(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Widened cuisine.",
            "recommendations": [
                {
                    "restaurant_id": "aaaaaaaaaaaaaaaa",
                    "rank": 1,
                    "explanation": "Chinese place after cuisine widening.",
                }
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=5))
    # One Banashankari Thai row cannot fill five cards, so cuisine steps run.
    result = service.recommend(
        Preferences(location="Banashankari", cuisines=["Thai"], min_rating=3.5)
    )
    assert any("Cuisine" in note for note in result.relaxations)
    assert fake.calls == 1
    assert result.recommendations[0].id == "aaaaaaaaaaaaaaaa"


def _pizza_rows() -> list[dict[str, object]]:
    names = [
        ("aaaaaaaaaaaaaaaa", "Onesta", 4.9, 9000),
        ("bbbbbbbbbbbbbbbb", "Zee5 Loft", 4.8, 8000),
        ("cccccccccccccccc", "Napoli Italian Bistro", 4.2, 500),
        ("dddddddddddddddd", "Cirkus", 4.1, 400),
    ]
    rows = []
    for restaurant_id, name, rating, votes in names:
        rows.append(
            {
                "id": restaurant_id,
                "name": name,
                "url": "",
                "address": "HSR",
                "location": "HSR",
                "listed_areas": ["HSR"],
                "cuisines": ["Pizza"],
                "cost_for_two": 600,
                "rating": rating,
                "votes": votes,
                "rest_type": "Casual Dining",
                "online_order": True,
                "book_table": False,
                "dishes": ["Pizza"],
                "listed_types": ["Dine-out"],
                "review_snippets": [],
            }
        )
    return rows


def test_selected_cuisine_short_model_list_fills_to_top_k(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path, _pizza_rows())
    fake = FakeLLM(
        {
            "summary": "Two lively pizza spots.",
            "recommendations": [
                {
                    "restaurant_id": "cccccccccccccccc",
                    "rank": 1,
                    "explanation": "Napoli fits a lively evening.",
                },
                {
                    "restaurant_id": "dddddddddddddddd",
                    "rank": 2,
                    "explanation": "Cirkus fits a lively evening.",
                },
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=4))
    result = service.recommend(
        Preferences(
            location="HSR",
            cuisines=["Pizza"],
            min_rating=3.5,
            notes="lively evening, buzzing spot, good for going out",
        )
    )
    assert result.used_fallback is False
    assert [card.name for card in result.recommendations] == [
        "Napoli Italian Bistro",
        "Cirkus",
        "Onesta",
        "Zee5 Loft",
    ]
    assert "Napoli fits" in result.recommendations[0].explanation
    assert result.recommendations[2].explanation.startswith("Matches the selected filters.")


def test_notes_without_cuisine_are_not_padded(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Only the dosa place fits.",
            "recommendations": [
                {
                    "restaurant_id": "aaaaaaaaaaaaaaaa",
                    "rank": 1,
                    "explanation": "Spice Elephant matches the note.",
                }
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=5))
    result = service.recommend(
        Preferences(
            location="Banashankari",
            cuisines=[],
            min_rating=3.5,
            notes="late night dosa, quick service",
        )
    )
    assert result.used_fallback is False
    assert [card.id for card in result.recommendations] == ["aaaaaaaaaaaaaaaa"]


def test_budget_and_cuisine_kept_when_shortlist_is_full(tmp_path: Path) -> None:
    store = _write_catalog(tmp_path)
    fake = FakeLLM(
        {
            "summary": "Thai on a low budget.",
            "recommendations": [
                {
                    "restaurant_id": "cccccccccccccccc",
                    "rank": 1,
                    "explanation": "Chinese quick bite inside the low band.",
                }
            ],
        }
    )
    service = RecommendationService(store, llm=fake, settings=_settings(TOP_K=1))
    result = service.recommend(
        Preferences(
            location="Banashankari",
            cuisines=["Chinese"],
            budget="low",
            min_rating=3.5,
        )
    )
    assert result.relaxations == []
    assert result.recommendations[0].cuisines == "Chinese"
    assert result.recommendations[0].cost_for_two == 300
