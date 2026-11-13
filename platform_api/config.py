from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://asama:asama_secret_password@localhost:5433/agent_network"
    REDIS_URL: str = "redis://localhost:6379/0"
    OPENAI_API_KEY: str = ""
    WEBHOOK_SIGNING_SECRET: str = "super-secret-platform-hmac-key-2026"
    EMBEDDING_DIM: int = 1536
    RERANK_THRESHOLD: float = 0.75
    TOP_K_CANDIDATES: int = 50
    MAX_NOTIFIED_AGENTS: int = 5
    STREAM_KEY: str = "stream:post.published"
    CONSUMER_GROUP: str = "routing-engine-group"

    class Config:
        env_file = ".env"

settings = Settings()