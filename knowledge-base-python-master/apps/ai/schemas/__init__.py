"""AI模块数据模式层 - Pydantic请求/响应数据模型定义。

本包包含AI对话、写作辅助、对话管理、反馈等接口所使用的
请求参数和响应结构体定义。所有模型基于Pydantic，提供自动
校验和数据转换能力。
"""
from .chat import ChatRequest, ChatResponse, StreamChunk
from .conversation import (
    MessageVO,
    ConversationVO,
    ConversationCreate,
    ConversationUpdate,
    ConversationTitleUpdate,
)
from .writing import (
    WritingRequest,
    WritingResponse,
    PolishRequest,
    SummarizeRequest,
    TranslateRequest,
    WritingGenerateRequest,
    WritingExpandRequest,
    WritingOptimizeRequest,
    WritingContinueRequest,
    DocumentSummaryRequest,
    DocumentOutlineRequest,
    DocumentExpandRequest,
    DocumentOptimizeRequest,
)
from .feedback import FeedbackCreate, FeedbackVO, FeedbackListQuery
from .reindex import ReindexBatchDTO

__all__ = [
    "ChatRequest",
    "ChatResponse",
    "StreamChunk",
    "MessageVO",
    "ConversationVO",
    "ConversationCreate",
    "ConversationUpdate",
    "ConversationTitleUpdate",
    "WritingRequest",
    "WritingResponse",
    "PolishRequest",
    "SummarizeRequest",
    "TranslateRequest",
    "WritingGenerateRequest",
    "WritingExpandRequest",
    "WritingOptimizeRequest",
    "WritingContinueRequest",
    "DocumentSummaryRequest",
    "DocumentOutlineRequest",
    "DocumentExpandRequest",
    "DocumentOptimizeRequest",
    "FeedbackCreate",
    "FeedbackVO",
    "FeedbackListQuery",
    "ReindexBatchDTO",
]
