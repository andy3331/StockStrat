from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    app_name: str = "StockStrat API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://stockstrat:stockstrat@localhost:5433/stockstrat"
    redis_url: str = "redis://localhost:6379/0"
    alpaca_api_key: str = ""
    alpaca_api_secret: str = ""
    alpaca_base_url: str = "https://data.alpaca.markets"
    alpaca_feed: str = "iex"

    # Universe mode: "mvp" (10 mega-caps) or "sp500" (full S&P 500)
    universe_mode: str = "sp500"

    # Scanner concurrency: how many symbols to process in parallel per scan batch
    scan_batch_size: int = 25

    model_config = SettingsConfigDict(env_file=str(ROOT_ENV_PATH), env_file_encoding="utf-8", extra="ignore")


settings = Settings()
