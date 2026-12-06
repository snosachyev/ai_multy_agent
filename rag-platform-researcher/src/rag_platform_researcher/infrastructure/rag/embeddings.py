"""Фабрика для инициализации модели эмбеддингов."""
from langchain_core.embeddings import Embeddings
from langchain_huggingface import HuggingFaceEmbeddings
from rag_platform_contracts.vector_store import EMBEDDING_MODEL_NAME


from langchain_core.embeddings import Embeddings
from langchain_huggingface import HuggingFaceEmbeddings


class E5Embeddings(Embeddings):
    """Обертка для семейства моделей E5, добавляющая обязательные префиксы query: и passage:."""

    def __init__(self, base_embeddings: Embeddings) -> None:
        self.base_embeddings = base_embeddings

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        prefixed_texts = [
            text if text.startswith("passage: ") else f"passage: {text}"
            for text in texts
        ]
        return self.base_embeddings.embed_documents(prefixed_texts)

    def embed_query(self, text: str) -> list[float]:
        prefixed_text = text if text.startswith("query: ") else f"query: {text}"
        return self.base_embeddings.embed_query(prefixed_text)


def get_embeddings(device: str = "cpu") -> Embeddings:
    """Создает и возвращает настроенный экземпляр Embeddings с поддержкой префиксов E5."""
    base = HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL_NAME,
        model_kwargs={"device": device},
        encode_kwargs={"normalize_embeddings": True},
    )
    if "e5" in EMBEDDING_MODEL_NAME.lower():
        return E5Embeddings(base)
    return base
