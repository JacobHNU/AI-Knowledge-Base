"""文档访问记录服务 —— 用户文档访问历史的追踪与查询。

匹配 Java DocumentAccessService，管理 kb_document_access 表。
提供访问事件记录（更新或新建）、最近访问历史分页查询、
单条/批量删除及全部清空等功能。
"""
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, and_, desc, func
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from apps.document.models import DocumentAccess, Document, Category
from apps.document.schemas.access import DocumentAccessVO


class DocumentAccessService:
    """文档访问记录服务 —— 管理用户文档访问历史的记录与查询。

    管理 kb_document_access 表，提供访问事件记录（同一用户对同一文档
    仅保留最新一条，即更新而非追加）、最近访问历史分页查询、
    单条访问记录删除、全部访问记录清空、文档批量删除时级联清理、
    以及访问计数查询等功能。
    """

    DB_NAME = "document"

    @staticmethod
    async def record_access(
        user_id: int, doc_id: int, doc_title: Optional[str] = None
    ) -> None:
        """记录用户的文档访问事件。

        处理流程：
        1. 检查用户是否已有对该文档的访问记录
        2. 如果已有记录，更新访问时间（和文档标题，如果提供）
        3. 如果没有记录，创建新的访问记录

        Args:
            user_id: 访问用户ID
            doc_id: 被访问的文档ID
            doc_title: 文档标题（可选，如未提供则自动从文档表解析）
        """
        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            # Check if this user has recently accessed this document
            existing_result = await session.execute(
                select(DocumentAccess).where(
                    and_(
                        DocumentAccess.user_id == user_id,
                        DocumentAccess.document_id == doc_id,
                        DocumentAccess.deleted == 0,
                    )
                )
            )
            existing = existing_result.scalar_one_or_none()

            if existing:
                # Update existing record
                existing.access_time = datetime.utcnow()
                if doc_title:
                    existing.document_title = doc_title
                await session.flush()
            else:
                # If doc_title not provided, try to resolve it
                if not doc_title:
                    doc_result = await session.execute(
                        select(Document.title).where(
                            and_(Document.id == doc_id, Document.deleted == 0)
                        )
                    )
                    row = doc_result.first()
                    if row:
                        doc_title = row[0]

                access = DocumentAccess(
                    user_id=user_id,
                    document_id=doc_id,
                    document_title=doc_title or "Unknown",
                    access_time=datetime.utcnow(),
                )
                session.add(access)
                await session.flush()

    @staticmethod
    async def get_recent_access(
        user_id: int, limit: int = 20
    ) -> list[DocumentAccessVO]:
        """获取用户最近访问的文档列表。

        匹配 Java DocumentAccessServiceImpl.getRecentAccess()：
        SELECT da.*, d.summary, d.category_id, c.category_name, d.author_name, d.status
        FROM kb_document_access da
        LEFT JOIN kb_document d ON da.document_id = d.id
        LEFT JOIN kb_category c ON d.category_id = c.id
        WHERE da.user_id = #{userId} AND d.deleted = 0
        ORDER BY da.access_time DESC
        LIMIT #{limit}

        Args:
            user_id: 用户ID
            limit: 返回的最大记录数，默认为 20

        Returns:
            按访问时间降序排列的 DocumentAccessVO 列表
        """
        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            # Step 1: Get recent access records (access_time DESC, limit N)
            access_result = await session.execute(
                select(DocumentAccess)
                .where(
                    and_(
                        DocumentAccess.user_id == user_id,
                        DocumentAccess.deleted == 0,
                    )
                )
                .order_by(desc(DocumentAccess.access_time))
                .limit(limit)
            )
            access_records = access_result.scalars().all()

            if not access_records:
                return []

            # Step 2: Collect document IDs, fetch matching documents
            doc_ids = [a.document_id for a in access_records]
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id.in_(doc_ids), Document.deleted == 0)
                )
            )
            docs = doc_result.scalars().all()
            doc_map = {d.id: d for d in docs}

            # Step 3: Fetch categories for those documents
            category_ids = list({d.category_id for d in docs if d.category_id})
            cat_map = {}
            if category_ids:
                cat_result = await session.execute(
                    select(Category).where(Category.id.in_(category_ids))
                )
                categories = cat_result.scalars().all()
                cat_map = {c.id: c for c in categories}

            # Step 4: Build VO list preserving access record order
            vos = []
            for access in access_records:
                doc = doc_map.get(access.document_id)
                if not doc:
                    continue

                cat = cat_map.get(doc.category_id) if doc.category_id else None

                vo = DocumentAccessVO(
                    id=str(access.id),
                    userId=str(access.user_id),
                    documentId=str(access.document_id),
                    documentTitle=access.document_title or doc.title,
                    summary=doc.summary,
                    categoryName=cat.category_name if cat else access.category_name,
                    authorName=doc.author_name,
                    accessTime=access.access_time.strftime("%Y-%m-%dT%H:%M:%S") if access.access_time else None,
                    status=doc.status,
                )
                vos.append(vo)

            return vos

    @staticmethod
    async def delete_access(user_id: int, doc_id: int) -> None:
        """删除用户对指定文档的单条访问记录。

        处理流程：
        1. 查找用户-文档对的访问记录
        2. 软删除该记录

        Args:
            user_id: 用户ID
            doc_id: 文档ID

        Raises:
            NotFoundException: 访问记录不存在
        """
        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentAccess).where(
                    and_(
                        DocumentAccess.user_id == user_id,
                        DocumentAccess.document_id == doc_id,
                        DocumentAccess.deleted == 0,
                    )
                )
            )
            access = result.scalar_one_or_none()
            if not access:
                raise NotFoundException("访问记录不存在")

            access.deleted = 1
            await session.flush()
            logger.info(f"Deleted access record: user={user_id}, doc={doc_id}")

    @staticmethod
    async def clear_access(user_id: int) -> None:
        """清空用户的所有访问历史记录。

        将指定用户的所有访问记录标记为软删除。

        Args:
            user_id: 用户ID
        """
        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            await session.execute(
                DocumentAccess.__table__.update()
                .where(DocumentAccess.user_id == user_id)
                .values(deleted=1)
            )
            await session.flush()
            logger.info(f"Cleared all access records for user={user_id}")

    @staticmethod
    async def batch_delete_by_document(doc_ids: List[int]) -> None:
        """批量删除指定文档的所有访问记录。

        在文档批量删除时调用，级联清理关联的访问记录。

        Args:
            doc_ids: 文档ID列表
        """
        if not doc_ids:
            return

        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            await session.execute(
                DocumentAccess.__table__.update()
                .where(DocumentAccess.document_id.in_(doc_ids))
                .values(deleted=1)
            )
            await session.flush()
            logger.info(
                f"Soft-deleted access records for {len(doc_ids)} documents"
            )

    @staticmethod
    async def get_access_count(user_id: int) -> int:
        """获取用户的访问记录总数。

        统计指定用户的活跃访问记录数量。

        Args:
            user_id: 用户ID

        Returns:
            用户的访问记录总数
        """
        async with db_manager.get_session(DocumentAccessService.DB_NAME) as session:
            result = await session.execute(
                select(func.count(DocumentAccess.id)).where(
                    and_(
                        DocumentAccess.user_id == user_id,
                        DocumentAccess.deleted == 0,
                    )
                )
            )
            count = result.scalar()
            return count or 0
