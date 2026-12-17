"""RAG聊天路由 - 检索增强生成对话接口。

提供基于文档检索的增强对话API：
- POST /chat        - RAG增强对话（检索文档 + LLM生成回答）
- POST /chat/stream - RAG增强流式对话
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from apps.ai.rag.rag_chat_service import rag_chat, rag_chat_stream

router = APIRouter(tags=["RAG检索增强"])


# ---------------------------------------------------------------------------
# POST /chat - RAG增强对话
# ---------------------------------------------------------------------------


@router.post("/chat")
async def rag_chat_endpoint(
    query: str = Query(..., description="用户问题/查询"),
    model: str = Query("qwen", description="模型 key（实际模型名由后端配置决定）"),
    top_k: int = Query(5, ge=1, le=20, description="检索的文档片段数"),
    conversation_id: Optional[str] = Query(None, alias="conversationId", description="对话ID"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """RAG检索增强对话：检索相关文档并生成带引文的回答。

    处理流程（匹配 Java RagChatController）：
    1. 获取或创建对话
    2. 混合检索（向量搜索 + 关键词搜索）+ LLM重排序
    3. 加载对话历史（最近20条）
    4. 构建 RAG 提示词（参考资料 + 用户问题）
    5. 调用LLM生成基于文档内容的回答
    6. 返回 ChatResponseVO 格式（conversationId, messageId, content, tokens, title, citations, fromKnowledgeBase）

    Args:
        query: 用户的问题或查询文本。
        model: LLM模型名称。
        top_k: 检索返回的文档片段数。
        conversation_id: 对话ID（可选，不传则创建新对话）。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含 ChatResponseVO 格式数据的统一响应。
    """
    # 将 conversation_id 字符串转为 int（如果提供）
    conv_id_int = None
    if conversation_id:
        try:
            conv_id_int = int(conversation_id)
        except (ValueError, TypeError):
            pass

    logger.info(
        f"RAG对话: user={user.user_id}, conv_id={conv_id_int}, "
        f"query='{query[:50]}...', top_k={top_k}"
    )

    result = await rag_chat(
        query=query,
        user_id=user.user_id,
        conversation_id=conv_id_int,
        model=model,
        top_k=top_k,
    )
    logger.info(f"RAG对话完成: user_id={user.user_id}")

    return Result.success(data=result, message="RAG检索增强回答成功").model_dump()


# ---------------------------------------------------------------------------
# POST /chat/stream - RAG增强流式对话
# ---------------------------------------------------------------------------


@router.post("/chat/stream")
async def rag_chat_stream_endpoint(
    query: str = Query(..., description="用户问题/查询"),
    model: str = Query("qwen", description="模型 key（实际模型名由后端配置决定）"),
    top_k: int = Query(5, ge=1, le=20, description="检索的文档片段数"),
    conversation_id: Optional[str] = Query(None, alias="conversationId", description="对话ID"),
    user: UserContext = Depends(get_current_user),
):
    """RAG增强流式对话：检索文档并通过SSE流式返回回答。

    处理流程（匹配 Java RagChatController.ragChatStream）：
    1. 获取或创建对话，加载历史
    2. 混合检索 + LLM重排序
    3. SSE流式输出 LLM 生成内容
    4. done 事件返回 ChatResponseVO（conversationId, messageId, citations, fromKnowledgeBase）

    Args:
        query: 用户问题。
        model: LLM模型名称。
        top_k: 检索文档片段数。
        conversation_id: 对话ID（可选）。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: SSE流式响应。
    """
    conv_id_int = None
    if conversation_id:
        try:
            conv_id_int = int(conversation_id)
        except (ValueError, TypeError):
            pass

    logger.info(
        f"RAG流式对话: user={user.user_id}, conv_id={conv_id_int}, "
        f"query='{query[:50]}...'"
    )

    return StreamingResponse(
        rag_chat_stream(
            query=query,
            user_id=user.user_id,
            conversation_id=conv_id_int,
            model=model,
            top_k=top_k,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
