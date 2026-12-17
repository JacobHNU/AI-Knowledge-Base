"""统计服务 - 对应 Java StatisticsServiceImpl。

所有方法返回与 Java VO 字段名（camelCase）完全一致的 Pydantic 模型。
"""
from datetime import datetime, timedelta, timezone
from typing import Optional, List

from sqlalchemy import select, func, and_, text, desc
from loguru import logger

from common.database import db_manager
from apps.statistics.models import DocumentStatistics, UserStatistics
from apps.statistics.services.document_cache import (
    HOT_DOCS_KEY,
    LATEST_DOCS_KEY,
    get_cached,
)
from apps.statistics.schemas.statistics import (
    OverviewVO,
    TrendVO,
    HotDocumentVO,
    CategoryDistributionVO,
    ActiveUserVO,
    UserActivityVO,
    DashboardVO,
    AdminOverviewVO,
)


class StatisticsService:
    """统计与分析服务 - 对应 Java StatisticsServiceImpl。"""

    # ------------------------------------------------------------------
    # 数据概览
    # ------------------------------------------------------------------

    @staticmethod
    async def get_overview() -> OverviewVO:
        """获取系统概览统计 - 对应 Java getOverview()。

        数据来源：kb_document_statistics + kb_user_statistics，
        回退到 kb_document + kb_user 数据库。
        """
        overview = OverviewVO()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        try:
            async with db_manager.get_session("statistics") as session:
                # 从 DocumentStatistics 聚合全局数据
                stats_result = await session.execute(
                    select(
                        func.count(DocumentStatistics.id).label("doc_count"),
                        func.coalesce(func.sum(DocumentStatistics.view_count), 0).label("total_views"),
                        func.coalesce(func.sum(DocumentStatistics.like_count), 0).label("total_likes"),
                        func.coalesce(func.sum(DocumentStatistics.comment_count), 0).label("total_comments"),
                        func.coalesce(func.sum(DocumentStatistics.favorite_count), 0).label("total_favorites"),
                    )
                )
                row = stats_result.first()
                if row:
                    overview.totalDocuments = row[0] or 0
                    overview.totalViews = row[1] or 0
                    overview.totalLikes = row[2] or 0
                    overview.totalComments = row[3] or 0
                    overview.totalFavorites = row[4] or 0

                # 今日数据
                today_result = await session.execute(
                    select(
                        func.count(DocumentStatistics.id).label("today_docs"),
                        func.coalesce(func.sum(DocumentStatistics.view_count), 0).label("today_views"),
                    ).where(DocumentStatistics.stat_date == today_str)
                )
                tr = today_result.first()
                if tr:
                    overview.todayDocuments = tr[0] or 0
                    overview.todayViews = tr[1] or 0

                # 用户总数 & 今日新增
                user_total = await session.execute(
                    select(func.count(UserStatistics.id))
                )
                overview.totalUsers = user_total.scalar() or 0

                today_users = await session.execute(
                    select(func.count(UserStatistics.id)).where(
                        UserStatistics.stat_date == today_str
                    )
                )
                overview.todayUsers = today_users.scalar() or 0

                # 活跃用户（近30天有统计记录的用户）
                since_30d = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
                active = await session.execute(
                    select(func.count(func.distinct(UserStatistics.user_id))).where(
                        UserStatistics.stat_date >= since_30d
                    )
                )
                overview.activeUserCount = active.scalar() or 0

        except Exception as e:
            logger.error(f"从 statistics 数据库获取概览失败: {e}")

        # 回退：从 document 数据库补充
        if overview.totalDocuments == 0:
            try:
                from apps.document.models import Document
                async with db_manager.get_session("document") as session:
                    doc_total = await session.execute(
                        select(func.count(Document.id)).where(Document.deleted == 0)
                    )
                    overview.totalDocuments = doc_total.scalar() or 0
                    views = await session.execute(
                        select(func.coalesce(func.sum(Document.view_count), 0)).where(Document.deleted == 0)
                    )
                    overview.totalViews = views.scalar() or 0
                    likes = await session.execute(
                        select(func.coalesce(func.sum(Document.like_count), 0)).where(Document.deleted == 0)
                    )
                    overview.totalLikes = likes.scalar() or 0
                    favorites = await session.execute(
                        select(func.coalesce(func.sum(Document.favorite_count), 0)).where(Document.deleted == 0)
                    )
                    overview.totalFavorites = favorites.scalar() or 0

                    today_start = f"{today_str} 00:00:00"
                    today_docs = await session.execute(
                        select(func.count(Document.id)).where(
                            and_(Document.deleted == 0, Document.created_at >= today_start)
                        )
                    )
                    overview.todayDocuments = today_docs.scalar() or 0
            except Exception as e:
                logger.error(f"从 document 数据库获取概览失败: {e}")

        # 回退：从 user 数据库补充
        if overview.totalUsers == 0:
            try:
                from apps.user_auth.models import User
                async with db_manager.get_session("user") as session:
                    uc = await session.execute(
                        select(func.count(User.id)).where(
                            and_(User.deleted == 0, User.status == 1)
                        )
                    )
                    overview.totalUsers = uc.scalar() or 0

                    since_30d_dt = datetime.now(timezone.utc) - timedelta(days=30)
                    active = await session.execute(
                        select(func.count(User.id)).where(
                            and_(
                                User.deleted == 0,
                                User.status == 1,
                                User.last_login_time >= since_30d_dt,
                            )
                        )
                    )
                    overview.activeUserCount = active.scalar() or 0

                    today_start = f"{today_str} 00:00:00"
                    today_users = await session.execute(
                        select(func.count(User.id)).where(
                            and_(User.deleted == 0, User.created_at >= today_start)
                        )
                    )
                    overview.todayUsers = today_users.scalar() or 0
            except Exception as e:
                logger.error(f"从 user 数据库获取概览失败: {e}")

        # comment 回退
        if overview.totalComments == 0:
            try:
                from apps.document.models import Comment
                async with db_manager.get_session("document") as session:
                    cc = await session.execute(
                        select(func.count(Comment.id)).where(Comment.deleted == 0)
                    )
                    overview.totalComments = cc.scalar() or 0
            except Exception as e:
                logger.error(f"从 document 数据库获取评论数失败: {e}")

        logger.info(f"概览: docs={overview.totalDocuments}, users={overview.totalUsers}, "
                     f"views={overview.totalViews}, active={overview.activeUserCount}")
        return overview

    # ------------------------------------------------------------------
    # 文档趋势
    # ------------------------------------------------------------------

    @staticmethod
    async def get_document_trend(start_date: str, end_date: str, trend_type: str) -> List[TrendVO]:
        """获取文档趋势 - 对应 Java getDocumentTrend(startDate, endDate, type)。

        Args:
            start_date: 开始日期 YYYY-MM-DD
            end_date: 结束日期 YYYY-MM-DD
            trend_type: create / view / like / favorite

        Returns:
            List[TrendVO]: 每日趋势数据点列表 [{date, count}, ...]
        """
        trends: List[TrendVO] = []

        logger.info(f"文档趋势: startDate={start_date}, endDate={end_date}, type={trend_type}")
        try:
            async with db_manager.get_session("statistics") as session:
                stmt = (
                    select(
                        DocumentStatistics.stat_date,
                        func.sum(DocumentStatistics.view_count).label("view_total"),
                        func.sum(DocumentStatistics.like_count).label("like_total"),
                        func.sum(DocumentStatistics.favorite_count).label("fav_total"),
                        func.count(DocumentStatistics.id).label("create_total"),
                    )
                    .where(
                        and_(
                            DocumentStatistics.stat_date >= start_date,
                            DocumentStatistics.stat_date <= end_date,
                        )
                    )
                    .group_by(DocumentStatistics.stat_date)
                    .order_by(DocumentStatistics.stat_date.asc())
                )
                result = await session.execute(stmt)
                rows = result.all()

                for row in rows:
                    date_str = str(row[0])
                    if trend_type == "create":
                        count = row[4] or 0
                    elif trend_type == "like":
                        count = row[2] or 0
                    elif trend_type == "favorite":
                        count = row[3] or 0
                    else:  # view (default)
                        count = row[1] or 0
                    trends.append(TrendVO(date=date_str, count=count))

                logger.info(f"文档趋势: {len(rows)} 天数据")

        except Exception as e:
            logger.error(f"获取文档趋势失败: {e}")

        # 回退：从 document 表按 created_at 聚合
        if not trends and trend_type == "create":
            try:
                from apps.document.models import Document
                async with db_manager.get_session("document") as session:
                    stmt = (
                        select(
                            func.date_format(Document.created_at, "%Y-%m-%d").label("d"),
                            func.count(Document.id).label("cnt"),
                        )
                        .where(
                            and_(
                                Document.deleted == 0,
                                Document.created_at >= f"{start_date} 00:00:00",
                                Document.created_at <= f"{end_date} 23:59:59",
                            )
                        )
                        .group_by(text("d"))
                        .order_by(text("d ASC"))
                    )
                    result = await session.execute(stmt)
                    rows = result.all()
                    for row in rows:
                        trends.append(TrendVO(date=str(row[0]), count=row[1] or 0))
                    logger.info(f"文档趋势(回退): {len(rows)} 天数据")
            except Exception as e:
                logger.error(f"获取文档趋势回退失败: {e}")

        return trends

    # ------------------------------------------------------------------
    # 用户活跃度
    # ------------------------------------------------------------------

    @staticmethod
    async def get_user_activity(start_date: str, end_date: str) -> List[UserActivityVO]:
        """获取用户活跃度 - 对应 Java getUserActivity(startDate, endDate)。

        按用户聚合，计算 activityScore = documentCount*10 + commentCount*5 + viewCount*1。
        """
        activities: List[UserActivityVO] = []

        logger.info(f"用户活跃度: startDate={start_date}, endDate={end_date}")
        try:
            async with db_manager.get_session("statistics") as session:
                stmt = (
                    select(
                        UserStatistics.user_id,
                        UserStatistics.user_name,
                        func.sum(UserStatistics.document_count).label("total_docs"),
                        func.sum(UserStatistics.comment_count).label("total_comments"),
                        func.sum(UserStatistics.view_count).label("total_views"),
                    )
                    .where(
                        and_(
                            UserStatistics.stat_date >= start_date,
                            UserStatistics.stat_date <= end_date,
                        )
                    )
                    .group_by(UserStatistics.user_id, UserStatistics.user_name)
                    .order_by(desc(text("total_docs + total_views")))
                    .limit(20)
                )
                result = await session.execute(stmt)
                rows = result.all()

                for row in rows:
                    doc_count = row[2] or 0
                    comment_count = row[3] or 0
                    view_count = row[4] or 0
                    score = doc_count * 10 + comment_count * 5 + view_count * 1
                    activities.append(UserActivityVO(
                        userId=row[0] or 0,
                        username=row[1] or "Unknown",
                        documentCount=doc_count,
                        commentCount=comment_count,
                        viewCount=view_count,
                        activityScore=float(score),
                    ))
                logger.info(f"用户活跃度: {len(rows)} 条")

        except Exception as e:
            logger.error(f"获取用户活跃度失败: {e}")

        # 回退：从 document 表聚合
        if not activities:
            try:
                from apps.document.models import Document
                async with db_manager.get_session("document") as session:
                    stmt = (
                        select(
                            Document.author_id,
                            Document.author_name,
                            func.count(Document.id).label("total_docs"),
                            func.coalesce(func.sum(Document.view_count), 0).label("total_views"),
                            func.coalesce(func.sum(Document.comment_count), 0).label("total_comments"),
                        )
                        .where(
                            and_(
                                Document.deleted == 0,
                                Document.author_id.isnot(None),
                            )
                        )
                        .group_by(Document.author_id, Document.author_name)
                        .order_by(text("total_views DESC"))
                        .limit(20)
                    )
                    result = await session.execute(stmt)
                    rows = result.all()
                    for row in rows:
                        doc_count = row[2] or 0
                        comment_count = row[4] or 0
                        view_count = row[3] or 0
                        score = doc_count * 10 + comment_count * 5 + view_count * 1
                        activities.append(UserActivityVO(
                            userId=row[0] or 0,
                            username=row[1] or "Unknown",
                            documentCount=doc_count,
                            commentCount=comment_count,
                            viewCount=view_count,
                            activityScore=float(score),
                        ))
                    logger.info(f"用户活跃度(回退): {len(rows)} 条")
            except Exception as e:
                logger.error(f"获取用户活跃度回退失败: {e}")

        return activities

    # ------------------------------------------------------------------
    # 分类分布
    # ------------------------------------------------------------------

    @staticmethod
    async def get_category_distribution() -> List[CategoryDistributionVO]:
        """获取分类分布 - 对应 Java getCategoryDistribution()。"""
        from apps.document.models import Document, Category

        distributions: List[CategoryDistributionVO] = []

        logger.info("获取分类分布")
        try:
            async with db_manager.get_session("document") as session:
                stmt = (
                    select(
                        Category.id,
                        Category.category_name,
                        func.count(Document.id).label("cnt"),
                    )
                    .outerjoin(Document, and_(
                        Document.category_id == Category.id,
                        Document.deleted == 0,
                        Document.status == 1,
                    ))
                    .where(Category.deleted == 0)
                    .group_by(Category.id, Category.category_name)
                    .order_by(text("cnt DESC"))
                )
                result = await session.execute(stmt)
                rows = result.all()

                total = sum(row[2] for row in rows) if rows else 0
                for row in rows:
                    cat_id = row[0]
                    cat_name = row[1] or "未分类"
                    cnt = row[2] or 0
                    pct = round((cnt / total) * 100, 2) if total > 0 else 0.0
                    distributions.append(CategoryDistributionVO(
                        categoryId=cat_id,
                        categoryName=cat_name,
                        documentCount=cnt,
                        percentage=pct,
                    ))
                logger.info(f"分类分布: {len(distributions)} 个分类")

        except Exception as e:
            logger.error(f"获取分类分布失败: {e}")

        return distributions

    # ------------------------------------------------------------------
    # 热门文档
    # ------------------------------------------------------------------

    @staticmethod
    async def get_hot_documents(trend_type: str = "composite", size: int = 10) -> List[HotDocumentVO]:
        """获取热门文档 - 对应 Java getHotDocuments(type, size)。

        composite: viewCount*1 + likeCount*3 + favoriteCount*5
        view: viewCount
        like: likeCount
        favorite: favoriteCount
        """
        # 复合热度：优先读取定时任务预热的缓存（L1 进程内 → L2 Redis → 实时查库）
        if trend_type == "composite":
            cached = await get_cached(HOT_DOCS_KEY)
            if cached:
                logger.info(f"热门文档命中缓存: {len(cached)} 条")
                return [HotDocumentVO(**item) for item in cached[:size]]

        hot_docs: List[HotDocumentVO] = []

        logger.info(f"热门文档: type={trend_type}, size={size}")
        try:
            async with db_manager.get_session("statistics") as session:
                if trend_type == "composite":
                    order_expr = (
                        DocumentStatistics.view_count
                        + DocumentStatistics.like_count * 3
                        + DocumentStatistics.favorite_count * 5
                    )
                elif trend_type == "like":
                    order_expr = DocumentStatistics.like_count
                elif trend_type == "favorite":
                    order_expr = DocumentStatistics.favorite_count
                else:
                    order_expr = DocumentStatistics.view_count

                stmt = (
                    select(DocumentStatistics)
                    .order_by(desc(order_expr))
                    .limit(size)
                )
                result = await session.execute(stmt)
                stats_list = result.scalars().all()

                for stat in stats_list:
                    hot_docs.append(HotDocumentVO(
                        documentId=stat.document_id,
                        title=stat.document_title or "",
                        viewCount=stat.view_count or 0,
                        likeCount=stat.like_count or 0,
                        favoriteCount=stat.favorite_count or 0,
                        commentCount=stat.comment_count or 0,
                        statisticsValue=(stat.view_count or 0)
                            + (stat.like_count or 0) * 3
                            + (stat.favorite_count or 0) * 5,
                    ))
                logger.info(f"热门文档: {len(stats_list)} 条")

        except Exception as e:
            logger.error(f"获取热门文档失败: {e}")

        if not hot_docs:
            try:
                from apps.document.models import Document
                async with db_manager.get_session("document") as session:
                    stmt = (
                        select(
                            Document.id,
                            Document.title,
                            Document.author_id,
                            Document.author_name,
                            Document.category_id,
                            Document.view_count,
                            Document.like_count,
                            Document.favorite_count,
                            Document.comment_count,
                            Document.summary,
                            Document.created_at,
                        )
                        .where(and_(Document.deleted == 0, Document.status == 1))
                        .order_by(desc(Document.view_count + Document.like_count * 3 + Document.favorite_count * 5))
                        .limit(size)
                    )
                    result = await session.execute(stmt)
                    docs = result.all()

                    # 批量获取分类名称
                    cat_ids = [d[4] for d in docs if d[4]]
                    cat_names = {}
                    if cat_ids:
                        from apps.document.models import Category
                        cat_result = await session.execute(
                            select(Category.id, Category.category_name)
                            .where(Category.id.in_(cat_ids))
                        )
                        for cr in cat_result.all():
                            cat_names[cr[0]] = cr[1] or ""

                    for doc in docs:
                        doc_id = doc[0]
                        cat_id = doc[4]
                        hot_docs.append(HotDocumentVO(
                            documentId=doc_id,
                            title=doc[1] or "",
                            authorId=doc[2],
                            authorName=doc[3],
                            categoryId=cat_id,
                            categoryName=cat_names.get(cat_id, ""),
                            viewCount=doc[5] or 0,
                            likeCount=doc[6] or 0,
                            favoriteCount=doc[7] or 0,
                            commentCount=doc[8] or 0,
                            summary=doc[9],
                            createdAt=str(doc[10]) if doc[10] else None,
                            statisticsValue=(doc[5] or 0) + (doc[6] or 0) * 3 + (doc[7] or 0) * 5,
                        ))
                    logger.info(f"热门文档(回退): {len(docs)} 条")
            except Exception as e:
                logger.error(f"获取热门文档回退失败: {e}")

        return hot_docs

    # ------------------------------------------------------------------
    # 最新文档
    # ------------------------------------------------------------------

    @staticmethod
    async def get_latest_documents(size: int = 6) -> List[HotDocumentVO]:
        """获取最新文档 - 对应 Java getLatestDocuments(size)。

        返回类型与热门文档相同 (HotDocumentVO)。
        """
        # 优先读取定时任务预热的缓存（L1 进程内 → L2 Redis → 实时查库）
        cached = await get_cached(LATEST_DOCS_KEY)
        if cached:
            logger.info(f"最新文档命中缓存: {len(cached)} 条")
            return [HotDocumentVO(**item) for item in cached[:size]]

        from apps.document.models import Document, Category

        latest: List[HotDocumentVO] = []

        logger.info(f"最新文档: size={size}")
        try:
            async with db_manager.get_session("document") as session:
                stmt = (
                    select(
                        Document.id,
                        Document.title,
                        Document.author_id,
                        Document.author_name,
                        Document.category_id,
                        Document.view_count,
                        Document.like_count,
                        Document.favorite_count,
                        Document.comment_count,
                        Document.summary,
                        Document.created_at,
                    )
                    .where(and_(Document.deleted == 0, Document.status == 1))
                    .order_by(desc(Document.created_at))
                    .limit(size)
                )
                result = await session.execute(stmt)
                docs = result.all()

                cat_ids = [d[4] for d in docs if d[4]]
                cat_names = {}
                if cat_ids:
                    cat_result = await session.execute(
                        select(Category.id, Category.category_name)
                        .where(Category.id.in_(cat_ids))
                    )
                    for cr in cat_result.all():
                        cat_names[cr[0]] = cr[1] or ""

                for doc in docs:
                    doc_id = doc[0]
                    cat_id = doc[4]
                    latest.append(HotDocumentVO(
                        documentId=doc_id,
                        title=doc[1] or "",
                        authorId=doc[2],
                        authorName=doc[3],
                        categoryId=cat_id,
                        categoryName=cat_names.get(cat_id, ""),
                        viewCount=doc[5] or 0,
                        likeCount=doc[6] or 0,
                        favoriteCount=doc[7] or 0,
                        commentCount=doc[8] or 0,
                        summary=doc[9],
                        createdAt=str(doc[10]) if doc[10] else None,
                        statisticsValue=(doc[5] or 0) + (doc[6] or 0) * 3 + (doc[7] or 0) * 5,
                    ))
                logger.info(f"最新文档: {len(docs)} 条")

        except Exception as e:
            logger.error(f"获取最新文档失败: {e}")

        return latest

    # ------------------------------------------------------------------
    # 活跃用户排行
    # ------------------------------------------------------------------

    @staticmethod
    async def get_active_users(trend_type: str = "create", size: int = 10) -> List[ActiveUserVO]:
        """获取活跃用户排行 - 对应 Java getActiveUsers(type, size)。"""
        active_users: List[ActiveUserVO] = []

        logger.info(f"活跃用户: type={trend_type}, size={size}")
        try:
            async with db_manager.get_session("statistics") as session:
                if trend_type == "view":
                    order_expr = UserStatistics.view_count
                elif trend_type == "comment":
                    order_expr = UserStatistics.comment_count
                else:  # create
                    order_expr = UserStatistics.document_count

                stmt = (
                    select(UserStatistics)
                    .order_by(desc(order_expr))
                    .limit(size)
                )
                result = await session.execute(stmt)
                users = result.scalars().all()

                for user in users:
                    stats_value = user.document_count if trend_type == "create" else (
                        user.view_count if trend_type == "view" else user.comment_count
                    )
                    active_users.append(ActiveUserVO(
                        userId=user.user_id,
                        username=user.user_name or "Unknown",
                        documentCount=user.document_count or 0,
                        commentCount=user.comment_count or 0,
                        viewCount=user.view_count or 0,
                        statisticsValue=stats_value or 0,
                    ))
                logger.info(f"活跃用户: {len(users)} 条")

        except Exception as e:
            logger.error(f"获取活跃用户失败: {e}")

        if not active_users:
            try:
                from apps.document.models import Document
                async with db_manager.get_session("document") as session:
                    stmt = (
                        select(
                            Document.author_id,
                            Document.author_name,
                            func.count(Document.id).label("doc_count"),
                            func.coalesce(func.sum(Document.view_count), 0).label("total_views"),
                            func.coalesce(func.sum(Document.like_count), 0).label("total_likes"),
                            func.coalesce(func.sum(Document.comment_count), 0).label("total_comments"),
                        )
                        .where(
                            and_(
                                Document.deleted == 0,
                                Document.author_id.isnot(None),
                            )
                        )
                        .group_by(Document.author_id, Document.author_name)
                        .order_by(text("doc_count DESC" if trend_type == "create" else "total_views DESC"))
                        .limit(size)
                    )
                    result = await session.execute(stmt)
                    users = result.all()

                    # Get avatars from user table
                    user_ids = [u[0] for u in users if u[0]]
                    user_avatars = {}
                    if user_ids:
                        from apps.user_auth.models import User as U
                        async with db_manager.get_session("user") as user_session:
                            avatar_result = await user_session.execute(
                                select(U.id, U.avatar).where(U.id.in_(user_ids))
                            )
                            for ar in avatar_result.all():
                                user_avatars[ar[0]] = ar[1]

                    for user in users:
                        uid = user[0] or 0
                        doc_count = user[2] or 0
                        stats_value = doc_count if trend_type == "create" else (user[3] or 0)
                        active_users.append(ActiveUserVO(
                            userId=uid,
                            username=user[1] or "Unknown",
                            documentCount=doc_count,
                            commentCount=user[5] or 0,
                            viewCount=user[3] or 0,
                            statisticsValue=stats_value,
                            avatar=user_avatars.get(uid),
                        ))
                    logger.info(f"活跃用户(回退): {len(users)} 条")
            except Exception as e:
                logger.error(f"获取活跃用户回退失败: {e}")

        return active_users

    # ------------------------------------------------------------------
    # 仪表盘
    # ------------------------------------------------------------------

    @staticmethod
    async def get_dashboard() -> DashboardVO:
        """获取仪表盘聚合数据 - 对应 Java getDashboardData()。"""
        import asyncio

        logger.info("获取仪表盘数据")

        # 并发获取各项数据
        overview, hot_docs, active_users, distribution = await asyncio.gather(
            StatisticsService.get_overview(),
            StatisticsService.get_hot_documents("composite", 5),
            StatisticsService.get_active_users("create", 5),
            StatisticsService.get_category_distribution(),
        )

        # 文档趋势用默认30天
        end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        start_date = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%d")
        trend = await StatisticsService.get_document_trend(start_date, end_date, "create")

        dashboard = DashboardVO(
            overview=overview,
            documentTrend=[t.model_dump() for t in trend],
            categoryDistribution=[d.model_dump() for d in distribution],
            hotDocuments=[h.model_dump() for h in hot_docs],
            activeUsers=[a.model_dump() for a in active_users],
        )

        logger.info(f"仪表盘完成: docs={overview.totalDocuments}")
        return dashboard

    # ------------------------------------------------------------------
    # 管理后台概览
    # ------------------------------------------------------------------

    @staticmethod
    async def get_admin_overview() -> AdminOverviewVO:
        """获取管理后台概览 - 对应 Java getAdminOverview()。"""
        overview = AdminOverviewVO()

        logger.info("获取管理后台概览")
        try:
            from apps.document.models import Document, Category, Comment
            from apps.user_auth.models import User, Role, Team

            # document 数据库统计
            async with db_manager.get_session("document") as session:
                doc_total = await session.execute(
                    select(func.count(Document.id)).where(Document.deleted == 0)
                )
                overview.totalDocuments = doc_total.scalar() or 0

                views = await session.execute(
                    select(func.coalesce(func.sum(Document.view_count), 0)).where(Document.deleted == 0)
                )
                overview.totalViews = views.scalar() or 0

                likes = await session.execute(
                    select(func.coalesce(func.sum(Document.like_count), 0)).where(Document.deleted == 0)
                )
                overview.totalLikes = likes.scalar() or 0

                favorites = await session.execute(
                    select(func.coalesce(func.sum(Document.favorite_count), 0)).where(Document.deleted == 0)
                )
                overview.totalFavorites = favorites.scalar() or 0

                cat_total = await session.execute(
                    select(func.count(Category.id)).where(Category.deleted == 0)
                )
                overview.totalCategories = cat_total.scalar() or 0

                comment_total = await session.execute(
                    select(func.count(Comment.id)).where(Comment.deleted == 0)
                )
                overview.totalComments = comment_total.scalar() or 0

            # user 数据库统计
            async with db_manager.get_session("user") as session:
                user_total = await session.execute(
                    select(func.count(User.id)).where(and_(User.deleted == 0, User.status == 1))
                )
                overview.totalUsers = user_total.scalar() or 0

                role_total = await session.execute(
                    select(func.count(Role.id)).where(Role.deleted == 0)
                )
                overview.totalRoles = role_total.scalar() or 0

                team_total = await session.execute(
                    select(func.count(Team.id)).where(Team.deleted == 0)
                )
                overview.totalTeams = team_total.scalar() or 0

            logger.info(f"管理后台概览完成: docs={overview.totalDocuments}, users={overview.totalUsers}")

        except Exception as e:
            logger.error(f"获取管理后台概览失败: {e}")

        return overview
