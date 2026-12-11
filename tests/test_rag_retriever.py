from src.memory.embedding_engine import EmbeddingEngine
from src.memory.rag_retriever import RAGRetriever


def test_offline_retrieval_ranks_local_records():
    engine = EmbeddingEngine(dimension=16)
    retriever = RAGRetriever(engine, records=[
        {"id": "python", "content": "Python programming language"},
        {"id": "music", "content": "Classical music composition"},
    ])

    results = retriever.retrieve("Python programming")

    assert results[0]["id"] == "python"
    assert results[0]["score"] > 0


def test_word_order_does_not_change_embedding():
    engine = EmbeddingEngine(dimension=64)
    a = engine.embed("python programming language")
    b = engine.embed("language programming python")
    assert EmbeddingEngine.cosine_similarity(a, b) > 0.9


def test_zero_score_records_excluded_by_default():
    def provider(text):
        return [1.0, 0.0, 0.0, 0.0] if "record" in text else [0.0, 1.0, 0.0, 0.0]

    engine = EmbeddingEngine(dimension=4, provider=provider)
    retriever = RAGRetriever(engine, records=[{"id": "r", "content": "record text"}])
    assert retriever.min_score > 0
    assert retriever.retrieve("queryword") == []


def test_retrieval_logs_backend_and_result_count(caplog):
    import logging

    retriever = RAGRetriever(
        EmbeddingEngine(dimension=8),
        records=[{"id": "local", "content": "hello world"}],
    )
    with caplog.at_level(logging.INFO, logger="src.memory.rag_retriever"):
        retriever.retrieve("hello")
    assert "backend=local" in caplog.text
    assert "results=1" in caplog.text


def test_context_manager_can_include_rag_results():
    from src.llm.context_manager import ContextManager

    class Memory:
        def get_all(self):
            return {"name": "Kenny"}

    class Retriever:
        def retrieve(self, query, limit):
            return [{"content": "related fact"}]

    manager = ContextManager(Memory(), object(), rag_retriever=Retriever())
    assert "related fact" in manager._get_memory_block()


def test_context_manager_can_use_rag_without_structured_facts():
    from src.llm.context_manager import ContextManager

    class Memory:
        def get_all(self):
            return {}

    class Retriever:
        def retrieve(self, query, limit):
            return [{"content": "related fact"}]

    manager = ContextManager(Memory(), object(), rag_retriever=Retriever())
    assert manager._get_memory_block() == "Related semantic memory: related fact"
