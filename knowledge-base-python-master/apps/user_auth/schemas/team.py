"""
团队相关的 Pydantic 数据校验模型（Team Schemas）

对应 Java TeamController 中的 DTO/VO 类：
- TeamCreateDTO: 创建团队请求
- TeamUpdateDTO: 更新团队请求
- TeamVO: 团队返回体
- TeamMemberAddDTO: 添加成员请求
- TeamMemberVO: 团队成员返回体

团队编码（team_code）采用点号分隔的层级结构：
  示例："group1.sub1.leaf" 表示 leaf 是 sub1 的子团队，sub1 是 group1 的子团队。
"""
from typing import Optional
from pydantic import BaseModel, Field


class TeamQueryDTO(BaseModel):
    """
    团队分页查询 DTO

    支持团队名称模糊搜索和状态筛选。
    """
    current: int = Field(
        default=1, ge=1,
        description="当前页码（从1开始）"
    )
    size: int = Field(
        default=10, ge=1,
        description="每页数量"
    )
    team_name: Optional[str] = Field(None, description="团队名称模糊搜索")
    status: Optional[int] = Field(None, description="状态筛选")


class TeamCreateDTO(BaseModel):
    """
    创建团队请求 DTO

    管理员创建新团队时提交。创建者会自动成为团队 owner。
    """
    team_name: str = Field(
        ..., max_length=50, description="团队名称"
    )
    team_code: Optional[str] = Field(
        None, max_length=50,
        description="团队编码（可选，支持点号分隔的层级结构）"
    )
    description: Optional[str] = Field(
        None, max_length=200, description="团队描述"
    )
    avatar: Optional[str] = Field(
        None, max_length=500, description="团队头像URL"
    )
    max_members: int = Field(
        default=50, ge=1, le=200,
        description="最大成员数（1-200）"
    )


class TeamUpdateDTO(BaseModel):
    """
    更新团队信息请求 DTO

    所有字段均为可选，仅更新传入的非空字段。
    """
    team_name: Optional[str] = Field(
        None, max_length=50, description="团队名称"
    )
    description: Optional[str] = Field(
        None, max_length=200, description="团队描述"
    )
    avatar: Optional[str] = Field(
        None, max_length=500, description="团队头像URL"
    )
    max_members: Optional[int] = Field(
        None, ge=1, le=200, description="最大成员数"
    )
    status: Optional[int] = Field(
        None, description="状态：0=禁用，1=正常"
    )


class TeamVO(BaseModel):
    """
    团队返回体 VO

    返回团队的完整信息，包括成员列表。
    支持 ORM 模式（from_attributes=True）。
    """
    id: int = Field(description="团队ID")
    team_name: str = Field(description="团队名称")
    team_code: Optional[str] = Field(None, description="团队编码")
    description: Optional[str] = Field(None, description="团队描述")
    owner_id: Optional[int] = Field(None, description="创建者用户ID")
    avatar: Optional[str] = Field(None, description="团队头像URL")
    status: int = Field(description="状态")
    max_members: int = Field(description="最大成员数")
    member_count: int = Field(description="当前成员数")
    created_at: Optional[str] = Field(None, description="创建时间")
    members: Optional[list] = Field(None, description="成员列表")

    class Config:
        from_attributes = True


class TeamMemberAddDTO(BaseModel):
    """
    添加团队成员请求 DTO

    一次可以添加多个用户（通过 user_ids 列表）。
    """
    user_ids: list[int] = Field(description="要添加的用户ID列表")


class TeamMemberVO(BaseModel):
    """
    团队成员返回体 VO

    返回成员在团队中的详细信息，包括用户基本资料。
    支持 ORM 模式（from_attributes=True）。
    """
    id: int = Field(description="关联记录ID")
    team_id: int = Field(description="团队ID")
    user_id: int = Field(description="用户ID")
    role: str = Field(description="团队内角色：owner/admin/member")
    username: Optional[str] = Field(None, description="用户名")
    nickname: Optional[str] = Field(None, description="昵称")
    avatar: Optional[str] = Field(None, description="头像URL")
    joined_at: Optional[str] = Field(None, description="加入时间")

    class Config:
        from_attributes = True
