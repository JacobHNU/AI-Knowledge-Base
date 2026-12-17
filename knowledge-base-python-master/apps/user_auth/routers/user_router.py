"""
用户管理路由模块 (User Router)

对应 Java 项目中的 UserController，提供以下 REST 端点：

静态路径（必须在参数化路径之前注册）：
- POST   /users                    — 创建用户（管理员）
- GET    /users/page               — 分页查询用户列表（管理员）
- GET    /users/me/stats           — 获取当前用户统计信息
- PUT    /users/password/change    — 修改自己的密码

参数化路径：
- GET    /users/{userId}                   — 获取用户详情
- PUT    /users/{userId}                   — 更新用户信息
- DELETE /users/{userId}                   — 软删除用户（管理员）
- PUT    /users/{userId}/password/reset    — 重置用户密码（管理员）
- POST   /users/{userId}/roles             — 分配角色（管理员）
- GET    /users/{userId}/roles             — 获取用户的角色列表
- POST   /users/{userId}/permissions        — 分配直接权限（管理员）
- GET    /users/{userId}/permissions        — 获取用户的所有权限代码

⚠️ 重要：FastAPI 按注册顺序匹配路由。
必须将所有静态路径放在参数化路径（/{user_id}）之前，否则
"/page"、"/me/stats" 等会被当作 user_id 参数值。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, PageResult, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException, ForbiddenException
from apps.user_auth.services.user_service import UserService
from apps.user_auth.schemas.user import (
    UserCreateDTO,
    UserUpdateDTO,
    UserQueryDTO,
    UserRoleAssignDTO,
    UserPermissionAssignDTO,
)
from apps.user_auth.schemas.auth import ChangePasswordDTO

router = APIRouter(tags=["User"])


# ===========================================================================
# 辅助函数 (Helpers)
# ===========================================================================

async def _require_admin(u: UserContext):
    """
    管理员权限校验（基于 RBAC 角色检查）

    检查当前登录用户是否拥有 admin 角色（role_code == "admin"）。
    非管理员用户访问受保护接口时抛出 ForbiddenException。

    Args:
        u: 当前登录用户上下文

    Raises:
        ForbiddenException: 用户不存在或非管理员时抛出
    """
    db_user = await UserService.get_user_by_id(u.user_id)
    if db_user is None:
        logger.warning(f"权限校验失败：用户 ID={u.user_id} 不存在")
        raise ForbiddenException("用户不存在")
    roles = await UserService.get_user_roles(u.user_id)
    is_admin = any(r.role_code in ("ROLE_ADMIN", "ROLE_SUPER_ADMIN") for r in roles)
    if not is_admin:
        logger.warning(
            f"权限拒绝：用户 ID={u.user_id} 尝试管理员操作，但角色不含admin"
        )
        raise ForbiddenException("仅管理员可执行此操作")


# ===========================================================================
# 静态路径路由 — 必须在参数化路径 ({user_id}) 之前注册
# ===========================================================================


# ---------------------------------------------------------------------------
# POST /users — 创建用户
# 对应 Java: UserController.create(UserCreateDTO)
# ---------------------------------------------------------------------------

@router.post("")
async def create_user(
    dto: UserCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """
    创建新用户（仅管理员）

    Args:
        dto: 用户创建请求体
        user: 当前登录用户上下文（由依赖注入）

    Returns:
        Result: 成功返回新用户信息，失败返回错误
    """
    # 管理员权限校验
    await _require_admin(user)

    try:
        new_user = await UserService.create_user(dto)
        user_info = await UserService.get_user_detail(new_user.id)
    except BusinessException as e:
        logger.warning(f"创建用户失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(f"管理员 {user.user_id} 创建了用户 '{new_user.username}' (ID={new_user.id})")
    return Result.success(message="用户创建成功", data=user_info).model_dump()


# ---------------------------------------------------------------------------
# GET /users/page — 分页查询用户
# 对应 Java: UserController.page(UserQueryDTO)
# ---------------------------------------------------------------------------

@router.get("/page")
async def page_users(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=10000, description="每页数量"),
    username: Optional[str] = Query(None, description="用户名模糊搜索"),
    email: Optional[str] = Query(None, description="邮箱模糊搜索"),
    status: Optional[int] = Query(None, description="状态筛选"),
    sort_field: Optional[str] = Query(None, description="排序字段"),
    sort_order: Optional[str] = Query(None, description="排序方向"),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    分页查询用户列表（仅管理员）

    支持用户名、邮箱模糊搜索，状态精确筛选。

    Args:
        current: 当前页码（从 1 开始）
        size: 每页数量（1-100）
        username: 用户名模糊搜索（可选）
        email: 邮箱模糊搜索（可选）
        status: 状态筛选（可选）
        sort_field: 排序字段名（可选）
        sort_order: 排序方向 asc/desc（可选）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分页用户数据
    """
    # 管理员权限校验
    await _require_admin(current_user)

    # 构建查询条件
    query = UserQueryDTO(
        current=current,
        size=size,
        username=username,
        email=email,
        status=status,
        sort_field=sort_field,
        sort_order=sort_order,
    )

    page_result = await UserService.page_users(query)
    return Result.success(data=page_result.model_dump()).model_dump()


# ---------------------------------------------------------------------------
# GET /users/me/stats — 当前用户统计
# 对应 Java: UserController.myStats()
# ---------------------------------------------------------------------------

@router.get("/me/stats")
async def get_my_stats(
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取当前登录用户的统计信息

    包括团队数量、角色数量、直接权限数量、最后登录时间等。

    Args:
        current_user: 当前登录用户上下文

    Returns:
        Result: 用户统计数据字典
    """
    stats = await UserService.get_user_stats(current_user.user_id)
    logger.debug(f"用户 {current_user.user_id} 查看个人统计")
    return Result.success(data=stats).model_dump()


# ---------------------------------------------------------------------------
# PUT /users/password/change — 修改密码
# 对应 Java: UserController.changePassword() - @RequestParam query parameters
# ---------------------------------------------------------------------------

@router.put("/password/change")
async def change_own_password(
    oldPassword: str = Query(..., description="旧密码"),
    newPassword: str = Query(..., min_length=6, description="新密码"),
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    修改自己的密码

    匹配 Java @PutMapping("/password/change") 使用 @RequestParam。
    需要提供原密码和新密码作为查询参数。

    Args:
        oldPassword: 当前（旧）密码
        newPassword: 新密码
        current_user: 当前登录用户上下文

    Returns:
        Result: 修改结果
    """
    old_password = oldPassword
    new_password = newPassword

    # 参数非空校验
    if not old_password or not new_password:
        logger.warning(f"用户 {current_user.user_id} 修改密码失败：参数为空")
        return Result.error(
            code=ResultCode.PARAM_MISSING,
            message="旧密码和新密码不能为空",
        ).model_dump()

    try:
        await UserService.change_password(current_user.user_id, old_password, new_password)
    except BusinessException as e:
        logger.warning(f"用户 {current_user.user_id} 修改密码失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success(message="密码修改成功").model_dump()


# ===========================================================================
# 参数化路径路由 ({user_id}) — 必须在静态路径之后注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /users/{userId} — 获取用户详情
# 对应 Java: UserController.getById(userId)
# ---------------------------------------------------------------------------

@router.get("/{user_id}")
async def get_user_detail(
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取指定用户的详细信息（含角色和权限）

    Args:
        user_id: 用户ID（路径参数）
        current_user: 当前登录用户上下文

    Returns:
        Result: 完整的用户信息（含 roles 和 permissions）
    """
    try:
        detail = await UserService.get_user_detail(user_id)
    except BusinessException as e:
        logger.warning(f"查询用户详情失败：ID={user_id} 不存在")
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success(data=detail).model_dump()


# ---------------------------------------------------------------------------
# PUT /users — 更新用户信息（Java 兼容：ID 在请求体中）
# 对应 Java: UserController.update(UserDTO) with @PutMapping (no path param)
# ---------------------------------------------------------------------------

@router.put("")
async def update_user_by_body(
    dto: UserUpdateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    更新用户信息（Java 兼容：用户 ID 来自请求体 id 字段）

    对应 Java PUT /users，UserController.update(UserDTO)。
    与 PUT /{user_id} 功能相同，但 user_id 从请求体的 id 字段获取。

    Args:
        dto: 用户更新请求体（必须包含 id 字段）
        current_user: 当前登录用户上下文

    Returns:
        Result: 更新后的用户信息
    """
    if dto.id is None:
        return Result.error(code=ResultCode.PARAM_ERROR, message="请求体中缺少 id 字段").model_dump()
    return await _update_user_impl(dto.id, dto, current_user)


async def _update_user_impl(
    user_id: int,
    dto: UserUpdateDTO,
    current_user: UserContext,
) -> Result:
    """用户更新的核心实现，供 PUT / 和 PUT /{user_id} 共用。"""
    db_user = await UserService.get_user_by_id(current_user.user_id)
    if db_user is None:
        raise ForbiddenException("用户不存在")
    roles = await UserService.get_user_roles(current_user.user_id)
    is_admin = any(r.role_code in ("ROLE_ADMIN", "ROLE_SUPER_ADMIN") for r in roles)
    if not is_admin and current_user.user_id != user_id:
        logger.warning(
            f"权限拒绝：用户 {current_user.user_id} 尝试修改用户 {user_id} 的信息"
        )
        raise ForbiddenException("无权修改他人信息")

    try:
        updated_user = await UserService.update_user(user_id, dto)
        user_info = await UserService.get_user_detail(updated_user.id)
    except BusinessException as e:
        logger.warning(f"更新用户 {user_id} 失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(f"用户 {user_id} 信息已更新（操作者：{current_user.user_id}）")
    return Result.success(message="用户更新成功", data=user_info).model_dump()


# ---------------------------------------------------------------------------
# PUT /users/{userId} — 更新用户信息
# 对应 Java: UserController.update(userId, UserUpdateDTO)
# ---------------------------------------------------------------------------

@router.put("/{user_id}")
async def update_user(
    user_id: int,
    dto: UserUpdateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    更新用户信息

    仅管理员或用户本人可以更新。非管理员只能修改自己的信息。

    Args:
        user_id: 要更新的用户ID
        dto: 用户更新请求体（仅更新传入的非空字段）
        current_user: 当前登录用户上下文

    Returns:
        Result: 更新后的用户信息

    Raises:
        ForbiddenException: 非管理员且非本人操作时抛出
    """
    return await _update_user_impl(user_id, dto, current_user)


# ---------------------------------------------------------------------------
# DELETE /users/{userId} — 软删除用户
# 对应 Java: UserController.delete(userId)
# ---------------------------------------------------------------------------

@router.delete("/{user_id}")
async def delete_user(
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    软删除用户（仅管理员）

    不能删除自己的账号。

    Args:
        user_id: 要删除的用户ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 删除结果
    """
    # 管理员权限校验
    await _require_admin(current_user)

    # 不能删除自己
    if user_id == current_user.user_id:
        logger.warning(f"管理员 {current_user.user_id} 尝试删除自己，已拒绝")
        return Result.error(
            code=ResultCode.PARAM_ERROR,
            message="不能删除自己",
        ).model_dump()

    try:
        await UserService.delete_user(user_id)
    except BusinessException as e:
        logger.warning(f"删除用户 {user_id} 失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(f"管理员 {current_user.user_id} 删除了用户 {user_id}")
    return Result.success(message="用户删除成功").model_dump()


# ---------------------------------------------------------------------------
# PUT /users/{userId}/password/reset — 重置用户密码
# 对应 Java: UserController.resetPassword(userId)
# ---------------------------------------------------------------------------

@router.put("/{user_id}/password/reset")
async def reset_user_password(
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    重置用户密码为默认密码（仅管理员）

    重置后的密码为系统配置的默认密码 Constants.DEFAULT_PASSWORD。

    Args:
        user_id: 要重置密码的用户ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 重置结果，包含新的默认密码
    """
    # 管理员权限校验
    await _require_admin(current_user)

    try:
        default_pw = await UserService.admin_reset_password(user_id)
    except BusinessException as e:
        logger.warning(f"重置密码失败：用户 ID={user_id} 不存在")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(
        f"管理员 {current_user.user_id} 重置了用户 {user_id} 的密码为默认密码"
    )
    return Result.success(
        message=f"密码已重置为: {default_pw}",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /users/{userId}/roles — 分配用户角色
# 对应 Java: UserController.assignRoles(userId, UserRoleAssignDTO)
# ---------------------------------------------------------------------------

@router.post("/{user_id}/roles")
async def assign_roles_to_user(
    user_id: int,
    dto: UserRoleAssignDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    为用户分配角色（仅管理员）

    采用全量替换策略：先移除现有角色，再设置新角色。
    会校验传入的 role_ids 是否全部有效。

    Args:
        user_id: 目标用户ID
        dto: 角色分配请求体（包含 role_ids 列表）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分配结果
    """
    # 管理员权限校验
    await _require_admin(current_user)

    try:
        await UserService.assign_roles(user_id, dto.role_ids)
    except BusinessException as e:
        logger.warning(f"分配角色失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(
        f"管理员 {current_user.user_id} 为用户 {user_id} 分配角色 {dto.role_ids}"
    )
    return Result.success(message="角色分配成功").model_dump()


# ---------------------------------------------------------------------------
# GET /users/{userId}/roles — 获取用户角色
# 对应 Java: UserController.getRoles(userId)
# ---------------------------------------------------------------------------

@router.get("/{user_id}/roles")
async def get_user_roles(
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取用户拥有的角色列表

    Args:
        user_id: 用户ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 角色列表（含 id、role_name、role_code 等字段）
    """
    roles = await UserService.get_user_roles(user_id)
    role_list = [
        {
            "id": r.id,
            "role_name": r.role_name,
            "role_code": r.role_code,
            "description": r.description,
            "sort": r.sort,
            "status": r.status,
        }
        for r in roles
    ]
    return Result.success(data=role_list).model_dump()


# ---------------------------------------------------------------------------
# POST /users/{userId}/permissions — 分配直接权限
# 对应 Java: UserController.assignPermissions(userId, UserPermissionAssignDTO)
# ---------------------------------------------------------------------------

@router.post("/{user_id}/permissions")
async def assign_permissions_to_user(
    user_id: int,
    dto: UserPermissionAssignDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    为用户分配直接权限（仅管理员）

    注意：直接权限独立于角色权限，用户最终权限为两者并集。

    Args:
        user_id: 目标用户ID
        dto: 权限分配请求体（包含 permission_ids 列表）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分配结果
    """
    # 管理员权限校验
    await _require_admin(current_user)

    try:
        await UserService.assign_permissions(user_id, dto.permission_ids)
    except BusinessException as e:
        logger.warning(f"分配权限失败：{e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(
        f"管理员 {current_user.user_id} 为用户 {user_id} 分配直接权限 {dto.permission_ids}"
    )
    return Result.success(message="权限分配成功").model_dump()


# ---------------------------------------------------------------------------
# GET /users/{userId}/permissions — 获取用户所有权限
# 对应 Java: UserController.getPermissions(userId)
# ---------------------------------------------------------------------------

@router.get("/{user_id}/permissions")
async def get_user_permissions(
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取用户的所有权限编码（角色权限 + 直接权限）

    返回权限的详细信息，并标注来源（"direct" 直接授予 或 "role" 角色继承）。

    Args:
        user_id: 用户ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 权限详情列表，每项含 permission_name、permission_code、source 等
    """
    perm_list = await UserService.get_user_permissions_with_details(user_id)
    return Result.success(data=perm_list).model_dump()
