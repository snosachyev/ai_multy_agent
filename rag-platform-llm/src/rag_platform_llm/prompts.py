"""Модуль безопасной загрузки, кэширования и валидации промптов из Langfuse."""
import re
from dataclasses import dataclass
from typing import Any, Optional, Set

import httpx

from langchain_core.prompts import ChatPromptTemplate

from langfuse import Langfuse
from langfuse.api.core.api_error import ApiError
from langfuse.model import ChatPromptClient

from rag_platform_observability.observability import get_logger

logger = get_logger(__name__)


# Явный кортеж ожидаемых исключений при сетевом запросе или валидации шаблона
PROMPT_LOAD_EXCEPTIONS = (
    ValueError,
    ApiError,
    httpx.HTTPError,
    ConnectionError,
    TimeoutError,
)


def _compact_prompt_messages(messages: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Сжимает множественные пустые строки и лишние пробелы для экономии токенов."""
    compacted = []
    for role, content in messages:
        lines = [line.strip() for line in content.splitlines()]
        text = "\n".join(lines)
        text = re.sub(r"\n{2,}", "\n", text).strip()
        compacted.append((role, text))
    return compacted


@dataclass(frozen=True)
class LoadedPrompt:
    """Контейнер с валидированным шаблоном, конфигом и метаданными для трейсинга."""
    template: ChatPromptTemplate
    config: dict[str, Any]
    version: int
    raw_prompt: Optional[ChatPromptClient] = None


class SafePromptLoader:
    """Универсальный загрузчик промптов из Langfuse с кэшированием и защитой контракта."""

    def __init__(
        self,
        client: Optional[Langfuse] = None,
        cache_ttl_seconds: int = 300,
    ) -> None:
        self.client = client or Langfuse()
        self.cache_ttl_seconds = cache_ttl_seconds
        self._last_valid_cache: dict[str, LoadedPrompt] = {}

    def get_chat_prompt(
        self,
        prompt_name: str,
        allowed_vars: Set[str],
        fallback_template: ChatPromptTemplate,
        fallback_config: Optional[dict[str, Any]] = None,
        label: str = "production",
        compact: bool = True,
    ) -> LoadedPrompt:
        """Загружает Chat-промпт, сжимает пробелы, проверяет 
        переменные и возвращает LoadedPrompt."""
        cache_key = f"{prompt_name}:{label}:{compact}"

        try:
            lf_prompt = self.client.get_prompt(
                name=prompt_name,
                label=label,
                type="chat",
                cache_ttl_seconds=self.cache_ttl_seconds,
            )

            # Конвертируем {{var}} -> {var}
            langchain_messages = lf_prompt.get_langchain_prompt()
            if compact:
                langchain_messages = _compact_prompt_messages(langchain_messages)

            candidate_template = ChatPromptTemplate.from_messages(langchain_messages)

            # Валидация контракта переменных
            actual_vars = set(candidate_template.input_variables)
            unknown_vars = actual_vars - allowed_vars
            if unknown_vars:
                raise ValueError(
                    f"Промпт '{prompt_name}' (v{lf_prompt.version}) содержит "
                    f"неподдерживаемые переменные: {unknown_vars}"
                )

            loaded = LoadedPrompt(
                template=candidate_template,
                config=lf_prompt.config or {},
                version=lf_prompt.version,
                raw_prompt=lf_prompt,
            )
            self._last_valid_cache[cache_key] = loaded
            return loaded

        except PROMPT_LOAD_EXCEPTIONS as exc:
            logger.warning(
                "Сбой загрузки/валидации промпта '%s' (label=%s): %s. "
                "Используем резервную копию.",
                prompt_name,
                label,
                exc,
            )
            if cache_key in self._last_valid_cache:
                return self._last_valid_cache[cache_key]

            return LoadedPrompt(
                template=fallback_template,
                config=fallback_config or {},
                version=0,
                raw_prompt=None,
            )
