"""AI反馈数据结构 - FeedbackCreate、FeedbackVO。

定义了用户对AI回复进行评价反馈的请求和响应模型。
"""

from typing import Optional
from pydantic import BaseModel, Field


class FeedbackCreate(BaseModel):
    """创建反馈请求参数。

    Attributes:
        message_id: 被评价的消息ID。
        rating: 评分：1-5分，1分最差，5分最好（必填）。
        content: 反馈文本内容（可选，最大500字符）。
        feedback_type: 反馈类型：helpful（有帮助）/ not_helpful（无帮助）/ harmful（有害）/ accuracy（准确性问题）/ completeness（完整性问题）。
    """
    message_id: Optional[int] = Field(None, description="消息ID（可选）")
    rating: int = Field(..., ge=1, le=5, description="评分(1-5)")
    content: Optional[str] = Field(None, max_length=500, description="反馈文本内容")
    feedback_type: Optional[str] = Field(None, description="反馈类型: helpful/not_helpful/harmful/accuracy/completeness")


class FeedbackVO(BaseModel):
    """反馈展示对象（View Object）。

    Attributes:
        id: 反馈记录ID。
        message_id: 被评价的消息ID。
        user_id: 提交反馈的用户ID。
        rating: 评分(1-5)。
        content: 反馈文本内容。
        feedback_type: 反馈类型。
        created_at: 创建时间。
    """
    id: int
    message_id: int
    user_id: int
    rating: int
    content: Optional[str] = None
    feedback_type: Optional[str] = None
    created_at: Optional[str] = None

    model_config = {"from_attributes": True}


class FeedbackListQuery(BaseModel):
    """反馈列表查询参数。

    Attributes:
        current: 当前页码，从1开始。
        size: 每页条数。
        rating: 按评分筛选（可选）。
        feedback_type: 按反馈类型筛选（可选）。
    """
    current: int = Field(1, ge=1, description="当前页码")
    size: int = Field(10, ge=1, le=100, description="每页条数")
    rating: Optional[int] = Field(None, ge=1, le=5, description="按评分筛选")
    feedback_type: Optional[str] = Field(None, description="按反馈类型筛选")
