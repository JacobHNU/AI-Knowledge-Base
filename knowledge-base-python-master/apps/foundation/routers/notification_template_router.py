"""通知模板 REST API 路由 - 与 Java NotificationTemplateController 完全对应。

提供通知模板的完整 CRUD 接口：
  - GET  /notifications/templates        分页查询模板列表
  - GET  /notifications/templates/active 获取所有启用模板
  - GET  /notifications/templates/{id}   获取模板详情
  - POST /notifications/templates        创建新模板
  - PUT  /notifications/templates/{id}   更新模板
  - DELETE /notifications/templates/{id} 删除模板（软删除）
  - POST /notifications/templates/{id}/test  测试发送模板通知
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.deps import get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.notification_template import (
    NotificationTemplateCreate,
    NotificationTemplateUpdate,
    TemplateTestSendDTO,
)
from apps.foundation.services.notification_template_service import NotificationTemplateService

router = APIRouter()

# 可复用的认证依赖
_CurrentUser = Depends(get_current_user)


# ============================================================
# 查询类接口 - 遵循"静态路径优先于参数化路径"原则
# ============================================================

@router.get("/templates/active")
async def list_active_templates(
    user: UserContext = _CurrentUser,
):
    """获取所有启用状态的通知模板。

    用于前端下拉选择框或系统自动选择启用的模板。

    Args:
        user: 当前登录用户上下文（通过 JWT Token 注入）

    Returns:
        包含启用模板列表的统一响应
    """
    logger.info(f"[通知模板路由] 查询启用模板列表, user_id={user.user_id}")
    templates = await NotificationTemplateService.list_active()
    logger.info(f"[通知模板路由] 查询启用模板完成, 数量={len(templates)}")
    return Result.success(data=templates)


@router.get("/templates")
async def list_templates(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    notification_type: Optional[str] = Query(None, description="按通知类型筛选: EMAIL/SMS/WECHAT/SYSTEM/BROWSER"),
    is_active: Optional[int] = Query(None, ge=0, le=1, description="按启用状态筛选: 0=停用, 1=启用"),
    user: UserContext = _CurrentUser,
):
    """分页查询通知模板列表。

    支持按通知类型（EMAIL/SMS/WECHAT/SYSTEM/BROWSER）和启用状态进行筛选。

    Args:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-100
        notification_type: 通知类型筛选（可选）
        is_active: 启用状态筛选（可选）：0=停用, 1=启用, 不传=全部
        user: 当前登录用户上下文

    Returns:
        分页模板列表的统一响应
    """
    logger.info(f"[通知模板路由] 分页查询模板: current={current}, size={size}, type={notification_type}, active={is_active}")
    result = await NotificationTemplateService.list_all(
        current=current,
        size=size,
        notification_type=notification_type,
        is_active=is_active,
    )
    logger.info(f"[通知模板路由] 分页查询完成: total={result.total}")
    return Result.success(data=result.model_dump())


@router.get("/templates/{template_id}")
async def get_template(
    template_id: int,
    user: UserContext = _CurrentUser,
):
    """根据 ID 获取通知模板详情。

    Args:
        template_id: 模板 ID
        user: 当前登录用户上下文

    Returns:
        模板详情数据，不存在时返回错误信息
    """
    logger.info(f"[通知模板路由] 查询模板详情: id={template_id}, user_id={user.user_id}")
    template = await NotificationTemplateService.get_by_id(template_id)
    if not template:
        logger.warning(f"[通知模板路由] 模板不存在: id={template_id}")
        return Result.error(message=f"通知模板不存在 (id={template_id})")
    return Result.success(data=template)


# ============================================================
# 创建与更新类接口
# ============================================================

@router.post("/templates")
async def create_template(
    dto: NotificationTemplateCreate,
    user: UserContext = _CurrentUser,
):
    """创建新的通知模板。

    模板编码（template_code）必须全局唯一，重复创建会返回错误。

    Args:
        dto: 通知模板创建请求体，包含模板编码、名称、通知类型、标题、内容等
        user: 当前登录用户上下文

    Returns:
        创建成功的模板数据
    """
    logger.info(f"[通知模板路由] 创建模板请求: code={dto.template_code}, name={dto.template_name}, user_id={user.user_id}")
    data = await NotificationTemplateService.create(dto)
    logger.info(f"[通知模板路由] 模板创建成功: id={data['id']}")
    return Result.success(data=data, message="通知模板创建成功")


@router.put("/templates/{template_id}")
async def update_template(
    template_id: int,
    dto: NotificationTemplateUpdate,
    user: UserContext = _CurrentUser,
):
    """更新已有通知模板。

    仅更新传入的非空字段（部分更新），不会清空未传入的字段。

    Args:
        template_id: 要更新的模板 ID
        dto: 更新数据对象，所有字段均为可选
        user: 当前登录用户上下文

    Returns:
        更新后的模板数据
    """
    logger.info(f"[通知模板路由] 更新模板请求: id={template_id}, user_id={user.user_id}")
    data = await NotificationTemplateService.update(template_id, dto)
    logger.info(f"[通知模板路由] 模板更新成功: id={template_id}")
    return Result.success(data=data, message="通知模板更新成功")


# ============================================================
# 删除类接口
# ============================================================

@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: int,
    user: UserContext = _CurrentUser,
):
    """软删除通知模板。

    将模板的 deleted 标记设置为 1，不会物理删除数据库记录。

    Args:
        template_id: 要删除的模板 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[通知模板路由] 删除模板请求: id={template_id}, user_id={user.user_id}")
    await NotificationTemplateService.delete(template_id)
    logger.info(f"[通知模板路由] 模板删除成功: id={template_id}")
    return Result.success(message="通知模板删除成功")


# ============================================================
# 测试发送接口
# ============================================================

@router.post("/templates/{template_id}/test")
async def test_send_template(
    template_id: int,
    dto: TemplateTestSendDTO,
    user: UserContext = _CurrentUser,
):
    """使用指定模板向目标用户发送一条测试通知。

    该方法会创建一条实际的 Notification 记录，可用于验证模板配置是否正确。

    Args:
        template_id: 模板 ID
        dto: 测试发送请求体，包含目标用户 ID
        user: 当前登录用户上下文

    Returns:
        包含发送结果信息的统一响应
    """
    logger.info(f"[通知模板路由] 测试发送请求: template_id={template_id}, target_user_id={dto.user_id}")
    data = await NotificationTemplateService.test_send(template_id, dto.user_id)
    logger.info(f"[通知模板路由] 测试发送成功: template_id={template_id}, notification_id={data['notification_id']}")
    return Result.success(data=data, message="测试通知发送成功")
