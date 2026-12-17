"""RAG混合检索服务 - 向量搜索+关键词搜索+RRF融合排序。

本模块实现了混合检索（Hybrid Search），结合两种互补的检索策略：

1. 向量搜索（Vector/kNN）：基于语义相似度，能理解同义词和语义相近的内容
2. 关键词搜索（Keyword/BM25）：基于精确词匹配，适合专业术语和精确查找

通过Reciprocal Rank Fusion (RRF) 算法融合两种搜索的排名结果，
综合语义理解和精确匹配的优势，提供更准确的检索结果。

完整的检索流水线 (对应 Java RagRetrievalServiceImpl):
1. 生成查询向量嵌入（失败时降级为纯BM25搜索）
2. 并行执行向量搜索和关键词搜索（各取 topK*3 候选）
3. RRF融合排序（保留各维度原始得分）
4. 可选LLM重排序
5. 返回 topK 结果
"""

import re
from typing import List, Dict, Any

from loguru import logger

from apps.ai.rag.embedding_service import embed_query
from apps.ai.rag.vector_index_service import search_similar, keyword_search

# LLM 重排序评分提取正则（1-10 整数）
_RERANK_SCORE_PATTERN = re.compile(r"\b([1-9]|10)\b")


def _rrf_fusion(
    vec_results: List[Dict[str, Any]],
    kw_results: List[Dict[str, Any]],
    k: int = 60,
    vec_weight: float = 0.5,
    kw_weight: float = 0.5,
) -> List[Dict[str, Any]]:
    """Reciprocal Rank Fusion (RRF) 融合算法。

    将向量搜索和关键词搜索的排名结果进行融合排序。
    同时保留各维度的原始得分（bm25_score / vector_score），
    供上游调用方按需使用。

    公式: RRF_score(d) = SUM( weight_i / (k + rank_i(d)) )
    其中 d 是文档，rank_i(d) 是文档在第i个排行榜中的排名（1-based），
    k 是常数（默认60），用于平滑排名差异。

    Args:
        vec_results: 向量搜索的结果列表。
        kw_results: 关键词搜索的结果列表。
        k: RRF排序常数，默认60。
        vec_weight: 向量搜索在融合中的权重，默认0.5。
        kw_weight: 关键词搜索在融合中的权重，默认0.5。

    Returns:
        List[Dict]: 按RRF综合得分降序排列的融合结果列表，
                    每项额外包含 bm25_score / vector_score / vec_rank / kw_rank。
    """
    # 构建以chunk_id为key的得分映射表
    scores: Dict[str, Dict[str, Any]] = {}

    # 向量搜索得分计算 — 记录原始向量得分
    for rank, item in enumerate(vec_results):
        chunk_id = item.get("chunk_id")
        if chunk_id not in scores:
            scores[chunk_id] = {**item, "rrf_score": 0.0}
        scores[chunk_id]["rrf_score"] += vec_weight / (k + rank + 1)
        scores[chunk_id]["vec_rank"] = rank + 1
        # 保存原始向量相似度得分
        scores[chunk_id]["vector_score"] = float(item.get("score", 0))

    # 关键词搜索得分计算 — 记录原始BM25得分
    for rank, item in enumerate(kw_results):
        chunk_id = item.get("chunk_id")
        if chunk_id not in scores:
            scores[chunk_id] = {**item, "rrf_score": 0.0}
        scores[chunk_id]["rrf_score"] += kw_weight / (k + rank + 1)
        scores[chunk_id]["kw_rank"] = rank + 1
        # 保存原始BM25得分
        scores[chunk_id]["bm25_score"] = float(item.get("score", 0))

    # 按RRF综合得分降序排列
    merged = sorted(scores.values(), key=lambda x: x["rrf_score"], reverse=True)

    logger.debug(f"RRF融合完成: {len(vec_results)}条向量结果 + {len(kw_results)}条关键词结果 -> {len(merged)}条融合结果")
    return merged


async def hybrid_search(
    query: str,
    top_k: int = 10,
    vec_weight: float = 0.6,
    kw_weight: float = 0.4,
    filter_doc_ids: List[int] = None,
) -> List[Dict[str, Any]]:
    """混合检索 - 结合向量搜索和关键词搜索的融合检索。

    处理流程:
    1. 生成查询的向量嵌入
    2. 并行执行向量搜索(kNN)和关键词搜索(BM25)
    3. RRF融合排名
    4. 返回融合后的top_k结果

    Args:
        query: 搜索查询文本。
        top_k: 最终返回的结果数，默认10。
        vec_weight: RRF融合中向量搜索的权重，默认0.6（语义优先）。
        kw_weight: RRF融合中关键词搜索的权重，默认0.4。
        filter_doc_ids: 可选的文档ID过滤列表，只搜索指定文档内的分块。

    Returns:
        List[Dict]: 按相关性降序排列的搜索结果列表。
    """
    logger.info(f"混合检索开始: query='{query[:80]}...', top_k={top_k}, vec_weight={vec_weight}, kw_weight={kw_weight}")

    # 1. 生成查询向量嵌入
    try:
        query_embedding = await embed_query(query)
    except Exception as e:
        logger.error(f"查询嵌入失败，降级为纯关键词搜索: {e}")
        kw_results = await keyword_search(query, top_k, filter_doc_ids)
        logger.info(f"降级关键词搜索: 获取{len(kw_results)}条结果")
        return kw_results

    # 2 & 3. 并行执行两种搜索（获取更多结果以优化RRF融合）
    search_top_k = max(top_k * 3, 30)  # 多获取一些结果用于融合

    vec_results_task = search_similar(query_embedding, search_top_k, filter_doc_ids=filter_doc_ids)
    kw_results_task = keyword_search(query, search_top_k, filter_doc_ids)

    vec_results, kw_results = await _gather_results(vec_results_task, kw_results_task)

    # 4. RRF融合
    fused = _rrf_fusion(vec_results, kw_results, vec_weight=vec_weight, kw_weight=kw_weight)

    # 5. 返回top_k结果
    result = fused[:top_k]
    logger.info(f"混合检索完成: query='{query[:50]}...', 返回{len(result)}条融合结果 (向量:{len(vec_results)}, 关键词:{len(kw_results)})")
    return result


async def _gather_results(vec_coro, kw_coro):
    """收集并行搜索的结果，单个搜索失败不影响另一个。

    Args:
        vec_coro: 向量搜索协程。
        kw_coro: 关键词搜索协程。

    Returns:
        tuple: (向量搜索结果列表, 关键词搜索结果列表)。
    """
    vec_results = []
    kw_results = []
    try:
        vec_results = await vec_coro
    except Exception as e:
        logger.warning(f"向量搜索失败，将在融合中忽略: {e}")

    try:
        kw_results = await kw_coro
    except Exception as e:
        logger.warning(f"关键词搜索失败，将在融合中忽略: {e}")

    return vec_results, kw_results


# ============================================================================
# RAG 检索流水线（对应 Java RagRetrievalServiceImpl.retrieve）
# ============================================================================


async def retrieve(
    query: str,
    top_k: int = 10,
    enable_rerank: bool = True,
) -> List[Dict[str, Any]]:
    """RAG 检索 — 完整的检索流水线。

    对应 Java RagRetrievalServiceImpl.retrieve():
    1. 混合搜索（BM25 + kNN向量 + RRF融合），取 2× topK 候选
    2. 格式化为标准检索结果字段
    3. 可选 LLM 重排序
    4. 返回 topK 结果

    Args:
        query: 搜索查询文本。
        top_k: 最终返回结果数。
        enable_rerank: 是否启用 LLM 重排序。

    Returns:
        List[Dict]: 检索结果列表，每项包含:
            chunk_id, document_id, document_title, content, heading,
            score, bm25_score, vector_score, publish_time
    """
    logger.info(
        f"RAG 检索开始: query='{query[:80]}', top_k={top_k}, "
        f"enable_rerank={enable_rerank}"
    )

    # 1. 混合搜索 — 取 2× topK 候选（与 Java 一致: candidateK = max(topK*2, hybridTopK)）
    candidate_k = max(top_k * 2, 10)
    candidates = await hybrid_search(
        query=query, top_k=candidate_k, vec_weight=0.6, kw_weight=0.4,
    )

    if not candidates:
        logger.info(f"RAG 检索无结果: query='{query[:50]}'")
        return []

    # 2. 格式化为标准检索结果
    results = _format_retrieval_results(candidates)

    # 3. LLM 重排序（可选）
    if enable_rerank and len(results) > top_k:
        try:
            results = await _rerank_with_llm(results, query, top_k)
        except Exception as e:
            logger.warning(f"LLM 重排序失败，降级为 RRF 排序: {e}")
            results = results[:top_k]
    elif len(results) > top_k:
        results = results[:top_k]

    logger.info(f"RAG 检索完成: query='{query[:50]}', 返回 {len(results)} 条")
    return results


def _format_retrieval_results(
    candidates: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """将 RRF 融合后的候选结果格式化为标准检索结果。

    对应 Java RagSearchResultVO 字段映射。
    优先使用 top-level 字段（与 Java 索引格式对齐），
    回退到 metadata 字典（兼容旧索引格式）。

    Args:
        candidates: RRF 融合后的候选结果列表。

    Returns:
        List[Dict]: 标准格式检索结果，包含完整的 chunk 和文档信息。
    """
    results = []
    for item in candidates:
        metadata = item.get("metadata", {}) or {}
        results.append({
            "chunk_id": item.get("chunk_id"),
            "document_id": item.get("doc_id") or item.get("document_id") or metadata.get("doc_id"),
            "document_title": (
                item.get("document_title")
                or metadata.get("document_title", "")
            ),
            "content": item.get("content", ""),
            "heading": item.get("heading") or metadata.get("heading", ""),
            "score": float(item.get("rrf_score", item.get("score", 0))),
            "bm25_score": float(item.get("bm25_score", item.get("score", 0))),
            "vector_score": float(item.get("vector_score", 0)),
            "publish_time": (
                item.get("publish_time")
                or metadata.get("publish_time")
                or metadata.get("publishTime")
            ),
        })
    return results


async def _rerank_with_llm(
    candidates: List[Dict[str, Any]],
    query: str,
    top_k: int,
) -> List[Dict[str, Any]]:
    """LLM 重排序 — 对每个候选块调用大模型打分（1-10），按得分降序排列。

    对应 Java RagRetrievalServiceImpl.rerank()。

    Args:
        candidates: 候选结果列表。
        query: 用户查询文本。
        top_k: 返回结果数。

    Returns:
        List[Dict]: 按 LLM 评分降序排列的 topK 结果。
    """
    from apps.ai.services.ai_chat_service import AiChatService

    try:
        client, model = await AiChatService._get_llm_client("qwen")
    except Exception as e:
        logger.warning(f"获取 LLM 客户端失败，跳过重排序: {e}")
        return candidates[:top_k]

    scored = []

    for candidate in candidates:
        chunk_content = candidate.get("content", "")
        prompt = _build_rerank_prompt(query, chunk_content)

        try:
            response = await client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=10,
            )
            score_text = response.choices[0].message.content or ""
            score = _parse_rerank_score(score_text)
            scored.append((candidate, score))
        except Exception as e:
            logger.warning(
                f"重排序评分失败: chunk_id={candidate.get('chunk_id')}, "
                f"error={e}"
            )
            # 失败时保留原 RRF 得分（归一化到 1-10）
            fallback_score = max(1, min(10, int(candidate.get("score", 5) * 10)))
            scored.append((candidate, fallback_score))

    # 按 LLM 评分降序排列
    scored.sort(key=lambda x: x[1], reverse=True)

    # 将 LLM 评分写入 score 字段
    result = []
    for item, score in scored[:top_k]:
        item["score"] = float(score)
        result.append(item)

    logger.info(
        f"LLM 重排序完成: {len(candidates)} 候选 -> {len(result)} 条 (top_k={top_k})"
    )
    return result


def _build_rerank_prompt(query: str, chunk_content: str) -> str:
    """构建 LLM 重排序 prompt（与 Java 完全一致）。

    Args:
        query: 用户查询文本。
        chunk_content: 文档分块内容。

    Returns:
        str: 完整 prompt 文本。
    """
    truncated = _truncate_for_rerank(chunk_content)
    return (
        "你是一个搜索相关性评估专家。\n"
        '请根据以下「用户查询」和「文档片段」，评估该文档片段对回答用户查询的相关程度。\n\n'
        f"用户查询：{query}\n\n"
        f"文档片段：\n{truncated}\n\n"
        "请仅返回一个整数评分（1-10分），不要返回其他内容。\n"
        "10 - 直接完美回答 | 7-9 - 高度相关 | 4-6 - 部分相关 | 1-3 - 基本无关"
    )


def _truncate_for_rerank(content: str, max_len: int = 1000) -> str:
    """截断文本用于 LLM 重排序（与 Java 一致，最多 1000 字符）。

    Args:
        content: 原始文本内容。
        max_len: 最大长度，默认 1000。

    Returns:
        str: 截断后的文本。
    """
    if not content:
        return ""
    return content[:max_len] if len(content) > max_len else content


def _parse_rerank_score(score_text: str) -> int:
    """从 LLM 返回文本中提取 1-10 的评分（与 Java 完全一致）。

    Args:
        score_text: LLM 返回的评分文本。

    Returns:
        int: 解析出的评分（1-10），默认 5。
    """
    if not score_text:
        return 5
    match = _RERANK_SCORE_PATTERN.search(score_text.strip())
    if match:
        return int(match.group(1))
    return 5  # 默认中等相关
