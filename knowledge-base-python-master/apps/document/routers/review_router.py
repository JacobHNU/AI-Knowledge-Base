"""文档审核路由 - 匹配 Java DocumentReviewController 全部端点。

提供文档审核工作流：提交审核、审批/驳回、审核记录分页查询、
当前用户审核任务列表、待审核计数、审核统计、批量审批及审核历史。
"""

from fastapi import APIRouter, Depends, Query, Body
from loguru import logger
from typing import Optional, List
from pydantic import BaseModel, Field

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from common.operation_log import operation_log
from common.serializer import model_to_dict
from apps.document.services.document_review_service import DocumentReviewService
from apps.document.schemas.review import (
    ReviewSubmitDTO,
    ReviewQueryDTO,
    DocumentReviewVO,
    ReviewPageVO,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# POST /submit/{document_id}  -- 提交审核（匹配 Java POST /review/submit/{documentId}）
# ---------------------------------------------------------------------------

@router.post("/submit/{document_id}")
@operation_log(module="文档审核", operation="提交审核", description="提交文档审核")
async def submit_for_review_by_path(
    document_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """提交文档进行审核（仅通过路径参数传入文档 ID）。

    对应 Java POST /review/submit/{documentId}，前端页面直接点击"提交审核"按钮调用此接口。
    审核记录创建时审核人未分配（reviewer_id = null），由后续审核流程分配。

    Args:
        document_id: 文档 ID（路径参数）
    """
    logger.info(
        f"审核提交请求(路径参数): doc_id={document_id}, user_id={user.user_id}"
    )
    try:
        dto = ReviewSubmitDTO(
            document_id=document_id,
            reviewer_ids=None,
            review_level=1,
            comment=None,
        )
        result = await DocumentReviewService.submit_review(
            dto=dto,
            user_id=user.user_id,
        )
        logger.info(f"审核提交成功: doc_id={document_id}")
        return Result.success(message="提交审核成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"提交审核失败: doc_id={document_id}, error={e}")
        return Result.error(message="提交审核失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 提交审核（带请求体，静态路径）
# ---------------------------------------------------------------------------

@router.post("")
async def submit_for_review(
    dto: ReviewSubmitDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """提交文档进行审核。

    创建 DocumentReview 记录并通知审核者。
    若指定 reviewer_ids，则分配特定审核者；
    否则自动分配具有审核/管理员角色的用户。

    Args:
        dto: 审核提交数据（文档 ID、审核者列表、审核级别等）
    """
    logger.info(
        f"审核提交请求: doc_id={dto.document_id}, reviewers={dto.reviewer_ids}, "
        f"user_id={user.user_id}"
    )
    try:
        result = await DocumentReviewService.submit_review(
            dto=dto,
            user_id=user.user_id,
        )
        logger.info(f"审核提交成功: doc_id={dto.document_id}")
        return Result.success(message="提交审核成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"提交审核失败: doc_id={dto.document_id}, error={e}")
        return Result.error(message="提交审核失败").model_dump()


# ---------------------------------------------------------------------------
# GET /page  -- 审核记录分页查询（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/page")
async def page_reviews(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    document_id: Optional[int] = Query(default=None, ge=1, description="按文档 ID 筛选"),
    reviewer_id: Optional[int] = Query(default=None, ge=1, description="按审核者 ID 筛选"),
    review_result: Optional[int] = Query(default=None, ge=0, le=2, description="审核结果: 0=待审核, 1=通过, 2=驳回"),
    review_level: Optional[int] = Query(default=None, ge=1, le=3, description="审核级别: 1=初级, 2=中级, 3=终审"),
    keyword: Optional[str] = Query(default=None, description="关键词搜索（文档标题）"),
    authorId: Optional[int] = Query(default=None, description="按文档作者 ID 筛选"),
    sort_field: str = Query(default="created_at", description="排序字段"),
    sort_order: str = Query(default="desc", description="排序方向"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """分页查询审核记录（支持多条件筛选）。

    可按文档 ID、审核者、结果、级别等条件过滤，并指定排序字段和方向。
    """
    logger.debug(f"审核列表查询: page={current}/{size}, doc_id={document_id}")
    try:
        query = ReviewQueryDTO(
            current=current,
            size=size,
            document_id=document_id,
            reviewer_id=reviewer_id,
            review_result=review_result,
            review_level=review_level,
            keyword=keyword,
            authorId=authorId,
            sort_field=sort_field,
            sort_order=sort_order,
        )
        result = await DocumentReviewService.page_reviews(query)
        logger.info(f"审核列表查询成功: total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取审核列表失败: error={e}")
        return Result.error(message="获取审核列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /tasks  -- 当前用户的审核任务列表（静态路径）
# 对应 Java: GET /review/tasks?status=&page=&pageSize=&keyword=&authorId=
# ---------------------------------------------------------------------------

@router.get("/tasks")
async def get_review_tasks(
    status: Optional[str] = Query(default=None, description="审核状态: pending/approved/rejected"),
    page: int = Query(default=1, ge=1, description="页码"),
    pageSize: int = Query(default=10, ge=1, le=1000, description="每页条数"),
    keyword: Optional[str] = Query(default=None, description="关键词搜索"),
    authorId: Optional[int] = Query(default=None, description="作者ID筛选"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取当前登录用户的待审核任务列表。

    对应 Java 中 status 参数映射：pending→0, approved→1, rejected→2。

    Args:
        status: 审核状态（pending/approved/rejected）
        page: 页码
        pageSize: 每页条数
        keyword: 关键词搜索（文档标题）
        authorId: 按作者ID筛选
    """
    logger.info(f"审核任务查询: user_id={user.user_id}, status={status}, page={page}/{pageSize}")
    try:
        # 状态映射
        review_result = None
        if status:
            review_result = {"pending": 0, "approved": 1, "rejected": 2}.get(status)

        query = ReviewQueryDTO(
            current=page,
            size=pageSize,
            review_result=review_result,
            keyword=keyword,
            authorId=authorId,
            sort_field="created_at",
            sort_order="desc",
        )
        result = await DocumentReviewService.page_reviews(query)
        logger.info(f"审核任务查询成功: user_id={user.user_id}, total={result.total}")
        return Result.success(data=result, message="审核任务查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"审核任务查询失败: user_id={user.user_id}, error={e}")
        return Result.error(message="审核任务查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /tasks/pending-count  -- 待审核计数（静态路径）
# ---------------------------------------------------------------------------

@router.get("/tasks/pending-count")
async def get_pending_review_count(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取当前用户的待审核数量。

    返回审核结果为 PENDING（待处理）且分配给当前用户的审核记录总数。

    Returns:
        data.pending_count: 待审核数量
    """
    logger.info(f"待审核计数查询: user_id={user.user_id}")
    try:
        pending_reviews = await DocumentReviewService.get_pending_reviews(
            reviewer_id=user.user_id,
        )
        count = len(pending_reviews) if pending_reviews else 0
        logger.info(f"待审核计数: user_id={user.user_id}, count={count}")
        return Result.success(
            data={"pending_count": count},
            message="待审核计数查询成功",
        ).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"待审核计数查询失败: user_id={user.user_id}, error={e}")
        return Result.error(message="待审核计数查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /tasks/stats  -- 审核统计（静态路径）
# ---------------------------------------------------------------------------

@router.get("/tasks/stats")
async def get_review_stats(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取审核统计信息。

    返回当前用户的各类审核状态统计数据：
    - 待审核数 (pending)
    - 已通过数 (approved)
    - 已驳回数 (rejected)
    - 总审核数 (total)

    Returns:
        审核统计数据
    """
    logger.info(f"审核统计查询: user_id={user.user_id}")
    try:
        stats = await DocumentReviewService.get_review_stats(
            reviewer_id=user.user_id,
        )
        logger.info(
            f"审核统计: user_id={user.user_id}, pending={stats['pending']}, "
            f"approved={stats['approved']}, rejected={stats['rejected']}"
        )
        return Result.success(data=stats, message="审核统计查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"审核统计查询失败: user_id={user.user_id}, error={e}")
        return Result.error(message="审核统计查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{docId}/current  -- 文档当前审核状态（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/documents/{doc_id}/current")
async def get_document_current_review(
    doc_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取指定文档的当前审核状态。

    匹配 Java GET /review/documents/{documentId}/current，
    返回单个 DocumentReviewVO（与 Java 格式完全一致）。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"文档当前审核查询: doc_id={doc_id}, user_id={user.user_id}")
    try:
        current_review = await DocumentReviewService.get_current_review_by_document(doc_id)

        logger.info(
            f"文档当前审核查询成功: doc_id={doc_id}, "
            f"result={current_review.get('reviewResult') if current_review else None}"
        )
        return Result.success(data=current_review, message="success").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档当前审核查询失败: doc_id={doc_id}, error={e}")
        return Result.error(message="文档审核状态查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{docId}/history  -- 文档审核历史
# ---------------------------------------------------------------------------

@router.get("/documents/{doc_id}/history")
async def get_document_review_history(
    doc_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取指定文档的完整审核历史。

    匹配 Java GET /review/documents/{documentId}/history，
    返回 `Result<List<DocumentReviewVO>>`，按审核轮次升序排列。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"文档审核历史查询: doc_id={doc_id}, user_id={user.user_id}")
    try:
        reviews = await DocumentReviewService.get_reviews_by_document(doc_id)
        logger.info(
            f"文档审核历史查询成功: doc_id={doc_id}, review_count={len(reviews)}"
        )
        return Result.success(data=reviews, message="success").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档审核历史查询失败: doc_id={doc_id}, error={e}")
        return Result.error(message="文档审核历史查询失败").model_dump()


# ---------------------------------------------------------------------------
# POST /tasks/batch-review  -- 批量审批（静态路径）
# ---------------------------------------------------------------------------

@router.post("/tasks/batch-review")
@operation_log(module="文档审核", operation="批量审核", description="批量审核文档")
async def batch_review(
    ids: List[int] = Query(..., description="审核记录 ID 列表"),
    result: int = Query(..., ge=1, le=2, description="审核结果: 1=通过, 2=驳回"),
    comment: Optional[str] = Query(default=None, description="批量审核备注"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量审批/驳回审核任务。

    一次处理多条审核记录，统一设置结果和备注。

    Args:
        ids: 审核记录 ID 列表
        result: 审核结果（1=通过，2=驳回）
        comment: 统一的审核备注
    """
    logger.info(
        f"批量审批请求: ids={ids}, result={result}, user_id={user.user_id}"
    )
    try:
        success_count = 0
        failed_ids = []

        for review_id in ids:
            try:
                if result == 1:
                    # 批量通过
                    await DocumentReviewService.approve_review(
                        review_id=review_id,
                        comment=comment,
                        reviewer_id=user.user_id,
                        reviewer_name=user.username or str(user.user_id),
                    )
                else:
                    # 批量驳回
                    await DocumentReviewService.reject_review(
                        review_id=review_id,
                        comment=comment,
                        reviewer_id=user.user_id,
                        reviewer_name=user.username or str(user.user_id),
                    )
                success_count += 1
            except Exception as ex:
                logger.warning(f"批量审批-处理失败: review_id={review_id}, error={ex}")
                failed_ids.append(review_id)

        action_name = "通过" if result == 1 else "驳回"
        logger.info(
            f"批量审批完成: {action_name}, requested={len(ids)}, "
            f"succeeded={success_count}, failed={len(failed_ids)}"
        )
        return Result.success(
            data={
                "action": action_name,
                "requested": len(ids),
                "succeeded": success_count,
                "failed_ids": failed_ids,
            },
            message=f"批量审批完成: {success_count} 条{action_name}",
        ).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"批量审批失败: ids={ids}, error={e}")
        return Result.error(message="批量审批失败").model_dump()


# ---------------------------------------------------------------------------
# POST /tasks/{taskId}/review  -- 单条审核（匹配 Java POST /review/tasks/{taskId}/review）
# ---------------------------------------------------------------------------

class _ReviewActionBody(BaseModel):
    """审核动作请求体 —— 匹配 Java ReviewActionDTO。"""
    status: str = Field(..., description="审核结果: approved=通过, rejected=驳回")
    comment: Optional[str] = Field(default=None, description="审核意见")


@router.post("/tasks/{taskId}/review")
@operation_log(module="文档审核", operation="审核操作", description="审核文档")
async def review_task(
    taskId: int,
    body: _ReviewActionBody = Body(...),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """对审核任务执行通过或驳回操作（统一端点，匹配 Java）。

    根据 body.status 自动路由：
    - "approved" → 审核通过
    - "rejected" → 审核驳回

    Args:
        taskId: 审核记录 ID
        body: 审核动作（status + 可选 comment）
    """
    logger.info(
        f"审核操作请求: task_id={taskId}, status={body.status}, user_id={user.user_id}"
    )
    try:
        reviewer_name = user.username or str(user.user_id)
        if body.status.lower() == "approved":
            result = await DocumentReviewService.approve_review(
                review_id=taskId,
                comment=body.comment,
                reviewer_id=user.user_id,
                reviewer_name=reviewer_name,
            )
            logger.info(f"审核已通过: task_id={taskId}")
            return Result.success(message="审核已通过", data=model_to_dict(result)).model_dump()
        elif body.status.lower() == "rejected":
            result = await DocumentReviewService.reject_review(
                review_id=taskId,
                comment=body.comment,
                reviewer_id=user.user_id,
                reviewer_name=reviewer_name,
            )
            logger.info(f"审核已驳回: task_id={taskId}")
            return Result.success(message="审核已驳回", data=model_to_dict(result)).model_dump()
        else:
            logger.warning(f"无效的审核结果: task_id={taskId}, status={body.status}")
            return Result.error(message=f"无效的审核结果：{body.status}").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"审核操作失败: task_id={taskId}, status={body.status}, error={e}")
        return Result.error(message="审核操作失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}/approve  -- 通过审核
# ---------------------------------------------------------------------------

@router.put("/{id}/approve")
async def approve_review(
    id: int,
    review_comment: Optional[str] = Query(default=None, description="通过备注"),
    review_level: int = Query(default=1, ge=1, le=3, description="审核级别"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批准一条审核记录。

    将审核状态更新为已通过，并可能更新文档状态。

    Args:
        id: 审核记录 ID
        review_comment: 通过备注/意见
        review_level: 审核级别
    """
    logger.info(f"审核通过请求: review_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentReviewService.approve_review(
            review_id=id,
            comment=review_comment,
            reviewer_id=user.user_id,
            reviewer_name=user.username or str(user.user_id),
        )
        logger.info(f"审核已通过: review_id={id}, doc_id={result.document_id}")
        return Result.success(message="审核已通过", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"审核通过操作失败: review_id={id}, error={e}")
        return Result.error(message="审核通过失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}/reject  -- 驳回审核
# ---------------------------------------------------------------------------

@router.put("/{id}/reject")
async def reject_review(
    id: int,
    review_comment: Optional[str] = Query(default=None, description="驳回原因"),
    review_level: int = Query(default=1, ge=1, le=3, description="审核级别"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """驳回一条审核记录并附驳回原因。

    将审核状态更新为已驳回。

    Args:
        id: 审核记录 ID
        review_comment: 驳回原因/意见
        review_level: 审核级别
    """
    logger.info(f"审核驳回请求: review_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentReviewService.reject_review(
            review_id=id,
            comment=review_comment,
            reviewer_id=user.user_id,
            reviewer_name=user.username or str(user.user_id),
        )
        logger.info(f"审核已驳回: review_id={id}, doc_id={result.document_id}")
        return Result.success(message="审核已驳回", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"审核驳回操作失败: review_id={id}, error={e}")
        return Result.error(message="审核驳回失败").model_dump()
