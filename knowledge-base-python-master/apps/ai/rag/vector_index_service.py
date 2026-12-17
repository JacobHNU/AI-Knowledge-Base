"""Elasticsearch向量索引服务 - 管理文档分块在ES中的存储和检索。

本模块使用Elasticsearch作为向量数据库，利用其dense_vector字段类型
支持高效的KNN（k-Nearest Neighbors）语义搜索。

核心功能:
- 索引管理: 自动创建和维护 kb_ai_chunks 索引及其mapping
- 向量索引: 批量写入文档分块及向量嵌入
- 相似搜索: KNN向量相似度搜索（支持cosine相似度）
- 关键词搜索: BM25全文搜索
- 索引维护: 按文档删除分块、获取索引统计

索引结构:
- doc_id (long): 源文档ID
- chunk_id (keyword): 分块唯一标识
- content (text): 分块文本内容（支持BM25全文搜索）
- embedding (dense_vector, dims=1024): 文本向量嵌入（支持KNN搜索）
- metadata (object): 分块元数据
"""

from typing import List, Dict, Any, Optional

from elasticsearch import AsyncElasticsearch
from loguru import logger

from config import settings
from apps.ai.rag.models import DocumentChunk

# ============================================================
# 常量定义
# ============================================================

# Elasticsearch索引名称
INDEX_NAME = "kb_ai_chunks"

# 向量嵌入维度（来自配置）
VECTOR_DIMENSION = settings.rag_embedding_dimension

# 全局ES客户端（单例模式，延迟初始化）
_es_client: Optional[AsyncElasticsearch] = None


async def _get_es_client() -> AsyncElasticsearch:
    """获取或创建Elasticsearch异步客户端（单例模式）。

    首次调用时创建客户端实例，后续调用返回缓存的实例。
    配置了：连接池、请求超时（30s）、重试策略（3次）。

    Returns:
        AsyncElasticsearch: 配置好的ES异步客户端。
    """
    global _es_client
    if _es_client is None:
        logger.info(f"创建Elasticsearch客户端: {settings.es_url}")
        _es_client = AsyncElasticsearch(
            hosts=[settings.es_url],
            verify_certs=False,
            request_timeout=30,
            max_retries=3,
            retry_on_timeout=True,
        )
    return _es_client


async def _ensure_index_exists():
    """确保ES索引存在，自动创建索引及其mapping。

    与 Java VectorIndexServiceImpl.createIndexIfNotExists() 完全对齐：
    - chunk_id (keyword): 分块唯一标识
    - document_id (long): 源文档ID（与Java字段名一致）
    - document_title (text + keyword子字段): 文档标题，支持全文搜索和精确匹配
    - content (text): 分块文本内容，用于BM25搜索
    - heading (keyword): 章节标题
    - chunk_index (integer): 分块序号
    - total_chunks (integer): 文档总分块数
    - publish_time (date): 文档发布时间
    - indexed_at (date): 索引时间
    - embedding (dense_vector, dims=1024, cosine): 向量嵌入
    - metadata (object): 扩展元数据（向后兼容旧格式）
    """
    es = await _get_es_client()
    exists = await es.indices.exists(index=INDEX_NAME)

    if not exists:
        mapping = {
            "settings": {
                "number_of_shards": 1,
                "number_of_replicas": 0,
            },
            "mappings": {
                "properties": {
                    "doc_id": {"type": "long"},
                    "chunk_id": {"type": "keyword"},
                    "document_id": {"type": "long"},
                    "document_title": {
                        "type": "text",
                        "fields": {
                            "keyword": {"type": "keyword", "ignore_above": 256},
                        },
                    },
                    "content": {
                        "type": "text",
                        "analyzer": "standard",
                        "fields": {
                            "keyword": {"type": "keyword", "ignore_above": 256},
                        },
                    },
                    "heading": {"type": "keyword"},
                    "chunk_index": {"type": "integer"},
                    "total_chunks": {"type": "integer"},
                    "publish_time": {"type": "date"},
                    "indexed_at": {"type": "date"},
                    "embedding": {
                        "type": "dense_vector",
                        "dims": VECTOR_DIMENSION,
                        "index": True,
                        "similarity": "cosine",
                    },
                    "metadata": {"type": "object", "enabled": True},
                }
            },
        }
        await es.indices.create(index=INDEX_NAME, body=mapping)
        logger.info(
            f"创建Elasticsearch索引: {INDEX_NAME} "
            f"(向量维度={VECTOR_DIMENSION}, 相似度=cosine, "
            f"包含Java对齐字段: document_id/document_title/heading/publish_time)"
        )
    else:
        # 确保新字段映射存在（兼容旧索引升级）
        await _ensure_field_mappings(es)


async def _ensure_field_mappings(es: AsyncElasticsearch) -> None:
    """确保新字段映射存在（兼容旧索引升级）。

    对应 Java VectorIndexServiceImpl.ensurePublishTimeMapping()，
    为从旧版本升级而来的 kb_ai_chunks 索引补充缺失字段映射。
    """
    new_fields = {
        "document_id": {"type": "long"},
        "document_title": {
            "type": "text",
            "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
        },
        "heading": {"type": "keyword"},
        "chunk_index": {"type": "integer"},
        "total_chunks": {"type": "integer"},
        "publish_time": {"type": "date"},
        "indexed_at": {"type": "date"},
    }
    for field_name, field_def in new_fields.items():
        try:
            await es.indices.put_mapping(
                index=INDEX_NAME,
                body={"properties": {field_name: field_def}},
            )
        except Exception:
            # 字段已存在时忽略
            pass


async def index_chunks(chunks: List[DocumentChunk]) -> int:
    """批量索引文档分块到Elasticsearch。

    使用ES bulk API提高写入性能，完成后执行refresh使数据立即可搜索。
    自动创建索引（如果不存在）。

    Args:
        chunks: 待索引的DocumentChunk对象列表（必须包含embedding向量）。

    Returns:
        int: 成功索引的分块数。
    """
    if not chunks:
        return 0

    # 确保索引存在
    await _ensure_index_exists()
    es = await _get_es_client()

    # 构建bulk操作
    operations = []
    for chunk in chunks:
        operations.append({"index": {"_index": INDEX_NAME, "_id": chunk.chunk_id}})
        operations.append(chunk.to_es_doc())

    if not operations:
        return 0

    # 执行bulk索引（refresh=True使数据立即可搜索）
    response = await es.bulk(operations=operations, refresh=True)

    # 检查索引错误（注意：无错误时也必须初始化，否则下面 len() 会 UnboundLocalError）
    error_items: List[Dict[str, Any]] = []
    if response.get("errors"):
        error_items = [item for item in response.get("items", []) if "error" in item.get("index", {})]
        for item in error_items[:5]:  # 只记录前5个错误
            logger.error(f"ES索引错误: {item['index'].get('error')}")

    indexed_count = len(chunks) - len(error_items)
    logger.info(f"ES索引完成: 成功{indexed_count}/{len(chunks)}个分块, 失败{len(error_items)}个")
    return indexed_count


async def search_similar(
    query_embedding: List[float],
    top_k: int = 10,
    min_score: float = 0.0,
    filter_doc_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """向量相似度搜索 - 使用 script_score 实现 cosine 相似度检索。

    对应 Java VectorIndexServiceImpl.knnSearch()：
    使用 script_score 查询实现余弦相似度检索（兼容 ES 7.x / 8.x）。
    ES 7.x 不支持原生 knn 查询，统一使用 script_score 方式。

    Args:
        query_embedding: 查询向量（1024维浮点数）。
        top_k: 返回的最大结果数，默认10。
        min_score: 最低相似度阈值，低于此值的结果将被过滤。
        filter_doc_ids: 可选的文档ID列表，只搜索指定文档内的分块。

    Returns:
        List[Dict]: 搜索结果列表，每项包含 doc_id, chunk_id, content, score, metadata。
    """
    await _ensure_index_exists()
    es = await _get_es_client()

    # 构建 script_score 查询（与 Java 完全一致）
    # Java: cosineSimilarity(params.query_vector, 'embedding') + 1.0
    # +1.0 将 cosine 范围从 [-1, 1] 映射到 [0, 2]，保证 ES 得分非负
    script_query = {
        "script_score": {
            "query": {"match_all": {}},
            "script": {
                "source": "cosineSimilarity(params.query_vector, 'embedding') + 1.0",
                "params": {"query_vector": query_embedding},
            },
        }
    }

    if filter_doc_ids:
        script_query["script_score"]["query"] = {
            "bool": {
                "filter": [{"terms": {"doc_id": filter_doc_ids}}],
            }
        }

    try:
        response = await es.search(
            index=INDEX_NAME,
            body={
                "query": script_query,
                "size": top_k,
                "_source": [
                    "doc_id", "document_id", "chunk_id", "content",
                    "document_title", "heading", "publish_time", "metadata",
                ],
            },
        )
    except Exception as e:
        logger.error(f"向量搜索失败: {e}")
        return []

    # 解析搜索结果
    results = []
    for hit in response.get("hits", {}).get("hits", []):
        if hit.get("_score", 0) >= min_score:
            src = hit["_source"]
            metadata = src.get("metadata", {}) or {}
            results.append({
                "doc_id": src.get("doc_id") or src.get("document_id"),
                "chunk_id": src.get("chunk_id"),
                "content": src.get("content"),
                "score": float(hit.get("_score", 0)),
                # 优先取 top-level 字段，回退 metadata（兼容旧索引格式）
                "document_title": src.get("document_title") or metadata.get("document_title", ""),
                "heading": src.get("heading") or metadata.get("heading", ""),
                "publish_time": src.get("publish_time") or metadata.get("publish_time"),
                "metadata": metadata,
            })

    logger.debug(f"向量搜索完成: 返回{len(results)}条结果 (top_k={top_k})")
    if not results:
        # 向量搜索用的是 script_score + match_all：只要索引里有文档就一定会返回结果，
        # 返回 0 条基本意味着「索引为空」或「embedding 字段缺失」，这里补一条诊断日志
        try:
            count_resp = await es.count(index=INDEX_NAME)
            total_docs = count_resp.get("count", 0)
        except Exception:
            total_docs = -1
        logger.warning(
            f"向量搜索无结果: index={INDEX_NAME}, 索引文档数={total_docs}。"
            f"{'索引为空 → 请先调用 POST /api/ai/rag/reindex/all 重建分块索引' if total_docs == 0 else '索引非空但未命中，请检查 embedding 字段是否写入'}"
        )
    return results


async def keyword_search(
    query: str,
    top_k: int = 10,
    filter_doc_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """BM25关键词全文搜索 - 基于词频匹配的搜索。

    对应 Java VectorIndexServiceImpl.bm25Search()：
    - 使用 should (OR) 逻辑，同时匹配 content 和 document_title 字段
    - 与 Java 的 Criteria("content").matches(query).or(Criteria("document_title").matches(query)) 完全对齐

    Args:
        query: 搜索关键词文本。
        top_k: 返回的最大结果数，默认10。
        filter_doc_ids: 可选的文档ID过滤列表。

    Returns:
        List[Dict]: 搜索结果列表，按BM25得分降序排列。
    """
    await _ensure_index_exists()
    es = await _get_es_client()

    # 与 Java 对齐: should (OR) 逻辑，同时搜索 content 和 document_title
    query_body = {
        "bool": {
            "should": [
                {"match": {"content": {"query": query}}},
                {"match": {"document_title": {"query": query}}},
            ],
            "minimum_should_match": 1,
        }
    }

    if filter_doc_ids:
        query_body["bool"]["filter"] = [{"terms": {"doc_id": filter_doc_ids}}]

    try:
        response = await es.search(
            index=INDEX_NAME,
            body={
                "query": query_body,
                "size": top_k,
                "_source": [
                    "doc_id", "document_id", "chunk_id", "content",
                    "document_title", "heading", "publish_time", "metadata",
                ],
            },
        )
    except Exception as e:
        logger.error(f"关键词搜索失败: {e}")
        return []

    # 解析搜索结果
    results = []
    for hit in response.get("hits", {}).get("hits", []):
        src = hit["_source"]
        metadata = src.get("metadata", {}) or {}
        results.append({
            "doc_id": src.get("doc_id") or src.get("document_id"),
            "chunk_id": src.get("chunk_id"),
            "content": src.get("content"),
            "score": float(hit.get("_score", 0)),
            # 优先取 top-level 字段，回退 metadata（兼容旧索引格式）
            "document_title": src.get("document_title") or metadata.get("document_title", ""),
            "heading": src.get("heading") or metadata.get("heading", ""),
            "publish_time": src.get("publish_time") or metadata.get("publish_time"),
            "metadata": metadata,
        })

    logger.debug(f"关键词搜索完成: query='{query[:50]}...', 返回{len(results)}条结果")
    return results


async def delete_document_chunks(doc_id: int) -> int:
    """从ES索引中删除指定文档的所有分块。

    当文档内容变更或删除时调用，清理旧的索引数据。

    Args:
        doc_id: 要删除的文档ID。

    Returns:
        int: 实际删除的分块数量。
    """
    es = await _get_es_client()

    try:
        response = await es.delete_by_query(
            index=INDEX_NAME,
            body={
                "query": {
                    "term": {"doc_id": doc_id}
                }
            },
            refresh=True,
        )
        deleted = response.get("deleted", 0)
        logger.info(f"ES索引删除完成: doc_id={doc_id}, 删除{deleted}个分块")
        return deleted
    except Exception as e:
        logger.error(f"ES索引删除失败: doc_id={doc_id}, error={e}")
        return 0


async def get_index_stats() -> Dict[str, Any]:
    """获取ES索引统计信息。

    Returns:
        Dict: 包含索引名称、文档总数和详细统计信息的字典。
    """
    es = await _get_es_client()
    try:
        stats = await es.indices.stats(index=INDEX_NAME)
        count = await es.count(index=INDEX_NAME)
        return {
            "index_name": INDEX_NAME,
            "doc_count": count.get("count", 0),
            "stats": stats.get("indices", {}).get(INDEX_NAME, {}),
        }
    except Exception as e:
        logger.error(f"获取ES索引统计失败: {e}")
        return {"index_name": INDEX_NAME, "error": str(e)}


async def get_document_index_status(doc_id: int) -> Dict[str, Any]:
    """查询指定文档的向量索引状态。

    通过 Elasticsearch 的 count API 查询指定文档 ID 对应
    的分块数量，判断文档是否已被索引。

    处理流程：
    1. 获取 ES 异步客户端连接
    2. 使用 term 查询统计 doc_id 匹配的分块数量
    3. 返回索引状态和分块数量

    Args:
        doc_id: 文档ID

    Returns:
        Dict: 包含以下字段的字典
            - doc_id: 文档ID
            - indexed_chunks: 已索引的分块数量
            - is_indexed: 是否已索引（分块数量 > 0）

    Raises:
        无 -- ES 异常被内部捕获，返回 indexed_chunks=0, is_indexed=False
    """
    es = await _get_es_client()
    try:
        count_response = await es.count(
            index=INDEX_NAME,
            body={"query": {"term": {"doc_id": doc_id}}},
        )
        chunk_count = count_response.get("count", 0)
        logger.info(
            f"[RAG服务] 文档索引状态查询: doc_id={doc_id}, 已索引分块={chunk_count}"
        )
        return {
            "doc_id": doc_id,
            "indexed_chunks": chunk_count,
            "is_indexed": chunk_count > 0,
        }
    except Exception as e:
        logger.warning(
            f"[RAG服务] 文档索引状态查询失败 - 索引可能尚未创建: "
            f"doc_id={doc_id}, error={e}"
        )
        return {
            "doc_id": doc_id,
            "indexed_chunks": 0,
            "is_indexed": False,
        }
