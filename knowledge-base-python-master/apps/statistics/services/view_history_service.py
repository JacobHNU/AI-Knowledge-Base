"""浏览历史记录服务 - 对应 Java ``StatisticsMQListener`` 的浏览/点赞/评论事件处理。

Java 侧：业务服务发送统计事件到 RabbitMQ，由 ``StatisticsMQListener`` 消费后
写入 ``kb_view_history`` 表并递增 Redis 实时计数器。

Python 侧（单进程、无事件总线）：由文档浏览接口直接调用本服务，
同步完成「写浏览历史 + 递增计数器」，语义与 Java 一致。

Redis 计数器 Key（与 Java 完全一致，供每日聚合任务读取）：
    stats:counter:view:{documentId}:{yyyy-MM-dd}
    stats:counter:like:{documentId}:{yyyy-MM-dd}
    stats:counter:comment:{documentId}:{yyyy-MM-dd}
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from loguru import logger
from sqlalchemy import text

from common.database import db_manager
from common.id_generator import id_generator
from common.redis import RedisManager

VIEW_COUNTER_PREFIX = "stats:counter:view:"
LIKE_COUNTER_PREFIX = "stats:counter:like:"
COMMENT_COUNTER_PREFIX = "stats:counter:comment:"

# 计数器保留 48 小时（与 Java StatisticsMQListener 一致）
COUNTER_TTL_SECONDS = 48 * 3600


def _counter_key(prefix: str, document_id: int, day: date) -> str:
    return f"{prefix}{document_id}:{day.isoformat()}"


class ViewHistoryService:
    """浏览历史与实时计数器服务。"""

    DB_NAME = "statistics"

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    @staticmethod
    async def record_view(
        document_id: int,
        user_id: Optional[int] = None,
        user_name: Optional[str] = None,
        document_title: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> None:
        """记录一次文档浏览：写 kb_view_history + 递增当日浏览计数器。

        失败不会向上抛出（与 Java 消费端「不抛异常避免无限重试」一致），
        以免影响文档阅读主流程。
        """
        try:
            async with db_manager.get_session(ViewHistoryService.DB_NAME) as session:
                await session.execute(
                    text(
                        "INSERT INTO kb_view_history "
                        "(id, user_id, user_name, document_id, document_title, "
                        " ip_address, user_agent, created_at) "
                        "VALUES (:id, :user_id, :user_name, :document_id, :document_title, "
                        " :ip_address, :user_agent, NOW())"
                    ),
                    {
                        "id": id_generator.next_id(),
                        "user_id": user_id,
                        "user_name": user_name,
                        "document_id": document_id,
                        "document_title": document_title,
                        "ip_address": ip_address,
                        "user_agent": user_agent,
                    },
                )
        except Exception as exc:
            logger.warning(
                f"[浏览历史] 写入 kb_view_history 失败: doc_id={document_id}, error={exc}"
            )

        await ViewHistoryService.increment_counter(
            VIEW_COUNTER_PREFIX, document_id
        )

    @staticmethod
    async def increment_counter(
        prefix: str, document_id: int, day: Optional[date] = None
    ) -> None:
        """递增指定类型的当日计数器（含 48 小时 TTL）。"""
        key = _counter_key(prefix, document_id, day or datetime.now(timezone.utc).date())
        try:
            client = await RedisManager.get_client()
            await client.incr(key)
            await client.expire(key, COUNTER_TTL_SECONDS)
        except Exception as exc:
            logger.warning(f"[浏览历史] 递增计数器失败: key={key}, error={exc}")

    # ------------------------------------------------------------------
    # 读取（供每日聚合任务使用）
    # ------------------------------------------------------------------

    @staticmethod
    async def get_counter(
        prefix: str, document_id: int, day: date
    ) -> int:
        """读取指定类型的当日计数器，读取失败返回 0。"""
        key = _counter_key(prefix, document_id, day)
        try:
            client = await RedisManager.get_client()
            value = await client.get(key)
            return int(value) if value is not None else 0
        except Exception as exc:
            logger.warning(f"[浏览历史] 读取计数器失败: key={key}, error={exc}")
            return 0
