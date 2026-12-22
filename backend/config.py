from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    anthropic_api_key: str
    bridge_url: str = "http://localhost:8080"
    session_db_path: str = "data/sessions.db"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
