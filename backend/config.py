from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    anthropic_api_key: str = ""  # without it the chat says where to enter it
    chat_model: str = "claude-haiku-5-5"  # answers every message first
    expert_model: str = "claude-sonnet-5-6"  # builds and debugs, only when chat hands off
    hard_model: str = "claude-opus-5-6"  # takes over what the expert can't solve, or when the user asks for it
    ha_token: str = ""  # only to derive the bridge's key
    bridge_url: str = "http://localhost:8080"
    app_allowed_hosts: str = ""  # extra names the app is opened under, comma-separated
    trusted_peer: str = ""  # only this address may connect, and it has checked who is asking
    session_db_path: str = "data/sessions.db"
    version_db_path: str = "data/versions.db"
    version_sync_seconds: float = 300  # how often to look for outside edits; 0 turns off everything that runs by itself
    simulator_python: str = ".venv-sim/bin/python"  # relative to the repository root
    speech_python: str = ".venv-speech/bin/python"
    speech_model: str = "speech/model"
    helper_uid: Optional[int] = None  # run the simulator and speech as this user; the backend must be root then

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
