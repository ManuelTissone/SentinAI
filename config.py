from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    api_timeout: float = 5.0
    monitor_interval: int = 60
    log_level: str = "INFO"
    groq_api_key: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore") # Agregamos ignore para evitar este error a futuro

settings = Settings()