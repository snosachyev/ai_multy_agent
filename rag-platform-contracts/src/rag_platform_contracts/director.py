"""Контракты данных для сервиса маршрутизации (DirectorService)."""

from pydantic import BaseModel, Field

from rag_platform_contracts.agents import NextAction


class DirectorRequest(BaseModel):
    """Входной запрос к сервису маршрутизации мультиагентной системы.

    Attributes:
        user_input: Исходный запрос или задача пользователя.
        context: Текущее состояние (state) графа выполнения, содержащее историю
            шагов, результаты работы агентов, счётчик итераций и список ошибок.
    """

    user_input: str = Field(
        description="Исходный запрос пользователя"
    )

    context: dict = Field(
        default_factory=dict,
        description="Контекст и промежуточные результаты выполнения workflow",
    )


class DirectorDecision(BaseModel):
    """Структурированное решение Директора о следующем шаге workflow.

    Порядок полей оптимизирован под авторегрессионную природу LLM:
    сначала модель генерирует обоснование (``reason``), а затем, опираясь
    на него в контекстном окне, выбирает целевой узел (``next_action``).

    Attributes:
        reason: Краткий анализ текущей ситуации и обоснование выбранного маршрута.
        next_action: Идентификатор следующего узла графа (агента или завершения).
        task: Конкретная формулировка подзадачи для выбранного агента либо
            причина остановки при ``next_action='finish'``.
    """

    reason: str = Field(
        description="Краткое объяснение выбора на основе текущего контекста и истории"
    )

    next_action: NextAction = Field(
        description="Следующий шаг системы"
    )

    task: str = Field(
        description=(
            "Конкретная задача для выбранного агента. "
            "Если next_action='finish', можно указать "
            "причину завершения."
        )
    )
