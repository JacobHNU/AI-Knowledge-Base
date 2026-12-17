"""AI反馈服务 - 处理用户对AI回复的评价反馈业务逻辑。

本模块提供AI对话反馈的提交和查询功能，负责数据库操作和业务校验。
所有方法均为静态方法，可被路由层（Routers）直接调用。

与Java后端 AiFeedbackServiceImpl 功能一一对应。
"""

from typing import Optional, Dict, Any, List

from loguru import logger
from sqlalchemy import select, and_, func

from common.database import db_manager
from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.models import AiFeedback
from apps.ai.schemas.feedback import FeedbackCreate
from common.serializer import model_to_dict


class AiFeedbackService:
    """AI反馈服务 - 管理用户对AI回复的评价与评分数据。

    提供反馈的创建提交和分页查询功能，封装数据库操作。
    所有方法均为静态方法，无状态设计。
    """

    @staticmethod
    async def submit_feedback(user_id: int, dto: FeedbackCreate) -> Dict[str, Any]:
        """提交用户对AI回复的评价反馈。

        将用户的评分、反馈文本和反馈类型持久化到数据库。
        支持对指定消息（message_id）进行评分和评论。

        Args:
            user_id: 提交反馈的用户ID。
            dto: FeedbackCreate 实例，包含 message_id、rating（1-5分）、
                 content（反馈文字）和 feedback_type（反馈类型）等字段。

        Returns:
            Dict[str, Any]: 包含反馈创建结果的字典，字段包括：
                - id: 反馈记录ID
                - message_id: 被评价的消息ID
                - rating: 评分
                - created_at: 创建时间（字符串格式）

        Raises:
            BusinessException: 当数据库写入失败时抛出，业务错误码为 ERROR。
        """
        logger.info(
            f"[AI反馈服务] 提交AI反馈: user_id={user_id}, "
            f"message_id={dto.message_id}, rating={dto.rating}, "
            f"type={dto.feedback_type}"
        )

        try:
            async with db_manager.get_session("ai") as session:
                feedback = AiFeedback(
                    message_id=dto.message_id or 0,
                    user_id=user_id,
                    rating=dto.rating,
                    comment=dto.content,
                    feedback_type=dto.feedback_type,
                )
                session.add(feedback)
                await session.flush()

                feedback_id = feedback.id

                logger.info(
                    f"[AI反馈服务] AI反馈提交成功: feedback_id={feedback_id}, "
                    f"user_id={user_id}"
                )

                result = model_to_dict(feedback)
                return result
        except BusinessException:
            raise
        except Exception as e:
            logger.error("[AI反馈服务] 提交反馈失败: user_id={}, error={}", user_id, str(e))
            raise BusinessException(
                code=ResultCode.ERROR,
                message=f"提交反馈失败: {str(e)}",
            )

    @staticmethod
    async def page_feedback(
        current: int = 1,
        size: int = 10,
        user_id: Optional[int] = None,
        rating: Optional[int] = None,
        feedback_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """分页查询AI反馈记录列表。

        支持按用户ID、评分和反馈类型进行多维度筛选，
        结果按创建时间倒序排列。

        Args:
            current: 当前页码，从1开始，默认1。
            size: 每页记录数，最大100，默认10。
            user_id: 按用户ID筛选（可选），用于查询特定用户的反馈记录。
            rating: 按评分筛选（可选），取值范围1-5。
            feedback_type: 按反馈类型筛选（可选），
                支持 helpful/not_helpful/harmful/accuracy/completeness。

        Returns:
            Dict[str, Any]: 包含分页反馈数据的字典：
                - current: 当前页码
                - size: 每页条数
                - total: 总记录数
                - pages: 总页数
                - records: 当前页反馈记录列表（FeedbackVO 字典格式）

        Raises:
            BusinessException: 查询失败时抛出，业务错误码为 ERROR。
        """
        logger.info(
            f"[AI反馈服务] 查询反馈列表: page={current}, size={size}, "
            f"user_id={user_id}, rating={rating}, type={feedback_type}"
        )

        try:
            async with db_manager.get_session("ai") as session:
                # AiFeedback 无 deleted 列
                conditions = []

                if user_id is not None:
                    conditions.append(AiFeedback.user_id == user_id)
                    logger.debug(f"[AI反馈服务] 按用户筛选: user_id={user_id}")

                if rating is not None:
                    conditions.append(AiFeedback.rating == rating)
                    logger.debug(f"[AI反馈服务] 按评分筛选: rating={rating}")

                if feedback_type:
                    conditions.append(AiFeedback.feedback_type == feedback_type)
                    logger.debug(f"[AI反馈服务] 按类型筛选: feedback_type={feedback_type}")

                # 查询总数
                where_clause = and_(*conditions) if conditions else True
                count_result = await session.execute(
                    select(func.count()).select_from(AiFeedback).where(where_clause)
                )
                total = count_result.scalar() or 0

                # 分页查询
                offset = (current - 1) * size
                result = await session.execute(
                    select(AiFeedback)
                    .where(where_clause)
                    .order_by(AiFeedback.created_at.desc())
                    .offset(offset)
                    .limit(size)
                )
                feedbacks = result.scalars().all()

                # 转换为 VO 列表
                records: List[Dict[str, Any]] = []
                for f in feedbacks:
                    records.append(model_to_dict(f))

                # 计算总页数
                pages = (total + size - 1) // size if size > 0 else 0

                logger.info(
                    f"[AI反馈服务] 反馈列表查询完成: total={total}, "
                    f"returned={len(records)}, pages={pages}"
                )

                return {
                    "current": current,
                    "size": size,
                    "total": total,
                    "pages": pages,
                    "records": records,
                }
        except BusinessException:
            raise
        except Exception as e:
            logger.error(
                "[AI反馈服务] 查询反馈列表失败: error={}",
                str(e),
            )
            raise BusinessException(
                code=ResultCode.ERROR,
                message=f"查询反馈列表失败: {str(e)}",
            )
