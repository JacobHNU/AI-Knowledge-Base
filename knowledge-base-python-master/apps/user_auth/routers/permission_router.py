"""
权限管理路由模块 (Permission Router)

对应 Java 项目中的 PermissionController，提供以下 REST 端点：

静态路径（必须在参数化路径之前注册）：
- GET    /permissions               — 获取所有权限（支持筛选）
- GET    /permissions/tree          — 获取权限树形结构
- GET    /permissions/list          — 获取权限简单列表（不分页，无树结构）
- POST   /permissions               — 创建新权限（管理员）

参数化路径：
- GET    /permissions/{permId}              — 获取单个权限详情
- GET    /permissions/{permId}/children     — 获取权限节点的直接子节点
- PUT    /permissions/{permId}              — 更新权限（管理员）
- DELETE /permissions/{permId}              — 软删除权限（管理员）

⚠️ 重要：FastAPI 按注册顺序匹配路由。
必须将所有静态路径放在参数化路径（/{perm_id}）之前。

本模块的路由处理函数保持极简（thin layer），
所有业务逻辑已委托给 PermissionService。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from common.exceptions import ForbiddenException
from apps.user_auth.services.permission_service import PermissionService
from apps.user_auth.schemas.permission import (
    PermissionCreateDTO,
    PermissionUpdateDTO,
)

router = APIRouter(tags=["Permission"])


# ===========================================================================
# 辅助函数 (Helpers)
# ===========================================================================

async def _require_admin(user: UserContext):
    """
    管理员权限校验（基于 RBAC 角色检查）

    检查当前登录用户是否拥有 admin 角色（role_code == "admin"）。
    非管理员用户访问受保护接口时抛出 ForbiddenException。

    Args:
        user: 当前登录用户上下文

    Raises:
        ForbiddenException: 用户不存在或非管理员时抛出
    """
    from apps.user_auth.services.user_service import UserService
    db_user = await UserService.get_user_by_id(user.user_id)
    if db_user is None:
        logger.warning(f"权限校验失败：用户 ID={user.user_id} 不存在")
        raise ForbiddenException("用户不存在")
    roles = await UserService.get_user_roles(user.user_id)
    is_admin = any(r.role_code in ("ROLE_ADMIN", "ROLE_SUPER_ADMIN") for r in roles)
    if not is_admin:
        logger.warning(
            f"权限拒绝：用户 ID={user.user_id} 尝试管理员操作，但角色不含admin"
        )
        raise ForbiddenException("仅管理员可执行此操作")


# ===========================================================================
# 静态路径路由 — 必须在参数化路径 ({perm_id}) 之前注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /permissions — 获取所有权限（支持筛选）
# 对应 Java: PermissionController.getAll()
# ---------------------------------------------------------------------------

@router.get("")
async def get_all_permissions(
    permission_name: Optional[str] = Query(None, description="权限名称模糊搜索"),
    permission_code: Optional[str] = Query(None, description="权限编码模糊搜索"),
    permission_type: Optional[int] = Query(None, description="权限类型筛选"),
    status: Optional[int] = Query(None, description="状态筛选"),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取所有权限（支持多条件筛选，返回扁平列表）

    委托给 PermissionService.get_all_permissions 处理。

    Args:
        permission_name: 权限名称模糊搜索
        permission_code: 权限编码模糊搜索
        permission_type: 权限类型筛选（1=菜单, 2=按钮, 3=API）
        status: 状态筛选（0=禁用, 1=正常）
        current_user: 当前登录用户上下文

    Returns:
        Result: 扁平权限列表
    """
    return await PermissionService.get_all_permissions(
        permission_name=permission_name,
        permission_code=permission_code,
        permission_type=permission_type,
        status=status,
    )


# ---------------------------------------------------------------------------
# GET /permissions/tree — 获取权限树形结构
# 对应 Java: PermissionController.tree()
# ---------------------------------------------------------------------------

@router.get("/tree")
async def get_permission_tree(
    status: Optional[int] = Query(None, description="状态筛选（可选）"),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取权限树形结构

    委托给 PermissionService.get_permission_tree 处理。

    Args:
        status: 状态筛选（可选，0=禁用, 1=正常）
        current_user: 当前登录用户上下文

    Returns:
        Result: 树形权限结构（根节点列表，每个包含 children）
    """
    return await PermissionService.get_permission_tree(status=status)


# ---------------------------------------------------------------------------
# GET /permissions/list — 简单权限列表（下拉选择用）
# 对应 Java: PermissionController.list()
# ---------------------------------------------------------------------------

@router.get("/list")
async def list_permissions(
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取权限简单列表（不分页，无树结构，用于下拉选择框）

    委托给 PermissionService.list_permissions 处理。

    Args:
        current_user: 当前登录用户上下文

    Returns:
        Result: 权限简要列表
    """
    return await PermissionService.list_permissions()


# ---------------------------------------------------------------------------
# GET /permissions/page — 分页查询权限
# 对应 Java: PermissionController.pagePermissions(current, size, keyword)
# ---------------------------------------------------------------------------

@router.get("/page")
async def page_permissions(
    current: int = Query(default=1, ge=1, description="当前页（从 1 开始）"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    keyword: Optional[str] = Query(
        default=None, description="搜索关键词（匹配权限名称或编码）"
    ),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    分页查询权限列表（匹配 Java PermissionController.pagePermissions）

    委托给 PermissionService.page_permissions 处理，
    返回结构对齐 MyBatis-Plus IPage：{records, total, size, current, pages}。

    Args:
        current: 当前页码（从 1 开始）
        size: 每页条数
        keyword: 搜索关键词（可选，匹配权限名称或编码）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分页权限列表
    """
    return await PermissionService.page_permissions(
        current=current,
        size=size,
        keyword=keyword,
    )


# ---------------------------------------------------------------------------
# POST /permissions — 创建权限
# 对应 Java: PermissionController.create(PermissionCreateDTO)
# ---------------------------------------------------------------------------

@router.post("")
async def create_permission(
    dto: PermissionCreateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    创建新权限节点（仅管理员）

    委托给 PermissionService.create_permission 处理。

    Args:
        dto: 权限创建请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 新创建的权限信息
    """
    await _require_admin(current_user)
    return await PermissionService.create_permission(dto)


# ===========================================================================
# 参数化路径路由 ({perm_id}) — 必须在静态路径之后注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /permissions/{permId} — 获取单个权限详情
# 对应 Java: PermissionController.getById(permId)
# ---------------------------------------------------------------------------

@router.get("/{perm_id}")
async def get_permission_detail(
    perm_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取单个权限节点详情

    委托给 PermissionService.get_permission_detail 处理。

    Args:
        perm_id: 权限ID（路径参数）
        current_user: 当前登录用户上下文

    Returns:
        Result: 权限详情字典
    """
    return await PermissionService.get_permission_detail(perm_id)


# ---------------------------------------------------------------------------
# GET /permissions/{permId}/children — 获取直接子节点
# 对应 Java: PermissionController.getChildren(permId)
# ---------------------------------------------------------------------------

@router.get("/{perm_id}/children")
async def get_permission_children(
    perm_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取指定权限节点的直接子权限

    委托给 PermissionService.get_children 处理。

    Args:
        perm_id: 父权限ID（路径参数）
        current_user: 当前登录用户上下文

    Returns:
        Result: 直接子权限列表，按排序号升序排列
    """
    return await PermissionService.get_children(perm_id)


# ---------------------------------------------------------------------------
# PUT /permissions/{permId} — 更新权限
# 对应 Java: PermissionController.update(permId, PermissionUpdateDTO)
# ---------------------------------------------------------------------------

@router.put("/{perm_id}")
async def update_permission(
    perm_id: int,
    dto: PermissionUpdateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    更新权限信息（仅管理员）

    委托给 PermissionService.update_permission 处理。

    Args:
        perm_id: 权限ID
        dto: 权限更新请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 更新后的权限信息
    """
    await _require_admin(current_user)
    return await PermissionService.update_permission(perm_id, dto)


# ---------------------------------------------------------------------------
# DELETE /permissions/{permId} — 软删除权限
# 对应 Java: PermissionController.delete(permId)
# ---------------------------------------------------------------------------

@router.delete("/{perm_id}")
async def delete_permission(
    perm_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    软删除权限节点（仅管理员）

    委托给 PermissionService.delete_permission 处理。

    Args:
        perm_id: 要删除的权限ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 删除结果
    """
    await _require_admin(current_user)
    return await PermissionService.delete_permission(perm_id)
