"""AI聊天服务 - 管理对话会话并调用LLM大模型API。

本模块是AI模块的核心服务，提供完整的LLM对话能力，包括：

主要功能：
    1. LLM客户端管理 - 创建和管理Qwen/DeepSeek异步客户端
    2. 对话历史管理 - 加载最近20条消息作为记忆上下文
    3. Token估算 - 中文=1 token / 其他=1/4 token（匹配Java estimateTokens）
    4. 消息持久化 - 将用户消息和AI回复保存到数据库
    5. 对话补全 - 支持非流式和SSE流式两种响应模式

支持的LLM后端：
    - Qwen（通义千问）：通过阿里云DashScope API调用
    - DeepSeek：通过DeepSeek API调用
    - Embedding：通过Qwen Embedding API生成文本向量

所有方法均为静态方法，可直接通过 AiChatService.xxx() 调用，无需实例化。
"""

import json
import time
from datetime import datetime, timezone
from typing import Optional, AsyncGenerator, List, Dict

from sqlalchemy import select, and_, update
from loguru import logger

from config import settings
from common.database import db_manager
from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.models import Conversation, Message
from apps.ai.services.ai_conversation_service import ConversationService
from apps.ai.schemas.chat import ChatResponse


class AiChatService:
    """AI聊天核心服务。

    提供LLM客户端的创建管理、对话历史加载、消息持久化存储，
    以及非流式和流式两种对话补全模式的完整实现。

    所有方法均为静态方法，可直接通过类名调用。
    """

    # ---- Token 估算（匹配 Java estimateTokens） ----

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """估算文本的 Token 数量（匹配Java estimateTokens）。

        算法：中文字符计为 1 token，其他字符计为 1/4 token。

        Args:
            text: 原始文本。

        Returns:
            int: 估算的Token数。
        """
        if not text:
            return 0
        chinese_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fa5')
        other_chars = len(text) - chinese_chars
        return chinese_chars + other_chars // 4

    # ---- LLM客户端 ----

    @staticmethod
    async def _get_llm_client(model: str):
        """获取指定模型的OpenAI兼容异步客户端。

        模型解析规则（与 Java ``ModelProvider`` 完全一致）：
        前端只传模型「key」（qwen / deepseek），真正的模型名一律取**配置值**，
        绝不把前端传来的字符串直接当模型名发给大模型服务，
        否则一旦传了服务端不存在的模型名就会报 404 Model not exist。

        Args:
            model: 模型 key（qwen / deepseek / embedding），大小写不敏感。

        Returns:
            Tuple[AsyncOpenAI, str]: (客户端, 实际调用的模型名)
        """
        from openai import AsyncOpenAI

        model_key = (model or "").lower()

        if "deepseek" in model_key:
            api_key = settings.deepseek_api_key.get_secret_value()
            base_url = settings.deepseek_base_url
            actual_model = settings.deepseek_model
            logger.debug(f"[AI聊天服务] 使用DeepSeek模型: key={model}, actual={actual_model}")
        elif "embedding" in model_key:
            api_key = settings.qwen_api_key.get_secret_value()
            base_url = settings.qwen_base_url
            actual_model = settings.rag_embedding_model
            logger.debug(f"[AI聊天服务] 使用Embedding模型: key={model}, actual={actual_model}")
        else:
            # 其余一律视为 qwen —— 实际模型名取配置（默认 qwen-max），与 Java 行为一致
            api_key = settings.qwen_api_key.get_secret_value()
            base_url = settings.qwen_base_url
            actual_model = settings.qwen_model
            logger.debug(f"[AI聊天服务] 使用Qwen模型: key={model}, actual={actual_model}")

        if not api_key:
            logger.error(f"[AI聊天服务] AI模型 {model} 的API Key未配置")
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"AI模型 {model} 未配置API Key，请联系管理员",
            )

        logger.info(f"[AI聊天服务] 创建LLM客户端: base_url={base_url}, actual_model={actual_model}")
        return AsyncOpenAI(api_key=api_key, base_url=base_url), actual_model

    # ---- 记忆功能：对话历史加载（匹配 Java buildChatHistory） ----

    @staticmethod
    async def _get_conversation_messages(conversation_id: int) -> List[Dict[str, str]]:
        """加载最近 20 条对话记录作为记忆上下文（匹配 Java buildChatHistory）。

        查询流程：
        1. 按 created_at DESC 查询最近 20 条未删除消息
        2. reverse() 恢复为时间正序
        3. 转换为 {"role": ..., "content": ...} 格式

        Args:
            conversation_id: 对话ID。

        Returns:
            List[Dict]: 消息列表，每条包含 role 和 content 两个字段。
        """
        logger.debug(f"[AI聊天服务] 加载对话历史消息: conversation_id={conversation_id}")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Message)
                .where(
                    and_(
                        Message.conversation_id == conversation_id,
                        Message.deleted == 0,
                    )
                )
                .order_by(Message.created_at.desc())
                .limit(20)  # 匹配 Java LIMIT 20
            )
            messages = list(result.scalars().all())
            # 反转以保持时间正序（匹配 Java Collections.reverse）
            messages.reverse()
            logger.debug(f"[AI聊天服务] 加载到 {len(messages)} 条历史消息（记忆窗口=20）")
            return [
                {"role": msg.role, "content": msg.content}
                for msg in messages
            ]

    # ---- 标题自动更新（匹配 Java updateConversationTitle） ----

    @staticmethod
    async def _update_conversation_title(conv_id: int, content: str):
        """如果对话标题为默认值（以"新对话"开头），从第一条消息更新标题。

        完全匹配 Java AiChatServiceImpl.updateConversationTitle()。

        Args:
            conv_id: 对话ID。
            content: 用户消息内容（用作新标题，截断至30字）。
        """
        if not content:
            return

        try:
            conversation = await ConversationService.get_by_id(conv_id)
            if not conversation:
                return

            current_title = conversation.title or ""
            if current_title.startswith("新对话"):
                new_title = content[:30] if len(content) > 30 else content
                await ConversationService.update_title(conv_id, new_title)
                logger.info(f"[AI聊天服务] 对话标题已更新: conv_id={conv_id}, title='{new_title}'")
        except Exception as e:
            logger.warning(f"[AI聊天服务] 更新对话标题失败: conv_id={conv_id}, error={e}")

    # ---- 消息持久化 ----

    @staticmethod
    async def _save_message(
        conversation_id: int,
        role: str,
        content: str,
        tokens: int = 0,
        model: Optional[str] = None,
    ) -> int:
        """保存消息到数据库并更新对话元数据。

        1. 在 kb_ai_message 表中插入新消息记录
        2. 更新 kb_ai_conversation 表的 message_count 和 updated_at 字段

        Args:
            conversation_id: 对话ID。
            role: 消息角色：user / assistant / system。
            content: 消息内容。
            tokens: Token消耗量。
            model: 使用的模型名称。

        Returns:
            int: 新创建的消息ID。
        """
        logger.debug(f"[AI聊天服务] 保存消息: conv_id={conversation_id}, role={role}, tokens={tokens}")
        async with db_manager.get_ai_session() as session:
            message = Message(
                conversation_id=conversation_id,
                role=role,
                content=content,
                tokens=tokens,
                model_name=model,
                deleted=0,
            )
            session.add(message)
            await session.flush()
            message_id = message.id

            # 更新对话元数据
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(
                    message_count=Conversation.message_count + 1,
                    updated_at=datetime.now(timezone.utc),
                )
            )

            logger.debug(f"[AI聊天服务] 消息已保存: message_id={message_id}")
            return message_id

    # ---- 对话创建/验证（匹配 Java chat 流程） ----

    @staticmethod
    async def _get_or_create_conversation(
        user_id: int,
        message: str,
        model: str,
        conversation_id: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ):
        """获取或创建对话（匹配 Java AiChatServiceImpl.chat() 的对话管理逻辑）。

        逻辑：
        - conversation_id 为 None → 通过 create_conversation_from_chat 创建新对话
        - conversation_id 存在但对话不存在/不属于该用户 → 创建新对话
        - conversation_id 存在且属于该用户 → 尝试更新标题（若为"新对话"开头）

        Args:
            user_id: 用户ID。
            message: 用户消息内容。
            model: 模型名称。
            conversation_id: 对话ID（可选）。
            system_prompt: 系统提示词。

        Returns:
            Tuple[int, Optional[str]]: (对话ID, 存储的系统提示词)。
        """
        if conversation_id is None:
            # 新建对话
            conv_id = await ConversationService.create_conversation_from_chat(
                user_id=user_id,
                content=message,
                model=model,
                system_prompt=system_prompt,
            )
            logger.info(f"[AI聊天服务] 新对话已创建: conv_id={conv_id}, system_prompt={system_prompt}")
            return conv_id, system_prompt

        # 验证已有对话
        existing = await ConversationService.get_by_id(conversation_id)
        if existing is None or existing.user_id != user_id:
            logger.warning(
                f"[AI聊天服务] 对话不存在或无权访问，创建新对话: "
                f"conv_id={conversation_id}, user_id={user_id}"
            )
            conv_id = await ConversationService.create_conversation_from_chat(
                user_id=user_id,
                content=message,
                model=model,
                system_prompt=system_prompt,
            )
            return conv_id, system_prompt

        # 更新标题（若为默认"新对话"）
        await AiChatService._update_conversation_title(conversation_id, message)
        # 返回存储的系统提示词（匹配 Java buildChatHistory 从 Conversation 读取 systemPrompt）
        return conversation_id, existing.system_prompt

    # ---- 核心对话方法 ----

    @staticmethod
    async def _chat_with_enhancement(
        user_id: int,
        message: str,
        model: str,
        conversation_id: Optional[int],
        enable_rag: bool,
        enable_kag: bool,
    ) -> ChatResponse:
        """知识增强（RAG / KAG）非流式对话 —— 对应 Java ``enableRag`` 分支。

        KAG 的融合检索本身已包含 RAG，两者同时开启时优先 KAG。
        返回值统一归一化为 ``ChatResponse``，保证 /api/ai/chat 响应结构不变。
        """
        if enable_kag:
            from apps.ai.kag.kag_chat_service import kag_chat

            logger.info(f"[AI聊天服务] 启用 KAG 知识图谱增强: conv_id={conversation_id}")
            result = await kag_chat(
                query=message,
                model=model,
                user_id=user_id,
                conversation_id=conversation_id,
            )
        else:
            from apps.ai.rag.rag_chat_service import rag_chat

            logger.info(f"[AI聊天服务] 启用 RAG 知识库增强: conv_id={conversation_id}")
            result = await rag_chat(
                query=message,
                user_id=user_id,
                conversation_id=conversation_id,
                model=model,
            )

        return ChatResponse(
            message=result.get("content") or result.get("answer") or "",
            conversation_id=int(result.get("conversationId") or conversation_id or 0),
            message_id=int(result.get("messageId") or 0),
            model=model,
            tokens=int(result.get("tokens") or 0),
        )

    @staticmethod
    async def _stream_with_enhancement(
        user_id: int,
        message: str,
        model: str,
        conversation_id: Optional[int],
        enable_rag: bool,
        enable_kag: bool,
    ) -> AsyncGenerator[str, None]:
        """知识增强（RAG / KAG）流式对话 —— 对应 Java ``chatStream`` 的 enableRag 分支。

        RAG / KAG 两条流都输出标准 SSE 事件（message / error / done），
        且 done 事件携带 conversationId/messageId，与普通对话流完全兼容。
        """
        if enable_kag:
            from apps.ai.kag.kag_chat_service import kag_chat_stream

            logger.info(f"[AI聊天服务] 流式 - 启用 KAG 知识图谱增强: conv_id={conversation_id}")
            async for chunk in kag_chat_stream(
                query=message,
                model=model,
                user_id=user_id,
                conversation_id=conversation_id,
            ):
                yield chunk
        else:
            from apps.ai.rag.rag_chat_service import rag_chat_stream

            logger.info(f"[AI聊天服务] 流式 - 启用 RAG 知识库增强: conv_id={conversation_id}")
            async for chunk in rag_chat_stream(
                query=message,
                user_id=user_id,
                conversation_id=conversation_id,
                model=model,
            ):
                yield chunk

    @staticmethod
    async def chat(
        user_id: int,
        message: str,
        model: str = "qwen",
        conversation_id: Optional[int] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        system_prompt: Optional[str] = None,
        enable_rag: bool = False,
        enable_kag: bool = False,
        **kwargs,
    ) -> ChatResponse:
        """非流式AI对话补全。

        处理流程（匹配 Java AiChatServiceImpl.chat()）：
        1. 获取或创建对话
        2. 构建对话上下文（最近20条历史消息 + 当前消息）
        3. 保存用户消息（含Token估算）
        4. 调用LLM API获取回复
        5. 保存AI回复（含Token估算）
        6. 更新对话Token统计
        7. 返回ChatResponse

        Args:
            user_id: 用户ID。
            message: 用户输入消息。
            model: 模型名称。
            conversation_id: 对话ID（可选）。
            temperature: 采样温度。
            max_tokens: 最大生成Token数。
            system_prompt: 系统提示词。
            enable_rag: 是否启用知识库增强（RAG）。
            enable_kag: 是否启用知识图谱增强（KAG）。

        Returns:
            ChatResponse: AI回复消息。

        Raises:
            BusinessException: LLM API调用失败时抛出。
        """
        # ── 知识增强分支（对应 Java AiChatServiceImpl 的 requestDTO.isEnableRag()）──
        # KAG 内部已包含 RAG 融合检索，两者同时开启时优先走 KAG
        if enable_kag or enable_rag:
            return await AiChatService._chat_with_enhancement(
                user_id=user_id,
                message=message,
                model=model,
                conversation_id=conversation_id,
                enable_rag=enable_rag,
                enable_kag=enable_kag,
            )

        logger.info(f"[AI聊天服务] 开始AI对话: model={model}, temp={temperature}")

        try:
            # 1. 获取或创建对话，同时获取存储的系统提示词（匹配 Java buildChatHistory）
            conversation_id, stored_sp = await AiChatService._get_or_create_conversation(
                user_id=user_id,
                message=message,
                model=model,
                conversation_id=conversation_id,
                system_prompt=system_prompt,
            )
            # 若继续已有对话，优先使用存储的 systemPrompt（匹配 Java）
            effective_sp = stored_sp or system_prompt

            # 2. 保存用户消息（含Token估算）
            user_tokens = AiChatService._estimate_tokens(message)
            await AiChatService._save_message(
                conversation_id, "user", message, tokens=user_tokens, model=model
            )
            logger.debug(f"[AI聊天服务] 用户消息已保存: conv_id={conversation_id}, tokens={user_tokens}")

            # 3. 构建消息列表 — 匹配 Java: [system] + history + [current_user_message]
            history = await AiChatService._get_conversation_messages(conversation_id)
            messages = []
            if effective_sp:
                messages.append({"role": "system", "content": effective_sp})
            else:
                messages.append({"role": "system", "content": "你是一个专业的AI助手，请用中文回答用户的问题，除非用户使用其他语言。回答要准确、详细、有条理。"})
            messages.extend(history)
            messages.append({"role": "user", "content": message})

            # 4. 调用LLM API
            client, actual_model = await AiChatService._get_llm_client(model)
            t_start = time.time()
            response = await client.chat.completions.create(
                model=actual_model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            elapsed = time.time() - t_start
            ai_content = response.choices[0].message.content or ""
            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            logger.info(
                f"[AI聊天服务] AI对话完成: conv={conversation_id}, model={actual_model}, "
                f"elapsed={elapsed:.2f}s, prompt_tokens={prompt_tokens}, "
                f"completion_tokens={completion_tokens}, total_tokens={total_tokens}"
            )

        except Exception as e:
            logger.error("[AI聊天服务] LLM API调用失败: error={}", str(e))
            raise BusinessException(
                code=ResultCode.SERVICE_UNAVAILABLE,
                message=f"AI服务调用失败: {str(e)}",
            )

        # 5. 保存AI回复（含Token估算）
        ai_tokens = AiChatService._estimate_tokens(ai_content)
        ai_message_id = await AiChatService._save_message(
            conversation_id, "assistant", ai_content, tokens=ai_tokens, model=actual_model
        )
        logger.info(f"[AI聊天服务] AI回复已保存: message_id={ai_message_id}, tokens={ai_tokens}")

        # 6. 更新对话Token统计（匹配 Java conversationService.updateTokens）
        await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)

        return ChatResponse(
            message=ai_content,
            conversation_id=conversation_id,
            message_id=ai_message_id,
            model=actual_model,
            tokens=total_tokens,
        )

    @staticmethod
    async def chat_stream(
        user_id: int,
        message: str,
        model: str = "qwen",
        conversation_id: Optional[int] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        system_prompt: Optional[str] = None,
        enable_rag: bool = False,
        enable_kag: bool = False,
        **kwargs,
    ) -> AsyncGenerator[str, None]:
        """SSE流式AI对话补全。

        处理流程（匹配 Java AiChatServiceImpl.chatStream()）：
        1. 获取或创建对话
        2. 构建对话上下文（最近20条历史消息）
        3. 保存用户消息（含Token估算）
        4. 流式调用LLM API
        5. 保存完整AI回复（含Token估算）
        6. 更新对话Token统计
        7. 发送完成信号（done事件）

        Args:
            user_id: 用户ID。
            message: 用户输入消息。
            model: 模型名称。
            conversation_id: 对话ID（可选）。
            temperature: 采样温度。
            max_tokens: 最大生成Token数。
            system_prompt: 系统提示词。
            enable_rag: 是否启用知识库增强（RAG）。
            enable_kag: 是否启用知识图谱增强（KAG）。

        Yields:
            str: SSE格式的数据块。
        """
        # ── 知识增强分支（对应 Java AiChatServiceImpl.chatStream 的 enableRag 分支）──
        # KAG 内部已包含 RAG 融合检索，两者同时开启时优先走 KAG
        if enable_kag or enable_rag:
            async for chunk in AiChatService._stream_with_enhancement(
                user_id=user_id,
                message=message,
                model=model,
                conversation_id=conversation_id,
                enable_rag=enable_rag,
                enable_kag=enable_kag,
            ):
                yield chunk
            return

        logger.info(f"[AI聊天服务] 开始AI流式对话: model={model}, temp={temperature}")

        # 1. 获取或创建对话，同时获取存储的系统提示词（匹配 Java buildChatHistory）
        conversation_id, stored_sp = await AiChatService._get_or_create_conversation(
            user_id=user_id,
            message=message,
            model=model,
            conversation_id=conversation_id,
            system_prompt=system_prompt,
        )
        # 若继续已有对话，优先使用存储的 systemPrompt（匹配 Java）
        effective_sp = stored_sp or system_prompt

        # 2. 构建消息列表 — 匹配 Java: [system] + history + [current_user_message]
        #    注意: 先加载历史（不含当前消息），再显式追加当前消息
        #    Java: chatMessages = buildChatHistory(convId); chatMessages.add(UserMessage.from(content));
        history = await AiChatService._get_conversation_messages(conversation_id)
        messages = []
        if effective_sp:
            messages.append({"role": "system", "content": effective_sp})
        else:
            messages.append({"role": "system", "content": "你是一个专业的AI助手，请用中文回答用户的问题，除非用户使用其他语言。回答要准确、详细、有条理。"})
        messages.extend(history)
        messages.append({"role": "user", "content": message})

        # 3. 保存用户消息（含Token估算）
        user_tokens = AiChatService._estimate_tokens(message)
        await AiChatService._save_message(
            conversation_id, "user", message, tokens=user_tokens, model=model
        )
        logger.debug(f"[AI聊天服务] 用户消息已保存（流式）: conv_id={conversation_id}")

        # 4. 流式调用LLM API — 发送包含当前用户消息的完整上下文
        client, actual_model = await AiChatService._get_llm_client(model)
        full_response = ""
        try:
            logger.info(f"[AI聊天服务] 开始LLM流式调用: model={actual_model}")
            t_start = time.time()
            stream = await client.chat.completions.create(
                model=actual_model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )

            chunk_count = 0
            async for chunk in stream:
                if chunk.choices and len(chunk.choices) > 0:
                    delta = chunk.choices[0].delta
                    if delta and delta.content:
                        full_response += delta.content
                        chunk_count += 1
                        # SSE multi-line: 将 delta 中的 \n 替换为 \ndata:  确保 Markdown 换行/代码块正确渲染
                        escaped = delta.content.replace('\n', '\ndata: ')
                        yield f"event: message\ndata: {escaped}\n\n"

            elapsed = time.time() - t_start
            logger.info(
                f"[AI聊天服务] LLM流式响应完成: chunks={chunk_count}, "
                f"elapsed={elapsed:.2f}s, response_len={len(full_response)}"
            )
        except Exception as e:
            logger.error("[AI聊天服务] LLM流式调用失败: error={}", str(e))
            yield f"event: error\ndata: AI服务调用失败: {str(e)}\n\n"
            return

        # 5. 保存AI完整回复（含Token估算）
        ai_tokens = AiChatService._estimate_tokens(full_response)
        ai_message_id = await AiChatService._save_message(
            conversation_id, "assistant", full_response, tokens=ai_tokens, model=actual_model
        )
        logger.info(f"[AI聊天服务] AI流式回复已保存: message_id={ai_message_id}")

        # 6. 更新对话Token统计
        await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)

        # 7. 发送完成信号（Java ChatResponseVO 格式）
        # 注意: Snowflake ID 超过 JS MAX_SAFE_INTEGER，必须转字符串防止前端精度丢失
        # LongSafeJSONResponse 对普通 JSON 响应自动转换，SSE 流式响应需手动处理
        done_data = json.dumps({
            "conversationId": str(conversation_id),
            "messageId": str(ai_message_id),
            "content": full_response,
            "tokens": user_tokens + ai_tokens,
        }, ensure_ascii=False)
        yield f"event: done\ndata: {done_data}\n\n"
        logger.info(f"[AI聊天服务] 流式对话结束: conv_id={conversation_id}")
