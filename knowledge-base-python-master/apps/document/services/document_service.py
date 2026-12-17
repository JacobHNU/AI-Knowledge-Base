"""文档核心服务 —— 文档的 CRUD、查询、发布、生命周期管理。

匹配 Java DocumentService，管理 kb_document 表的完整业务流程。
同时协调 MongoDB 内容存储、自动保存、点赞/收藏状态等跨模块操作。
"""
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, update, and_, or_, func, desc, asc
from loguru import logger

from common.database import db_manager
from common.mongo import MongoManager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode, PageResult
from common.enums import DocumentStatus, LikeTargetType
from common.serializer import model_to_dict
from apps.document.models import (
    Document,
    Category,
    Tag,
    UserFavorite,
    # TODO: kb_like table does not exist in DB yet
    # Like,
)
from apps.document.mongo_models import DocumentContent, AutoSaveHistory
from apps.document.schemas.document import (
    DocumentCreateDTO,
    DocumentUpdateDTO,
    DocumentQueryDTO,
    DocumentVO,
    DocumentListVO,
    AutoSaveDTO,
    AutoSaveHistoryVO,
)
from apps.document.services.document_content_service import DocumentContentService
from apps.document.services.category_service import CategoryService
from apps.document.services.like_service import LikeService
from apps.document.services.document_access_service import DocumentAccessService
from apps.document.services.document_version_service import DocumentVersionService


class DocumentService:
    """文档核心服务 —— 实现文档完整的生命周期管理。

    涵盖文档的创建（MySQL + MongoDB 双写）、更新、软删除、
    发布/归档状态流转、分页查询、自动保存、点赞/收藏、
    相邻文档导航、文档导出及自动保存状态更新等功能。
    """

    DB_NAME = "document"

    # ──────────────────────────────────────────────
    #  Create / Update / Get / Delete
    # ──────────────────────────────────────────────

    @staticmethod
    async def create_document(
        dto: DocumentCreateDTO, author_id: int, author_name: str
    ) -> Document:
        """创建新文档。

        处理流程：
        1. 如果指定了分类，验证分类存在
        2. 在 MySQL kb_document 表中创建文档记录
        3. 如果提供了正文内容，写入 MongoDB document_content 集合
        4. 将 MongoDB content_id 回写到 MySQL 文档记录
        5. 如果指定了分类，递增该分类的 document_count

        Args:
            dto: 文档创建请求数据
            author_id: 作者用户ID
            author_name: 作者用户名

        Returns:
            创建成功的 Document ORM 对象

        Raises:
            NotFoundException: 指定的分类不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            # Validate category if provided
            if dto.category_id:
                cat_result = await session.execute(
                    select(Category).where(
                        and_(Category.id == dto.category_id, Category.deleted == 0)
                    )
                )
                if not cat_result.scalar_one_or_none():
                    raise NotFoundException("分类不存在")

            # Create MySQL record
            document = Document(
                title=dto.title,
                summary=dto.summary,
                is_public=dto.is_public,
                status=dto.status,
                document_type=dto.document_type,
                file_path=dto.file_path,
                file_size=dto.file_size,
                file_extension=dto.file_extension,
                mime_type=dto.mime_type,
                category_id=dto.category_id,
                team_id=dto.team_id,
                tags=dto.tags,
                is_top=dto.is_top,
                is_recommend=dto.is_recommend,
                cover_image=dto.cover_image,
                source=dto.source,
                source_url=dto.source_url,
                allow_comment=dto.allow_comment,
                sort=dto.sort,
                remark=dto.remark,
                author_id=author_id,
                author_name=author_name,
                create_by=author_id,
                update_by=author_id,
            )
            session.add(document)
            await session.flush()

            # Save content to MongoDB and link content_id back to MySQL
            if dto.content:
                content_id = await DocumentContentService.save_content(
                    document.id, dto.content
                )
                document.content_id = content_id
                document.content_length = len(dto.content)

            # Increment category document_count
            if document.category_id:
                await CategoryService.increment_document_count(
                    document.category_id, 1
                )

            await session.flush()
            await session.refresh(document)

            logger.info(
                f"Created document: id={document.id}, title={document.title}, author={author_name}"
            )
            return document

    @staticmethod
    async def update_document(
        doc_id: int, dto: DocumentUpdateDTO, user_id: int
    ) -> Document:
        """更新文档字段。

        处理流程：
        1. 查找并验证文档存在
        2. 如果变更了分类，验证目标分类存在
        3. 将 DTO 中的非 None 字段更新到文档记录（content 除外）
        4. 如果提供了 content 字段，更新 MongoDB 中的文档正文
        5. 如果分类发生变化，更新新旧分类的 document_count

        Args:
            doc_id: 文档ID
            dto: 文档更新请求数据（仅更新非 None 字段）
            user_id: 操作用户ID

        Returns:
            更新后的 Document ORM 对象

        Raises:
            NotFoundException: 文档不存在或目标分类不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Validate category if changed
            old_category_id = document.category_id
            if (
                dto.category_id is not None
                and dto.category_id != old_category_id
            ):
                if dto.category_id > 0:
                    cat_result = await session.execute(
                        select(Category).where(
                            and_(
                                Category.id == dto.category_id,
                                Category.deleted == 0,
                            )
                        )
                    )
                    if not cat_result.scalar_one_or_none():
                        raise NotFoundException("分类不存在")

            # Apply field updates (exclude content - handled separately)
            update_data = dto.model_dump(exclude_unset=True)
            content_text = update_data.pop("content", None)

            for field, value in update_data.items():
                if value is not None:
                    setattr(document, field, value)

            document.update_by = user_id
            document.updated_at = datetime.utcnow()

            # Update MongoDB content if provided
            if content_text is not None:
                if document.content_id:
                    await DocumentContentService.save_content(
                        doc_id, content_text
                    )
                else:
                    content_id = await DocumentContentService.save_content(
                        doc_id, content_text
                    )
                    document.content_id = content_id
                document.content_length = len(content_text)

            await session.flush()

            # Update category document_count if category changed
            if (
                dto.category_id is not None
                and dto.category_id != old_category_id
            ):
                if old_category_id:
                    await CategoryService.increment_document_count(
                        old_category_id, -1
                    )
                if dto.category_id:
                    await CategoryService.increment_document_count(
                        dto.category_id, 1
                    )

            await session.refresh(document)
            logger.info(
                f"Updated document: id={doc_id}, user={user_id}"
            )
            return document

    @staticmethod
    async def get_document_with_content(
        document_id: int,
        user_id: Optional[int] = None,
    ) -> dict:
        """获取文档详情（含内容和用户状态）- get_document 的别名。

        Args:
            document_id: 文档ID
            user_id: 当前用户ID（用于点赞/收藏状态查询）

        Returns:
            文档详情字典
        """
        return await DocumentService.get_document(document_id, user_id)

    @staticmethod
    async def get_document(
        doc_id: int,
        current_user_id: Optional[int] = None,
    ) -> dict:
        """根据ID获取文档详情。

        处理流程：
        1. 查找并验证文档存在
        2. 递增文档的 view_count 浏览计数
        3. 解析分类名称（通过 category_id 关联查询）
        4. 从 MongoDB 加载文档正文内容
        5. 查询当前用户的点赞状态和收藏状态
        6. 记录用户访问历史

        Args:
            doc_id: 文档ID
            current_user_id: 当前登录用户ID（可选，用于点赞/收藏状态查询）

        Returns:
            文档详情字典，包含正文内容、分类名称、点赞/收藏状态等信息

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Increment view count (use instance value, not column expression)
            document.view_count = (document.view_count or 0) + 1
            await session.flush()
            await session.refresh(document)

            # Build response dict from model
            result_dict = model_to_dict(document)

            # Resolve category name
            if document.category_id:
                cat_result = await session.execute(
                    select(Category.category_name).where(
                        and_(
                            Category.id == document.category_id,
                            Category.deleted == 0,
                        )
                    )
                )
                row = cat_result.first()
                if row:
                    result_dict["categoryName"] = row[0]

            # Resolve MongoDB content
            if document.content_id:
                result_dict["content"] = await DocumentContentService.get_content(
                    document.content_id
                )

            # Check like/favorite status if user_id provided
            if current_user_id:
                result_dict["isLiked"] = await LikeService.is_liked(doc_id, current_user_id)
                result_dict["isFavorited"] = await DocumentService._is_favorited(
                    current_user_id, doc_id
                )

            # Record access history
            if current_user_id:
                try:
                    await DocumentAccessService.record_access(
                        current_user_id, doc_id, document.title
                    )
                except Exception as e:
                    logger.warning(f"Failed to record access: {e}")

            return result_dict

    @staticmethod
    async def delete_document(doc_id: int, user_id: int) -> None:
        """软删除文档及其关联记录。

        处理流程：
        1. 查找并验证文档存在
        2. 软删除文档记录（设置 deleted=1）
        3. 软删除 MongoDB 中的文档正文内容
        4. 递减所属分类的 document_count
        5. 级联软删除该文档的所有版本记录

        Args:
            doc_id: 文档ID
            user_id: 操作用户ID

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            old_category_id = document.category_id

            # Soft-delete document
            document.deleted = 1
            document.update_by = user_id
            document.updated_at = datetime.utcnow()

            # Soft-delete MongoDB content
            if document.content_id:
                await DocumentContentService.delete_content(document.content_id)

            # Decrement category document_count
            if old_category_id:
                await CategoryService.increment_document_count(
                    old_category_id, -1
                )

            # Soft-delete versions
            await DocumentVersionService.delete_versions_by_document(doc_id)

            await session.flush()
            logger.info(f"Deleted document: id={doc_id}, user={user_id}")

    @staticmethod
    async def batch_delete_documents(
        doc_ids: List[int], user_id: int
    ) -> int:
        """批量软删除文档。

        处理流程：
        1. 查询所有指定ID的活跃文档
        2. 逐条软删除文档及其关联内容、版本记录
        3. 批量软删除 MongoDB 中的文档正文
        4. 递减各文档所属分类的 document_count

        Args:
            doc_ids: 文档ID列表
            user_id: 操作用户ID

        Returns:
            实际删除的文档数量
        """
        if not doc_ids:
            return 0

        deleted_count = 0
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id.in_(doc_ids), Document.deleted == 0)
                )
            )
            documents = result.scalars().all()

            for document in documents:
                old_category_id = document.category_id

                document.deleted = 1
                document.update_by = user_id
                document.updated_at = datetime.utcnow()

                if document.content_id:
                    await DocumentContentService.delete_content(
                        document.content_id
                    )

                if old_category_id:
                    await CategoryService.increment_document_count(
                        old_category_id, -1
                    )

                deleted_count += 1

            # Soft-delete batch content
            await DocumentContentService.batch_delete_contents(doc_ids)

            # Soft-delete versions
            for doc_id in doc_ids:
                await DocumentVersionService.delete_versions_by_document(doc_id)

            await session.flush()
            logger.info(
                f"Batch deleted {deleted_count} documents, user={user_id}"
            )
            return deleted_count

    # ──────────────────────────────────────────────
    #  Page / Query
    # ──────────────────────────────────────────────

    @staticmethod
    async def page_documents(
        query: DocumentQueryDTO,
        current_user_id: Optional[int] = None,
    ) -> PageResult:
        """动态分页查询文档列表。

        处理流程：
        1. 构建多维度过滤条件（关键词、标题、分类、状态、类型、标签、时间范围等）
        2. 分类筛选支持递归子分类查询
        3. 标签筛选支持逗号分隔的多标签 OR 匹配
        4. 按指定字段和方向排序后分页查询
        5. 批量解析分类名称

        Args:
            query: 文档查询参数，包含分页、筛选、排序等条件
            current_user_id: 当前登录用户ID（预留，用于权限过滤等扩展）

        Returns:
            分页结果，records 中包含 DocumentListVO 列表
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            conditions = [Document.deleted == 0]

            # Keyword search in title and summary
            if query.keyword:
                like_pattern = f"%{query.keyword}%"
                conditions.append(
                    or_(
                        Document.title.like(like_pattern),
                        Document.summary.like(like_pattern),
                    )
                )

            # Title fuzzy match
            if query.title:
                conditions.append(
                    Document.title.like(f"%{query.title}%")
                )

            # Category filter (include recursive children)
            if query.category_id:
                category_ids = await CategoryService.get_all_descendant_ids(
                    query.category_id
                )
                conditions.append(Document.category_id.in_(category_ids))

            # Other filters
            if query.status is not None:
                conditions.append(Document.status == query.status)
            if query.document_type is not None:
                conditions.append(Document.document_type == query.document_type)
            if query.team_id is not None:
                conditions.append(Document.team_id == query.team_id)
            if query.author_id is not None:
                conditions.append(Document.author_id == query.author_id)
            if query.is_public is not None:
                conditions.append(Document.is_public == query.is_public)
            if query.is_top is not None:
                conditions.append(Document.is_top == query.is_top)
            if query.is_recommend is not None:
                conditions.append(Document.is_recommend == query.is_recommend)

            # Tags filter (comma-separated)
            if query.tags:
                tag_conditions = []
                for tag in query.tags.split(","):
                    tag = tag.strip()
                    if tag:
                        tag_conditions.append(
                            Document.tags.like(f"%{tag}%")
                        )
                if tag_conditions:
                    conditions.append(or_(*tag_conditions))

            # Time range filter
            if query.start_time:
                conditions.append(Document.created_at >= query.start_time)
            if query.end_time:
                conditions.append(Document.created_at <= query.end_time)

            # Count total
            count_stmt = select(func.count(Document.id)).where(
                and_(*conditions)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # Sort
            sort_map = {
                "created_at": Document.created_at,
                "createdAt": Document.created_at,
                "updated_at": Document.updated_at,
                "updatedAt": Document.updated_at,
                "view_count": Document.view_count,
                "viewCount": Document.view_count,
                "like_count": Document.like_count,
                "likeCount": Document.like_count,
                "favorite_count": Document.favorite_count,
                "favoriteCount": Document.favorite_count,
                "comment_count": Document.comment_count,
                "commentCount": Document.comment_count,
                "sort": Document.sort,
                "publish_time": Document.publish_time,
                "publishTime": Document.publish_time,
            }
            sort_col = sort_map.get(
                query.sort_field, Document.updated_at
            )
            order_fn = desc if query.sort_order == "desc" else asc
            order_by = order_fn(sort_col)

            # Fetch records
            offset = (query.current - 1) * query.size
            stmt = (
                select(Document)
                .where(and_(*conditions))
                .order_by(order_by)
                .offset(offset)
                .limit(query.size)
            )
            result = await session.execute(stmt)
            documents = result.scalars().all()

            # Resolve category names
            cat_ids = list(
                {d.category_id for d in documents if d.category_id}
            )
            cat_names = {}
            if cat_ids:
                cat_result = await session.execute(
                    select(Category.id, Category.category_name).where(
                        Category.id.in_(cat_ids)
                    )
                )
                for row in cat_result:
                    cat_names[row[0]] = row[1]

            # Build VOs
            records = []
            for doc in documents:
                d = model_to_dict(doc)
                d["categoryName"] = cat_names.get(doc.category_id)
                records.append(d)

            return PageResult.of(query.current, query.size, total, records)

    # ──────────────────────────────────────────────
    #  Publish / Archive
    # ──────────────────────────────────────────────

    @staticmethod
    async def publish_document(doc_id: int) -> Document:
        """发布文档。

        处理流程：
        1. 查找并验证文档存在
        2. 将文档状态设置为 PUBLISHED（已发布）
        3. 记录当前时间为发布时间

        Args:
            doc_id: 文档ID

        Returns:
            发布后的 Document ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            document.status = DocumentStatus.PUBLISHED
            document.publish_time = datetime.utcnow()
            await session.flush()
            await session.refresh(document)
            logger.info(f"Published document: id={doc_id}")
            return document

    @staticmethod
    async def archive_document(doc_id: int) -> Document:
        """归档文档。

        处理流程：
        1. 查找并验证文档存在
        2. 将文档状态设置为 ARCHIVED（已归档）

        Args:
            doc_id: 文档ID

        Returns:
            归档后的 Document ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            document.status = DocumentStatus.ARCHIVED
            await session.flush()
            await session.refresh(document)
            logger.info(f"Archived document: id={doc_id}")
            return document

    @staticmethod
    async def batch_update_status(
        doc_ids: List[int], status: int
    ) -> int:
        """批量更新文档状态。

        处理流程：
        1. 查询所有指定ID的活跃文档
        2. 逐条更新文档状态
        3. 如果目标状态为 PUBLISHED，同时更新发布时间

        Args:
            doc_ids: 文档ID列表
            status: 目标状态（0=草稿, 1=已发布, 2=已归档）

        Returns:
            实际更新的文档数量
        """
        if not doc_ids:
            return 0

        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id.in_(doc_ids), Document.deleted == 0)
                )
            )
            documents = result.scalars().all()

            now = datetime.utcnow()
            count = 0
            for doc in documents:
                doc.status = status
                if status == DocumentStatus.PUBLISHED:
                    doc.publish_time = now
                count += 1

            await session.flush()
            logger.info(
                f"Batch updated status to {status} for {count} documents"
            )
            return count

    @staticmethod
    async def move_document(doc_id: int, target_category_id: int) -> None:
        """将文档移动到另一个分类。

        处理流程：
        1. 查找并验证文档存在
        2. 验证目标分类存在
        3. 更新文档的 category_id
        4. 递减原分类的 document_count
        5. 递增目标分类的 document_count

        Args:
            doc_id: 文档ID
            target_category_id: 目标分类ID

        Raises:
            NotFoundException: 文档不存在或目标分类不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Validate target category
            if target_category_id > 0:
                cat_result = await session.execute(
                    select(Category).where(
                        and_(
                            Category.id == target_category_id,
                            Category.deleted == 0,
                        )
                    )
                )
                if not cat_result.scalar_one_or_none():
                    raise NotFoundException("目标分类不存在")

            old_category_id = document.category_id
            document.category_id = target_category_id
            await session.flush()

            # Update category counts
            if old_category_id:
                await CategoryService.increment_document_count(
                    old_category_id, -1
                )
            if target_category_id:
                await CategoryService.increment_document_count(
                    target_category_id, 1
                )

            logger.info(f"Moved doc={doc_id} from cat={old_category_id} to cat={target_category_id}")

    # ──────────────────────────────────────────────
    #  Auto-Save
    # ──────────────────────────────────────────────

    @staticmethod
    async def auto_save_document(dto, user_id: int) -> int:
        """自动保存文档草稿 - 对应 Java DocumentServiceImpl.autoSaveDocument()。

        处理流程：
        1. 若 dto.id 不为空，更新已有文档（title, summary, category, team, tags）
        2. 若 dto.id 为空，查找最近 5 分钟内同作者的草稿以复用，
           否则创建新草稿记录
        3. 强制状态为草稿（status=0），不触发搜索引擎索引
        4. 异步保存自动保存快照到 MongoDB auto_save_history

        Args:
            dto: AutoSaveDTO（id, title, content, summary, categoryId, teamId, tags）
            user_id: 当前用户 ID

        Returns:
            int: 文档 ID
        """
        from datetime import timedelta

        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            if dto.id:
                # 更新已有文档
                values = {"status": 0}
                if dto.title is not None:
                    values["title"] = dto.title
                if dto.summary is not None:
                    values["summary"] = dto.summary
                if dto.categoryId is not None:
                    values["category_id"] = dto.categoryId
                if dto.teamId is not None:
                    values["team_id"] = dto.teamId
                if dto.tags is not None:
                    values["tags"] = dto.tags

                await session.execute(
                    update(Document)
                    .where(Document.id == dto.id)
                    .values(**values)
                )
                document_id = dto.id
                logger.info(f"[自动保存] 更新已有文档: doc_id={document_id}")
            else:
                # 查找最近 5 分钟内同作者的草稿以复用
                recent_cutoff = datetime.utcnow() - timedelta(minutes=5)
                result = await session.execute(
                    select(Document)
                    .where(
                        Document.author_id == user_id,
                        Document.status == 0,
                        Document.created_at >= recent_cutoff,
                    )
                    .order_by(Document.created_at.desc())
                    .limit(1)
                )
                recent_draft = result.scalar_one_or_none()

                if recent_draft:
                    # 复用在有效期内的草稿
                    document_id = recent_draft.id
                    values = {"status": 0}
                    if dto.title is not None:
                        values["title"] = dto.title
                    if dto.summary is not None:
                        values["summary"] = dto.summary
                    if dto.categoryId is not None:
                        values["category_id"] = dto.categoryId
                    if dto.teamId is not None:
                        values["team_id"] = dto.teamId
                    if dto.tags is not None:
                        values["tags"] = dto.tags
                    await session.execute(
                        update(Document)
                        .where(Document.id == document_id)
                        .values(**values)
                    )
                    logger.info(f"[自动保存] 复用最近草稿: doc_id={document_id}")
                else:
                    # 创建新草稿
                    doc = Document(
                        title=dto.title or "未命名草稿",
                        content="",
                        summary=dto.summary or "",
                        status=0,
                        document_type=1,
                        category_id=dto.categoryId,
                        team_id=dto.teamId,
                        tags=dto.tags or "",
                        author_id=user_id,
                        author_name="",
                        is_public=0,
                        is_top=0,
                        is_recommend=0,
                        allow_comment=1,
                        sort=0,
                    )
                    session.add(doc)
                    await session.flush()
                    document_id = doc.id
                    logger.info(f"[自动保存] 创建新草稿: doc_id={document_id}")

            await session.flush()

        # 异步保存 MongoDB 自动保存快照（若有内容）
        if dto.content:
            try:
                collection = MongoManager.get_auto_save_history()
                content_preview = dto.content[:200] if dto.content else ""
                doc = {
                    "document_id": document_id,
                    "title": dto.title or "",
                    "content": dto.content,
                    "content_preview": content_preview,
                    "content_length": len(dto.content or ""),
                    "author_id": user_id,
                    "saved_at": datetime.utcnow(),
                    "deleted": False,
                }
                await collection.insert_one(doc)
                logger.info(f"[自动保存] MongoDB 快照已保存: doc_id={document_id}")
            except Exception as e:
                logger.warning(f"[自动保存] MongoDB 快照保存失败: doc_id={document_id}, error={e}")

        return document_id

    @staticmethod
    async def get_auto_save_history(
        doc_id: int, query  # PageParam-like with current/size
    ) -> PageResult:
        """分页查询文档的自动保存历史记录。

        处理流程：
        1. 统计该文档的自动保存记录总数
        2. 按 saved_at 降序分页查询 MongoDB auto_save_history 集合
        3. 组装为 AutoSaveHistoryVO 列表

        Args:
            doc_id: 文档ID
            query: 分页参数对象（包含 current、size 属性）

        Returns:
            分页结果，records 中包含 AutoSaveHistoryVO 列表
        """
        collection = MongoManager.get_auto_save_history()

        # Count
        count_filter = {"document_id": doc_id, "deleted": False}
        total = await collection.count_documents(count_filter)

        # Fetch
        current = getattr(query, "current", 1)
        size = getattr(query, "size", 10)
        skip = (current - 1) * size

        cursor = (
            collection.find({"document_id": doc_id, "deleted": False})
            .sort("saved_at", -1)
            .skip(skip)
            .limit(size)
        )
        records = []
        async for doc in cursor:
            records.append(
                AutoSaveHistoryVO(
                    id=str(doc.get("_id")),
                    document_id=doc.get("document_id", 0),
                    title=doc.get("title", ""),
                    content=doc.get("content"),
                    content_preview=doc.get("content_preview"),
                    content_length=doc.get("content_length", 0),
                    author_id=doc.get("author_id"),
                    saved_at=doc.get("saved_at"),
                )
            )

        return PageResult.of(current, size, total, records)

    @staticmethod
    async def dismiss_auto_save(user_id: int) -> None:
        """放弃当前用户的所有自动保存草稿。

        对应 Java DocumentServiceImpl.dismissAutoSaveDrafts()。
        将当前用户所有草稿（status=0）的 auto_save_dismissed 设置为 1，
        前端不再弹出"检测到自动保存内容，是否恢复？"的提示。

        Args:
            user_id: 用户ID
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            await session.execute(
                update(Document)
                .where(Document.author_id == user_id, Document.status == 0)
                .values(auto_save_dismissed=1)
            )
            await session.flush()

    # ──────────────────────────────────────────────
    #  Like / Favorite
    # ──────────────────────────────────────────────

    @staticmethod
    async def like_document(
        doc_id: int, user_id: int, user_name: str
    ) -> bool:
        """切换文档的点赞状态。

        处理流程：
        1. 验证文档存在
        2. 委托 LikeService.toggle_like 执行点赞/取消点赞操作

        Args:
            doc_id: 文档ID
            user_id: 操作用户ID
            user_name: 操作用户名

        Returns:
            True 表示本次操作是点赞，False 表示本次操作是取消点赞

        Raises:
            NotFoundException: 文档不存在
        """
        # Validate document exists
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            if not result.scalar_one_or_none():
                raise NotFoundException("文档不存在")

        return await LikeService.toggle_like(
            doc_id, LikeTargetType.DOCUMENT, user_id, user_name
        )

    @staticmethod
    async def favorite_document(doc_id: int, user_id: int) -> bool:
        """切换文档的收藏状态。

        处理流程：
        1. 验证文档存在
        2. 检查用户是否已收藏该文档
        3. 如果已收藏，取消收藏：软删除 UserFavorite 记录并递减文档 favorite_count
        4. 如果未收藏，添加收藏：创建 UserFavorite 记录并递增文档 favorite_count

        Args:
            doc_id: 文档ID
            user_id: 操作用户ID

        Returns:
            True 表示本次操作是收藏，False 表示本次操作是取消收藏

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            # Validate document exists
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Check if already favorited
            fav_result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == doc_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            existing = fav_result.scalar_one_or_none()

            if existing:
                # Unfavorite
                existing.deleted = 1
                document.favorite_count = Document.favorite_count - 1
                await session.flush()
                logger.info(
                    f"Unfavorited doc={doc_id}, user={user_id}"
                )
                return False
            else:
                # Favorite
                favorite = UserFavorite(
                    user_id=user_id,
                    document_id=doc_id,
                    document_title=document.title,
                    document_category_id=document.category_id,
                    document_summary=document.summary,
                    document_author_name=document.author_name,
                    favorite_time=datetime.utcnow(),
                )
                session.add(favorite)
                document.favorite_count = Document.favorite_count + 1
                await session.flush()
                logger.info(
                    f"Favorited doc={doc_id}, user={user_id}"
                )
                return True

    # ──────────────────────────────────────────────
    #  Neighbors / Navigation
    # ──────────────────────────────────────────────

    @staticmethod
    async def get_document_neighbors(doc_id: int) -> dict:
        """获取文档的上一篇和下一篇。

        与 Java DocumentServiceImpl.getDocumentNeighbors 完全一致：
        - 按 (is_top, sort, publish_time) 元组排序
        - prev: 在当前文档之前（元组值更大），取大于当前的最小值
        - next: 在当前文档之后（元组值更小），取小于当前的最大值
        - 仅返回 prevId/prevTitle/nextId/nextTitle 四个字段

        Args:
            doc_id: 文档ID

        Returns:
            { prevId, prevTitle, nextId, nextTitle } — DocumentNeighborVO

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            current = result.scalar_one_or_none()
            if not current:
                raise NotFoundException("文档不存在")

            is_top = current.is_top or 0
            sort_val = current.sort or 0
            publish_time = current.publish_time or datetime.utcnow()

            # Prev: 元组大于当前，取 ASC 排序的第一条（最小的"下一个"）
            prev_result = await session.execute(
                select(Document.id, Document.title)
                .where(
                    and_(
                        Document.deleted == 0,
                        or_(
                            Document.is_top > is_top,
                            and_(
                                Document.is_top == is_top,
                                Document.sort > sort_val,
                            ),
                            and_(
                                Document.is_top == is_top,
                                Document.sort == sort_val,
                                Document.publish_time > publish_time,
                            ),
                        ),
                    )
                )
                .order_by(
                    asc(Document.is_top), asc(Document.sort), asc(Document.publish_time),
                )
                .limit(1)
            )
            prev_row = prev_result.one_or_none()

            # Next: 元组小于当前，取 DESC 排序的第一条（最大的"上一个"）
            next_result = await session.execute(
                select(Document.id, Document.title)
                .where(
                    and_(
                        Document.deleted == 0,
                        or_(
                            Document.is_top < is_top,
                            and_(
                                Document.is_top == is_top,
                                Document.sort < sort_val,
                            ),
                            and_(
                                Document.is_top == is_top,
                                Document.sort == sort_val,
                                Document.publish_time < publish_time,
                            ),
                        ),
                    )
                )
                .order_by(
                    desc(Document.is_top), desc(Document.sort), desc(Document.publish_time),
                )
                .limit(1)
            )
            next_row = next_result.one_or_none()

            return {
                "prevId": prev_row[0] if prev_row else None,
                "prevTitle": prev_row[1] if prev_row else None,
                "nextId": next_row[0] if next_row else None,
                "nextTitle": next_row[1] if next_row else None,
            }

    # ──────────────────────────────────────────────
    #  Export
    # ──────────────────────────────────────────────

    @staticmethod
    async def export_document(doc_id: int, fmt: str = "markdown") -> dict:
        """导出文档为指定格式。

        处理流程：
        1. 查找并验证文档存在
        2. 从 MongoDB 加载文档正文内容
        3. 根据导出格式进行转换（markdown 原样输出、html 转换、plain text 去格式化）

        Args:
            doc_id: 文档ID
            fmt: 导出格式，支持 markdown（默认）、html、text

        Returns:
            包含 'content'、'title'、'format' 键的字典

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

        # Load content from MongoDB
        content = None
        if document.content_id:
            content = await DocumentContentService.get_content(
                document.content_id
            )
        content = content or ""

        if fmt == "html":
            # Simple Markdown-to-HTML conversion
            content = DocumentService._markdown_to_html(content)
        elif fmt == "text":
            content = DocumentService._strip_markdown(content)

        d = model_to_dict(document)
        d["content"] = content
        d["format"] = fmt
        return d

    # ──────────────────────────────────────────────
    #  Favorite queries
    # ──────────────────────────────────────────────

    @staticmethod
    async def get_user_favorites(
        user_id: int, page_param
    ) -> PageResult:
        """分页查询用户的收藏列表。

        处理流程：
        1. 按用户ID查询 kb_user_favorite 表
        2. 按收藏时间降序排序
        3. 分页获取结果并转换为 UserFavoriteVO

        Args:
            user_id: 用户ID
            page_param: 分页参数对象（包含 current、size、sort_order 属性）

        Returns:
            分页结果，records 中包含 UserFavoriteVO 列表
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            conditions = [
                UserFavorite.user_id == user_id,
                UserFavorite.deleted == 0,
            ]

            count_stmt = select(func.count(UserFavorite.id)).where(
                and_(*conditions)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            sort_fn = (
                desc(UserFavorite.favorite_time)
                if getattr(page_param, "sort_order", "desc") == "desc"
                else asc(UserFavorite.favorite_time)
            )

            offset = (page_param.current - 1) * page_param.size
            result = await session.execute(
                select(UserFavorite)
                .where(and_(*conditions))
                .order_by(sort_fn)
                .offset(offset)
                .limit(page_param.size)
            )
            favorites = result.scalars().all()

            from apps.document.schemas.favorite import UserFavoriteVO

            records = [model_to_dict(f) for f in favorites]

            return PageResult.of(
                page_param.current, page_param.size, total, records
            )

    # ──────────────────────────────────────────────
    #  Private helpers
    # ──────────────────────────────────────────────

    @staticmethod
    async def _is_favorited(user_id: int, doc_id: int) -> bool:
        """检查用户是否已收藏某篇文档。

        Args:
            user_id: 用户ID
            doc_id: 文档ID

        Returns:
            True 表示已收藏，False 表示未收藏
        """
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            result = await session.execute(
                select(UserFavorite).where(
                    and_(
                        UserFavorite.user_id == user_id,
                        UserFavorite.document_id == doc_id,
                        UserFavorite.deleted == 0,
                    )
                )
            )
            return result.scalar_one_or_none() is not None

    @staticmethod
    def _markdown_to_html(md_text: str) -> str:
        """将 Markdown 文本转换为 HTML（无外部依赖的基础实现）。

        支持的语法：
        - 标题（h1-h6）
        - 代码块（```...```）
        - 无序列表（-、*、+）
        - 粗体（**text**）和斜体（*text*）
        - 行内代码（`code`）
        - 图片（![alt](url)）和链接（[text](url)）
        - 水平分割线（---、***、___）

        Args:
            md_text: Markdown 格式文本

        Returns:
            转换后的 HTML 字符串
        """
        import re

        lines = md_text.split("\n")
        html_lines = []
        in_code_block = False
        in_list = False

        for i, line in enumerate(lines):
            # Code blocks
            if line.strip().startswith("```"):
                if in_code_block:
                    html_lines.append("</code></pre>")
                    in_code_block = False
                else:
                    html_lines.append("<pre><code>")
                    in_code_block = True
                continue

            if in_code_block:
                html_lines.append(line)
                continue

            # Headers
            if line.startswith("###### "):
                html_lines.append(f"<h6>{line[7:]}</h6>")
                continue
            if line.startswith("##### "):
                html_lines.append(f"<h5>{line[6:]}</h5>")
                continue
            if line.startswith("#### "):
                html_lines.append(f"<h4>{line[5:]}</h4>")
                continue
            if line.startswith("### "):
                html_lines.append(f"<h3>{line[4:]}</h3>")
                continue
            if line.startswith("## "):
                html_lines.append(f"<h2>{line[3:]}</h2>")
                continue
            if line.startswith("# "):
                html_lines.append(f"<h1>{line[2:]}</h1>")
                continue

            # Horizontal rule
            if line.strip() in ("---", "***", "___"):
                html_lines.append("<hr>")
                continue

            # Unordered list
            if re.match(r"^[\-\*\+]\s", line):
                if not in_list:
                    html_lines.append("<ul>")
                    in_list = True
                html_lines.append(f"<li>{line[2:]}</li>")
                continue
            else:
                if in_list:
                    html_lines.append("</ul>")
                    in_list = False

            # Bold and italic
            display = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", line)
            display = re.sub(r"__(.+?)__", r"<strong>\1</strong>", display)
            display = re.sub(r"\*(.+?)\*", r"<em>\1</em>", display)
            display = re.sub(r"_(.+?)_", r"<em>\1</em>", display)

            # Inline code
            display = re.sub(r"`(.+?)`", r"<code>\1</code>", display)

            # Images
            display = re.sub(
                r"!\[(.*?)\]\((.*?)\)",
                r'<img src="\2" alt="\1">',
                display,
            )

            # Links
            display = re.sub(
                r"\[(.*?)\]\((.*?)\)",
                r'<a href="\2">\1</a>',
                display,
            )

            if display.strip() == "":
                html_lines.append("<br>")
            else:
                html_lines.append(f"<p>{display}</p>")

        if in_list:
            html_lines.append("</ul>")
        if in_code_block:
            html_lines.append("</code></pre>")

        return "\n".join(html_lines)

    @staticmethod
    def _strip_markdown(md_text: str) -> str:
        """去除 Markdown 格式标记，生成纯文本。

        处理流程：
        1. 移除代码块（```...```）
        2. 移除行内代码标记（`...`）
        3. 将链接和图片替换为纯文本
        4. 去除标题标记（#）
        5. 去除粗体/斜体标记（**、__、*、_）
        6. 去除列表标记和引用标记

        Args:
            md_text: Markdown 格式文本

        Returns:
            去格式化后的纯文本字符串
        """
        import re

        text = re.sub(r"```[\s\S]*?```", "", md_text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
        text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
        text = re.sub(r"(\*|_)(.+?)\1", r"\2", text)
        text = re.sub(r"^[\-\*\+]\s+", "", text, flags=re.MULTILINE)
        text = re.sub(r"^>\s+", "", text, flags=re.MULTILINE)
        text = text.strip()

        return text

    # ──────────────────────────────────────────────
    #  Upload and create document from file
    # ──────────────────────────────────────────────

    TEXT_EXTENSIONS = {
        ".txt", ".md", ".markdown", ".py", ".js", ".ts", ".jsx", ".tsx",
        ".java", ".kt", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
        ".json", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg",
        ".csv", ".tsv", ".sql", ".sh", ".bash", ".zsh",
        ".html", ".css", ".scss", ".less", ".vue", ".svelte",
    }

    @staticmethod
    async def upload_and_create_document(
        file_name: str,
        file_bytes: bytes,
        mime_type: str,
        title: Optional[str] = None,
        category_id: Optional[int] = None,
        team_id: Optional[int] = None,
        tags: Optional[str] = None,
        is_public: int = 1,
        remark: Optional[str] = None,
        user_id: int = 0,
        username: str = "",
    ) -> dict:
        """上传文件并自动创建文档 —— 对应 Java DocumentService.uploadAndCreateDocument()。

        流程: 上传到 S3 → 提取文本内容 → 创建文档记录 → 返回结果。
        返回格式: {id, title, filePath, fileSize, contentLength, contentPreview}
        """
        import os
        import uuid
        from apps.file.storage import S3Storage

        # 1. 从文件名中提取扩展名
        _, ext = os.path.splitext(file_name)
        file_extension = ext.lstrip(".").lower() if ext else ""

        # 2. 生成唯一存储路径
        now = datetime.utcnow()
        stored_name = f"{now.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}{ext}" if ext else f"{now.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}"

        # 3. 上传到 S3
        storage = S3Storage.get_instance()
        file_url = storage.upload(file_bytes, stored_name, content_type=mime_type or "application/octet-stream")
        logger.info(f"[文档服务] 文件已上传到S3: stored={stored_name}, url={file_url}")

        # 4. 提取文本内容
        content = ""
        content_preview = ""

        # 4a. 对可解析的文档格式（PDF/DOCX/XLSX/PPTX 及文本类），调用 FileParserService 解析为 Markdown
        from apps.document.services.file_parser_service import FileParserService
        detect_ext = ext.lower().lstrip(".")
        if FileParserService.is_supported(detect_ext):
            try:
                content = FileParserService.parse(file_bytes, detect_ext)
                logger.info(f"[文档服务] 文件解析为 Markdown 成功: {file_name}, content_length={len(content)}")
            except Exception as e:
                logger.warning(f"[文档服务] 文件解析失败，将使用占位文本: {file_name}, error={e}")
                content = ""

        # 4b. 对于文本/代码文件，直接解码 UTF-8
        if not content and (ext.lower() in DocumentService.TEXT_EXTENSIONS or mime_type and mime_type.startswith("text/")):
            try:
                content = file_bytes.decode("utf-8", errors="replace")
            except Exception:
                content = ""

        # 4c. 对于无法解析的格式，使用占位文本
        if not content:
            content = f"[文件: {file_name}]"

        content_length = len(content)
        content_preview = content[:500] if len(content) > 500 else content

        # 5. 创建文档记录
        doc_title = title or os.path.splitext(file_name)[0]
        async with db_manager.get_session(DocumentService.DB_NAME) as session:
            document = Document(
                title=doc_title,
                content=content,
                content_length=content_length,
                summary=None,  # 上传文档不自动生成摘要，由前端手动触发AI摘要
                is_public=is_public,
                status=0,  # 草稿状态，匹配 Java uploadAndCreateDocument 默认行为
                document_type=2,  # 文件类型
                file_path=stored_name,
                file_size=len(file_bytes),
                file_extension=file_extension,
                mime_type=mime_type,
                category_id=category_id,
                team_id=team_id,
                tags=tags,
                remark=remark,
                author_id=user_id,
                author_name=username,
                create_by=user_id,
                update_by=user_id,
            )
            session.add(document)
            await session.flush()
            doc_id = document.id

            # 保存内容到 MongoDB
            if content:
                content_id_stored = await DocumentContentService.save_content(doc_id, content)
                document.content_id = content_id_stored

            # 更新分类文档计数
            if document.category_id:
                try:
                    await CategoryService.increment_document_count(document.category_id)
                except Exception:
                    pass

        logger.info(f"[文档服务] 文档创建成功: id={doc_id}, title={doc_title}, size={len(file_bytes)}")
        return {
            "id": doc_id,
            "title": doc_title,
            "filePath": stored_name,
            "fileUrl": file_url,
            "fileSize": len(file_bytes),
            "contentLength": content_length,
            "contentPreview": content_preview,
        }

    # ──────────────────────────────────────────────
    #  Batch convert image URLs
    # ──────────────────────────────────────────────

    @staticmethod
    async def _download_and_store_image(client, url: str) -> str:
        """下载外部图片并上传到内部存储，返回新的内部 URL。

        由 ``convert_image_url``（单个）与 ``batch_convert_urls``（批量）共用，
        对应 Java ``FileUploadServiceImpl.uploadImageFromUrl``。

        Args:
            client: 复用的 httpx.AsyncClient
            url: 外部图片 URL

        Returns:
            str: 内部存储访问 URL

        Raises:
            Exception: 下载或上传失败时抛出（由调用方决定如何处理）
        """
        import uuid
        from apps.file.storage import S3Storage

        response = await client.get(url)
        response.raise_for_status()
        image_bytes = response.content

        # 依据 Content-Type 推断扩展名（无有效类型时默认 jpg）
        content_type = response.headers.get("content-type", "")
        if "png" in content_type:
            ext = ".png"
        elif "gif" in content_type:
            ext = ".gif"
        elif "webp" in content_type:
            ext = ".webp"
        elif "svg" in content_type:
            ext = ".svg"
        elif "bmp" in content_type:
            ext = ".bmp"
        else:
            ext = ".jpg"

        now = datetime.utcnow()
        stored_name = f"images/{now.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}{ext}"
        return S3Storage.get_instance().upload(
            image_bytes, stored_name, content_type=content_type or "image/jpeg"
        )

    @staticmethod
    async def convert_image_url(image_url: str) -> str:
        """把外部图片 URL 转换为内部存储 URL（对应 Java ``uploadImageFromUrl``）。

        下载外部图片 → 上传到 S3 → 返回内部可访问 URL。
        **失败时抛出异常**（与 Java 一致，由调用方捕获并返回错误响应）。

        Args:
            image_url: 外部图片 URL

        Returns:
            str: 内部存储访问 URL
        """
        import httpx

        logger.info(f"[文档服务] 图片URL转换: url={image_url}")
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            new_url = await DocumentService._download_and_store_image(client, image_url)
        logger.info(f"[文档服务] 图片URL转换成功: {image_url[:60]}... -> {new_url[:60]}...")
        return new_url

    @staticmethod
    async def batch_convert_urls(image_urls: list) -> dict:
        """批量转换外部图片 URL 为内部存储 URL —— 对应 Java FileUploadService.batchConvertUrls()。

        对每个外部 URL：下载图片 → 上传到 S3 → 返回内部 URL。
        返回: {urlMappings, errorMappings, successCount, failureCount}
        """
        import httpx

        url_mappings: dict = {}
        error_mappings: dict = {}
        success_count = 0
        failure_count = 0

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for url in image_urls:
                try:
                    new_url = await DocumentService._download_and_store_image(client, url)
                    url_mappings[url] = new_url
                    success_count += 1
                    logger.debug(f"[文档服务] 图片转换成功: {url[:60]}... -> {new_url[:60]}...")
                except Exception as e:
                    url_mappings[url] = url  # 失败时保留原始 URL（前端可直接沿用）
                    error_mappings[url] = str(e)
                    failure_count += 1
                    logger.warning(f"[文档服务] 图片转换失败: {url[:80]}..., error={e}")

        logger.info(f"[文档服务] 批量图片转换完成: 成功={success_count}, 失败={failure_count}")
        return {
            "urlMappings": url_mappings,
            "errorMappings": error_mappings,
            "successCount": success_count,
            "failureCount": failure_count,
        }
