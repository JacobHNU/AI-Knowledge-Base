"""KAG聊天路由 - 知识图谱增强对话接口。

提供知识图谱增强的对话和搜索API：
- POST /chat        - KAG增强对话（图检索 + 向量检索 + LLM）
- POST /chat/stream - KAG增强流式对话
- POST /search      - KAG图检索（仅检索，不经过LLM生成）

与Java后端 KAG ChatController 功能对应。
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from apps.ai.kag.kag_chat_service import kag_chat, kag_chat_stream
from apps.ai.kag.kag_retrieval_service import graph_retrieval, fused_retrieval

router = APIRouter(tags=["KAG知识增强"])


# ---------------------------------------------------------------------------
# POST /chat - KAG增强对话
# ---------------------------------------------------------------------------


@router.post("/chat")
async def kag_chat_endpoint(
    query: str = Query(..., description="用户问题/查询"),
    model: str = Query("qwen", description="模型 key（实际模型名由后端配置决定）"),
    top_k: int = Query(5, ge=1, le=20, description="检索结果数"),
    max_hops: int = Query(2, ge=1, le=5, description="知识图谱最大跳数"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """KAG增强对话：结合知识图谱和向量检索进行综合问答。

    同时使用知识图谱的结构化知识（Neo4j图查询）和文档向量检索（ES kNN），
    为LLM提供更全面的上下文信息，生成知识增强的回答。

    处理流程（匹配 Java KAGChatController）：
    1. 混合融合检索（并行 RAG + KAG，合并去重排序）
    2. 构建 KAG 提示词（实体 + 推理路径 + 文档片段 + 用户问题）
    3. 调用 LLM 生成综合答案
    4. 返回 ChatResponseVO 格式（content, citations, graphContext）

    Args:
        query: 用户的问题或查询文本。
        model: LLM模型名称。
        top_k: 检索的返回结果数。
        max_hops: 知识图谱遍历的最大跳数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含 answer, citations, graphContext 的统一响应。
    """
    logger.info(
        f"KAG对话: user={user.user_id}, query='{query[:50]}...', "
        f"top_k={top_k}, max_hops={max_hops}"
    )

    result = await kag_chat(
        query=query,
        model=model,
        top_k=top_k,
        max_hops=max_hops,
    )
    logger.info(f"KAG对话完成: user_id={user.user_id}")

    return Result.success(data=result, message="KAG知识增强回答成功").model_dump()


# ---------------------------------------------------------------------------
# POST /chat/stream - KAG增强流式对话
# ---------------------------------------------------------------------------


@router.post("/chat/stream")
async def kag_chat_stream_endpoint(
    query: str = Query(..., description="用户问题/查询"),
    model: str = Query("qwen", description="模型 key（实际模型名由后端配置决定）"),
    top_k: int = Query(5, ge=1, le=20, description="检索结果数"),
    max_hops: int = Query(2, ge=1, le=5, description="知识图谱最大跳数"),
    user: UserContext = Depends(get_current_user),
):
    """KAG增强流式对话：通过SSE逐步返回回复。

    结合知识图谱遍历和向量检索结果，使用SSE协议逐字推送AI回答。
    done 事件包含 content, citations, fromKnowledgeBase, graphContext。

    Args:
        query: 用户问题。
        model: LLM模型名称。
        top_k: 检索结果数。
        max_hops: 知识图谱最大跳数。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: text/event-stream格式的流式响应。
    """
    logger.info(f"KAG流式对话: user={user.user_id}, query='{query[:50]}...'")

    return StreamingResponse(
        kag_chat_stream(
            query=query,
            model=model,
            top_k=top_k,
            max_hops=max_hops,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# POST /search - KAG图检索（不经过LLM生成）
# ---------------------------------------------------------------------------


@router.post("/search")
async def kag_search_endpoint(
    query: str = Query(..., description="查询文本"),
    top_k: int = Query(10, ge=1, le=50, description="返回结果数"),
    max_hops: int = Query(2, ge=1, le=5, description="知识图谱最大跳数"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """KAG知识图谱检索 - 仅图检索，不经过LLM生成。

    对知识图谱进行实体链接和图遍历检索，返回结构化的知识图谱上下文信息。
    同时返回混合融合检索结果（RAG + KAG 合并去重后）。

    Args:
        query: 查询文本。
        top_k: 返回的结果数上限。
        max_hops: 知识图谱遍历的最大跳数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含知识图谱检索结果的统一响应。
    """
    logger.info(
        f"KAG图检索: user={user.user_id}, query='{query[:50]}...', "
        f"top_k={top_k}, max_hops={max_hops}"
    )

    try:
        # 使用融合检索获取知识图谱结果
        fused = await fused_retrieval(query, top_k=top_k, max_hops=max_hops)
        kag_context = fused.get("kag_context", {})
        fused_results = fused.get("fused_results", [])
        rag_results = fused.get("rag_results", [])

        logger.info(
            f"KAG检索完成: KAG实体={len(kag_context.get('matched_entities', []))}个, "
            f"KAG路径={len(kag_context.get('reasoning_paths', []))}条, "
            f"融合结果={len(fused_results)}条"
        )

        return Result.success(
            data={
                "query": query,
                "graphContext": {
                    "matchedEntities": kag_context.get("matched_entities", []),
                    "reasoningPaths": kag_context.get("reasoning_paths", []),
                    "associatedChunks": kag_context.get("associated_chunks", []),
                    "hasResults": kag_context.get("has_results", False),
                },
                "fusedResults": fused_results,
                "ragResults": rag_results,
            },
            message="KAG检索完成",
        ).model_dump()
    except Exception as e:
        logger.error(f"KAG检索失败: {e}")
        return Result.success(
            data={
                "query": query,
                "graphContext": {
                    "matchedEntities": [],
                    "reasoningPaths": [],
                    "associatedChunks": [],
                    "hasResults": False,
                },
                "fusedResults": [],
                "ragResults": [],
                "error": str(e),
            },
            message="KAG检索完成（部分结果可能缺失）",
        ).model_dump()
