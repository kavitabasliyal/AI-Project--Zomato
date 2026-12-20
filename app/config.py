"""Application settings loaded from the environment."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the recommendation service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_base_url: str = Field(
        default="https://api.groq.com/openai/v1",
        alias="LLM_BASE_URL",
    )
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_model: str = Field(
        default="openai/gpt-oss-120b",
        alias="LLM_MODEL",
    )

    llm_timeout_seconds: float = Field(default=30, alias="LLM_TIMEOUT_SECONDS")
    llm_temperature: float = Field(default=0.2, alias="LLM_TEMPERATURE")
    candidate_limit: int = Field(default=15, alias="CANDIDATE_LIMIT")
    top_k: int = Field(default=5, alias="TOP_K")

    @field_validator("llm_timeout_seconds")
    @classmethod
    def timeout_must_be_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("LLM_TIMEOUT_SECONDS must be greater than 0")
        return value

    @field_validator("llm_temperature")
    @classmethod
    def temperature_in_range(cls, value: float) -> float:
        if value < 0:
            raise ValueError("LLM_TEMPERATURE must be greater than or equal to 0")
        return value

    @model_validator(mode="after")
    def limits_must_be_valid(self) -> Settings:
        if self.candidate_limit <= 0:
            raise ValueError("CANDIDATE_LIMIT must be greater than 0")
        if self.top_k <= 0:
            raise ValueError("TOP_K must be greater than 0")
        if self.top_k > self.candidate_limit:
            raise ValueError(
                "TOP_K must be less than or equal to CANDIDATE_LIMIT; "
                "the shortlist cannot be smaller than the card count"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
