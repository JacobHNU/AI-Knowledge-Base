"""文档审核事件 DTO — 与 Java ReviewEventDTO 完全对应。

通过 RabbitMQ 在审核逻辑与通知推送之间传递审核事件，
实现跨模块解耦，避免直接依赖。

事件类型（eventType）：
  - SUBMITTED — 文档提交审核，推送给所有审核员
  - APPROVED  — 审核通过，推送给文档作者
  - REJECTED  — 审核驳回，推送给文档作者

对应 Java: com.knowledge.base.common.event.ReviewEventDTO
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ReviewEventDTO(BaseModel):
    """文档审核事件数据传输对象。

    属性与 Java ReviewEventDTO 字段一一对应。
    """

    event_type: str = Field(..., alias="eventType", description="事件类型: SUBMITTED / APPROVED / REJECTED")
    document_id: int = Field(..., alias="documentId", description="文档ID")
    document_title: str = Field("", alias="documentTitle", description="文档标题")
    author_id: Optional[int] = Field(None, alias="authorId", description="文档作者ID")
    author_name: Optional[str] = Field(None, alias="authorName", description="文档作者名称")
    reviewer_id: Optional[int] = Field(None, alias="reviewerId", description="审核员ID")
    reviewer_name: Optional[str] = Field(None, alias="reviewerName", description="审核员名称")
    review_round: Optional[int] = Field(None, alias="reviewRound", description="审核轮次")
    review_level: Optional[int] = Field(None, alias="reviewLevel", description="审核级别")
    review_comment: Optional[str] = Field(None, alias="reviewComment", description="审核意见")
    timestamp: Optional[datetime] = Field(None, description="事件时间")

    class Config:
        populate_by_name = True

    def to_routing_key(self, instance_id: str) -> str:
        """生成 RabbitMQ routing key。

        匹配 Java: "notification.review." + instanceId + "." + eventType.toLowerCase()
        """
        return f"notification.review.{instance_id}.{self.event_type.lower()}"

    def to_dict(self) -> dict:
        """转为字典用于 JSON 序列化（通过 RabbitMQ 传输）。"""
        data = self.model_dump(by_alias=True, exclude_none=True)
        if self.timestamp:
            data["timestamp"] = self.timestamp.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ReviewEventDTO":
        """从字典反序列化（从 RabbitMQ 消息恢复）。"""
        return cls(**data)
