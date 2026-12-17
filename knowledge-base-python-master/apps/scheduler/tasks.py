"""项目定时任务定义 - 对应 Java 侧全部 ``@Scheduled`` 任务。

| 任务 | Java 出处 | 调度 |
|------|-----------|------|
| 每日文档统计聚合 | ``StatisticsAggregationTask.aggregateDailyDocumentStatistics`` | 每天 00:05 |
| 每日用户统计聚合 | ``StatisticsAggregationTask.aggregateDailyUserStatistics`` | 每天 00:10 |
| 清理过期浏览历史 | ``StatisticsAggregationTask.cleanupOldViewHistory`` | 每天 02:30 |
| 热门文档缓存刷新 | ``HotDocumentsCacheTask.refreshHotDocuments`` | 每 30 分钟 + 启动 |
| 最新文档缓存刷新 | ``LatestDocumentsCacheTask.refreshLatestDocuments`` | 每 5 分钟 + 启动 |
| 分类文档数重算 | ``CategoryDocCountTask.recalculateCategoryDocumentCounts`` | 每 5 分钟 + 启动 |

Java 侧另有 2 个定时任务在本项目无需实现，原因见文件末尾注释。
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any, Dict, List

from loguru import logger
from sqlalchemy import select, and_, desc, text

from common.database import db_manager
from common.id_generator import id_generator
from apps.scheduler.engine import ScheduledJob, TaskScheduler
from apps.statistics.services import document_cache
from apps.statistics.services.view_history_service import (
    COMMENT_COUNTER_PREFIX,
    LIKE_COUNTER_PREFIX,
    ViewHistoryService,
)

# 浏览历史保留天数（对应 Java cleanupOldViewHistory 的 90 天）
VIEW_HISTORY_KEEP_DAYS = 90
# 热度权重（对应 Java：浏览量*1 + 点赞*3 + 收藏*5）
SCORE_VIEW, SCORE_LIKE, SCORE_FAVORITE = 1, 3, 5
# 预热筛选取样上限（对应 Java "LIMIT 500"）
HOT_PRESELECT_LIMIT = 500


# ======================================================================
# 统计日聚合
# ======================================================================


async def aggregate_daily_document_statistics() -> None:
    """每日文档统计聚合（对应 Java ``aggregateDailyDocumentStatistics``）。

    聚合前一天的 ``kb_view_history`` 浏览数据（按文档分组），
    结合 Redis 中的点赞/评论计数器，写入 ``kb_document_statistics``。
    """
    target_day = (datetime.now() - timedelta(days=1)).date()
    day_start = datetime.combine(target_day, time.min)
    day_end = day_start + timedelta(days=1)
    logger.info(f"[定时任务] 开始每日文档统计聚合: date={target_day}")

    async with db_manager.get_session("statistics") as session:
        rows = (
            await session.execute(
                text(
                    "SELECT document_id, MAX(document_title) AS document_title, COUNT(*) AS view_count "
                    "FROM kb_view_history "
                    "WHERE created_at >= :start AND created_at < :end "
                    "GROUP BY document_id"
                ),
                {"start": day_start, "end": day_end},
            )
        ).all()

        if not rows:
            logger.info(f"[定时任务] 无文档浏览数据需要聚合: date={target_day}")
            return

        params: List[Dict[str, Any]] = []
        for row in rows:
            document_id = int(row[0])
            params.append(
                {
                    "id": id_generator.next_id(),
                    "document_id": document_id,
                    "document_title": row[1],
                    "view_count": int(row[2] or 0),
                    "like_count": await ViewHistoryService.get_counter(
                        LIKE_COUNTER_PREFIX, document_id, target_day
                    ),
                    "comment_count": await ViewHistoryService.get_counter(
                        COMMENT_COUNTER_PREFIX, document_id, target_day
                    ),
                    "stat_date": target_day,
                }
            )

        await session.execute(
            text(
                "INSERT INTO kb_document_statistics "
                "(id, document_id, document_title, view_count, like_count, comment_count, stat_date, created_at) "
                "VALUES (:id, :document_id, :document_title, :view_count, :like_count, :comment_count, :stat_date, NOW()) "
                "ON DUPLICATE KEY UPDATE view_count = VALUES(view_count), "
                "like_count = VALUES(like_count), comment_count = VALUES(comment_count)"
            ),
            params,
        )

    logger.info(
        f"[定时任务] 每日文档统计聚合完成: date={target_day}, 文档数={len(params)}"
    )


async def aggregate_daily_user_statistics() -> None:
    """每日用户统计聚合（对应 Java ``aggregateDailyUserStatistics``）。"""
    target_day = (datetime.now() - timedelta(days=1)).date()
    day_start = datetime.combine(target_day, time.min)
    day_end = day_start + timedelta(days=1)
    logger.info(f"[定时任务] 开始每日用户统计聚合: date={target_day}")

    async with db_manager.get_session("statistics") as session:
        rows = (
            await session.execute(
                text(
                    "SELECT user_id, MAX(user_name) AS user_name, COUNT(*) AS view_count "
                    "FROM kb_view_history "
                    "WHERE created_at >= :start AND created_at < :end AND user_id IS NOT NULL "
                    "GROUP BY user_id"
                ),
                {"start": day_start, "end": day_end},
            )
        ).all()

        if not rows:
            logger.info(f"[定时任务] 无用户浏览数据需要聚合: date={target_day}")
            return

        params: List[Dict[str, Any]] = [
            {
                "id": id_generator.next_id(),
                "user_id": int(row[0]),
                "user_name": row[1],
                "view_count": int(row[2] or 0),
                "stat_date": target_day,
            }
            for row in rows
        ]

        await session.execute(
            text(
                "INSERT INTO kb_user_statistics "
                "(id, user_id, user_name, document_count, comment_count, like_count, "
                " view_count, login_count, stat_date, created_at) "
                "VALUES (:id, :user_id, :user_name, 0, 0, 0, :view_count, 0, :stat_date, NOW()) "
                "ON DUPLICATE KEY UPDATE view_count = VALUES(view_count)"
            ),
            params,
        )

    logger.info(
        f"[定时任务] 每日用户统计聚合完成: date={target_day}, 用户数={len(params)}"
    )


async def cleanup_old_view_history() -> None:
    """清理过期浏览历史（对应 Java ``cleanupOldViewHistory``，保留 90 天）。"""
    logger.info(f"[定时任务] 开始清理过期浏览历史（保留 {VIEW_HISTORY_KEEP_DAYS} 天）")
    async with db_manager.get_session("statistics") as session:
        result = await session.execute(
            text(
                "DELETE FROM kb_view_history "
                f"WHERE created_at < DATE_SUB(NOW(), INTERVAL {int(VIEW_HISTORY_KEEP_DAYS)} DAY)"
            )
        )
        deleted = result.rowcount or 0
    logger.info(f"[定时任务] 过期浏览历史清理完成: 删除 {deleted} 条")


# ======================================================================
# 热门 / 最新文档缓存
# ======================================================================


async def _enrich_category_names(items: List[Dict[str, Any]]) -> None:
    """就地补充 categoryName（按 categoryId 批量查询文档分类表）。"""
    from apps.document.models import Category

    category_ids = [i["categoryId"] for i in items if i.get("categoryId")]
    if not category_ids:
        return
    async with db_manager.get_session("document") as session:
        rows = (
            await session.execute(
                select(Category.id, Category.category_name).where(
                    Category.id.in_(category_ids)
                )
            )
        ).all()
    name_map = {row[0]: row[1] or "" for row in rows}
    for item in items:
        if item.get("categoryId"):
            item["categoryName"] = name_map.get(item["categoryId"], "")


def _to_vo_dict(row, statistics_value: int) -> Dict[str, Any]:
    """把 kb_document 查询行转换为 HotDocumentVO 结构的 dict（camelCase）。"""
    return {
        "documentId": row[0],
        "title": row[1] or "",
        "authorId": row[2],
        "authorName": row[3],
        "categoryId": row[4],
        "categoryName": "",
        "viewCount": row[5] or 0,
        "likeCount": row[6] or 0,
        "favoriteCount": row[7] or 0,
        "commentCount": row[8] or 0,
        "summary": row[9],
        "createdAt": str(row[10]) if row[10] else None,
        "statisticsValue": statistics_value,
    }


async def _compute_hot_documents(limit: int = document_cache.TOP_N) -> List[Dict[str, Any]]:
    """按复合热度计算 Top N 文档（浏览量*1 + 点赞*3 + 收藏*5）。

    说明：Java 该任务的数据源是 ``kb_document_statistics``（含 status/deleted 等列）；
    本项目的统计库表结构较简，且 ``kb_document`` 已冗余了全部所需字段，
    因此直接从 ``kb_document`` 计算，结果口径一致。
    """
    from apps.document.models import Document

    score = (
        Document.view_count * SCORE_VIEW
        + Document.like_count * SCORE_LIKE
        + Document.favorite_count * SCORE_FAVORITE
    )
    async with db_manager.get_session("document") as session:
        rows = (
            await session.execute(
                select(
                    Document.id, Document.title, Document.author_id, Document.author_name,
                    Document.category_id, Document.view_count, Document.like_count,
                    Document.favorite_count, Document.comment_count, Document.summary,
                    Document.created_at,
                )
                .where(
                    and_(
                        Document.deleted == 0,
                        Document.status == 1,
                        Document.view_count > 0,
                    )
                )
                .order_by(desc(Document.view_count))
                .limit(HOT_PRESELECT_LIMIT)
            )
        ).all()

    items = [
        _to_vo_dict(
            row,
            (row[5] or 0) * SCORE_VIEW
            + (row[6] or 0) * SCORE_LIKE
            + (row[7] or 0) * SCORE_FAVORITE,
        )
        for row in rows
    ]
    items.sort(key=lambda i: i["statisticsValue"], reverse=True)
    items = items[:limit]
    await _enrich_category_names(items)
    return items


async def _compute_latest_documents(limit: int = document_cache.TOP_N) -> List[Dict[str, Any]]:
    """按创建时间倒序计算最新 Top N 文档。"""
    from apps.document.models import Document

    async with db_manager.get_session("document") as session:
        rows = (
            await session.execute(
                select(
                    Document.id, Document.title, Document.author_id, Document.author_name,
                    Document.category_id, Document.view_count, Document.like_count,
                    Document.favorite_count, Document.comment_count, Document.summary,
                    Document.created_at,
                )
                .where(and_(Document.deleted == 0, Document.status == 1))
                .order_by(desc(Document.created_at))
                .limit(limit)
            )
        ).all()

    items = [_to_vo_dict(row, 0) for row in rows]
    await _enrich_category_names(items)
    return items


async def refresh_hot_documents_cache() -> None:
    """刷新热门文档缓存（对应 Java ``HotDocumentsCacheTask.refreshHotDocuments``）。"""
    logger.info("[定时任务] 开始刷新热门文档缓存")
    items = await _compute_hot_documents()
    if not items:
        logger.warning("[定时任务] 未找到任何文档，跳过热门文档缓存刷新")
        return
    await document_cache.set_cached(document_cache.HOT_DOCS_KEY, items)
    logger.info(f"[定时任务] 热门文档缓存刷新完成: 共 {len(items)} 条")


async def refresh_latest_documents_cache() -> None:
    """刷新最新文档缓存（对应 Java ``LatestDocumentsCacheTask.refreshLatestDocuments``）。"""
    logger.info("[定时任务] 开始刷新最新文档缓存")
    items = await _compute_latest_documents()
    if not items:
        logger.warning("[定时任务] 未找到任何文档，跳过最新文档缓存刷新")
        return
    await document_cache.set_cached(document_cache.LATEST_DOCS_KEY, items)
    logger.info(f"[定时任务] 最新文档缓存刷新完成: 共 {len(items)} 条")


# ======================================================================
# 分类文档数量
# ======================================================================


async def recalculate_category_document_counts() -> None:
    """重算各分类（含子分类）的文档数量（对应 Java ``CategoryDocCountTask``）。

    Java 侧同时 ``@CacheEvict("sidebar:categories")``；本项目未使用该缓存，
    因此只需更新数据库。
    """
    from apps.document.models import Category, Document

    logger.info("[定时任务] 开始重算分类文档数量")
    async with db_manager.get_session("document") as session:
        categories = (
            await session.execute(
                select(Category.id, Category.parent_id).where(Category.deleted == 0)
            )
        ).all()

        if not categories:
            logger.info("[定时任务] 无分类数据，跳过")
            return

        # 各分类的直连文档数（不含子分类）
        direct_rows = (
            await session.execute(
                text(
                    "SELECT category_id, COUNT(*) FROM kb_document "
                    "WHERE deleted = 0 AND category_id IS NOT NULL "
                    "GROUP BY category_id"
                )
            )
        ).all()
        direct: Dict[int, int] = {int(r[0]): int(r[1]) for r in direct_rows}

        # 父子关系：parent_id -> [child_id, ...]
        children: Dict[int, List[int]] = {}
        for cat_id, parent_id in categories:
            children.setdefault(int(parent_id or 0), []).append(int(cat_id))

        def total_count(cat_id: int) -> int:
            total = direct.get(cat_id, 0)
            for child_id in children.get(cat_id, []):
                total += total_count(child_id)
            return total

        params = [
            {"count": total_count(int(cat_id)), "id": int(cat_id)}
            for cat_id, _ in categories
        ]
        await session.execute(
            text("UPDATE kb_category SET document_count = :count WHERE id = :id"),
            params,
        )

    logger.info(f"[定时任务] 分类文档数量重算完成: 共更新 {len(params)} 个分类")


# ======================================================================
# 调度器装配
# ======================================================================


def build_scheduler() -> TaskScheduler:
    """构建并返回包含全部定时任务的调度器。"""
    return (
        TaskScheduler()
        .add(ScheduledJob(
            name="aggregate_daily_document_statistics",
            func=aggregate_daily_document_statistics,
            daily_at=(0, 5),
        ))
        .add(ScheduledJob(
            name="aggregate_daily_user_statistics",
            func=aggregate_daily_user_statistics,
            daily_at=(0, 10),
        ))
        .add(ScheduledJob(
            name="cleanup_old_view_history",
            func=cleanup_old_view_history,
            daily_at=(2, 30),
        ))
        .add(ScheduledJob(
            name="refresh_hot_documents_cache",
            func=refresh_hot_documents_cache,
            interval_seconds=30 * 60,
            run_on_startup=True,
        ))
        .add(ScheduledJob(
            name="refresh_latest_documents_cache",
            func=refresh_latest_documents_cache,
            interval_seconds=5 * 60,
            run_on_startup=True,
        ))
        .add(ScheduledJob(
            name="recalculate_category_document_counts",
            func=recalculate_category_document_counts,
            interval_seconds=5 * 60,
            run_on_startup=True,
            startup_delay_seconds=8,
        ))
    )


# ======================================================================
# Java 侧以下定时任务在本项目中无需实现：
#
# 1. ``UserServiceImpl.cleanExpiredTokens``（清理过期 Token 黑名单）
#    —— Python 的 Token 黑名单直接写 Redis 并设置与 Token 等长的 TTL
#       （见 apps/user_auth/routers/auth_router.py ``_blacklist_token``），
#       到期自动删除，无需额外清理任务。
#
# 2. ``SecurityConfigServiceImpl.cleanExpiredFailRecords``（清理登录失败记录）
#    —— Python 未实现「内存登录失败计数 + 锁定」机制（仅使用用户状态字段），
#       无对应内存状态需要清理。
# ======================================================================
