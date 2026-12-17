"""AI模块路由注册 - 导出所有子路由供 main.py 加载。

路由架构:
- ai_chat_router          -> /api/ai             (AI智能助手对话)
- ai_conversation_router  -> /api/ai/conversations (AI对话管理)
- ai_writing_router       -> /api/ai/writing       (AI写作辅助)
- ai_document_router      -> /api/ai               (AI文档处理)
- ai_feedback_router      -> /api/ai               (AI反馈)
- ai_suggestion_router    -> /api/ai               (AI建议)
"""

from .ai_chat_router import router as ai_chat_router
from .ai_conversation_router import router as ai_conversation_router
from .ai_writing_router import router as ai_writing_router
from .ai_document_router import router as ai_document_router
from .ai_feedback_router import router as ai_feedback_router
from .ai_suggestion_router import router as ai_suggestion_router

__all__ = [
    "ai_chat_router",
    "ai_conversation_router",
    "ai_writing_router",
    "ai_document_router",
    "ai_feedback_router",
    "ai_suggestion_router",
]
