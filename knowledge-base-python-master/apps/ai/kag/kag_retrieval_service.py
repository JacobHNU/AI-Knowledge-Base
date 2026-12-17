"""KAG知识图谱检索服务 - LLM实体提取、实体链接、图遍历、反向关联检索和混合融合。

本模块实现了Java KAGRetrievalServiceImpl + HybridRetrievalServiceImpl 的完整逻辑：

核心功能:
1. LLM实体提取 - 使用LLM从查询中识别技术实体关键词（匹配Java extractEntityKeywords）
2. 实体链接 (Entity Linking) - 在Neo4j中CONTAINS模糊匹配实体（匹配Java matchEntities）
3. 图遍历 (Graph Traversal) - 多跳遍历发现关联实体和推理路径（匹配Java traverseGraph）
4. 反向关联查找 - 从实体反查MENTIONS关联的文档文本块（匹配Java findAssociatedChunks）
5. 混合融合检索 (Fused Retrieval) - RAG + KAG并行，结果合并去重排序（匹配Java retrieveHybrid）

混合融合策略:
- RAG检索: 通过rag_retrieval_service.retrieve()获取文本检索结果（含rerank）
- KAG检索: LLM提取实体 → Neo4j实体匹配 → 多跳遍历 → 反向文本块查找
- 结果合并: KAG文本块 → RagSearchResultVO(score=0.65)，与RAG结果按chunkId去重合并，按score降序取topK"""

import asyncio
import json
from typing import List, Dict, Any, Optional

from neo4j import AsyncGraphDatabase
from loguru import logger

from apps.ai.kag.extraction_service import _get_neo4j_driver
from apps.ai.rag.rag_retrieval_service import retrieve as rag_retrieve
from apps.ai.services.ai_chat_service import AiChatService


# ============================================================
# LLM 实体关键词提取（匹配 Java extractEntityKeywords）
# ============================================================

EXTRACT_ENTITIES_SYSTEM_PROMPT = "你是一个实体识别助手。只返回实体名称，每行一个。"

EXTRACT_ENTITIES_USER_PROMPT = """从以下用户查询中提取关键的知识实体名称（技术栈、API、配置项、核心概念、工具名等）。
只返回实体名称列表，每行一个，不要包含序号或其他内容。
最多提取5个最关键的实体。
如果查询中没有明确的技术实体，返回空。

用户查询：{query}"""


def _fallback_keywords(query: str) -> List[str]:
    """规则兜底：把查询切分成候选关键词（不依赖 LLM）。

    用于 LLM 不可用/返回为空时。按空格与常见中英标点切分，
    过滤疑问词与停用词，保留长度 ≥2 的词，最多 5 个。
    """
    import re as _re

    parts = _re.split(r"[\s,，。、;；:：?？!！\"'“”()（）\[\]【】<>《》]+", query or "")
    stopwords = {
        "什么", "哪些", "如何", "怎么", "怎样", "为什么", "介绍", "说明", "一下",
        "的", "了", "是", "和", "与", "及", "或", "在", "有", "吗", "呢", "请",
        "what", "which", "how", "why", "the", "a", "an", "is", "are", "of", "and",
        "or", "to", "in", "on", "for", "with",
    }
    keywords: List[str] = []
    for p in parts:
        token = p.strip()
        if len(token) < 2 or token.lower() in stopwords:
            continue
        if token not in keywords:
            keywords.append(token)
    return keywords[:5]


async def _extract_entity_keywords(query: str) -> List[str]:
    """使用 LLM 从查询中提取实体关键词（匹配 Java extractEntityKeywords）。

    LLM 调用失败或返回为空时，回退到规则切分（``_fallback_keywords``），
    避免退化成"用整句去 CONTAINS 匹配"导致图谱永远命中 0。

    Args:
        query: 用户查询文本。

    Returns:
        List[str]: 实体名称列表，最多5个。
    """
    try:
        client, actual_model = await AiChatService._get_llm_client("qwen")
        response = await client.chat.completions.create(
            model=actual_model,
            messages=[
                {"role": "system", "content": EXTRACT_ENTITIES_SYSTEM_PROMPT},
                {"role": "user", "content": EXTRACT_ENTITIES_USER_PROMPT.format(query=query)},
            ],
            temperature=0.1,
            max_tokens=256,
        )
        content = response.choices[0].message.content or ""
        if not content.strip():
            return []

        # 解析：按行分割，过滤空行、破折号开头、数字序号开头的行，限制5个
        keywords = []
        for line in content.strip().split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("-") or line.startswith("•"):
                continue
            if line[0].isdigit() and (len(line) > 1 and line[1] in ".、) "):
                continue
            keywords.append(line)

        keywords = keywords[:5]
        logger.debug(f"KAG实体提取: query='{query[:50]}...', keywords={keywords}")
        return keywords
    except Exception as e:
        fallback = _fallback_keywords(query)
        logger.warning(
            f"LLM实体关键词提取失败，改用规则切分: query='{query[:50]}...', "
            f"keywords={fallback}, error={e}"
        )
        return fallback


# ============================================================
# 实体链接（匹配 Java matchEntities）
# ============================================================

async def entity_linking(query: str, top_k: int = 5) -> List[Dict[str, Any]]:
    """在Neo4j知识图谱中查找与查询文本匹配的实体节点（匹配 Java matchEntities）。

    对每个关键词使用 CONTAINS 模糊匹配，同时检查实体名称和别名。
    返回去重后的实体列表（按 name），包含 connectionCount。

    Args:
        query: 查询文本（用于匹配实体名称）。
        top_k: 返回的最大实体数，默认5。

    Returns:
        List[Dict]: 匹配的实体列表，每项包含 name、type、description、connection_count。
    """
    driver = await _get_neo4j_driver()
    all_matched = []

    # 将查询文本拆分为关键词（空格/标点分割）
    keywords = [kw.strip() for kw in query.replace("，", ",").replace("。", " ").replace("、", ",").split(",") if kw.strip()]
    if len(keywords) == 1 and keywords[0] == query:
        # 不能自然拆分时：LLM 提取的实体词与规则切分的词**合并**使用。
        # 只信 LLM 会出现"模型返回整句/无关词 → 图谱恒命中 0"的情况，
        # 规则切分能保证 PostgreSQL / MySQL 这类明显术语一定被尝试匹配。
        llm_keywords = await _extract_entity_keywords(query) or []
        keywords = []
        for kw in list(llm_keywords) + _fallback_keywords(query):
            if kw and kw not in keywords:
                keywords.append(kw)
        if not keywords:
            keywords = [query[:30]]

    for keyword in keywords[:5]:
        try:
            async with driver.session() as session:
                result = await session.run(
                    """
                    MATCH (e:KnowledgeEntity)
                    WHERE e.name CONTAINS $keyword
                    OPTIONAL MATCH (e)-[r]-(other:KnowledgeEntity)
                    RETURN DISTINCT e.name AS name, e.type AS type,
                           e.description AS description,
                           count(DISTINCT other) AS connectionCount
                    ORDER BY connectionCount DESC
                    LIMIT $limit
                    """,
                    keyword=keyword[:50],
                    limit=top_k,
                )
                async for record in result:
                    all_matched.append({
                        "name": record["name"],
                        "type": record["type"],
                        "description": record.get("description") or "",
                        "connection_count": record.get("connectionCount", 0) or 0,
                    })
        except Exception as e:
            logger.warning(f"Neo4j实体匹配失败: keyword='{keyword[:30]}', error={e}")

    # 按 name 去重
    seen = {}
    for e in all_matched:
        if e["name"] not in seen:
            seen[e["name"]] = e

    entities = list(seen.values())[:top_k]
    logger.debug(f"实体链接完成: 关键词数={len(keywords[:5])}, 匹配实体数={len(entities)}")
    return entities


# ============================================================
# 图遍历（匹配 Java traverseGraph）
# ============================================================

async def graph_traverse(entity_names: List[str], max_hops: int = 2) -> List[Dict[str, Any]]:
    """多跳遍历知识图谱，发现关联实体和推理路径（匹配 Java traverseGraph）。

    使用 RELATION_TYPE 关系进行遍历：DEPENDS_ON|USES|CONFIGURES|HAS_PART|RELATED_TO。
    返回包含节点名称列表和关系类型列表的路径。

    Args:
        entity_names: 起始实体名称列表。
        max_hops: 最大遍历跳数，默认2。

    Returns:
        List[Dict]: 路径列表，每项包含 nodes、relations、hops。
    """
    if not entity_names:
        return []

    driver = await _get_neo4j_driver()
    all_paths = []

    # 只沿"实体↔实体"语义关系遍历。若不加限制，路径会穿过 MENTIONS
    # 走到 DocumentChunk / KnowledgeDocument 节点，而它们没有 name 属性，
    # `nodes(path) | n.name` 会产出 None，导致去重时 join 抛
    # TypeError 并使整个 /kag/search 返回空结果。
    rel_types = ["DEPENDS_ON", "USES", "CONFIGURES", "HAS_PART", "RELATED_TO"]

    for entity_name in entity_names:
        try:
            async with driver.session() as session:
                result = await session.run(
                    f"""
                    MATCH (start:KnowledgeEntity {{name: $name}})
                    MATCH path = (start)-[rels*1..{max_hops}]-(related:KnowledgeEntity)
                    WITH path, related, length(path) AS hops, rels
                    WHERE hops <= $maxHops
                      AND ALL(r IN rels WHERE type(r) IN $relTypes)
                    RETURN [n IN nodes(path) WHERE n.name IS NOT NULL | n.name] AS nodeNames,
                           [r IN relationships(path) | coalesce(r.relation, type(r))] AS relationTypes,
                           hops
                    ORDER BY hops ASC
                    LIMIT 5
                    """,
                    name=entity_name,
                    maxHops=max_hops,
                    relTypes=rel_types,
                )
                async for record in result:
                    node_names = record.get("nodeNames", [])
                    relation_types = record.get("relationTypes", [])
                    hops = record.get("hops", 0)
                    if (
                        node_names
                        and len(node_names) >= 2
                        and all(isinstance(n, str) for n in node_names)
                        and all(isinstance(t, str) for t in relation_types)
                    ):
                        all_paths.append({
                            "nodes": node_names,
                            "relations": relation_types,
                            "hops": hops,
                        })
        except Exception as e:
            logger.warning("图遍历异常: entity='{}', error={}", entity_name, str(e))

    # 去重并限制
    seen_paths = set()
    unique_paths = []
    for p in all_paths:
        key = "|".join(str(x) for x in p.get("nodes", [])) + "|" + "|".join(
            str(x) for x in p.get("relations", [])
        )
        if key not in seen_paths:
            seen_paths.add(key)
            unique_paths.append(p)
    unique_paths = unique_paths[:10]

    logger.debug(f"图遍历完成: 实体数={len(entity_names)}, 路径数={len(unique_paths)}")
    return unique_paths


# ============================================================
# 反向关联文本块查找（匹配 Java findAssociatedChunks）
# ============================================================

async def _find_associated_chunks(
    entities: List[Dict[str, Any]],
    max_chunks: int = 10,
) -> List[Dict[str, Any]]:
    """从实体反向查找关联的文档文本块（匹配 Java findAssociatedChunks）。

    通过 MENTIONS 关系找到关联到指定实体的 DocumentChunk 节点，
    同时获取所属文档信息。

    Args:
        entities: 已匹配的实体列表。
        max_chunks: 最大返回文本块数。

    Returns:
        List[Dict]: 文本块列表，包含 chunkId, content, heading, docId, docTitle, entityName, sourcePath。
    """
    if not entities:
        return []

    driver = await _get_neo4j_driver()
    all_chunks = []

    for entity in entities:
        entity_name = entity.get("name", "")
        if not entity_name:
            continue

        try:
            async with driver.session() as session:
                result = await session.run(
                    """
                    MATCH (e:KnowledgeEntity {name: $name})<-[:MENTIONS]-(c:DocumentChunk)
                    OPTIONAL MATCH (d:KnowledgeDocument)-[:HAS_CHUNK]->(c)
                    RETURN c.chunkId AS chunkId, c.content AS content, c.heading AS heading,
                           coalesce(d.docId, c.docId) AS docId,
                           coalesce(d.title, '未知文档') AS docTitle,
                           e.name AS entityName
                    ORDER BY c.chunkIndex ASC
                    LIMIT $limit
                    """,
                    name=entity_name,
                    limit=5,  # maxChunksPerEntity
                )
                async for record in result:
                    chunk = {
                        "chunkId": record.get("chunkId"),
                        "content": record.get("content", ""),
                        "heading": record.get("heading", ""),
                        "docId": record.get("docId"),
                        "docTitle": record.get("docTitle", "未知文档"),
                        "entityName": record.get("entityName", ""),
                        "sourcePath": entity_name,
                    }
                    all_chunks.append(chunk)
        except Exception as e:
            logger.warning(f"反向文本块查找失败: entity='{entity_name}', error={e}")

    # 按 chunkId 去重
    seen = {}
    for c in all_chunks:
        cid = c.get("chunkId")
        if cid and cid not in seen:
            seen[cid] = c

    chunks = list(seen.values())[:max_chunks]
    logger.debug(f"反向文本块查找完成: 实体数={len(entities)}, 文本块数={len(chunks)}")
    return chunks


# ============================================================
# 图检索（完整流程）—— 匹配 Java KAGRetrievalServiceImpl
# ============================================================

async def graph_retrieval(
    query: str,
    max_hops: int = 2,
    max_entities: int = 5,
    max_chunks: int = 10,
    use_llm_extraction: bool = True,
) -> Dict[str, Any]:
    """完整的知识图谱检索流程（匹配 Java KAGRetrievalServiceImpl.retrieveGraphContext）。

    流程:
    1. LLM实体关键词提取 → 2. Neo4j实体匹配 → 3. 多跳图遍历 → 4. 反向文本块查找

    Args:
        query: 自然语言查询文本。
        max_hops: 图谱遍历的最大跳数，默认为2。
        max_entities: 最大匹配实体数。
        max_chunks: 最大关联文本块数。
        use_llm_extraction: 是否使用LLM提取实体关键词。

    Returns:
        Dict: 包含 matched_entities、reasoning_paths、associated_chunks、has_results。
    """
    if not query or not query.strip():
        return {
            "matched_entities": [],
            "reasoning_paths": [],
            "associated_chunks": [],
            "has_results": False,
        }

    # 1. 提取实体关键词（可选LLM）
    if use_llm_extraction:
        keywords = await _extract_entity_keywords(query)
    else:
        keywords = [kw.strip() for kw in query.replace("，", ",").split(",") if kw.strip()]

    if not keywords:
        logger.info(f"图检索 - 未提取到实体关键词: query='{query[:50]}...'")
        return {
            "matched_entities": [],
            "reasoning_paths": [],
            "associated_chunks": [],
            "has_results": False,
        }

    # 2. 实体链接 - 匹配 Neo4j 中的实体
    all_matched = []
    for keyword in keywords[:max_entities]:
        matched = await entity_linking(keyword, top_k=max_entities)
        all_matched.extend(matched)

    # 按 name 去重
    seen = {}
    for e in all_matched:
        if e["name"] not in seen:
            seen[e["name"]] = e
    matched_entities = list(seen.values())[:max_entities]

    if not matched_entities:
        logger.debug(f"图检索 - Neo4j中未找到匹配实体: query='{query[:50]}...'")
        return {
            "matched_entities": [],
            "reasoning_paths": [],
            "associated_chunks": [],
            "has_results": False,
        }

    logger.debug(f"图检索 - 匹配到{len(matched_entities)}个实体: {[e['name'] for e in matched_entities]}")

    # 3. 图遍历 - 多跳探索
    entity_names = [e["name"] for e in matched_entities]
    reasoning_paths = await graph_traverse(entity_names, max_hops)

    # 4. 反向文本块查找
    associated_chunks = await _find_associated_chunks(matched_entities, max_chunks)

    has_results = bool(matched_entities or reasoning_paths or associated_chunks)
    logger.info(
        f"图检索完成: 实体={len(matched_entities)}, 路径={len(reasoning_paths)}, "
        f"文本块={len(associated_chunks)}, has_results={has_results}"
    )

    return {
        "matched_entities": matched_entities,
        "reasoning_paths": reasoning_paths,
        "associated_chunks": associated_chunks,
        "has_results": has_results,
    }


# ============================================================
# 融合检索 — 匹配 Java HybridRetrievalService.retrieveHybrid
# ============================================================

async def fused_retrieval(
    query: str,
    top_k: int = 5,
    max_hops: int = 2,
    enable_rerank: bool = True,
    enable_kag: bool = True,
    vector_weight: float = 0.5,
    graph_weight: float = 0.5,
) -> Dict[str, Any]:
    """混合融合检索 — 并行 RAG + KAG，合并去重排序（匹配 Java retrieveHybrid）。

    流程:
    1. RAG检索: 通过 rag_retrieval_service.retrieve() 获取文本检索结果（含rerank）
    2. KAG图检索: 并行执行 LLM实体提取 → Neo4j实体匹配 → 多跳遍历 → 文本块查找
    3. 结果合并: KAG文本块转为RagSearchResultVO(score=0.65), 与RAG结果按chunkId去重, 按score降序取topK

    Args:
        query: 自然语言查询。
        top_k: 最终返回的融合结果数。
        max_hops: 知识图谱遍历的最大跳数。
        enable_rerank: 是否启用LLM重排序（RAG检索阶段）。
        enable_kag: 是否启用KAG图谱检索。
        vector_weight: 向量检索权重（保留参数）。
        graph_weight: 图谱检索权重（保留参数）。

    Returns:
        Dict: 包含:
            rag_results: RAG原始检索结果列表
            kag_context: 图谱上下文（matched_entities, reasoning_paths, associated_chunks, has_results）
            fused_results: 融合后的检索结果列表（去重+排序后topK）
            knowledge_graph_enhanced: 是否有图谱增强
    """
    logger.info(
        f"融合检索开始: query='{query[:80]}...', top_k={top_k}, max_hops={max_hops}, "
        f"enable_kag={enable_kag}"
    )

    # 1. RAG 检索（主检索通道）
    rag_results = []
    try:
        rag_results = await rag_retrieve(query, top_k=top_k * 2, enable_rerank=enable_rerank)
    except Exception as e:
        logger.warning(f"RAG检索失败: {e}")

    # 2. KAG 图谱检索（并行，如果启用）
    kag_context = {
        "matched_entities": [],
        "reasoning_paths": [],
        "associated_chunks": [],
        "has_results": False,
    }

    if enable_kag:
        try:
            kag_context = await graph_retrieval(
                query, max_hops=max_hops, max_entities=5, max_chunks=top_k * 2,
            )
        except Exception as e:
            logger.warning(f"KAG图检索失败，降级为纯RAG: {e}")

    # 3. 合并结果：RAG + KAG文本块（匹配 Java mergeResults）
    fused = _merge_results(rag_results, kag_context, top_k)

    logger.info(
        f"融合检索完成: RAG={len(rag_results)}条, KAG实体={len(kag_context.get('matched_entities', []))}个, "
        f"KAG文本块={len(kag_context.get('associated_chunks', []))}个, "
        f"融合结果={len(fused)}条, 图谱增强={kag_context.get('has_results', False)}"
    )

    return {
        "rag_results": rag_results,
        "kag_context": kag_context,
        "fused_results": fused,
        "knowledge_graph_enhanced": kag_context.get("has_results", False),
    }


def _merge_results(
    rag_results: List[Dict[str, Any]],
    kag_context: Dict[str, Any],
    top_k: int,
) -> List[Dict[str, Any]]:
    """合并 RAG 文本结果和 KAG 图谱关联的文本块（匹配 Java mergeResults）。

    策略:
    1. 先加入 RAG 结果（优先级较高）
    2. 将 KAG 的 GraphChunk 转为 RagSearchResultVO（基线分 0.65）
    3. 合并去重（按 chunkId / document_id + content_snippet）
    4. 按 score 降序排列
    5. 取 topK

    Args:
        rag_results: RAG 检索结果。
        kag_context: KAG 图谱上下文。
        top_k: 返回的最大结果数。

    Returns:
        List[Dict]: 融合排序后的检索结果。
    """
    merged = {}

    # 1. 加入 RAG 结果
    for r in rag_results:
        key = r.get("chunk_id") or r.get("document_id", "") + "_" + (r.get("content", "") or "")[:50]
        if key:
            merged[key] = dict(r)

    # 2. 加入 KAG 关联文本块（基线分 0.65）
    kag_chunks = kag_context.get("associated_chunks", [])
    for chunk in kag_chunks:
        chunk_id = chunk.get("chunkId")
        if not chunk_id:
            continue
        key = chunk_id
        if key in merged:
            continue  # 已存在则跳过

        merged[key] = {
            "chunk_id": chunk_id,
            "document_id": chunk.get("docId"),
            "document_title": chunk.get("docTitle", ""),
            "content": chunk.get("content", ""),
            "heading": chunk.get("heading", ""),
            "score": 0.65,  # KAG 源基线分（匹配 Java）
            "bm25_score": 0.0,
            "vector_score": 0.65,
            "publish_time": None,
            "source": "kag",
        }

    # 3. 按 score 降序排列，取 topK
    sorted_results = sorted(
        merged.values(),
        key=lambda x: x.get("score", 0),
        reverse=True,
    )
    return sorted_results[:top_k]
