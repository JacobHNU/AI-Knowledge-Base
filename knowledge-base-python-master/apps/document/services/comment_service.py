"""评论服务 —— 文档评论的 CRUD 及分页查询。

匹配 Java CommentService，管理 kb_comment 表。
提供评论的创建（含嵌套回复）、删除（软删除）、
分页查询（含嵌套结构构建）及点赞管理等功能。
"""
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, update, func, and_, desc, asc
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode, PageResult
from common.serializer import model_to_dict
from apps.document.models import Comment, Document
from apps.document.services.like_service import LikeService
from common.enums import LikeTargetType
from apps.document.schemas.comment import CommentCreateDTO, CommentQueryDTO, CommentVO


class CommentService:
    """评论服务 —— 管理文档评论的完整生命周期。

    管理 kb_comment 表，提供评论的创建、嵌套回复、分页查询（含多层嵌套结构）、
    软删除（含关联计数回退）、状态管理及评论点赞切换等功能。
    与 DocumentService 协同维护 document.comment_count 的一致性。
    """

    DB_NAME = "document"

    @staticmethod
    async def _get_user_avatar(user_id: int) -> Optional[str]:
        """从 kb_user 表读取用户头像。

        对应 Java ``userServiceClient.getUserAvatar(userId)``——
        Java 用 Feign 调用户服务，Python 单体直接查 ``kb_user`` 表。
        """
        try:
            from apps.user_auth.models import User

            async with db_manager.get_session("user") as session:
                result = await session.execute(
                    select(User.avatar).where(User.id == user_id)
                )
                row = result.first()
                return row[0] if row else None
        except Exception as e:
            logger.warning(f"[评论服务] 查询用户头像失败: user_id={user_id}, error={e}")
            return None

    @staticmethod
    async def _avatar_map(user_ids: set) -> dict:
        """批量获取 user_id → avatar 映射（一次查询，避免 N+1）。"""
        if not user_ids:
            return {}
        try:
            from apps.user_auth.models import User

            async with db_manager.get_session("user") as session:
                result = await session.execute(
                    select(User.id, User.avatar).where(User.id.in_(list(user_ids)))
                )
                return {int(row[0]): row[1] for row in result.all() if row[1]}
        except Exception as e:
            logger.warning(f"[评论服务] 批量查询用户头像失败: error={e}")
            return {}

    @staticmethod
    async def _fill_missing_avatars(records: list) -> None:
        """为缺失头像的评论就地补齐用户真实头像（含嵌套回复）。

        背景：``kb_comment.commenter_avatar`` 是评论创建时的头像快照。
        历史数据（或创建时未取到头像的记录）该列为空，前端会退化为默认头像。
        这里对 ``commenterAvatar`` 为空的记录，按 ``commenterId`` 回查
        ``kb_user.avatar`` 补齐 —— 修复存量数据，且不改动已有快照。
        """
        pending = []
        for rec in records or []:
            if not rec.get("commenterAvatar") and rec.get("commenterId"):
                pending.append(rec)
            for rep in rec.get("replies") or []:
                if not rep.get("commenterAvatar") and rep.get("commenterId"):
                    pending.append(rep)

        if not pending:
            return

        mapping = await CommentService._avatar_map(
            {int(r["commenterId"]) for r in pending}
        )
        for rec in pending:
            avatar = mapping.get(int(rec["commenterId"]))
            if avatar:
                rec["commenterAvatar"] = avatar

    @staticmethod
    async def create_comment(
        dto: CommentCreateDTO,
        user_id: int,
        user_name: str,
        user_avatar: Optional[str] = None,
    ) -> Comment:
        """创建评论或回复。

        处理流程：
        1. 验证目标文档存在且未被删除
        2. 如果是回复（parent_id > 0），验证父评论存在
        3. 创建评论记录并写入数据库
        4. 如果是回复，递增父评论的 reply_count
        5. 递增文档的 comment_count 计数器

            Args:
                dto: 评论创建请求数据，包含文档ID、父评论ID、内容等信息
                user_id: 评论者用户ID
                user_name: 评论者用户名
                user_avatar: 评论者头像（来自 UserContext/JWT；为空时回查用户表）

        Returns:
            创建成功后的 Comment ORM 对象（已刷新并包含 id）

        Raises:
            NotFoundException: 文档不存在或父评论不存在
        """
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            # Validate document exists
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == dto.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Validate parent comment exists if replying
            if dto.parent_id > 0:
                parent_result = await session.execute(
                    select(Comment).where(
                        and_(Comment.id == dto.parent_id, Comment.deleted == 0)
                    )
                )
                parent = parent_result.scalar_one_or_none()
                if not parent:
                    raise NotFoundException("父级评论不存在")

            # 头像快照：优先取上下文中的头像，缺失时回查用户表
            # （对应 Java：UserContext.getCurrentUserAvatar() → userServiceClient.getUserAvatar()）
            avatar = user_avatar or await CommentService._get_user_avatar(user_id)

            comment = Comment(
                document_id=dto.document_id,
                parent_id=dto.parent_id,
                content=dto.content,
                commenter_id=user_id,
                commenter_name=user_name,
                commenter_avatar=avatar,
                reply_to_user_id=dto.reply_to_user_id,
                reply_to_user_name=dto.reply_to_user_name,
                status=1,
            )
            session.add(comment)
            await session.flush()

            # Increment reply_count on parent comment
            if dto.parent_id > 0:
                await session.execute(
                    update(Comment)
                    .where(Comment.id == dto.parent_id)
                    .values(reply_count=Comment.reply_count + 1)
                )

            # Increment comment_count on document
            await session.execute(
                update(Document)
                .where(Document.id == dto.document_id)
                .values(comment_count=Document.comment_count + 1)
            )

            await session.flush()
            await session.refresh(comment)
            logger.info(
                f"Created comment: id={comment.id}, doc={dto.document_id}, user={user_id}"
            )
            return comment

    @staticmethod
    async def get_comments(
        doc_id: int, query: CommentQueryDTO
    ) -> PageResult[CommentVO]:
        """分页查询文档的评论列表。

        处理流程：
        1. 构建查询条件（仅顶级评论 parent_id=0）
        2. 统计符合条件的评论总数
        3. 按指定字段和方向排序
        4. 分页获取顶级评论记录
        5. 为每条顶级评论加载其嵌套回复列表

        Args:
            doc_id: 文档ID
            query: 评论查询参数，包含分页、状态筛选、排序等条件

        Returns:
            分页结果，records 中包含带嵌套回复的 CommentVO 列表
        """
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            # Build conditions
            conditions = [
                Comment.document_id == doc_id,
                Comment.deleted == 0,
                Comment.parent_id == 0,  # Only top-level for main page
            ]

            if query.status is not None:
                conditions.append(Comment.status == query.status)

            # Count total
            count_stmt = select(func.count(Comment.id)).where(and_(*conditions))
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # Sort
            sort_col = Comment.created_at
            if query.sort_field:
                col = getattr(Comment, query.sort_field, None)
                if col is not None:
                    sort_col = col
            order_by = desc(sort_col) if query.sort_order == "desc" else asc(sort_col)

            # Fetch records
            offset = (query.current - 1) * query.size
            stmt = (
                select(Comment)
                .where(and_(*conditions))
                .order_by(order_by)
                .offset(offset)
                .limit(query.size)
            )
            result = await session.execute(stmt)
            comments = result.scalars().all()

            # For each top-level comment, fetch replies
            comment_vos = []
            for comment in comments:
                replies_result = await session.execute(
                    select(Comment)
                    .where(
                        and_(
                            Comment.parent_id == comment.id,
                            Comment.deleted == 0,
                        )
                    )
                    .order_by(asc(Comment.created_at))
                )
                replies = replies_result.scalars().all()

                d = model_to_dict(comment)
                d["replies"] = [model_to_dict(r) for r in replies]
                comment_vos.append(d)

            # 补齐缺失的用户头像（修复存量数据 / 创建时未取到头像的记录）
            await CommentService._fill_missing_avatars(comment_vos)

            return PageResult.of(query.current, query.size, total, comment_vos)

    @staticmethod
    async def delete_comment(comment_id: int, user_id: int) -> None:
        """软删除一条评论。

        处理流程：
        1. 查找并验证评论存在
        2. 验证操作权限（仅评论作者本人可删除）
        3. 软删除评论（设置 status=2, deleted=1）
        4. 递减关联文档的 comment_count
        5. 如果是回复，递减父评论的 reply_count

        Args:
            comment_id: 评论ID
            user_id: 当前操作用户ID

        Raises:
            NotFoundException: 评论不存在
            BusinessException: 无权限删除他人评论
        """
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            result = await session.execute(
                select(Comment).where(
                    and_(Comment.id == comment_id, Comment.deleted == 0)
                )
            )
            comment = result.scalar_one_or_none()
            if not comment:
                raise NotFoundException("评论不存在")

            if comment.commenter_id != user_id:
                raise BusinessException(ResultCode.FORBIDDEN, "无权删除他人评论")

            # Soft delete
            comment.status = 2  # deleted status
            comment.deleted = 1
            await session.flush()

            # Decrement document comment_count
            await session.execute(
                update(Document)
                .where(Document.id == comment.document_id)
                .values(comment_count=Document.comment_count - 1)
            )

            # Decrement parent reply_count if this is a reply
            if comment.parent_id > 0:
                await session.execute(
                    update(Comment)
                    .where(Comment.id == comment.parent_id)
                    .values(reply_count=Comment.reply_count - 1)
                )

            await session.flush()
            logger.info(f"Deleted comment: id={comment_id} by user={user_id}")

    @staticmethod
    async def _ensure_comment_exists(comment_id: int) -> None:
        """校验评论存在且未删除，否则抛 404。"""
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            result = await session.execute(
                select(Comment.id).where(
                    and_(Comment.id == comment_id, Comment.deleted == 0)
                )
            )
            if result.first() is None:
                raise NotFoundException("评论不存在")

    @staticmethod
    async def toggle_comment_like(
        comment_id: int,
        user_id: int,
        username: Optional[str] = None,
    ) -> bool:
        """切换评论的点赞状态（点赞 / 取消点赞）。

        与 Java ``CommentServiceImpl.like()`` 一致，最终委托
        ``LikeService.toggle_like``（操作 tb_like 表 + 维护 kb_comment.like_count）。

        Args:
            comment_id: 评论 ID
            user_id: 操作用户 ID
            username: 操作用户名（保留参数，tb_like 无此列）

        Returns:
            True 表示本次操作是点赞，False 表示是取消点赞
        """
        await CommentService._ensure_comment_exists(comment_id)
        liked = await LikeService.toggle_comment_like(
            comment_id=comment_id, user_id=user_id, username=username
        )
        logger.info(f"评论点赞切换完成: comment_id={comment_id}, liked={liked}")
        return liked

    @staticmethod
    async def unlike_comment(comment_id: int, user_id: int) -> None:
        """显式取消评论点赞（未点赞时抛业务异常）。

        与 Java ``CommentController.unlike()`` 一致（DELETE 语义，不做切换）。
        """
        await CommentService._ensure_comment_exists(comment_id)
        await LikeService.remove_like(
            target_id=comment_id,
            target_type=LikeTargetType.COMMENT,
            user_id=user_id,
        )
        logger.info(f"评论取消点赞完成: comment_id={comment_id}, user={user_id}")

    # 兼容旧调用名（旧实现为 stub，现已委托 LikeService）
    like_comment = toggle_comment_like

    @staticmethod
    async def get_comment_by_id(comment_id: int) -> Optional[CommentVO]:
        """根据ID获取单条评论及其嵌套回复。

        处理流程：
        1. 按 ID 查找评论记录
        2. 如果是顶级评论（parent_id=0），加载其所有子回复
        3. 组装为 CommentVO 返回

        Args:
            comment_id: 评论ID

        Returns:
            评论详情 VO，如果评论不存在则返回 None
        """
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            result = await session.execute(
                select(Comment).where(
                    and_(Comment.id == comment_id, Comment.deleted == 0)
                )
            )
            comment = result.scalar_one_or_none()
            if not comment:
                return None

            d = model_to_dict(comment)
            if comment.parent_id == 0:
                replies_result = await session.execute(
                    select(Comment)
                    .where(
                        and_(
                            Comment.parent_id == comment_id,
                            Comment.deleted == 0,
                        )
                    )
                    .order_by(asc(Comment.created_at))
                )
                replies = replies_result.scalars().all()
                d["replies"] = [model_to_dict(r) for r in replies]

            # 补齐缺失的用户头像（含嵌套回复）
            await CommentService._fill_missing_avatars([d])

            return d

    @staticmethod
    async def update_comment_status(comment_id: int, status: int) -> None:
        """更新评论的显示/隐藏状态。

        处理流程：
        1. 查找并验证评论存在
        2. 更新评论的 status 字段（0=隐藏, 1=可见）

        Args:
            comment_id: 评论ID
            status: 目标状态（0=隐藏, 1=可见）

        Raises:
            NotFoundException: 评论不存在
        """
        async with db_manager.get_session(CommentService.DB_NAME) as session:
            result = await session.execute(
                select(Comment).where(
                    and_(Comment.id == comment_id, Comment.deleted == 0)
                )
            )
            comment = result.scalar_one_or_none()
            if not comment:
                raise NotFoundException("评论不存在")

            comment.status = status
            await session.flush()
            logger.info(f"Updated comment status: id={comment_id}, status={status}")

    @staticmethod
    async def get_replies(
        parent_id: int, current: int = 1, size: int = 10, sort_order: str = "asc"
    ) -> PageResult[CommentVO]:
        """分页查询指定父评论的子回复列表。

        处理流程：
        1. 统计符合条件的子回复总数（parent_id 匹配且未删除）
        2. 按指定排序方向分页查询子回复记录
        3. 将 ORM 对象转换为 CommentVO 视图对象

        Args:
            parent_id: 父评论ID（必须 > 0）
            current: 页码，默认1
            size: 每页条数，默认10
            sort_order: 排序方向，"asc" 升序或 "desc" 降序，默认 "asc"

        Returns:
            PageResult[CommentVO]: 分页结果，records 中包含子回复的 CommentVO 列表

        Raises:
            BusinessException: parent_id 小于等于 0 时抛出
        """
        if parent_id <= 0:
            raise BusinessException(ResultCode.PARAM_ERROR, "父评论ID无效")

        async with db_manager.get_session(CommentService.DB_NAME) as session:
            # 统计回复总数
            count_stmt = select(func.count(Comment.id)).where(
                and_(Comment.parent_id == parent_id, Comment.deleted == 0)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # 分页查询回复
            order_fn = asc if sort_order == "asc" else desc
            offset = (current - 1) * size
            stmt = (
                select(Comment)
                .where(and_(Comment.parent_id == parent_id, Comment.deleted == 0))
                .order_by(order_fn(Comment.created_at))
                .offset(offset)
                .limit(size)
            )
            result = await session.execute(stmt)
            replies = result.scalars().all()

            # 转换为 VO 列表
            reply_vos = [model_to_dict(r) for r in replies]

            # 补齐缺失的用户头像
            await CommentService._fill_missing_avatars(reply_vos)

            logger.info(
                f"[评论服务] 回复查询成功: parent_id={parent_id}, total={total}, page={current}/{size}"
            )
            return PageResult.of(current, size, total, reply_vos)
