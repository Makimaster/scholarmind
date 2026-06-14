from pathlib import Path
from contextvars import ContextVar
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

# User-level RAG toggle overrides injected by middleware from Redis.
# When None, fall back to the env-file default in Settings.
_user_rag_overrides: ContextVar[dict[str, bool] | None] = ContextVar("rag_overrides", default=None)


def get_rag_override(key: str) -> bool | None:
    """Return the user-level override for a RAG boolean key, or None if not set."""
    overrides = _user_rag_overrides.get()
    if overrides is None:
        return None
    return overrides.get(key)


def set_rag_overrides(overrides: dict[str, bool] | None) -> None:
    _user_rag_overrides.set(overrides)


RAG_BOOL_KEYS = frozenset({
    "ENABLE_INTENT_ROUTER",
    "ENABLE_QUERY_REWRITE",
    "ENABLE_MULTI_QUERY",
    "ENABLE_HYDE",
    "ENABLE_QUERY_TRANSLATION",
    "ENABLE_RERANK",
    "ENABLE_CORRECTIVE_RAG",
    "ENABLE_SELF_RAG_REFLECT",
})

class Settings(BaseSettings):
    APP_ENV: str = "dev"
    APP_PORT: int = 8000
    SECRET_KEY: str = "change-me-in-prod-please"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080
    RATE_LIMIT_PER_MIN: int = 60

    # LLM
    LLM_PROVIDER: str = "qwen"
    LLM_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    LLM_API_KEY: str = "sk-xxxxxxxx"
    LLM_MODEL: str = "qwen3.7-max"
    LLM_REASON_MODEL: str = "qwen3.7-thinking"
    LLM_TEMPERATURE: float = 0.3
    LLM_MAX_TOKENS: int = 4096

    # Embedding
    EMBEDDING_PROVIDER: str = "local"
    EMBEDDING_MODEL: str = "qwen3-embedding"
    EMBEDDING_BASE_URL: Optional[str] = "http://embedding:80/v1"
    EMBEDDING_API_KEY: Optional[str] = ""
    EMBEDDING_DIM: int = 1024
    EMBEDDING_BATCH: int = 10
    # local_path mode parameters
    EMBEDDING_MODEL_PATH: Optional[str] = "/models/bge-m3"
    EMBEDDING_DEVICE: str = "cpu"

    # Rerank
    RERANK_PROVIDER: str = "local"
    RERANK_MODEL: str = "qwen3-reranker"
    RERANK_BASE_URL: Optional[str] = "http://reranker:80/rerank"
    RERANK_API_KEY: Optional[str] = ""
    RERANK_TOP_N: int = 5
    # local_path mode parameters
    RERANK_MODEL_PATH: Optional[str] = "/models/bge-reranker-v2-m3"
    RERANK_DEVICE: str = "cpu"

    # VLM
    VLM_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    VLM_API_KEY: str = "sk-xxxxxxxx"
    VLM_MODEL: str = "qwen3-vl"

    # Milvus
    MILVUS_URI: str = "http://milvus:19530"
    MILVUS_TOKEN: str = ""
    MILVUS_COLLECTION: str = "scholarmind_chunks"
    MILVUS_INDEX_TYPE: str = "HNSW"
    MILVUS_METRIC: str = "COSINE"

    # MySQL
    MYSQL_HOST: str = "mysql"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = "change-me"
    MYSQL_DB: str = "scholarmind"

    # PostgreSQL
    PG_HOST: str = "postgres"
    PG_PORT: int = 5432
    PG_USER: str = "postgres"
    PG_PASSWORD: str = "change-me"
    PG_DB: str = "scholarmind_memory"

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # MinIO
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_PUBLIC_ENDPOINT: Optional[str] = None  # 浏览器可达地址，如 localhost:9000；为空则同 MINIO_ENDPOINT
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_PDF: str = "papers"
    MINIO_BUCKET_FIG: str = "figures"
    MINIO_SECURE: bool = False

    # Document parser
    DOCUMENT_PARSER_PROVIDER: str = "auto"
    DOCUMENT_PARSER_FALLBACK_PROVIDER: str = "docling"
    DOCLING_ARTIFACTS_PATH: str = "/root/.cache/docling"
    DOCLING_ENABLE_OCR: bool = False
    DOCLING_ENABLE_TABLE_STRUCTURE: bool = True

    # MinerU cloud API (精准解析 API, vlm 模型)
    MINERU_API_TOKEN: str = ""
    MINERU_MODEL_VERSION: str = "vlm"          # pipeline / vlm / MinerU-HTML
    MINERU_API_BASE_URL: str = "https://mineru.net/api/v4"
    MINERU_TIMEOUT: int = 300                   # 轮询超时（秒）
    MINERU_POLL_INTERVAL: int = 3               # 轮询间隔（秒）
    MINERU_MAX_FILE_SIZE_MB: int = 200          # 单文件大小上限
    MINERU_MAX_PAGES: int = 200                 # 单文件页数上限

    # Reference parser provider: grobid (default structured metadata/references) | llm (fallback, no extra container)
    REFERENCE_PARSER_PROVIDER: str = "grobid"
    GROBID_BASE_URL: str = "http://grobid:8070"

    # Retrieval
    RETRIEVAL_TOP_K: int = 20
    HYBRID_DENSE_WEIGHT: float = 0.6
    INGEST_MAX_CONCURRENCY: int = 2

    # RAG Optimization switches (from Option A)
    ENABLE_INTENT_ROUTER: bool = True
    ENABLE_QUERY_REWRITE: bool = True
    ENABLE_MULTI_QUERY: bool = False
    ENABLE_HYDE: bool = True
    ENABLE_QUERY_TRANSLATION: bool = True
    ENABLE_RERANK: bool = True
    ENABLE_CORRECTIVE_RAG: bool = False
    ENABLE_TWO_STAGE_ROUTING: bool = True     # coarse paper filter before chunk search when scope is unbound
    TWO_STAGE_TOP_PAPERS: int = 20            # max papers to keep after coarse filter
    ENABLE_SELF_RAG_REFLECT: bool = False

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()

# Dynamic RAG flag resolution: check user-level Redis override first, fall back to env/default.
def rag_flag(name: str) -> bool:
    """Return user-overridden value for a RAG boolean key, or the env-file default."""
    override = get_rag_override(name)
    if override is not None:
        return override
    return getattr(settings, name, False)
