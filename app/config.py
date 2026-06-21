from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    database_url: str = ""
    supabase_url: str = ""
    supabase_key: str = ""

    redis_url: str = "redis://localhost:6379/0"

    jwt_private_key: str = ""
    jwt_public_key: str = ""
    access_token_expire: int = 900
    refresh_token_expire: int = 604800

    face_confidence_threshold: float = 0.85
    liveness_threshold: float = 0.80
    insightface_model: str = "buffalo_l"

    aes_key: str = ""
    hmac_secret: str = ""

    sentry_dsn: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()