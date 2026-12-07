"""Генератор текста"""
import textwrap

from langchain_core.exceptions import OutputParserException
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.language_models import BaseChatModel

from pydantic import BaseModel, Field, ValidationError, create_model

from rag_platform_researcher.application.rag import QueryGeneratorPort

from rag_platform_llm.prompts import SafePromptLoader

from rag_platform_observability.observability import get_logger

logger = get_logger(__name__)


def _build_queries_schema(max_queries: int) -> type[BaseModel]:
    """Создает JSON-схему структурированного вывода с динамическим лимитом запросов."""
    return create_model(
        "SearchQueriesSchema",
        queries=(
            list[str],
            Field(
                description=f"""Список из 1-{max_queries} кратких поисковых
                запросов без нумерации и вводных слов.""",
                max_length=max_queries,
            ),
        ),
    )

class LLMQueryGenerator(
    QueryGeneratorPort,
):
    """Класс генератор текста полученного из хранилища 
    и LLM на основе текста генерирует конечный результат"""

    PROMPT_NAME = "researcher-query-generation"
    ALLOWED_VARS = {"question"}

    def __init__(
            self,
            llm: BaseChatModel,
            prompt_loader: SafePromptLoader,
            max_queries: int = 4,
        ):
        schema = _build_queries_schema(max_queries)  # <-- Вызывается вот здесь!
        self.structured_llm = llm.with_structured_output(schema)
        self.prompt_loader = prompt_loader
        self._fallback_prompt = self._build_fallback_prompt()

    @staticmethod
    def _build_fallback_prompt() -> ChatPromptTemplate:
        """Резервный промпт на случай недоступности Langfuse при холодном старте."""
        system_text = textwrap.dedent("""
            Ты — модуль расширения поисковых запросов для RAG-системы.
            Создай от 2 до 4 различных поисковых запросов для извлечения фактов из базы знаний.

            Правила:
            1. Каждый запрос должен раскрывать отдельный аспект вопроса или использовать ключевые синонимы и термины.
            2. Пиши запросы на языке исходного вопроса. Если исходный вопрос не на английском, продублируй 1–2 ключевых запроса на английском языке для охвата англоязычной документации.
            3. Выводи только чистые поисковые фразы без нумерации и пояснений.
        """).strip()

        human_text = "Вопрос: {question}"

        return ChatPromptTemplate.from_messages([
            ("system", system_text),
            ("human", human_text),
        ])

    async def generate(
        self,
        question: str,
    ) -> list[str]:
        loaded_prompt = self.prompt_loader.get_chat_prompt(
            prompt_name=self.PROMPT_NAME,
            allowed_vars=self.ALLOWED_VARS,
            fallback_template=self._fallback_prompt,
        )

        chain = loaded_prompt.template | self.structured_llm

        try:
            result: _SearchQueriesSchema = await chain.ainvoke({
                "question": question,
            })
            raw_queries = result.queries if result and result.queries else []
        except (ValidationError, OutputParserException) as exc:
            # Деградируем в пустой список только при невалидном формате ответа LLM,
            # чтобы RAGService выполнил поиск по оригинальному вопросу.
            # Сетевые ошибки и таймауты пробрасываются наверх.
            logger.warning(
                "Не удалось распарсить структурированные подзапросы для '%s': %s",
                question,
                exc,
            )
            raw_queries = []

        # Очищаем, убираем дубликаты и жестко ограничиваем до 4 запросов
        cleaned_queries = list(
            dict.fromkeys(q.strip() for q in raw_queries if q and q.strip())
        )[:4]

        return cleaned_queries
