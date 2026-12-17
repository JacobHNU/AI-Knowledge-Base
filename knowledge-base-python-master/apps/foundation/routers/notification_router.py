"""通知消息 REST API 路由 - 与 Java NotificationController 完全对应。

提供通知消息的完整 CRUD 和状态管理接口：
  - GET    /notifications             分页查询通知列表
  - GET    /notifications/unread-count 获取未读通知数量
  - GET    /notifications/{id}        获取单条通知详情
  - POST   /notifications             发送/创建通知
  - PUT    /notifications/read-all    全部标记为已读
  - PUT    /notifications/{id}/read   标记单条为已读
  - DELETE /notifications/{id}        删除通知（软删除）
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.deps import get_optional_user, get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.notification import NotificationCreateDTO, NotificationQueryDTO
from apps.foundation.services.notification_service import NotificationService
from apps.foundation.websocket.sockjs_handler import sockjs_bridge_send_to_user

router = APIRouter()


# ============================================================
# 查询类接口 - 静态路径优先于参数化路径
# ============================================================

@router.get("")
async def list_notifications(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=1000, description="每页条数"),
    user_id: Optional[int] = Query(None, description="按用户ID筛选"),
    notification_type: Optional[str] = Query(None, description="按通知类型筛选: system/comment/mention/review/like"),
    is_read: Optional[int] = Query(None, description="按阅读状态筛选: 0=未读, 1=已读"),
    user: UserContext = Depends(get_current_user),
):
    """分页查询通知列表。

    支持按用户 ID、通知类型和阅读状态进行组合筛选过滤。
    结果按创建时间倒序排列（最新通知在前）。

    Args:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-1000
        user_id: 按用户 ID 筛选通知（可选）
        notification_type: 按通知类型筛选（可选）
        is_read: 按阅读状态筛选（可选）: 0=未读, 1=已读
        user: 当前登录用户上下文

    Returns:
        分页通知列表的统一响应
    """
    query = NotificationQueryDTO(
        current=current,
        size=size,
        user_id=user_id,
        notification_type=notification_type,
        is_read=is_read,
    )
    logger.info(f"[通知路由] 分页查询通知: current={current}, size={size}, user_id={user_id}, type={notification_type}, is_read={is_read}")
    result = await NotificationService.page(query)
    logger.info(f"[通知路由] 分页查询通知完成: total={result.total}")
    return Result.success(data=result.model_dump())


@router.get("/unread-count")
async def get_unread_count(
    user_id: Optional[int] = Query(None, description="按用户ID筛选"),
    user: UserContext = Depends(get_current_user),
):
    """获取未读通知数量。

    可选择按用户 ID 筛选，若未提供则统计所有用户的未读通知总数。

    Args:
        user_id: 要查询的用户 ID（可选，不传则查所有未读）
        user: 当前登录用户上下文

    Returns:
        包含未读计数的统一响应
    """
    logger.info(f"[通知路由] 查询未读通知数量: user_id={user_id}")
    count = await NotificationService.get_unread_count(user_id=user_id)
    logger.info(f"[通知路由] 未读通知数量: {count}")
    return Result.success(data={"count": count})


@router.get("/{notification_id}")
async def get_notification(
    notification_id: int,
    user: UserContext = Depends(get_current_user),
):
    """根据 ID 获取单条通知详情。

    Args:
        notification_id: 通知 ID
        user: 当前登录用户上下文

    Returns:
        通知详情数据，不存在时返回错误信息
    """
    logger.info(f"[通知路由] 查询通知详情: id={notification_id}")
    notification = await NotificationService.get_by_id(notification_id)
    if not notification:
        logger.warning(f"[通知路由] 通知不存在: id={notification_id}")
        return Result.error(message="通知不存在")
    return Result.success(data={
        "id": notification.id,
        "user_id": notification.user_id,
        "user_name": notification.user_name,
        "notification_type": notification.notification_type,
        "title": notification.title,
        "content": notification.content,
        "link": notification.link,
        "related_type": notification.related_type,
        "related_id": notification.related_id,
        "is_read": notification.is_read,
        "read_time": str(notification.read_time) if notification.read_time else None,
        "created_at": str(notification.created_at),
        "updated_at": str(notification.updated_at),
    })


# ============================================================
# 创建/发送通知
# ============================================================

@router.post("")
async def send_notification(
    dto: NotificationCreateDTO,
    user: UserContext = Depends(get_current_user),
):
    """发送/创建一条新通知。

    向指定用户发送通知消息，支持系统通知、评论、@提醒等类型。
    持久化到数据库后通过 WebSocket 实时推送给目标用户。

    Args:
        dto: 通知创建请求体，包含目标用户、通知类型、标题、内容等
        user: 当前登录用户上下文

    Returns:
        创建成功的通知数据
    """
    logger.info(f"[通知路由] 发送通知: user_id={dto.user_id}, type={dto.notification_type}, title={dto.title}")
    data = await NotificationService.send_notification(dto)
    logger.info(f"[通知路由] 通知发送成功: id={data['id']}")

    # WebSocket 实时推送
    ws_payload = {
        "notificationType": dto.notification_type or "system",
        "title": dto.title,
        "content": dto.content or "",
        "link": dto.link or "",
        "relatedType": dto.related_type or "",
        "relatedId": dto.related_id or 0,
    }
    delivered = await sockjs_bridge_send_to_user(dto.user_id, ws_payload)
    logger.info(f"[通知路由] WebSocket 推送: user={dto.user_id}, delivered={delivered}")

    return Result.success(data=data, message="通知发送成功")


# ============================================================
# 状态管理 - 标记已读
# ============================================================

@router.put("/read-all")
async def read_all(
    user_id: Optional[int] = Query(None, description="按用户ID筛选"),
    user: UserContext = Depends(get_current_user),
):
    """将指定用户的全部未读通知标记为已读。

    如果不指定 user_id，则标记所有用户的未读通知。

    Args:
        user_id: 目标用户 ID（可选）
        user: 当前登录用户上下文

    Returns:
        包含已标记数量的操作结果
    """
    logger.info(f"[通知路由] 全部标记已读: user_id={user_id}")
    count = await NotificationService.mark_all_read(user_id=user_id)
    logger.info(f"[通知路由] 已标记 {count} 条通知为已读")
    return Result.success(data={"count": count}, message="已全部标记为已读")


@router.put("/{notification_id}/read")
async def mark_read(
    notification_id: int,
    user: UserContext = Depends(get_current_user),
):
    """将单条通知标记为已读。

    更新通知的 is_read 状态为 1 并记录阅读时间。

    Args:
        notification_id: 要标记的通知 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[通知路由] 标记单条已读: id={notification_id}")
    await NotificationService.mark_read(notification_id)
    logger.info(f"[通知路由] 通知已标记为已读: id={notification_id}")
    return Result.success(message="已标记为已读")


# ============================================================
# 删除
# ============================================================

@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: int,
    user: UserContext = Depends(get_current_user),
):
    """软删除单条通知。

    将通知的 deleted 标记设置为 1，不会物理删除数据库记录。

    Args:
        notification_id: 要删除的通知 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[通知路由] 删除通知: id={notification_id}")
    await NotificationService.delete_notification(notification_id)
    logger.info(f"[通知路由] 通知删除成功: id={notification_id}")
    return Result.success(message="删除成功")
