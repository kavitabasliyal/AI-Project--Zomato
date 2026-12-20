"""Phase 3 catalog-build helpers. No Hugging Face download."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from app.ingestion.build_catalog import (
    assign_budget_band,
    atomic_replace_catalog,
    build_catalog_frame,
    build_metadata,
    collect_locations,
    compute_budget_cuts,
)
from app.ingestion.clean import clean_frame


def test_clean_frame_renames_and_parses_source_columns() -> None:
    raw = pd.DataFrame(
        [
            {
                "name": "CafÃ© Down The Alley",
                "address": " 1st Main ",
                "url": "https://example.com/r?context=1",
                "location": "Banashankari",
                "listed_in(city)": "Banashankari",
                "cuisines": " Italian, Chinese ",
                "approx_cost(for two people)": "1,200",
                "rate": "4.1/5",
                "votes": "2,556",
                "rest_type": "Casual Dining",
                "online_order": "Yes",
                "book_table": "NO",
                "dish_liked": "Pasta, Soup",
                "listed_in(type)": "Dine-out",
                "reviews_list": "[]",
                "phone": "080 12345678",
                "menu_item": "[]",
            },
            {
                "name": "   ",
                "address": "",
                "url": "",
                "location": "BTM",
                "listed_in(city)": "BTM",
                "cuisines": "Cafe",
                "approx_cost(for two people)": "abc",
                "rate": "NEW",
                "votes": "",
                "rest_type": None,
                "online_order": "NO",
                "book_table": "Yes",
                "dish_liked": None,
                "listed_in(type)": "Delivery",
                "reviews_list": "[]",
                "phone": None,
                "menu_item": None,
            },
        ]
    )
    cleaned = clean_frame(raw)
    assert "phone" not in cleaned.columns
    assert "menu_item" not in cleaned.columns
    assert cleaned.iloc[0]["name"] == "Café Down The Alley"
    assert cleaned.iloc[0]["cost_for_two"] == 1200
    assert cleaned.iloc[0]["rating"] == 4.1
    assert cleaned.iloc[0]["votes"] == 2556
    assert cleaned.iloc[0]["cuisines"] == ["Italian", "Chinese"]
    assert bool(cleaned.iloc[0]["online_order"]) is True
    assert bool(cleaned.iloc[0]["book_table"]) is False
    assert cleaned.iloc[1]["name"] == ""
    assert cleaned.iloc[1]["cost_for_two"] is None
    assert cleaned.iloc[1]["rating"] is None


def test_build_drops_blank_names_and_counts_them() -> None:
    raw = pd.DataFrame(
        [
            {
                "name": "Jalsa",
                "address": "A",
                "url": "https://example.com/jalsa",
                "location": "Banashankari",
                "listed_in(city)": "Banashankari",
                "cuisines": "North Indian",
                "approx_cost(for two people)": "800",
                "rate": "4.1/5",
                "votes": 100,
                "rest_type": "Casual Dining",
                "online_order": "Yes",
                "book_table": "Yes",
                "dish_liked": "Pasta",
                "listed_in(type)": "Buffet",
                "reviews_list": "[]",
            },
            {
                "name": "  ",
                "address": "B",
                "url": "",
                "location": "BTM",
                "listed_in(city)": "BTM",
                "cuisines": "Cafe",
                "approx_cost(for two people)": "400",
                "rate": "NEW",
                "votes": 0,
                "rest_type": "Cafe",
                "online_order": "No",
                "book_table": "No",
                "dish_liked": "",
                "listed_in(type)": "Cafes",
                "reviews_list": "[]",
            },
        ]
    )
    catalog, metadata, stats = build_catalog_frame(raw)
    assert len(catalog) == 1
    assert catalog.iloc[0]["name"] == "Jalsa"
    assert stats["dropped_missing_name"] == 1
    assert metadata["counts"]["dropped_missing_name"] == 1
    assert "phone" not in catalog.columns
    assert "reviews_list" not in catalog.columns


def test_budget_cuts_and_boundary_assignment() -> None:
    costs = pd.Series([100, 200, 300, 400, 500, 600])
    cuts = compute_budget_cuts(costs)
    assert cuts is not None
    cut_low, cut_high = cuts
    assert cut_low <= cut_high
    assert assign_budget_band(cut_low, cuts) == "low"
    assert assign_budget_band(cut_high, cuts) == "medium"
    assert assign_budget_band(cut_high + 1, cuts) == "high"
    assert assign_budget_band(None, cuts) is None


def test_budget_cuts_unknown_when_all_costs_missing() -> None:
    assert compute_budget_cuts(pd.Series([None, None])) is None
    metadata = build_metadata(
        pd.DataFrame(
            {
                "location": ["Banashankari"],
                "cuisines": [["Italian"]],
                "rating": [None],
                "cost_for_two": [None],
            }
        ),
        raw_rows=1,
        dropped_missing_name=0,
        cuts=None,
    )
    assert metadata["budget_bands"]["known"] is False
    assert metadata["budget_bands"]["cuts"] is None


def test_locations_collapse_case_variants() -> None:
    frame = pd.DataFrame(
        {
            "location": ["Banashankari", "banashankari", "BTM", "btm", "BTM"],
        }
    )
    locations = collect_locations(frame)
    assert len(locations) == 2
    assert {item.casefold() for item in locations} == {"banashankari", "btm"}
    # Most common spelling wins for BTM.
    assert "BTM" in locations


def test_atomic_replace_writes_both_files(tmp_path: Path) -> None:
    catalog = pd.DataFrame(
        [
            {
                "id": "abc123",
                "name": "Jalsa",
                "url": "https://example.com/jalsa",
                "address": "A",
                "location": "Banashankari",
                "listed_areas": ["Banashankari"],
                "cuisines": ["North Indian"],
                "cost_for_two": 800,
                "rating": 4.1,
                "votes": 100,
                "rest_type": "Casual Dining",
                "online_order": True,
                "book_table": True,
                "dishes": ["Pasta"],
                "listed_types": ["Buffet"],
                "review_snippets": [],
            }
        ]
    )
    metadata = build_metadata(
        catalog,
        raw_rows=1,
        dropped_missing_name=0,
        cuts=(500, 900),
    )
    atomic_replace_catalog(catalog, metadata, catalog_dir=tmp_path)

    parquet_path = tmp_path / "restaurants.parquet"
    metadata_path = tmp_path / "metadata.json"
    assert parquet_path.exists()
    assert metadata_path.exists()
    loaded = pd.read_parquet(parquet_path)
    assert len(loaded) == 1
    assert loaded.iloc[0]["id"] == "abc123"
    payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert payload["counts"]["unique_restaurants"] == 1
    assert payload["budget_bands"]["cuts"] == [500, 900]

    # Second write replaces both files.
    catalog2 = catalog.copy()
    catalog2.loc[0, "votes"] = 999
    metadata2 = build_metadata(
        catalog2,
        raw_rows=2,
        dropped_missing_name=0,
        cuts=(500, 900),
    )
    atomic_replace_catalog(catalog2, metadata2, catalog_dir=tmp_path)
    loaded2 = pd.read_parquet(parquet_path)
    assert int(loaded2.iloc[0]["votes"]) == 999
    payload2 = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert payload2["counts"]["raw_rows"] == 2
    assert not (tmp_path / ".restaurants.parquet.tmp").exists()
    assert not (tmp_path / ".metadata.json.tmp").exists()
