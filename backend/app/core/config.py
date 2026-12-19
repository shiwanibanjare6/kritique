from pydantic_settings import BaseSettings
from pydantic_settings import SettingsConfigDict


class Settings(BaseSettings):

    APP_NAME: str

    APP_VERSION: str

    DEBUG: bool

    HOST: str

    PORT: int

    GITHUB_SECRET: str

    GITHUB_TOKEN: str

    DATABASE_URL: str

    GROQ_API_KEY: str

    # LLM used by every review agent. Groq exposes an OpenAI-compatible API,
    # so any model Groq hosts can be swapped in here without code changes.
    LLM_BASE_URL: str = "https://api.groq.com/openai/v1"

    LLM_MODEL: str = "openai/gpt-oss-120b"

    LLM_TEMPERATURE: float = 0.2

    REDIS_URL: str = ""

    model_config = SettingsConfigDict(

        env_file=".env",

        extra="ignore"

    )


settings = Settings()