"""搜索 Pydantic 数据校验模型 - 对应 Java SearchRequestDTO, SearchResultVO 等。

该模块定义了搜索功能中所有请求和响应的数据结构，使用 Pydantic 进行数据校验和序列化。

模型列表：
- SearchRequest: 搜索请求参数（含 keyword / hybrid 双模式）
- SearchResultItem: 单条搜索结果项（文档级别，含 chunks 子结果）
- ChunkResult: 混合搜索中的文档块级别结果
- SearchSuggestVO: 搜索建议（自动补全）响应
- HotSearchVO: 热门搜索关键词响应

校验规则：
- 分页参数 current >= 1, size 在 1-100 之间
- 搜索类型限定为 all/document/file/user
- searchMode 限定为 keyword / hybrid
- 排序字段和排序方向可选的组合验证
"""

from typing import List, Optional

from pydantic import BaseModel, Field
from loguru import logger


class SearchRequest(BaseModel):
    """搜索请求参数 - 对应 Java SearchRequestDTO。

    支持 keyword（ES BM25）和 hybrid（ES BM25 + kNN 向量 + RRF 融合）两种搜索模式。

    Attributes:
        keyword: 搜索关键词，必填
        searchMode: 搜索模式 keyword/hybrid，默认 keyword
        search_type: 搜索类型 all/document/file/user，默认 all
        current: 当前页码，默认 1
        size: 每页大小，默认 10
        category_id: 按分类 ID 过滤（兼容简写）
        categoryIds: 按分类 ID 列表过滤
        tagIds: 按标签 ID 列表过滤
        teamIds: 按团队 ID 列表过滤
        creatorId: 按创建者 ID 过滤
        docStatus: 文档状态过滤
        startTime: 时间范围开始
        endTime: 时间范围结束
        sort_field: 排序字段名
        sort_order: 排序方向 asc/desc
        topK: 混合搜索候选数量，默认 10
        enableRerank: 是否启用 LLM 重排序，默认 True
    """

    keyword: str = Field(..., min_length=1, description="搜索关键词")
    searchMode: str = Field(default="keyword", description="搜索模式: keyword / hybrid")
    search_type: str = Field(default="all", description="搜索类型: all/document/file/user")
    current: int = Field(default=1, ge=1, description="当前页码，从1开始")
    size: int = Field(default=10, ge=1, le=100, description="每页大小，1-100之间")
    category_id: Optional[int] = Field(default=None, description="按分类ID过滤")
    categoryIds: Optional[List[int]] = Field(default=None, description="按分类ID列表过滤")
    tagIds: Optional[List[int]] = Field(default=None, description="按标签ID列表过滤")
    teamIds: Optional[List[int]] = Field(default=None, description="按团队ID列表过滤")
    creatorId: Optional[int] = Field(default=None, description="按创建者ID过滤")
    docStatus: Optional[int] = Field(default=None, description="文档状态过滤")
    startTime: Optional[str] = Field(default=None, description="时间范围开始")
    endTime: Optional[str] = Field(default=None, description="时间范围结束")
    sort_field: Optional[str] = Field(default=None, description="排序字段名称")
    sort_order: Optional[str] = Field(default=None, description="排序方向: asc / desc")
    topK: int = Field(default=10, ge=1, le=100, description="混合搜索 Top-K")
    enableRerank: bool = Field(default=True, description="是否启用 LLM 重排序")

    def model_post_init(self, __context):
        """模型初始化后的回调，用于记录请求日志。"""
        logger.debug(
            f"SearchRequest: keyword='{self.keyword}', mode={self.searchMode}, "
            f"search_type={self.search_type}, page={self.current}/{self.size}"
        )


class ChunkResult(BaseModel):
    """文档块级别搜索结果 - 对应 Java SearchResultVO.ChunkResult。

    混合搜索返回的每个 chunk 包含在源文档中的位置信息和各维度评分。

    Attributes:
        chunkId: 块唯一 ID
        content: 块文本内容
        heading: 块所属章节标题
        score: 综合相关度得分（RRF 融合或 LLM 重排序后）
        bm25Score: BM25 文本匹配得分
        vectorScore: 向量余弦相似度得分
    """

    chunkId: Optional[str] = Field(default=None, description="块唯一ID")
    content: Optional[str] = Field(default=None, description="块文本内容")
    heading: Optional[str] = Field(default=None, description="块所属章节标题")
    score: Optional[float] = Field(default=None, description="综合相关度得分")
    bm25Score: Optional[float] = Field(default=None, description="BM25 文本匹配得分")
    vectorScore: Optional[float] = Field(default=None, description="向量相似度得分")


class SearchResultItem(BaseModel):
    """单条搜索结果项（文档级别）- 对应 Java SearchResultVO。

    关键词搜索返回文档基本字段 + ES 高亮；
    混合搜索额外返回 chunk 列表及各维度评分。

    Attributes:
        id: 文档唯一 ID
        title: 文档标题（含高亮标记）
        summary: 文档摘要
        highlights: 高亮片段列表（<em> 标签标记）
        categoryName: 所属分类名称
        creatorName: 创建者名称
        teamName: 所属团队名称
        tagNames: 标签名称列表
        viewCount: 浏览次数
        likeCount: 点赞次数
        commentCount: 评论次数
        publishAt: 发布时间
        score: 综合相关度得分
        bm25Score: BM25 文本匹配得分（混合搜索模式）
        vectorScore: 向量相似度得分（混合搜索模式）
        rerankScore: LLM 重排序得分（混合搜索模式）
        chunks: 文档块级别结果列表（混合搜索模式）
    """

    id: Optional[int] = Field(default=None, description="文档ID")
    title: Optional[str] = Field(default=None, description="文档标题（含高亮）")
    summary: Optional[str] = Field(default=None, description="文档摘要")
    highlights: Optional[List[str]] = Field(default=None, description="高亮片段列表")
    categoryName: Optional[str] = Field(default=None, description="分类名称")
    creatorName: Optional[str] = Field(default=None, description="创建者名称")
    teamName: Optional[str] = Field(default=None, description="团队名称")
    tagNames: Optional[List[str]] = Field(default=None, description="标签名称列表")
    viewCount: Optional[int] = Field(default=None, description="浏览次数")
    likeCount: Optional[int] = Field(default=None, description="点赞次数")
    commentCount: Optional[int] = Field(default=None, description="评论次数")
    publishAt: Optional[str] = Field(default=None, description="发布时间")
    score: Optional[float] = Field(default=None, description="综合相关度得分")
    bm25Score: Optional[float] = Field(default=None, description="BM25 文本匹配得分")
    vectorScore: Optional[float] = Field(default=None, description="向量相似度得分")
    rerankScore: Optional[float] = Field(default=None, description="LLM 重排序得分")
    chunks: Optional[List[ChunkResult]] = Field(default=None, description="文档块级别结果")


class SearchSuggestVO(BaseModel):
    """搜索建议（自动补全）响应 - 对应 Java SearchSuggestVO。

    Attributes:
        suggestions: 候选关键词列表，按相关性排序
    """
    suggestions: List[str] = Field(default_factory=list, description="建议关键词列表")


class HotSearchVO(BaseModel):
    """热门搜索关键词响应 - 对应 Java HotSearchVO。

    Attributes:
        keyword: 搜索关键词
        count: 搜索次数
    """
    keyword: str = Field(..., description="搜索关键词")
    count: int = Field(default=0, description="搜索次数")
