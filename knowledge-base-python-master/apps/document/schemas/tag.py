"""标签 DTO 和 VO —— 与 Java TagController 请求/响应对象完全对应。

包含标签创建、更新、查询的 DTO，以及标签详情、批量分配等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class TagCreateDTO(BaseModel):
    """创建标签的请求 DTO —— 对应 Java TagCreateDTO。"""

    tag_name: str = Field(..., min_length=1, max_length=50, description="标签名称")
    tag_code: str = Field(..., min_length=1, max_length=100, description="标签编码（唯一）")
    category_id: Optional[int] = Field(default=None, ge=1, description="关联的分类 ID")
    color: Optional[str] = Field(default=None, max_length=20, description="标签颜色（十六进制，如 #FF0000）")
    icon: Optional[str] = Field(default=None, max_length=200, description="标签图标 URL")
    status: int = Field(default=1, ge=0, le=1, description="状态: 0=禁用, 1=启用")


class TagUpdateDTO(BaseModel):
    """更新标签的请求 DTO —— 对应 Java TagUpdateDTO。

    所有字段均为可选，仅更新提交的非 None 字段。
    """

    tag_name: Optional[str] = Field(default=None, min_length=1, max_length=50, description="标签名称")
    tag_code: Optional[str] = Field(default=None, min_length=1, max_length=100, description="标签编码")
    category_id: Optional[int] = Field(default=None, ge=0, description="关联的分类 ID")
    color: Optional[str] = Field(default=None, max_length=20, description="标签颜色")
    icon: Optional[str] = Field(default=None, max_length=200, description="标签图标 URL")
    status: Optional[int] = Field(default=None, ge=0, le=1, description="状态: 0=禁用, 1=启用")


class TagVO(BaseModel):
    """标签详情响应 VO —— 对应 Java TagVO。

    包含标签信息和关联文档的统计计数。
    """

    id: int
    tag_name: str
    tag_code: str
    category_id: Optional[int] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    doc_count: int = Field(default=0, description="使用该标签的文档数量")
    status: int = 1
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class TagQueryDTO(BaseModel):
    """标签查询 DTO —— 对应 Java TagQueryDTO。

    用于按条件筛选标签列表。
    """

    tag_name: Optional[str] = Field(default=None, max_length=50, description="按标签名称模糊搜索")
    category_id: Optional[int] = Field(default=None, ge=1, description="按分类 ID 筛选")
    status: Optional[int] = Field(default=None, ge=0, le=1, description="按状态筛选")


class TagBatchAssignDTO(BaseModel):
    """标签批量分配 DTO —— 对应 Java TagBatchAssignDTO。

    将一组标签批量分配给一组文档。
    """

    tag_ids: list[int] = Field(..., min_length=1, description="标签 ID 列表")
    document_ids: list[int] = Field(..., min_length=1, description="文档 ID 列表")
