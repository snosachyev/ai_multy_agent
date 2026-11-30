"""Director RAG service"""
import textwrap

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from rag_platform_contracts.director import DirectorDecision, DirectorRequest

# Импорт из вашего общего пакета
from rag_platform_llm.prompts import SafePromptLoader


class DirectorService:
    """Director RAG service"""

    PROMPT_NAME = "orchestrator-director-routing"

    # Контракт переменных, которые код гарантированно передает в промпт
    ALLOWED_VARS = {
        "user_input",
        "iteration",
        "max_iterations",
        "current_agent",
        "current_task",
        "research_result",
        "analysis_result",
        "agent_results",
        "completed_tasks",
        "last_action",
        "last_agent_success",
        "last_error",
        "errors",
    }

    def __init__(self, llm: BaseChatModel, prompt_loader: SafePromptLoader) -> None:
        """Инициализирует сервис аналитики с заданной языковой моделью.

        Args:
            llm: Экземпляр чат-модели LangChain, поддерживающий структурированный вывод.
        """
        self.structured_llm = llm.with_structured_output(
            DirectorDecision
        )
        self.prompt_loader = prompt_loader

        self._fallback_prompt = self._build_fallback_prompt()

    @staticmethod
    def _build_fallback_prompt() -> ChatPromptTemplate:
        """Резервный промпт на случай недоступности Langfuse при холодном старте."""
        system_text = textwrap.dedent("""
            Ты — Главный Директор мультиагентной системы.
            Управляешь специалистами: RESEARCHER (поиск в базе) и ANALYST (расчеты и код).
            Определи следующий шаг: researcher, analyst или finish.
        """).strip()

        human_text = textwrap.dedent("""
            Задача: {user_input}
            Итерация: {iteration} из {max_iterations}
            История: {agent_results}
            Ошибки: {errors}
        """).strip()

        return ChatPromptTemplate.from_messages([
            ("system", system_text),
            ("human", human_text),
        ])

    async def decide( self, request: DirectorRequest) -> DirectorDecision:
        """Запускает цепочку решения на основе входящего запроса.
            Args:
                request: Объект контракта DirectorRequest с входными данными и контекстом.
        
            Returns:
                DirectorDecision: Валидированный структурированный ответ от LLM.
        """

        # Получаем актуальный (закэшированный в RAM) шаблон за 0 мс
        prompt = self.prompt_loader.get_chat_prompt(
            prompt_name=self.PROMPT_NAME,
            allowed_vars=self.ALLOWED_VARS,
            fallback_template=self._fallback_prompt,
        )

        # Собираем цепочку на лету (это легкая операция в LangChain, ~0.05 мс)
        chain = prompt.template | self.structured_llm

        # Теперь мы легко собираем state из context и user_input
        context = request.context
        chain_result: DirectorDecision = await chain.ainvoke({
            "user_input": request.user_input,
            "iteration": context.get("iteration", 0),
            "max_iterations": context.get("max_iterations", 6),
            "current_agent": context.get("current_agent") or "Нет",
            "current_task": context.get("current_task") or "Нет", # Заменили на актуальное поле
            "research_result": context.get("research_result") or "Нет данных",
            "analysis_result": context.get("analysis_result") or "Нет данных",
            "agent_results": context.get("agent_results") or [],
            # Новые поля из роута автоматически доступны здесь через context.get():
            "errors": context.get("errors", []),
            "completed_tasks": context.get("completed_tasks"),
            "last_action": context.get("last_action"),
            "last_agent_success": context.get("last_agent_success"),
            "last_error": context.get("last_error"),
        })

        return chain_result
