"""
搜索模块数据模型 - 匹配 kb_search 数据库实际表结构。

kb_search_history 表无 updated_at / deleted / update_by 列。
"""
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, JSON
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import BaseModel


class SearchHistory(BaseModel):
    """用户搜索历史实体 - kb_search_history 表。"""
    __tablename__ = "kb_search_history"

    user_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="用户ID"
    )
    keyword: Mapped[str] = mapped_column(
        String(200), index=True, comment="搜索关键词"
    )
    search_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="搜索次数"
    )
    search_type: Mapped[str] = mapped_column(
        String(20), default="document", comment="搜索类型：document/file/user/all"
    )
    result_count: Mapped[int] = mapped_column(
        Integer, default=0, comment="结果数量"
    )
    search_params: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="搜索参数"
    )
