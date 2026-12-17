"""统计路由 - 对应 Java StatisticsController。

端点列表：
- GET /statistics/overview                   — 系统概览
- GET /statistics/trend/document              — 文档趋势 (List<TrendVO>)
- GET /statistics/activity/user               — 用户活跃度 (List<UserActivityVO>)
- GET /statistics/distribution/category       — 分类分布 (List<CategoryDistributionVO>)
- GET /statistics/hot/document                — 热门文档 (List<HotDocumentVO>)
- GET /statistics/latest/documents            — 最新文档 (List<HotDocumentVO>)
- GET /statistics/active/user                 — 活跃用户排行 (List<ActiveUserVO>)
- GET /statistics/dashboard                   — 仪表盘聚合数据
- GET /statistics/admin-overview              — 管理后台概览
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_optional_user, UserContext
from apps.statistics.services.statistics_service import StatisticsService

router = APIRouter(tags=["Statistics"])


# ---------------------------------------------------------------------------
# GET /statistics/overview
# ---------------------------------------------------------------------------

@router.get("/overview")
async def get_overview(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取数据概览 - 对应 Java getOverview()。"""
    try:
        overview = await StatisticsService.get_overview()
        return Result.success(data=overview.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"概览异常: error={e}")
        return Result.error(message=f"获取概览统计失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/trend/document
# ---------------------------------------------------------------------------

@router.get("/trend/document")
async def get_document_trend(
    startDate: str = Query(..., description="开始日期 YYYY-MM-DD"),
    endDate: str = Query(..., description="结束日期 YYYY-MM-DD"),
    type: str = Query(..., description="趋势类型: create/view/like/favorite"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取文档趋势 - 对应 Java getDocumentTrend(startDate, endDate, type)。

    返回 List<TrendVO>，每个元素为 {date, count}。
    """
    try:
        trends = await StatisticsService.get_document_trend(startDate, endDate, type)
        return Result.success(data=[t.model_dump() for t in trends]).model_dump()
    except Exception as e:
        logger.error(f"文档趋势异常: error={e}")
        return Result.error(message=f"获取文档趋势失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/activity/user
# ---------------------------------------------------------------------------

@router.get("/activity/user")
async def get_user_activity(
    startDate: str = Query(..., description="开始日期 YYYY-MM-DD"),
    endDate: str = Query(..., description="结束日期 YYYY-MM-DD"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取用户活跃度 - 对应 Java getUserActivity(startDate, endDate)。

    返回 List<UserActivityVO>。
    """
    try:
        activities = await StatisticsService.get_user_activity(startDate, endDate)
        return Result.success(data=[a.model_dump() for a in activities]).model_dump()
    except Exception as e:
        logger.error(f"用户活跃度异常: error={e}")
        return Result.error(message=f"获取用户活跃度失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/distribution/category
# ---------------------------------------------------------------------------

@router.get("/distribution/category")
async def get_category_distribution(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取分类分布 - 对应 Java getCategoryDistribution()。

    返回 List<CategoryDistributionVO>。
    """
    try:
        dist = await StatisticsService.get_category_distribution()
        return Result.success(data=[d.model_dump() for d in dist]).model_dump()
    except Exception as e:
        logger.error(f"分类分布异常: error={e}")
        return Result.error(message=f"获取分类分布失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/hot/document
# ---------------------------------------------------------------------------

@router.get("/hot/document")
async def get_hot_documents(
    type: str = Query(..., description="统计类型: composite/view/like/favorite"),
    size: int = Query(default=10, description="返回数量"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取热门文档排行 - 对应 Java getHotDocuments(type, size)。

    返回 List<HotDocumentVO>。
    """
    try:
        hot = await StatisticsService.get_hot_documents(type, size)
        return Result.success(data=[h.model_dump() for h in hot]).model_dump()
    except Exception as e:
        logger.error(f"热门文档异常: error={e}")
        return Result.error(message=f"获取热门文档失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/latest/documents
# ---------------------------------------------------------------------------

@router.get("/latest/documents")
async def get_latest_documents(
    size: int = Query(default=6, description="返回数量"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取最新文档 - 对应 Java getLatestDocuments(size)。

    返回 List<HotDocumentVO>。
    """
    try:
        latest = await StatisticsService.get_latest_documents(size)
        return Result.success(data=[d.model_dump() for d in latest]).model_dump()
    except Exception as e:
        logger.error(f"最新文档异常: error={e}")
        return Result.error(message=f"获取最新文档失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/active/user
# ---------------------------------------------------------------------------

@router.get("/active/user")
async def get_active_users(
    type: str = Query(..., description="统计类型: create/view/comment"),
    size: int = Query(default=10, description="返回数量"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取活跃用户排行 - 对应 Java getActiveUsers(type, size)。

    返回 List<ActiveUserVO>。
    """
    try:
        active = await StatisticsService.get_active_users(type, size)
        return Result.success(data=[a.model_dump() for a in active]).model_dump()
    except Exception as e:
        logger.error(f"活跃用户异常: error={e}")
        return Result.error(message=f"获取活跃用户失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/dashboard
# ---------------------------------------------------------------------------

@router.get("/dashboard")
async def get_dashboard(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取仪表盘数据 - 对应 Java getDashboardData()。"""
    try:
        dashboard = await StatisticsService.get_dashboard()
        return Result.success(data=dashboard.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"仪表盘异常: error={e}")
        return Result.error(message=f"获取仪表盘数据失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /statistics/admin-overview
# ---------------------------------------------------------------------------

@router.get("/admin-overview")
async def get_admin_overview(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取管理后台概览 - 对应 Java getAdminOverview()。"""
    try:
        overview = await StatisticsService.get_admin_overview()
        return Result.success(data=overview.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"管理后台概览异常: error={e}")
        return Result.error(message=f"获取管理概览失败: {str(e)}").model_dump()
