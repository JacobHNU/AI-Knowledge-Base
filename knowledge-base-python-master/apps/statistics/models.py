"""
统计模块数据模型 - 匹配 kb_statistics 数据库实际表结构。

注意：kb_daily_statistics 表在实际数据库中不存在。
"""
from datetime import date, datetime
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, Date, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import BaseModel


class DocumentStatistics(BaseModel):
    """文档统计实体 - kb_document_statistics 表。"""
    __tablename__ = "kb_document_statistics"

    document_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="文档ID"
    )
    document_title: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="文档标题"
    )
    view_count: Mapped[int] = mapped_column(Integer, default=0, comment="浏览数")
    like_count: Mapped[int] = mapped_column(Integer, default=0, comment="点赞数")
    comment_count: Mapped[int] = mapped_column(Integer, default=0, comment="评论数")
    favorite_count: Mapped[int] = mapped_column(Integer, default=0, comment="收藏数")
    share_count: Mapped[int] = mapped_column(Integer, default=0, comment="分享数")
    stat_date: Mapped[date] = mapped_column(Date, index=True, comment="统计日期")


class UserStatistics(BaseModel):
    """用户统计实体 - kb_user_statistics 表。"""
    __tablename__ = "kb_user_statistics"

    user_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="用户ID"
    )
    user_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="用户名"
    )
    document_count: Mapped[int] = mapped_column(Integer, default=0, comment="文档数")
    comment_count: Mapped[int] = mapped_column(Integer, default=0, comment="评论数")
    like_count: Mapped[int] = mapped_column(Integer, default=0, comment="点赞数")
    view_count: Mapped[int] = mapped_column(Integer, default=0, comment="浏览数")
    login_count: Mapped[int] = mapped_column(Integer, default=0, comment="登录次数")
    stat_date: Mapped[date] = mapped_column(Date, index=True, comment="统计日期")
