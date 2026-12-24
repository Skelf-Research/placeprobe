"""Runtime settings, read from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Model provider (any OpenAI-compatible endpoint with vision support)
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_base_url: str | None = Field(default=None, alias="OPENAI_BASE_URL")
    model: str = Field(default="gpt-4o", alias="PLACEPROBE_MODEL")
    request_timeout: float = Field(default=120.0, alias="PLACEPROBE_REQUEST_TIMEOUT", gt=0)

    # Storage
    data_dir: Path = Field(default=Path("./data"), alias="PLACEPROBE_DATA_DIR")
    retention_hours: float = Field(default=24.0, alias="PLACEPROBE_RETENTION_HOURS", ge=0)
    max_upload_mb: float = Field(default=15.0, alias="PLACEPROBE_MAX_UPLOAD_MB", gt=0)
    max_image_side: int = Field(default=2048, alias="PLACEPROBE_MAX_IMAGE_SIDE", gt=0)

    # Optional single shared token. When set, the UI and API require it.
    api_token: str | None = Field(default=None, alias="PLACEPROBE_API_TOKEN")

    # Optional reverse image search (SerpApi Google Lens). It needs the image to be
    # reachable from the internet, so both values must be set.
    serpapi_api_key: str | None = Field(default=None, alias="SERPAPI_API_KEY")
    public_base_url: str | None = Field(default=None, alias="PLACEPROBE_PUBLIC_BASE_URL")

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'placeprobe.db').as_posix()}"

    @property
    def web_search_enabled(self) -> bool:
        return bool(self.serpapi_api_key and self.public_base_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
