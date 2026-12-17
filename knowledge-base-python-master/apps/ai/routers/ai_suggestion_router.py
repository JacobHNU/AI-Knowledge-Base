"""AI建议路由 - 上下文感知的智能建议/推荐问题接口。

提供基于上下文的AI智能建议问题生成API：
- GET /suggestions - 根据上下文获取AI生成的建议问题/提示

本层为薄路由层，所有业务逻辑委托给 AiSuggestionService。
与Java后端 AiSuggestionController 功能一一对应。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, get_optional_user, UserContext
from common.exceptions import BusinessException
from apps.ai.services.ai_suggestion_service import AiSuggestionService

router = APIRouter(tags=["AI建议"])


# ---------------------------------------------------------------------------
# GET /suggestions - 获取AI生成的建议问题
# ---------------------------------------------------------------------------

@router.get("/suggestions")
async def get_suggestions(
    context: Optional[str] = Query(None, description="上下文信息，用于生成相关建议"),
    limit: int = Query(5, ge=1, le=10, description="返回建议数量(1-10)"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取AI生成的智能建议问题/提示。

    根据用户提供的上下文信息（如当前对话主题、文档内容等），
    使用LLM生成相关的建议问题，帮助用户深入探索话题。

    匹配Java后端 AiSuggestionController 的 GET /suggestions 接口。

    Args:
        context: 上下文信息（可选），用于生成相关建议。
        limit: 返回的建议数量，默认5，最大10。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含AI建议列表的统一响应。
    """
    try:
        data = await AiSuggestionService.generate_suggestions(
            context=context,
            limit=limit,
            user_id=user.user_id,
        )
        return Result.success(data=data, message="建议获取成功").model_dump()
    except BusinessException as e:
        logger.warning(f"[AI建议路由] 获取建议业务异常: code={e.code}, message={e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()
    except Exception as e:
        logger.error(f"[AI建议路由] 获取建议异常: error={str(e)}")
        return Result.error(message=f"获取建议失败: {str(e)}").model_dump()
