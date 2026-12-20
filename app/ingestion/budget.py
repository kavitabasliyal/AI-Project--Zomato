"""Budget-band edges shared by the catalog build and the request path."""

from __future__ import annotations

import math
from typing import Optional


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
