"""分类 DTO 和 VO —— 与 Java CategoryController 请求/响应对象完全对应。

包含分类创建、更新、查询的 DTO，以及分类详情、树形结构等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class CategoryCreateDTO(BaseModel):
    """创建分类的请求 DTO —— 对应 Java CategoryCreateDTO。

    用于创建新的文档分类节点。
    """

    parent_id: int = Field(default=0, ge=0, description="父级分类 ID，0=根级分类")
    category_name: str = Field(..., min_length=1, max_length=100, description="分类名称")
    category_code: str = Field(..., min_length=1, max_length=100, description="分类编码（唯一）")
    description: Optional[str] = Field(default=None, max_length=500, description="分类描述")
    icon: Optional[str] = Field(default=None, max_length=200, description="分类图标 URL")
    sort: int = Field(default=0, ge=0, description="排序权重")
    status: int = Field(default=1, ge=0, le=1, description="状态: 0=禁用, 1=启用")


class CategoryUpdateDTO(BaseModel):
    """更新分类的请求 DTO —— 对应 Java CategoryUpdateDTO。

    所有字段均为可选，仅更新提交的非 None 字段。
    """

    parent_id: Optional[int] = Field(default=None, ge=0, description="父级分类 ID")
    category_name: Optional[str] = Field(default=None, min_length=1, max_length=100, description="分类名称")
    category_code: Optional[str] = Field(default=None, min_length=1, max_length=100, description="分类编码")
    description: Optional[str] = Field(default=None, max_length=500, description="分类描述")
    icon: Optional[str] = Field(default=None, max_length=200, description="分类图标 URL")
    sort: Optional[int] = Field(default=None, ge=0, description="排序权重")
    status: Optional[int] = Field(default=None, ge=0, le=1, description="状态: 0=禁用, 1=启用")


class CategoryVO(BaseModel):
    """分类详情响应 VO —— 对应 Java CategoryVO。

    包含分类的基本信息和统计文档数。
    """

    id: int
    parent_id: int = 0
    category_name: str
    category_code: str
    description: Optional[str] = None
    icon: Optional[str] = None
    sort: int = 0
    status: int = 1
    document_count: int = Field(default=0, description="该分类下的文档数量")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class CategoryTree(BaseModel):
    """分类树节点 VO —— 对应 Java CategoryTree。

    用于展示层级分类结构，每个节点可包含子分类列表。
    """

    id: int
    parent_id: int = 0
    category_name: str
    category_code: str
    description: Optional[str] = None
    icon: Optional[str] = None
    sort: int = 0
    status: int = 1
    document_count: int = Field(default=0, description="该分类下的文档计数")
    children: list["CategoryTree"] = Field(default_factory=list, description="子分类列表")

    class Config:
        from_attributes = True


class CategoryQueryDTO(BaseModel):
    """分类查询 DTO —— 对应 Java CategoryQueryDTO。

    用于按条件筛选分类列表。
    """

    category_name: Optional[str] = Field(default=None, max_length=100, description="按分类名称模糊搜索")
    status: Optional[int] = Field(default=None, ge=0, le=1, description="按状态筛选")
    parent_id: Optional[int] = Field(default=None, ge=0, description="按父级 ID 筛选")
