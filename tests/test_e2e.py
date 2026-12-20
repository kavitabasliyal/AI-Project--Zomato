"""Phase 10: end-to-end checks against the local serving catalog.

Uses the real Parquet catalog when present. Never downloads Hugging Face.
LLM calls use fakes so the suite stays offline and deterministic.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.catalog.store import DEFAULT_CATALOG_DIR, CatalogStore
from app.config import Settings
from app.llm.parse import FALLBACK_SUMMARY
from app.main import create_app
from app.models import Preferences
from app.service import RecommendationService
from tests.test_service import FakeLLM

_PARQUET = DEFAULT_CATALOG_DIR / "restaurants.parquet"
_METADATA = DEFAULT_CATALOG_DIR / "metadata.json"

pytestmark = pytest.mark.skipif(
    not (_PARQUET.exists() and _METADATA.exists()),
    reason="local catalog missing; run python -m app.ingestion.build_catalog",
)


def _settings(**overrides: object) -> Settings:
    data = {
        "LLM_BASE_URL": "https://api.groq.com/openai/v1",
        "LLM_API_KEY": "test-key",
        "LLM_MODEL": "openai/gpt-oss-120b",
        "LLM_TIMEOUT_SECONDS": 30,
        "LLM_TEMPERATURE": 0.2,
        "CANDIDATE_LIMIT": 15,
        "TOP_K": 5,
    }
    data.update({key: value for key, value in overrides.items()})
    return Settings(_env_file=None, **data)


def _sample_preferences() -> Preferences:
    return Preferences(
        location="Banashankari",
        cuisines=["Italian", "Chinese"],
        min_rating=3.5,
        notes="family-friendly",
    )


def _assert_cards_match_catalog(
    catalog: CatalogStore,
    cards: list,
) -> None:
    for card in cards:
        row = catalog.get_by_id(card.id)
        assert row is not None, f"unknown card id {card.id}"
        assert card.name == row.name
        assert card.cuisines == ", ".join(row.cuisines)
        assert card.rating == row.rating
        assert card.votes == row.votes
        assert card.cost_for_two == row.cost_for_two
        assert card.address == row.address
        assert card.location == row.location
        if row.cost_for_two is None:
            assert card.cost_label == "Cost not listed"
        else:
            assert card.cost_label == f"₹{row.cost_for_two} for two"
        assert card.explanation.strip()


def test_catalog_metadata_has_counts_and_rupee_cuts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Check 2: catalog build artifacts include counts and budget cuts."""
    from app.ingestion.build_catalog import print_build_summary

    catalog = CatalogStore(DEFAULT_CATALOG_DIR)
    counts = catalog.counts()
    bands = catalog.budget_bands()

    assert counts.get("raw_rows", 0) > 0
    assert counts.get("unique_restaurants", 0) > 0
    assert "Banashankari" in catalog.locations()
    assert "Delhi" not in catalog.locations()

    cuts = bands.get("cuts")
    assert isinstance(cuts, list) and len(cuts) == 2
    assert all(isinstance(value, (int, float)) for value in cuts)
    labels = bands.get("labels")
    assert isinstance(labels, dict)
    for key in ("low", "medium", "high"):
        assert key in labels
        assert "₹" in str(labels[key])

    print_build_summary(
        {
            "raw_rows": int(counts["raw_rows"]),
            "unique_restaurants": int(counts["unique_restaurants"]),
            "missing_rating": int(counts["missing_rating"]),
            "missing_cost": int(counts["missing_cost"]),
        },
        {"budget_bands": bands, "counts": counts},
    )
    printed = capsys.readouterr().out
    assert "raw rows:" in printed
    assert "unique restaurants:" in printed
    assert "rupee cuts:" in printed


def test_recommend_banashankari_italian_or_chinese() -> None:
    """Checks 3 and 4: Streamlit path via service; card facts from catalog."""
    catalog = CatalogStore(DEFAULT_CATALOG_DIR)
    settings = _settings()
    fake = FakeLLM(
        {
            "summary": "Italian and Chinese picks in Banashankari for a family meal.",
            "recommendations": [],
        }
    )
    service = RecommendationService(catalog, llm=fake, settings=settings)
    result = service.recommend(_sample_preferences())

    assert result.summary
    # Non-empty Banashankari Italian/Chinese pool fills to TOP_K.
    assert len(result.recommendations) == settings.top_k
    _assert_cards_match_catalog(catalog, result.recommendations)

    for card in result.recommendations:
        restaurant = catalog.get_by_id(card.id)
        assert restaurant is not None
        locality_ok = (
            restaurant.location.casefold() == "banashankari"
            or any(area.casefold() == "banashankari" for area in restaurant.listed_areas)
        )
        assert locality_ok


def test_bad_llm_uses_fallback_and_keeps_cards() -> None:
    """Check 5: failing LLM still returns catalog-backed cards."""
    catalog = CatalogStore(DEFAULT_CATALOG_DIR)
    settings = _settings()
    service = RecommendationService(
        catalog,
        llm=FakeLLM(error=RuntimeError("LLM unavailable")),
        settings=settings,
    )
    result = service.recommend(_sample_preferences())

    assert result.used_fallback is True
    assert result.summary == FALLBACK_SUMMARY
    assert len(result.recommendations) == settings.top_k
    _assert_cards_match_catalog(catalog, result.recommendations)


def test_health_and_api_agree_with_service() -> None:
    """Check 6: HTTP health and recommendations match the service result."""
    catalog = CatalogStore(DEFAULT_CATALOG_DIR)
    settings = _settings()
    preferences = _sample_preferences()
    fake = FakeLLM(
        {
            "summary": "Shared ranking for API and Streamlit.",
            "recommendations": [],
        }
    )

    service = RecommendationService(catalog, llm=fake, settings=settings)
    service_result = service.recommend(preferences)

    # Fresh fake with the same payload so API and service stay aligned.
    api_fake = FakeLLM(
        {
            "summary": "Shared ranking for API and Streamlit.",
            "recommendations": [],
        }
    )
    app = create_app(
        catalog_dir=DEFAULT_CATALOG_DIR,
        llm=api_fake,
        settings=settings,
    )
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        health_body = health.json()
        assert health_body["catalog_loaded"] is True
        assert health_body["restaurant_count"] == catalog.restaurant_count

        response = client.post(
            "/api/recommendations",
            json=preferences.model_dump(mode="json"),
        )

    assert response.status_code == 200
    api_body = response.json()
    assert api_body["summary"] == service_result.summary
    assert api_body["used_fallback"] == service_result.used_fallback
    assert api_body["relaxations"] == service_result.relaxations
    assert len(api_body["recommendations"]) == len(service_result.recommendations)

    for api_card, service_card in zip(
        api_body["recommendations"],
        service_result.recommendations,
        strict=True,
    ):
        assert api_card["id"] == service_card.id
        assert api_card["name"] == service_card.name
        assert api_card["cuisines"] == service_card.cuisines
        assert api_card["rating"] == service_card.rating
        assert api_card["cost_label"] == service_card.cost_label
        assert api_card["explanation"] == service_card.explanation


def test_streamlit_entry_imports() -> None:
    """Streamlit page module loads without starting the server."""
    from app import streamlit_app

    assert callable(streamlit_app.main)
    assert Path(streamlit_app.__file__).name == "streamlit_app.py"
