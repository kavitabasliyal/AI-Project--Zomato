"""In-memory restaurant catalog loaded once per process."""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from app.models import Restaurant

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG_DIR = _PROJECT_ROOT / "data" / "catalog"
PARQUET_NAME = "restaurants.parquet"
METADATA_NAME = "metadata.json"
BUILD_COMMAND = "python -m app.ingestion.build_catalog"


class CatalogNotFoundError(FileNotFoundError):
    """Raised when the serving catalog files are missing."""


class CatalogStore:
    """Load Parquet + metadata once and answer id lookups and form options."""

    def __init__(self, catalog_dir: Path | str | None = None) -> None:
        self.catalog_dir = (
            Path(catalog_dir) if catalog_dir is not None else DEFAULT_CATALOG_DIR
        )
        self.parquet_path = self.catalog_dir / PARQUET_NAME
        self.metadata_path = self.catalog_dir / METADATA_NAME

        if not self.parquet_path.exists():
            raise CatalogNotFoundError(
                f"Restaurant catalog not found at {self.parquet_path}. "
                f"Build it with: {BUILD_COMMAND}"
            )
        if not self.metadata_path.exists():
            raise CatalogNotFoundError(
                f"Catalog metadata not found at {self.metadata_path}. "
                f"Rebuild with: {BUILD_COMMAND}"
            )

        try:
            frame = pd.read_parquet(self.parquet_path)
        except Exception as exc:  # noqa: BLE001 - surface corrupt files clearly
            raise ValueError(
                f"Failed to read restaurant catalog at {self.parquet_path}: {exc}"
            ) from exc

        try:
            metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Failed to parse catalog metadata at {self.metadata_path}: {exc}"
            ) from exc

        if not isinstance(metadata, dict):
            raise ValueError(
                f"Catalog metadata at {self.metadata_path} must be a JSON object"
            )

        self._metadata: dict[str, Any] = metadata
        self._frame = frame.reset_index(drop=True)
        self._by_id: dict[str, Restaurant] = {}
        self._load_index()

    def _load_index(self) -> None:
        duplicates = 0
        for row in self._frame.to_dict(orient="records"):
            restaurant = restaurant_from_row(row)
            key = restaurant.id.lower()
            if key in self._by_id:
                duplicates += 1
                continue
            self._by_id[key] = restaurant
        if duplicates:
            logger.warning(
                "Catalog has %s duplicate id(s); keeping the first row for each id",
                duplicates,
            )

    @property
    def frame(self) -> pd.DataFrame:
        """Return the loaded Parquet frame (immutable for callers' purposes)."""
        return self._frame

    @property
    def restaurant_count(self) -> int:
        """Number of unique restaurants available for lookup."""
        return len(self._by_id)

    @property
    def loaded(self) -> bool:
        """True after a successful load. Always True for a live instance."""
        return True

    def get_by_id(self, restaurant_id: str) -> Optional[Restaurant]:
        """Return a restaurant by id, or None when unknown.

        Ids are matched case-insensitively after lowercasing.
        """
        if not restaurant_id:
            return None
        return self._by_id.get(str(restaurant_id).strip().lower())

    def locations(self) -> list[str]:
        """Sorted locality options from metadata."""
        values = self._metadata.get("locations", [])
        if not isinstance(values, list):
            raise ValueError("metadata.locations must be a list")
        return [str(item) for item in values]

    def cuisines(self) -> list[dict[str, Any]]:
        """Cuisine tokens with counts from metadata."""
        values = self._metadata.get("cuisines", [])
        if not isinstance(values, list):
            raise ValueError("metadata.cuisines must be a list")
        return list(values)

    def budget_bands(self) -> dict[str, Any]:
        """Budget band edges and labels from metadata."""
        values = self._metadata.get("budget_bands", {})
        if not isinstance(values, dict):
            raise ValueError("metadata.budget_bands must be an object")
        return dict(values)

    def counts(self) -> dict[str, Any]:
        """Build counts from metadata."""
        values = self._metadata.get("counts", {})
        if not isinstance(values, dict):
            raise ValueError("metadata.counts must be an object")
        return dict(values)

    def options(self) -> dict[str, Any]:
        """Form option payload: locations, cuisines, and budget bands."""
        return {
            "locations": self.locations(),
            "cuisines": self.cuisines(),
            "budget_bands": self.budget_bands(),
        }


def restaurant_from_row(row: dict[str, Any]) -> Restaurant:
    """Convert a Parquet record dict into a ``Restaurant`` model."""
    return Restaurant(
        id=str(row.get("id") or "").strip(),
        name=str(row.get("name") or "").strip(),
        url=_as_str(row.get("url")),
        address=_as_str(row.get("address")),
        location=_as_str(row.get("location")),
        listed_areas=_as_str_list(row.get("listed_areas")),
        cuisines=_as_str_list(row.get("cuisines")),
        cost_for_two=_as_optional_int(row.get("cost_for_two")),
        rating=_as_optional_float(row.get("rating")),
        votes=_as_int(row.get("votes"), default=0),
        rest_type=_as_optional_str(row.get("rest_type")),
        online_order=bool(row.get("online_order", False)),
        book_table=bool(row.get("book_table", False)),
        dishes=_as_str_list(row.get("dishes")),
        listed_types=_as_str_list(row.get("listed_types")),
        review_snippets=_as_str_list(row.get("review_snippets")),
    )


def _as_str(value: object) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def _as_optional_str(value: object) -> Optional[str]:
    text = _as_str(value)
    return text or None


def _as_str_list(value: object) -> list[str]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    # Parquet round-trips list columns as numpy arrays.
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        try:
            value = value.tolist()
        except (TypeError, AttributeError, ValueError):
            pass
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        return []
    return [text]


def _as_optional_int(value: object) -> Optional[int]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_optional_float(value: object) -> Optional[float]:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: object, *, default: int = 0) -> int:
    parsed = _as_optional_int(value)
    return default if parsed is None else parsed
