"""评论管理路由 - 匹配 Java CommentController 全部端点。

提供文档评论的完整管理功能：创建评论/回复、分页查询评论列表、
删除评论、评论点赞/取消点赞，以及查询特定评论的回复列表。
"""

from fastapi import APIRouter, Depends, Query, Body
from loguru import logger
from typing import Optional
from pydantic import BaseModel, Field

from common.result import Result, ResultCode
from common.serializer import model_to_dict
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from common.operation_log import operation_log
from apps.document.services.comment_service import CommentService
from apps.document.schemas.comment import (
    CommentCreateDTO,
    CommentQueryDTO,
    CommentVO,
    CommentPageVO,
)

router = APIRouter()


# ── 内部辅助模型：POST /document/{id} 请求体（不含 document_id，由路径提供） ──

class _PageDocumentCommentsBody(BaseModel):
    """分页查询文档评论的请求体 -- 对应 Java CommentQueryDTO（POST body）。

    document_id 从路径参数获取，不在请求体中。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    sortBy: str = Field(default="created_at", alias="sortField", description="排序字段")
    sortOrder: str = Field(default="desc", description="排序方向: asc / desc")

    model_config = {"populate_by_name": True}


# ---------------------------------------------------------------------------
# POST /document/{document_id}  -- 分页查询文档评论（匹配 Java POST /comments/document/{documentId}）
# ---------------------------------------------------------------------------


@router.post("/document/{document_id}")
async def page_document_comments(
    document_id: int,
    body: _PageDocumentCommentsBody = Body(...),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """分页查询文档的评论列表 -- 对应 Java pageDocumentComments()。

    document_id 作为路径参数，分页/排序参数在 POST 请求体中（与 Java 完全一致）。

    Args:
        document_id: 文档 ID（路径参数）
        body: 分页和排序参数
    """
    logger.debug(
        f"分页查询文档评论: doc_id={document_id}, page={body.current}/{body.size}, "
        f"sort={body.sortBy} {body.sortOrder}"
    )
    try:
        query = CommentQueryDTO(
            current=body.current,
            size=body.size,
            document_id=document_id,
            parent_id=None,
            status=None,
            sort_field=body.sortBy,
            sort_order=body.sortOrder,
        )
        result = await CommentService.get_comments(
            doc_id=document_id, query=query
        )
        logger.info(
            f"分页查询文档评论成功: doc_id={document_id}, total={result.total}"
        )
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分页查询文档评论失败: doc_id={document_id}, error={e}")
        return Result.error(message="查询评论列表失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 创建评论
# ---------------------------------------------------------------------------

@router.post("")
@operation_log(module="评论管理", operation="创建评论", description="创建文档评论")
async def create_comment(
    dto: CommentCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """创建新评论或回复。

    - 若 parent_id=0，这是一条顶级评论。
    - 若 parent_id>0，这是对某条评论的回复。
    - 创建后会递增文档的 comment_count 和父评论的 reply_count（如果适用）。

    Args:
        dto: 评论创建数据（文档 ID、内容、父评论 ID 等）
    """
    logger.info(
        f"评论创建请求: doc_id={dto.document_id}, parent_id={dto.parent_id}, "
        f"user_id={user.user_id}"
    )
    try:
        result = await CommentService.create_comment(
            dto=dto,
            user_id=user.user_id,
            user_name=user.username or str(user.user_id),
            user_avatar=user.avatar,
        )
        logger.info(f"评论创建成功: comment_id={result.id}, doc_id={dto.document_id}")
        return Result.success(message="评论成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"评论创建失败: doc_id={dto.document_id}, error={e}")
        return Result.error(message="评论失败").model_dump()


# ---------------------------------------------------------------------------
# GET /  -- 查询文档评论列表
# ---------------------------------------------------------------------------

@router.get("")
async def list_comments(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    document_id: int = Query(..., ge=1, description="文档 ID"),
    parent_id: int = Query(default=None, ge=0, description="按父评论 ID 过滤; 0=仅顶级评论"),
    status: int = Query(default=None, ge=0, le=2, description="评论状态: 0=隐藏, 1=可见, 2=已删除"),
    sort_field: str = Query(default="created_at", description="排序字段"),
    sort_order: str = Query(default="asc", description="排序方向 asc/desc"),
) -> Result:
    """分页查询文档的评论列表（含嵌套回复）。

    - 当 parent_id 为 None 时：返回顶级评论及其嵌套回复。
    - 当 parent_id 为 0 时：仅返回顶级评论。

    Args:
        current: 页码
        size: 每页条数
        document_id: 文档 ID
        parent_id: 父评论筛选
        status: 状态筛选
        sort_field: 排序字段
        sort_order: 排序方向
    """
    logger.debug(f"评论列表查询: doc_id={document_id}, page={current}/{size}")
    try:
        query = CommentQueryDTO(
            current=current,
            size=size,
            document_id=document_id,
            parent_id=parent_id,
            status=status,
            sort_field=sort_field,
            sort_order=sort_order,
        )
        result = await CommentService.get_comments(
            doc_id=document_id, query=query
        )
        logger.info(f"评论列表查询成功: doc_id={document_id}, total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取评论列表失败: doc_id={document_id}, error={e}")
        return Result.error(message="获取评论列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{parentId}/replies  -- 查询特定评论的回复（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/{parent_id}/replies")
async def get_comment_replies(
    parent_id: int,
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    sort_order: str = Query(default="asc", description="排序方向 asc/desc"),
) -> Result:
    """获取特定评论的所有回复。

    返回对 parent_id 指定评论的所有子评论列表（分页）。

    Args:
        parent_id: 父评论 ID（必须 > 0，即必须是一个已有的评论）
        current: 页码
        size: 每页条数
        sort_order: 排序方向
    """
    logger.info(f"评论回复查询: parent_id={parent_id}, page={current}/{size}")
    try:
        page_result = await CommentService.get_replies(
            parent_id=parent_id,
            current=current,
            size=size,
            sort_order=sort_order,
        )
        logger.info(
            f"评论回复查询成功: parent_id={parent_id}, total={page_result.total}"
        )
        return Result.success(data=page_result, message="回复列表查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取评论回复失败: parent_id={parent_id}, error={e}")
        return Result.error(message="获取评论回复失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{id}  -- 删除评论
# ---------------------------------------------------------------------------

@router.delete("/{id}")
@operation_log(module="评论管理", operation="删除评论", description="删除评论")
async def delete_comment(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """删除评论（软删除，设置 status=2）。

    仅评论作者或文档管理员可以删除评论。
    同时递减文档的 comment_count 和父评论的 reply_count。

    Args:
        id: 评论 ID
    """
    logger.info(f"评论删除请求: comment_id={id}, user_id={user.user_id}")
    try:
        await CommentService.delete_comment(
            comment_id=id,
            user_id=user.user_id,
        )
        logger.info(f"评论删除成功: comment_id={id}")
        return Result.success(message="评论删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"评论删除失败: comment_id={id}, error={e}")
        return Result.error(message="评论删除失败").model_dump()


# ---------------------------------------------------------------------------
# POST /{id}/like  -- 点赞评论
# ---------------------------------------------------------------------------

@router.post("/{id}/like")
@operation_log(module="评论管理", operation="点赞评论", description="点赞评论")
async def toggle_comment_like(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """切换评论的点赞状态（点赞 / 取消点赞）。

    若已点赞则取消（递减 comment.like_count），
    若未点赞则添加（递增 comment.like_count）。

    Args:
        id: 评论 ID
    """
    logger.info(f"评论点赞切换: comment_id={id}, user_id={user.user_id}")
    try:
        liked = await CommentService.toggle_comment_like(
            comment_id=id,
            user_id=user.user_id,
            username=user.username or str(user.user_id),
        )
        message = "点赞成功" if liked else "已取消点赞"
        logger.info(f"评论点赞状态: comment_id={id}, liked={liked}")
        return Result.success(message=message, data={"liked": liked}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"评论点赞操作失败: comment_id={id}, error={e}")
        return Result.error(message="操作失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{id}/like  -- 取消评论点赞
# ---------------------------------------------------------------------------

@router.delete("/{id}/like")
@operation_log(module="评论管理", operation="取消点赞", description="取消点赞评论")
async def unlike_comment(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """取消对评论的点赞。

    与 POST /{id}/like 的区别：该端点明确取消点赞，不会执行切换逻辑。

    Args:
        id: 评论 ID
    """
    logger.info(f"取消评论点赞请求: comment_id={id}, user_id={user.user_id}")
    try:
        # 显式取消点赞（不存在点赞记录时抛业务异常，不做切换）
        await CommentService.unlike_comment(comment_id=id, user_id=user.user_id)
        logger.info(f"评论取消点赞成功: comment_id={id}")
        return Result.success(message="已取消点赞").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"取消评论点赞失败: comment_id={id}, error={e}")
        return Result.error(message="取消点赞失败").model_dump()
