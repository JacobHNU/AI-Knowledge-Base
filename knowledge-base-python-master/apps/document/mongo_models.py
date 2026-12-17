"""MongoDB 文档模型（基于 Pydantic） —— 与 Java Spring Data MongoDB 实体对应。

这些模型表示存储在 `knowledge_base` MongoDB 数据库中的文档集合。
通过 motor 异步驱动读写，用于存储文档正文内容和自动保存历史。
"""

from datetime import datetime
from typing import Optional

from bson import ObjectId
from pydantic import BaseModel, Field


class PyObjectId(ObjectId):
    """Pydantic 兼容的 MongoDB ObjectId 类型。

    用于定义 Pydantic 模型中的 _id 字段，自动实现 ObjectId 与字符串之间的序列化/反序列化。
    """

    @classmethod
    def __get_validators__(cls):
        """返回 ObjectId 验证器生成器。"""
        yield cls.validate

    @classmethod
    def validate(cls, v, info=None):
        """验证并转换 ObjectId 值。

        Args:
            v: 待验证的值（字符串或 ObjectId）
            info: Pydantic 验证上下文

        Returns:
            ObjectId 实例

        Raises:
            ValueError: 如果无法解析为有效的 ObjectId
        """
        if not ObjectId.is_valid(v):
            raise ValueError(f"无法解析为有效的 ObjectId: {v}")
        return ObjectId(v)

    @classmethod
    def __get_pydantic_json_schema__(cls, _schema_generator):
        """生成 JSON Schema 定义 —— ObjectId 序列化为字符串。"""
        return {"type": "string"}


class DocumentContent(BaseModel):
    """文档正文内容 —— 存储在 MongoDB 的 document_content 集合中。

    匹配 Java DocumentContent (Spring Data MongoDB)。
    每个文档在 MySQL 中有一条 kb_document 记录，
    与之对应在 MongoDB 中有且仅有一条 document_content 记录。

    Attributes:
        id: MongoDB 自动生成的 _id
        document_id: MySQL kb_document.id 的反向引用
        content: Markdown 格式的文档正文
        content_length: 正文字符数
        content_summary: AI 生成或手动编写的摘要
        version: 内容版本号（每次更新递增）
        deleted: 软删除标记（0=有效, 1=已删除）
    """

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    document_id: int = Field(..., description="MySQL kb_document.id 的反向引用")
    content: str = Field(default="", description="Markdown 格式的文档正文内容")
    content_length: int = Field(default=0, description="正文内容的字符长度")
    content_summary: Optional[str] = Field(
        default=None, description="AI 生成或手动编写的摘要"
    )
    version: int = Field(default=1, description="内容版本号（每次更新递增）")
    deleted: int = Field(default=0, description="软删除标记: 0=有效, 1=已删除")

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

    def to_mongo_dict(self, exclude_id: bool = False) -> dict:
        """转换为 MongoDB 写入操作所需的字典格式（排除 _id 和 None 值）。

        Args:
            exclude_id: 是否在字典中排除 _id 字段（插入新记录时为 True）

        Returns:
            不含 None 值的 Mongo 字典
        """
        d = self.model_dump(by_alias=True, exclude_none=True)
        if exclude_id and "_id" in d:
            del d["_id"]
        return d


class AutoSaveHistory(BaseModel):
    """自动保存历史 —— 存储在 MongoDB 的 auto_save_history 集合中。

    匹配 Java AutoSaveHistory (Spring Data MongoDB)。
    每次前端编辑器自动保存时，将当前内容和标题快照存入此集合，
    供后续恢复使用。

    Attributes:
        id: MongoDB 自动生成的 _id
        document_id: MySQL kb_document.id 的反向引用
        title: 自动保存时的文档标题
        content: 完整的 Markdown 内容快照
        content_preview: 正文前 200 字符预览
        content_length: 正文字符长度
        author_id: 触发自动保存的用户 ID
        saved_at: 自动保存时间戳
        deleted: 软删除标记
    """

    id: Optional[PyObjectId] = Field(default=None, alias="_id")
    document_id: int = Field(..., description="MySQL kb_document.id 的反向引用")
    title: str = Field(..., description="自动保存时的文档标题")
    content: str = Field(default="", description="完整的 Markdown 内容快照")
    content_preview: Optional[str] = Field(
        default=None, max_length=200, description="正文前 200 字符的预览"
    )
    content_length: int = Field(default=0, description="正文内容的字符长度")
    author_id: Optional[int] = Field(default=None, description="触发自动保存的用户 ID")
    saved_at: Optional[datetime] = Field(
        default_factory=datetime.utcnow, description="自动保存的时间戳"
    )
    deleted: int = Field(default=0, description="软删除标记: 0=有效, 1=已删除")

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

    def to_mongo_dict(self, exclude_id: bool = False) -> dict:
        """转换为 MongoDB 写入操作所需的字典格式（排除 _id 和 None 值）。

        Args:
            exclude_id: 是否在字典中排除 _id 字段

        Returns:
            不含 None 值的 Mongo 字典
        """
        d = self.model_dump(by_alias=True, exclude_none=True)
        if exclude_id and "_id" in d:
            del d["_id"]
        return d
