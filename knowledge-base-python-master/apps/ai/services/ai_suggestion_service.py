"""AI建议服务 - 上下文感知的智能建议/推荐问题生成服务。

本模块负责基于用户上下文调用LLM生成智能建议问题，
包含JSON解析和降级兜底逻辑。
所有方法均为静态方法，可被路由层（Routers）直接调用。

与Java后端 AiSuggestionServiceImpl 功能一一对应。
"""

import json
from typing import Optional, Dict, Any, List

from loguru import logger

from apps.ai.services.ai_chat_service import AiChatService


class AiSuggestionService:
    """AI建议服务 - 基于大模型生成上下文感知的智能建议问题。

    根据用户提供的上下文内容，调用LLM大模型生成相关的
    建议问题或提示，帮助用户深入探索知识和提问方向。
    当LLM调用失败或JSON解析异常时，自动降级返回预设默认建议。

    所有方法均为静态方法，无状态设计。
    """

    # 建议生成的系统提示词
    SUGGESTION_SYSTEM_PROMPT = """你是一个智能建议助手。请根据用户提供的上下文信息，生成用户可能感兴趣的问题或提示建议。
要求：
1. 建议的问题应该与上下文相关
2. 问题应该多样化，覆盖不同角度
3. 问题应该开放式的，鼓励深入探讨
4. 只返回JSON格式，包含suggestions数组
5. 每个建议包含title和description字段

返回格式：
{
  "suggestions": [
    {"title": "建议问题标题", "description": "简短描述"}
  ]
}

注意：只返回JSON，不要添加任何其他文字。"""

    # 默认兜底建议列表，当LLM调用失败或JSON解析异常时使用
    DEFAULT_SUGGESTIONS: List[Dict[str, str]] = [
        {"title": "如何使用知识库搜索？", "description": "了解知识库的搜索功能和检索技巧"},
        {"title": "如何创建高质量文档？", "description": "学习编写和整理知识库文档的最佳实践"},
        {"title": "知识图谱是什么？", "description": "了解知识图谱的概念和在知识库中的应用"},
        {"title": "AI助手能做什么？", "description": "了解AI智能助手的各项功能和能力"},
        {"title": "文档权限如何管理？", "description": "了解知识库的权限控制和管理方式"},
    ]

    @staticmethod
    async def generate_suggestions(
        context: Optional[str] = None,
        limit: int = 5,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """根据上下文生成AI智能建议问题。

        调用LLM大模型（默认使用Qwen）根据用户提供的上下文
        生成相关建议问题。如果LLM调用失败或返回的JSON无法解析，
        则自动降级返回预设的默认建议列表，保证服务可用性。

        Args:
            context: 上下文信息（可选），例如当前对话主题、文档内容等。
                传入后LLM会基于此上下文生成针对性建议。
            limit: 返回的建议数量上限，默认5条，范围1-10。
            user_id: 用户ID（可选），用于日志记录。

        Returns:
            Dict[str, Any]: 包含建议结果的字典：
                - suggestions: 建议列表，每项包含 title 和 description
                - context: 原始上下文信息（回显）
                - note: 降级说明（仅在降级时出现），提示使用了默认建议

        Raises:
            本方法不会抛出异常，LLM调用失败时自动降级返回默认建议。
        """
        logger.info(
            f"[AI建议服务] 获取AI建议: user_id={user_id}, limit={limit}, "
            f"has_context={context is not None}"
        )

        # 构建用户提示词
        if context:
            user_prompt = (
                f"上下文：{context}\n\n"
                f"请生成{limit}个与上文相关的建议问题或提示。"
            )
        else:
            user_prompt = (
                f"请生成{limit}个通用的知识库使用建议问题或提示。"
            )

        # 1. 尝试调用LLM生成建议
        llm_result = await AiSuggestionService._try_llm_generation(
            user_prompt=user_prompt,
            user_id=user_id,
            limit=limit,
        )

        # 2. 如果LLM成功返回，直接使用
        if llm_result is not None:
            logger.info(
                f"[AI建议服务] AI建议生成完成: user_id={user_id}, "
                f"count={len(llm_result)}"
            )
            return {
                "suggestions": llm_result,
                "context": context,
            }

        # 3. LLM调用失败，降级返回默认建议
        logger.warning(
            f"[AI建议服务] LLM调用失败，使用默认兜底建议: user_id={user_id}"
        )
        return {
            "suggestions": AiSuggestionService.DEFAULT_SUGGESTIONS[:limit],
            "context": context,
            "note": "使用了默认建议（AI服务暂不可用）",
        }

    @staticmethod
    async def _try_llm_generation(
        user_prompt: str,
        user_id: Optional[int] = None,
        limit: int = 5,
    ) -> Optional[List[Dict[str, str]]]:
        """尝试调用LLM生成建议（内部方法）。

        调用LLM API获取JSON格式的建议列表，并对返回结果进行
        清理和解析。

        Args:
            user_prompt: 发送给LLM的用户提示词。
            user_id: 用户ID（用于日志）。
            limit: 建议数量上限。

        Returns:
            Optional[List[Dict]]: 解析成功的建议列表，
                如调用失败或JSON解析失败则返回 None。
        """
        try:
            client, actual_model = await AiChatService._get_llm_client("qwen")
            response = await client.chat.completions.create(
                model=actual_model,
                messages=[
                    {
                        "role": "system",
                        "content": AiSuggestionService.SUGGESTION_SYSTEM_PROMPT,
                    },
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.8,  # 较高温度以增加建议多样性
                max_tokens=1024,
                response_format={"type": "json_object"},
            )

            result_text = response.choices[0].message.content or "{}"
            result_text = result_text.strip()

            # 清理可能的markdown代码块包裹
            if result_text.startswith("```json"):
                result_text = result_text[7:]
            if result_text.startswith("```"):
                result_text = result_text[3:]
            if result_text.endswith("```"):
                result_text = result_text[:-3]

            data = json.loads(result_text.strip())
            suggestions = data.get("suggestions", [])

            logger.debug(
                f"[AI建议服务] LLM返回成功: user_id={user_id}, "
                f"count={len(suggestions)}"
            )
            return suggestions

        except json.JSONDecodeError as e:
            logger.warning(
                "[AI建议服务] AI建议JSON解析失败，降级处理: error={}",
                str(e),
            )
            return None

        except Exception as e:
            logger.error(
                "[AI建议服务] AI建议LLM调用失败，降级处理: error={}",
                str(e),
            )
            return None
