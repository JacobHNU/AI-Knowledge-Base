"""搜索模块 Pydantic 数据模型 —— 与 Java SearchRequest/SearchResultItem 等 VO 对应。

包含全文搜索请求、搜索结果条目、搜索建议和热门搜索等数据模型。
"""
from .search import (
    SearchRequest,
    SearchResultItem,
    SearchSuggestVO,
    HotSearchVO,
)

__all__ = [
    "SearchRequest",
    "SearchResultItem",
    "SearchSuggestVO",
    "HotSearchVO",
]
