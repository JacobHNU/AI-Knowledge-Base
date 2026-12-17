"""AI对话管理数据结构 - ConversationVO、MessageVO、ConversationCreate、ConversationUpdate。

定义了对话的展示对象（VO）、创建请求和修改请求等数据模型。
"""

from typing import Optional, List
from pydantic import BaseModel, Field


class MessageVO(BaseModel):
    """消息展示对象（View Object）。

    用于API返回的单条消息数据，从 Message 数据库实体转换而来。

    Attributes:
        id: 消息ID。
        role: 消息角色：user（用户）/ assistant（AI助手）/ system（系统）。
        content: 消息内容（Markdown格式）。
        tokens: 消息消耗的Token数。
        model: 生成此消息的模型名称。
        created_at: 消息创建时间（ISO格式字符串）。
    """
    id: int
    role: str
    content: str
    tokens: Optional[int] = 0
    model: Optional[str] = None
    created_at: Optional[str] = None

    model_config = {"from_attributes": True}


class ConversationVO(BaseModel):
    """对话展示对象（View Object）。

    匹配 Java ConversationVO 字段名和类型。

    Attributes:
        id: 对话ID。
        title: 对话标题。
        model: 模型名称（Java: model）。
        tokensUsed: 累计Token消耗量。
        messageCount: 消息总数。
        status: 状态：0=进行中，1=已结束。
        updatedAt: 最后更新时间。
        createdAt: 创建时间。
        messages: 消息列表（仅查询详情时返回）。
    """
    id: int
    title: str
    model: str = "qwen-turbo"
    tokensUsed: int = 0
    messageCount: int = 0
    status: int = 0
    updatedAt: Optional[str] = None
    createdAt: Optional[str] = None
    messages: Optional[List[MessageVO]] = None

    model_config = {"from_attributes": True}


class ConversationCreate(BaseModel):
    """创建对话请求参数。

    Attributes:
        title: 对话标题，默认为"新对话"，最大200字符。
        model_type: 模型类型：qwen（通义千问）或 deepseek（DeepSeek）。
        systemPrompt: 系统提示词。
    """
    title: str = Field("新对话", min_length=1, max_length=200, description="对话标题")
    model_type: str = Field("qwen", description="模型类型: qwen/deepseek")
    systemPrompt: Optional[str] = Field(None, description="系统提示词")


class ConversationUpdate(BaseModel):
    """更新对话请求参数。

    Attributes:
        title: 新的对话标题，必填，1-200字符。
    """
    title: str = Field(..., min_length=1, max_length=200, description="新的对话标题")


class ConversationTitleUpdate(BaseModel):
    """仅更新对话标题的请求参数（用于 PUT /conversations/{id}/title 接口）。

    Attributes:
        title: 新的对话标题。
    """
    title: str = Field(..., min_length=1, max_length=200, description="新的对话标题")
