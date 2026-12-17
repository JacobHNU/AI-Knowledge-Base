"""文档模块 Pydantic 数据模型（DTO / VO）—— 与 Java DTO/VO 一一对应。

包含文档、分类、标签、评论、审核、版本、分享、文件元数据、收藏等
全部数据校验和序列化模型。
"""
from .document import (
    DocumentCreateDTO,
    DocumentUpdateDTO,
    AutoSaveDTO,
    DocumentQueryDTO,
    DocumentVO,
    DocumentListVO,
    DocumentPageVO,
    AutoSaveHistoryVO,
    DocumentStatusUpdateDTO,
    DocumentMoveDTO,
    DocumentBatchDeleteDTO,
)
from .category import (
    CategoryCreateDTO,
    CategoryUpdateDTO,
    CategoryVO,
    CategoryTree,
    CategoryQueryDTO,
)
from .tag import (
    TagCreateDTO,
    TagUpdateDTO,
    TagVO,
    TagQueryDTO,
    TagBatchAssignDTO,
)
from .comment import (
    CommentCreateDTO,
    CommentQueryDTO,
    CommentVO,
    CommentPageVO,
    CommentStatusUpdateDTO,
)
from .review import (
    ReviewActionDTO,
    ReviewSubmitDTO,
    ReviewQueryDTO,
    DocumentReviewVO,
    ReviewPageVO,
)
from .version import (
    DocumentVersionRestoreDTO,
    DocumentVersionVO,
    VersionCompareVO,
    VersionQueryDTO,
)
from .share import (
    ShareCreateDTO,
    ShareAccessDTO,
    ShareVO,
    ShareQueryDTO,
    SharePageVO,
)
from .file import (
    FileUploadResponse,
    FileMetadataVO,
    FileMetadataQueryDTO,
    FilePageVO,
)
from .favorite import (
    FavoriteDTO,
    UserFavoriteVO,
    FavoriteQueryDTO,
    FavoritePageVO,
)

__all__ = [
    "DocumentCreateDTO",
    "DocumentUpdateDTO",
    "AutoSaveDTO",
    "DocumentQueryDTO",
    "DocumentVO",
    "DocumentListVO",
    "DocumentPageVO",
    "AutoSaveHistoryVO",
    "DocumentStatusUpdateDTO",
    "DocumentMoveDTO",
    "DocumentBatchDeleteDTO",
    "CategoryCreateDTO",
    "CategoryUpdateDTO",
    "CategoryVO",
    "CategoryTree",
    "CategoryQueryDTO",
    "TagCreateDTO",
    "TagUpdateDTO",
    "TagVO",
    "TagQueryDTO",
    "TagBatchAssignDTO",
    "CommentCreateDTO",
    "CommentQueryDTO",
    "CommentVO",
    "CommentPageVO",
    "CommentStatusUpdateDTO",
    "ReviewActionDTO",
    "ReviewSubmitDTO",
    "ReviewQueryDTO",
    "DocumentReviewVO",
    "ReviewPageVO",
    "DocumentVersionRestoreDTO",
    "DocumentVersionVO",
    "VersionCompareVO",
    "VersionQueryDTO",
    "ShareCreateDTO",
    "ShareAccessDTO",
    "ShareVO",
    "ShareQueryDTO",
    "SharePageVO",
    "FileUploadResponse",
    "FileMetadataVO",
    "FileMetadataQueryDTO",
    "FilePageVO",
    "FavoriteDTO",
    "UserFavoriteVO",
    "FavoriteQueryDTO",
    "FavoritePageVO",
]
