"""AI写作辅助路由 - 写作优化、润色、摘要、翻译、生成、扩写等接口。

提供全面的AI写作辅助API：
- POST /assist      - AI写作优化（支持风格、语气、篇幅控制）
- POST /polish      - 文本润色
- POST /summarize   - 文本摘要
- POST /translate   - 文本翻译
- POST /generate    - 内容生成
- POST /expand      - 文本扩写
- POST /optimize    - 文本优化/精炼
- POST /continue    - AI续写
- GET  /templates   - 获取可用写作模板列表
"""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from loguru import logger

from common.result import Result
from common.deps import get_current_user, get_optional_user, UserContext
from apps.ai.schemas.writing import (
    WritingRequest,
    WritingResponse,
    PolishRequest,
    SummarizeRequest,
    TranslateRequest,
    WritingGenerateRequest,
    WritingExpandRequest,
    WritingOptimizeRequest,
    WritingContinueRequest,
)
from apps.ai.services.ai_writing_service import AiWritingService

router = APIRouter(tags=["AI写作"])


# ---------------------------------------------------------------------------
# GET /templates - 获取写作模板列表
# ---------------------------------------------------------------------------

@router.get("/templates")
async def list_writing_templates(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取所有可用的AI写作模板列表。

    包括工作报告、商务邮件、通用文章、会议纪要、社交媒体、方案策划等模板。

    Args:
        user: 当前登录用户上下文。

    Returns:
        Result: 包含模板列表的统一响应。
    """
    logger.info(f"查询写作模板列表: user_id={user.user_id}")

    templates = AiWritingService.get_writing_templates()
    logger.info(f"返回 {len(templates)} 个写作模板")

    return Result.success(
        data=templates,
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /assist - AI写作优化
# ---------------------------------------------------------------------------

@router.post("/assist")
async def ai_writing_assist(
    req: WritingRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """AI写作优化 - 根据风格、语气、篇幅等参数改进文本。

    支持流式(SSE)和非流式两种模式。

    Args:
        req: WritingRequest，包含内容、风格、语气、篇幅和自定义指令。
        user: 当前登录用户上下文。

    Returns:
        Result 或 StreamingResponse: 优化后的文本。
    """
    logger.info(f"AI写作优化: user={user.user_id}, style={req.style}, tone={req.tone}, stream={req.stream}")

    if req.stream:
        return StreamingResponse(
            AiWritingService.writing_assist_stream(
                content=req.content,
                style=req.style,
                tone=req.tone,
                length=req.length,
                instruction=req.instruction,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    result = await AiWritingService.writing_assist(
        content=req.content,
        style=req.style,
        tone=req.tone,
        length=req.length,
        instruction=req.instruction,
        stream=False,
    )
    logger.info(f"写作优化完成: user_id={user.user_id}")
    return Result.success(data=result, message="写作优化完成").model_dump()


# ---------------------------------------------------------------------------
# POST /polish - 文本润色
# ---------------------------------------------------------------------------

@router.post("/polish")
async def ai_polish_text(
    req: PolishRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """文本润色 - 提升文本质量，使表达更流畅、优雅、专业。

    Args:
        req: PolishRequest，包含待润色文本和目标风格。
        user: 当前登录用户上下文。

    Returns:
        Result 或 StreamingResponse: 润色后的文本。
    """
    logger.info(f"文本润色: user={user.user_id}, style={req.style}, stream={req.stream}")

    if req.stream:
        # 流式润色：复用 writing_assist_stream，提供润色专用指令
        return StreamingResponse(
            AiWritingService.writing_assist_stream(
                content=req.content,
                style=req.style or "formal",
                tone="professional",
                instruction=f"请对以下文本进行润色优化，保持原意不变，使表达更加流畅、优雅、专业。目标风格：{req.style or '正式严谨'}",
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    result = await AiWritingService.polish_text(req.content, req.style)
    logger.info(f"文本润色完成: user_id={user.user_id}")
    return Result.success(
        data={"result": result},
        message="文本润色完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /summarize - 文本摘要
# ---------------------------------------------------------------------------

@router.post("/summarize")
async def ai_summarize_text(
    req: SummarizeRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """文本摘要 - 将长文本压缩为指定长度的精炼摘要。

    Args:
        req: SummarizeRequest，包含待摘要文本和最大长度。
        user: 当前登录用户上下文。

    Returns:
        Result: 摘要结果。
    """
    logger.info(f"文本摘要: user={user.user_id}, max_length={req.max_length}, content_len={len(req.content)}")

    result = await AiWritingService.summarize_text(req.content, req.max_length)
    logger.info(f"文本摘要完成: user_id={user.user_id}, result_len={len(result)}")

    return Result.success(
        data={"result": result},
        message="文本摘要完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /translate - 文本翻译
# ---------------------------------------------------------------------------

@router.post("/translate")
async def ai_translate_text(
    req: TranslateRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """文本翻译 - 将文本翻译为目标语言。

    支持中文、英文、日文、法文、德文、韩文、西班牙文等。

    Args:
        req: TranslateRequest，包含待翻译文本、目标语言和源语言（可选）。
        user: 当前登录用户上下文。

    Returns:
        Result: 翻译结果。
    """
    logger.info(f"文本翻译: user={user.user_id}, target={req.target_language}, source={req.source_language}")

    result = await AiWritingService.translate_text(req.content, req.target_language, req.source_language)
    logger.info(f"翻译完成: user_id={user.user_id}, result_len={len(result)}")

    return Result.success(
        data={"result": result, "target_language": req.target_language},
        message="翻译完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /generate - 内容生成
# ---------------------------------------------------------------------------

@router.post("/generate")
async def ai_generate_content(
    req: WritingGenerateRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """AI内容生成 - 根据提示词和模板生成文章、邮件、报告等。

    支持多种写作模板：工作报告、商务邮件、通用文章、会议纪要、社交媒体、方案策划。

    对应 Java AiWritingController.generate()。

    Args:
        req: WritingGenerateRequest（兼容 Java WritingRequestDTO），
            包含 topic, requirements, contentType, style, tone, length,
            existingContent, actionType, templateId, model。
        user: 当前登录用户上下文。

    Returns:
        Result: 生成的内容。
    """
    logger.info(f"内容生成: user={user.user_id}, topic='{req.topic[:40]}...', contentType={req.contentType}, actionType={req.actionType}")

    result = await AiWritingService.generate_content(
        topic=req.topic,
        requirements=req.requirements,
        content_type=req.contentType,
        style=req.style,
        tone=req.tone,
        length=req.length,
        existing_content=req.existingContent,
        action_type=req.actionType,
        template_id=req.templateId,
        model=req.model,
    )
    logger.info(f"内容生成完成: user_id={user.user_id}, result_len={len(result.get('content', ''))}")

    return Result.success(
        data=result,
        message="内容生成完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /generate/stream - 流式内容生成
# ---------------------------------------------------------------------------

@router.post("/generate/stream")
async def ai_generate_content_stream(
    req: WritingGenerateRequest,
    user: UserContext = Depends(get_optional_user),
):
    """流式生成AI写作内容（SSE）- 对应 Java AiWritingController.generateStream()。

    通过 Server-Sent Events 实时返回生成的内容块。
    Java 实现模拟流式：按 10 字符分块发送，最后发送 done 事件（含 content/tokens/wordCount/model）。

    Args:
        req: WritingGenerateRequest（兼容 Java WritingRequestDTO）。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: SSE流式响应。
    """
    logger.info(f"流式内容生成: user={user.user_id}, topic='{req.topic[:40]}...', contentType={req.contentType}")

    return StreamingResponse(
        AiWritingService.generate_content_stream(
            topic=req.topic,
            requirements=req.requirements,
            content_type=req.contentType,
            style=req.style,
            tone=req.tone,
            length=req.length,
            existing_content=req.existingContent,
            action_type=req.actionType,
            template_id=req.templateId,
            model=req.model,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# POST /expand - 文本扩写
# ---------------------------------------------------------------------------

@router.post("/expand")
async def ai_expand_text(
    req: WritingExpandRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """文本扩写 - 在原文基础上扩展更多内容。

    支持多种扩写方向：增加细节、增加分析、增加示例、一般扩写。

    对应 Java AiWritingController.expand()。

    Args:
        req: WritingExpandRequest（兼容 Java WritingRequestDTO），
            existingContent 为待扩写文本，topic 可提供上下文。
        user: 当前登录用户上下文。

    Returns:
        Result: 扩写后的文本。
    """
    logger.info(f"文本扩写: user={user.user_id}, topic='{req.topic}', existing_len={len(req.existingContent or '')}")

    result = await AiWritingService.expand_text(
        content=req.existingContent or "",
        direction=req.requirements or "general",
        length=req.length,
    )
    logger.info(f"文本扩写完成: user_id={user.user_id}, result_len={len(result.get('result', ''))}")

    return Result.success(
        data=result,
        message="文本扩写完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /optimize - 文本优化/精炼
# ---------------------------------------------------------------------------

@router.post("/optimize")
async def ai_optimize_text(
    req: WritingOptimizeRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """文本优化/精炼 - 提升文本质量，修正语法错误，优化表达。

    对应 Java AiWritingController.optimize()。

    Args:
        req: WritingOptimizeRequest（兼容 Java WritingRequestDTO），
            existingContent 为待优化文本。
        user: 当前登录用户上下文。

    Returns:
        Result: 优化后的文本。
    """
    logger.info(f"文本优化: user={user.user_id}, style={req.style}")

    result = await AiWritingService.optimize_text(
        content=req.existingContent or "",
        style=req.style,
    )
    logger.info(f"文本优化完成: user_id={user.user_id}, result_len={len(result.get('result', ''))}")

    return Result.success(
        data=result,
        message="文本优化完成",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /continue - AI续写
# ---------------------------------------------------------------------------

@router.post("/continue")
async def ai_continue_writing(
    req: WritingContinueRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """AI续写 - 根据上下文继续写作。

    保持与前面内容一致的风格、语气和内容连贯性。

    对应 Java AiWritingController.continueWriting()。

    Args:
        req: WritingContinueRequest（兼容 Java WritingRequestDTO），
            existingContent 为续写上下文文本。
        user: 当前登录用户上下文。

    Returns:
        Result: 续写的内容。
    """
    logger.info(f"AI续写: user={user.user_id}, existing_len={len(req.existingContent or '')}")

    result = await AiWritingService.continue_writing(
        context=req.existingContent or "",
        conversation_id=None,
    )
    logger.info(f"AI续写完成: user_id={user.user_id}, result_len={len(result.get('result', ''))}")

    return Result.success(
        data=result,
        message="AI续写完成",
    ).model_dump()
