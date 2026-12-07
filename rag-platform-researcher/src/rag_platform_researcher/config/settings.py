"""Researcher serivce config"""
import os
from pathlib import Path
from typing import Literal
from pydantic import computed_field, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from rag_platform_contracts.vector_store import QDRANT_COLLECTION_NAME


# settings.py лежит в config/, значит .parent.parent — это корень пакета
BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent


class Settings(BaseSettings):
    """Researcher service config"""
    environment: str = "production"
    service_name: str = "researcher"
    port: int

    # Если значений нет в окружении, Pydantic потребует их указать
    provider: str  # "ollama" или "openai"
    llm_model: str  # "qwen2.5:7b" или "gpt-4o-mini"

    # Ключи и урлы делаем опциональными, так как они зависят от провайдера
    openai_api_key: str | None = None
    ollama_base_url: str | None = None
    temperature: float = 0.0

    # вывод логов
    debug_rag: bool = False

    # --- Настройки векторного хранилища ---
    vector_store_type: Literal["qdrant", "chroma"] = "qdrant"
    reranker_type: Literal["rrf", "cross_encoder"] = "rrf"
    qdrant_url: str = "http://qdrant:6333"
    qdrant_collection: str = QDRANT_COLLECTION_NAME

    # Используются только при vector_store_type="chroma" (для тестов и eval)
    splits_file_name: str = "chunked.pkl"
    # В Docker сюда прилетит "/data" из docker-compose.yaml. 
    # Локально на ПК значение по умолчанию будет "data" (относительный путь).
    data_dir: str = "/data"

    http_timeout_connect: float = 10.0
    http_timeout_read: float = 300.0
    http_timeout_write: float = 30.0
    http_timeout_pool: float = 10.0

    @computed_field
    def splits_path(self) -> Path:
        """Возвращает чистый абсолютный путь к файлу сплитов."""
        full_path = os.path.join(self.data_dir, self.splits_file_name)
        return Path(full_path)

    model_config = SettingsConfigDict(
        extra="ignore",
        env_file_encoding="utf-8"
    )

settings = Settings()


class RAGSettings(BaseSettings):
    """Конфигурация гиперпараметров поиска и ранжирования RAG-пайплайна.

    Позволяет управлять глубиной векторного поиска, шириной окна реранкера,
    размером финального контекста для LLM и весом гибридного бустинга
    через переменные окружения без изменения кода.
    """

    rag_search_limit: int = Field(
        default=5,
        ge=1,
        description="Количество документов-кандидатов, извлекаемых " \
        "из векторной БД для каждого подзапроса.",
    )
    rag_rerank_top_k: int = Field(
        default=7,
        ge=1,
        description="Количество уникальных кандидатов, отбираемых " \
        "кросс-энкодером для гибридного ранжирования.",
    )
    rag_context_top_k: int = Field(
        default=3,
        ge=1,
        description="Количество финальных документов, передаваемых" \
        "в контекст LLM для генерации ответа.",
    )
    rag_query_boost_weight: float = Field(
        default=0.08,
        ge=0.0,
        description="Коэффициент логарифмического бонуса за совпадение" \
        "документа с несколькими подзапросами.",
    )

    rag_max_generated_queries: int = Field(
        default=4,
        ge=1,
        le=10,
        description="Максимальное количество альтернативных поисковых подзапросов, " \
        "генерируемых LLM.",
    )



rag_settings = RAGSettings()
