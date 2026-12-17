"""文档访问记录路由 - 匹配 Java DocumentAccessController 端点。

提供文档访问历史记录的增删查功能：记录访问事件、
获取最近访问列表、删除单条访问记录及清空全部访问历史。
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger
from typing import Optional

from common.result import Result, ResultCode
from common.deps import get_current_user, get_optional_user, UserContext
from common.exceptions import BusinessException
from apps.document.services.document_access_service import DocumentAccessService
from apps.document.schemas.access import DocumentAccessVO

router = APIRouter()


# ---------------------------------------------------------------------------
# POST /access/record  -- 记录文档访问
# ---------------------------------------------------------------------------

@router.post("/access/record")
async def record_access(
    document_id: int = Query(..., ge=1, description="文档 ID"),
    document_title: Optional[str] = Query(default=None, max_length=500, description="文档标题（可选，不传则自动查询）"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """记录一次文档访问事件。

    若该用户对同一文档已有访问记录，则更新时间戳；
    否则创建新的访问记录。

    Args:
        document_id: 被访问的文档 ID
        document_title: 文档标题（可选，用于前端展示，不传则从数据库查）
    """
    logger.info(
        f"文档访问记录: doc_id={document_id}, title={document_title}, user_id={user.user_id}"
    )
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        await DocumentAccessService.record_access(
            user_id=user.user_id,
            doc_id=document_id,
            doc_title=document_title,
        )
        logger.info(f"文档访问记录成功: user_id={user.user_id}, doc_id={document_id}")
        return Result.success(message="访问记录成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档访问记录失败: doc_id={document_id}, error={e}")
        return Result.error(message="访问记录失败").model_dump()


# ---------------------------------------------------------------------------
# GET /access/recent  -- 获取最近访问历史
# ---------------------------------------------------------------------------

@router.get("/access/recent")
async def get_recent_access(
    limit: int = Query(default=20, ge=1, le=100, description="返回记录条数上限"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取当前用户的最近文档访问历史。

    按访问时间倒序排列，返回轻量化的文档列表。

    Args:
        limit: 返回记录数，默认 20 条
    """
    logger.info(f"最近访问查询: user_id={user.user_id}, limit={limit}")
    try:
        result = await DocumentAccessService.get_recent_access(
            user_id=user.user_id,
            limit=limit,
        )
        logger.info(f"最近访问查询成功: user_id={user.user_id}, count={len(result)}")
        return Result.success(data=result, message="最近访问查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"最近访问查询失败: user_id={user.user_id}, error={e}")
        return Result.error(message="最近访问查询失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /access/remove/{documentId}  -- 删除单条访问记录
# ---------------------------------------------------------------------------

@router.delete("/access/remove/{document_id}")
async def remove_access_record(
    document_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """删除当前用户对指定文档的单条访问记录。

    仅删除该用户自己的访问记录，不影响其他用户。

    Args:
        document_id: 文档 ID
    """
    logger.info(f"删除访问记录请求: doc_id={document_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        await DocumentAccessService.delete_access(
            user_id=user.user_id,
            doc_id=document_id,
        )
        logger.info(f"访问记录删除成功: user_id={user.user_id}, doc_id={document_id}")
        return Result.success(message="访问记录已删除").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"删除访问记录失败: doc_id={document_id}, error={e}")
        return Result.error(message="删除访问记录失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /access/clear  -- 清空全部访问历史
# ---------------------------------------------------------------------------

@router.delete("/access/clear")
async def clear_access_history(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """清空当前用户的所有文档访问历史。

    将所有访问记录标记为软删除（deleted=1）。
    """
    logger.info(f"清空访问历史请求: user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        await DocumentAccessService.clear_access(user_id=user.user_id)
        logger.info(f"访问历史清空成功: user_id={user.user_id}")
        return Result.success(message="访问历史已清空").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"清空访问历史失败: user_id={user.user_id}, error={e}")
        return Result.error(message="清空访问历史失败").model_dump()
