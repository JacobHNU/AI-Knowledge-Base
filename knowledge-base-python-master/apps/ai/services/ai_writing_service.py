"""AI写作辅助服务 - 写作优化、文本润色、摘要提取、翻译、内容生成、扩写等功能。

本模块提供了全面的AI写作辅助能力，包括：

主要功能：
    - 写作优化（支持风格、语气、篇幅控制）
    - 文本润色（使表达更流畅专业）
    - 摘要提取（控制长度，保留核心信息）
    - 多语言翻译（支持中/英/日/法/德/韩/西等）
    - 内容生成（根据提示词生成文章）
    - 文本扩写（增加细节、分析或示例）
    - 文本优化/精炼（提升文本质量）
    - AI续写（继续写作）
    - 写作模板管理（获取可用模板列表）
    - LLM模型列表查询（获取可用模型信息）

所有方法通过OpenAI兼容API调用Qwen大模型实现。
所有方法均为静态方法，可直接通过 AiWritingService.xxx() 调用，无需实例化。

日志前缀统一使用 [AI写作服务]，便于日志检索与问题定位。
"""

import json
from typing import Optional, AsyncGenerator, List, Dict, Any

from loguru import logger

from config import settings
from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.services.ai_chat_service import AiChatService


# ============================================================
# 系统提示词定义
# ============================================================

WRITING_SYSTEM_PROMPT = "你是一个专业的写作助手，精通中英文写作。请根据用户的要求对文本进行处理，输出高质量的写作结果。"

POLISH_SYSTEM_PROMPT = "你是一个专业的文本润色助手。请对用户提供的文本进行润色优化，保持原意不变，使表达更加流畅、优雅、专业。只返回润色后的文本。"

SUMMARIZE_SYSTEM_PROMPT = "你是一个专业的文本摘要助手。请对用户提供的文本生成简洁、准确的摘要，保留核心要点。只返回摘要内容。"

TRANSLATE_SYSTEM_PROMPT = "你是一个专业的翻译助手。请将用户提供的文本准确翻译，保持原文的风格和语气。只返回翻译后的文本。"

GENERATE_SYSTEM_PROMPT = "你是一个专业的内容创作助手。请根据用户的要求生成高质量的内容，结构清晰、内容详实、语言流畅。"

EXPAND_SYSTEM_PROMPT = "你是一个专业的写作助手。请根据用户提供的文本进行扩写，增加更多细节和深度，保持原文风格和主题一致。"

OPTIMIZE_SYSTEM_PROMPT = "你是一个专业的文本优化助手。请对用户提供的文本进行优化精炼，提升表达质量，修正语法错误，使内容更加精准优雅。"

CONTINUE_SYSTEM_PROMPT = "你是一个专业的写作助手。请根据用户提供的上下文继续写作，保持一致的风格、语气和内容连贯性。"

DOCUMENT_OUTLINE_SYSTEM_PROMPT = "你是一个专业的文档结构化助手。请根据用户提供的文档内容生成清晰、有层次的大纲结构。"

# ============================================================
# 写作模板定义
# ============================================================

# 可用的写作模板列表
WRITING_TEMPLATES: List[Dict[str, str]] = [
    {
        "id": "tech-solution",
        "name": "技术方案",
        "description": "适用于撰写技术方案文档，包含背景分析、方案设计、技术选型、实施计划等完整结构",
        "category": "技术文档",
        "prompt": "请撰写一份技术方案，包含以下部分：\n一、项目背景与目标\n二、技术现状分析\n三、方案设计\n四、技术选型说明\n五、实施计划\n六、风险评估与应对",
        "suggestedContentType": "article",
        "suggestedStyle": "technical",
    },
    {
        "id": "project-report",
        "name": "项目报告",
        "description": "适用于项目总结报告，包含项目概述、执行过程、成果分析、经验总结等",
        "category": "工作汇报",
        "prompt": "请撰写一份项目总结报告，包含以下部分：\n一、项目概述\n二、执行过程\n三、主要成果\n四、问题与挑战\n五、经验与反思\n六、下一步计划",
        "suggestedContentType": "report",
        "suggestedStyle": "formal",
    },
    {
        "id": "prd",
        "name": "产品需求文档(PRD)",
        "description": "适用于产品需求文档，包含需求背景、功能描述、用户场景、验收标准等",
        "category": "产品文档",
        "prompt": "请撰写一份产品需求文档(PRD)，包含以下部分：\n一、需求背景与目标\n二、目标用户分析\n三、核心功能说明\n四、用户使用流程\n五、交互设计要求\n六、验收标准",
        "suggestedContentType": "documentation",
        "suggestedStyle": "technical",
    },
    {
        "id": "api-doc",
        "name": "API接口文档",
        "description": "适用于编写API接口文档，包含接口说明、请求参数、响应格式、示例代码等",
        "category": "技术文档",
        "prompt": "请撰写一份API接口文档，包含以下部分：\n一、接口概述\n二、认证方式\n三、请求格式说明\n四、响应格式说明\n五、各接口详细说明（含请求示例和响应示例）\n六、错误码说明",
        "suggestedContentType": "documentation",
        "suggestedStyle": "technical",
    },
    {
        "id": "weekly-report",
        "name": "周报/工作汇报",
        "description": "适用于周报或工作汇报，包含本周工作、下周计划、问题反馈等",
        "category": "工作汇报",
        "prompt": "请撰写一份工作周报，包含以下部分：\n一、本周完成工作\n二、重点工作进展\n三、遇到的问题及解决方案\n四、下周工作计划\n五、需要协调的事项",
        "suggestedContentType": "report",
        "suggestedStyle": "formal",
    },
    {
        "id": "meeting-minutes",
        "name": "会议纪要",
        "description": "适用于会议纪要，包含会议信息、讨论内容、决议事项、待办任务等",
        "category": "工作汇报",
        "prompt": "请撰写一份会议纪要，包含以下部分：\n一、会议基本信息（时间、地点、参会人员）\n二、会议议题\n三、讨论内容要点\n四、决议事项\n五、待办任务及负责人\n六、下次会议时间",
        "suggestedContentType": "email",
        "suggestedStyle": "formal",
    },
    {
        "id": "announcement",
        "name": "公告通知",
        "description": "适用于公司内部公告或通知，包含公告事项、具体内容、执行要求等",
        "category": "行政文档",
        "prompt": "请撰写一份公告通知，包含以下部分：\n一、公告标题\n二、公告缘由\n三、具体事项说明\n四、执行要求或时间安排\n五、联系方式",
        "suggestedContentType": "announcement",
        "suggestedStyle": "formal",
    },
    {
        "id": "email-template",
        "name": "邮件模板",
        "description": "适用于编写工作邮件，包含邮件主题、称呼、正文、结尾等",
        "category": "日常沟通",
        "prompt": "请撰写一封工作邮件，包含以下要素：\n1. 清晰明确的邮件主题\n2. 恰当的称呼\n3. 简洁明了的事项说明\n4. 必要的背景信息\n5. 明确的行动要求或期望\n6. 专业的结尾和签名",
        "suggestedContentType": "email",
        "suggestedStyle": "formal",
    },
]

# 可用的LLM模型列表
AVAILABLE_MODELS: List[Dict[str, str]] = [
    {
        "key": "qwen",
        "displayName": "通义千问",
        "description": "阿里云大语言模型，支持多轮对话、文本生成等",
        "isDefault": True,
    },
    {
        "key": "deepseek",
        "displayName": "DeepSeek",
        "description": "深度求索大语言模型，擅长代码生成和深度推理",
        "isDefault": False,
    },
]


class AiWritingService:
    """AI写作辅助服务。

    提供全面的AI写作辅助能力，包括写作优化、文本润色、摘要提取、
    多语言翻译、内容生成、文本扩写、AI续写等功能。
    并管理写作模板和可用模型列表的查询。

    所有方法均为静态方法，可直接通过类名调用。
    """

    @staticmethod
    def _build_writing_prompt(content: str, style: Optional[str], tone: Optional[str], length: Optional[str], instruction: Optional[str]) -> str:
        """根据参数构建详细的写作优化提示词。

        Args:
            content: 原始文本内容。
            style: 写作风格：formal/casual/academic/business/creative。
            tone: 语气：professional/friendly/enthusiastic/neutral。
            length: 目标篇幅：short/medium/long。
            instruction: 自定义写作指令。

        Returns:
            str: 构建好的提示词字符串。
        """
        parts = ["请对以下文本进行写作优化："]
        if style:
            style_map = {
                "formal": "正式严谨",
                "casual": "轻松随意",
                "academic": "学术规范",
                "business": "商务专业",
                "creative": "创意活泼",
            }
            parts.append(f"- 写作风格：{style_map.get(style, style)}")
        if tone:
            tone_map = {
                "professional": "专业",
                "friendly": "友好",
                "enthusiastic": "热情",
                "neutral": "中性",
            }
            parts.append(f"- 语气：{tone_map.get(tone, tone)}")
        if length:
            length_map = {
                "short": "简短精炼（约200字以内）",
                "medium": "中等长度（约500字）",
                "long": "详细展开（约1000字以上）",
            }
            parts.append(f"- 篇幅：{length_map.get(length, length)}")
        if instruction:
            parts.append(f"- 特殊要求：{instruction}")
        parts.append(f"\n原文：\n{content}")
        parts.append("\n请直接输出优化后的文本：")
        return "\n".join(parts)

    # ============================================================
    # 写作优化服务
    # ============================================================

    @staticmethod
    async def writing_assist(
        content: str,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        length: Optional[str] = None,
        instruction: Optional[str] = None,
        stream: bool = False,
    ) -> dict:
        """AI写作优化 - 根据指定参数改进/重写文本。

        Args:
            content: 原始文本内容。
            style: 写作风格。
            tone: 语气。
            length: 目标篇幅。
            instruction: 自定义写作指令。
            stream: 是否流式（此方法用于非流式调用）。

        Returns:
            dict: 包含 result（优化后文本）和 suggestions（建议列表）的字典。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] AI写作优化: style={style}, tone={tone}, length={length}, content_len={len(content)}")
        prompt = AiWritingService._build_writing_prompt(content, style, tone, length, instruction)

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": WRITING_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            result_text = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 写作优化完成: result_len={len(result_text)}")

            return {
                "result": result_text,
                "suggestions": None,
            }
        except Exception as e:
            logger.error("[AI写作服务] 写作优化失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"AI写作服务调用失败: {str(e)}",
            )

    @staticmethod
    async def writing_assist_stream(
        content: str,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        length: Optional[str] = None,
        instruction: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """AI写作优化流式版本 - 通过SSE逐块返回优化文本。

        Args:
            content: 原始文本内容。
            style: 写作风格。
            tone: 语气。
            length: 目标篇幅。
            instruction: 自定义写作指令。

        Yields:
            str: SSE格式的数据块。

        Raises:
            LLM API调用异常时通过SSE流发送错误信息，不中断生成器。
        """
        logger.info(f"[AI写作服务] AI写作优化（流式）: style={style}, content_len={len(content)}")
        prompt = AiWritingService._build_writing_prompt(content, style, tone, length, instruction)

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            stream = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": WRITING_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices and len(chunk.choices) > 0:
                    delta = chunk.choices[0].delta
                    if delta and delta.content:
                        yield f"data: {json.dumps({'content': delta.content, 'done': False})}\n\n"

            yield f"data: {json.dumps({'content': '', 'done': True})}\n\n"
            yield "data: [DONE]\n\n"
            logger.info("[AI写作服务] 写作优化流式响应完成")
        except Exception as e:
            logger.error("[AI写作服务] 写作优化流式调用失败: {}", str(e))
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    # ============================================================
    # 文本润色服务
    # ============================================================

    @staticmethod
    async def polish_text(content: str, style: Optional[str] = "formal") -> str:
        """文本润色 - 提升文本质量，使表达更加流畅、优雅、专业。

        Args:
            content: 待润色的文本。
            style: 目标风格，默认为formal（正式严谨）。

        Returns:
            str: 润色后的文本。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 文本润色: style={style}, content_len={len(content)}")
        style_desc = {
            "formal": "正式严谨",
            "casual": "轻松随意",
            "academic": "学术规范",
            "business": "商务专业",
        }.get(style, style)

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": POLISH_SYSTEM_PROMPT},
                    {"role": "user", "content": f"请将以下文本润色为{style_desc}风格，保持原意不变：\n\n{content}"},
                ],
                temperature=0.5,
                max_tokens=4096,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 文本润色完成: result_len={len(result)}")
            return result
        except Exception as e:
            logger.error("[AI写作服务] 文本润色失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文本润色服务调用失败: {str(e)}",
            )

    # ============================================================
    # 文本摘要服务
    # ============================================================

    @staticmethod
    async def summarize_text(content: str, max_length: int = 200) -> str:
        """文本摘要 - 将长文本压缩为指定长度的摘要，保留核心信息。

        Args:
            content: 待摘要的文本。
            max_length: 最大摘要长度（字数），范围50-2000。

        Returns:
            str: 摘要文本。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 文本摘要: max_length={max_length}, content_len={len(content)}")
        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": SUMMARIZE_SYSTEM_PROMPT},
                    {"role": "user", "content": f"请对以下文本进行摘要，不超过{max_length}字，保留核心信息：\n\n{content}"},
                ],
                temperature=0.3,
                max_tokens=2048,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 文本摘要完成: result_len={len(result)}")
            return result
        except Exception as e:
            logger.error("[AI写作服务] 文本摘要失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文本摘要服务调用失败: {str(e)}",
            )

    # ============================================================
    # 文本翻译服务
    # ============================================================

    @staticmethod
    async def translate_text(
        content: str,
        target_language: str = "en",
        source_language: Optional[str] = None,
    ) -> str:
        """文本翻译 - 将文本翻译为目标语言。

        支持的语言代码：
        - en: 英文
        - zh: 中文
        - ja: 日文
        - fr: 法文
        - de: 德文
        - ko: 韩文
        - es: 西班牙文

        Args:
            content: 待翻译的文本。
            target_language: 目标语言代码，默认为英文。
            source_language: 源语言代码，不传则自动检测。

        Returns:
            str: 翻译后的文本。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 文本翻译: target={target_language}, source={source_language}, content_len={len(content)}")
        lang_names = {
            "en": "英文",
            "zh": "中文",
            "ja": "日文",
            "fr": "法文",
            "de": "德文",
            "ko": "韩文",
            "es": "西班牙文",
        }
        target_name = lang_names.get(target_language, target_language)

        instruction = (
            f"请将以下文本翻译成{target_name}。"
            if not source_language
            else f"请将以下{lang_names.get(source_language, source_language)}文本翻译成{target_name}。"
        )

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": TRANSLATE_SYSTEM_PROMPT},
                    {"role": "user", "content": f"{instruction}\n\n{content}"},
                ],
                temperature=0.3,
                max_tokens=4096,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 文本翻译完成: result_len={len(result)}")
            return result
        except Exception as e:
            logger.error("[AI写作服务] 文本翻译失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"翻译服务调用失败: {str(e)}",
            )

    # ============================================================
    # 内容生成服务
    # ============================================================

    @staticmethod
    def _build_writing_content_prompt(
        topic: str,
        content_type: Optional[str] = None,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        length: Optional[int] = None,
        requirements: Optional[str] = None,
        existing_content: Optional[str] = None,
    ) -> str:
        """构建写作提示词 - 对应 Java AiWritingServiceImpl.buildWritingPrompt()。

        将 WritingRequestDTO 的各字段组装为发送给 LLM 的完整提示词。

        Args:
            topic: 写作主题（必填）。
            content_type: 内容类型: article/report/documentation/email/announcement。
            style: 写作风格: formal/casual/technical/creative/academic。
            tone: 语气: neutral/enthusiastic/serious/friendly/authoritative。
            length: 期望字数。
            requirements: 写作要求/补充说明。
            existing_content: 已有内容（供参考或扩写）。

        Returns:
            str: 组装好的提示词。
        """
        prompt = []

        # 内容类型描述
        ct = content_type or "article"
        content_type_descriptions = {
            "report": "这是一份报告，要求结构清晰，数据翔实，论证充分",
            "documentation": "这是一份技术文档，要求准确、规范、可操作，包含代码示例",
            "email": "这是一封邮件，要求礼貌、简洁、重点突出",
            "announcement": "这是一份公告，要求正式、严谨、表述清楚",
        }
        prompt.append(content_type_descriptions.get(ct, "这是一篇文章，要求主题明确，逻辑清晰，表达流畅") + "。\n")

        # 风格描述
        st = style or "formal"
        style_descriptions = {
            "casual": "请使用轻松随意的风格，避免过于正式的表达",
            "technical": "请使用专业技术风格，适当使用专业术语，注重准确性和严谨性",
            "creative": "请使用具有创造性的表达方式，不拘泥于传统格式",
            "academic": "请使用学术论文风格，注重论证的严谨性和引用的规范性",
        }
        prompt.append(style_descriptions.get(st, "请使用正式规范的风格，表达专业、得体") + "。\n")

        # 语气描述（可选）
        if tone:
            tone_descriptions = {
                "enthusiastic": "语气热情积极，富有感染力",
                "serious": "语气严肃认真，注重权威性",
                "friendly": "语气友好亲切，拉近与读者的距离",
                "authoritative": "语气权威专业，展现专业深度",
            }
            prompt.append(tone_descriptions.get(tone.lower(), "语气平和中性，客观陈述") + "。\n")

        # 字数要求
        word_count = length if (length and length > 0) else 800
        prompt.append(f"字数要求：约{word_count}字。\n\n")

        # 写作主题
        prompt.append(f"写作主题：{topic}\n")

        # 写作要求（可选）
        if requirements:
            prompt.append(f"写作要求：{requirements}\n")

        # 参考内容（可选）
        if existing_content:
            prompt.append(f"\n参考内容：\n```\n{existing_content}\n```\n")

        return "".join(prompt)

    @staticmethod
    async def generate_content(
        topic: str,
        requirements: Optional[str] = None,
        content_type: Optional[str] = None,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        length: Optional[int] = None,
        existing_content: Optional[str] = None,
        action_type: Optional[str] = None,
        template_id: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """AI内容生成 - 根据主题和要求生成文章/邮件/报告等内容。

        对应 Java AiWritingServiceImpl.generate()。

        Args:
            topic: 写作主题。
            requirements: 写作要求/补充说明。
            content_type: 内容类型: article/report/documentation/email/announcement。
            style: 写作风格: formal/casual/technical/creative/academic。
            tone: 语气: neutral/enthusiastic/serious/friendly/authoritative。
            length: 期望字数。
            existing_content: 已有内容（可选参考）。
            action_type: 操作类型标识。
            template_id: 模板ID。
            model: 模型名称。

        Returns:
            dict: WritingResultVO 格式 - 包含 content（生成内容）, tokens, wordCount, model。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 内容生成: topic='{topic[:60]}...', content_type={content_type}, style={style}, model={model}")

        # 构建提示词（对应 Java buildWritingPrompt）
        user_prompt = AiWritingService._build_writing_content_prompt(
            topic=topic,
            content_type=content_type,
            style=style,
            tone=tone,
            length=length,
            requirements=requirements,
            existing_content=existing_content,
        )

        llm_model = model or "qwen"
        client, actual_model = await AiChatService._get_llm_client(llm_model)
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": GENERATE_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            result_text = response.choices[0].message.content or ""
            total_tokens = response.usage.total_tokens if response.usage else 0
            logger.info(f"[AI写作服务] 内容生成完成: result_len={len(result_text)}, tokens={total_tokens}")

            return {
                "content": result_text,
                "tokens": total_tokens,
                "wordCount": len(result_text),
                "model": actual_model,
            }
        except Exception as e:
            logger.error("[AI写作服务] 内容生成失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"内容生成服务调用失败: {str(e)}",
            )

    @staticmethod
    async def generate_content_stream(
        topic: str,
        requirements: Optional[str] = None,
        content_type: Optional[str] = None,
        style: Optional[str] = None,
        tone: Optional[str] = None,
        length: Optional[int] = None,
        existing_content: Optional[str] = None,
        action_type: Optional[str] = None,
        template_id: Optional[str] = None,
        model: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """AI内容生成流式版本 - 通过SSE逐块返回生成内容。

        对应 Java AiWritingServiceImpl.generateStream()。
        SSE 事件格式与 Java 一致：
        - event: message  → data: <chunk>
        - event: done     → data: {content, tokens, wordCount, model}
        - event: error    → data: <error message>

        Args:
            topic: 写作主题。
            requirements: 写作要求。
            content_type: 内容类型。
            style: 写作风格。
            tone: 语气。
            length: 期望字数。
            existing_content: 已有内容。
            action_type: 操作类型。
            template_id: 模板ID。
            model: 模型名称。

        Yields:
            str: SSE格式的数据块。
        """
        logger.info(f"[AI写作服务] 内容生成（流式）: topic='{topic[:60]}...', content_type={content_type}, model={model}")

        # 构建提示词（对应 Java buildWritingPrompt）
        user_prompt = AiWritingService._build_writing_content_prompt(
            topic=topic,
            content_type=content_type,
            style=style,
            tone=tone,
            length=length,
            requirements=requirements,
            existing_content=existing_content,
        )

        llm_model = model or "qwen"
        client, actual_model = await AiChatService._get_llm_client(llm_model)
        full_content = ""
        total_tokens = 0

        try:
            logger.info(f"[AI写作服务] 开始LLM流式调用: model={actual_model}")
            stream = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": GENERATE_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
                stream=True,
            )

            chunk_count = 0
            async for chunk in stream:
                if chunk.choices and len(chunk.choices) > 0:
                    delta = chunk.choices[0].delta
                    if delta and delta.content:
                        content = delta.content
                        full_content += content
                        chunk_count += 1
                        # Java 格式: event: message, data: <text>
                        yield f"event: message\ndata: {content}\n\n"

                if chunk.usage:
                    total_tokens = chunk.usage.total_tokens

            logger.info(f"[AI写作服务] 流式生成完成: chunks={chunk_count}, tokens={total_tokens}, content_len={len(full_content)}")

            # 发送完成事件（WritingResultVO 格式）
            result = {
                "content": full_content,
                "tokens": total_tokens if total_tokens > 0 else None,
                "wordCount": len(full_content),
                "model": actual_model,
            }
            yield f"event: done\ndata: {json.dumps(result, ensure_ascii=False)}\n\n"

        except Exception as e:
            logger.error("[AI写作服务] 流式生成失败: {}", str(e))
            yield f"event: error\ndata: AI写作生成失败: {str(e)}\n\n"
            yield f"event: done\ndata: {json.dumps({'error': str(e)})}\n\n"

    # ============================================================
    # 文本扩写服务
    # ============================================================

    @staticmethod
    async def expand_text(
        content: str,
        direction: Optional[str] = "general",
        length: Optional[int] = None,
    ) -> Dict[str, Any]:
        """文本扩写 - 在原文基础上增加更多内容。

        Args:
            content: 待扩写的文本。
            direction: 扩写方向：detail（增加细节）/ analysis（增加分析）/ example（增加示例）/ general（一般扩写）。
            length: 目标字数（数字类型，默认 600）。

        Returns:
            dict: 包含 result（扩写后文本）和 direction（扩写方向）的字典。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 文本扩写: direction={direction}, length={length}, content_len={len(content)}")

        direction_map = {
            "detail": "请增加更多具体的细节和描述，使内容更加丰富充实。",
            "analysis": "请增加深入的分析和讨论，展开论述核心观点。",
            "example": "请增加相关的案例和示例，帮助说明观点。",
            "general": "请进行一般性扩写，在保持原意的基础上增加更多内容。",
        }
        direction_instruction = direction_map.get(direction or "general", direction_map["general"])

        word_count = length if (length and length > 0) else 600
        length_instruction = f"请将内容扩展到约{word_count}字。"

        prompt = f"请对以下文本进行扩写：\n\n{content}\n\n{direction_instruction}\n{length_instruction}"

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": EXPAND_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 文本扩写完成: result_len={len(result)}")
            return {
                "result": result,
                "direction": direction,
            }
        except Exception as e:
            logger.error("[AI写作服务] 文本扩写失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文本扩写服务调用失败: {str(e)}",
            )

    # ============================================================
    # 文本优化/精炼服务
    # ============================================================

    @staticmethod
    async def optimize_text(
        content: str,
        style: Optional[str] = None,
    ) -> Dict[str, Any]:
        """文本优化/精炼 - 提升文本质量，修正语法错误，优化表达。

        Args:
            content: 待优化的文本。
            style: 目标风格。

        Returns:
            dict: 包含 result（优化后文本）的字典。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] 文本优化: style={style}, content_len={len(content)}")

        instruction_parts = ["请对以下文本进行优化精炼："]
        if style:
            style_map = {
                "formal": "使用正式严谨的风格。",
                "casual": "使用轻松随意的风格。",
                "academic": "使用学术规范的风格。",
                "business": "使用商务专业的风格。",
                "creative": "使用创意活泼的风格。",
            }
            instruction_parts.append(style_map.get(style, ""))

        instruction_parts.append("要求：修正语法错误、优化句子结构、提升表达质量、保持原意不变。")
        instruction_parts.append(f"\n原文：\n{content}")

        prompt = "\n".join(instruction_parts)

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": OPTIMIZE_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.5,
                max_tokens=4096,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] 文本优化完成: result_len={len(result)}")
            return {
                "result": result,
            }
        except Exception as e:
            logger.error("[AI写作服务] 文本优化失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文本优化服务调用失败: {str(e)}",
            )

    # ============================================================
    # AI续写服务
    # ============================================================

    @staticmethod
    async def continue_writing(
        context: str,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """AI续写 - 根据上下文继续写作，保持一致的风格和内容连贯性。

        Args:
            context: 上下文文本（前面已写的内容）。
            conversation_id: 关联的对话ID（可选），用于获取更多上下文。

        Returns:
            dict: 包含 result（续写的内容）和 conversation_id 的字典。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        logger.info(f"[AI写作服务] AI续写: conversation_id={conversation_id}, context_len={len(context)}")

        # 待完善：完善LLM调用逻辑 - 如果提供conversation_id，可以从对话历史中获取更多上下文
        prompt = f"请根据以下内容继续写作，保持一致的风格、语气和内容连贯性：\n\n{context}\n\n请继续："

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": CONTINUE_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=4096,
            )
            result = response.choices[0].message.content or ""
            logger.info(f"[AI写作服务] AI续写完成: result_len={len(result)}")
            return {
                "result": result,
                "conversation_id": conversation_id,
            }
        except Exception as e:
            logger.error("[AI写作服务] AI续写失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"AI续写服务调用失败: {str(e)}",
            )

    # ============================================================
    # 辅助工具方法
    # ============================================================

    @staticmethod
    def get_writing_templates() -> List[Dict[str, str]]:
        """获取所有可用的写作模板列表。

        Returns:
            List[Dict]: 写作模板列表，每个包含 id、name、description、icon。
        """
        logger.debug(f"[AI写作服务] 获取写作模板列表: {len(WRITING_TEMPLATES)} 个模板")
        return WRITING_TEMPLATES

    @staticmethod
    def get_available_models() -> List[Dict[str, str]]:
        """获取所有可用的LLM模型列表。

        Returns:
            List[Dict]: 模型列表，每个包含 id、name、description、provider。
        """
        logger.debug(f"[AI写作服务] 获取可用模型列表: {len(AVAILABLE_MODELS)} 个模型")
        return AVAILABLE_MODELS
