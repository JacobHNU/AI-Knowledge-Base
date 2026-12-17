"""AI聊天路由 - 对话和流式对话接口。

提供与AI智能助手对话的REST API端点：
- POST /chat        - 非流式对话（一次性返回完整回复）
- POST /chat/stream - SSE流式对话（逐字推送回复）
- GET  /chat/models - 获取可用的LLM模型列表
"""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from loguru import logger

from common.result import Result
from common.deps import get_current_user, get_optional_user, UserContext
from apps.ai.schemas.chat import ChatRequest, ChatResponse
from apps.ai.services.ai_chat_service import AiChatService
from apps.ai.services.ai_writing_service import AiWritingService

router = APIRouter(tags=["AI智能助手"])


# ---------------------------------------------------------------------------
# GET /chat/models - 获取可用LLM模型列表
# ---------------------------------------------------------------------------

@router.get("/chat/models")
async def list_chat_models(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取所有可用的LLM大模型列表。

    返回包含模型ID、名称、描述和提供商信息的模型列表，
    包括通义千问和DeepSeek等模型系列。
    """
    logger.info(f"查询可用模型列表: user_id={user.user_id}")

    models = AiWritingService.get_available_models()
    logger.info(f"返回 {len(models)} 个可用模型")

    return Result.success(
        data=models,
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /chat - 非流式AI对话
# ---------------------------------------------------------------------------

@router.post("/chat")
async def ai_chat(
    req: ChatRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """与AI进行非流式对话（一次性返回完整回复）。

    Args:
        req: ChatRequest，包含消息内容、模型、温度等参数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含ChatResponse数据的统一响应。
    """
    logger.info(f"AI对话请求: user={user.user_id}, model={req.model}, stream={req.stream}, msg='{req.message[:40]}...'")

    response: ChatResponse = await AiChatService.chat(
        user_id=user.user_id,
        message=req.message,
        model=req.model,
        conversation_id=req.conversation_id,
        temperature=req.temperature,
        max_tokens=req.max_tokens,
        system_prompt=req.systemPrompt,
        enable_rag=req.enableRag,
        enable_kag=req.enableKag,
    )

    logger.info(f"AI对话完成: user={user.user_id}, conv_id={response.conversation_id}, msg_id={response.message_id}")
    return Result.success(
        data=response.model_dump(),
        message="AI回复成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /chat/stream - SSE流式AI对话
# ---------------------------------------------------------------------------

@router.post("/chat/stream")
async def ai_chat_stream(
    req: ChatRequest,
    user: UserContext = Depends(get_optional_user),
):
    """与AI进行SSE流式对话（逐字推送AI回复）。

    使用Server-Sent Events协议，每个文本增量通过data块实时推送到前端。
    完成后发送 [DONE] 信号。

    Args:
        req: ChatRequest，包含消息内容、模型、温度等参数。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: text/event-stream 媒体类型的流式响应。
    """
    logger.info(f"AI流式对话请求: user={user.user_id}, model={req.model}, msg='{req.message[:40]}...'")

    return StreamingResponse(
        AiChatService.chat_stream(
            user_id=user.user_id,
            message=req.message,
            model=req.model,
            conversation_id=req.conversation_id,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            system_prompt=req.systemPrompt,
            enable_rag=req.enableRag,
            enable_kag=req.enableKag,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
