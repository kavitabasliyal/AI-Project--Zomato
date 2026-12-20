"""Load the raw Zomato dataset from Hugging Face."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DATASET_ID = "ManikaSaini/zomato-restaurant-recommendation"
DATASET_SPLIT = "train"

# Project root: app/ingestion/load.py → parents[2]
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = _PROJECT_ROOT / "data" / "raw"


def load_raw_restaurants(
    *,
    cache_dir: Path | str | None = None,
) -> pd.DataFrame:
    """Return the Hugging Face ``train`` split as a pandas DataFrame.

    Downloads into ``data/raw`` by default so the Hugging Face cache stays
    inside the project. Raises on network or dataset errors; callers must not
    write the catalog until this returns successfully.
    """
    # Imported here so a recommendation request never loads Hugging Face.
    from datasets import load_dataset

    resolved = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
    resolved.mkdir(parents=True, exist_ok=True)

    dataset = load_dataset(
        DATASET_ID,
        split=DATASET_SPLIT,
        cache_dir=str(resolved),
    )
    frame = dataset.to_pandas()
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("expected a pandas DataFrame from the train split")
    return frame
