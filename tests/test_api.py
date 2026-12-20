"""Phase 8: FastAPI health, options, and recommendations routes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.catalog.store import BUILD_COMMAND
from app.llm.parse import FALLBACK_SUMMARY
from app.main import create_app
from tests.test_service import FakeLLM, _settings, _write_catalog


def _client(
    catalog_dir: Path,
    *,
    llm: FakeLLM | None = None,
    missing_catalog: bool = False,
    **settings_overrides: object,
) -> TestClient:
    if not missing_catalog:
        _write_catalog(catalog_dir)
        target = catalog_dir
    else:
        target = catalog_dir / "missing-catalog"
        target.mkdir(parents=True, exist_ok=True)

    fake = llm if llm is not None else FakeLLM(
        {
            "summary": "API ranking summary.",
            "recommendations": [
                {
                    "restaurant_id": "aaaaaaaaaaaaaaaa",
                    "rank": 1,
                    "explanation": "Spice Elephant fits the Banashankari Chinese brief.",
                },
                {
                    "restaurant_id": "cccccccccccccccc",
                    "rank": 2,
                    "explanation": "Quick Noodles is a solid cheaper Chinese option.",
                },
            ],
        }
    )
    app = create_app(
        catalog_dir=target,
        llm=fake,
        settings=_settings(**settings_overrides),
    )
    return TestClient(app)


def test_health_catalog_loaded(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["catalog_loaded"] is True
    assert body["restaurant_count"] > 0


def test_health_catalog_missing(tmp_path: Path) -> None:
    with _client(tmp_path, missing_catalog=True) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "catalog_loaded": False,
        "restaurant_count": 0,
    }


def test_options_catalog_loaded(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/options")
    assert response.status_code == 200
    body = response.json()
    assert "Banashankari" in body["locations"]
    assert "Delhi" not in body["locations"]
    assert any(item["name"] == "Chinese" for item in body["cuisines"])
    assert body["budget_bands"]["cuts"] == [400, 700]


def test_options_catalog_missing_includes_build_command(tmp_path: Path) -> None:
    with _client(tmp_path, missing_catalog=True) as client:
        response = client.get("/api/options")
    assert response.status_code == 503
    assert BUILD_COMMAND in response.json()["detail"]


def test_recommend_unknown_locality_422(tmp_path: Path) -> None:
    fake = FakeLLM({"summary": "x", "recommendations": []})
    with _client(tmp_path, llm=fake) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Delhi", "cuisines": ["Italian"]},
        )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["field"] == "location"
    assert fake.calls == 0


def test_recommend_unknown_cuisine_422(tmp_path: Path) -> None:
    fake = FakeLLM({"summary": "x", "recommendations": []})
    with _client(tmp_path, llm=fake) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Banashankari", "cuisines": ["Martian"]},
        )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["field"] == "cuisines"
    assert fake.calls == 0


def test_recommend_bad_rating_422(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Banashankari", "min_rating": 5.1},
        )
    assert response.status_code == 422


def test_recommend_notes_too_long_422(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Banashankari", "notes": "x" * 281},
        )
    assert response.status_code == 422


def test_recommend_empty_body_422(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.post("/api/recommendations", json={})
    assert response.status_code == 422
    body = response.json()["detail"]
    assert any("location" in str(item.get("loc", [])) for item in body)


def test_recommend_catalog_missing_503(tmp_path: Path) -> None:
    with _client(tmp_path, missing_catalog=True) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Banashankari"},
        )
    assert response.status_code == 503
    assert BUILD_COMMAND in response.json()["detail"]


def test_recommend_no_matches_empty_list(tmp_path: Path) -> None:
    fake = FakeLLM({"summary": "should not run", "recommendations": []})
    with _client(tmp_path, llm=fake) as client:
        response = client.post(
            "/api/recommendations",
            json={
                "location": "Banashankari",
                "cuisines": ["Italian"],
                "min_rating": 4.9,
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["recommendations"] == []
    assert body["used_fallback"] is False
    assert "Banashankari" in body["summary"]
    assert "Italian" in body["summary"]
    assert fake.calls == 0


def test_recommend_model_down_uses_fallback(tmp_path: Path) -> None:
    fake = FakeLLM(error=RuntimeError("model unavailable"))
    with _client(
        tmp_path,
        llm=fake,
        TOP_K=3,
        CANDIDATE_LIMIT=3,
    ) as client:
        response = client.post(
            "/api/recommendations",
            json={"location": "Banashankari", "cuisines": []},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["used_fallback"] is True
    assert body["summary"] == FALLBACK_SUMMARY
    assert len(body["recommendations"]) == 3
    assert body["recommendations"][0]["name"] == "Spice Elephant"


def test_recommend_success(tmp_path: Path) -> None:
    with _client(tmp_path, TOP_K=2, CANDIDATE_LIMIT=2) as client:
        response = client.post(
            "/api/recommendations",
            json={
                "location": "Banashankari",
                "cuisines": ["Chinese"],
                "min_rating": 3.5,
                "notes": "family-friendly",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["used_fallback"] is False
    assert len(body["recommendations"]) == 2
    top = body["recommendations"][0]
    assert top["name"] == "Spice Elephant"
    assert top["rating"] == 4.1
    assert top["cost_label"] == "₹800 for two"
    assert top["cuisines"] == "Chinese, Thai"


def test_recommend_wrong_method_405(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/recommendations")
    assert response.status_code == 405


def test_recommend_extra_json_field_ignored(tmp_path: Path) -> None:
    with _client(tmp_path, TOP_K=1, CANDIDATE_LIMIT=2) as client:
        response = client.post(
            "/api/recommendations",
            json={
                "location": "Banashankari",
                "cuisines": ["Chinese"],
                "debug": True,
            },
        )
    assert response.status_code == 200
    assert response.json()["recommendations"][0]["name"] == "Spice Elephant"


def test_nammacrave_static_ui_served(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        home = client.get("/")
        script = client.get("/app.js")
    assert home.status_code == 200
    assert "text/html" in home.headers["content-type"]
    assert b"NammaCrave" in home.content
    assert script.status_code == 200
    assert b"/api/recommendations" in script.content
