"""KAG对话服务 - 基于知识图谱的增强问答（匹配 Java KAGChatServiceImpl）。

本模块实现了KAG（Knowledge Augmented Generation）的完整逻辑：
1. 混合融合检索 - 并行 RAG + KAG，合并去重排序（匹配 Java HybridRetrievalService.retrieveHybrid）
2. 上下文构建 - 将知识图谱实体/推理路径/文档片段整合成 LLM 提示词（匹配 Java buildKAGPrompt）
3. 答案生成 - 调用LLM综合图谱和文档信息生成答案
4. 流式输出 - 通过SSE逐步返回生成内容

与Java后端 KAGChatServiceImpl 逻辑完全一致。
"""

import json
import time
from typing import Optional, AsyncGenerator, Dict, Any, List

from loguru import logger

from common.result import ResultCode
from common.exceptions import BusinessException
from apps.ai.kag.kag_retrieval_service import fused_retrieval
from apps.ai.services.ai_chat_service import AiChatService
from apps.ai.services.ai_conversation_service import ConversationService


# ============================================================
# 系统提示词（匹配 Java KAGChatServiceImpl 格式）
# ============================================================

KAG_SYSTEM_PROMPT = """你是一个企业知识库助手。请综合参考以下两类知识来回答用户问题。
回答时，请注意以下规则：
1. 优先基于知识图谱中最直接的推理路径进行解答
2. 参考文档片段提供具体细节和验证
3. 引用参考文档时标注编号 [1]、[2]
4. 如果知识库中没有相关信息，请明确说明"""


def _build_kag_prompt(query: str, kag_context: Dict[str, Any]) -> str:
    """构建 KAG 提示词（匹配 Java buildKAGPrompt 格式）。

    包含以下结构化的上下文信息：
    === 知识图谱检索到的关键实体 ===
    - {name} [{type}] {description}（关联{count}个实体）

    === 知识图谱推理路径 ===
    [路径1] {node1} →({relation})→ {node2}（{hops}跳）

    === 相关文档片段 ===
    [1] 来源文档：{title} | 章节：{heading}
    {content}

    === 用户问题 ===
    {query}

    Args:
        query: 用户查询问题。
        kag_context: KAG 图谱上下文（来自 fused_retrieval 的 kag_context）。

    Returns:
        str: 格式化的综合提示词。
    """
    parts = []

    # 添加知识图谱实体
    matched_entities = kag_context.get("matched_entities", [])
    if matched_entities:
        parts.append("=== 知识图谱检索到的关键实体 ===")
        for entity in matched_entities:
            name = entity.get("name", "")
            etype = entity.get("type", "entity")
            desc = entity.get("description", "")
            conn_count = entity.get("connection_count", 0)
            line = f"- {name} [{etype}]"
            if desc:
                line += f" {desc}"
            line += f"（关联{conn_count}个实体）"
            parts.append(line)
        parts.append("")

    # 添加推理路径
    reasoning_paths = kag_context.get("reasoning_paths", [])
    if reasoning_paths:
        parts.append("=== 知识图谱推理路径 ===")
        for i, path in enumerate(reasoning_paths, 1):
            nodes = path.get("nodes", [])
            relations = path.get("relations", [])
            hops = path.get("hops", 0)

            path_str = f"[路径{i}] "
            for j, node in enumerate(nodes):
                if j > 0 and j <= len(relations):
                    path_str += f" →({relations[j - 1]})→ "
                path_str += node
            path_str += f"（{hops}跳）"
            parts.append(path_str)
        parts.append("")

    # 添加关联文档片段
    associated_chunks = kag_context.get("associated_chunks", [])
    if associated_chunks:
        parts.append("=== 相关文档片段 ===")
        for i, chunk in enumerate(associated_chunks, 1):
            doc_title = chunk.get("docTitle", "未知文档")
            heading = chunk.get("heading", "")
            content = chunk.get("content", "")

            heading_line = f"来源文档：{doc_title}"
            if heading:
                heading_line += f" | 章节：{heading}"
            parts.append(f"[{i}] {heading_line}")
            parts.append(content)
            parts.append("")
    else:
        # 如果 KAG 没有关联文本块，检查 fused_results 中是否有 RAG 文档片段
        # 这由调用方在构建 prompt 之前注入（参见 kag_chat / kag_chat_stream）
        pass

    parts.append("=== 用户问题 ===")
    parts.append(query)
    return "\n".join(parts)


def _add_fused_chunks_to_prompt(prompt: str, fused_results: List[Dict[str, Any]]) -> str:
    """将融合检索结果中的文档片段追加到 KAG 提示词中。

    如果 kag_context 中的 associated_chunks 不足，补充 fused_results 中的文档片段。

    Args:
        prompt: 当前构建的提示词。
        fused_results: 融合检索结果列表。

    Returns:
        str: 追加了文档片段的提示词。
    """
    if not fused_results:
        return prompt

    # 提取文档片段部分
    doc_parts = []
    start_idx = 1
    for item in fused_results:
        title = item.get("document_title", "未知文档")
        heading = item.get("heading", "")
        content = item.get("content", "")

        heading_line = f"来源文档：{title}"
        if heading:
            heading_line += f" | 章节：{heading}"
        doc_parts.append(f"[{start_idx}] {heading_line}")
        doc_parts.append(content)
        doc_parts.append("")
        start_idx += 1

    if doc_parts:
        # 在"=== 用户问题 ==="之前插入文档片段
        user_question_marker = "\n=== 用户问题 ==="
        if user_question_marker in prompt:
            parts = prompt.split(user_question_marker)
            doc_section = "\n=== 相关文档片段 ===\n" + "\n".join(doc_parts)
            return parts[0] + doc_section + user_question_marker + parts[1]

    return prompt


async def kag_chat(
    query: str,
    model: str = "qwen",
    top_k: int = 5,
    max_hops: int = 2,
    enable_rerank: bool = True,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> Dict[str, Any]:
    """KAG增强对话 - 匹配 Java KAGChatServiceImpl.chat()。

    处理流程（与 Java 完全一致）：
    1. 混合融合检索（并行 RAG + KAG）
    2. 构建 KAG 提示词（实体 + 推理路径 + 文档片段）
    3. 调用 LLM 生成答案
    4. 返回答案 + 知识图谱上下文

    Args:
        query: 用户问题。
        model: LLM模型名称。
        top_k: 融合检索的最终结果数。
        max_hops: 知识图谱遍历的最大跳数。
        enable_rerank: 是否启用LLM重排序（RAG检索阶段）。
        user_id: 用户ID。传入时会话将被持久化（创建对话、保存消息），与 RAG 一致。
        conversation_id: 对话ID（可选，传入 user_id 时生效）。

    Returns:
        Dict: 包含 answer, citations, graphContext 的字典；
              传入 user_id 时额外包含 conversationId/messageId/content/tokens/title。
    """
    logger.info(
        f"KAG对话开始: query='{query[:80]}...', top_k={top_k}, max_hops={max_hops}"
    )

    # 0. 会话准备 + 保存用户消息（仅在传入 user_id 时；对齐 RAG 流程）
    user_tokens = 0
    if user_id:
        try:
            conversation_id, _ = await AiChatService._get_or_create_conversation(
                user_id=user_id,
                message=query,
                model=model,
                conversation_id=conversation_id,
                system_prompt=KAG_SYSTEM_PROMPT,
            )
            user_tokens = AiChatService._estimate_tokens(query)
            await AiChatService._save_message(
                conversation_id, "user", query, tokens=user_tokens, model=model
            )
        except Exception as e:
            logger.error(f"KAG - 对话准备失败（继续无持久化执行）: {e}")
            conversation_id = None

    # 1. 混合融合检索（并行 RAG + KAG，匹配 Java retrieveHybrid）
    try:
        fused = await fused_retrieval(
            query,
            top_k=top_k,
            max_hops=max_hops,
            enable_rerank=enable_rerank,
        )
    except Exception as e:
        logger.error(f"KAG融合检索失败: {e}")
        raise BusinessException(
            code=ResultCode.SERVICE_UNAVAILABLE,
            message=f"KAG检索失败: {str(e)}",
        )

    rag_results = fused.get("rag_results", [])
    kag_context = fused.get("kag_context", {})
    fused_results = fused.get("fused_results", [])
    logger.info(
        f"KAG融合检索完成: RAG={len(rag_results)}条, "
        f"KAG实体={len(kag_context.get('matched_entities', []))}个, "
        f"融合结果={len(fused_results)}条"
    )

    # 2. 构建 KAG 提示词（匹配 Java buildKAGPrompt）
    prompt = _build_kag_prompt(query, kag_context)

    # 如果 kag_context 中 associated_chunks 不足，补充 fused_results
    if not kag_context.get("associated_chunks") and fused_results:
        prompt = _add_fused_chunks_to_prompt(prompt, fused_results)

    # 3. 调用 LLM 生成答案
    client, actual_model = await AiChatService._get_llm_client(model)
    try:
        logger.info(
            f"KAG对话 - 调用LLM: model={actual_model}, "
            f"entities={len(kag_context.get('matched_entities', []))}, "
            f"paths={len(kag_context.get('reasoning_paths', []))}, temp=0.5"
        )
        t_start = time.time()
        response = await client.chat.completions.create(
            model=actual_model,
            messages=[
                {"role": "system", "content": KAG_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.5,
            max_tokens=2048,
        )
        elapsed = time.time() - t_start
        answer = response.choices[0].message.content or ""
        usage = response.usage
        total_tokens = usage.total_tokens if usage else 0

        logger.info(
            f"KAG对话完成: model={actual_model}, elapsed={elapsed:.2f}s, "
            f"tokens={total_tokens}, answer_len={len(answer)}"
        )
    except Exception as e:
        logger.error("KAG对话 - LLM调用失败: error={}", str(e))
        raise BusinessException(
            code=ResultCode.SERVICE_UNAVAILABLE,
            message=f"KAG服务调用失败: {str(e)}",
        )

    # 4. 构建 citations（来自融合结果）
    citations = _build_kag_citations(fused_results)

    # 5. 构建图谱上下文（匹配 Java GraphContext 格式）
    graph_context = _format_graph_context(kag_context)

    logger.info(
        f"KAG对话完成: 答案长度={len(answer)}, citations={len(citations)}, "
        f"graph_enhanced={kag_context.get('has_results', False)}"
    )

    result: Dict[str, Any] = {
        "answer": answer,
        "citations": citations,
        "graphContext": graph_context,
    }

    # 6. 保存 AI 回复 + 会话统计（仅在会话持久化启用时）
    if user_id and conversation_id:
        try:
            ai_tokens = AiChatService._estimate_tokens(answer)
            ai_message_id = await AiChatService._save_message(
                conversation_id, "assistant", answer, tokens=ai_tokens, model=actual_model
            )
            await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)
            conversation = await ConversationService.get_by_id(conversation_id)
            result.update({
                "conversationId": str(conversation_id),
                "messageId": str(ai_message_id),
                "content": answer,
                "tokens": total_tokens,
                "title": conversation.title if conversation else "",
                "fromKnowledgeBase": bool(fused_results),
            })
        except Exception as e:
            logger.error(f"KAG - 回复持久化失败: {e}")

    return result


async def kag_chat_stream(
    query: str,
    model: str = "qwen",
    top_k: int = 5,
    max_hops: int = 2,
    enable_rerank: bool = True,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> AsyncGenerator[str, None]:
    """KAG增强流式对话 - 匹配 Java KAGChatServiceImpl.chatStream()。

    通过 SSE 流式传输生成内容。
    done 事件包含 ChatResponseVO + graphContext。

    Args:
        query: 用户问题。
        model: LLM模型名称。
        top_k: 融合检索的最终结果数。
        max_hops: 知识图谱遍历的最大跳数。
        enable_rerank: 是否启用LLM重排序。
        user_id: 用户ID。传入时会话将被持久化（创建对话、保存消息）。
        conversation_id: 对话ID（可选，传入 user_id 时生效）。

    Yields:
        str: SSE格式的数据块（"event: message\ndata: token\n\n"）。
    """
    logger.info(
        f"KAG流式对话开始: query='{query[:80]}...', top_k={top_k}, max_hops={max_hops}"
    )

    # 0. 会话准备 + 保存用户消息（仅在传入 user_id 时；对齐 RAG 流程）
    user_tokens = 0
    if user_id:
        try:
            conversation_id, _ = await AiChatService._get_or_create_conversation(
                user_id=user_id,
                message=query,
                model=model,
                conversation_id=conversation_id,
                system_prompt=KAG_SYSTEM_PROMPT,
            )
            user_tokens = AiChatService._estimate_tokens(query)
            await AiChatService._save_message(
                conversation_id, "user", query, tokens=user_tokens, model=model
            )
        except Exception as e:
            logger.error(f"KAG流式 - 对话准备失败: {e}")
            yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
            return

    # 1. 混合融合检索
    try:
        fused = await fused_retrieval(
            query,
            top_k=top_k,
            max_hops=max_hops,
            enable_rerank=enable_rerank,
        )
    except Exception as e:
        logger.error(f"KAG流式 - 融合检索失败: {e}")
        yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
        return

    rag_results = fused.get("rag_results", [])
    kag_context = fused.get("kag_context", {})
    fused_results = fused.get("fused_results", [])
    logger.info(
        f"KAG流式 - 融合检索完成: RAG={len(rag_results)}条, "
        f"KAG实体={len(kag_context.get('matched_entities', []))}个, "
        f"融合结果={len(fused_results)}条"
    )

    # 2. 构建 KAG 提示词
    prompt = _build_kag_prompt(query, kag_context)
    if not kag_context.get("associated_chunks") and fused_results:
        prompt = _add_fused_chunks_to_prompt(prompt, fused_results)

    # 3. 流式调用 LLM
    t_start = time.time()
    client, actual_model = await AiChatService._get_llm_client(model)
    full_response = ""
    try:
        stream = await client.chat.completions.create(
            model=actual_model,
            messages=[
                {"role": "system", "content": KAG_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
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
        total_tokens = prompt_tokens + completion_tokens
        logger.info(
            f"KAG流式 - LLM完成: model={actual_model}, elapsed={elapsed:.2f}s, "
            f"chunks={chunk_count}, tokens={total_tokens}, response_len={len(full_response)}"
        )
    except Exception as e:
        logger.error(f"KAG流式 - LLM调用失败: error={e}")
        yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
        return

    # 4. 构建 citations
    citations = _build_kag_citations(fused_results)

    # 5. 构建图谱上下文（匹配 Java GraphContext 格式）
    graph_context = _format_graph_context(kag_context)

    # 6. 保存 AI 回复 + 会话统计（仅在会话持久化启用时）
    done_payload: Dict[str, Any] = {
        "content": full_response,
        "citations": citations,
        "fromKnowledgeBase": bool(fused_results),
        "graphContext": graph_context,
    }
    if user_id and conversation_id:
        try:
            ai_tokens = AiChatService._estimate_tokens(full_response)
            ai_message_id = await AiChatService._save_message(
                conversation_id, "assistant", full_response,
                tokens=ai_tokens, model=actual_model,
            )
            await ConversationService.update_tokens(conversation_id, user_tokens + ai_tokens)
            conversation = await ConversationService.get_by_id(conversation_id)
            done_payload.update({
                "conversationId": str(conversation_id),
                "messageId": str(ai_message_id),
                "tokens": total_tokens,
                "title": conversation.title if conversation else "",
            })
        except Exception as e:
            logger.error(f"KAG流式 - 回复持久化失败: {e}")

    # 7. 发送最终完成信号 - Java ChatResponseVO 格式 (camelCase) + graphContext
    done_data = json.dumps(done_payload, ensure_ascii=False)
    yield f"event: done\ndata: {done_data}\n\n"
    logger.info(
        f"KAG流式对话完成: citations={len(citations)}, "
        f"graph_enhanced={kag_context.get('has_results', False)}"
    )


# ============================================================
# 辅助方法
# ============================================================


def _build_kag_citations(fused_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """构建 KAG 引文来源列表（匹配 Java CitationVO 格式）。

    从融合结果中构建 citation，同时标注来源类型（rag/kag）。

    Args:
        fused_results: 融合检索结果列表。

    Returns:
        List[Dict]: 引文列表，每项包含 index, documentId, documentTitle, excerpt, relevanceScore, source。
    """
    citations = []
    for idx, item in enumerate(fused_results, 1):
        citations.append({
            "index": idx,
            "documentId": item.get("document_id"),
            "documentTitle": item.get("document_title", ""),
            "excerpt": (item.get("content", "") or "")[:200],
            "relevanceScore": item.get("score", 0),
            "source": item.get("source", "rag"),
        })
    return citations


def _format_graph_context(kag_context: Dict[str, Any]) -> Dict[str, Any]:
    """格式化知识图谱上下文（匹配 Java GraphContext 格式）。

    Args:
        kag_context: KAG 图谱上下文。

    Returns:
        Dict: GraphContext 格式（camelCase）。
    """
    return {
        "matchedEntities": kag_context.get("matched_entities", []),
        "reasoningPaths": kag_context.get("reasoning_paths", []),
        "associatedChunks": kag_context.get("associated_chunks", []),
        "hasResults": kag_context.get("has_results", False),
    }
