"""AI模块服务层 - 核心业务逻辑实现。

本包包含AI模块的所有业务服务，负责LLM大模型调用、对话管理、
写作辅助处理、文档智能处理、反馈管理、智能建议生成等核心功能。

子模块:
- ai_chat_service:         AI聊天服务，管理LLM客户端创建、对话历史和消息持久化
- ai_conversation_service: 对话CRUD管理服务，提供对话和消息的增删改查
- ai_writing_service:      AI写作辅助服务，包括润色、摘要、翻译、生成、扩写等
- ai_document_service:     AI文档处理服务，包括文档摘要、大纲生成和内容扩展
- ai_feedback_service:     AI反馈服务，处理用户对AI回复的评价反馈和分页查询
- ai_suggestion_service:   AI建议服务，基于LLM生成上下文感知的智能建议问题
"""
from .ai_chat_service import AiChatService
from .ai_conversation_service import ConversationService
from .ai_document_service import AiDocumentService
from .ai_writing_service import AiWritingService
from .ai_feedback_service import AiFeedbackService
from .ai_suggestion_service import AiSuggestionService

__all__ = [
    "AiChatService",
    "ConversationService",
    "AiDocumentService",
    "AiWritingService",
    "AiFeedbackService",
    "AiSuggestionService",
]
