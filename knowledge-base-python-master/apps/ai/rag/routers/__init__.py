"""RAG路由注册 - 导出检索增强生成相关的子路由。

路由架构:
- rag_chat_router    -> /api/ai/rag/chat      (RAG增强对话和流式对话)
- rag_search_router  -> /api/ai/rag/search    (RAG混合检索，向量+关键词)
- rag_reindex_router -> /api/ai/rag/reindex   (RAG文档索引重建和管理)
"""

from .rag_chat_router import router as rag_chat_router
from .rag_search_router import router as rag_search_router
from .rag_reindex_router import router as rag_reindex_router

__all__ = [
    "rag_chat_router",
    "rag_search_router",
    "rag_reindex_router",
]
