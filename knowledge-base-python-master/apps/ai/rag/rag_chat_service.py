"""RAG对话服务 - 基于检索增强生成的问答系统（匹配 Java RagChatServiceImpl）。

本模块实现了RAG（Retrieval-Augmented Generation）的完整逻辑：
1. 对话管理 - 获取或创建对话（匹配 Java prepareConversation）
2. 安全检索 - 混合检索 + rerank（匹配 Java safeRetrieve）
3. 上下文构建 - 将检索结果格式化为 LLM 提示词（匹配 Java buildRagPrompt）
4. 对话记忆 - 加载最近20条消息作为历史（匹配 Java buildChatHistory）
5. 消息持久化 - 保存用户和AI消息（匹配 Java messageService）
6. 答案生成 - 调用LLM基于检索文档生成带引文的答案
7. 流式输出 - 通过SSE逐步返回生成内容

与Java后端 RagChatServiceImpl 逻辑完全一致。
"""

import json
import time
from typing import Optional, AsyncGenerator, List, Dict, Any

from loguru import logger

from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.rag.rag_retrieval_service import retrieve as rag_retrieve
from apps.ai.services.ai_chat_service import AiChatService
from apps.ai.services.ai_conversation_service import ConversationService

# ============================================================
# 系统提示词（匹配 Java buildRagPrompt 格式）
# ============================================================

RAG_SYSTEM_PROMPT = """你是一个企业知识库助手。请仅根据以下参考资料回答用户的问题。
如果参考资料中没有相关信息，请说明【根据现有知识库暂时无法回答此问题】，绝对不要编造内容。
回答时，请在引用资料处的末尾标注引用编号，如 [1]、[2]。
回答应当专业、准确、简洁。"""


def _build_rag_prompt(query: str, chunks: List[Dict[str, Any]]) -> str:
    """构建 RAG 提示词（匹配 Java buildRagPrompt 格式）。

    格式化为：
    === 参考资料 ===
    [1] 来源文档：{documentTitle} | 章节：{heading}
    {content}

    无检索结果时返回 None，走纯 LLM 模式。

    Args:
        query: 用户查询问题。
        chunks: 检索到的文档分块列表（已经 rerank）。

    Returns:
        str: 格式化后的完整提示词，或 None（无检索结果时）。
    """
    if not chunks:
        return None

    parts = ["=== 参考资料 ==="]
    for i, chunk in enumerate(chunks, 1):
        doc_title = chunk.get("document_title", "未知文档")
        heading = chunk.get("heading", "")
        content = chunk.get("content", "")

        heading_line = f"来源文档：{doc_title}"
        if heading:
            heading_line += f" | 章节：{heading}"
        parts.append(f"[{i}] {heading_line}")
        parts.append(content)
        parts.append("")  # 空行分隔

    parts.append(f"=== 用户问题 ===")
    parts.append(query)
    return "\n".join(parts)


async def rag_chat(
    query: str,
    user_id: int,
    conversation_id: Optional[int] = None,
    model: str = "qwen",
    top_k: int = 5,
    enable_rerank: bool = True,
) -> Dict[str, Any]:
    """RAG增强对话 - 匹配 Java RagChatServiceImpl.ragChat()。

    处理流程（与 Java 完全一致）：
    1. prepareConversation → 获取/创建对话
    2. 加载对话历史（最近20条）
    3. 保存用户消息
    4. safeRetrieve → 混合检索 + rerank，失败返回 []
    5. buildRagPrompt → 构建 Java 格式提示词
    6. 构建 messages: [system] + [history] + [rag_user_prompt]
    7. 调用 LLM 生成答案
    8. 构建 citations
    9. 保存 AI 回复
    10. 更新对话 Token 统计
    11. 返回 ChatResponseVO 格式

    Args:
        query: 用户问题。
        user_id: 用户ID。
        conversation_id: 对话ID（可选，不传则创建新对话）。
        model: LLM模型名称。
        top_k: 最终返回的检索结果数。
        enable_rerank: 是否启用LLM重排序。

    Returns:
        Dict: 包含 conversationId, messageId, content, tokens, title, citations, fromKnowledgeBase。
    """
    logger.info(
        f"RAG对话开始: user_id={user_id}, conv_id={conversation_id}, "
        f"query='{query[:80]}...', top_k={top_k}"
    )

    try:
        # 1. 获取或创建对话（匹配 Java prepareConversation）
        conversation_id, stored_sp = await AiChatService._get_or_create_conversation(
            user_id=user_id,
            message=query,
            model=model,
            conversation_id=conversation_id,
            system_prompt=RAG_SYSTEM_PROMPT,
        )
        effective_sp = stored_sp or RAG_SYSTEM_PROMPT

        # 2. 加载对话历史（最近20条消息，匹配 Java buildChatHistory）
        history = await AiChatService._get_conversation_messages(conversation_id)

        # 3. 保存用户消息（匹配 Java 流程）
        user_tokens = AiChatService._estimate_tokens(query)
        await AiChatService._save_message(
            conversation_id, "user", query, tokens=user_tokens, model=model,
        )
        logger.debug(f"RAG - 用户消息已保存: conv_id={conversation_id}, tokens={user_tokens}")

        # 4. 安全检索（匹配 Java safeRetrieve）
        chunks = await _safe_retrieve(query, top_k, enable_rerank)
        from_kb = len(chunks) > 0
        logger.info(f"RAG - 检索结果: count={len(chunks)}, from_kb={from_kb}")

        # 5. 构建 RAG 提示词（匹配 Java buildRagPrompt）
        rag_prompt = _build_rag_prompt(query, chunks)

        # 6. 构建 messages（匹配 Java buildChatHistory + buildMessages）
        messages = [{"role": "system", "content": effective_sp}]
        messages.extend(history)
        if rag_prompt:
            messages.append({"role": "user", "content": rag_prompt})
        else:
            # 无检索结果时，纯 LLM 模式，直接传查询（匹配 Java）
            messages.append({"role": "user", "content": query})

        # 7. 调用 LLM
        client, actual_model = await AiChatService._get_llm_client(model)
        t_start = time.time()
        response = await client.chat.completions.create(
            model=actual_model,
            messages=messages,
            temperature=0.5,
            max_tokens=2048,
        )
        elapsed = time.time() - t_start
        ai_content = response.choices[0].message.content or ""
        usage = response.usage
        total_tokens = usage.total_tokens if usage else (user_tokens + AiChatService._estimate_tokens(ai_content))

        logger.info(
            f"RAG对话 - LLM完成: model={actual_model}, elapsed={elapsed:.2f}s, "
            f"tokens={total_tokens}, answer_len={len(ai_content)}"
        )

    except Exception as e:
        logger.error("RAG对话 - LLM调用失败: error={}", str(e))
        raise BusinessException(
            code=ResultCode.SERVICE_UNAVAILABLE,
            message=f"RAG服务调用失败: {str(e)}",
        )

    # 8. 构建 citations（匹配 Java CitationVO 格式）
    citations = _build_citations(chunks)

    # 9. 保存 AI 回复（匹配 Java saveAIMessage）
    ai_tokens = AiChatService._estimate_tokens(ai_content)
    ai_message_id = await AiChatService._save_message(
        conversation_id, "assistant", ai_content, tokens=ai_tokens, model=actual_model,
    )
    logger.info(f"RAG - AI回复已保存: message_id={ai_message_id}, tokens={ai_tokens}")

    # 10. 更新对话 Token 统计（匹配 Java updateConversationTokens）
    await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)

    # 11. 获取对话标题
    conversation = await ConversationService.get_by_id(conversation_id)
    title = conversation.title if conversation else ""

    logger.info(
        f"RAG对话完成: conv_id={conversation_id}, message_id={ai_message_id}, "
        f"from_kb={from_kb}, citations={len(citations)}"
    )

    return {
        "conversationId": str(conversation_id),
        "messageId": str(ai_message_id),
        "content": ai_content,
        "tokens": total_tokens,
        "title": title,
        "citations": citations,
        "fromKnowledgeBase": from_kb,
    }


async def rag_chat_stream(
    query: str,
    user_id: int,
    conversation_id: Optional[int] = None,
    model: str = "qwen",
    top_k: int = 5,
    enable_rerank: bool = True,
) -> AsyncGenerator[str, None]:
    """RAG增强流式对话 - 匹配 Java RagChatServiceImpl.ragChatStream()。

    与 rag_chat 相同处理流程，但使用 SSE 流式传输生成内容。
    done 事件返回 ChatResponseVO 格式（camelCase）。

    Args:
        query: 用户问题。
        user_id: 用户ID。
        conversation_id: 对话ID（可选）。
        model: LLM模型名称。
        top_k: 检索结果数。
        enable_rerank: 是否启用LLM重排序。

    Yields:
        str: SSE格式的数据块（"event: message\ndata: token\n\n"）。
    """
    logger.info(
        f"RAG流式对话开始: user_id={user_id}, conv_id={conversation_id}, "
        f"query='{query[:80]}...', top_k={top_k}"
    )

    # 1. 获取或创建对话（匹配 Java prepareConversation）
    try:
        conversation_id, stored_sp = await AiChatService._get_or_create_conversation(
            user_id=user_id,
            message=query,
            model=model,
            conversation_id=conversation_id,
            system_prompt=RAG_SYSTEM_PROMPT,
        )
    except Exception as e:
        logger.error(f"RAG流式 - 对话准备失败: {e}")
        yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
        return

    effective_sp = stored_sp or RAG_SYSTEM_PROMPT

    # 2. 加载历史
    history = await AiChatService._get_conversation_messages(conversation_id)

    # 3. 保存用户消息
    user_tokens = AiChatService._estimate_tokens(query)
    await AiChatService._save_message(
        conversation_id, "user", query, tokens=user_tokens, model=model,
    )

    # 4. 安全检索
    chunks = await _safe_retrieve(query, top_k, enable_rerank)
    from_kb = len(chunks) > 0
    logger.info(f"RAG流式 - 检索结果: count={len(chunks)}, from_kb={from_kb}")

    # 5. 构建 RAG 提示词
    rag_prompt = _build_rag_prompt(query, chunks)

    # 6. 构建 messages
    messages = [{"role": "system", "content": effective_sp}]
    messages.extend(history)
    if rag_prompt:
        messages.append({"role": "user", "content": rag_prompt})
    else:
        messages.append({"role": "user", "content": query})

    # 7. 流式调用 LLM
    t_start = time.time()
    client, actual_model = await AiChatService._get_llm_client(model)
    full_response = ""
    try:
        stream = await client.chat.completions.create(
            model=actual_model,
            messages=messages,
            temperature=0.5,
            max_tokens=2048,
            stream=True,
        )

        chunk_count = 0
        prompt_tokens = 0
        completion_tokens = 0
        async for chunk in stream:
            if chunk.choices and len(chunk.choices) > 0:
                delta = chunk.choices[0].delta
                if delta and delta.content:
                    full_response += delta.content
                    chunk_count += 1
                    escaped = delta.content.replace('\n', '\ndata: ')
                    yield f"event: message\ndata: {escaped}\n\n"
            if chunk.usage:
                prompt_tokens = chunk.usage.prompt_tokens
                completion_tokens = chunk.usage.completion_tokens

        elapsed = time.time() - t_start
        total_tokens = (
            chunk.usage.total_tokens
            if hasattr(chunk, 'usage') and chunk.usage
            else prompt_tokens + completion_tokens
        )
        logger.info(
            f"RAG流式 - LLM完成: model={actual_model}, elapsed={elapsed:.2f}s, "
            f"chunks={chunk_count}, tokens={total_tokens}, response_len={len(full_response)}"
        )
    except Exception as e:
        logger.error(f"RAG流式 - LLM调用失败: error={e}")
        yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
        return

    # 8. 构建 citations
    citations = _build_citations(chunks)

    # 9. 保存 AI 回复
    ai_tokens = AiChatService._estimate_tokens(full_response)
    ai_message_id = await AiChatService._save_message(
        conversation_id, "assistant", full_response, tokens=ai_tokens, model=actual_model,
    )

    # 10. 更新对话 Token 统计
    await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)

    # 11. 获取对话标题
    conversation = await ConversationService.get_by_id(conversation_id)
    title = conversation.title if conversation else ""

    # 12. 发送最终完成信号 - Java ChatResponseVO 格式 (camelCase)
    # Snowflake ID 超过 JS MAX_SAFE_INTEGER，必须转字符串防止前端精度丢失
    done_data = json.dumps({
        "conversationId": str(conversation_id),
        "messageId": str(ai_message_id),
        "content": full_response,
        "tokens": int(total_tokens),
        "title": title,
        "citations": citations,
        "fromKnowledgeBase": from_kb,
    }, ensure_ascii=False)
    yield f"event: done\ndata: {done_data}\n\n"
    logger.info(
        f"RAG流式对话完成: conv_id={conversation_id}, message_id={ai_message_id}, "
        f"citations={len(citations)}"
    )


# ============================================================
# 辅助方法
# ============================================================


async def _safe_retrieve(
    query: str, top_k: int, enable_rerank: bool
) -> List[Dict[str, Any]]:
    """安全检索 - 匹配 Java safeRetrieve()。

    调用 rag_retrieval_service.retrieve() 获取混合检索 + rerank 结果。
    任何异常都返回空列表，不中断主流程。

    Args:
        query: 查询文本。
        top_k: 返回结果数。
        enable_rerank: 是否启用 LLM 重排序。

    Returns:
        List[Dict]: 检索结果列表，失败时返回空列表。
    """
    try:
        results = await rag_retrieve(query, top_k=top_k, enable_rerank=enable_rerank)
        return results or []
    except Exception as e:
        logger.warning(f"RAG检索失败，降级为纯 LLM 模式: {e}")
        return []


def _build_citations(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """构建引文来源列表（匹配 Java CitationVO 格式）。

    Args:
        chunks: 检索结果列表。

    Returns:
        List[Dict]: 引文列表，每项包含 index, documentId, documentTitle, excerpt, relevanceScore。
    """
    citations = []
    for idx, chunk in enumerate(chunks, 1):
        citations.append({
            "index": idx,
            "documentId": chunk.get("document_id"),
            "documentTitle": chunk.get("document_title", ""),
            "excerpt": chunk.get("content", "")[:200],
            "relevanceScore": chunk.get("score", 0),
        })
    return citations
