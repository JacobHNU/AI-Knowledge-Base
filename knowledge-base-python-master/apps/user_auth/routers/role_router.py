"""
角色管理路由模块 (Role Router)

对应 Java 项目中的 RoleController，提供以下 REST 端点：

静态路径（必须在参数化路径之前注册）：
- GET    /roles/page           — 分页查询角色列表（管理员）
- GET    /roles/all            — 获取所有活跃角色
- GET    /roles/list           — 简单角色列表（不分页，用于下拉选择）
- POST   /roles                — 创建新角色（管理员）

参数化路径：
- GET    /roles/{roleId}               — 获取角色详情
- PUT    /roles/{roleId}               — 更新角色（管理员）
- DELETE /roles/{roleId}               — 软删除角色（管理员）
- POST   /roles/{roleId}/permissions   — 分配权限给角色（管理员）
- GET    /roles/{roleId}/permissions   — 获取角色的权限列表

⚠️ 重要：FastAPI 按注册顺序匹配路由。
必须将所有静态路径放在参数化路径（/{role_id}）之前。

架构说明：
- 所有业务逻辑委托给 RoleService 层处理
- 本 Router 层仅负责：参数提取、权限校验、调用 Service、组装 Result 响应
- 错误处理统一捕获 BusinessException 并转换为 Result.error 响应
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException, ForbiddenException
from apps.user_auth.schemas.role import (
    RoleCreateDTO,
    RoleUpdateDTO,
    RolePermissionAssignDTO,
)
from apps.user_auth.services.role_service import RoleService

router = APIRouter(tags=["Role"])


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
# 静态路径路由 — 必须在参数化路径 ({role_id}) 之前注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /roles/page — 分页查询角色
# 对应 Java: RoleController.page(RoleQueryDTO)
# ---------------------------------------------------------------------------

@router.get("/page")
async def page_roles(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页数量"),
    role_name: Optional[str] = Query(None, description="角色名称模糊搜索"),
    role_code: Optional[str] = Query(None, description="角色编码模糊搜索"),
    status: Optional[int] = Query(None, description="状态筛选"),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    分页查询角色列表（仅管理员）

    支持角色名称、角色编码模糊搜索和状态筛选。
    返回数据中附带每个角色的用户数量统计。

    Args:
        current: 当前页码
        size: 每页数量
        role_name: 角色名称模糊搜索
        role_code: 角色编码模糊搜索
        status: 状态筛选
        current_user: 当前登录用户上下文

    Returns:
        Result: 分页角色数据
    """
    await _require_admin(current_user)

    try:
        page_result = await RoleService.page_roles(
            current=current,
            size=size,
            role_name=role_name,
            role_code=role_code,
            status=status,
        )
        return Result.success(data=page_result.model_dump()).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# GET /roles/all — 获取所有活跃角色
# 对应 Java: RoleController.all()
# ---------------------------------------------------------------------------

@router.get("/all")
async def get_all_roles(
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取所有活跃角色（不分页）

    仅返回 status=1 且未删除的角色，按排序号升序排列。

    Args:
        current_user: 当前登录用户上下文

    Returns:
        Result: 角色列表
    """
    try:
        records = await RoleService.get_all_roles()
        return Result.success(data=records).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# GET /roles/list — 简单角色列表（下拉选择用）
# 对应 Java: RoleController.list()
# ---------------------------------------------------------------------------

@router.get("/list")
async def list_roles(
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取角色简单列表（不分页，用于下拉选择框）

    返回所有未删除角色的 id、role_name、role_code，
    按排序号升序排列。前端用于角色选择下拉框。

    Args:
        current_user: 当前登录用户上下文

    Returns:
        Result: 角色简要列表 [{id, role_name, role_code}, ...]
    """
    try:
        records = await RoleService.list_roles()
        return Result.success(data=records).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# POST /roles — 创建角色
# 对应 Java: RoleController.create(RoleCreateDTO)
# ---------------------------------------------------------------------------

@router.post("")
async def create_role(
    dto: RoleCreateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    创建新角色（仅管理员）

    检查角色编码唯一性后创建。

    Args:
        dto: 角色创建请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 新创建的角色信息
    """
    await _require_admin(current_user)

    try:
        role_data = await RoleService.create_role(dto)
        logger.info(
            f"管理员 {current_user.user_id} 创建了角色 "
            f"'{dto.role_code}' (ID={role_data['id']})"
        )
        return Result.success(message="角色创建成功", data=role_data).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ===========================================================================
# 参数化路径路由 ({role_id}) — 必须在静态路径之后注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /roles/{roleId} — 获取角色详情
# 对应 Java: RoleController.getById(roleId)
# ---------------------------------------------------------------------------

@router.get("/{role_id}")
async def get_role_detail(
    role_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取单个角色详情

    返回角色的完整信息，包括关联的权限列表。

    Args:
        role_id: 角色ID（路径参数）
        current_user: 当前登录用户上下文

    Returns:
        Result: 角色详情（含 permissions 字段）
    """
    try:
        record = await RoleService.get_role_detail(role_id)
        return Result.success(data=record).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# PUT /roles/{roleId} — 更新角色
# 对应 Java: RoleController.update(roleId, RoleUpdateDTO)
# ---------------------------------------------------------------------------

@router.put("/{role_id}")
async def update_role(
    role_id: int,
    dto: RoleUpdateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    更新角色信息（仅管理员）

    仅更新传入的非空字段。

    Args:
        role_id: 角色ID
        dto: 角色更新请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 更新后的角色信息
    """
    await _require_admin(current_user)

    try:
        role_data = await RoleService.update_role(role_id, dto)
        logger.info(f"管理员 {current_user.user_id} 更新了角色 {role_id}")
        return Result.success(message="角色更新成功", data=role_data).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# DELETE /roles/{roleId} — 软删除角色
# 对应 Java: RoleController.delete(roleId)
# ---------------------------------------------------------------------------

@router.delete("/{role_id}")
async def delete_role(
    role_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    软删除角色（仅管理员）

    删除角色时会同时清理该角色的用户分配记录和权限分配记录。

    Args:
        role_id: 要删除的角色ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 删除结果
    """
    await _require_admin(current_user)

    try:
        await RoleService.delete_role(role_id)
        logger.info(f"管理员 {current_user.user_id} 删除了角色 {role_id}")
        return Result.success(message="角色删除成功").model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# POST /roles/{roleId}/permissions — 分配角色权限
# 对应 Java: RoleController.assignPermissions(roleId, RolePermissionAssignDTO)
# ---------------------------------------------------------------------------

@router.post("/{role_id}/permissions")
async def assign_permissions_to_role(
    role_id: int,
    dto: RolePermissionAssignDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    为角色分配权限（仅管理员）

    采用全量替换策略：先移除角色的所有现有权限，再设置新权限。
    会校验传入的 permission_ids 是否全部有效。

    Args:
        role_id: 目标角色ID
        dto: 权限分配请求体（包含 permission_ids 列表）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分配结果
    """
    await _require_admin(current_user)

    try:
        await RoleService.assign_permissions(role_id, dto.permission_ids)
        logger.info(
            f"管理员 {current_user.user_id} 为角色 {role_id} "
            f"分配了权限 {dto.permission_ids}"
        )
        return Result.success(message="权限分配成功").model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# GET /roles/{roleId}/permissions — 获取角色权限
# 对应 Java: RoleController.getPermissions(roleId)
# ---------------------------------------------------------------------------

@router.get("/{role_id}/permissions")
async def get_role_permissions(
    role_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取角色拥有的权限列表

    Args:
        role_id: 角色ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 权限详情列表
    """
    try:
        perm_list = await RoleService.get_role_permissions(role_id)
        return Result.success(data=perm_list).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()
