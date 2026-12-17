"""
用户认证数据模型模块 - 匹配 kb_user 数据库实际表结构。
"""
from datetime import datetime
from typing import Optional, List
from sqlalchemy import String, Integer, BigInteger, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from common.base_model import BaseModel, FullAuditModel


class User(FullAuditModel):
    """用户实体 - kb_user 表（含全部审计字段 + tenant_id）。"""
    __tablename__ = "kb_user"

    username: Mapped[str] = mapped_column(
        String(50), unique=True, index=True, comment="登录用户名"
    )
    password: Mapped[str] = mapped_column(
        String(255), comment="加密后的密码（bcrypt）"
    )
    email: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, comment="电子邮箱"
    )
    email_verified: Mapped[int] = mapped_column(
        Integer, default=0, comment="邮箱是否已验证"
    )
    activation_token: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, comment="邮箱激活令牌"
    )
    activation_token_expiry: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="激活令牌过期时间"
    )
    phone: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="手机号码"
    )
    avatar: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="头像图片 URL"
    )
    real_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="真实姓名"
    )
    department: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, index=True, comment="所属部门"
    )
    position: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="职位/岗位名称"
    )
    remark: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="备注"
    )
    status: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="账户状态：0=禁用，1=正常"
    )
    last_login_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="最后登录时间"
    )
    last_login_ip: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="最后登录 IP 地址"
    )
    tenant_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="租户ID"
    )

    roles: Mapped[List["Role"]] = relationship(
        "Role", secondary="kb_user_role", lazy="selectin",
    )
    permissions: Mapped[List["Permission"]] = relationship(
        "Permission", secondary="kb_user_permission", lazy="selectin",
    )


class Role(FullAuditModel):
    """角色实体 - kb_role 表。"""
    __tablename__ = "kb_role"

    role_name: Mapped[str] = mapped_column(String(50), comment="角色显示名称")
    role_code: Mapped[str] = mapped_column(
        String(50), unique=True, index=True, comment="角色唯一编码"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="角色描述"
    )
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序号")
    status: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="状态：0=禁用，1=正常"
    )
    remark: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="备注"
    )

    permissions: Mapped[List["Permission"]] = relationship(
        "Permission", secondary="kb_role_permission", lazy="selectin",
    )


class Permission(FullAuditModel):
    """权限实体 - kb_permission 表。"""
    __tablename__ = "kb_permission"

    parent_id: Mapped[int] = mapped_column(
        BigInteger, default=0, index=True, comment="父权限ID，0=顶级节点"
    )
    permission_name: Mapped[str] = mapped_column(String(50), comment="权限显示名称")
    permission_code: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, comment="权限唯一编码"
    )
    permission_type: Mapped[int] = mapped_column(
        Integer, index=True, comment="权限类型：1=菜单，2=按钮，3=API"
    )
    menu_url: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="菜单路由路径"
    )
    api_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="API接口路径"
    )
    method: Mapped[Optional[str]] = mapped_column(
        String(10), nullable=True, comment="HTTP方法"
    )
    icon: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="图标名称"
    )
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序号")
    status: Mapped[int] = mapped_column(Integer, default=1, comment="状态：0=禁用，1=正常")


class Team(FullAuditModel):
    """团队/组织实体 - kb_team 表。"""
    __tablename__ = "kb_team"

    team_name: Mapped[str] = mapped_column(String(100), comment="团队名称")
    team_code: Mapped[Optional[str]] = mapped_column(
        String(50), unique=True, index=True, comment="团队编码"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="团队描述"
    )
    icon: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="团队图标"
    )
    leader_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="团队负责人用户ID"
    )
    parent_id: Mapped[int] = mapped_column(
        BigInteger, default=0, index=True, comment="父团队ID，0=顶级"
    )
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序号")
    level: Mapped[int] = mapped_column(Integer, default=0, comment="层级深度")
    path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="层级路径"
    )
    member_count: Mapped[int] = mapped_column(Integer, default=0, comment="当前成员数量")
    doc_count: Mapped[int] = mapped_column(Integer, default=0, comment="文档数量")
    status: Mapped[int] = mapped_column(Integer, default=1, comment="状态：0=禁用，1=正常")


# ============================================================================
# 关联表 - 仅含 id + created_at（kb_user_role 多一个 create_by）
# ============================================================================

class UserRole(BaseModel):
    """用户-角色关联表 - kb_user_role。"""
    __tablename__ = "kb_user_role"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_user.id"), index=True, comment="用户ID"
    )
    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_role.id"), index=True, comment="角色ID"
    )
    create_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="创建者ID"
    )


class UserPermission(BaseModel):
    """用户-权限关联表 - kb_user_permission。"""
    __tablename__ = "kb_user_permission"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_user.id"), index=True, comment="用户ID"
    )
    permission_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_permission.id"), comment="权限ID"
    )


class RolePermission(BaseModel):
    """角色-权限关联表 - kb_role_permission。"""
    __tablename__ = "kb_role_permission"

    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_role.id"), index=True, comment="角色ID"
    )
    permission_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_permission.id"), index=True, comment="权限ID"
    )


class TeamMember(BaseModel):
    """团队成员关联表 - kb_team_member。"""
    __tablename__ = "kb_team_member"

    team_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_team.id"), index=True, comment="团队ID"
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_user.id"), index=True, comment="用户ID"
    )
    member_role: Mapped[str] = mapped_column(
        String(20), default="member", comment="团队内角色：owner/admin/member"
    )
    join_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, comment="加入时间"
    )
    create_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="创建者ID"
    )
