"""Rag сервис"""
import asyncio
import time
import textwrap
import math

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from langchain_core.prompts import ChatPromptTemplate

from chromadb.errors import ChromaError

from rag_platform_contracts.researcher import (
    RAGResult
)

from rag_platform_researcher.application.metrics import (
    SERVICE_NAME,
    RAG_REQUESTS_TOTAL,
    RAG_REQUEST_ERRORS_TOTAL,
    RAG_REQUEST_DURATION,
    RAG_QUERY_GENERATION_DURATION,
    RAG_GENERATED_QUERIES,
    RAG_RETRIEVAL_DURATION,
    RAG_RETRIEVED_DOCUMENTS,
    RAG_CONTEXT_DOCUMENTS,
    RAG_LLM_DURATION,
)
from rag_platform_researcher.config.settings import settings, rag_settings

from rag_platform_researcher.exceptions import ResearcherBaseError

from rag_platform_observability.observability import get_logger

# Импорт из вашего общего пакета
from rag_platform_llm.prompts import SafePromptLoader

logger = get_logger(__name__)


class VectorStorePort(ABC):
    """Порт для взаимодействия с векторным хранилищем документов."""

    @abstractmethod
    def get_available_sources(self) -> list[str]:
        """Возвращает список доступных идентификаторов источников (для select)."""

    @abstractmethod
    async def search(
        self,
        query: str,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """Выполняет семантический поиск релевантных документов по векторизованному запросу.

        Args:
            query: Текстовый поисковый запрос.
            limit: Максимальное количество возвращаемых документов. Defaults to 5.

        Returns:
            List[Dict[str, Any]]: Список словарей, содержащих метаданные и контент документов.
        """


class QueryGeneratorPort(ABC):
    """Порт для расширения и генерации поисковых запросов."""

    @abstractmethod
    async def generate(
        self,
        question: str,
    ) -> List[str]:
        """Генерирует альтернативные варианты поисковых запросов на основе исходного вопроса.

        Args:
            question: Исходный вопрос пользователя.

        Returns:
            List[str]: Список сгенерированных поисковых формулировок.
        """


def rank_documents_hybrid(
    reranked_docs: list[dict[str, Any]],
    documents_by_id: dict[str, dict[str, Any]],
    query_boost_weight: float = 0.08,
) -> list[dict[str, Any]]:
    """
    Объединяет семантический скор кросс-энкодера и частоту попадания в подзапросы.
    
    Args:
        reranked_docs: Список словарей от reranker (содержит 'id' и 'score' / 'relevance_score').
        documents_by_id: Словарь всех найденных документов с полем 'matched_queries'.
        query_boost_weight: Коэффициент влияния matched_queries (рекомендуется 0.05 - 0.1).
    """
    scored_documents: list[tuple[float, dict[str, Any]]] = []

    for rank_idx, r_doc in enumerate(reranked_docs):
        doc_id = r_doc["id"]
        if doc_id not in documents_by_id:
            continue

        doc = documents_by_id[doc_id]

        # Получаем скор реранкера. Если реранкер не вернул числовой score, 
        # используем обратный ранг (1 / (rank + 1)) как fallback
        base_score = float(
            r_doc.get("score") 
            or r_doc.get("relevance_score") 
            or (1.0 / (rank_idx + 1))
        )

        # Количество уникальных подзапросов, нашедших этот чанк (минимум 1)
        unique_queries_count = max(1, len(set(doc.get("matched_queries", []))))

        # Логарифмический бонус: для 1 запроса = 0, для 2 = ~0.69 * weight, для 3 = ~1.1 * weight
        query_bonus = query_boost_weight * math.log1p(unique_queries_count - 1)

        final_score = base_score + query_bonus
        scored_documents.append((final_score, doc))

    # Сортируем по итоговому гибридному скору от большего к меньшему
    scored_documents.sort(key=lambda item: item[0], reverse=True)

    return [doc for _, doc in scored_documents]


class RerankerPort(ABC):
    """Порт для переранжирования и объединения найденных документов."""

    @abstractmethod
    async def rerank(
        self,
        query: str,
        search_results: list[list[dict[str, Any]]],
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Переранжирует кандидатов из всех подзапросов и возвращает топ-K лучших.

        Args:
            query: Исходный вопрос пользователя.
            search_results: Список списков документов (по одному списку на каждый подзапрос).
            top_k: Сколько лучших документов оставить в финале.
        """


class RAGService:
    """Ядро бизнес-логики RAG (Retrieval-Augmented Generation).

    Обеспечивает координацию процессов генерации запросов, поиска в векторной базе,
    дедупликации результатов, а также осуществляет сбор Prometheus-метрик.
    """

    PROMPT_NAME = "researcher-rag-synthesis"

    ALLOWED_VARS = {
        "context",   # Готовая отформатированная строка с документами
        "task",      # Вопрос пользователя / подзадача от Директора
    }

    def __init__(
        self,
        vector_store: VectorStorePort,
        query_generator: QueryGeneratorPort,
        reranker: RerankerPort,
        llm,
        prompt_loader: SafePromptLoader
    ) -> None:
        """Инициализирует RAG-сервис необходимыми компонентами и интерфейсами.

        Args:
            vector_store: Реализация порта для работы с векторным хранилищем.
            query_generator: Реализация порта для расширения поисковых запросов.
            llm: Объект языковой модели для генерации ответов или анализа.
        """
        self.vector_store = vector_store
        self.query_generator = query_generator
        self.reranker = reranker
        self.llm = llm
        self.prompt_loader = prompt_loader
        self._fallback_prompt = self._build_fallback_prompt()


    @staticmethod
    def _build_fallback_prompt() -> ChatPromptTemplate:
        """Резервный промпт на случай недоступности Langfuse при холодном старте."""
        system_text = textwrap.dedent("""
            Ты — исследователь, работающий с базой документов.
            Ответь на вопрос пользователя, используя только информацию из переданного контекста.

            ВАЖНО:
            - Вопрос пользователя написан на русском языке.
            - Ответ ОБЯЗАТЕЛЬНО должен быть на русском языке.
            - Английский текст из контекста переводи на русский.
            - Не копируй язык контекста как язык ответа.

            Правила:
            1. Используй только информацию из контекста.
            2. Если контекст содержит информацию, позволяющую однозначно ответить на вопрос, дай ответ прямо.
            3. Если точное определение отсутствует как отдельная фраза, но оно однозначно следует из нескольких фрагментов, синтезируй их в одно определение.
            4. Если в контексте есть примеры или способы реализации, сначала дай определение, затем примеры.
            5. Не добавляй внешние знания.
            6. Не выдумывай факты.
            7. Если информации действительно недостаточно, скажи об этом прямо.
            8. Не упоминай RAG, retrieval, generated queries, vector store или внутреннюю работу системы.
        """).strip()

        human_text = textwrap.dedent("""
            Вопрос для фокусировки: {task}

            Контекст:
            {context}

            Вопрос пользователя:
            {task}

            Ответ:
        """).strip()


        return ChatPromptTemplate.from_messages([
            ("system", system_text),
            ("human", human_text),
        ])

    async def get_available_sources(self) -> list[str]:
        """Запрашивает список доступных источников у порта хранилища."""
        return await self.vector_store.get_available_sources()


    async def execute(
        self,
        task: str,
        source_ids: list[str] | None = None,
        top_k: int | None = None,
    ) -> RAGResult:
        """Инициализирует RAG-сервис необходимыми компонентами и интерфейсами.

        Args:
            vector_store: Реализация порта для работы с векторным хранилищем.
            query_generator: Реализация порта для расширения поисковых запросов.
            llm: Объект языковой модели для генерации ответов или анализа.
        """
        context_top_k = top_k if top_k is not None else rag_settings.rag_context_top_k
        # Гарантируем, что реранкер отбирает не меньше кандидатов, чем нужно в финал
        rerank_top_k = max(rag_settings.rag_rerank_top_k, context_top_k + 2)

        request_start = time.perf_counter()

        RAG_REQUESTS_TOTAL.labels(
            service=SERVICE_NAME
        ).inc()

        # --------------------------------------------------
        # 1. Generate multiple search queries
        # --------------------------------------------------
        try:
            query_generation_start = time.perf_counter()

            generated = await self.query_generator.generate(task)

            query_generation_duration = (
                time.perf_counter() - query_generation_start
            )

            RAG_QUERY_GENERATION_DURATION.labels(
                service=SERVICE_NAME
            ).observe(query_generation_duration)

            # Оригинальный вопрос всегда идет первым (0-м), за ним уникальные подзапросы
            queries = list(dict.fromkeys([task, *(generated or [])]))

            if not queries:
                queries = [task]

            RAG_GENERATED_QUERIES.labels(
                service=SERVICE_NAME
            ).observe(len(queries))


            if settings.debug_rag:
                logger.debug(
                    "\n %s\n ORIGINAL QUESTION \n %s\n %s", 
                    "=" * 80,
                    "=" * 80,
                    task
                )

                logger.debug(
                    "\n %s\n GENERATED QUERIES \n %s\n %s",
                    "=" * 80,
                    "=" * 80,
                    task
                )

                for index, query in enumerate(queries, start=1):
                    logger.debug("\n %s. %s", index, query)

            # --------------------------------------------------
            # 2. Search for every query
            # --------------------------------------------------

            # ============================================================
            # 2. RETRIEVAL
            # ============================================================

            retrieval_start = time.perf_counter()

            search_tasks = [
                self.vector_store.search(
                    query=query,
                    limit=5,
                    source_ids=source_ids,
                )
                for query in queries
            ]

            all_search_results: list[list[dict[str, Any]]] = await asyncio.gather(*search_tasks)
            # content -> document info
            documents_by_id: dict[str, dict] = {}

            for query_index, (query, retrieved_documents) in enumerate(
                zip(queries, all_search_results)
            ):
                RAG_RETRIEVED_DOCUMENTS.labels(
                    service=SERVICE_NAME
                ).observe(len(retrieved_documents))

                if settings.debug_rag:
                    logger.debug(
                        "\n %s\n RETRIEVAL FOR QUERY %s: %s\n%s\n Retrieved documents: %s",
                        "=" * 80,
                        query_index,
                        query,
                        "=" * 80,
                        len(retrieved_documents),
                    )

                for document in retrieved_documents:
                    document_id = document["id"]

                    if document_id not in documents_by_id:
                        documents_by_id[document_id] = {
                            **document,
                            "matched_queries": [query_index],
                        }
                    else:
                        documents_by_id[document_id]["matched_queries"].append(
                            query_index
                        )


            retrieval_duration = (
                time.perf_counter() - retrieval_start
            )

            RAG_RETRIEVAL_DURATION.labels(
                service=SERVICE_NAME
            ).observe(retrieval_duration)


            # ============================================================
            # 3. RANK DOCUMENTS
            # ============================================================

            documents = list(documents_by_id.values())

            if not documents:
                return RAGResult(
                    question=task,
                    generated_queries=queries,
                    documents=[],
                    context="",
                    answer="В документах по вашему запросу ничего не найдено.",
                )

            # Переранжируем все найденные кандидаты и оставляем финальные топ-5
            reranked_docs = await self.reranker.rerank(
                query=task,
                search_results=all_search_results,
                top_k=rerank_top_k,
            )

            # Применяем гибридное ранжирование и оставляем финальные топ-5 для контекста LLM
            documents = rank_documents_hybrid(
                reranked_docs=reranked_docs,
                documents_by_id=documents_by_id,
                query_boost_weight=rag_settings.rag_query_boost_weight,
            )[:context_top_k]

            # --------------------------------------------------
            # 4. Debug final documents
            # --------------------------------------------------

            if settings.debug_rag:
                delimeter = "=" * 80
                logger.debug("\n %s\n FINAL UNIQUE DOCUMENTS\n %s", delimeter, delimeter)

            RAG_CONTEXT_DOCUMENTS.labels(
                service=SERVICE_NAME
            ).observe(len(documents))


            # ============================================================
            # 4. BUILD CONTEXT
            # ============================================================

            for index, document in enumerate(documents, start=1):
                matched_queries = sorted(
                    set(document["matched_queries"])
                )

                if settings.debug_rag:
                    logger.debug(
                        "\n%s\nDOCUMENT %s | \nMATCHED QUERIES: %s\n%s\n%s",
                        "-" * 80,
                        index,
                        matched_queries,
                        "-" * 80,
                        document["content"][:1500],
                    )

            # --------------------------------------------------
            # 5. Build context
            # --------------------------------------------------

            context_parts = []

            for index, document in enumerate(documents, start=1):

                context_parts.append(
                    f"[DOCUMENT {index}]\n{document['content'].strip()}"
                )

            context = "\n\n".join(context_parts)

            # --------------------------------------------------
            # 6. RAG prompt
            # --------------------------------------------------

            # ============================================================
            # 5. FINAL LLM
            # ============================================================

            if settings.debug_rag:
                logger.debug(
                    "\n %s\nFINAL CONTEXT\n%s\n%s",
                    "=" * 80,
                    "=" * 80,
                    context
                )

            # --------------------------------------------------
            # 7. Generate answer
            # --------------------------------------------------

            llm_start = time.perf_counter()

            loaded_prompt = self.prompt_loader.get_chat_prompt(
                prompt_name=self.PROMPT_NAME,
                allowed_vars=self.ALLOWED_VARS,
                fallback_template=self._fallback_prompt,
            )

            # Собираем цепочку на лету так же, как в Director (~0.05 мс)
            chain = loaded_prompt.template | self.llm
            response = await chain.ainvoke({
                "context": context,
                "task": task,
            })

            llm_duration = time.perf_counter() - llm_start

            RAG_LLM_DURATION.labels(
                service=SERVICE_NAME
            ).observe(llm_duration)

            # ============================================================
            # 6. RETURN
            # ============================================================

            return RAGResult(
                question=task,
                generated_queries=queries,
                documents=documents,
                context=context,
                answer=response.content,
            )


        except (ChromaError, ConnectionError, IOError) as e:
            # Перехватываем технические проблемы инфраструктуры
            RAG_REQUEST_ERRORS_TOTAL.labels(
                service=SERVICE_NAME
            ).inc()

            raise ResearcherBaseError(f"Ошибка при работе с векторным хранилищем: {e}") from e

        finally:

            request_duration = (
                time.perf_counter() - request_start
            )

            RAG_REQUEST_DURATION.labels(
                service=SERVICE_NAME
            ).observe(request_duration)
