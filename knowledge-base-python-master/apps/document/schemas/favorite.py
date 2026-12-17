"""收藏/书签 DTO 和 VO —— 与 Java FavoriteController 请求/响应对象完全对应。

包含收藏操作的 DTO，以及收藏详情、查询、分页等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class FavoriteDTO(BaseModel):
    """收藏/取消收藏请求 DTO —— 对应 Java FavoriteDTO。

    用于添加或移除文档收藏。
    """

    document_id: int = Field(..., ge=1, description="要收藏/取消收藏的文档 ID")
    action: str = Field(default="add", description="操作类型: add(收藏) / remove(取消收藏)")


class UserFavoriteVO(BaseModel):
    """收藏详情响应 VO —— 对应 Java UserFavoriteVO。

    表示用户对文档的一条收藏记录，冗余存储了文档的基本信息便于列表展示。
    """

    id: int
    user_id: int
    document_id: int
    document_title: Optional[str] = None
    document_category_id: Optional[int] = None
    document_summary: Optional[str] = None
    document_author_name: Optional[str] = None
    favorite_time: Optional[datetime] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class FavoriteQueryDTO(BaseModel):
    """收藏列表查询 DTO —— 对应 Java FavoriteQueryDTO。

    用于分页查询当前用户的收藏列表。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    user_id: Optional[int] = Field(default=None, ge=1, description="用户 ID")
    sort_field: Optional[str] = Field(default="created_at", description="排序字段")
    sort_order: Optional[str] = Field(default="desc", description="排序方向: asc / desc")


class FavoritePageVO(BaseModel):
    """收藏分页响应 VO —— 对应 Java FavoritePageVO。"""

    records: list[UserFavoriteVO] = Field(default_factory=list, description="当前页的收藏记录列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")
