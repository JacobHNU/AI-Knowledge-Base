"""RAG混合搜索路由 - 文档检索接口。

提供混合检索（向量搜索 + 关键词搜索）的API：
- POST / - 混合搜索，融合向量和关键词搜索结果
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from apps.ai.rag.rag_retrieval_service import hybrid_search

router = APIRouter(tags=["RAG搜索"])


# ---------------------------------------------------------------------------
# POST / - RAG混合检索
# ---------------------------------------------------------------------------


@router.post("")
async def rag_search(
    query: str = Query(..., description="搜索查询文本"),
    top_k: int = Query(10, ge=1, le=50, description="返回结果数"),
    vec_weight: float = Query(0.6, ge=0.0, le=1.0, description="向量搜索在RRF融合中的权重"),
    kw_weight: float = Query(0.4, ge=0.0, le=1.0, description="关键词搜索在RRF融合中的权重"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """RAG混合检索：结合向量搜索和关键词搜索，通过RRF融合排序。

    同时执行向量相似度搜索（kNN）和BM25关键词搜索，
    通过Reciprocal Rank Fusion (RRF) 算法融合排序结果，
    返回相关性最高的文档片段。

    Args:
        query: 搜索查询文本。
        top_k: 返回的最大结果数。
        vec_weight: 向量搜索在RRF中的权重（0-1）。
        kw_weight: 关键词搜索在RRF中的权重（0-1）。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含搜索结果总数和列表的统一响应。
    """
    logger.info(
        f"RAG混合检索: user={user.user_id}, query='{query[:50]}...', "
        f"top_k={top_k}, vec_w={vec_weight}, kw_w={kw_weight}"
    )

    results = await hybrid_search(
        query=query,
        top_k=top_k,
        vec_weight=vec_weight,
        kw_weight=kw_weight,
    )

    # 格式化结果用于响应
    formatted_results = []
    for item in results:
        formatted_results.append({
            "doc_id": item.get("doc_id"),
            "chunk_id": item.get("chunk_id"),
            # 保留文档标题/章节与各维度得分，便于前端展示来源与调试
            "document_title": item.get("document_title"),
            "heading": item.get("heading"),
            "content": item.get("content", "")[:500],  # 截断长内容
            "score": item.get("rrf_score", item.get("score", 0)),
            "vector_score": item.get("vector_score"),
            "bm25_score": item.get("bm25_score"),
            "metadata": item.get("metadata", {}),
        })

    logger.info(f"RAG混合检索完成: total_results={len(formatted_results)}")
    return Result.success(
        data={
            "total": len(formatted_results),
            "results": formatted_results,
        },
        message="RAG搜索完成",
    ).model_dump()
