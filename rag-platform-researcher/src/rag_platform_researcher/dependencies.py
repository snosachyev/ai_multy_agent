"""Файл dependencies.py для микросервиса Researcher"""
from functools import lru_cache
from fastapi import Depends
from langchain_core.language_models import BaseChatModel

# 1. Ваши общие фабрики
from rag_platform_llm import LLMConfig, create_llm
from rag_platform_llm.prompts import SafePromptLoader
from rag_platform_researcher.config.settings import settings, rag_settings

# 2. Бизнес-логика (Порты)
from rag_platform_researcher.application.rag import (
    RAGService,
    RerankerPort,
    VectorStorePort,
    QueryGeneratorPort,
)
from rag_platform_researcher.application.researcher import ResearcherService

# 3. Реальные классы (Адаптеры), которые вы скинули
from rag_platform_researcher.infrastructure.rag.chroma import ChromaVectorStore
from rag_platform_researcher.infrastructure.rag.qdrant import QdrantVectorStoreAdapter
from rag_platform_researcher.infrastructure.rag.query_generator import LLMQueryGenerator
from rag_platform_researcher.infrastructure.rag.rerankers import CrossEncoderReranker, RRFReranker


@lru_cache(maxsize=1)
def get_vector_store() -> VectorStorePort:
    """Создает и кэширует синглтон векторного хранилища согласно настройкам."""
    if settings.vector_store_type == "qdrant":
        return QdrantVectorStoreAdapter(
            url=settings.qdrant_url,
            collection_name=settings.qdrant_collection,
        )
    return ChromaVectorStore(
        host=settings.chroma_host,
        port=settings.chroma_port,
        collection_name=settings.qdrant_collection,
    )


@lru_cache(maxsize=1)
def get_prompt_loader() -> SafePromptLoader:
    """Создает синглтон загрузчика промптов, чтобы кэш Langfuse жил в RAM между запросами."""
    return SafePromptLoader()


@lru_cache(maxsize=1)
def get_reranker() -> RerankerPort:
    """Создает и кэширует выбранный реранкер."""
    if settings.reranker_type == "cross_encoder":
        return CrossEncoderReranker(model_name="BAAI/bge-reranker-v2-m3", device="cpu")
    return RRFReranker(k=60)


def get_llm() -> BaseChatModel:
    """Зависимость для создания инстанса LLM."""
    return create_llm(
        LLMConfig(
            provider=settings.provider,
            model=settings.llm_model,
            temperature=0,
            base_url=settings.ollama_base_url,
            api_key=settings.openai_api_key,
        )
    )


def get_query_generator(
        llm: BaseChatModel = Depends(get_llm),
        prompt_loader: SafePromptLoader = Depends(get_prompt_loader)
    ) -> QueryGeneratorPort:
    """Зависимость для генератора альтернативных поисковых запросов."""
    # Используем ваш класс LLMQueryGenerator
    return LLMQueryGenerator(
        llm=llm,
        prompt_loader=prompt_loader,
        max_queries=rag_settings.rag_max_generated_queries,
    )


def get_rag_service(
    vector_store: VectorStorePort = Depends(get_vector_store),
    query_generator: QueryGeneratorPort = Depends(get_query_generator),
    reranker: RerankerPort = Depends(get_reranker),
    llm: BaseChatModel = Depends(get_llm),
    prompt_loader: SafePromptLoader = Depends(get_prompt_loader),
) -> RAGService:
    """Зависимость для сборки ядра RAG-логики."""
    return RAGService(
        vector_store=vector_store,
        query_generator=query_generator,
        reranker=reranker,
        llm=llm,
        prompt_loader=prompt_loader,
    )


def get_researcher_service(
    rag_service: RAGService = Depends(get_rag_service),
) -> ResearcherService:
    """Создает фасад ResearcherService для использования в роутерах."""
    return ResearcherService(rag_service=rag_service)
