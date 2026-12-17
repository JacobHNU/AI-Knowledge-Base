"""
角色相关的 Pydantic 数据校验模型（Role Schemas）

对应 Java RoleController 中的 DTO/VO 类：
- RoleCreateDTO: 创建角色请求
- RoleUpdateDTO: 更新角色请求
- RoleVO: 角色返回体
- RolePermissionAssignDTO: 角色权限分配请求
"""
from typing import Optional
from pydantic import BaseModel, Field


class RoleCreateDTO(BaseModel):
    """
    创建角色请求 DTO

    管理员创建新角色时提交。角色编码用于程序判断权限，
    需全局唯一。
    """
    role_name: str = Field(
        ..., max_length=50, description="角色显示名称"
    )
    role_code: str = Field(
        ..., max_length=50, description="角色唯一编码（如 admin、editor）"
    )
    description: Optional[str] = Field(
        None, max_length=200, description="角色描述"
    )
    sort: int = Field(
        default=0, description="排序号，数值越小越靠前"
    )


class RoleUpdateDTO(BaseModel):
    """
    更新角色请求 DTO

    所有字段均为可选，仅更新传入的非空字段。
    """
    role_name: Optional[str] = Field(
        None, max_length=50, description="角色显示名称"
    )
    description: Optional[str] = Field(
        None, max_length=200, description="角色描述"
    )
    sort: Optional[int] = Field(None, description="排序号")
    status: Optional[int] = Field(
        None, description="状态：0=禁用，1=正常"
    )


class RoleVO(BaseModel):
    """
    角色返回体 VO

    返回角色的完整信息，包括关联的权限列表。
    支持 ORM 模式（from_attributes=True）。
    """
    id: int = Field(description="角色ID")
    role_name: str = Field(description="角色名称")
    role_code: str = Field(description="角色编码")
    description: Optional[str] = Field(None, description="角色描述")
    sort: int = Field(description="排序号")
    status: int = Field(description="状态")
    created_at: Optional[str] = Field(None, description="创建时间")
    permissions: Optional[list] = Field(None, description="关联的权限列表")

    class Config:
        from_attributes = True


class RolePermissionAssignDTO(BaseModel):
    """
    角色权限分配请求 DTO

    传入完整的权限 ID 列表，系统会先移除所有旧权限再设置新权限。
    """
    permission_ids: list[int] = Field(description="要分配的权限ID列表")
