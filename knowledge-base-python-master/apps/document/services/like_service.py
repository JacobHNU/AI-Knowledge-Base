"""点赞服务 —— 文档和评论的通用点赞/取消点赞操作。

匹配 Java LikeService，管理 tb_like 表。
通过 target_type 区分点赞目标（1=文档, 2=评论）。
tb_like 使用 UNIQUE KEY (target_id, user_id, target_type) 保证唯一性，
取消点赞时直接 DELETE 记录（非软删除）。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import select, update, and_, func
from sqlalchemy.exc import IntegrityError
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException
from common.result import ResultCode
from common.enums import LikeTargetType
from apps.document.models import Like, Document, Comment


class LikeService:
    """点赞服务 —— 管理 tb_like 表。

    tb_like 表结构（与 Java 完全一致）：
        - id: 点赞记录ID
        - target_id: 目标对象ID（文档或评论）
        - target_type: 目标类型（1=文档, 2=评论）
        - user_id: 用户ID
        - created_at: 创建时间

    唯一约束：UNIQUE KEY (target_id, user_id, target_type)
    取消点赞直接 DELETE，不使用软删除。
    """

    DB_NAME = "document"

    @staticmethod
    async def toggle_document_like(
        document_id: int,
        user_id: int,
        username: Optional[str] = None,
    ) -> bool:
        """切换文档的点赞状态（router 直接调用入口）。

        对应 Java DocumentController.likeDocument()。

        Args:
            document_id: 文档ID
            user_id: 操作用户ID
            username: 操作用户名（保留参数，tb_like 表无此字段）

        Returns:
            True 表示本次操作是点赞，False 表示本次操作是取消点赞
        """
        return await LikeService.toggle_like(
            target_id=document_id,
            target_type=LikeTargetType.DOCUMENT,
            user_id=user_id,
        )

    @staticmethod
    async def toggle_comment_like(
        comment_id: int,
        user_id: int,
        username: Optional[str] = None,
    ) -> bool:
        """切换评论的点赞状态。

        Args:
            comment_id: 评论ID
            user_id: 操作用户ID
            username: 操作用户名（保留参数）

        Returns:
            True 表示本次操作是点赞，False 表示本次操作是取消点赞
        """
        return await LikeService.toggle_like(
            target_id=comment_id,
            target_type=LikeTargetType.COMMENT,
            user_id=user_id,
        )

    @staticmethod
    async def toggle_like(
        target_id: int,
        target_type: int,
        user_id: int,
    ) -> bool:
        """切换点赞状态（点赞/取消点赞）。

        处理流程（与 Java LikeServiceImpl 一致）：
        1. 查询是否已存在点赞记录（匹配 UNIQUE KEY）
        2. 若存在 → DELETE 记录 + decrement like_count（取消点赞）
        3. 若不存在 → INSERT 记录 + increment like_count（点赞）
        4. 若 INSERT 冲突（并发重复点赞）→ 抛出"已经点赞过了"

        Args:
            target_id: 目标对象ID
            target_type: 目标类型（1=文档, 2=评论）
            user_id: 用户ID

        Returns:
            True 表示本次操作是点赞，False 表示本次操作是取消点赞
        """
        async with db_manager.get_session(LikeService.DB_NAME) as session:
            like_result = await session.execute(
                select(Like).where(
                    and_(
                        Like.target_id == target_id,
                        Like.target_type == target_type,
                        Like.user_id == user_id,
                    )
                )
            )
            existing_like = like_result.scalar_one_or_none()

            if existing_like:
                # Unlike: delete record and decrement counter
                await session.delete(existing_like)
                delta = -1
                action = "Unliked"
            else:
                # Like: insert new record
                like = Like(
                    target_id=target_id,
                    target_type=target_type,
                    user_id=user_id,
                )
                session.add(like)
                delta = 1
                action = "Liked"

            # Update like_count on target object
            try:
                if target_type == LikeTargetType.DOCUMENT:
                    await session.execute(
                        update(Document)
                        .where(Document.id == target_id)
                        .values(like_count=Document.like_count + delta)
                    )
                elif target_type == LikeTargetType.COMMENT:
                    await session.execute(
                        update(Comment)
                        .where(Comment.id == target_id)
                        .values(like_count=Comment.like_count + delta)
                    )
                await session.flush()
            except IntegrityError:
                await session.rollback()
                raise BusinessException(
                    ResultCode.BUSINESS_ERROR, "已经点赞过了"
                )

            logger.info(
                f"{action} target_id={target_id}, target_type={target_type}, user={user_id}"
            )
            return not bool(existing_like)

    @staticmethod
    async def is_liked_by(target_id: int, target_type: int, user_id: int) -> bool:
        """检查用户是否已对指定目标对象点赞。

        Args:
            target_id: 目标对象ID
            target_type: 目标类型（1=文档, 2=评论）
            user_id: 用户ID

        Returns:
            True 表示已点赞，False 表示未点赞
        """
        async with db_manager.get_session(LikeService.DB_NAME) as session:
            result = await session.execute(
                select(Like).where(
                    and_(
                        Like.target_id == target_id,
                        Like.target_type == target_type,
                        Like.user_id == user_id,
                    )
                )
            )
            return result.scalar_one_or_none() is not None

    @staticmethod
    async def is_liked(target_id: int, user_id: int) -> bool:
        """检查用户是否已点赞指定文档（向后兼容入口）。

        Args:
            target_id: 文档ID
            user_id: 用户ID

        Returns:
            True 表示已点赞，False 表示未点赞
        """
        return await LikeService.is_liked_by(
            target_id=target_id,
            target_type=LikeTargetType.DOCUMENT,
            user_id=user_id,
        )

    @staticmethod
    async def get_like_count(target_id: int, target_type: int) -> int:
        """获取指定目标对象的点赞总数。

        Args:
            target_id: 目标对象ID
            target_type: 目标类型（1=文档, 2=评论）

        Returns:
            点赞总数
        """
        async with db_manager.get_session(LikeService.DB_NAME) as session:
            result = await session.execute(
                select(func.count(Like.id)).where(
                    and_(
                        Like.target_id == target_id,
                        Like.target_type == target_type,
                    )
                )
            )
            return result.scalar() or 0

    @staticmethod
    async def get_user_likes(
        user_id: int, target_type: Optional[int] = None
    ) -> list[int]:
        """获取用户点赞的所有目标对象ID列表。

        Args:
            user_id: 用户ID
            target_type: 目标类型过滤（可选，1=文档, 2=评论）

        Returns:
            目标对象ID的整数列表
        """
        async with db_manager.get_session(LikeService.DB_NAME) as session:
            conditions = [Like.user_id == user_id]
            if target_type is not None:
                conditions.append(Like.target_type == target_type)

            result = await session.execute(
                select(Like.target_id).where(and_(*conditions))
            )
            return [row[0] for row in result.all()]

    @staticmethod
    async def remove_like(
        target_id: int, target_type: int, user_id: int
    ) -> None:
        """显式取消点赞。

        与 Java LikeServiceImpl.unlike() 一致：
        直接 DELETE 记录。若不存在点赞记录，抛出 BusinessException。

        Args:
            target_id: 目标对象ID
            target_type: 目标类型（1=文档, 2=评论）
            user_id: 用户ID

        Raises:
            BusinessException: 尚未点赞
        """
        async with db_manager.get_session(LikeService.DB_NAME) as session:
            result = await session.execute(
                select(Like).where(
                    and_(
                        Like.target_id == target_id,
                        Like.target_type == target_type,
                        Like.user_id == user_id,
                    )
                )
            )
            existing_like = result.scalar_one_or_none()

            if not existing_like:
                raise BusinessException(
                    ResultCode.BUSINESS_ERROR, "尚未点赞，无法取消"
                )

            await session.delete(existing_like)

            if target_type == LikeTargetType.DOCUMENT:
                await session.execute(
                    update(Document)
                    .where(Document.id == target_id)
                    .values(like_count=Document.like_count - 1)
                )
            elif target_type == LikeTargetType.COMMENT:
                await session.execute(
                    update(Comment)
                    .where(Comment.id == target_id)
                    .values(like_count=Comment.like_count - 1)
                )

            await session.flush()
            logger.info(
                f"Removed like: target_id={target_id}, target_type={target_type}, user={user_id}"
            )

    @staticmethod
    async def batch_check_liked(
        target_ids: list[int], target_type: int, user_id: int
    ) -> dict[int, bool]:
        """批量检查多个目标的点赞状态。

        对应 Java LikeServiceImpl.batchCheckLiked()。

        Args:
            target_ids: 目标对象ID列表
            target_type: 目标类型（1=文档, 2=评论）
            user_id: 用户ID

        Returns:
            字典，键为目标ID，值为是否已点赞（True/False）
        """
        if not target_ids:
            return {}

        async with db_manager.get_session(LikeService.DB_NAME) as session:
            result = await session.execute(
                select(Like.target_id).where(
                    and_(
                        Like.target_id.in_(target_ids),
                        Like.target_type == target_type,
                        Like.user_id == user_id,
                    )
                )
            )
            liked_ids = {row[0] for row in result.all()}
            return {tid: tid in liked_ids for tid in target_ids}
