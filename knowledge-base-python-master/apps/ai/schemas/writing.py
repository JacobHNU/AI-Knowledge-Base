"""AI写作辅助数据结构 - 写作请求、润色、摘要、翻译、生成等请求/响应模型。

支持写作优化、文本润色、摘要提取、翻译、内容生成、续写等多种AI写作场景。
"""

from typing import Optional, List
from pydantic import BaseModel, Field, model_validator


class WritingRequest(BaseModel):
    """AI写作优化请求参数。

    Attributes:
        content: 待处理的原始文本内容。
        style: 写作风格：formal（正式）/ casual（轻松）/ academic（学术）/ business（商务）/ creative（创意）。
        tone: 语气：professional（专业）/ friendly（友好）/ enthusiastic（热情）/ neutral（中性）。
        length: 目标篇幅：short（简短）/ medium（中等）/ long（详细）。
        instruction: 自定义写作指令，提供特殊要求。
        stream: 是否启用SSE流式返回。
    """
    content: str = Field(..., min_length=1, description="输入文本内容")
    style: Optional[str] = Field(None, description="写作风格: formal/casual/academic/business/creative")
    tone: Optional[str] = Field(None, description="语气: professional/friendly/enthusiastic/neutral")
    length: Optional[str] = Field(None, description="目标篇幅: short/medium/long")
    instruction: Optional[str] = Field(None, description="自定义写作指令")
    stream: bool = Field(False, description="是否使用SSE流式返回")


class WritingResponse(BaseModel):
    """AI写作处理响应数据。

    Attributes:
        result: 生成/优化后的文本。
        suggestions: 写作改进建议列表（可选）。
    """
    result: str = Field(..., description="生成/优化后的文本")
    suggestions: Optional[List[str]] = Field(None, description="写作改进建议")


class PolishRequest(BaseModel):
    """文本润色请求参数。

    Attributes:
        content: 待润色的文本内容。
        style: 目标风格，默认formal（正式严谨）。
        stream: 是否启用SSE流式返回。
    """
    content: str = Field(..., min_length=1, description="待润色文本")
    style: Optional[str] = Field("formal", description="目标风格: formal/casual/academic/business")
    stream: bool = Field(False, description="是否使用SSE流式返回")


class SummarizeRequest(BaseModel):
    """文本摘要请求参数。

    Attributes:
        content: 待摘要的文本内容。
        max_length: 最大摘要长度（字数），范围50-2000。
        stream: 是否启用SSE流式返回。
    """
    content: str = Field(..., min_length=1, description="待摘要文本")
    max_length: int = Field(200, ge=50, le=2000, description="最大摘要字数(50-2000)")
    stream: bool = Field(False, description="是否使用SSE流式返回")


class TranslateRequest(BaseModel):
    """文本翻译请求参数。

    Attributes:
        content: 待翻译的文本内容。
        target_language: 目标语言代码，如 en/zh/ja/fr/de/ko/es。
        source_language: 源语言代码，不传则自动检测。
        stream: 是否启用SSE流式返回。
    """
    content: str = Field(..., min_length=1, description="待翻译文本")
    target_language: str = Field("en", description="目标语言代码: en/zh/ja/fr/de/ko/es")
    source_language: Optional[str] = Field(None, description="源语言代码，不传自动检测")
    stream: bool = Field(False, description="是否使用SSE流式返回")


class WritingGenerateRequest(BaseModel):
    """AI写作通用请求参数 - 对应 Java WritingRequestDTO。

    用于 POST /writing/generate, /writing/generate/stream, /writing/expand,
    /writing/optimize, /writing/continue 接口。

    Attributes:
        topic: 写作主题/标题（必填）。
        requirements: 写作要求/补充说明（可选）。
        contentType: 内容类型: article/report/documentation/email/announcement。
        style: 写作风格: formal/casual/technical/creative/academic。
        tone: 语气: neutral/enthusiastic/serious/friendly/authoritative。
        length: 期望字数（可选，数字类型）。
        existingContent: 已有内容（扩写/优化/续写时使用）。
        actionType: 操作类型: generate/expand/optimize/continue。
        templateId: 模板ID（可选）。
        model: 模型名称（可选）。
    """
    topic: str = Field(..., min_length=1, description="写作主题/标题")
    requirements: Optional[str] = Field(None, description="写作要求/补充说明")
    contentType: Optional[str] = Field(None, description="内容类型: article/report/documentation/email/announcement")
    style: Optional[str] = Field(None, description="写作风格: formal/casual/technical/creative/academic")
    tone: Optional[str] = Field(None, description="语气: neutral/enthusiastic/serious/friendly/authoritative")
    length: Optional[int] = Field(None, description="期望字数")
    existingContent: Optional[str] = Field(None, description="已有内容")
    actionType: Optional[str] = Field(None, description="操作类型: generate/expand/optimize/continue")
    templateId: Optional[str] = Field(None, description="模板ID")
    model: Optional[str] = Field(None, description="模型名称")


class WritingExpandRequest(BaseModel):
    """文本扩写请求参数 - 与 Java WritingRequestDTO 兼容。

    用于 POST /writing/expand 接口。
    前端发送的字段与 WritingGenerateRequest 相同，actionType='expand'。

    Attributes:
        topic: 写作主题（可选，用于上下文）。
        existingContent: 待扩写的文本内容（必需）。
        length: 目标字数。
        requirements: 扩写要求。
        style: 写作风格。
        contentType: 内容类型。
        actionType: 操作类型标识。
    """
    topic: Optional[str] = Field(None, description="写作主题")
    requirements: Optional[str] = Field(None, description="扩写要求")
    contentType: Optional[str] = Field(None, description="内容类型")
    style: Optional[str] = Field(None, description="写作风格")
    tone: Optional[str] = Field(None, description="语气")
    length: Optional[int] = Field(None, description="目标字数")
    existingContent: Optional[str] = Field(None, description="待扩写的文本内容")
    actionType: Optional[str] = Field(None, description="操作类型")
    templateId: Optional[str] = Field(None, description="模板ID")
    model: Optional[str] = Field(None, description="模型名称")


class WritingOptimizeRequest(BaseModel):
    """文本优化/精炼请求参数 - 与 Java WritingRequestDTO 兼容。

    用于 POST /writing/optimize 接口。
    前端发送的字段与 WritingGenerateRequest 相同，actionType='optimize'。

    Attributes:
        topic: 写作主题（可选，用于上下文）。
        existingContent: 待优化的文本内容（必需）。
        requirements: 优化要求。
        style: 目标风格。
        contentType: 内容类型。
        actionType: 操作类型标识。
    """
    topic: Optional[str] = Field(None, description="写作主题")
    requirements: Optional[str] = Field(None, description="优化要求")
    contentType: Optional[str] = Field(None, description="内容类型")
    style: Optional[str] = Field(None, description="目标风格")
    tone: Optional[str] = Field(None, description="语气")
    length: Optional[int] = Field(None, description="目标字数")
    existingContent: Optional[str] = Field(None, description="待优化的文本内容")
    actionType: Optional[str] = Field(None, description="操作类型")
    templateId: Optional[str] = Field(None, description="模板ID")
    model: Optional[str] = Field(None, description="模型名称")


class WritingContinueRequest(BaseModel):
    """AI续写请求参数 - 与 Java WritingRequestDTO 兼容。

    用于 POST /writing/continue 接口。
    前端发送的字段与 WritingGenerateRequest 相同，actionType='continue'。

    Attributes:
        topic: 写作主题（可选，用于上下文）。
        existingContent: 续写所需的上下文文本（必需）。
        requirements: 续写要求。
        style: 写作风格（保持一致性）。
        length: 目标字数。
        contentType: 内容类型。
        actionType: 操作类型标识。
    """
    topic: Optional[str] = Field(None, description="写作主题")
    requirements: Optional[str] = Field(None, description="续写要求")
    contentType: Optional[str] = Field(None, description="内容类型")
    style: Optional[str] = Field(None, description="写作风格")
    tone: Optional[str] = Field(None, description="语气")
    length: Optional[int] = Field(None, description="目标字数")
    existingContent: Optional[str] = Field(None, description="续写上下文文本")
    actionType: Optional[str] = Field(None, description="操作类型")
    templateId: Optional[str] = Field(None, description="模板ID")
    model: Optional[str] = Field(None, description="模型名称")


class DocumentSummaryRequest(BaseModel):
    """文档摘要生成请求参数（用于 POST /document/summary 等接口）。

    同时兼容 Java DocumentProcessDTO 格式和 Python 扁平格式。

    Attributes:
        content: 文档内容。
        max_length: 最大摘要长度。
        title: 文档标题（Java 格式）。
        processType: 处理类型（Java 格式）。
        processParams: 处理参数（Java 格式，包含 summaryLength）。
    """
    content: str = Field(..., min_length=1, description="文档内容")
    max_length: Optional[int] = Field(200, ge=50, le=2000, description="最大摘要字数(50-2000)")
    title: Optional[str] = Field(None, description="文档标题")
    processType: Optional[str] = Field(None, alias="processType", description="处理类型")
    processParams: Optional[dict] = Field(None, alias="processParams", description="处理参数")

    @model_validator(mode="after")
    def _resolve_max_length(self) -> "DocumentSummaryRequest":
        """从 Java 格式的 processParams.summaryLength 提取 max_length。"""
        if self.processParams and isinstance(self.processParams, dict):
            sl = self.processParams.get("summaryLength")
            if sl is not None and self.max_length == 200:
                # Use Java-format summaryLength only if max_length is still default
                object.__setattr__(self, "max_length", min(max(sl, 50), 2000))
        return self


class DocumentOutlineRequest(BaseModel):
    """文档大纲生成请求参数（用于 POST /document/outline 接口）。

    Attributes:
        title: 文档标题。
        content: 文档内容。
        sections: 期望的大纲章节数。
    """
    title: str = Field(..., min_length=1, description="文档标题")
    content: Optional[str] = Field(None, description="文档内容（可选）")
    sections: Optional[int] = Field(5, ge=1, le=20, description="期望章节数(1-20)")


class DocumentExpandRequest(BaseModel):
    """文档内容扩展请求参数（用于 POST /document/expand 接口）。

    Attributes:
        content: 原始内容。
        section: 需要展开的章节/段落标题。
        context: 额外上下文信息。
    """
    content: str = Field(..., min_length=1, description="原始内容")
    section: str = Field(..., min_length=1, description="需要展开的章节/段落标题")
    context: Optional[str] = Field(None, description="额外上下文信息")


class DocumentOptimizeRequest(BaseModel):
    """文档内容优化请求参数（用于 POST /document/optimize 接口）。

    对应 Java DocumentProcessDTO（AiDocumentController.optimizeContent）。

    Attributes:
        content: 待优化内容。
        optimization_type: 优化类型（grammar/style/clarity/conciseness）。
    """
    content: str = Field(..., min_length=1, description="待优化内容")
    optimization_type: Optional[str] = Field("clarity", description="优化类型: grammar/style/clarity/conciseness")
