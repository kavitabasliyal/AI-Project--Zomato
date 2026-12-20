"""Phase 4 catalog store tests."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.catalog.store import BUILD_COMMAND, CatalogNotFoundError, CatalogStore
from app.ingestion.build_catalog import DEFAULT_CATALOG_DIR, build_metadata
from app.ingestion.dedupe import OUTPUT_COLUMNS


def _sample_rows() -> list[dict[str, object]]:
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
            "name": "Cafe Coffee Day",
            "url": "https://example.com/ccd",
            "address": "BTM Layout",
            "location": "BTM",
            "listed_areas": ["BTM"],
            "cuisines": ["Cafe"],
            "cost_for_two": 400,
            "rating": None,
            "votes": 10,
            "rest_type": "Cafe",
            "online_order": False,
            "book_table": True,
            "dishes": [],
            "listed_types": ["Cafes"],
            "review_snippets": [],
        },
    ]


def _write_catalog(catalog_dir: Path, rows: list[dict[str, object]]) -> None:
    catalog_dir.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows).reindex(columns=OUTPUT_COLUMNS)
    frame.to_parquet(catalog_dir / "restaurants.parquet", index=False)
    cuts = (400, 700)
    metadata = build_metadata(
        frame,
        raw_rows=len(rows),
        dropped_missing_name=0,
        cuts=cuts,
    )
    (catalog_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )


def test_missing_parquet_names_build_command(tmp_path: Path) -> None:
    with pytest.raises(CatalogNotFoundError, match=BUILD_COMMAND):
        CatalogStore(tmp_path)


def test_parquet_without_metadata_names_missing_file(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    (tmp_path / "metadata.json").unlink()
    with pytest.raises(CatalogNotFoundError, match="metadata.json"):
        CatalogStore(tmp_path)


def test_corrupt_parquet_raises_read_error(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    (tmp_path / "restaurants.parquet").write_bytes(b"not-a-parquet-file")
    with pytest.raises(ValueError, match="Failed to read restaurant catalog"):
        CatalogStore(tmp_path)


def test_known_and_unknown_id_lookup(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    store = CatalogStore(tmp_path)
    found = store.get_by_id("aaaaaaaaaaaaaaaa")
    assert found is not None
    assert found.name == "Spice Elephant"
    assert found.cuisines == ["Chinese", "Thai"]
    assert found.rating == 4.1
    assert found.cost_for_two == 800
    assert store.get_by_id("ffffffffffffffff") is None


def test_id_lookup_is_case_insensitive(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    store = CatalogStore(tmp_path)
    found = store.get_by_id("AAAAAAAAAAAAAAAA")
    assert found is not None
    assert found.id == "aaaaaaaaaaaaaaaa"


def test_duplicate_ids_keep_first_row(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    rows = _sample_rows()
    duplicate = dict(rows[0])
    duplicate["name"] = "Spice Elephant Duplicate"
    duplicate["votes"] = 1
    rows.append(duplicate)
    _write_catalog(tmp_path, rows)

    with caplog.at_level("WARNING"):
        store = CatalogStore(tmp_path)

    found = store.get_by_id("aaaaaaaaaaaaaaaa")
    assert found is not None
    assert found.name == "Spice Elephant"
    assert store.restaurant_count == 2
    assert "duplicate id" in caplog.text.lower()


def test_empty_catalog_loads(tmp_path: Path) -> None:
    empty_rows: list[dict[str, object]] = []
    frame = pd.DataFrame(empty_rows, columns=OUTPUT_COLUMNS)
    tmp_path.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(tmp_path / "restaurants.parquet", index=False)
    metadata = build_metadata(
        frame,
        raw_rows=0,
        dropped_missing_name=0,
        cuts=None,
    )
    (tmp_path / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )

    store = CatalogStore(tmp_path)
    assert store.restaurant_count == 0
    assert store.locations() == []
    assert store.cuisines() == []
    assert store.budget_bands()["known"] is False
    assert store.get_by_id("aaaaaaaaaaaaaaaa") is None


def test_options_come_from_metadata(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    store = CatalogStore(tmp_path)
    options = store.options()
    assert "Banashankari" in options["locations"]
    assert "BTM" in options["locations"]
    assert any(item["name"] == "Chinese" for item in options["cuisines"])
    assert options["budget_bands"]["cuts"] == [400, 700]


def test_store_keeps_in_memory_copy_after_disk_change(tmp_path: Path) -> None:
    _write_catalog(tmp_path, _sample_rows())
    store = CatalogStore(tmp_path)
    assert store.get_by_id("aaaaaaaaaaaaaaaa") is not None

    # Rebuild on disk with only the second restaurant.
    _write_catalog(tmp_path, [_sample_rows()[1]])
    assert store.get_by_id("aaaaaaaaaaaaaaaa") is not None
    assert store.restaurant_count == 2

    refreshed = CatalogStore(tmp_path)
    assert refreshed.get_by_id("aaaaaaaaaaaaaaaa") is None
    assert refreshed.restaurant_count == 1


@pytest.mark.skipif(
    not (DEFAULT_CATALOG_DIR / "restaurants.parquet").exists(),
    reason="Phase 3 catalog not built yet",
)
def test_real_catalog_lookup_and_options() -> None:
    store = CatalogStore(DEFAULT_CATALOG_DIR)
    assert store.loaded is True
    assert store.restaurant_count > 0

    sample_id = str(store.frame.iloc[0]["id"])
    restaurant = store.get_by_id(sample_id)
    assert restaurant is not None
    assert restaurant.id == sample_id
    assert restaurant.name

    options = store.options()
    assert "Banashankari" in options["locations"]
    assert "Delhi" not in options["locations"]
    assert "Bangalore" not in options["locations"]
    assert options["budget_bands"]["known"] is True
    assert options["budget_bands"]["cuts"] == [300, 500]
