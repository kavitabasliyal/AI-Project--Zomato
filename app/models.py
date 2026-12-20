"""Shared data models for preferences, catalog rows, and recommendations."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BudgetBand(str, Enum):
    """Hard-filter budget bands. Empty preference means any cost."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Preferences(BaseModel):
    """User preferences for a recommendation request."""

    model_config = ConfigDict(str_strip_whitespace=True)

    location: str = Field(min_length=1)
    budget: Optional[BudgetBand] = None
    cuisines: list[str] = Field(default_factory=list)
    min_rating: float = Field(default=3.5, ge=0, le=5)
    notes: str = Field(default="", max_length=280)
    include_unrated: bool = False

    @field_validator("location")
    @classmethod
    def location_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("location is required")
        return value.strip()

    @field_validator("cuisines", mode="before")
    @classmethod
    def normalize_cuisines(cls, value: object) -> object:
        if value is None:
            return []
        return value

    @field_validator("cuisines")
    @classmethod
    def strip_cuisines(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]

    @field_validator("notes", mode="before")
    @classmethod
    def normalize_notes(cls, value: object) -> object:
        if value is None:
            return ""
        if isinstance(value, str):
            return value.strip()
        return value


class Restaurant(BaseModel):
    """One serving-catalog restaurant row."""

    id: str
    name: str
    url: str = ""
    address: str = ""
    location: str
    listed_areas: list[str] = Field(default_factory=list)
    cuisines: list[str] = Field(default_factory=list)
    cost_for_two: Optional[int] = None
    rating: Optional[float] = None
    votes: int = 0
    rest_type: Optional[str] = None
    online_order: bool = False
    book_table: bool = False
    dishes: list[str] = Field(default_factory=list, max_length=8)
    listed_types: list[str] = Field(default_factory=list)
    review_snippets: list[str] = Field(default_factory=list, max_length=2)

    @field_validator("review_snippets")
    @classmethod
    def snippets_length(cls, value: list[str]) -> list[str]:
        return [snippet[:240] for snippet in value[:2]]

    @field_validator("dishes")
    @classmethod
    def dishes_cap(cls, value: list[str]) -> list[str]:
        return value[:8]


class Card(BaseModel):
    """One recommendation card shown to the user."""

    rank: int
    id: str
    name: str
    url: str = ""
    address: str = ""
    location: str
    cuisines: str
    rating: Optional[float] = None
    votes: int = 0
    cost_for_two: Optional[int] = None
    cost_label: str
    explanation: str


class RecommendationResult(BaseModel):
    """Service response for a recommendation request."""

    summary: str = ""
    relaxations: list[str] = Field(default_factory=list)
    used_fallback: bool = False
    recommendations: list[Card] = Field(default_factory=list)
