"""Streamlit preference form and recommendation cards — NammaCrave UI."""

from __future__ import annotations

import html
import sys
from pathlib import Path
from typing import Any, Optional

# Streamlit adds the script directory (app/) to sys.path, not the project root.
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import streamlit as st

from app.catalog.store import BUILD_COMMAND, CatalogNotFoundError, CatalogStore
from app.models import BudgetBand, Card, Preferences
from app.service import PreferenceValidationError, RecommendationService

_BUDGET_ANY = "Any"

_MOOD_PRESETS: list[tuple[str, str]] = [
    ("Lively evening", "lively evening, buzzing spot, good for going out"),
    ("Quiet & cozy", "quiet and cozy, calm seating, relaxed vibe"),
    ("Quick comfort", "quick comfort food, fast service, casual"),
    ("Rainy-day coffee", "rainy-day coffee, cafe, warm drinks, cozy indoor"),
]


def _inject_styles() -> None:
    st.markdown(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700&family=Spline+Sans+Mono:wght@400;500;600&family=Wix+Madefor+Display:wght@600;700&display=swap');

:root {
  --brand-orange: #FC8019;
  --success: #1B873F;
  --success-container: #E6F4EA;
  --on-success-container: #0D5325;
  --primary: #984800;
  --on-primary: #FFFFFF;
  --primary-container: #FC8019;
  --on-primary-container: #5E2A00;
  --background: #FFF8F5;
  --on-background: #241912;
  --surface: #FFF8F5;
  --surface-low: #FFF1EA;
  --surface-container: #FFEADF;
  --surface-highest: #F4DED3;
  --surface-lowest: #FFFFFF;
  --on-surface: #241912;
  --on-surface-variant: #574236;
  --outline: #8B7264;
  --outline-variant: #DEC1B0;
  --font-display: "Wix Madefor Display", sans-serif;
  --font-body: "Instrument Sans", sans-serif;
  --font-mono: "Spline Sans Mono", monospace;
}

html, body, [class*="css"] {
  font-family: var(--font-body);
  color: var(--on-surface);
}

.stApp {
  background: var(--surface);
}

[data-testid="stHeader"] {
  background: var(--surface);
  border-bottom: 1px solid var(--outline-variant);
}

[data-testid="stToolbar"] {
  right: 0.75rem;
}

.block-container {
  max-width: 28rem;
  padding-top: 1rem;
  padding-bottom: 3.5rem;
  padding-left: 1rem;
  padding-right: 1rem;
}

/* —— Header —— */
.nc-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin: 0 0 1.25rem;
  animation: nc-rise 0.45s cubic-bezier(0.2, 0, 0, 1) both;
}

.nc-pin {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2.25rem;
  height: 2.25rem;
  border-radius: 9999px;
  background: var(--surface-low);
  color: var(--brand-orange);
  flex-shrink: 0;
}

.nc-pin svg {
  width: 1.25rem;
  height: 1.25rem;
  fill: currentColor;
}

.nc-brand-line {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 0.7rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--brand-orange);
  margin: 0 0 0.1rem;
}

.nc-area-hint {
  margin: 0;
  font-size: 0.75rem;
  line-height: 1rem;
  color: var(--on-surface-variant);
}

/* —— Mood hero —— */
.nc-mood {
  margin: 0 0 0.85rem;
  animation: nc-rise 0.5s cubic-bezier(0.2, 0, 0, 1) 0.04s both;
}

.nc-mood h1 {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 1.75rem;
  line-height: 2.125rem;
  letter-spacing: -0.3px;
  margin: 0 0 0.35rem;
  color: var(--on-surface);
  text-wrap: balance;
}

.nc-mood p {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.25rem;
  color: var(--on-surface-variant);
  text-wrap: pretty;
}

/* —— Summary strip —— */
.nc-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 1.25rem 0 1rem;
  padding: 0.55rem 0.75rem;
  border-radius: 12px;
  background: var(--surface-low);
  border: 1px solid var(--outline-variant);
  animation: nc-rise 0.45s cubic-bezier(0.2, 0, 0, 1) both;
}

.nc-summary-left {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
  font-family: var(--font-body);
  font-weight: 600;
  font-size: 0.75rem;
  line-height: 1rem;
  letter-spacing: 0.2px;
  color: var(--on-surface);
}

.nc-summary-left .nc-spark {
  color: var(--primary);
  flex-shrink: 0;
}

.nc-summary-right {
  font-family: var(--font-mono);
  font-size: 0.8125rem;
  font-weight: 500;
  color: var(--primary);
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}

/* —— Note chips —— */
.nc-notes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin: 0 0 0.85rem;
  animation: nc-rise 0.4s ease both;
}

.nc-chip {
  display: inline-flex;
  align-items: center;
  padding: 0.3rem 0.7rem;
  border-radius: 9999px;
  border: 1px solid var(--outline-variant);
  background: var(--surface-lowest);
  color: var(--on-surface-variant);
  font-size: 0.75rem;
  font-weight: 600;
  letter-spacing: 0.2px;
}

.nc-chip.warn {
  color: #93000A;
  border-color: #FFDAD6;
  background: #FFDAD6;
}

/* —— Result copy —— */
.nc-section-label {
  font-family: var(--font-body);
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.3px;
  text-transform: uppercase;
  color: var(--primary);
  margin: 0 0 0.4rem;
}

.nc-result-summary {
  margin: 0 0 1.1rem;
  font-size: 0.95rem;
  line-height: 1.5;
  color: var(--on-surface);
  animation: nc-rise 0.5s ease both;
}

/* —— Cards —— */
.nc-card {
  margin: 0 0 1rem;
  padding: 1rem;
  border-radius: 16px;
  background: var(--surface-lowest);
  border: 1px solid var(--outline-variant);
  box-shadow: 0 1px 3px rgba(36, 25, 18, 0.06);
  animation: nc-rise 0.55s cubic-bezier(0.2, 0, 0, 1) both;
}

.nc-card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 0 0 0.75rem;
}

.nc-card-title-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
  flex-wrap: wrap;
}

.nc-rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0.15rem 0.4rem;
  border-radius: 6px;
  font-family: var(--font-mono);
  font-size: 0.8125rem;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  background: var(--surface-container);
  color: var(--on-surface);
  flex-shrink: 0;
}

.nc-rank.top {
  background: var(--primary);
  color: var(--on-primary);
}

.nc-name {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 1.0625rem;
  line-height: 1.375rem;
  margin: 0;
  color: var(--on-surface);
}

.nc-name a {
  color: inherit;
  text-decoration: none;
  border-bottom: 1px solid transparent;
  transition: border-color 120ms ease-out, color 120ms ease-out;
}

.nc-name a:hover {
  color: var(--primary);
  border-bottom-color: var(--outline-variant);
}

.nc-meta-line {
  margin: 0.25rem 0 0;
  font-size: 0.75rem;
  line-height: 1rem;
  color: var(--on-surface-variant);
  font-variant-numeric: tabular-nums;
}

.nc-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.25rem;
  flex-shrink: 0;
}

.nc-rating {
  display: inline-flex;
  align-items: center;
  gap: 0.2rem;
  font-family: var(--font-mono);
  font-size: 0.8125rem;
  font-weight: 500;
  color: var(--on-surface);
  font-variant-numeric: tabular-nums;
}

.nc-rating .star {
  color: var(--success);
  font-size: 0.95rem;
}

.nc-cuisines {
  margin: 0 0 0.75rem;
  font-size: 0.8125rem;
  color: var(--on-surface-variant);
}

.nc-why {
  border-radius: 12px;
  background: var(--surface-low);
  padding: 0.75rem;
}

.nc-why-label {
  display: block;
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.3px;
  text-transform: uppercase;
  color: var(--primary);
  margin: 0 0 0.3rem;
}

.nc-why p {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.35rem;
  color: var(--on-surface);
  text-wrap: pretty;
}

.nc-empty {
  padding: 1.25rem 1rem;
  border-radius: 16px;
  border: 1px dashed var(--outline-variant);
  color: var(--on-surface-variant);
  background: var(--surface-low);
  text-align: center;
  font-size: 0.875rem;
}

/* —— Streamlit widgets —— */
div[data-testid="stForm"] {
  border: 0 !important;
  background: transparent !important;
  padding: 0 !important;
  box-shadow: none !important;
}

.stTextInput label,
.stSelectbox label,
.stMultiSelect label,
.stSlider label,
.stTextArea label,
.stPills label {
  font-family: var(--font-body) !important;
  font-weight: 600 !important;
  font-size: 0.75rem !important;
  letter-spacing: 0.2px !important;
  color: var(--on-surface-variant) !important;
}

div[data-baseweb="select"] > div,
div[data-baseweb="input"] > div,
.stTextInput input,
.stTextArea textarea {
  background-color: var(--surface-lowest) !important;
  color: var(--on-surface) !important;
  border-color: var(--outline-variant) !important;
  border-radius: 12px !important;
}

.stMultiSelect [data-baseweb="tag"] {
  background-color: rgba(252, 128, 25, 0.18) !important;
  color: var(--on-primary-container) !important;
}

.stSlider [data-baseweb="slider"] div[role="slider"] {
  background-color: var(--brand-orange) !important;
}

div[data-testid="stFormSubmitButton"] button {
  background: var(--brand-orange) !important;
  border: 0 !important;
  color: #5E2A00 !important;
  font-family: var(--font-display) !important;
  font-weight: 700 !important;
  border-radius: 9999px !important;
  padding: 0.55rem 1.35rem !important;
  width: 100%;
  transition: opacity 120ms ease-out, transform 120ms ease-out;
}

div[data-testid="stFormSubmitButton"] button:hover {
  opacity: 0.92;
  transform: scale(0.99);
}

/* Mood pills selected state */
div[data-testid="stPills"] button[aria-pressed="true"] {
  background: var(--primary-container) !important;
  border-color: var(--primary-container) !important;
  color: var(--on-primary-container) !important;
}

div[data-testid="stExpander"] {
  border: 1px solid var(--outline-variant) !important;
  border-radius: 12px !important;
  background: var(--surface-lowest) !important;
  margin-bottom: 0.75rem;
}

@keyframes nc-rise {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (max-width: 640px) {
  .block-container {
    padding-top: 0.75rem;
  }

  .nc-mood h1 {
    font-size: 1.65rem;
  }
}
</style>
        """,
        unsafe_allow_html=True,
    )


@st.cache_resource(show_spinner=False)
def _load_catalog() -> CatalogStore:
    return CatalogStore()


@st.cache_resource(show_spinner=False)
def _load_service() -> RecommendationService:
    return RecommendationService(_load_catalog())


def _budget_choice_labels(budget_bands: dict[str, Any]) -> list[tuple[str, Optional[BudgetBand]]]:
    """Return display label -> band pairs, with Any first."""
    labels = budget_bands.get("labels") if isinstance(budget_bands, dict) else None
    if not isinstance(labels, dict):
        labels = {}

    def label_for(band: BudgetBand, fallback: str) -> str:
        value = labels.get(band.value)
        if isinstance(value, str) and value.strip():
            return value.strip()
        return fallback

    return [
        (_BUDGET_ANY, None),
        (label_for(BudgetBand.LOW, "Low"), BudgetBand.LOW),
        (label_for(BudgetBand.MEDIUM, "Medium"), BudgetBand.MEDIUM),
        (label_for(BudgetBand.HIGH, "High"), BudgetBand.HIGH),
    ]


def _cuisine_names(cuisines: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for item in cuisines:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def _format_cost(card: Card) -> str:
    if card.cost_for_two is not None:
        return f"₹{card.cost_for_two:,} for two"
    return card.cost_label or "Cost n/a"


def _format_rating(rating: Optional[float]) -> str:
    if rating is None:
        return "—"
    return f"{rating:.1f}"


def _place_line(card: Card) -> str:
    parts: list[str] = []
    if card.address:
        # Keep the first segment of address for a compact line.
        first = card.address.split(",")[0].strip()
        if first:
            parts.append(first)
    elif card.location:
        parts.append(card.location)
    parts.append(_format_cost(card))
    return " · ".join(parts)


def _render_card(card: Card, index: int) -> None:
    rank = int(card.rank)
    name = html.escape(card.name)
    cuisines = html.escape(card.cuisines) if card.cuisines else ""
    rating = html.escape(_format_rating(card.rating))
    place = html.escape(_place_line(card))
    explanation = html.escape(card.explanation)
    rank_class = "nc-rank top" if rank == 1 else "nc-rank"

    if card.url:
        title_html = (
            f'<a href="{html.escape(card.url, quote=True)}" '
            f'target="_blank" rel="noopener noreferrer">{name}</a>'
        )
    else:
        title_html = name

    delay = 0.06 + (index * 0.05)
    st.markdown(
        f"""
<article class="nc-card" style="animation-delay: {delay:.2f}s;">
  <header class="nc-card-top">
    <div>
      <div class="nc-card-title-row">
        <span class="{rank_class}">#{rank}</span>
        <h3 class="nc-name">{title_html}</h3>
      </div>
      <p class="nc-meta-line">{place}</p>
    </div>
    <div class="nc-side">
      <span class="nc-rating">
        <span class="star" aria-hidden="true">★</span>
        {rating}
      </span>
    </div>
  </header>
  {f'<p class="nc-cuisines">{cuisines}</p>' if cuisines else ''}
  <div class="nc-why">
    <span class="nc-why-label">Why it fits</span>
    <p>{explanation}</p>
  </div>
</article>
        """,
        unsafe_allow_html=True,
    )


def _compose_notes(mood_text: str, preset_label: Optional[str]) -> str:
    parts: list[str] = []
    if mood_text.strip():
        parts.append(mood_text.strip())
    if preset_label:
        for label, phrase in _MOOD_PRESETS:
            if label == preset_label:
                if phrase not in (mood_text or "").lower():
                    parts.append(phrase)
                break
    notes = " · ".join(parts)
    return notes[:280]


def main() -> None:
    st.set_page_config(
        page_title="NammaCrave",
        layout="centered",
        initial_sidebar_state="collapsed",
    )
    _inject_styles()

    try:
        catalog = _load_catalog()
        service = _load_service()
    except CatalogNotFoundError as exc:
        st.error(str(exc))
        st.info(f"Build the catalog first, then refresh this page:\n\n`{BUILD_COMMAND}`")
        st.stop()
        return

    locations = catalog.locations()
    cuisine_options = _cuisine_names(catalog.cuisines())
    budget_choices = _budget_choice_labels(catalog.budget_bands())
    budget_labels = [label for label, _ in budget_choices]
    budget_by_label = {label: band for label, band in budget_choices}

    st.markdown(
        """
<div class="nc-header">
  <span class="nc-pin" aria-hidden="true"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z"/></svg></span>
  <div>
    <p class="nc-brand-line">NammaCrave</p>
    <p class="nc-area-hint">Bangalore mood &amp; neighbourhood discovery</p>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
<section class="nc-mood" aria-labelledby="mood-heading">
  <h1 id="mood-heading">What are you in the mood for?</h1>
  <p>Pick a craving or vibe. We shortlist local spots and explain the best fits.</p>
</section>
        """,
        unsafe_allow_html=True,
    )

    with st.form("preferences"):
        location = st.selectbox(
            "Neighbourhood",
            options=locations,
            index=None,
            placeholder="Select a Bangalore neighbourhood",
        )
        mood_text = st.text_input(
            "Describe your food mood",
            value="",
            max_chars=200,
            placeholder="Wood-fired pizza, quiet coffee, late dosa…",
        )
        mood_labels = [label for label, _ in _MOOD_PRESETS]
        mood_preset = st.pills(
            "Mood presets",
            options=mood_labels,
            selection_mode="single",
            default=None,
        )

        with st.expander("More filters", expanded=False):
            left, right = st.columns(2)
            with left:
                budget_label = st.selectbox(
                    "Budget",
                    options=budget_labels,
                    index=0,
                )
            with right:
                min_rating = st.slider(
                    "Minimum rating",
                    min_value=0.0,
                    max_value=5.0,
                    value=3.5,
                    step=0.1,
                )
            cuisines = st.multiselect(
                "Cuisine",
                options=cuisine_options,
                help="Leave empty for any cuisine.",
                placeholder="Any cuisine",
            )

        submitted = st.form_submit_button("Rank shortlist")

    if not submitted:
        return

    if not location:
        st.warning("Choose a neighbourhood to get recommendations.")
        return

    notes = _compose_notes(mood_text, mood_preset)
    preferences = Preferences(
        location=location,
        budget=budget_by_label.get(budget_label),
        cuisines=list(cuisines),
        min_rating=float(min_rating),
        notes=notes,
    )

    with st.spinner("Shortlisting local spots…"):
        try:
            result = service.recommend(preferences)
        except PreferenceValidationError as exc:
            st.error(str(exc))
            return

    top_n = len(result.recommendations)
    mood_hint = mood_text.strip() or (mood_preset or "your mood")
    summary_text = (
        f"Ranked {top_n} fit{'s' if top_n != 1 else ''} in "
        f"{html.escape(location)} for “{html.escape(str(mood_hint))}”"
    )
    st.markdown(
        f"""
<div class="nc-summary">
  <div class="nc-summary-left">
    <span class="nc-spark" aria-hidden="true">✦</span>
    <span>{summary_text}</span>
  </div>
  <span class="nc-summary-right">Top {top_n or '—'}</span>
</div>
        """,
        unsafe_allow_html=True,
    )

    notes_html: list[str] = []
    for item in result.relaxations:
        notes_html.append(f'<span class="nc-chip">{html.escape(item)}</span>')
    if result.used_fallback:
        notes_html.append(
            '<span class="nc-chip warn">'
            "Catalog ranking — language model unavailable"
            "</span>"
        )
    if notes_html:
        st.markdown(
            f'<div class="nc-notes">{"".join(notes_html)}</div>',
            unsafe_allow_html=True,
        )

    if result.summary:
        st.markdown(
            '<div class="nc-section-label">Summary</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<p class="nc-result-summary">{html.escape(result.summary)}</p>',
            unsafe_allow_html=True,
        )

    if not result.recommendations:
        st.markdown(
            '<div class="nc-empty">No restaurants matched these filters. '
            "Try a broader mood or loosen the filters.</div>",
            unsafe_allow_html=True,
        )
        return

    for index, card in enumerate(result.recommendations):
        _render_card(card, index)


if __name__ == "__main__":
    main()
