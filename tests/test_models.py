"""Phase 0 model and settings validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models import Preferences


def test_min_rating_bounds_accepted() -> None:
    Preferences(location="Banashankari", min_rating=0)
    Preferences(location="Banashankari", min_rating=5)


def test_min_rating_outside_range_rejected() -> None:
    with pytest.raises(ValidationError):
        Preferences(location="Banashankari", min_rating=-0.1)
    with pytest.raises(ValidationError):
        Preferences(location="Banashankari", min_rating=5.1)


def test_notes_length_boundary() -> None:
    Preferences(location="Banashankari", notes="a" * 280)
    with pytest.raises(ValidationError):
        Preferences(location="Banashankari", notes="a" * 281)


def test_blank_notes_become_empty() -> None:
    prefs = Preferences(location="Banashankari", notes="   ")
    assert prefs.notes == ""


def test_unicode_notes_accepted() -> None:
    prefs = Preferences(location="Banashankari", notes="family-friendly, café")
    assert prefs.notes == "family-friendly, café"


def test_budget_and_cuisine_defaults() -> None:
    prefs = Preferences(location="Banashankari")
    assert prefs.budget is None
    assert prefs.cuisines == []
    assert prefs.include_unrated is False
    assert prefs.min_rating == 3.5


def test_bad_budget_token_rejected() -> None:
    with pytest.raises(ValidationError):
        Preferences(location="Banashankari", budget="cheap")


def test_settings_defaults() -> None:
    settings = Settings(
        _env_file=None,
        LLM_API_KEY="",
    )
    assert settings.candidate_limit == 15
    assert settings.top_k == 5
    assert settings.llm_timeout_seconds == 30
    assert settings.llm_temperature == 0.2
    assert settings.llm_base_url == "https://api.groq.com/openai/v1"
    assert settings.llm_model == "openai/gpt-oss-120b"


def test_settings_reject_inverted_limits() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CANDIDATE_LIMIT=5, TOP_K=10)


def test_settings_reject_zero_limits() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, TOP_K=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, CANDIDATE_LIMIT=0)
