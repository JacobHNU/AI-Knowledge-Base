"""热门 / 最新文档缓存（L1 进程内 + L2 Redis）。

与 Java 侧 ``HotDocumentsCacheTask`` / ``LatestDocumentsCacheTask`` 以及
``StatisticsServiceImpl`` 的读取链路对齐：

    L1 进程内缓存 → L2 Redis → 实时查库兜底

Redis Key 与 Java 完全一致，因此 Java / Python 两个后端可共用同一份缓存：
- 热门文档：``stats:hotDocuments:top6``
- 最新文档：``stats:latestDocuments:top6``

缓存内容为 ``HotDocumentVO`` 的 dict 列表（JSON 序列化后写入 Redis）。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from loguru import logger

from common.redis import RedisManager

HOT_DOCS_KEY = "stats:hotDocuments:top6"
LATEST_DOCS_KEY = "stats:latestDocuments:top6"
TOP_N = 6

# L1：进程内缓存（对应 Java 的 Caffeine 本地缓存）
_local_cache: Dict[str, List[Dict[str, Any]]] = {}


def get_local(key: str) -> Optional[List[Dict[str, Any]]]:
    """读取 L1 进程内缓存。"""
    items = _local_cache.get(key)
    return list(items) if items else None


def set_local(key: str, items: List[Dict[str, Any]]) -> None:
    """写入 L1 进程内缓存。"""
    _local_cache[key] = list(items)


def clear_local(key: Optional[str] = None) -> None:
    """清除 L1 缓存（不传 key 时清空全部）。"""
    if key is None:
        _local_cache.clear()
    else:
        _local_cache.pop(key, None)


async def get_cached(key: str) -> Optional[List[Dict[str, Any]]]:
    """按 L1 → L2 顺序读取缓存，未命中返回 None。"""
    local = get_local(key)
    if local:
        return local

    try:
        client = await RedisManager.get_client()
        raw = await client.get(key)
        if raw:
            items = json.loads(raw)
            if isinstance(items, list) and items:
                set_local(key, items)  # 回填 L1
                return items
    except Exception as exc:  # pragma: no cover - Redis 故障时降级
        logger.warning(f"[文档缓存] 读取 Redis 失败: key={key}, error={exc}")
    return None


async def set_cached(key: str, items: List[Dict[str, Any]]) -> None:
    """同时写入 L1 进程内缓存与 L2 Redis 缓存。"""
    set_local(key, items)
    try:
        client = await RedisManager.get_client()
        await client.set(key, json.dumps(items, ensure_ascii=False))
    except Exception as exc:  # pragma: no cover - Redis 故障时降级
        logger.warning(f"[文档缓存] 写入 Redis 失败: key={key}, error={exc}")


async def clear_cached(key: Optional[str] = None) -> None:
    """清除缓存（L1 + L2）。"""
    clear_local(key)
    keys = [key] if key else [HOT_DOCS_KEY, LATEST_DOCS_KEY]
    try:
        client = await RedisManager.get_client()
        await client.delete(*keys)
    except Exception as exc:  # pragma: no cover - Redis 故障时降级
        logger.warning(f"[文档缓存] 清除 Redis 失败: keys={keys}, error={exc}")
