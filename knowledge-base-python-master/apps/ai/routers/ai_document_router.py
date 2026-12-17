"""AI文档处理路由 - 文档摘要、大纲生成、内容扩展、优化接口。

提供面向文档场景的AI辅助处理API：
- POST /document/summary              - 生成文档摘要
- POST /document/summary/stream       - 流式生成文档摘要
- POST /document/summary/content       - 基于内容生成摘要
- POST /document/summary/content/stream - 基于内容流式生成摘要
- POST /document/outline              - 生成文档大纲/结构
- POST /document/outline/stream       - 流式生成文档大纲
- POST /document/expand               - 扩展文档章节内容
- POST /document/optimize             - 优化文档内容表达

与Java后端 AiDocumentController 功能一一对应。
"""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from loguru import logger

from common.result import Result
from common.deps import get_current_user, get_optional_user, UserContext
from apps.ai.schemas.writing import (
    DocumentSummaryRequest,
    DocumentOutlineRequest,
    DocumentExpandRequest,
    DocumentOptimizeRequest,
)
from apps.ai.services.ai_document_service import AiDocumentService

router = APIRouter(tags=["AI文档处理"])


# ---------------------------------------------------------------------------
# POST /document/summary - 生成文档摘要
# ---------------------------------------------------------------------------

@router.post("/document/summary")
async def document_summary(
    req: DocumentSummaryRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """使用LLM生成文档摘要。

    对文档内容进行智能摘要，保留核心要点。
    支持控制摘要的最大长度。

    Args:
        req: DocumentSummaryRequest，包含文档内容和最大摘要长度。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含摘要内容和原文长度的统一响应。
    """
    logger.info(f"文档摘要请求: user={user.user_id}, content_len={len(req.content)}, max_length={req.max_length}")

    result = await AiDocumentService.generate_document_summary(
        content=req.content,
        max_length=req.max_length,
    )
    logger.info(f"文档摘要完成: user_id={user.user_id}, summary_len={len(result.get('summary', ''))}")

    return Result.success(
        data=result,
        message="文档摘要生成成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /document/outline - 生成文档大纲
# ---------------------------------------------------------------------------

@router.post("/document/outline")
async def document_outline(
    req: DocumentOutlineRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """使用LLM生成文档的结构化大纲。

    根据文档标题和内容，生成有层次的大纲结构，
    支持指定期望的章节数量。

    Args:
        req: DocumentOutlineRequest，包含文档标题、内容和期望章节数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含Markdown格式大纲的统一响应。
    """
    logger.info(f"文档大纲请求: user={user.user_id}, title='{req.title}', sections={req.sections}")

    result = await AiDocumentService.generate_document_outline(
        title=req.title,
        content=req.content,
        sections=req.sections,
    )
    logger.info(f"文档大纲生成完成: user_id={user.user_id}, outline_len={len(result.get('outline', ''))}")

    return Result.success(
        data=result,
        message="文档大纲生成成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /document/expand - 扩展文档章节内容
# ---------------------------------------------------------------------------

@router.post("/document/expand")
async def document_expand(
    req: DocumentExpandRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """使用LLM扩展文档的某个章节/段落。

    根据原始内容和指定的章节标题，展开该部分的详细内容，
    可提供额外的上下文信息辅助生成。

    Args:
        req: DocumentExpandRequest，包含原始内容、章节标题和可选上下文。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含扩展后内容的统一响应。
    """
    logger.info(f"文档内容扩展请求: user={user.user_id}, section='{req.section}', content_len={len(req.content)}")

    result = await AiDocumentService.expand_document_section(
        content=req.content,
        section=req.section,
        context=req.context,
    )
    logger.info(f"文档内容扩展完成: user_id={user.user_id}, expanded_len={len(result.get('expanded_content', ''))}")

    return Result.success(
        data=result,
        message="文档内容扩展成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /document/optimize - 优化文档内容
# ---------------------------------------------------------------------------

@router.post("/document/optimize")
async def document_optimize(
    req: DocumentOptimizeRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """优化文档内容表达 - 对应 Java AiDocumentController.optimizeContent()。

    支持语法修正（grammar）、风格优化（style）、清晰度提升（clarity）、简洁性优化（conciseness）。

    Args:
        req: DocumentOptimizeRequest，包含待优化内容和优化类型。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含优化后内容的统一响应。
    """
    logger.info(f"文档优化请求: user={user.user_id}, type={req.optimization_type}, content_len={len(req.content)}")

    result = await AiDocumentService.optimize_document_content(
        content=req.content,
        optimization_type=req.optimization_type,
    )
    logger.info(f"文档优化完成: user_id={user.user_id}, result_len={len(result.get('result', ''))}")

    return Result.success(
        data=result,
        message="文档内容优化成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /document/summary/content - 基于内容生成摘要
# ---------------------------------------------------------------------------

@router.post("/document/summary/content")
async def document_summary_by_content(
    req: DocumentSummaryRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """基于文本内容生成文档摘要 - 对应 Java AiDocumentController.generateSummaryByContent()。

    与 /document/summary 功能相同，接收文档内容文本（非文件上传）。

    Args:
        req: DocumentSummaryRequest，包含文档内容和最大摘要长度。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含摘要内容和原文长度的统一响应。
    """
    logger.info(f"文档摘要(content)请求: user={user.user_id}, content_len={len(req.content)}, max_length={req.max_length}")

    result = await AiDocumentService.generate_document_summary(
        content=req.content,
        max_length=req.max_length,
    )
    logger.info(f"文档摘要(content)完成: user_id={user.user_id}, summary_len={len(result.get('summary', ''))}")

    return Result.success(
        data=result,
        message="文档摘要生成成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /document/summary/stream - 流式文档摘要
# ---------------------------------------------------------------------------

@router.post("/document/summary/stream")
async def document_summary_stream(
    req: DocumentSummaryRequest,
    user: UserContext = Depends(get_optional_user),
):
    """流式生成文档摘要 - 对应 Java AiDocumentController.generateSummaryStream()。

    通过 Server-Sent Events 实时返回摘要生成结果。

    Args:
        req: DocumentSummaryRequest。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: SSE流式响应。
    """
    logger.info(f"文档摘要流式请求: user={user.user_id}, content_len={len(req.content)}")

    return StreamingResponse(
        AiDocumentService._stream_wrap(
            AiDocumentService.generate_document_summary,
            process_type="summary",
            content=req.content,
            max_length=req.max_length,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# POST /document/outline/stream - 流式文档大纲
# ---------------------------------------------------------------------------

@router.post("/document/outline/stream")
async def document_outline_stream(
    req: DocumentOutlineRequest,
    user: UserContext = Depends(get_optional_user),
):
    """流式生成文档大纲 - 对应 Java AiDocumentController.generateOutlineStream()。

    通过 Server-Sent Events 实时返回大纲生成结果。

    Args:
        req: DocumentOutlineRequest。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: SSE流式响应。
    """
    logger.info(f"文档大纲流式请求: user={user.user_id}, title='{req.title}'")

    return StreamingResponse(
        AiDocumentService._stream_wrap(
            AiDocumentService.generate_document_outline,
            process_type="outline",
            title=req.title,
            content=req.content,
            sections=req.sections,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# POST /document/summary/content/stream - 基于内容流式生成摘要
# ---------------------------------------------------------------------------

@router.post("/document/summary/content/stream")
async def document_summary_content_stream(
    req: DocumentSummaryRequest,
    user: UserContext = Depends(get_optional_user),
):
    """基于文本内容流式生成文档摘要 - 对应 Java AiDocumentController.generateSummaryByContentStream()。

    Args:
        req: DocumentSummaryRequest。
        user: 当前登录用户上下文。

    Returns:
        StreamingResponse: SSE流式响应。
    """
    logger.info(f"文档摘要(content)流式请求: user={user.user_id}, content_len={len(req.content)}")

    return StreamingResponse(
        AiDocumentService._stream_wrap(
            AiDocumentService.generate_document_summary,
            process_type="summary",
            content=req.content,
            max_length=req.max_length,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )
