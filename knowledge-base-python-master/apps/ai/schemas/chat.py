"""AI聊天请求/响应数据结构 - ChatRequest、ChatResponse、StreamChunk。

定义了AI聊天接口的请求参数和响应格式，包括普通（非流式）和SSE流式两种模式。
"""

from typing import Optional
from pydantic import BaseModel, Field, model_validator


class ChatRequest(BaseModel):
    """AI对话补全请求参数。

    Attributes:
        message: 用户输入的消息内容，不能为空。
            （兼容前端: 也接受 content 字段，自动映射到 message）
        conversation_id: 对话ID，不传则自动创建新对话。
        model: 模型 key，默认为 qwen（实际模型名取后端配置，如 qwen-max），
            也可传 deepseek。注意不要传具体的模型名（如 qwen-max），
            否则在 Java 侧会被当作未知 key 拒绝。
        stream: 是否启用SSE流式返回，默认False。
        temperature: 采样温度（0.0-2.0），值越高输出越随机。
        max_tokens: 最大生成Token数，范围1-32768。
    """
    message: str = Field(default="", min_length=0, description="用户消息内容")
    content: Optional[str] = Field(default=None, alias="content", description="用户消息内容（兼容前端字段名）")
    conversation_id: Optional[int] = Field(None, alias="conversationId", description="对话ID，不传则创建新对话")
    model: str = Field("qwen", description="模型 key: qwen / deepseek（实际模型名由后端配置决定）")
    stream: bool = Field(False, description="是否使用SSE流式返回")
    temperature: float = Field(0.7, ge=0.0, le=2.0, description="采样温度(0.0-2.0)")
    max_tokens: int = Field(2048, ge=1, le=32768, description="最大生成Token数")
    systemPrompt: Optional[str] = Field(None, alias="systemPrompt", description="系统提示词")
    enableRag: bool = Field(
        False, alias="enableRag", description="是否启用知识库增强(RAG)；前端「知识库增强」开关"
    )
    enableKag: bool = Field(
        False, alias="enableKag", description="是否启用知识图谱增强(KAG)；前端「图谱推理」开关"
    )

    @model_validator(mode="after")
    def _normalize_message(self) -> "ChatRequest":
        """将 content 字段自动映射到 message，兼容前端不同字段名。"""
        if not self.message and self.content:
            object.__setattr__(self, "message", self.content)
        return self


class ChatResponse(BaseModel):
    """AI对话补全响应数据。

    Attributes:
        message: AI生成的回复内容（Markdown格式）。
        conversation_id: 所属对话ID。
        message_id: AI回复消息的数据库ID。
        model: 实际使用的模型名称。
        tokens: 本次请求消耗的总Token数（prompt + completion）。
    """
    message: str = Field(..., description="AI回复内容")
    conversation_id: int = Field(..., description="对话ID")
    message_id: int = Field(..., description="AI回复消息ID")
    model: str = Field(..., description="使用的模型名称")
    tokens: int = Field(0, description="消耗的总Token数")


class StreamChunk(BaseModel):
    """SSE流式响应的单个数据块。

    在流式模式下，服务端逐个推送数据块，前端拼接显示。
    最后一个数据块的 done=True 表示流式传输完成。

    Attributes:
        content: 当前块的文本增量（delta），最后一个块为空字符串。
        done: 是否已完成所有输出，True 表示流结束。
        conversation_id: 对话ID。
        message_id: AI回复的数据库消息ID（仅在done=True时填充）。
    """
    content: str = Field("", description="当前文本增量(delta)")
    done: bool = Field(False, description="是否已完成")
    conversation_id: Optional[int] = Field(None, description="对话ID")
    message_id: Optional[int] = Field(None, description="AI回复消息ID")
