"""Offline catalog build: Hugging Face → Parquet + metadata.json."""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from app.ingestion.clean import clean_frame
from app.ingestion.dedupe import OUTPUT_COLUMNS, dedupe_restaurants
from app.ingestion.load import load_raw_restaurants

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG_DIR = _PROJECT_ROOT / "data" / "catalog"
PARQUET_NAME = "restaurants.parquet"
METADATA_NAME = "metadata.json"

# A cost equal to a cut belongs to the lower band:
# low: cost <= cut_low_medium
# medium: cut_low_medium < cost <= cut_medium_high
# high: cost > cut_medium_high
BUDGET_BOUNDARY_RULE = (
    "A cost equal to a tertile cut belongs to the lower band: "
    "low includes cut_low_medium; medium includes cut_medium_high; "
    "high is strictly above cut_medium_high."
)


def compute_budget_cuts(costs: pd.Series) -> Optional[tuple[int, int]]:
    """Return ``(cut_low_medium, cut_medium_high)`` tertile edges, or None."""
    values = pd.to_numeric(costs, errors="coerce").dropna()
    if values.empty:
        return None

    cut_low = int(math.floor(float(values.quantile(1.0 / 3.0))))
    cut_high = int(math.floor(float(values.quantile(2.0 / 3.0))))
    if cut_high < cut_low:
        cut_high = cut_low
    return cut_low, cut_high


def assign_budget_band(
    cost: object,
    cuts: Optional[tuple[int, int]],
) -> Optional[str]:
    """Map a cost to ``low``, ``medium``, or ``high`` using documented edges."""
    if cuts is None:
        return None
    if cost is None or (isinstance(cost, float) and math.isnan(cost)):
        return None
    try:
        amount = int(cost)
    except (TypeError, ValueError):
        return None

    cut_low, cut_high = cuts
    if amount <= cut_low:
        return "low"
    if amount <= cut_high:
        return "medium"
    return "high"


def _canonical_label(values: list[str]) -> str:
    """Pick a display spelling: most common, then lexicographically smallest."""
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0]


def collect_locations(frame: pd.DataFrame) -> list[str]:
    """Sorted unique localities, case-insensitive with a stable display label."""
    buckets: dict[str, list[str]] = {}
    for value in frame["location"].tolist():
        text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()
        if not text:
            continue
        key = text.casefold()
        buckets.setdefault(key, []).append(text)
    labels = [_canonical_label(spellings) for spellings in buckets.values()]
    return sorted(labels, key=str.casefold)


def collect_cuisine_counts(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Cuisine tokens with restaurant counts, sorted by count then name."""
    buckets: dict[str, list[str]] = {}
    occurrence: dict[str, int] = {}
    for cuisines in frame["cuisines"].tolist():
        if not isinstance(cuisines, list):
            continue
        seen_in_row: set[str] = set()
        for token in cuisines:
            text = str(token).strip()
            if not text:
                continue
            key = text.casefold()
            if key in seen_in_row:
                continue
            seen_in_row.add(key)
            buckets.setdefault(key, []).append(text)
            occurrence[key] = occurrence.get(key, 0) + 1

    rows = [
        {"name": _canonical_label(buckets[key]), "count": occurrence[key]}
        for key in occurrence
    ]
    rows.sort(key=lambda item: (-item["count"], str(item["name"]).casefold()))
    return rows


def build_metadata(
    catalog: pd.DataFrame,
    *,
    raw_rows: int,
    dropped_missing_name: int,
    cuts: Optional[tuple[int, int]],
    built_at: Optional[datetime] = None,
) -> dict[str, Any]:
    """Assemble ``metadata.json`` contents for form options and build stats."""
    stamp = built_at or datetime.now(timezone.utc)
    missing_rating = int(catalog["rating"].isna().sum()) if len(catalog) else 0
    missing_cost = int(catalog["cost_for_two"].isna().sum()) if len(catalog) else 0

    if cuts is None:
        budget_bands: dict[str, Any] = {
            "known": False,
            "cuts": None,
            "cut_low_medium": None,
            "cut_medium_high": None,
            "labels": {
                "low": "Low · cost unknown",
                "medium": "Medium · cost unknown",
                "high": "High · cost unknown",
            },
            "boundary_rule": BUDGET_BOUNDARY_RULE,
        }
    else:
        cut_low, cut_high = cuts
        budget_bands = {
            "known": True,
            "cuts": [cut_low, cut_high],
            "cut_low_medium": cut_low,
            "cut_medium_high": cut_high,
            "labels": {
                "low": f"Low · up to ₹{cut_low}",
                "medium": f"Medium · ₹{cut_low}–₹{cut_high}",
                "high": f"High · above ₹{cut_high}",
            },
            "boundary_rule": BUDGET_BOUNDARY_RULE,
        }

    return {
        "built_at": stamp.isoformat(),
        "counts": {
            "raw_rows": int(raw_rows),
            "dropped_missing_name": int(dropped_missing_name),
            "unique_restaurants": int(len(catalog)),
            "missing_rating": missing_rating,
            "missing_cost": missing_cost,
        },
        "locations": collect_locations(catalog),
        "cuisines": collect_cuisine_counts(catalog),
        "budget_bands": budget_bands,
    }


def _write_parquet(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # List columns stay as Python objects; pyarrow handles them.
    frame.to_parquet(path, index=False)


def _write_metadata(path: Path, metadata: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def atomic_replace_catalog(
    catalog: pd.DataFrame,
    metadata: dict[str, Any],
    *,
    catalog_dir: Path,
) -> None:
    """Write temp Parquet and metadata, then replace the live pair.

    Both temps are fully written before either live file is replaced. Metadata
    is swapped first, then Parquet, so a reader never sees new restaurant rows
    paired with old budget bands.
    """
    catalog_dir.mkdir(parents=True, exist_ok=True)
    live_parquet = catalog_dir / PARQUET_NAME
    live_metadata = catalog_dir / METADATA_NAME
    temp_parquet = catalog_dir / f".{PARQUET_NAME}.tmp"
    temp_metadata = catalog_dir / f".{METADATA_NAME}.tmp"

    try:
        _write_parquet(temp_parquet, catalog)
        _write_metadata(temp_metadata, metadata)
        temp_metadata.replace(live_metadata)
        temp_parquet.replace(live_parquet)
    except Exception:
        for path in (temp_parquet, temp_metadata):
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
        raise


def build_catalog_frame(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any], dict[str, int]]:
    """Run clean → drop empty names → dedupe and return catalog plus metadata."""
    cleaned = clean_frame(raw)
    raw_rows = int(len(raw))
    named = cleaned[cleaned["name"].astype(str).str.strip() != ""].copy()
    dropped_missing_name = int(len(cleaned) - len(named))
    catalog = dedupe_restaurants(named)
    # Keep a stable column order for the serving file.
    catalog = catalog.reindex(columns=OUTPUT_COLUMNS)

    cuts = compute_budget_cuts(catalog["cost_for_two"])
    metadata = build_metadata(
        catalog,
        raw_rows=raw_rows,
        dropped_missing_name=dropped_missing_name,
        cuts=cuts,
    )
    stats = {
        "raw_rows": raw_rows,
        "unique_restaurants": int(len(catalog)),
        "missing_rating": int(metadata["counts"]["missing_rating"]),
        "missing_cost": int(metadata["counts"]["missing_cost"]),
        "dropped_missing_name": dropped_missing_name,
    }
    return catalog, metadata, stats


def print_build_summary(
    stats: dict[str, int],
    metadata: dict[str, Any],
) -> None:
    """Print the Phase 3 build summary lines."""
    bands = metadata["budget_bands"]
    print(f"raw rows: {stats['raw_rows']}")
    print(f"unique restaurants: {stats['unique_restaurants']}")
    print(f"missing rating: {stats['missing_rating']}")
    print(f"missing cost: {stats['missing_cost']}")
    if bands.get("known"):
        cut_low = bands["cut_low_medium"]
        cut_high = bands["cut_medium_high"]
        print(f"budget cuts (₹): low≤{cut_low}, medium≤{cut_high}, high>{cut_high}")
        print(
            f"rupee cuts: {cut_low}, {cut_high} "
            f"({bands['labels']['low']}; {bands['labels']['medium']}; "
            f"{bands['labels']['high']})"
        )
    else:
        print("budget cuts (₹): unknown (no parseable costs)")
        print("rupee cuts: unknown")


def run_build(*, catalog_dir: Path | None = None) -> int:
    """Load, build, write, and print. Returns a process exit code."""
    out_dir = catalog_dir if catalog_dir is not None else DEFAULT_CATALOG_DIR
    try:
        raw = load_raw_restaurants()
    except Exception as exc:  # noqa: BLE001 - surface download failures cleanly
        print(f"catalog build failed while loading dataset: {exc}", file=sys.stderr)
        return 1

    try:
        catalog, metadata, stats = build_catalog_frame(raw)
        atomic_replace_catalog(catalog, metadata, catalog_dir=out_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"catalog build failed: {exc}", file=sys.stderr)
        return 1

    print_build_summary(stats, metadata)
    print(f"wrote {out_dir / PARQUET_NAME}")
    print(f"wrote {out_dir / METADATA_NAME}")
    return 0


def main() -> None:
    raise SystemExit(run_build())


if __name__ == "__main__":
    main()
