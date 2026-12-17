"""向量嵌入服务 - 调用 Qwen DashScope Embedding API 生成文本向量。

本模块对应 Java EmbeddingServiceImpl，使用 OpenAI 兼容接口调用
阿里云 DashScope text-embedding-v3 模型，生成 1024 维浮点向量。

与 Java 实现保持一致：
- 客户端缓存：复用 AsyncOpenAI 客户端实例（对应 Java @Bean EmbeddingModel）
- Redis 缓存：MD5(text) 作为 key，TTL 24h（对应 Java RedisTemplate）
- 批量嵌入：每批 10 条（对应 Java YAML rag.embedding.batch-size: 10）
- 优雅降级：API Key 未配置 → 零向量；批量失败 → 单条回退；单条失败 → 零向量
"""

import hashlib
import json
from typing import List, Optional

from loguru import logger

from config import settings

# ── 全局客户端缓存（对应 Java @Bean EmbeddingModel） ──
_embedding_client: Optional[object] = None


def _get_api_key() -> str:
    """获取 QWEN API Key，未配置时返回空字符串。"""
    try:
        return settings.qwen_api_key.get_secret_value()
    except Exception:
        return ""


def _build_cache_key(text: str) -> str:
    """构建 Redis 缓存 Key。

    对应 Java: "rag:emb:" + DigestUtils.md5Hex(text)

    Args:
        text: 待嵌入文本。

    Returns:
        str: 缓存 key，格式 rag:emb:{md5hex}
    """
    return "rag:emb:" + hashlib.md5(text.encode("utf-8")).hexdigest()


async def _get_embedding_client():
    """获取或创建 Embedding 客户端（全局单例）。

    对应 Java EmbeddingConfig.embeddingModel() Bean:
    - 仅在 API Key 可用时创建
    - 返回 None 表示模型不可用，调用方应降级为零向量

    Returns:
        tuple: (AsyncOpenAI | None, model_name | None)
    """
    global _embedding_client

    api_key = _get_api_key()
    if not api_key:
        logger.debug("Embedding API Key 未配置，嵌入服务不可用")
        return None, None

    if _embedding_client is None:
        from openai import AsyncOpenAI

        _embedding_client = AsyncOpenAI(
            api_key=api_key,
            base_url=settings.qwen_base_url,
        )
        logger.info(
            "✅ 创建 Embedding 客户端: model={}, base_url={}",
            settings.rag_embedding_model,
            settings.qwen_base_url,
        )

    return _embedding_client, settings.rag_embedding_model


def _zero_vector(dim: int = None) -> List[float]:
    """生成零向量（对应 Java new float[dimension]）。

    Args:
        dim: 向量维度，默认使用 rag_embedding_dimension 配置值 (1024)。

    Returns:
        List[float]: 全零浮点数列表。
    """
    if dim is None:
        dim = settings.rag_embedding_dimension
    return [0.0] * dim


# ═══════════════════════════════════════════════════════════════════════════
# Redis 缓存读写（可选依赖，对应 Java @Autowired(required = false) RedisTemplate）
# ═══════════════════════════════════════════════════════════════════════════


async def _get_redis():
    """获取 Redis 客户端（可选依赖）。

    对应 Java @Autowired(required = false) StringRedisTemplate。
    Redis 不可用时返回 None，调用方跳过缓存。

    Returns:
        Redis | None
    """
    try:
        from common.redis import RedisManager
        return await RedisManager.get_client()
    except Exception:
        return None


async def _cache_get(cache_key: str) -> Optional[List[float]]:
    """从 Redis 读取缓存的嵌入向量。

    对应 Java:
        String cached = redisTemplate.opsForValue().get(cacheKey);
        if (cached != null) return parseEmbedding(cached);

    Args:
        cache_key: 缓存 key。

    Returns:
        List[float] | None: 缓存的向量，无缓存或读取失败返回 None。
    """
    if not settings.rag_embedding_cache_enabled:
        return None

    redis = await _get_redis()
    if redis is None:
        return None

    try:
        cached = await redis.get(cache_key)
        if cached:
            return json.loads(cached)
    except Exception as e:
        logger.warning("Redis 缓存读取失败，跳过缓存: {}", e)

    return None


async def _cache_set(cache_key: str, vector: List[float]):
    """将嵌入向量写入 Redis 缓存。

    对应 Java:
        redisTemplate.opsForValue().set(
            cacheKey, JSON.toJSONString(vector),
            cacheTtlSeconds, TimeUnit.SECONDS);

    Args:
        cache_key: 缓存 key。
        vector: 嵌入向量。
    """
    if not settings.rag_embedding_cache_enabled:
        return

    redis = await _get_redis()
    if redis is None:
        return

    try:
        await redis.setex(
            cache_key,
            settings.rag_embedding_cache_ttl,
            json.dumps(vector),
        )
    except Exception as e:
        logger.warning("Redis 缓存写入失败: {}", e)


# ═══════════════════════════════════════════════════════════════════════════
# 嵌入 API 调用
# ═══════════════════════════════════════════════════════════════════════════


async def _call_embed_api(text: str) -> List[float]:
    """调用 Embedding API 生成单条文本的向量。

    对应 Java EmbeddingServiceImpl.callEmbedApi():
        Response<Embedding> response = embeddingModel.embed(TextSegment.from(text));
        return response.content().vector();

    Args:
        text: 待嵌入文本。

    Returns:
        List[float]: 1024 维浮点向量。

    Raises:
        Exception: API 调用失败时抛出（由上层 _embed 处理降级）。
    """
    client, model = await _get_embedding_client()
    if client is None:
        raise RuntimeError("Embedding 客户端不可用")

    response = await client.embeddings.create(
        model=model,
        input=[text],
    )
    return list(response.data[0].embedding)


async def _embed(text: str) -> List[float]:
    """生成单条文本的嵌入向量（带 Redis 缓存）。

    对应 Java EmbeddingServiceImpl.embed(String text):
    1. 空文本 → 零向量
    2. EmbeddingModel 不可用 → 零向量
    3. 查 Redis 缓存（命中则返回）
    4. 调用 Embedding API
    5. 写 Redis 缓存
    6. 失败 → 零向量

    Args:
        text: 待嵌入文本。

    Returns:
        List[float]: 1024 维浮点向量。
    """
    if not text:
        return _zero_vector()

    client, _ = await _get_embedding_client()
    if client is None:
        logger.debug("Embedding 客户端不可用，返回零向量")
        return _zero_vector()

    # 查缓存
    cache_key = _build_cache_key(text)
    cached = await _cache_get(cache_key)
    if cached is not None:
        return cached

    # 调用 API
    try:
        vector = await _call_embed_api(text)
        # 写缓存
        await _cache_set(cache_key, vector)
        return vector
    except Exception as e:
        logger.error("单条嵌入失败: {}", e)
        return _zero_vector()


# ═══════════════════════════════════════════════════════════════════════════
# 公开 API — 对应 Java EmbeddingService 接口
# ═══════════════════════════════════════════════════════════════════════════


async def embed_query(text: str) -> List[float]:
    """生成单条查询文本的嵌入向量。

    对应 Java EmbeddingService.embed(String)，用于搜索查询的向量化。

    Args:
        text: 查询文本。

    Returns:
        List[float]: 1024 维浮点向量。
    """
    return await _embed(text)


async def embed_texts(texts: List[str]) -> List[List[float]]:
    """批量生成文本嵌入向量。

    对应 Java EmbeddingServiceImpl.embedBatch(List<String> texts):
    1. EmbeddingModel 不可用 → 全部返回零向量
    2. 按 batchSize 分批调用 API
    3. 批量调用失败 → 降级为单条调用（_embed）
    4. 单条调用失败 → 零向量

    Args:
        texts: 待嵌入文本列表。

    Returns:
        List[List[float]]: 嵌入向量列表，每个向量 1024 维。
    """
    if not texts:
        return []

    client, model = await _get_embedding_client()
    if client is None:
        logger.debug("Embedding 客户端不可用，批量返回零向量")
        return [_zero_vector() for _ in texts]

    batch_size = settings.rag_embedding_batch_size
    dim = settings.rag_embedding_dimension
    all_vectors: List[List[float]] = []

    for i in range(0, len(texts), batch_size):
        end = min(i + batch_size, len(texts))
        batch = texts[i:end]

        try:
            response = await client.embeddings.create(
                model=model,
                input=batch,
            )
            batch_vectors = [list(item.embedding) for item in response.data]
            all_vectors.extend(batch_vectors)
            logger.debug(
                "批量嵌入: {}/{} 条, 本次 {} 条",
                end, len(texts), end - i,
            )

            # 批量结果也写缓存
            for j, text in enumerate(batch):
                cache_key = _build_cache_key(text)
                await _cache_set(cache_key, batch_vectors[j])

        except Exception as e:
            logger.error(
                "批量嵌入失败 (offset={}, count={}): {}",
                i, end - i, e,
            )
            # 降级为单条调用（对应 Java 批量失败时的单条回退）
            for j in range(i, end):
                vector = await _embed(texts[j])
                all_vectors.append(vector)

    logger.info(
        "批量嵌入完成: 处理 {} 条文本, 生成 {} 个向量, 维度={}",
        len(texts), len(all_vectors), dim,
    )
    return all_vectors
