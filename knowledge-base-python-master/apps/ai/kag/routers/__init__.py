"""KAG路由注册 - 导出知识增强生成相关的子路由。

路由架构:
- kag_chat_router    -> /api/ai/kag/chat      (KAG增强对话和流式对话)
- kag_reindex_router -> /api/ai/kag/reindex   (KAG知识图谱重建和管理)
"""

from .kag_chat_router import router as kag_chat_router
from .kag_reindex_router import router as kag_reindex_router

__all__ = [
    "kag_chat_router",
    "kag_reindex_router",
]
