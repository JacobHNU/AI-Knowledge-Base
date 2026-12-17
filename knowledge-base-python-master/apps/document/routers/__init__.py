"""文档模块路由导出。

包含文档 CRUD、分类、标签、评论、审核、版本、分享、收藏、
文件管理、访问记录等全部子模块的路由注册。
"""
from .document_router import router as document_router
from .category_router import router as category_router
from .tag_router import router as tag_router
from .comment_router import router as comment_router
from .review_router import router as review_router
from .version_router import router as version_router
from .share_router import router as share_router
from .favorite_router import router as favorite_router
from .file_management_router import router as file_management_router
from .access_router import router as access_router

__all__ = [
    "document_router",
    "category_router",
    "tag_router",
    "comment_router",
    "review_router",
    "version_router",
    "share_router",
    "favorite_router",
    "file_management_router",
    "access_router",
]
