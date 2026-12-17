"""
统计 Pydantic 数据校验/响应模型 - 对应 Java 统计模块的 VO 对象。

所有字段名使用 camelCase，与 Java VO Jackson 序列化完全一致。
"""
from typing import Optional

from pydantic import BaseModel, Field


class OverviewVO(BaseModel):
    """系统概览统计 - 对应 Java OverviewVO。"""

    totalDocuments: int = 0
    totalUsers: int = 0
    todayDocuments: int = 0
    todayUsers: int = 0
    totalViews: int = 0
    todayViews: int = 0
    totalLikes: int = 0
    totalFavorites: int = 0
    totalComments: int = 0
    pendingReviews: int = 0
    aiSearchCount: int = 0
    aiQaCount: int = 0
    activeUserCount: int = 0


class TrendVO(BaseModel):
    """趋势数据点 - 对应 Java TrendVO。

    Java 返回 List<TrendVO>，每个对象代表一天的 {date, count}。
    """

    date: str = ""
    count: int = 0


class HotDocumentVO(BaseModel):
    """热门/最新文档条目 - 对应 Java HotDocumentVO。

    同时用于 /hot/document 和 /latest/documents 端点。
    """

    documentId: int
    title: str
    authorId: Optional[int] = None
    authorName: Optional[str] = None
    categoryId: Optional[int] = None
    categoryName: Optional[str] = None
    viewCount: int = 0
    likeCount: int = 0
    favoriteCount: int = 0
    commentCount: int = 0
    summary: Optional[str] = None
    createdAt: Optional[str] = None
    statisticsValue: int = 0


class ActiveUserVO(BaseModel):
    """活跃用户排行条目 - 对应 Java ActiveUserVO。"""

    userId: int
    username: str
    realName: Optional[str] = None
    avatar: Optional[str] = None
    documentCount: int = 0
    commentCount: int = 0
    viewCount: int = 0
    statisticsValue: int = 0


class UserActivityVO(BaseModel):
    """用户活跃度条目 - 对应 Java UserActivityVO。"""

    userId: int
    username: str
    documentCount: int = 0
    commentCount: int = 0
    viewCount: int = 0
    activityScore: float = 0.0


class CategoryDistributionVO(BaseModel):
    """分类分布条目 - 对应 Java CategoryDistributionVO。"""

    categoryId: Optional[int] = None
    categoryName: str
    documentCount: int
    percentage: float = 0.0


class DashboardVO(BaseModel):
    """仪表盘聚合数据 - 对应 Java DashboardVO。"""

    overview: OverviewVO = Field(default_factory=OverviewVO)
    documentTrend: list = Field(default_factory=list)
    categoryDistribution: list = Field(default_factory=list)
    hotDocuments: list = Field(default_factory=list)
    activeUsers: list = Field(default_factory=list)


class AdminOverviewVO(BaseModel):
    """管理后台概览 - 对应 Java AdminOverviewVO。"""

    totalUsers: int = 0
    totalDocuments: int = 0
    pendingReviews: int = 0
    systemHealth: float = 100.0
    totalRoles: int = 0
    totalCategories: int = 0
    totalTeams: int = 0
    totalComments: int = 0
    totalLikes: int = 0
    totalFavorites: int = 0
    totalViews: int = 0
    aiSearchCount: int = 0
    aiQaCount: int = 0
