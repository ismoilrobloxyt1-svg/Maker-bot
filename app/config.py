from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    bot_token: str = ""
    admin_id: str = ""
    database_url: str = "sqlite+aiosqlite:///./maker_local.db"
    webapp_url: str = "http://localhost:8000"
    token_encryption_key: str = ""
    dev_mode: bool = False
    disable_bots: bool = False
    webapp_auth_max_age: int = 86400
    ai_api_url: str = "https://api.openai.com/v1"
    ai_api_key: str = ""
    ai_model: str = "gpt-4o-mini"
    smm_api_url: str = ""
    smm_api_key: str = ""
    log_level: str = "INFO"
    scheduler_interval: int = 60

    @property
    def normalized_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def admin_ids(self) -> list[int]:
        result: list[int] = []
        for part in self.admin_id.replace(";", ",").split(","):
            part = part.strip()
            if part.isdigit():
                result.append(int(part))
        return result

    @property
    def public_url(self) -> str:
        return self.webapp_url.rstrip("/")

    def app_url(self, slug: str, bot_id: int | None = None) -> str:
        url = f"{self.public_url}/app/{slug}"
        if bot_id is not None:
            url += f"?bot={bot_id}"
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
