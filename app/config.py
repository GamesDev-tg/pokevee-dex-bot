from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str
    bot_username: str = "VeeStatBot"
    owner_telegram_id: int
    pokevee_bot_username: str = "Pokeveebot"

    sqlite_path: str = "/app/data/pokevee_dex.db"
    database_url: str | None = None
    seed_json_path: str = "/app/data/pokemon_ev_data.json"
    timezone: str = "Asia/Kolkata"
    pin_timeout_minutes: int = 20

    backup_hour: int = 0
    backup_minute: int = 5

    # Optional webhook mode (for Render / cloud hosting)
    webhook_url: str | None = None
    webhook_secret: str = "pokevee-dex-webhook-secret"
    port: int = 8080

    # Optional Gemini Vision API for /answer
    gemini_api_key: str | None = None

    # Optional read-only Telethon listener (use a dedicated alt account)
    tg_api_id: int | None = None
    tg_api_hash: str | None = None
    tg_session: str | None = None

    # Optional Amazon Bedrock fallback for /answer vision
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "us-east-1"
    bedrock_model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


settings = Settings()
