"""用户收藏服务 —— 管理文档的收藏/书签功能。

匹配 Java UserFavoriteService，管理 kb_user_favorite 表。
将 DocumentService 中的收藏相关方法独立提取为单独的服务类，
供 favorite_router 和 document_router 端点使用。
提供收藏切换、分页查询、收藏状态检查等功能。
"""
from datetime import datetime
from loguru import logger

from common.exceptions import NotFoundException, BusinessException
from common.database import db_manager
from common.serializer import model_to_dict
from sqlalchemy import select, func, and_, desc, asc, delete

from apps.document.models import Document, UserFavorite


class UserFavoriteService:
    """用户收藏服务 —— 管理文档收藏/书签功能的静态服务类。

    管理 kb_user_favorite 表，提供收藏切换（创建/删除收藏记录并同步
    document.favorite_count）、收藏添加（返回冗余信息便于列表展示）、
    显式取消收藏、收藏状态检查、分页查询等功能。
    """

    DB_NAME = "document"

    @staticmethod
    async def toggle_favorite(document_id: int, user_id: int) -> bool:
        """切换文档收藏状态（收藏/取消收藏）。

        处理流程：
        1. 验证文档存在
        2. 检查用户是否已收藏该文档
        3. 如果已收藏，取消收藏：软删除记录并递减文档 favorite_count
        4. 如果未收藏，添加收藏：创建记录并递增文档 favorite_count

        Args:
            document_id: 文档ID
            user_id: 操作用户ID

        Returns:
            True 表示本次操作是收藏，False 表示本次操作是取消收藏

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            fav_result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            existing = fav_result.scalar_one_or_none()

            if existing:
                # 取消收藏前，先清理历史上可能存在的同用户+文档的已软删除记录
                # 避免违反 uk_user_document(user_id, document_id, deleted) 唯一约束
                await session.execute(
                    delete(UserFavorite).where(
                        and_(
                            UserFavorite.user_id == user_id,
                            UserFavorite.document_id == document_id,
                            UserFavorite.deleted == 1,
                        )
                    )
                )
                existing.deleted = 1
                document.favorite_count = Document.favorite_count - 1
                await session.flush()
                return False
            else:
                # 检查是否存在已软删除的记录，复用而非新建
                # 避免违反 uk_user_document(user_id, document_id, deleted) 唯一约束
                deleted_result = await session.execute(
                    select(UserFavorite).where(
                        and_(
                            UserFavorite.user_id == user_id,
                            UserFavorite.document_id == document_id,
                            UserFavorite.deleted == 1,
                        )
                    )
                )
                deleted_fav = deleted_result.scalar_one_or_none()

                if deleted_fav:
                    deleted_fav.deleted = 0
                    deleted_fav.favorite_time = datetime.utcnow()
                    document.favorite_count = Document.favorite_count + 1
                    await session.flush()
                    return True
                else:
                    favorite = UserFavorite(
                        user_id=user_id,
                        document_id=document_id,
                        document_title=document.title,
                        document_category_id=document.category_id,
                        favorite_time=datetime.utcnow(),
                    )
                    session.add(favorite)
                    document.favorite_count = Document.favorite_count + 1
                    await session.flush()
                    return True

    @staticmethod
    async def add_favorite(user_id: int, document_id: int) -> dict:
        """添加文档到用户收藏。

        处理流程：
        1. 验证文档存在
        2. 检查用户是否已收藏该文档
        3. 如果已收藏，返回已有记录的信息（含 already_favorited=True）
        4. 如果未收藏，创建新的收藏记录并返回（含 already_favorited=False）

        Args:
            user_id: 用户ID
            document_id: 文档ID

        Returns:
            包含收藏记录的字典信息

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            fav_result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            existing = fav_result.scalar_one_or_none()

            if existing:
                d = model_to_dict(existing)
                d["alreadyFavorited"] = True
                return d

            # 检查是否存在已软删除的记录，复用而非新建
            # 避免违反 uk_user_document(user_id, document_id, deleted) 唯一约束
            deleted_result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 1,
                    )
                )
            )
            deleted_fav = deleted_result.scalar_one_or_none()

            if deleted_fav:
                deleted_fav.deleted = 0
                deleted_fav.favorite_time = datetime.utcnow()
                document.favorite_count = Document.favorite_count + 1
                await session.flush()
                d = model_to_dict(deleted_fav)
                d["alreadyFavorited"] = False
                return d

            favorite = UserFavorite(
                user_id=user_id,
                document_id=document_id,
                document_title=document.title,
                document_category_id=document.category_id,
                favorite_time=datetime.utcnow(),
            )
            session.add(favorite)
            document.favorite_count = Document.favorite_count + 1
            await session.flush()

            d = model_to_dict(favorite)
            d["alreadyFavorited"] = False
            return d

    @staticmethod
    async def remove_favorite(user_id: int, document_id: int) -> None:
        """从用户收藏中移除文档。

        处理流程：
        1. 查找用户的收藏记录
        2. 软删除收藏记录
        3. 递减文档的 favorite_count

        Args:
            user_id: 用户ID
            document_id: 文档ID

        Raises:
            NotFoundException: 收藏记录不存在
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            fav_result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            existing = fav_result.scalar_one_or_none()
            if not existing:
                raise NotFoundException("收藏记录不存在")

            # 取消收藏前，先清理历史上可能存在的同用户+文档的已软删除记录
            # 避免违反 uk_user_document(user_id, document_id, deleted) 唯一约束
            await session.execute(
                delete(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 1,
                    )
                )
            )
            existing.deleted = 1

            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if document and document.favorite_count > 0:
                document.favorite_count = Document.favorite_count - 1

            await session.flush()

    @staticmethod
    async def check_favorited(user_id: int, document_id: int) -> bool:
        """检查用户是否已收藏指定文档。

        Args:
            user_id: 用户ID
            document_id: 文档ID

        Returns:
            True 表示已收藏，False 表示未收藏
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            return result.scalar_one_or_none() is not None

    @staticmethod
    async def get_user_favorites(user_id: int) -> list:
        """获取用户的所有收藏列表（非分页）。

        匹配 Java UserFavoriteService.getUserFavorites(userId)，返回完整列表。
        按收藏时间降序排列。

        Args:
            user_id: 用户ID

        Returns:
            UserFavorite 字典列表（camelCase keys）
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            result = await session.execute(
                select(UserFavorite)
                .where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.deleted == 0,
                    )
                )
                .order_by(desc(UserFavorite.favorite_time))
            )
            favorites = result.scalars().all()
            return [model_to_dict(f) for f in favorites]

    @staticmethod
    async def get_favorite_count(document_id: int) -> int:
        """获取指定文档的收藏总数。

        Args:
            document_id: 文档ID

        Returns:
            收藏总数
        """
        async with db_manager.get_session(UserFavoriteService.DB_NAME) as session:
            result = await session.execute(
                select(func.count(UserFavorite.id)).where(
                    and_(
                        UserFavorite.document_id == document_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            return result.scalar() or 0
