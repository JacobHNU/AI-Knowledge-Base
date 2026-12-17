"""用户认证与权限管理 Pydantic 数据模型（DTO / VO）。

包含认证登录注册、角色管理、权限管理、团队管理和用户管理
等全部数据校验和序列化模型。
"""
from .auth import (
    LoginDTO,
    RegisterDTO,
    LoginVO,
    TokenRefreshDTO,
    TokenValidateVO,
    PasswordResetSendCodeDTO,
    PasswordResetVerifyCodeDTO,
    PasswordResetDTO,
    ChangePasswordDTO,
    EmailVerifyDTO,
)
from .role import (
    RoleCreateDTO,
    RoleUpdateDTO,
    RoleVO,
    RolePermissionAssignDTO,
)
from .permission import (
    PermissionCreateDTO,
    PermissionUpdateDTO,
    PermissionVO,
    PermissionTreeNode,
)
from .team import (
    TeamCreateDTO,
    TeamUpdateDTO,
    TeamVO,
    TeamMemberAddDTO,
    TeamMemberVO,
)
from .user import (
    UserCreateDTO,
    UserUpdateDTO,
    UserVO,
    UserSimpleVO,
    UserQueryDTO,
    UserRoleAssignDTO,
    UserPermissionAssignDTO,
)

__all__ = [
    "LoginDTO",
    "RegisterDTO",
    "LoginVO",
    "TokenRefreshDTO",
    "TokenValidateVO",
    "PasswordResetSendCodeDTO",
    "PasswordResetVerifyCodeDTO",
    "PasswordResetDTO",
    "ChangePasswordDTO",
    "EmailVerifyDTO",
    "RoleCreateDTO",
    "RoleUpdateDTO",
    "RoleVO",
    "RolePermissionAssignDTO",
    "PermissionCreateDTO",
    "PermissionUpdateDTO",
    "PermissionVO",
    "PermissionTreeNode",
    "TeamCreateDTO",
    "TeamUpdateDTO",
    "TeamVO",
    "TeamMemberAddDTO",
    "TeamMemberVO",
    "UserCreateDTO",
    "UserUpdateDTO",
    "UserVO",
    "UserSimpleVO",
    "UserQueryDTO",
    "UserRoleAssignDTO",
    "UserPermissionAssignDTO",
]
