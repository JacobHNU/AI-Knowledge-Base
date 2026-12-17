"""AI文档处理服务 - 文档摘要、大纲生成、内容扩展。

本模块提供面向文档场景的AI辅助功能，包括：

主要功能：
    - 文档摘要生成：将长文档压缩为精炼摘要，保留核心要点
    - 文档大纲生成：根据文档标题和内容生成结构化大纲
    - 文档内容扩展：展开某个章节或段落的详细内容

与Java后端 AiDocumentController 功能一一对应。
所有方法均为静态方法，可直接通过 AiDocumentService.xxx() 调用，无需实例化。

日志前缀统一使用 [AI文档服务]，便于日志检索与问题定位。
"""

import json
import time
from typing import Optional, Dict, Any, AsyncGenerator

from loguru import logger

from config import settings
from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.services.ai_chat_service import AiChatService


# ============================================================
# 系统提示词定义
# ============================================================

DOCUMENT_SUMMARY_PROMPT = """你是一个专业的文档摘要助手。请对提供的文档内容进行精炼摘要。
要求：
1. 保留文档的核心信息和关键要点
2. 语言简洁明了，逻辑清晰
3. 不要添加原文中没有的信息
4. 如果指定了长度限制，请严格遵守"""

DOCUMENT_OUTLINE_PROMPT = """你是一个专业的文档结构化助手。请根据文档标题和内容，生成清晰、有层次的大纲结构。
要求：
1. 大纲应有明确的层级结构（一级标题、二级标题等）
2. 每个标题应准确概括对应部分的内容
3. 如果提供了章节数建议，请尽量按照建议生成
4. 格式使用Markdown标题语法（# ## ###）"""

DOCUMENT_EXPAND_PROMPT = """你是一个专业的文档写作助手。请根据提供的原始内容，展开指定章节的详细内容。
要求：
1. 保持与原文风格和语气一致
2. 内容要有深度，逻辑严密
3. 不要偏离原文主题
4. 输出展开后的完整章节内容"""


class AiDocumentService:
    """AI文档处理服务。

    提供文档摘要生成、文档大纲生成、文档内容扩展三项核心功能。
    所有方法通过OpenAI兼容API调用Qwen大模型实现。

    所有方法均为静态方法，可直接通过类名调用。
    """

    # ============================================================
    # 文档摘要生成
    # ============================================================

    @staticmethod
    async def generate_document_summary(
        content: str,
        max_length: Optional[int] = 200,
    ) -> Dict[str, Any]:
        """生成文档摘要。

        使用LLM对文档内容进行智能摘要，保留核心要点。

        Args:
            content: 文档内容。
            max_length: 最大摘要字数（可选，默认200）。

        Returns:
            dict: 包含 summary（摘要内容）和 original_length（原文长度）的字典。

        Raises:
            BusinessException: LLM调用失败时抛出。
        """
        logger.info(f"[AI文档服务] 文档摘要生成: content_len={len(content)}, max_length={max_length}")

        if not content or not content.strip():
            logger.warning("[AI文档服务] 文档摘要生成 - 内容为空")
            return {"summary": "", "original_length": 0}

        # 截断过长的内容（超过20000字符只取前20000）
        truncated_content = content[:20000]
        if len(content) > 20000:
            logger.info(f"[AI文档服务] 文档内容过长，截断至20000字符: original={len(content)}")

        system_prompt = DOCUMENT_SUMMARY_PROMPT
        user_prompt = f"请对以下文档内容进行摘要，不超过{max_length}字：\n\n{truncated_content}"

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            logger.info(f"[AI文档服务] 调用LLM摘要: model={actual_model}, content_len={len(truncated_content)}, temp=0.3")
            t_start = time.time()
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=2048,
            )
            elapsed = time.time() - t_start
            summary = response.choices[0].message.content or ""
            usage = response.usage
            total_tokens = usage.total_tokens if usage else 0

            logger.info(
                f"[AI文档服务] 文档摘要生成完成: elapsed={elapsed:.2f}s, "
                f"tokens={total_tokens}, summary_len={len(summary)}"
            )
            return {
                "summary": summary,
                "original_length": len(content),
            }
        except Exception as e:
            logger.error("[AI文档服务] 文档摘要生成失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文档摘要生成失败: {str(e)}",
            )

    # ============================================================
    # 文档大纲生成
    # ============================================================

    @staticmethod
    async def generate_document_outline(
        title: str,
        content: Optional[str] = None,
        sections: Optional[int] = 5,
    ) -> Dict[str, Any]:
        """生成文档大纲。

        根据文档标题和内容，使用LLM生成结构化的文档大纲。

        Args:
            title: 文档标题。
            content: 文档内容（可选，有助于生成更准确的大纲）。
            sections: 期望的章节数（可选，默认5）。

        Returns:
            dict: 包含 outline（Markdown格式大纲）和 title（文档标题）的字典。

        Raises:
            BusinessException: LLM调用失败时抛出。
        """
        logger.info(f"[AI文档服务] 文档大纲生成: title='{title}', sections={sections}, content_len={len(content) if content else 0}")

        user_prompt = f"请为以下文档生成大纲结构：\n\n标题：{title}"
        if content:
            # 截断过长的内容
            truncated = content[:15000]
            user_prompt += f"\n\n文档内容（参考）：\n{truncated}"
        user_prompt += f"\n\n请生成约{sections}个主要章节的大纲，使用Markdown格式。"

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            logger.info(f"[AI文档服务] 调用LLM大纲: model={actual_model}, title='{title[:50]}', temp=0.4")
            t_start = time.time()
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": DOCUMENT_OUTLINE_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.4,
                max_tokens=2048,
            )
            elapsed = time.time() - t_start
            outline = response.choices[0].message.content or ""
            usage = response.usage
            total_tokens = usage.total_tokens if usage else 0

            logger.info(f"[AI文档服务] 文档大纲生成完成: elapsed={elapsed:.2f}s, tokens={total_tokens}, outline_len={len(outline)}")
            return {
                "outline": outline,
                "title": title,
            }
        except Exception as e:
            logger.error("[AI文档服务] 文档大纲生成失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文档大纲生成失败: {str(e)}",
            )

    # ============================================================
    # 文档内容扩展
    # ============================================================

    @staticmethod
    async def expand_document_section(
        content: str,
        section: str,
        context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """展开文档的某个章节/段落。

        根据原始内容和指定的章节标题，使用LLM扩展该部分的详细内容。

        Args:
            content: 原始文档内容。
            section: 需要展开的章节/段落标题。
            context: 额外的上下文信息（可选）。

        Returns:
            dict: 包含 expanded_content（扩展后的内容）和 section（展开的章节名）的字典。

        Raises:
            BusinessException: LLM调用失败时抛出。
        """
        logger.info(f"[AI文档服务] 文档内容扩展: section='{section}', content_len={len(content)}, context_len={len(context) if context else 0}")

        user_prompt = f"原始文档内容：\n{content[:15000]}\n\n"
        user_prompt += f"请展开其中「{section}」这个章节的内容，使其更加详细和深入。"

        if context:
            user_prompt += f"\n\n补充上下文信息：\n{context}"

        user_prompt += "\n\n请输出展开后的完整章节内容："

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            logger.info(f"[AI文档服务] 调用LLM扩写: model={actual_model}, section='{section[:50]}', temp=0.6")
            t_start = time.time()
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": DOCUMENT_EXPAND_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.6,
                max_tokens=4096,
            )
            elapsed = time.time() - t_start
            expanded = response.choices[0].message.content or ""
            usage = response.usage
            total_tokens = usage.total_tokens if usage else 0

            logger.info(f"[AI文档服务] 文档内容扩展完成: elapsed={elapsed:.2f}s, tokens={total_tokens}, expanded_len={len(expanded)}")
            return {
                "expanded_content": expanded,
                "section": section,
            }
        except Exception as e:
            logger.error("[AI文档服务] 文档内容扩展失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文档内容扩展失败: {str(e)}",
            )

    # ============================================================
    # 文档内容优化
    # ============================================================

    @staticmethod
    async def optimize_document_content(
        content: str,
        optimization_type: Optional[str] = "clarity",
    ) -> Dict[str, Any]:
        """优化文档内容 - 对应 Java AiDocumentController.optimizeContent()。

        根据优化类型改进文档表达：语法修正、风格优化、清晰度提升、简洁性优化。

        Args:
            content: 待优化的文档内容。
            optimization_type: 优化类型（grammar/style/clarity/conciseness）。

        Returns:
            dict: 包含 result（优化后内容）和 opt_type（优化类型）的字典。

        Raises:
            BusinessException: LLM调用失败时抛出。
        """
        logger.info(f"[AI文档服务] 文档内容优化: type={optimization_type}, content_len={len(content)}")

        opt_prompts = {
            "grammar": "请修正以下文本中的语法错误、拼写错误和标点问题，保持原意不变：",
            "style": "请优化以下文本的表达风格，使其更加流畅、专业，保持原意不变：",
            "clarity": "请提升以下文本的清晰度和可读性，使表达更加明确易懂，保持原意不变：",
            "conciseness": "请精简以下文本，去除冗余表达，使内容更加简洁有力，保持核心信息不变：",
        }
        instruction = opt_prompts.get(optimization_type, opt_prompts["clarity"])
        user_prompt = f"{instruction}\n\n{content[:15000]}"

        client, actual_model = await AiChatService._get_llm_client("qwen")
        try:
            logger.info(f"[AI文档服务] 调用LLM优化: model={actual_model}, opt_type={optimization_type}, temp=0.4")
            t_start = time.time()
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {"role": "system", "content": "你是一位专业的文档编辑和写作顾问，擅长优化文档内容质量。"},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.4,
                max_tokens=4096,
            )
            elapsed = time.time() - t_start
            result = response.choices[0].message.content or ""
            usage = response.usage
            total_tokens = usage.total_tokens if usage else 0
            logger.info(f"[AI文档服务] 文档内容优化完成: elapsed={elapsed:.2f}s, tokens={total_tokens}, result_len={len(result)}")
            return {
                "result": result,
                "optimization_type": optimization_type,
            }
        except Exception as e:
            logger.error("[AI文档服务] 文档内容优化失败: {}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"文档内容优化失败: {str(e)}",
            )

    # ============================================================
    # SSE 流式包装辅助方法
    # ============================================================

    @staticmethod
    async def _stream_wrap(sync_func, process_type: str = "summary", **kwargs) -> AsyncGenerator[str, None]:
        """将非流式方法包装为 SSE 流式响应。

        调用同步风格的方法并将结果分段发送为 SSE 事件流。
        done 事件使用 DocumentProcessVO 格式（与 Java 完全一致）。

        Args:
            sync_func: 异步方法，返回 Dict[str, Any]。
            process_type: 处理类型（summary/outline/expansion/optimization）。
            **kwargs: 传递给 sync_func 的关键字参数。

        Yields:
            str: SSE 格式的数据块。
        """
        try:
            result = await sync_func(**kwargs)
            # 提取主要文本内容
            text = result.get("summary") or result.get("outline") or result.get("expanded_content") or result.get("result") or ""
            # 逐段发送（模拟流式效果）- Java格式: event: message, data: 纯文本
            chunk_size = 50
            for i in range(0, len(text), chunk_size):
                chunk = text[i:i + chunk_size]
                yield f"event: message\ndata: {chunk}\n\n"
            # 最终完成信号 - 匹配 Java DocumentProcessVO 格式
            done_data = json.dumps({
                "processType": process_type,
                "processedContent": text,
                "success": True,
                "message": "生成成功",
                "tokens": result.get("tokens"),
                "originalContent": kwargs.get("content"),
            }, ensure_ascii=False)
            yield f"event: done\ndata: {done_data}\n\n"
        except Exception as e:
            logger.error("[AI文档服务] 流式包装失败: {}", str(e))
            yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
