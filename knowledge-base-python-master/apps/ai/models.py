"""
AI模块数据模型 - 匹配 Java kb-ai 实体，对应 MySQL kb_ai 数据库表。

与 Java 实体完全对应：
  - Conversation: kb_ai_conversation (Java: conversation)
  - Message:      kb_ai_message (Java: message)
  - AiFeedback:   kb_ai_feedback (Java: ai_feedback)
"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import BaseModel


class Conversation(BaseModel):
    """AI对话实体 - kb_ai_conversation 表。

    与 Java com.knowledge.base.ai.entity.Conversation 完全对应。
    """
    __tablename__ = "kb_ai_conversation"

    user_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="用户ID")
    user_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="用户名"
    )
    title: Mapped[str] = mapped_column(
        String(200), default="新对话", comment="对话标题"
    )
    model_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, default="qwen-turbo", comment="使用的模型名称"
    )
    system_prompt: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="系统提示词"
    )
    tokens_used: Mapped[int] = mapped_column(
        Integer, default=0, comment="累计 Token 消耗量"
    )
    message_count: Mapped[int] = mapped_column(Integer, default=0, comment="消息数量")
    status: Mapped[int] = mapped_column(
        Integer, default=0, comment="状态：0=进行中，1=已结束"
    )
    deleted: Mapped[int] = mapped_column(
        Integer, default=0, comment="逻辑删除：0=正常，1=已删除"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc), index=True, comment="最后更新时间"
    )


class Message(BaseModel):
    """AI消息实体 - kb_ai_message 表。

    与 Java com.knowledge.base.ai.entity.Message 完全对应。
    """
    __tablename__ = "kb_ai_message"

    conversation_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="对话ID"
    )
    role: Mapped[str] = mapped_column(
        String(20), comment="消息角色：user/assistant/system"
    )
    content: Mapped[str] = mapped_column(Text, comment="消息内容（longtext）")
    tokens: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="Token消耗量"
    )
    model_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="使用的模型名称"
    )
    deleted: Mapped[int] = mapped_column(
        Integer, default=0, comment="逻辑删除：0=正常，1=已删除"
    )


class AiFeedback(BaseModel):
    """AI反馈实体 - kb_ai_feedback 表。

    与 Java com.knowledge.base.ai.entity.AiFeedback 完全对应。
    """
    __tablename__ = "kb_ai_feedback"

    conversation_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="对话ID"
    )
    message_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="消息ID"
    )
    feedback_type: Mapped[str] = mapped_column(
        String(20), comment="反馈类型"
    )
    comment: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="反馈文本"
    )
