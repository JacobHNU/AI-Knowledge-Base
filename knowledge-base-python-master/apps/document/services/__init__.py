"""文档模块服务层 - 全部业务逻辑实现。

包含文档核心操作、内容管理、分类、标签、评论、审核、
版本、分享、访问记录、点赞、收藏及文件管理等服务类。

TODO: LikeService is stubbed because kb_like table does not exist in DB yet.
      When the table is created, restore full functionality.
"""
from .document_service import DocumentService
from .document_content_service import DocumentContentService
from .category_service import CategoryService
from .tag_service import TagService
from .comment_service import CommentService
from .document_review_service import DocumentReviewService
from .document_version_service import DocumentVersionService
from .document_share_service import DocumentShareService
from .document_access_service import DocumentAccessService
from .like_service import LikeService  # TODO: kb_like table does not exist in DB yet - service is stubbed
from .user_favorite_service import UserFavoriteService
from .file_management_service import FileManagementService

__all__ = [
    "DocumentService",
    "DocumentContentService",
    "CategoryService",
    "TagService",
    "CommentService",
    "DocumentReviewService",
    "DocumentVersionService",
    "DocumentShareService",
    "DocumentAccessService",
    "LikeService",  # TODO: kb_like table does not exist in DB yet
    "UserFavoriteService",
    "FileManagementService",
]
