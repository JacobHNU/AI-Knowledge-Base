"""系统设置 REST API 路由 - 与 Java SettingsController 完全对应。

提供系统设置的分类展示、批量更新和系统状态监控接口：
  - GET  /config/settings            获取分组设置（basic/security/storage/notification/ai + status）
  - PUT  /config/settings            按分组批量更新设置
  - GET  /config/settings/status     获取系统运行状态
  - POST /config/settings/cache/clear 清除设置缓存
  - POST /config/settings/backup     创建设置备份

对应 Java 类: com.knowledge.base.foundation.controller.SettingsController
"""
from fastapi import APIRouter, Depends
from loguru import logger

from common.deps import get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.settings import SettingsDTO, SettingsVO
from apps.foundation.services.settings_service import SettingsService

router = APIRouter()

# 可复用的认证依赖
_CurrentUser = Depends(get_current_user)


@router.get("")
async def get_settings(
    user: UserContext = _CurrentUser,
):
    """获取系统设置，按五大分类分组展示（含系统状态）。

    对应 Java 接口: GET /config/settings

    Args:
        user: 当前登录用户上下文

    Returns:
        SettingsVO: 分组设置 + 系统状态
    """
    logger.info(f"[设置路由] 获取系统设置, user_id={user.user_id}")
    settings = await SettingsService.get_settings()
    # settings 已经是 {basic, security, storage, notification, ai, status} 格式
    vo = SettingsVO(**settings)
    logger.info("[设置路由] 获取系统设置完成")
    return Result.success(data=vo.model_dump())


@router.put("")
async def update_settings(
    dto: SettingsDTO,
    user: UserContext = _CurrentUser,
):
    """按分组批量更新系统设置。

    对应 Java 接口: PUT /config/settings

    Args:
        dto: 批量更新请求体，包含 section 和 settings 键值对
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(
        f"[设置路由] 批量更新设置: section={dto.section}, "
        f"字段数={len(dto.settings)}, user_id={user.user_id}"
    )
    await SettingsService.update_settings(dto.section, dto.settings)
    logger.info(f"[设置路由] 批量更新设置完成: section={dto.section}")
    return Result.success(message="设置更新成功")


@router.get("/status")
async def get_system_status(
    user: UserContext = _CurrentUser,
):
    """获取系统运行状态信息。

    对应 Java 接口: GET /config/settings/status

    Args:
        user: 当前登录用户上下文

    Returns:
        SystemStatusVO: 系统状态信息
    """
    logger.info(f"[设置路由] 获取系统状态, user_id={user.user_id}")
    status = await SettingsService.get_system_status()
    logger.info("[设置路由] 获取系统状态完成")
    return Result.success(data=status.model_dump())


@router.post("/cache/clear")
async def clear_cache(
    user: UserContext = _CurrentUser,
):
    """清除系统设置的 Redis 缓存。

    对应 Java 接口: POST /config/settings/cache/clear

    Args:
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[设置路由] 清除设置缓存, user_id={user.user_id}")
    await SettingsService.clear_cache()
    logger.info("[设置路由] 设置缓存已清除")
    return Result.success(message="缓存已清除")


@router.post("/backup")
async def create_backup(
    user: UserContext = _CurrentUser,
):
    """创建设置备份。

    对应 Java 接口: POST /config/settings/backup

    Args:
        user: 当前登录用户上下文

    Returns:
        包含备份时间和数据的结果对象
    """
    logger.info(f"[设置路由] 创建设置备份, user_id={user.user_id}")
    data = await SettingsService.create_backup()
    logger.info(f"[设置路由] 设置备份创建成功: time={data['backupTime']}")
    return Result.success(data=data, message="备份创建成功")
