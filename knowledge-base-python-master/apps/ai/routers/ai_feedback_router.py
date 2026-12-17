"""AI反馈路由 - 用户对AI回复的评价反馈接口。

提供AI对话反馈的提交和查询API：
- POST /feedback       - 提交AI反馈
- GET  /feedback/list  - 分页查询反馈列表

本层为薄路由层，所有业务逻辑委托给 AiFeedbackService。
与Java后端 AiFeedbackController 功能一一对应。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, get_optional_user, UserContext
from common.exceptions import BusinessException
from apps.ai.schemas.feedback import FeedbackCreate
from apps.ai.services.ai_feedback_service import AiFeedbackService

router = APIRouter(tags=["AI反馈"])


# ---------------------------------------------------------------------------
# POST /feedback - 提交AI反馈
# ---------------------------------------------------------------------------

@router.post("/feedback")
async def submit_feedback(
    req: FeedbackCreate,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """提交用户对AI回复的评价反馈。

    用户可以对AI回复进行评分（1-5分）并提交文字反馈，
    支持多种反馈类型（有帮助/无帮助/有害/准确性问题/完整性问题）。

    Args:
        req: FeedbackCreate，包含消息ID、评分、反馈内容和类型。
        user: 当前登录用户上下文。

    Returns:
        Result: 创建成功的统一响应。
    """
    try:
        data = await AiFeedbackService.submit_feedback(
            user_id=user.user_id,
            dto=req,
        )
        return Result.success(data=data, message="反馈提交成功").model_dump()
    except BusinessException as e:
        logger.warning(f"[AI反馈路由] 提交反馈业务异常: code={e.code}, message={e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()


# ---------------------------------------------------------------------------
# GET /feedback/list - 分页查询反馈列表
# ---------------------------------------------------------------------------

@router.get("/feedback/list")
async def list_feedback(
    current: int = Query(1, ge=1, description="当前页码"),
    size: int = Query(10, ge=1, le=100, description="每页条数"),
    user_id: Optional[int] = Query(None, description="按用户ID筛选"),
    rating: Optional[int] = Query(None, ge=1, le=5, description="按评分筛选(1-5)"),
    feedback_type: Optional[str] = Query(None, description="按反馈类型筛选"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """分页查询AI反馈记录列表。

    支持按用户ID、评分和反馈类型进行筛选。
    匹配Java后端 AiFeedbackController 的 GET /feedback/list 接口。

    Args:
        current: 当前页码，从1开始。
        size: 每页条数，最大100。
        user_id: 按用户ID筛选（可选）。
        rating: 按评分筛选（可选，1-5）。
        feedback_type: 按反馈类型筛选（可选）。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含分页反馈数据的统一响应。
    """
    try:
        data = await AiFeedbackService.page_feedback(
            current=current,
            size=size,
            user_id=user_id,
            rating=rating,
            feedback_type=feedback_type,
        )
        return Result.success(data=data, message="查询成功").model_dump()
    except BusinessException as e:
        logger.warning(f"[AI反馈路由] 查询反馈列表业务异常: code={e.code}, message={e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()
