"""
权限相关的 Pydantic 数据校验模型（Permission Schemas）

对应 Java PermissionController 中的 DTO/VO 类：
- PermissionCreateDTO: 创建权限请求
- PermissionUpdateDTO: 更新权限请求
- PermissionVO: 权限返回体
- PermissionTreeNode: 权限树节点（含 children 递归字段）

权限类型说明：
  1 = 菜单权限（导航可见的菜单项）
  2 = 按钮权限（页面中操作的按钮）
  3 = API 权限（后端接口级别的访问控制）
"""
from typing import Optional
from pydantic import BaseModel, Field


class PermissionCreateDTO(BaseModel):
    """
    创建权限请求 DTO

    管理员创建新权限节点时提交。
    支持树形结构：通过 parent_id 指定父节点（0 或 不传 = 顶级节点）。

    权限类型（permission_type）：
    - 1: 菜单 — 用于前端路由/导航
    - 2: 按钮 — 用于页面内操作按钮
    - 3: API — 用于后端接口访问控制
    """
    permission_name: str = Field(
        ..., max_length=50, description="权限显示名称"
    )
    permission_code: str = Field(
        ..., max_length=100, description="权限唯一编码（如 user:create）"
    )
    parent_id: int = Field(
        default=0, description="父权限ID，0=顶级节点"
    )
    permission_type: int = Field(
        default=1, ge=1, le=3,
        description="权限类型：1=菜单，2=按钮，3=API"
    )
    path: Optional[str] = Field(
        None, max_length=200, description="前端路由路径（菜单类型使用）"
    )
    icon: Optional[str] = Field(
        None, max_length=100, description="菜单图标标识"
    )
    sort: int = Field(
        default=0, description="排序号"
    )
    description: Optional[str] = Field(
        None, max_length=200, description="权限描述"
    )


class PermissionUpdateDTO(BaseModel):
    """
    更新权限请求 DTO

    所有字段均为可选，仅更新传入的非空字段。
    """
    permission_name: Optional[str] = Field(
        None, max_length=50, description="权限名称"
    )
    parent_id: Optional[int] = Field(None, description="父权限ID")
    permission_type: Optional[int] = Field(
        None, ge=1, le=3, description="权限类型"
    )
    path: Optional[str] = Field(
        None, max_length=200, description="路由路径"
    )
    icon: Optional[str] = Field(
        None, max_length=100, description="图标"
    )
    sort: Optional[int] = Field(None, description="排序号")
    status: Optional[int] = Field(None, description="状态")
    description: Optional[str] = Field(
        None, max_length=200, description="描述"
    )


class PermissionVO(BaseModel):
    """
    权限返回体 VO

    返回单个权限节点的详细信息。
    支持 ORM 模式（from_attributes=True）。
    """
    id: int = Field(description="权限ID")
    permission_name: str = Field(description="权限名称")
    permission_code: str = Field(description="权限编码")
    parent_id: int = Field(description="父权限ID")
    permission_type: int = Field(description="权限类型")
    path: Optional[str] = Field(None, description="路由路径")
    icon: Optional[str] = Field(None, description="图标")
    sort: int = Field(description="排序号")
    status: int = Field(description="状态")

    class Config:
        from_attributes = True


class PermissionTreeNode(PermissionVO):
    """
    权限树节点

    继承 PermissionVO，增加 children 字段用于递归构建树形结构。
    前端使用此类型渲染菜单树。
    """
    children: list["PermissionTreeNode"] = Field(
        default=[], description="子权限节点列表"
    )

    class Config:
        from_attributes = True
