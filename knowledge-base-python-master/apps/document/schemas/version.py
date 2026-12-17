"""文档版本 DTO 和 VO —— 与 Java DocumentVersionController 请求/响应对象完全对应。

包含版本恢复的 DTO，以及版本详情、版本对比、版本查询等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class DocumentVersionRestoreDTO(BaseModel):
    """版本恢复的请求 DTO —— 对应 Java DocumentVersionRestoreDTO。

    用于将文档回滚到某个历史版本。
    """

    version_id: int = Field(..., ge=1, description="要恢复到的版本记录 ID")
    document_id: int = Field(..., ge=1, description="目标文档 ID")
    create_new_version: bool = Field(
        default=True, description="恢复前是否将当前状态保存为新版本"
    )


class DocumentVersionVO(BaseModel):
    """版本详情响应 VO —— 对应 Java DocumentVersionVO。

    表示一条完整的版本快照记录，包含内容的 MongoDB 引用。
    """

    id: int
    document_id: int
    version_number: int
    title: str
    content: Optional[str] = Field(
        default=None, description="从 MongoDB content_id 加载的历史内容"
    )
    content_id: Optional[str] = None
    content_length: int = 0
    change_summary: Optional[str] = None
    change_type: Optional[str] = None
    author_id: Optional[int] = None
    author_name: Optional[str] = None
    created_at: Optional[datetime] = None
    create_by: Optional[int] = None

    class Config:
        from_attributes = True


class VersionCompareVO(BaseModel):
    """版本对比响应 VO —— 对应 Java VersionCompareVO。

    用于并排显示两个版本的差异，包含标题、内容和元数据对比。
    """

    document_id: int
    from_version_number: int
    to_version_number: int
    from_title: str
    to_title: str
    from_content: Optional[str] = None
    to_content: Optional[str] = None
    from_content_length: int = 0
    to_content_length: int = 0
    from_created_at: Optional[datetime] = None
    to_created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class VersionQueryDTO(BaseModel):
    """版本列表查询 DTO —— 对应 Java VersionQueryDTO。

    用于分页查询指定文档的所有版本记录。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=20, ge=1, le=100, description="每页条数")
    document_id: int = Field(..., ge=1, description="文档 ID")
