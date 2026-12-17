"""系统配置 REST API 路由 - 与 Java SystemConfigController 完全对应。

提供系统配置键值对的 CRUD 接口，支持公有/私有配置的区分管理。
系统配置通过 Redis 缓存加速读取，更新时自动同步缓存。
"""
from fastapi import APIRouter, Depends
from loguru import logger

from common.deps import get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.system_config import SystemConfigCreateDTO, SystemConfigUpdateDTO
from apps.foundation.services.system_config_service import SystemConfigService

router = APIRouter()

# 可复用的认证依赖
_CurrentUser = Depends(get_current_user)


# ============================================================
# 查询类接口 - 静态路径优先于参数化路径
# ============================================================

@router.get("")
async def list_configs(
    user: UserContext = _CurrentUser,
):
    """获取所有系统配置项列表。

    返回所有未被软删除的配置项，按分类和键名排序。

    Args:
        user: 当前登录用户上下文

    Returns:
        所有系统配置项的列表
    """
    logger.info(f"[系统配置路由] 查询所有配置, user_id={user.user_id}")
    configs = await SystemConfigService.list_all()
    logger.info(f"[系统配置路由] 查询所有配置完成, 数量={len(configs)}")
    return Result.success(data=configs)


@router.get("/public")
async def list_public_configs():
    """获取所有公开的系统配置项（无需登录）。

    仅返回 is_public=1 的配置项，用于前端无需登录即可获取的公共配置。
    对应 Java SystemConfigController，Spring Security 中配置为 permitAll。

    Returns:
        公开配置项列表
    """
    logger.info("[系统配置路由] 查询公开配置")
    configs = await SystemConfigService.list_public()
    logger.info(f"[系统配置路由] 查询公开配置完成, 数量={len(configs)}")
    return Result.success(data=configs)


@router.get("/{key}")
async def get_config_by_key(
    key: str,
    user: UserContext = _CurrentUser,
):
    """根据配置键名获取单个系统配置。

    优先从 Redis 缓存中读取，缓存未命中时回源数据库查询。

    Args:
        key: 配置键名，如 'system.name'
        user: 当前登录用户上下文

    Returns:
        配置项详情，不存在时返回错误信息
    """
    logger.info(f"[系统配置路由] 根据键名查询配置: key={key}")
    config = await SystemConfigService.get_by_key(key)
    if not config:
        logger.warning(f"[系统配置路由] 配置不存在: key={key}")
        return Result.error(message=f"配置 '{key}' 不存在")
    return Result.success(data=config)


# ============================================================
# 创建与更新
# ============================================================

@router.post("")
async def create_config(
    dto: SystemConfigCreateDTO,
    user: UserContext = _CurrentUser,
):
    """创建新的系统配置项。

    创建成功后自动同步到 Redis 缓存。

    Args:
        dto: 系统配置创建请求体，包含 config_key、config_value、config_type 等
        user: 当前登录用户上下文

    Returns:
        创建成功的配置项数据
    """
    logger.info(f"[系统配置路由] 创建配置: key={dto.config_key}, type={dto.config_type}, user_id={user.user_id}")
    data = await SystemConfigService.create(dto)
    logger.info(f"[系统配置路由] 配置创建成功: key={dto.config_key}")
    return Result.success(data=data, message="创建成功")


@router.put("/{config_id}")
async def update_config(
    config_id: int,
    dto: SystemConfigUpdateDTO,
    user: UserContext = _CurrentUser,
):
    """更新已有系统配置项。

    更新成功后自动同步到 Redis 缓存。如果更新了 config_key，会自动清理旧缓存。

    Args:
        config_id: 要更新的配置记录 ID
        dto: 系统配置更新请求体，所有字段均为可选
        user: 当前登录用户上下文

    Returns:
        更新后的配置项数据
    """
    logger.info(f"[系统配置路由] 更新配置: id={config_id}, user_id={user.user_id}")
    data = await SystemConfigService.update(config_id, dto)
    logger.info(f"[系统配置路由] 配置更新成功: id={config_id}")
    return Result.success(data=data, message="更新成功")


# ============================================================
# 删除
# ============================================================

@router.delete("/{config_id}")
async def delete_config(
    config_id: int,
    user: UserContext = _CurrentUser,
):
    """软删除系统配置项。

    删除后自动从 Redis 缓存中移除该配置项。

    Args:
        config_id: 要删除的配置记录 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[系统配置路由] 删除配置: id={config_id}, user_id={user.user_id}")
    await SystemConfigService.delete(config_id)
    logger.info(f"[系统配置路由] 配置删除成功: id={config_id}")
    return Result.success(message="删除成功")
