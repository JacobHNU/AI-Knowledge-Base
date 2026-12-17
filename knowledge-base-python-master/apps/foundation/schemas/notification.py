"""通知消息 Pydantic 数据模型 - 与 Java Notification DTO/VO 完全对应。

提供通知消息的创建请求、查询过滤条件和视图对象的数据模型。
"""
from typing import Optional
from pydantic import BaseModel, Field


class NotificationCreateDTO(BaseModel):
    """创建通知请求体 - 与 Java NotificationCreateDTO 对应。

    用于创建新的通知消息，指定通知的接收用户、类型、标题和内容。

    属性:
        user_id:           接收通知的目标用户 ID
        user_name:         接收通知的用户名（用于展示）
        notification_type: 通知类型标识: system/comment/mention/review/like
        title:             通知标题，简要概括通知内容
        content:           通知正文，详细描述通知内容
        link:              可点击跳转的链接地址
        related_type:      关联的实体类型，如 document/comment/review
        related_id:        关联的实体 ID
    """
    user_id: int = Field(..., description="目标用户ID")
    user_name: Optional[str] = Field(None, max_length=50, description="用户名")
    notification_type: str = Field(..., max_length=50, description="通知类型: system/comment/mention/review/like")
    title: str = Field(..., max_length=200, description="通知标题")
    content: Optional[str] = Field(None, description="通知正文内容")
    link: Optional[str] = Field(None, max_length=500, description="跳转链接")
    related_type: Optional[str] = Field(None, max_length=50, description="关联实体类型")
    related_id: Optional[int] = Field(None, description="关联实体ID")


class NotificationVO(BaseModel):
    """通知消息视图对象 - 与 Java NotificationVO 对应。

    用于 API 响应中返回通知的完整信息，包含阅读状态和时间戳。

    属性:
        id:                 通知 ID
        user_id:            接收用户 ID
        user_name:          接收用户名
        notification_type:  通知类型
        title:              通知标题
        content:            通知正文
        link:               跳转链接
        related_type:       关联实体类型
        related_id:         关联实体 ID
        is_read:            阅读状态: 0=未读, 1=已读
        read_time:          阅读时间（未读时为 None）
        created_at:         创建时间
        updated_at:         更新时间
    """
    id: int
    user_id: Optional[int] = None
    user_name: Optional[str] = None
    notification_type: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    link: Optional[str] = None
    related_type: Optional[str] = None
    related_id: Optional[int] = None
    is_read: int = 0
    read_time: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True


class NotificationQueryDTO(BaseModel):
    """通知消息分页查询条件 - 与 Java NotificationQueryDTO 对应。

    支持按用户、通知类型和阅读状态进行筛选过滤。

    属性:
        current:            当前页码，从 1 开始
        size:               每页条数，范围 1-100
        user_id:            按用户 ID 筛选（可选）
        notification_type:  按通知类型筛选（可选）
        is_read:            按阅读状态筛选（可选）: 0=未读, 1=已读, None=全部
        sort_field:         排序字段（可选）
        sort_order:         排序方向（可选）: asc/desc
    """
    current: int = Field(default=1, ge=1, description="当前页码")
    size: int = Field(default=10, ge=1, le=1000, description="每页条数")
    user_id: Optional[int] = Field(None, description="按用户ID筛选")
    notification_type: Optional[str] = Field(None, description="按通知类型筛选")
    is_read: Optional[int] = Field(None, description="按阅读状态筛选")
    sort_field: Optional[str] = Field(None, description="排序字段")
    sort_order: Optional[str] = Field(None, description="排序方向")
