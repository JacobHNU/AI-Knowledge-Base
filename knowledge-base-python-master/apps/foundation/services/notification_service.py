"""通知消息服务层 - 与 Java NotificationService 完全对应。

提供通知消息的完整 CRUD、状态管理和批量操作功能。
所有操作均包含详细的中文日志记录，便于追踪和运维排查。
"""
from typing import Optional, List
from datetime import datetime, timezone

from sqlalchemy import select, func, and_, update, delete
from loguru import logger

from common.serializer import model_to_dict
from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException
from apps.foundation.models import Notification


class NotificationService:
    """通知消息管理服务。

    负责通知消息的全生命周期管理，包括：
      - 通知的分页查询与条件筛选
      - 单条/批量通知创建
      - 阅读状态管理（标记已读/全部已读）
      - 软删除操作
      - 未读数量统计
    """

    DB_NAME = "foundation"

    @staticmethod
    async def page(query) -> PageResult[dict]:
        """分页查询通知列表，支持按用户、类型和阅读状态筛选。

        Args:
            query: 分页查询条件对象，包含 current、size、user_id、notification_type、is_read 等

        Returns:
            分页结果对象，包含当前页通知记录和总记录数
        """
        logger.info(f"[通知服务] 分页查询通知: current={query.current}, size={query.size}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            # 构建查询条件：仅查未删除的通知
            conditions = [Notification.deleted == 0]

            if query.user_id is not None:
                conditions.append(Notification.user_id == query.user_id)
            if query.notification_type:
                conditions.append(Notification.notification_type == query.notification_type)
            if query.is_read is not None:
                conditions.append(Notification.is_read == query.is_read)

            # 统计总记录数
            count_stmt = select(func.count()).select_from(Notification).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询，按创建时间倒序
            stmt = select(Notification).where(and_(*conditions))
            stmt = stmt.offset((query.current - 1) * query.size).limit(query.size)
            stmt = stmt.order_by(Notification.created_at.desc())

            result = await session.execute(stmt)
            notifications = result.scalars().all()

            # 转换为字典列表
            records = [model_to_dict(n) for n in notifications]

            logger.info(f"[通知服务] 分页查询完成: total={total}, current_page={len(records)}")
            return PageResult.of(query.current, query.size, total, records)

    @staticmethod
    async def get_by_id(notification_id: int) -> Optional[Notification]:
        """根据 ID 获取单条通知（仅返回未删除的）。

        Args:
            notification_id: 通知 ID

        Returns:
            通知 ORM 对象，不存在时返回 None
        """
        logger.debug(f"[通知服务] 查询通知详情: id={notification_id}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            result = await session.execute(
                select(Notification).where(
                    and_(Notification.id == notification_id, Notification.deleted == 0)
                )
            )
            notification = result.scalar_one_or_none()
            if not notification:
                logger.debug(f"[通知服务] 通知不存在: id={notification_id}")
            return notification

    @staticmethod
    async def send_notification(dto) -> dict:
        """创建/发送一条新通知。

        创建通知记录并将其写入数据库。

        Args:
            dto: 通知创建请求对象，包含 user_id、notification_type、title、content 等

        Returns:
            创建成功的通知字典数据
        """
        logger.info(f"[通知服务] 发送通知: user_id={dto.user_id}, type={dto.notification_type}, title={dto.title}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            notification = Notification(
                user_id=dto.user_id,
                user_name=dto.user_name,
                notification_type=dto.notification_type,
                title=dto.title,
                content=dto.content,
                link=dto.link,
                related_type=dto.related_type,
                related_id=dto.related_id,
                is_read=0,  # 新通知默认未读
            )
            session.add(notification)
            await session.flush()
            logger.info(f"[通知服务] 通知发送成功: id={notification.id}, user_id={dto.user_id}, type={dto.notification_type}")

            return model_to_dict(notification)

    @staticmethod
    async def send_batch(dtos: List) -> int:
        """批量发送通知。

        一次性创建多条通知记录，适用于系统级批量通知场景。

        Args:
            dtos: 通知创建请求对象列表

        Returns:
            成功创建的通知数量
        """
        logger.info(f"[通知服务] 批量发送通知: 数量={len(dtos)}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            count = 0
            for dto in dtos:
                notification = Notification(
                    user_id=dto.user_id,
                    user_name=dto.user_name,
                    notification_type=dto.notification_type,
                    title=dto.title,
                    content=dto.content,
                    link=dto.link,
                    related_type=dto.related_type,
                    related_id=dto.related_id,
                    is_read=0,
                )
                session.add(notification)
                count += 1
            await session.flush()
            logger.info(f"[通知服务] 批量发送通知完成: {count} 条")
            return count

    @staticmethod
    async def mark_read(notification_id: int) -> None:
        """将单条通知标记为已读。

        更新通知的 is_read=1 并设置 read_time 为当前时间。

        Args:
            notification_id: 要标记的通知 ID

        Raises:
            BusinessException: 当通知不存在时抛出
        """
        logger.info(f"[通知服务] 标记单条已读: id={notification_id}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            result = await session.execute(
                select(Notification).where(
                    and_(Notification.id == notification_id, Notification.deleted == 0)
                )
            )
            notification = result.scalar_one_or_none()
            if not notification:
                logger.warning(f"[通知服务] 通知不存在，无法标记已读: id={notification_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "通知不存在")

            notification.is_read = 1
            notification.read_time = datetime.now(timezone.utc)
            await session.flush()
            logger.info(f"[通知服务] 通知已标记为已读: id={notification_id}")

    @staticmethod
    async def mark_all_read(user_id: Optional[int] = None) -> int:
        """将指定用户的全部未读通知标记为已读。

        如果未指定 user_id，则标记所有用户的未读通知。

        Args:
            user_id: 目标用户 ID（可选）

        Returns:
            已标记为已读的通知数量
        """
        logger.info(f"[通知服务] 全部标记已读: user_id={user_id}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            # 查询所有未读通知
            conditions = [Notification.deleted == 0, Notification.is_read == 0]
            if user_id is not None:
                conditions.append(Notification.user_id == user_id)

            result = await session.execute(
                select(Notification).where(and_(*conditions))
            )
            notifications = result.scalars().all()

            # 批量标记已读
            now = datetime.now(timezone.utc)
            count = 0
            for n in notifications:
                n.is_read = 1
                n.read_time = now
                count += 1

            await session.flush()
            logger.info(f"[通知服务] 已标记 {count} 条通知为已读")
            return count

    @staticmethod
    async def delete_notification(notification_id: int) -> None:
        """软删除单条通知。

        将通知的 deleted 标记设置为 1，不会物理删除数据库记录。

        Args:
            notification_id: 要删除的通知 ID

        Raises:
            BusinessException: 当通知不存在时抛出
        """
        logger.info(f"[通知服务] 删除通知: id={notification_id}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            result = await session.execute(
                select(Notification).where(
                    and_(Notification.id == notification_id, Notification.deleted == 0)
                )
            )
            notification = result.scalar_one_or_none()
            if not notification:
                logger.warning(f"[通知服务] 通知不存在，无法删除: id={notification_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "通知不存在")

            notification.deleted = 1
            await session.flush()
            logger.info(f"[通知服务] 通知删除成功: id={notification_id}")

    @staticmethod
    async def get_unread_count(user_id: Optional[int] = None) -> int:
        """获取未读通知数量。

        如果未指定 user_id，则统计所有用户的未读通知总数。

        Args:
            user_id: 目标用户 ID（可选）

        Returns:
            未读通知数量
        """
        logger.debug(f"[通知服务] 查询未读数量: user_id={user_id}")
        async with db_manager.get_session(NotificationService.DB_NAME) as session:
            conditions = [Notification.deleted == 0, Notification.is_read == 0]
            if user_id is not None:
                conditions.append(Notification.user_id == user_id)

            stmt = select(func.count()).select_from(Notification).where(and_(*conditions))
            result = await session.execute(stmt)
            count = result.scalar() or 0
            logger.debug(f"[通知服务] 未读通知数量: {count}")
            return count
