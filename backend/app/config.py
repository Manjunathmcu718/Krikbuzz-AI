from pathlib import Path

from pydantic import EmailStr, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: str = Field(min_length=1, repr=False)
    jwt_secret: str = Field(min_length=1, repr=False)
    admin_email: EmailStr
    admin_password: str = Field(min_length=1, max_length=1024, repr=False)
    demo_ball_interval_sec: float = Field(default=2.0, gt=0, allow_inf_nan=False)

    # Use active model IDs from the provider dashboards. Blank pairs are optional.
    gemini_api_key: str = Field(default="", repr=False)
    gemini_model: str = ""
    mistral_api_key: str = Field(default="", repr=False)
    mistral_model: str = ""
    openrouter_api_key: str = Field(default="", repr=False)
    openrouter_model: str = ""
    groq_api_key: str = Field(default="", repr=False)
    groq_model: str = ""
    openai_api_key: str = Field(default="", repr=False)

    @field_validator("demo_ball_interval_sec")
    @classmethod
    def cap_interval(cls, seconds: float) -> float:
        # Leave one second of the three-second delivery budget for I/O jitter.
        return min(seconds, 2.0)
