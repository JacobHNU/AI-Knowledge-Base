"""审核 DTO 和 VO —— 与 Java DocumentReviewController 请求/响应对象完全对应。

包含审核动作、提交、查询的 DTO，以及审核记录详情、分页等 VO。
字段名使用 camelCase，与 Java Jackson 序列化一致。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ReviewActionDTO(BaseModel):
    """审核动作请求 DTO —— 对应 Java ReviewActionDTO。

    用于执行审核通过或驳回操作。
    """

    document_id: int = Field(..., ge=1, description="被审核的文档 ID")
    review_result: int = Field(..., ge=1, le=2, description="审核结果: 1=已通过, 2=已驳回")
    review_comment: Optional[str] = Field(default=None, description="审核意见/备注")
    review_level: int = Field(default=1, ge=1, le=3, description="审核级别: 1=初级, 2=中级, 3=终审")


class ReviewSubmitDTO(BaseModel):
    """提交审核的请求 DTO —— 对应 Java ReviewSubmitDTO。

    将文档提交至审核流程，可指定审核者或系统自动分配。
    """

    document_id: int = Field(..., ge=1, description="待审核的文档 ID")
    reviewer_ids: Optional[list[int]] = Field(default=None, description="指定审核者用户 ID 列表")
    review_level: int = Field(default=1, ge=1, le=3, description="审核级别")
    comment: Optional[str] = Field(default=None, max_length=500, description="提交备注")


class ReviewQueryDTO(BaseModel):
    """审核记录查询 DTO —— 对应 Java ReviewQueryDTO。

    支持按文档、审核者、结果和级别等条件组合查询。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    document_id: Optional[int] = Field(default=None, ge=1, description="按文档 ID 筛选")
    reviewer_id: Optional[int] = Field(default=None, ge=1, description="按审核者 ID 筛选")
    review_result: Optional[int] = Field(default=None, ge=0, le=2, description="按审核结果筛选: 0=待审核, 1=通过, 2=驳回")
    review_level: Optional[int] = Field(default=None, ge=1, le=3, description="按审核级别筛选: 1=初级, 2=中级, 3=终审")
    sort_field: Optional[str] = Field(default="created_at", description="排序字段")
    sort_order: Optional[str] = Field(default="desc", description="排序方向: asc / desc")
    keyword: Optional[str] = Field(default=None, description="关键词搜索（文档标题）")
    authorId: Optional[int] = Field(default=None, description="按文档作者 ID 筛选")


class DocumentReviewVO(BaseModel):
    """审核记录响应 VO —— 对应 Java DocumentReviewVO (camelCase)。

    表示一条完整的审核记录，字段名与 Java Jackson 序列化完全一致。
    """

    model_config = {"from_attributes": True, "populate_by_name": True}

    id: int
    documentId: int
    documentTitle: Optional[str] = None
    authorId: Optional[int] = None
    authorName: Optional[str] = None
    reviewerId: Optional[int] = None
    reviewerName: Optional[str] = None
    reviewResult: Optional[int] = None
    reviewComment: Optional[str] = None
    beforeStatus: Optional[int] = None
    reviewedAt: Optional[datetime] = None
    reviewRound: Optional[int] = None
    reviewLevel: Optional[int] = None
    createdAt: Optional[datetime] = None
    categoryId: Optional[int] = None
    categoryName: Optional[str] = None


class ReviewPageVO(BaseModel):
    """审核分页响应 VO —— 对应 Java ReviewPageVO。"""

    records: list[DocumentReviewVO] = Field(default_factory=list, description="当前页的审核记录列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")
