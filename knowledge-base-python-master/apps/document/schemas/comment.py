"""评论 DTO 和 VO —— 与 Java CommentController 请求/响应对象完全对应。

包含评论创建、查询的 DTO，以及评论详情、分页、状态更新等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class CommentCreateDTO(BaseModel):
    """创建评论的请求 DTO —— 对应 Java CommentCreateDTO。

    支持顶级评论（parent_id=0）和嵌套回复（parent_id>0）。
    同时接受 camelCase 和 snake_case 字段名。
    """

    model_config = {"populate_by_name": True, "from_attributes": True}

    document_id: int = Field(..., ge=1, alias="documentId", description="被评论的文档 ID")
    parent_id: int = Field(default=0, ge=0, alias="parentId", description="父评论 ID: 0=顶级评论, >0=回复")
    content: str = Field(..., min_length=1, description="评论正文内容")
    reply_to_user_id: Optional[int] = Field(default=None, ge=1, alias="replyToUserId", description="回复目标用户 ID")
    reply_to_user_name: Optional[str] = Field(default=None, max_length=50, alias="replyToUserName", description="回复目标用户名")


class CommentQueryDTO(BaseModel):
    """评论列表查询 DTO —— 对应 Java CommentQueryDTO。

    支持按文档、父级、状态筛选及排序。
    """

    current: int = Field(default=1, ge=1, description="页码，从 1 开始")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    document_id: int = Field(..., ge=1, description="文档 ID")
    parent_id: Optional[int] = Field(default=None, ge=0, description="按父评论 ID 筛选，0=仅顶级评论")
    status: Optional[int] = Field(default=None, ge=0, le=2, description="状态筛选: 0=隐藏, 1=可见, 2=已删除")
    sort_field: Optional[str] = Field(default="created_at", description="排序字段")
    sort_order: Optional[str] = Field(default="asc", description="排序方向: asc / desc")


class CommentVO(BaseModel):
    """评论详情响应 VO —— 对应 Java CommentVO。

    包含评论的完整信息，以及可选的嵌套回复和当前用户点赞状态。
    """

    id: int
    document_id: int
    parent_id: int = 0
    content: str
    commenter_id: int
    commenter_name: Optional[str] = None
    commenter_avatar: Optional[str] = None
    reply_to_user_id: Optional[int] = None
    reply_to_user_name: Optional[str] = None
    status: int = 1
    like_count: int = 0
    reply_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # 嵌套字段
    replies: Optional[list["CommentVO"]] = Field(default=None, description="子回复列表（顶级评论已填充）")
    is_liked: Optional[bool] = Field(default=None, description="当前用户是否已点赞该评论")

    class Config:
        from_attributes = True


class CommentPageVO(BaseModel):
    """评论分页响应 VO —— 对应 Java CommentPageVO。"""

    records: list[CommentVO] = Field(default_factory=list, description="当前页的评论列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")


class CommentStatusUpdateDTO(BaseModel):
    """评论状态更新 DTO —— 对应 Java CommentStatusUpdateDTO。

    用于隐藏/显示评论（管理员操作）。
    """

    comment_id: int = Field(..., ge=1, description="评论 ID")
    status: int = Field(..., ge=0, le=2, description="目标状态: 0=隐藏, 1=可见, 2=已删除")
