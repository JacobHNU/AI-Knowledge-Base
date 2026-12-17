"""文档 DTO 和 VO —— 与 Java DocumentController 请求/响应对象完全对应。

包含文档创建、更新、查询的 DTO（数据传输对象），
以及文档详情、列表、分页等 VO（视图对象）。
"""

from datetime import datetime
from typing import Optional, Union, List, Any

from pydantic import BaseModel, Field, field_validator


# ──────────────────────────────────────────────
#  文档 DTO（请求体）
# ──────────────────────────────────────────────


class DocumentCreateDTO(BaseModel):
    """创建文档的请求 DTO —— 对应 Java DocumentCreateDTO。

    包含文档的基本信息、分类、标签、文件路径、内容等创建所需字段。
    """

    title: str = Field(..., min_length=1, max_length=500, description="文档标题")
    content: str = Field(default="", description="Markdown 内容")
    summary: Optional[str] = Field(default=None, max_length=2000, description="文档摘要")
    content_id: Optional[str] = Field(default=None, max_length=64, description="MongoDB 内容 _id 引用")
    content_length: int = Field(default=0, description="内容字符长度")
    is_public: int = Field(default=0, ge=0, le=1, description="0=私有, 1=公开")
    status: int = Field(default=0, ge=0, le=2, description="0=草稿, 1=已发布, 2=已归档")
    document_type: int = Field(default=1, ge=1, le=2, description="1=文章, 2=文件")
    file_path: Optional[str] = Field(default=None, max_length=500, description="文件存储路径")
    file_size: Optional[int] = Field(default=None, ge=0, description="文件大小（字节）")
    file_extension: Optional[str] = Field(default=None, max_length=20, description="文件扩展名")
    mime_type: Optional[str] = Field(default=None, max_length=100, description="MIME 类型")
    category_id: Optional[int] = Field(default=None, ge=1, description="所属分类 ID")
    team_id: Optional[int] = Field(default=None, ge=1, description="所属团队 ID")
    tags: Optional[str] = Field(default=None, max_length=500, description="逗号分隔的标签名称")
    is_top: int = Field(default=0, ge=0, le=1, description="是否置顶: 0=否, 1=是")
    is_recommend: int = Field(default=0, ge=0, le=1, description="是否推荐: 0=否, 1=是")
    author_id: Optional[int] = Field(default=None, ge=1, description="作者用户 ID")
    author_name: Optional[str] = Field(default=None, max_length=50, description="作者用户名")
    cover_image: Optional[str] = Field(default=None, max_length=500, description="封面图片 URL")
    source: Optional[int] = Field(default=None, description="来源: 0=原创, 1=转载")
    source_url: Optional[str] = Field(default=None, max_length=500, description="来源 URL")
    allow_comment: int = Field(default=1, ge=0, le=1, description="是否允许评论: 0=否, 1=是")
    sort: int = Field(default=0, ge=0, description="排序权重")
    remark: Optional[str] = Field(default=None, description="备注")


class DocumentUpdateDTO(BaseModel):
    """更新文档的请求 DTO —— 对应 Java DocumentDTO（更新场景）。

    所有字段均为可选，仅更新提交的非 None 字段。
    id 字段在 PUT /documents（无路径参数）时从请求体传入。
    通过 populate_by_name 同时接受 camelCase 和 snake_case 字段名。
    """

    model_config = {"populate_by_name": True, "from_attributes": True}

    id: Optional[int] = Field(default=None, description="文档 ID（PUT /documents 时从请求体传入）")
    title: Optional[str] = Field(default=None, min_length=1, max_length=500, description="文档标题")
    content: Optional[str] = Field(default=None, description="Markdown 内容")
    summary: Optional[str] = Field(default=None, max_length=2000, description="文档摘要")
    is_public: Optional[int] = Field(default=None, ge=0, le=1, alias="isPublic", description="是否公开")
    status: Optional[int] = Field(default=None, description="文档状态")
    category_id: Optional[int] = Field(default=None, alias="categoryId", description="所属分类 ID")
    team_id: Optional[int] = Field(default=None, alias="teamId", description="所属团队 ID")
    tags: Optional[str] = Field(default=None, max_length=500, description="逗号分隔的标签名称")
    is_top: Optional[int] = Field(default=None, ge=0, le=1, alias="isTop", description="是否置顶")
    is_recommend: Optional[int] = Field(default=None, ge=0, le=1, alias="isRecommend", description="是否推荐")
    cover_image: Optional[str] = Field(default=None, max_length=500, alias="coverImage", description="封面图片 URL")
    source: Optional[int] = Field(default=None, description="来源: 0=原创, 1=转载")
    source_url: Optional[str] = Field(default=None, max_length=500, alias="sourceUrl", description="来源 URL")
    allow_comment: Optional[int] = Field(default=None, ge=0, le=1, alias="allowComment", description="是否允许评论")
    sort: Optional[int] = Field(default=None, ge=0, description="排序权重")
    remark: Optional[str] = Field(default=None, description="备注")
    content_length: Optional[int] = Field(default=None, alias="contentLength", description="内容字符长度")
    file_size: Optional[int] = Field(default=None, alias="fileSize", description="文件大小（字节）")
    publish_time: Optional[str] = Field(default=None, alias="publishTime", description="发布时间")
    document_type: Optional[int] = Field(default=None, alias="documentType", description="文档类型")

    @field_validator("tags", mode="before")
    @classmethod
    def tags_to_string(cls, v: Any) -> Optional[str]:
        """前端可能发送数组格式的标签，转为逗号分隔字符串。"""
        if v is None:
            return None
        if isinstance(v, list):
            return ",".join(str(t) for t in v if t)
        return str(v)

    @field_validator("status", mode="before")
    @classmethod
    def status_to_int(cls, v: Any) -> Optional[int]:
        """前端可能发送字符串状态（如 'draft'），转为整数。"""
        if v is None:
            return None
        if isinstance(v, str):
            status_map = {"draft": 0, "pending_review": 1, "published": 1, "archived": 2}
            return status_map.get(v.lower(), 0)
        return int(v)


class AutoSaveDTO(BaseModel):
    """自动保存的请求 DTO —— 对应 Java AutoSaveDTO。

    前端编辑器定期自动或手动触发保存，将当前编辑状态发送至服务端。
    若传入了 id 则更新已有文档，否则创建新草稿。
    """

    id: Optional[int] = Field(default=None, description="文档ID（更新时传入，创建时留空）")
    title: Optional[str] = Field(default=None, max_length=200, description="文档标题快照")
    content: Optional[str] = Field(default=None, description="完整的 Markdown 内容快照")
    summary: Optional[str] = Field(default=None, max_length=500, description="文档摘要")
    categoryId: Optional[int] = Field(default=None, description="分类ID")
    teamId: Optional[int] = Field(default=None, description="团队空间ID")
    tags: Optional[str] = Field(default=None, max_length=200, description="标签（逗号分隔）")


class DocumentQueryDTO(BaseModel):
    """文档列表查询的请求 DTO —— 对应 Java DocumentQueryDTO。

    支持多维度组合筛选和关键词搜索。
    """

    current: int = Field(default=1, ge=1, description="页码，从 1 开始")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    title: Optional[str] = Field(default=None, max_length=500, description="按标题模糊匹配")
    status: Optional[int] = Field(default=None, description="文档状态筛选（0=草稿, 1=已发布, 2=已归档, 3=回收站等）")
    document_type: Optional[int] = Field(default=None, ge=1, le=2, description="文档类型筛选")
    category_id: Optional[int] = Field(default=None, ge=1, description="分类 ID 筛选")
    team_id: Optional[int] = Field(default=None, ge=1, description="团队 ID 筛选")
    author_id: Optional[int] = Field(default=None, ge=1, description="作者 ID 筛选")
    is_public: Optional[int] = Field(default=None, ge=0, le=1, description="是否公开筛选")
    is_top: Optional[int] = Field(default=None, ge=0, le=1, description="是否置顶筛选")
    is_recommend: Optional[int] = Field(default=None, ge=0, le=1, description="是否推荐筛选")
    tags: Optional[str] = Field(default=None, max_length=500, description="逗号分隔的标签筛选")
    keyword: Optional[str] = Field(default=None, max_length=200, description="标题+摘要全文搜索关键词")
    sort_field: Optional[str] = Field(default="updated_at", description="排序字段名")
    sort_order: Optional[str] = Field(default="desc", description="排序方向: asc / desc")
    start_time: Optional[datetime] = Field(default=None, description="创建时间范围起始")
    end_time: Optional[datetime] = Field(default=None, description="创建时间范围结束")

    class Config:
        from_attributes = True


# ──────────────────────────────────────────────
#  文档 VO（响应体）
# ──────────────────────────────────────────────


class DocumentVO(BaseModel):
    """文档详情响应 VO —— 对应 Java DocumentVO。

    包含文档的完整信息以及当前用户的点赞/收藏状态。
    """

    id: int
    title: str
    summary: Optional[str] = None
    content: Optional[str] = Field(default=None, description="Markdown 正文（从 MongoDB 加载）")
    content_id: Optional[str] = None
    content_length: int = 0
    is_public: int = 0
    status: int = 0
    document_type: int = 1
    file_path: Optional[str] = None
    file_size: Optional[int] = None
    file_extension: Optional[str] = None
    mime_type: Optional[str] = None
    category_id: Optional[int] = None
    category_name: Optional[str] = Field(default=None, description="解析后的分类名称")
    team_id: Optional[int] = None
    team_name: Optional[str] = Field(default=None, description="解析后的团队名称")
    tags: Optional[str] = None
    is_top: int = 0
    is_recommend: int = 0
    view_count: int = 0
    like_count: int = 0
    favorite_count: int = 0
    comment_count: int = 0
    publish_time: Optional[datetime] = None
    author_id: Optional[int] = None
    author_name: Optional[str] = None
    cover_image: Optional[str] = None
    source: Optional[int] = None
    source_url: Optional[str] = None
    allow_comment: int = 1
    sort: int = 0
    remark: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    create_by: Optional[int] = None
    update_by: Optional[int] = None

    # 计算字段（从其他服务查询）
    is_liked: Optional[bool] = Field(default=None, description="当前用户是否已点赞")
    is_favorited: Optional[bool] = Field(default=None, description="当前用户是否已收藏")

    class Config:
        from_attributes = True


class DocumentListVO(BaseModel):
    """文档列表轻量化响应 VO —— 对应 Java DocumentListVO。

    用于列表页展示，仅包含必要字段以提升传输效率。
    """

    id: int
    title: str
    summary: Optional[str] = None
    status: int = 0
    document_type: int = 1
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    tags: Optional[str] = None
    is_top: int = 0
    is_recommend: int = 0
    view_count: int = 0
    like_count: int = 0
    favorite_count: int = 0
    comment_count: int = 0
    publish_time: Optional[datetime] = None
    author_id: Optional[int] = None
    author_name: Optional[str] = None
    cover_image: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class DocumentPageVO(BaseModel):
    """文档分页响应 VO —— 对应 Java DocumentPageVO。"""

    records: list[DocumentListVO] = Field(default_factory=list, description="当前页的文档列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")


class AutoSaveHistoryVO(BaseModel):
    """自动保存历史响应 VO —— 对应 Java AutoSaveHistoryVO。

    表示一条自动保存快照记录，用于前端编辑器恢复之前的编辑状态。
    """

    id: str = Field(..., description="MongoDB _id 的字符串形式")
    document_id: int
    title: str
    content: Optional[str] = None
    content_preview: Optional[str] = None
    content_length: int = 0
    author_id: Optional[int] = None
    saved_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class DocumentStatusUpdateDTO(BaseModel):
    """批量状态更新 DTO —— 对应 Java DocumentStatusUpdateDTO。

    用于批量发布或归档文档。
    """

    document_ids: list[int] = Field(..., min_length=1, description="要操作的文件 ID 列表")
    status: int = Field(..., ge=0, le=2, description="目标状态: 0=草稿, 1=已发布, 2=已归档")


class DocumentMoveDTO(BaseModel):
    """文档移动 DTO —— 对应 Java DocumentMoveDTO。

    将某个文档移动到另一个分类下。
    """

    document_id: int = Field(..., ge=1, description="文档 ID")
    target_category_id: int = Field(..., ge=1, description="目标分类 ID")


class DocumentBatchDeleteDTO(BaseModel):
    """文档批量删除 DTO —— 对应 Java DocumentBatchDeleteDTO。"""

    document_ids: list[int] = Field(..., min_length=1, description="要删除的文档 ID 列表")
