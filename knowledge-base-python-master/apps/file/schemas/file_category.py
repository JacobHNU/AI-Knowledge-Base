"""文件分类 Pydantic 数据模型 - 与 Java CategoryDTO / CategoryVO 完全对应。

对应 Java ``com.knowledge.base.file.dto.CategoryDTO`` 与
``com.knowledge.base.file.vo.CategoryVO``。

字段命名说明：所有模型均开启 ``populate_by_name``，同时接受
Java 的 camelCase（``parentId`` / ``sortOrder``）与 snake_case
（``parent_id`` / ``sort_order``）两种写法，便于前端直接复用 Java 请求体。
"""

from typing import List, Optional

from pydantic import BaseModel, Field


class FileCategoryCreate(BaseModel):
    """创建文件分类请求体 - 对应 Java CategoryDTO（创建场景）。"""

    model_config = {"populate_by_name": True}

    name: str = Field(..., max_length=100, description="分类名称")
    parent_id: int = Field(
        default=0, alias="parentId", ge=0, description="父分类ID，0=顶级分类"
    )
    sort_order: int = Field(
        default=0, alias="sortOrder", description="排序序号（越小越靠前）"
    )
    icon: Optional[str] = Field(default=None, max_length=255, description="分类图标")
    description: Optional[str] = Field(
        default=None, max_length=500, description="分类描述"
    )
    status: int = Field(default=1, ge=0, le=1, description="状态：0=禁用，1=启用")


class FileCategoryUpdate(BaseModel):
    """更新文件分类请求体 - 对应 Java CategoryDTO（更新场景）。

    与 Java 一致：``id`` 放在请求体中（Java 的更新接口是 ``PUT /categories``，
    分类 ID 来自 DTO 的 ``id`` 字段，而非路径参数）。
    仅更新传入的非空字段；``parent_id`` 不参与更新（不允许换父分类，
    与 Java ``CategoryServiceImpl.update`` 行为一致）。
    """

    model_config = {"populate_by_name": True}

    id: int = Field(..., ge=1, description="分类ID（必填）")
    name: Optional[str] = Field(default=None, max_length=100, description="分类名称")
    sort_order: Optional[int] = Field(
        default=None, alias="sortOrder", description="排序序号"
    )
    icon: Optional[str] = Field(default=None, max_length=255, description="分类图标")
    description: Optional[str] = Field(
        default=None, max_length=500, description="分类描述"
    )
    status: Optional[int] = Field(
        default=None, ge=0, le=1, description="状态：0=禁用，1=启用"
    )


class FileCategoryVO(BaseModel):
    """文件分类视图对象 - 对应 Java CategoryVO（支持树形结构）。

    ⚠️ 实际响应由 ``model_to_dict`` 生成（BigInteger 会转为字符串以避免
       JavaScript 精度丢失），此模型主要用于文档与类型约束。
    """

    model_config = {"from_attributes": True}

    id: int = Field(description="分类ID")
    name: Optional[str] = Field(default=None, description="分类名称")
    parent_id: Optional[int] = Field(default=0, alias="parentId", description="父分类ID")
    level: Optional[int] = Field(default=1, description="分类层级")
    sort_order: Optional[int] = Field(default=0, alias="sortOrder", description="排序序号")
    icon: Optional[str] = Field(default=None, description="分类图标")
    description: Optional[str] = Field(default=None, description="分类描述")
    status: int = Field(default=1, description="状态：0=禁用，1=启用")
    created_at: Optional[str] = Field(default=None, alias="createdAt", description="创建时间")
    children: Optional[List["FileCategoryVO"]] = Field(
        default=None, description="子分类列表（树形结构）"
    )


FileCategoryVO.model_rebuild()
