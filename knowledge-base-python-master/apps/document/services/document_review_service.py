"""文档审核服务 —— 文档的审核/审批工作流。

匹配 Java DocumentReviewService，管理 tb_document_review 表。
提供审核提交（创建待审核记录）、审批/驳回、分页查询、
待审核列表、审核统计及批量审批等功能。

审核事件通过 RabbitMQ 发布到 kb.notification.exchange，
由 foundation 模块的 ReviewNotificationListener 消费并推送通知。
（匹配 Java 架构：kb-document 发布 → kb-foundation 消费）
"""

import asyncio
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, update, func, and_, desc, asc
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode, PageResult
from common.enums import ReviewResult
from common.rabbitmq import rabbitmq_manager, review_notification_routing_key_for, get_instance_id
from apps.document.models import DocumentReview, Document, Category
from apps.document.schemas.review import (
    ReviewSubmitDTO,
    ReviewQueryDTO,
    DocumentReviewVO,
)
from apps.document.schemas.review_event import ReviewEventDTO
from apps.foundation.services.notification_service import NotificationService
from apps.foundation.schemas.notification import NotificationCreateDTO
from apps.foundation.websocket.sockjs_handler import sockjs_bridge_send_to_user


class DocumentReviewService:
    """文档审核服务 —— 管理文档审核/审批工作流的完整生命周期。

    管理 tb_document_review 表，提供审核提交（创建待审核记录）、
    审批通过/驳回、分页查询、待审核列表、审核与文档状态联动、
    批量审批及审核记录管理等功能。
    支持多轮审核（review_round）和多级审核（review_level）。
    """

    DB_NAME = "document"

    # ------------------------------------------------------------------
    # 提交审核
    # ------------------------------------------------------------------

    @staticmethod
    async def submit_review(dto: ReviewSubmitDTO, user_id: int = 0) -> DocumentReview:
        """提交文档进入审核流程。

        处理流程（匹配 Java DocumentReviewServiceImpl.submitForReview）：
        1. 验证被审核的文档存在
        2. 记录审核前的文档状态（before_status）
        3. 将文档状态更新为 PENDING_REVIEW（待审核）
        4. 为每一位指定的审核者创建一条 PENDING 状态的审核记录
        5. 自动计算当前审核轮次（基于该文档的历史审核记录）
        6. 向每位审核者发送通知（数据库持久化 + WebSocket 实时推送）
        7. 若无审核者，向文档作者发送「文档已提交审核」通知（与 Java 一致）

        Args:
            dto: 审核提交请求数据，包含文档ID、审核者列表、级别和备注
            user_id: 提交者用户ID

        Returns:
            创建的第一条 DocumentReview ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        doc_title = ""
        doc_author_id = 0
        doc_author_name = ""
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            # Validate document exists
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == dto.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            doc_title = document.title or f"文档#{dto.document_id}"
            doc_author_id = document.author_id
            doc_author_name = document.author_name or f"用户#{doc_author_id}"
            before_status = document.status

            # ── 更新文档状态为 PENDING_REVIEW ──
            document.status = 3  # PENDING_REVIEW

            # If no specific reviewers, just create a single review record
            reviewer_ids = dto.reviewer_ids if dto.reviewer_ids else [0]

            # Determine next review_round for this document (once, not per-reviewer)
            max_round_result = await session.execute(
                select(func.max(DocumentReview.review_round)).where(
                    DocumentReview.document_id == dto.document_id
                )
            )
            next_round = (max_round_result.scalar() or 0) + 1

            reviews = []
            for reviewer_id in reviewer_ids:
                review = DocumentReview(
                    document_id=dto.document_id,
                    reviewer_id=reviewer_id,
                    reviewer_name=None,
                    review_result=ReviewResult.PENDING,
                    review_comment=dto.comment,
                    before_status=before_status,
                    review_round=next_round,
                    review_level=dto.review_level,
                )
                session.add(review)
                reviews.append(review)

            await session.flush()
            for r in reviews:
                await session.refresh(r)

            logger.info(
                f"Submitted review for doc={dto.document_id}, reviewers={len(reviewer_ids)}"
            )

        # ── 发布 RabbitMQ 事件 ────────────────────────────────────
        # 匹配 Java DocumentReviewServiceImpl → rabbitTemplate.convertAndSend()
        effective_reviewers = [r for r in reviewer_ids if r != 0]
        logger.info(
            f"[审核事件] 准备发布 SUBMITTED 事件: doc={dto.document_id}, "
            f"reviewer_ids={reviewer_ids}, effective_reviewers={effective_reviewers}"
        )
        for reviewer_id in effective_reviewers:
            event = ReviewEventDTO(
                eventType="SUBMITTED",
                documentId=dto.document_id,
                documentTitle=doc_title,
                authorId=doc_author_id,
                authorName=doc_author_name,
                reviewerId=reviewer_id,
                reviewRound=next_round,
                reviewLevel=dto.review_level,
                reviewComment=dto.comment,
                timestamp=datetime.utcnow(),
            )
            await _publish_review_event(event)

        if not effective_reviewers:
            # 无审核者 — 回退事件通知作者（匹配 Java handleSubmitted 的 fallback）
            fallback_event = ReviewEventDTO(
                eventType="SUBMITTED",
                documentId=dto.document_id,
                documentTitle=doc_title,
                authorId=doc_author_id,
                authorName=doc_author_name,
                reviewerId=doc_author_id,  # 自己作为 reviewer
                reviewRound=1,
                reviewLevel=dto.review_level,
                reviewComment=dto.comment,
                timestamp=datetime.utcnow(),
            )
            await _publish_review_event(fallback_event)

        return reviews[0] if reviews else None

    # ------------------------------------------------------------------
    # 审批通过
    # ------------------------------------------------------------------

    @staticmethod
    async def approve_review(
        review_id: int,
        comment: Optional[str] = None,
        reviewer_id: Optional[int] = None,
        reviewer_name: Optional[str] = None,
    ) -> DocumentReview:
        """审批通过一条待审核记录。

        处理流程（匹配 Java DocumentReviewServiceImpl.approveReview）：
        1. 查找并验证审核记录存在
        2. 验证审核记录状态为 PENDING（未处理）
        3. 将审核结果更新为 APPROVED（已通过）
        4. 记录审核时间、审核者信息和审核意见
        5. 查询关联文档，将文档状态更新为 PUBLISHED（已发布），设置发布时间
        6. 向文档作者发送「审核通过」通知（数据库持久化 + WebSocket 实时推送）

        Args:
            review_id: 审核记录ID
            comment: 审核意见（可选）
            reviewer_id: 审核者ID（可选，更新审核者信息）
            reviewer_name: 审核者用户名（可选）

        Returns:
            更新后的 DocumentReview ORM 对象

        Raises:
            NotFoundException: 审核记录不存在
            BusinessException: 审核记录已处理（非 PENDING 状态）
        """
        author_id = 0
        doc_title = ""
        doc_id = 0
        review_round = 1
        review_level = 1
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentReview).where(
                    DocumentReview.id == review_id
                )
            )
            review = result.scalar_one_or_none()
            if not review:
                raise NotFoundException("审核记录不存在")

            if review.review_result != ReviewResult.PENDING:
                raise BusinessException(ResultCode.PARAM_ERROR, "该审核记录已处理")

            review.review_result = ReviewResult.APPROVED
            review.review_comment = comment
            review.reviewed_at = datetime.utcnow()
            if reviewer_id:
                review.reviewer_id = reviewer_id
            if reviewer_name:
                review.reviewer_name = reviewer_name

            # ── 查询关联文档并更新为已发布 ──
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == review.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if document:
                author_id = document.author_id
                doc_title = document.title or f"文档#{review.document_id}"
                # Java: document.setStatus(1); document.setPublishTime(LocalDateTime.now());
                document.status = 1  # PUBLISHED
                document.publish_time = datetime.utcnow()

            # 捕获所有需要在 session 外使用的值
            doc_id = review.document_id
            review_round = review.review_round or 1
            review_level = review.review_level or 1

            await session.flush()
            await session.refresh(review)

            logger.info(
                f"Approved review: id={review_id}, doc={review.document_id}, published"
            )

        # ── 发布 RabbitMQ 事件 ──────────────────────────────────
        # 匹配 Java DocumentReviewServiceImpl.approveReview() → rabbitTemplate.convertAndSend()
        event = ReviewEventDTO(
            eventType="APPROVED",
            documentId=doc_id,
            documentTitle=doc_title,
            authorId=author_id,
            reviewerId=reviewer_id,
            reviewerName=reviewer_name,
            reviewRound=review_round,
            reviewLevel=review_level,
            reviewComment=comment,
            timestamp=datetime.utcnow(),
        )
        await _publish_review_event(event)

        # ── 审批通过即发布：后台自动构建搜索索引 + 向量索引 ──
        if doc_id:
            asyncio.create_task(
                DocumentReviewService._reindex_after_publish(doc_id)
            )

        return review

    @staticmethod
    async def _reindex_after_publish(doc_id: int) -> None:
        """审批通过发布文档后，异步重建索引（失败仅记录日志，不影响审批）。"""
        try:
            from apps.ai.services.reindex_task_service import (
                reindex_published_document,
            )

            await reindex_published_document(doc_id)
        except Exception as exc:
            logger.warning(f"审批发布后索引构建失败: doc_id={doc_id}, error={exc}")

    # ------------------------------------------------------------------
    # 驳回
    # ------------------------------------------------------------------

    @staticmethod
    async def reject_review(
        review_id: int,
        comment: Optional[str] = None,
        reviewer_id: Optional[int] = None,
        reviewer_name: Optional[str] = None,
    ) -> DocumentReview:
        """驳回一条待审核记录。

        处理流程（匹配 Java DocumentReviewServiceImpl.rejectReview）：
        1. 查找并验证审核记录存在
        2. 验证审核记录状态为 PENDING（未处理）
        3. 将审核结果更新为 REJECTED（已驳回）
        4. 记录审核时间、审核者信息和驳回意见
        5. 查询关联文档，将文档状态回退为 DRAFT（草稿）
        6. 向文档作者发送「审核驳回」通知（数据库持久化 + WebSocket 实时推送）

        Args:
            review_id: 审核记录ID
            comment: 驳回意见（可选）
            reviewer_id: 审核者ID（可选）
            reviewer_name: 审核者用户名（可选）

        Returns:
            更新后的 DocumentReview ORM 对象

        Raises:
            NotFoundException: 审核记录不存在
            BusinessException: 审核记录已处理（非 PENDING 状态）
        """
        author_id = 0
        doc_title = ""
        doc_id = 0
        review_round = 1
        review_level = 1
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentReview).where(
                    DocumentReview.id == review_id
                )
            )
            review = result.scalar_one_or_none()
            if not review:
                raise NotFoundException("审核记录不存在")

            if review.review_result != ReviewResult.PENDING:
                raise BusinessException(ResultCode.PARAM_ERROR, "该审核记录已处理")

            review.review_result = ReviewResult.REJECTED
            review.review_comment = comment
            review.reviewed_at = datetime.utcnow()
            if reviewer_id:
                review.reviewer_id = reviewer_id
            if reviewer_name:
                review.reviewer_name = reviewer_name

            # ── 查询关联文档并回退为草稿 ──
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == review.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if document:
                author_id = document.author_id
                doc_title = document.title or f"文档#{review.document_id}"
                # Java: document.setStatus(0); // back to DRAFT
                document.status = 0  # DRAFT

            # 捕获所有需要在 session 外使用的值
            doc_id = review.document_id
            review_round = review.review_round or 1
            review_level = review.review_level or 1

            await session.flush()
            await session.refresh(review)

            logger.info(
                f"Rejected review: id={review_id}, doc={review.document_id}, back to DRAFT"
            )

        # ── 发布 RabbitMQ 事件 ──────────────────────────────────
        # 匹配 Java DocumentReviewServiceImpl.rejectReview() → rabbitTemplate.convertAndSend()
        event = ReviewEventDTO(
            eventType="REJECTED",
            documentId=doc_id,
            documentTitle=doc_title,
            authorId=author_id,
            reviewerId=reviewer_id,
            reviewerName=reviewer_name,
            reviewRound=review_round,
            reviewLevel=review_level,
            reviewComment=comment,
            timestamp=datetime.utcnow(),
        )
        await _publish_review_event(event)

        return review

    # ------------------------------------------------------------------
    # 提交并处理审核（一站式）
    # ------------------------------------------------------------------

    @staticmethod
    async def submit_and_process_review(
        doc_id: int,
        reviewer_ids: List[int],
        review_level: int = 1,
        comment: Optional[str] = None,
        user_id: int = 0,
    ) -> DocumentReview:
        """提交审核并更新文档状态为 PENDING_REVIEW（一站式方法）。

        处理流程：
        1. 验证文档存在
        2. 记录审核前的文档状态
        3. 将文档状态更新为 PENDING_REVIEW（待审核）
        4. 为每一位审核者创建一条 PENDING 状态的审核记录
        5. 向每位审核者发送通知（数据库持久化 + WebSocket 实时推送）

        Args:
            doc_id: 文档ID
            reviewer_ids: 审核者用户ID列表
            review_level: 审核级别（1=初级, 2=中级, 3=终审）
            comment: 提交备注（可选）
            user_id: 提交者用户ID

        Returns:
            创建的第一条 DocumentReview ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        doc_title = ""
        doc_author_id = 0
        doc_author_name = ""
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            doc_title = document.title or f"文档#{doc_id}"
            doc_author_id = document.author_id
            doc_author_name = document.author_name or f"用户#{doc_author_id}"
            before_status = document.status
            document.status = 3  # PENDING_REVIEW

            reviewer_ids = reviewer_ids if reviewer_ids else [0]
            reviews = []
            for reviewer_id in reviewer_ids:
                review = DocumentReview(
                    document_id=doc_id,
                    reviewer_id=reviewer_id,
                    review_result=ReviewResult.PENDING,
                    review_comment=comment,
                    before_status=before_status,
                    review_round=1,
                    review_level=review_level,
                )
                session.add(review)
                reviews.append(review)

            await session.flush()
            for r in reviews:
                await session.refresh(r)

            logger.info(
                f"Submitted review for doc={doc_id} with {len(reviewer_ids)} reviewers"
            )

        # ── 发布 RabbitMQ 事件 ────────────────────────────────────
        effective_reviewers = [r for r in reviewer_ids if r != 0]
        for reviewer_id in effective_reviewers:
            event = ReviewEventDTO(
                eventType="SUBMITTED",
                documentId=doc_id,
                documentTitle=doc_title,
                authorId=doc_author_id,
                authorName=doc_author_name,
                reviewerId=reviewer_id,
                reviewRound=1,
                reviewLevel=review_level,
                reviewComment=comment,
                timestamp=datetime.utcnow(),
            )
            await _publish_review_event(event)

        if not effective_reviewers and doc_author_id:
            fallback_event = ReviewEventDTO(
                eventType="SUBMITTED",
                documentId=doc_id,
                documentTitle=doc_title,
                authorId=doc_author_id,
                authorName=doc_author_name,
                reviewerId=doc_author_id,
                reviewRound=1,
                reviewLevel=review_level,
                reviewComment=comment,
                timestamp=datetime.utcnow(),
            )
            await _publish_review_event(fallback_event)

        return reviews[0] if reviews else None

    # ------------------------------------------------------------------
    # 分页查询
    # ------------------------------------------------------------------

    @staticmethod
    async def page_reviews(query: ReviewQueryDTO) -> PageResult[dict]:
        """分页查询审核记录列表 —— 对应 Java getPendingReviews()。

        处理流程：
        1. 构建过滤条件（按文档ID、审核者、审核结果、审核级别、关键词、作者筛选）
        2. 统计符合条件的记录总数
        3. 按指定字段和方向排序后分页查询
        4. 联表 Document 获取 documentTitle / authorId / authorName / categoryId
        5. 联表 Category 获取 categoryName

        Args:
            query: 审核查询参数，包含分页、筛选和排序条件

        Returns:
            分页结果，records 中包含与 Java DocumentReviewVO 一致的 camelCase 字典列表
        """
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            conditions = []

            if query.document_id:
                conditions.append(DocumentReview.document_id == query.document_id)
            if query.reviewer_id:
                conditions.append(DocumentReview.reviewer_id == query.reviewer_id)
            if query.review_result is not None:
                conditions.append(DocumentReview.review_result == query.review_result)
            if query.review_level is not None:
                conditions.append(DocumentReview.review_level == query.review_level)

            # keyword: search in document title via join
            if query.keyword:
                conditions.append(Document.title.like(f"%{query.keyword}%"))

            # authorId: filter by document author
            if query.authorId:
                conditions.append(Document.author_id == query.authorId)

            # Build base query with join to Document
            base_query = select(DocumentReview).join(
                Document, DocumentReview.document_id == Document.id, isouter=True
            )

            # Count
            count_stmt = select(func.count(DocumentReview.id)).select_from(
                DocumentReview
            ).join(
                Document, DocumentReview.document_id == Document.id, isouter=True
            )
            if conditions:
                count_stmt = count_stmt.where(and_(*conditions))
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # Sort
            sort_col = DocumentReview.created_at
            if query.sort_field:
                col = getattr(DocumentReview, query.sort_field, None)
                if col is not None:
                    sort_col = col
            order_by = desc(sort_col) if query.sort_order == "desc" else asc(sort_col)

            # Fetch
            offset = (query.current - 1) * query.size
            stmt = base_query.where(and_(*conditions)).order_by(order_by).offset(offset).limit(query.size)
            result = await session.execute(stmt)
            reviews = result.scalars().all()

            # Build VO list with cross-table data
            vos = []
            doc_ids = list({r.document_id for r in reviews})
            doc_map = {}
            cat_map = {}

            if doc_ids:
                # Fetch Document data: id, title, author_id, author_name, category_id
                doc_result = await session.execute(
                    select(
                        Document.id,
                        Document.title,
                        Document.author_id,
                        Document.author_name,
                        Document.category_id,
                    ).where(Document.id.in_(doc_ids))
                )
                cat_ids = set()
                for row in doc_result:
                    doc_map[row[0]] = {
                        "title": row[1],
                        "authorId": row[2],
                        "authorName": row[3],
                        "categoryId": row[4],
                    }
                    if row[4]:
                        cat_ids.add(row[4])

                # Fetch Category data: id, name
                if cat_ids:
                    cat_result = await session.execute(
                        select(Category.id, Category.category_name).where(
                            Category.id.in_(cat_ids)
                        )
                    )
                    for row in cat_result:
                        cat_map[row[0]] = row[1]

            for review in reviews:
                doc_info = doc_map.get(review.document_id, {})
                category_id = doc_info.get("categoryId")
                vo = {
                    "id": review.id,
                    "documentId": review.document_id,
                    "documentTitle": doc_info.get("title"),
                    "authorId": doc_info.get("authorId"),
                    "authorName": doc_info.get("authorName"),
                    "reviewerId": review.reviewer_id,
                    "reviewerName": review.reviewer_name,
                    "reviewResult": review.review_result if review.review_result is not None else 0,
                    "reviewComment": review.review_comment,
                    "beforeStatus": review.before_status,
                    "reviewedAt": review.reviewed_at.isoformat() if review.reviewed_at else None,
                    "reviewRound": review.review_round,
                    "reviewLevel": review.review_level,
                    "createdAt": review.created_at.isoformat() if review.created_at else None,
                    "categoryId": category_id,
                    "categoryName": cat_map.get(category_id) if category_id else None,
                }
                vos.append(vo)

            return PageResult.of(query.current, query.size, total, vos)

    # ------------------------------------------------------------------
    # 按文档查询
    # ------------------------------------------------------------------

    @staticmethod
    async def get_reviews_by_document(doc_id: int) -> List[dict]:
        """查询指定文档的所有审核记录（审核历史）。

        处理流程：
        1. 按文档ID查询所有审核记录
        2. 按审核轮次升序、创建时间降序排列（匹配 Java selectByDocumentId）
        3. 联表 Document + Category 填充 Java DocumentReviewVO 字段

        Args:
            doc_id: 文档ID

        Returns:
            与 Java DocumentReviewVO 一致的 camelCase 字典列表
        """
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentReview)
                .where(DocumentReview.document_id == doc_id)
                .order_by(DocumentReview.review_round.asc(), desc(DocumentReview.created_at))
            )
            reviews = result.scalars().all()

            if not reviews:
                return []

            # Fetch document info
            doc_result = await session.execute(
                select(
                    Document.id,
                    Document.title,
                    Document.author_id,
                    Document.author_name,
                    Document.category_id,
                ).where(Document.id == doc_id)
            )
            doc_row = doc_result.first()
            doc_info = {}
            cat_id = None
            cat_name = None
            if doc_row:
                doc_info = {
                    "title": doc_row[1],
                    "authorId": doc_row[2],
                    "authorName": doc_row[3],
                    "categoryId": doc_row[4],
                }
                cat_id = doc_row[4]

            if cat_id:
                cat_result = await session.execute(
                    select(Category.category_name).where(Category.id == cat_id)
                )
                cat_name = cat_result.scalar()

            vos = []
            for review in reviews:
                vos.append({
                    "id": review.id,
                    "documentId": review.document_id,
                    "documentTitle": doc_info.get("title"),
                    "authorId": doc_info.get("authorId"),
                    "authorName": doc_info.get("authorName"),
                    "reviewerId": review.reviewer_id,
                    "reviewerName": review.reviewer_name,
                    "reviewResult": review.review_result if review.review_result is not None else 0,
                    "reviewComment": review.review_comment,
                    "beforeStatus": review.before_status,
                    "reviewedAt": review.reviewed_at.isoformat() if review.reviewed_at else None,
                    "reviewRound": review.review_round,
                    "createdAt": review.created_at.isoformat() if review.created_at else None,
                    "categoryId": doc_info.get("categoryId"),
                    "categoryName": cat_name,
                })

            return vos

    # ------------------------------------------------------------------
    # 当前审核状态
    # ------------------------------------------------------------------

    @staticmethod
    async def get_current_review_by_document(doc_id: int) -> Optional[dict]:
        """获取文档当前审核状态 — 匹配 Java getCurrentReviewTask。

        查询最新审核轮次的记录（按 review_round DESC, created_at DESC LIMIT 1）。

        Args:
            doc_id: 文档ID

        Returns:
            与 Java DocumentReviewVO 一致的 camelCase 字典，无审核记录时返回 None
        """
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentReview)
                .where(DocumentReview.document_id == doc_id)
                .order_by(desc(DocumentReview.review_round), desc(DocumentReview.created_at))
                .limit(1)
            )
            review = result.scalar_one_or_none()

            if not review:
                return None

            # Fetch document info
            doc_result = await session.execute(
                select(
                    Document.id,
                    Document.title,
                    Document.author_id,
                    Document.author_name,
                    Document.category_id,
                ).where(Document.id == doc_id)
            )
            doc_row = doc_result.first()
            cat_name = None
            if doc_row and doc_row[4]:
                cat_result = await session.execute(
                    select(Category.category_name).where(Category.id == doc_row[4])
                )
                cat_name = cat_result.scalar()

            return {
                "id": review.id,
                "documentId": review.document_id,
                "documentTitle": doc_row[1] if doc_row else None,
                "authorId": doc_row[2] if doc_row else None,
                "authorName": doc_row[3] if doc_row else None,
                "reviewerId": review.reviewer_id,
                "reviewerName": review.reviewer_name,
                "reviewResult": review.review_result if review.review_result is not None else 0,
                "reviewComment": review.review_comment,
                "beforeStatus": review.before_status,
                "reviewedAt": review.reviewed_at.isoformat() if review.reviewed_at else None,
                "reviewRound": review.review_round,
                "createdAt": review.created_at.isoformat() if review.created_at else None,
                "categoryId": doc_row[4] if doc_row else None,
                "categoryName": cat_name,
            }

    # ------------------------------------------------------------------
    # 待审核列表
    # ------------------------------------------------------------------

    @staticmethod
    async def get_pending_reviews(reviewer_id: int) -> List[dict]:
        """获取指定审核者的所有待审核记录。

        处理流程：
        1. 按审核者ID和 PENDING 状态查询审核记录
        2. 按创建时间降序排列
        3. 联表 Document + Category 填充 Java VO 字段

        Args:
            reviewer_id: 审核者用户ID

        Returns:
            与 Java DocumentReviewVO 一致的 camelCase 字典列表
        """
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentReview)
                .where(
                    and_(
                        DocumentReview.reviewer_id == reviewer_id,
                        DocumentReview.review_result == ReviewResult.PENDING,
                    )
                )
                .order_by(desc(DocumentReview.created_at))
            )
            reviews = result.scalars().all()

            if not reviews:
                return []

            # Resolve document info
            doc_ids = list({r.document_id for r in reviews})
            doc_map = {}
            cat_map = {}

            if doc_ids:
                doc_result = await session.execute(
                    select(
                        Document.id,
                        Document.title,
                        Document.author_id,
                        Document.author_name,
                        Document.category_id,
                    ).where(Document.id.in_(doc_ids))
                )
                cat_ids = set()
                for row in doc_result:
                    doc_map[row[0]] = {
                        "title": row[1],
                        "authorId": row[2],
                        "authorName": row[3],
                        "categoryId": row[4],
                    }
                    if row[4]:
                        cat_ids.add(row[4])

                if cat_ids:
                    cat_result = await session.execute(
                        select(Category.id, Category.category_name).where(
                            Category.id.in_(cat_ids)
                        )
                    )
                    for row in cat_result:
                        cat_map[row[0]] = row[1]

            vos = []
            for review in reviews:
                doc_info = doc_map.get(review.document_id, {})
                category_id = doc_info.get("categoryId")
                vos.append({
                    "id": review.id,
                    "documentId": review.document_id,
                    "documentTitle": doc_info.get("title"),
                    "authorId": doc_info.get("authorId"),
                    "authorName": doc_info.get("authorName"),
                    "reviewerId": review.reviewer_id,
                    "reviewerName": review.reviewer_name,
                    "reviewResult": review.review_result if review.review_result is not None else 0,
                    "reviewComment": review.review_comment,
                    "beforeStatus": review.before_status,
                    "reviewedAt": review.reviewed_at.isoformat() if review.reviewed_at else None,
                    "reviewRound": review.review_round,
                    "reviewLevel": review.review_level,
                    "createdAt": review.created_at.isoformat() if review.created_at else None,
                    "categoryId": category_id,
                    "categoryName": cat_map.get(category_id) if category_id else None,
                })

            return vos

    # ------------------------------------------------------------------
    # 审核统计
    # ------------------------------------------------------------------

    @staticmethod
    async def get_review_stats(reviewer_id: int) -> dict:
        """获取指定审核者的审核统计数据。

        统计该审核者不同类型审核记录的数量：
        - pending: 待审核数量
        - approved: 已通过数量
        - rejected: 已驳回数量
        - total: 总审核数量

        处理流程：
        1. 查询 PENDING 状态的审核记录数（待审核）
        2. 查询 APPROVED 状态的审核记录数（已通过）
        3. 查询 REJECTED 状态的审核记录数（已驳回）
        4. 汇总计算审核总数

        Args:
            reviewer_id: 审核者用户ID

        Returns:
            dict: 包含 pending/approved/rejected/total 四个统计指标的字典

        Raises:
            BusinessException: reviewer_id 无效时抛出
        """
        async with db_manager.get_session(DocumentReviewService.DB_NAME) as session:
            # 统计已通过数
            approved_result = await session.execute(
                select(func.count(DocumentReview.id)).where(
                    and_(
                        DocumentReview.reviewer_id == reviewer_id,
                        DocumentReview.review_result == ReviewResult.APPROVED,
                    )
                )
            )
            approved_count = approved_result.scalar() or 0

            # 统计已驳回数
            rejected_result = await session.execute(
                select(func.count(DocumentReview.id)).where(
                    and_(
                        DocumentReview.reviewer_id == reviewer_id,
                        DocumentReview.review_result == ReviewResult.REJECTED,
                    )
                )
            )
            rejected_count = rejected_result.scalar() or 0

            # 统计待审核数
            pending_result = await session.execute(
                select(func.count(DocumentReview.id)).where(
                    and_(
                        DocumentReview.reviewer_id == reviewer_id,
                        DocumentReview.review_result == ReviewResult.PENDING,
                    )
                )
            )
            pending_count = pending_result.scalar() or 0

            stats = {
                "pending": pending_count,
                "approved": approved_count,
                "rejected": rejected_count,
                "total": pending_count + approved_count + rejected_count,
            }

            logger.info(
                f"[审核服务] 审核统计: reviewer_id={reviewer_id}, "
                f"pending={pending_count}, approved={approved_count}, "
                f"rejected={rejected_count}"
            )
            return stats


# ════════════════════════════════════════════════════════════════
# RabbitMQ 事件发布 — 匹配 Java document ReviewEventDTO 发布逻辑
# 事件由 foundation 模块的 ReviewNotificationListener 消费处理
# ════════════════════════════════════════════════════════════════

async def _publish_review_event(event: ReviewEventDTO) -> None:
    """发布审核事件到 RabbitMQ 通知交换机。

    匹配 Java DocumentReviewServiceImpl 中的 rabbitTemplate.convertAndSend() 调用：
      rabbitTemplate.convertAndSend(
          NOTIFICATION_EXCHANGE,                    // kb.notification.exchange
          "notification.review." + instanceId + "." + eventType,  // routing key
          event
      )

    如果 RabbitMQ 不可用，回退到同步方式直接通知（兼容开发环境无 RabbitMQ 场景）。

    Args:
        event: 审核事件 DTO
    """
    logger.info(
        f"[审核事件] 📤 进入发布流程: type={event.event_type}, doc={event.document_id}, "
        f"reviewerId={event.reviewer_id}"
    )
    mq_connected = (
        rabbitmq_manager.connection is not None
        and not rabbitmq_manager.connection.is_closed
    )

    if mq_connected:
        try:
            routing_key = event.to_routing_key(get_instance_id())
            success = await rabbitmq_manager.publish(
                routing_key=routing_key,
                body=event.to_dict(),
                correlation_id=f"review-{event.event_type}-{event.document_id}",
            )
            if success:
                logger.info(
                    f"[审核事件] ✅ 已发布到 RabbitMQ: type={event.event_type}, "
                    f"doc={event.document_id}, routing_key={routing_key}"
                )
                return
            else:
                logger.warning(
                    f"[审核事件] ⚠️ RabbitMQ 发布返回失败, 回退同步通知: "
                    f"type={event.event_type}, doc={event.document_id}"
                )
        except Exception as e:
            logger.warning(
                f"[审核事件] ⚠️ RabbitMQ 发布异常, 回退同步通知: "
                f"type={event.event_type}, doc={event.document_id}, error={e}"
            )
    else:
        logger.info(
            f"[审核事件] 🔄 RabbitMQ 未连接, 使用同步回退: "
            f"type={event.event_type}, doc={event.document_id}"
        )

    # ── RabbitMQ 不可用时回退到同步通知 ──
    await _sync_notification_fallback(event)


async def _sync_notification_fallback(event: ReviewEventDTO) -> None:
    """同步回退：当 RabbitMQ 不可用时直接发送通知。

    保证开发环境或不依赖 RabbitMQ 的场景下通知正常工作。
    """
    event_type = event.event_type.upper()
    doc_id = event.document_id
    doc_title = event.document_title or f"文档#{doc_id}"

    logger.info(
        f"[审核事件] 🔄 执行同步通知: type={event_type}, doc={doc_id}, "
        f"author={event.author_id}, reviewer={event.reviewer_id}"
    )

    try:
        if event_type == "SUBMITTED":
            reviewer_id = event.reviewer_id
            if reviewer_id and reviewer_id != 0 and reviewer_id != event.author_id:
                # 通知审核者
                title = "新文档待审核"
                content = f"用户「{event.author_name}」提交了文档《{doc_title}》，请及时审核。"
                link = f"/review/documents/{doc_id}"
                await _notify_sync(reviewer_id, title, content, link, doc_id)
            elif event.author_id:
                # 回退通知作者
                title = "文档已提交审核"
                content = f"您的文档《{doc_title}》已提交审核，请等待审核员处理。"
                link = f"/review/documents/{doc_id}"
                await _notify_sync(event.author_id, title, content, link, doc_id)

        elif event_type == "APPROVED":
            if event.author_id:
                title = "文档审核通过"
                content = f"您的文档《{doc_title}》已通过审核，正式发布。"
                link = f"/review/documents/{doc_id}"
                await _notify_sync(event.author_id, title, content, link, doc_id)

        elif event_type == "REJECTED":
            if event.author_id:
                reason = event.review_comment if event.review_comment else "未填写原因"
                title = "文档审核驳回"
                content = f"您的文档《{doc_title}》未通过审核，驳回原因：{reason}"
                link = f"/review/documents/{doc_id}"
                await _notify_sync(event.author_id, title, content, link, doc_id)

    except Exception as e:
        logger.error(f"[审核事件] 同步回退通知失败: {e}")


async def _notify_sync(
    user_id: int,
    title: str,
    content: str,
    link: str,
    doc_id: int,
) -> None:
    """持久化通知 + WebSocket 实时推送。"""
    dto = NotificationCreateDTO(
        user_id=user_id,
        notification_type="review",
        title=title,
        content=content,
        link=link,
        related_type="document",
        related_id=doc_id,
    )
    data = await NotificationService.send_notification(dto)

    await sockjs_bridge_send_to_user(user_id, {
        "notificationType": "review",
        "title": title,
        "content": content,
        "link": link,
        "documentId": doc_id,
    })

    logger.info(
        f"[审核事件] 同步通知完成: user={user_id}, doc={doc_id}, "
        f"notification_id={data.get('id') if data else '?'}"
    )
