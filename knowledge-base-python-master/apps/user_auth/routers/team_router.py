"""
团队管理路由模块 (Team Router)

对应 Java 项目中的 TeamController，提供以下 REST 端点：

静态路径（必须在参数化路径之前注册）：
- POST   /teams                — 创建新团队（管理员）
- POST   /teams/page           — 分页查询团队列表
- GET    /teams/tree           — 获取团队树形结构

参数化路径：
- GET    /teams/{teamId}               — 获取团队详情（含成员列表）
- PUT    /teams/{teamId}               — 更新团队信息（管理员）
- DELETE /teams/{teamId}               — 软删除团队（管理员）
- POST   /teams/{teamId}/members       — 添加团队成员（管理员）
- GET    /teams/{teamId}/members       — 获取团队成员列表
- DELETE /teams/{teamId}/members/{userId} — 移除团队成员（管理员）

团队编码（team_code）支持点号分隔的层级结构：
  例如 "group1.sub1" 表示 sub1 是 group1 的子团队。

⚠️ 重要：FastAPI 按注册顺序匹配路由。
必须将所有静态路径放在参数化路径（/{team_id}）之前。

本模块为「薄路由层」，仅负责：
  - 参数提取与校验
  - 权限检查（_require_admin）
  - 调用 TeamService 业务方法
  - 组装 Result 响应
"""

from fastapi import APIRouter, Depends
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import ForbiddenException
from common.operation_log import operation_log
from apps.user_auth.services.user_service import UserService
from apps.user_auth.services.team_service import TeamService
from apps.user_auth.schemas.team import (
    TeamCreateDTO,
    TeamUpdateDTO,
    TeamQueryDTO,
    TeamMemberAddDTO,
)

router = APIRouter(tags=["Team"])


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
# 静态路径路由 — 必须在参数化路径 ({team_id}) 之前注册
# ===========================================================================


# ---------------------------------------------------------------------------
# POST /teams — 创建团队
# 对应 Java: TeamController.create(TeamCreateDTO)
# ---------------------------------------------------------------------------

@router.post("")
@operation_log(module="团队管理", operation="创建团队", description="创建新团队")
async def create_team(
    dto: TeamCreateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    创建新团队（仅管理员）

    创建者自动成为团队的 owner 成员。

    Args:
        dto: 团队创建请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 新创建的团队信息
    """
    await _require_admin(current_user)

    result = await TeamService.create_team(dto, current_user.user_id)
    if result is None:
        return Result.error(
            code=ResultCode.USER_ALREADY_EXIST,
            message="团队代码已存在",
        ).model_dump()

    return Result.success(message="团队创建成功", data=result).model_dump()


# ---------------------------------------------------------------------------
# POST /teams/page — 分页查询团队
# 对应 Java: TeamController.page(TeamQueryDTO)  @PostMapping("/page")
# ---------------------------------------------------------------------------

@router.post("/page")
async def page_teams(
    dto: TeamQueryDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    分页查询团队列表

    支持团队名称模糊搜索和状态筛选。
    返回数据中包含 owner 用户基本信息。

    Args:
        dto: 分页查询请求体（含 current, size, team_name, status）
        current_user: 当前登录用户上下文

    Returns:
        Result: 分页团队数据
    """
    page_result = await TeamService.page_teams(
        current=dto.current,
        size=dto.size,
        team_name=dto.team_name,
        status=dto.status,
    )
    return Result.success(data=page_result.model_dump()).model_dump()


# ---------------------------------------------------------------------------
# GET /teams/tree — 获取团队树
# 对应 Java: TeamController.tree()
# ---------------------------------------------------------------------------

@router.get("/tree")
async def get_team_tree() -> Result:
    """
    获取团队树形结构（公开接口，无需登录）

    通过 team_code 中的点号（.）判断层级关系。
    例如编码为 "group1.sub1.leaf" 的团队，其父团队编码为 "group1.sub1"。

    对应 Java: TeamController.tree()，Spring Security 中配置为 permitAll。

    Returns:
        Result: 树形团队结构
    """
    tree = await TeamService.get_team_tree()
    return Result.success(data=tree).model_dump()


# ===========================================================================
# 参数化路径路由 ({team_id}) — 必须在静态路径之后注册
# ===========================================================================


# ---------------------------------------------------------------------------
# GET /teams/{teamId} — 获取团队详情
# 对应 Java: TeamController.getById(teamId)
# ---------------------------------------------------------------------------

@router.get("/{team_id}")
async def get_team_detail(
    team_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取团队详情（含成员列表）

    返回团队的完整信息和所有当前成员的基本资料。

    Args:
        team_id: 团队ID（路径参数）
        current_user: 当前登录用户上下文

    Returns:
        Result: 团队详情字典（含 members 字段）
    """
    team_dict = await TeamService.get_team_detail(team_id)
    if team_dict is None:
        return Result.error(
            code=ResultCode.NOT_FOUND,
            message="团队不存在",
        ).model_dump()

    return Result.success(data=team_dict).model_dump()


# ---------------------------------------------------------------------------
# PUT /teams/{teamId} — 更新团队
# 对应 Java: TeamController.update(teamId, TeamUpdateDTO)
# ---------------------------------------------------------------------------

@router.put("/{team_id}")
@operation_log(module="团队管理", operation="更新团队", description="更新团队信息")
async def update_team(
    team_id: int,
    dto: TeamUpdateDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    更新团队信息（仅管理员）

    仅更新传入的非空字段。

    Args:
        team_id: 团队ID
        dto: 团队更新请求体
        current_user: 当前登录用户上下文

    Returns:
        Result: 更新后的团队信息
    """
    await _require_admin(current_user)

    result = await TeamService.update_team(team_id, dto)
    if result is None:
        return Result.error(
            code=ResultCode.NOT_FOUND,
            message="团队不存在",
        ).model_dump()

    return Result.success(message="团队更新成功", data=result).model_dump()


# ---------------------------------------------------------------------------
# DELETE /teams/{teamId} — 软删除团队
# 对应 Java: TeamController.delete(teamId)
# ---------------------------------------------------------------------------

@router.delete("/{team_id}")
@operation_log(module="团队管理", operation="删除团队", description="删除团队")
async def delete_team(
    team_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    软删除团队（仅管理员）

    同时清理团队成员记录。

    Args:
        team_id: 要删除的团队ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 删除结果
    """
    await _require_admin(current_user)

    success = await TeamService.delete_team(team_id)
    if not success:
        return Result.error(
            code=ResultCode.NOT_FOUND,
            message="团队不存在",
        ).model_dump()

    return Result.success(message="团队删除成功").model_dump()


# ---------------------------------------------------------------------------
# POST /teams/{teamId}/members — 添加团队成员
# 对应 Java: TeamController.addMembers(teamId, TeamMemberAddDTO)
# ---------------------------------------------------------------------------

@router.post("/{team_id}/members")
@operation_log(module="团队管理", operation="添加成员", description="添加团队成员")
async def add_team_members(
    team_id: int,
    dto: TeamMemberAddDTO,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    添加团队成员（仅管理员）

    可以一次添加多个用户。已存在的成员会被跳过（不报错）。

    Args:
        team_id: 团队ID
        dto: 成员添加请求体（包含 user_ids 列表）
        current_user: 当前登录用户上下文

    Returns:
        Result: 添加结果（含 added、skipped、total 统计）
    """
    await _require_admin(current_user)

    result = await TeamService.add_members(team_id, dto.user_ids)
    if result is None:
        return Result.error(
            code=ResultCode.PARAM_ERROR,
            message="团队不存在",
        ).model_dump()

    added = result["added"]
    skipped = result["skipped"]
    message = f"成功添加 {added} 名成员"
    if skipped:
        message += f"，{skipped} 名已存在跳过"

    return Result.success(message=message, data=result).model_dump()


# ---------------------------------------------------------------------------
# GET /teams/{teamId}/members — 获取团队成员
# 对应 Java: TeamController.getMembers(teamId)
# ---------------------------------------------------------------------------

@router.get("/{team_id}/members")
async def get_team_members(
    team_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取团队所有成员列表

    返回成员在团队中的角色和用户基本资料。
    按角色优先级（owner > admin > member）和加入时间排序。

    Args:
        team_id: 团队ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 成员列表
    """
    members = await TeamService.get_members(team_id)
    if members is None:
        return Result.error(
            code=ResultCode.NOT_FOUND,
            message="团队不存在",
        ).model_dump()

    return Result.success(data=members).model_dump()


# ---------------------------------------------------------------------------
# DELETE /teams/{teamId}/members/{userId} — 移除团队成员
# 对应 Java: TeamController.removeMember(teamId, userId)
# ---------------------------------------------------------------------------

@router.delete("/{team_id}/members/{user_id}")
@operation_log(module="团队管理", operation="移除成员", description="移除团队成员")
async def remove_team_member(
    team_id: int,
    user_id: int,
    current_user: UserContext = Depends(get_current_user),
) -> Result:
    """
    移除团队成员（仅管理员）

    不能移除团队负责人。

    Args:
        team_id: 团队ID
        user_id: 要移除的用户ID
        current_user: 当前登录用户上下文

    Returns:
        Result: 移除结果
    """
    await _require_admin(current_user)

    error_msg = await TeamService.remove_member(team_id, user_id)
    if error_msg:
        code = ResultCode.NOT_FOUND if "不存在" in error_msg else ResultCode.PARAM_ERROR
        return Result.error(code=code, message=error_msg).model_dump()

    return Result.success(message="成员移除成功").model_dump()
