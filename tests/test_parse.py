"""Phase 6: LLM response parse and prompt contract."""

from __future__ import annotations

import json

import pytest

from app.config import Settings
from app.llm.client import LLMClient, LLMError
from app.llm.parse import (
    EXPLANATION_MAX,
    FALLBACK_SUMMARY,
    SUMMARY_MAX,
    parse_llm_response,
)
from app.llm.prompt import build_messages, compact_candidate
from app.models import Preferences, Restaurant


def _restaurant(
    restaurant_id: str,
    *,
    name: str | None = None,
    rating: float | None = 4.1,
    votes: int = 100,
    cost_for_two: int | None = 800,
) -> Restaurant:
    return Restaurant(
        id=restaurant_id,
        name=name or f"Place {restaurant_id}",
        location="Banashankari",
        cuisines=["Italian", "Chinese"],
        cost_for_two=cost_for_two,
        rating=rating,
        votes=votes,
        rest_type="Casual Dining",
        online_order=True,
        book_table=False,
        dishes=["Pasta", "Pizza", "Momos", "Soup", "Salad", "Extra"],
        listed_types=["Dine-out"],
        review_snippets=[
            "Great dinner with family.",
            "Second snippet should stay out of prompt.",
        ],
        address="12 Secret Street",
        url="https://example.com/hidden",
    )


def _candidates() -> list[Restaurant]:
    return [
        _restaurant("id_a", name="Alpha", rating=4.5, votes=200),
        _restaurant("id_b", name="Beta", rating=4.2, votes=150),
        _restaurant("id_c", name="Gamma", rating=4.0, votes=120),
        _restaurant("id_d", name="Delta", rating=3.9, votes=90),
        _restaurant("id_e", name="Epsilon", rating=3.8, votes=80),
        _restaurant("id_f", name="Zeta", rating=3.7, votes=70),
    ]


def test_unknown_ids_dropped() -> None:
    raw = {
        "summary": "A short summary.",
        "recommendations": [
            {
                "restaurant_id": "unknown",
                "rank": 1,
                "explanation": "Should disappear.",
            },
            {
                "restaurant_id": "id_a",
                "rank": 2,
                "explanation": "Known place fits Italian craving well.",
            },
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=3)
    ids = [item.restaurant_id for item in result.recommendations]
    assert "unknown" not in ids
    assert ids == ["id_a"]
    assert result.model_kept == 1


def test_duplicates_collapsed_to_first() -> None:
    raw = {
        "summary": "Duplicates should collapse.",
        "recommendations": [
            {
                "restaurant_id": "id_b",
                "rank": 1,
                "explanation": "First mention of Beta wins.",
            },
            {
                "restaurant_id": "id_b",
                "rank": 2,
                "explanation": "Second mention should be ignored.",
            },
            {
                "restaurant_id": "id_c",
                "rank": 3,
                "explanation": "Gamma is next.",
            },
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=5)
    ids = [item.restaurant_id for item in result.recommendations]
    assert ids.count("id_b") == 1
    assert ids[0] == "id_b"
    assert result.model_kept == 2


def test_short_model_list_is_not_padded() -> None:
    raw = {
        "summary": "Only one model pick.",
        "recommendations": [
            {
                "restaurant_id": "id_c",
                "rank": 1,
                "explanation": "Gamma matches the note.",
            }
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=5)
    assert [item.restaurant_id for item in result.recommendations] == ["id_c"]
    assert result.model_kept == 1
    assert all(item.from_model for item in result.recommendations)
    assert result.summary == "Only one model pick."


def test_summary_and_explanation_length_caps() -> None:
    long_summary = "S" * (SUMMARY_MAX + 50)
    long_explanation = "E" * (EXPLANATION_MAX + 50)
    raw = {
        "summary": long_summary,
        "recommendations": [
            {
                "restaurant_id": "id_a",
                "rank": 1,
                "explanation": long_explanation,
            }
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=1)
    assert len(result.summary) == SUMMARY_MAX
    assert len(result.recommendations[0].explanation) == EXPLANATION_MAX


def test_empty_model_ids_use_fallback_summary_and_fill() -> None:
    raw = {
        "summary": "",
        "recommendations": [
            {
                "restaurant_id": "nope",
                "rank": 1,
                "explanation": "Unknown.",
            }
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=3)
    assert result.model_kept == 0
    assert result.summary == FALLBACK_SUMMARY
    assert [item.restaurant_id for item in result.recommendations] == [
        "id_a",
        "id_b",
        "id_c",
    ]
    assert all(not item.from_model for item in result.recommendations)


def test_invalid_json_falls_back_deterministically() -> None:
    result = parse_llm_response("{not-json", _candidates(), top_k=2)
    assert result.summary == FALLBACK_SUMMARY
    assert [item.restaurant_id for item in result.recommendations] == [
        "id_a",
        "id_b",
    ]


def test_sort_by_rank_then_deterministic_order() -> None:
    raw = {
        "summary": "Ranks matter.",
        "recommendations": [
            {
                "restaurant_id": "id_d",
                "rank": 2,
                "explanation": "Delta second.",
            },
            {
                "restaurant_id": "id_b",
                "rank": 2,
                "explanation": "Beta also rank 2; earlier catalog order wins.",
            },
            {
                "restaurant_id": "id_a",
                "rank": 1,
                "explanation": "Alpha first.",
            },
        ],
    }
    result = parse_llm_response(raw, _candidates(), top_k=3)
    assert [item.restaurant_id for item in result.recommendations] == [
        "id_a",
        "id_b",
        "id_d",
    ]
    assert [item.rank for item in result.recommendations] == [1, 2, 3]


def test_selected_cuisine_prompt_asks_for_a_full_shortlist() -> None:
    prefs = Preferences(
        location="HSR",
        cuisines=["Pizza"],
        notes="lively evening",
    )
    system = build_messages(prefs, _candidates()[:1], top_k=5)[0]["content"]
    assert "Return exactly top_k" in system
    assert "Fewer than top_k is correct" not in system


def test_note_only_prompt_allows_a_short_list() -> None:
    prefs = Preferences(location="HSR", notes="late night dosa")
    system = build_messages(prefs, _candidates()[:1], top_k=5)[0]["content"]
    assert "Fewer than top_k is correct" in system


def test_prompt_contains_ids_omits_phone_address_url_and_raw_reviews() -> None:
    prefs = Preferences(
        location="Banashankari",
        cuisines=["Italian"],
        notes="family-friendly",
    )
    candidates = _candidates()[:2]
    messages = build_messages(prefs, candidates, top_k=5)
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"

    user_payload = json.loads(messages[1]["content"])
    prompt_text = json.dumps(user_payload) + messages[0]["content"]

    assert "id_a" in prompt_text
    assert "id_b" in prompt_text
    assert "Secret Street" not in prompt_text
    assert "https://example.com/hidden" not in prompt_text
    assert "phone" not in prompt_text.lower()
    assert "reviews_list" not in prompt_text
    assert "Second snippet should stay out of prompt." not in prompt_text

    compact = compact_candidate(candidates[0])
    assert "address" not in compact
    assert "url" not in compact
    assert len(compact["dishes"]) == 5
    assert len(compact["review_snippets"]) == 1
    assert compact["review_snippets"] == ["Great dinner with family."]


def test_client_constructs_from_settings_without_network() -> None:
    settings = Settings(
        _env_file=None,
        LLM_BASE_URL="https://api.groq.com/openai/v1",
        LLM_API_KEY="test-key",
        LLM_MODEL="openai/gpt-oss-120b",
    )
    client = LLMClient(settings=settings)
    assert client.settings.llm_base_url == "https://api.groq.com/openai/v1"
    assert client.settings.llm_model == "openai/gpt-oss-120b"


class _RecordingHttp:
    """Records the JSON body of one chat completion."""

    def __init__(self, content: str) -> None:
        self.content = content
        self.bodies: list[dict[str, object]] = []

    def post(self, url: str, headers: dict[str, str], json: dict[str, object]):
        self.bodies.append(json)
        return _JsonResponse(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": self.content},
                    }
                ]
            }
        )


class _JsonResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self._payload


def test_gpt_oss_request_keeps_reasoning_short_and_budgets_json() -> None:
    settings = Settings(
        _env_file=None,
        LLM_BASE_URL="https://api.groq.com/openai/v1",
        LLM_API_KEY="test-key",
        LLM_MODEL="openai/gpt-oss-120b",
    )
    http = _RecordingHttp('{"ok": true}')
    client = LLMClient(settings=settings, http_client=http)
    assert client.complete([{"role": "user", "content": "rank"}]) == '{"ok": true}'
    body = http.bodies[0]
    assert body["reasoning_effort"] == "low"
    assert body["max_completion_tokens"] == 4096
    assert body["response_format"] == {"type": "json_object"}


def test_non_reasoning_model_omits_reasoning_effort() -> None:
    settings = Settings(
        _env_file=None,
        LLM_BASE_URL="https://api.groq.com/openai/v1",
        LLM_API_KEY="test-key",
        LLM_MODEL="llama-3.3-70b-versatile",
    )
    http = _RecordingHttp('{"ok": true}')
    client = LLMClient(settings=settings, http_client=http)
    client.complete([{"role": "user", "content": "rank"}])
    assert "reasoning_effort" not in http.bodies[0]
    assert http.bodies[0]["max_completion_tokens"] == 4096


def test_empty_content_names_finish_reason() -> None:
    settings = Settings(
        _env_file=None,
        LLM_BASE_URL="https://api.groq.com/openai/v1",
        LLM_API_KEY="test-key",
        LLM_MODEL="openai/gpt-oss-120b",
    )

    class _EmptyHttp:
        def post(self, url: str, headers: dict[str, str], json: dict[str, object]):
            return _JsonResponse(
                {
                    "choices": [
                        {
                            "finish_reason": "length",
                            "message": {"content": ""},
                        }
                    ]
                }
            )

    client = LLMClient(settings=settings, http_client=_EmptyHttp())
    with pytest.raises(LLMError, match="finish_reason=length"):
        client.complete([{"role": "user", "content": "rank"}])
