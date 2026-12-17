"""
用户相关的 Pydantic 数据校验模型（User Schemas）

对应 Java UserController 中的 DTO/VO 类：
- UserCreateDTO: 创建用户请求
- UserUpdateDTO: 更新用户信息请求
- UserVO: 用户详情返回体
- UserSimpleVO: 用户简要信息返回
- UserQueryDTO: 用户分页查询条件
- UserRoleAssignDTO: 用户角色分配请求
- UserPermissionAssignDTO: 用户权限分配请求
"""
from typing import Optional
from pydantic import BaseModel, EmailStr, Field


class UserCreateDTO(BaseModel):
    """
    创建用户请求 DTO

    管理员创建新用户时提交的信息。
    与 RegisterDTO 的区别：包含更多管理字段（部门、职位、用户类型等）。
    """
    username: str = Field(
        ..., min_length=2, max_length=50,
        description="用户名（2-50字符）"
    )
    password: str = Field(
        ..., min_length=6, max_length=100,
        description="初始密码（最少6字符）"
    )
    email: Optional[EmailStr] = Field(None, description="电子邮箱")
    phone: Optional[str] = Field(None, max_length=20, description="手机号码")
    nickname: Optional[str] = Field(None, max_length=50, description="显示昵称")
    real_name: Optional[str] = Field(None, max_length=50, description="真实姓名")
    gender: Optional[int] = Field(
        None, ge=0, le=2,
        description="性别：0=未知，1=男，2=女"
    )
    department: Optional[str] = Field(None, max_length=100, description="所属部门")
    position: Optional[str] = Field(None, max_length=100, description="职位")
    user_type: Optional[int] = Field(
        None, ge=0, le=5,
        description="用户类型：1=管理员，5=普通用户"
    )
    status: Optional[int] = Field(
        None, ge=0, le=2,
        description="状态：0=禁用，1=正常，2=锁定"
    )


class UserUpdateDTO(BaseModel):
    """
    更新用户信息请求 DTO

    管理员或用户自己更新个人信息。
    所有字段均为可选，仅更新传入的非空字段。
    匹配 Java UserDTO（update 场景）。
    """
    model_config = {"populate_by_name": True}

    id: Optional[int] = Field(None, alias="id", description="用户ID（匹配 Java PUT /users 请求体中的 id 字段）")
    email: Optional[EmailStr] = Field(None, description="电子邮箱")
    phone: Optional[str] = Field(None, max_length=20, description="手机号码")
    nickname: Optional[str] = Field(None, max_length=50, description="显示昵称")
    avatar: Optional[str] = Field(None, max_length=500, description="头像URL")
    real_name: Optional[str] = Field(None, max_length=50, alias="realName", description="真实姓名")
    gender: Optional[int] = Field(
        None, ge=0, le=2,
        description="性别：0=未知，1=男，2=女"
    )
    department: Optional[str] = Field(None, max_length=100, description="所属部门")
    position: Optional[str] = Field(None, max_length=100, description="职位")
    user_type: Optional[int] = Field(
        None, ge=0, le=5, alias="userType",
        description="用户类型"
    )
    status: Optional[int] = Field(
        None, ge=0, le=2,
        description="状态"
    )
    introduction: Optional[str] = Field(None, description="个人简介")


class UserVO(BaseModel):
    """
    用户详情返回体 VO

    完整返回用户信息，包括角色、权限和团队信息。
    支持 ORM 模式（from_attributes=True），可直接从 SQLAlchemy 模型转换。
    """
    id: int = Field(description="用户ID")
    username: Optional[str] = Field(None, description="用户名")
    email: Optional[str] = Field(None, description="邮箱")
    phone: Optional[str] = Field(None, description="手机号")
    nickname: Optional[str] = Field(None, description="昵称")
    avatar: Optional[str] = Field(None, description="头像URL")
    status: int = Field(description="账户状态")
    user_type: int = Field(description="用户类型")
    real_name: Optional[str] = Field(None, description="真实姓名")
    gender: Optional[int] = Field(None, description="性别")
    birthday: Optional[str] = Field(None, description="生日")
    department: Optional[str] = Field(None, description="部门")
    position: Optional[str] = Field(None, description="职位")
    introduction: Optional[str] = Field(None, description="个人简介")
    last_login_time: Optional[str] = Field(None, description="最后登录时间")
    last_login_ip: Optional[str] = Field(None, description="最后登录IP")
    created_at: Optional[str] = Field(None, description="创建时间")
    roles: Optional[list] = Field(None, description="拥有的角色列表")
    permissions: Optional[list] = Field(None, description="拥有的权限列表")
    teams: Optional[list] = Field(None, description="所属的团队列表")

    class Config:
        from_attributes = True


class UserSimpleVO(BaseModel):
    """
    用户简要信息返回体 VO

    仅返回最核心的用户标识信息，用于列表展示和关联引用。
    """
    id: int = Field(description="用户ID")
    username: Optional[str] = Field(None, description="用户名")
    nickname: Optional[str] = Field(None, description="昵称")
    avatar: Optional[str] = Field(None, description="头像URL")


class UserQueryDTO(BaseModel):
    """
    用户分页查询 DTO

    支持多条件组合筛选和排序。
    """
    current: int = Field(
        default=1, ge=1,
        description="当前页码（从1开始）"
    )
    size: int = Field(
        default=10, ge=1, le=10000,
        description="每页数量"
    )
    username: Optional[str] = Field(None, description="用户名模糊搜索")
    nickname: Optional[str] = Field(None, description="昵称模糊搜索")
    email: Optional[str] = Field(None, description="邮箱模糊搜索")
    status: Optional[int] = Field(None, description="状态筛选")
    user_type: Optional[int] = Field(None, description="用户类型筛选")
    sort_field: Optional[str] = Field(None, description="排序字段名")
    sort_order: Optional[str] = Field(None, description="排序方向（asc/desc）")


class UserRoleAssignDTO(BaseModel):
    """
    用户角色分配请求 DTO

    传入完整的角色 ID 列表，系统会先移除所有旧角色再设置新角色。
    """
    role_ids: list[int] = Field(description="要分配的角色ID列表")


class UserPermissionAssignDTO(BaseModel):
    """
    用户权限分配请求 DTO

    传入完整的权限 ID 列表（仅直接权限，不含角色继承的权限）。
    """
    permission_ids: list[int] = Field(description="要直接分配的权限ID列表")
