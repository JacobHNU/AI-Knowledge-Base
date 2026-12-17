"""文档访问记录 DTO 和 VO —— 与 Java DocumentAccessController 请求/响应对象完全对应。"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class DocumentAccessVO(BaseModel):
    """文档访问记录响应 VO —— 匹配 Java DocumentAccessVO。

    对应 SQL:
        SELECT da.*, d.summary, d.category_id, c.category_name, d.author_name, d.status
        FROM kb_document_access da
        LEFT JOIN kb_document d ON da.document_id = d.id
        LEFT JOIN kb_category c ON d.category_id = c.id
    """

    id: str = Field(..., description="访问记录ID（BigInteger → string）")
    userId: str = Field(..., description="用户ID（BigInteger → string）")
    documentId: str = Field(..., description="文档ID（BigInteger → string）")
    documentTitle: Optional[str] = Field(default=None, description="文档标题")
    summary: Optional[str] = Field(default=None, description="文档摘要")
    categoryName: Optional[str] = Field(default=None, description="分类名称")
    authorName: Optional[str] = Field(default=None, description="作者名称")
    accessTime: Optional[str] = Field(default=None, description="访问时间（ISO 格式字符串）")
    status: Optional[int] = Field(default=None, description="文档状态：0=草稿，1=已发布，2=已归档")
