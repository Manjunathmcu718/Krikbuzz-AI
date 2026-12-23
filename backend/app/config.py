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

    database_url: str = Field(min_length=1)
    jwt_secret: str = Field(min_length=1)
    admin_email: EmailStr
    admin_password: str = Field(min_length=1, max_length=1024)
    demo_ball_interval_sec: float = Field(default=2.5, gt=0, allow_inf_nan=False)

    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    openai_api_key: str = ""

    @field_validator("demo_ball_interval_sec")
    @classmethod
    def cap_interval(cls, seconds: float) -> float:
        return min(seconds, 3.0)
