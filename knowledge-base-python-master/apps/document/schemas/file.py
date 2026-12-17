"""文件 / 文件元数据 DTO 和 VO —— 与 Java FileController 请求/响应对象完全对应。

包含文件上传响应、文件元数据详情、查询、分页等 VO。

字段命名策略: Python 属性使用 snake_case（兼容现有代码），
通过 alias 映射到前端期望的 camelCase JSON 键名。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class FileUploadResponse(BaseModel):
    """文件上传成功后的响应 VO —— 对应 Java FileUploadResponse。

    返回已上传文件的关键元数据信息，供前端展示和后续操作。
    JSON 序列化时字段名自动映射为 camelCase（与 Java 一致）。
    """

    model_config = {"from_attributes": True, "populate_by_name": True}

    file_id: int = Field(..., alias="fileId", description="FileMetadata 记录的 ID")
    file_name: str = Field(alias="fileName")
    original_name: str = Field(alias="originalName")
    file_path: str = Field(alias="filePath")
    file_size: int = Field(alias="fileSize")
    file_size_readable: Optional[str] = Field(default=None, alias="fileSizeReadable")
    mime_type: Optional[str] = Field(default=None, alias="mimeType")
    file_extension: Optional[str] = Field(default=None, alias="fileExtension")
    file_category: Optional[str] = Field(default=None, alias="fileCategory")
    md5: Optional[str] = None
    sha256: Optional[str] = None
    storage_type: str = Field(default="LOCAL", alias="storageType")
    url: Optional[str] = None
    upload_time: Optional[datetime] = Field(default=None, alias="uploadTime")


class FileMetadataVO(BaseModel):
    """文件元数据响应 VO —— 对应 Java FileMetadataVO。

    表示一条完整的文件元数据记录，包含所有文件属性和上传信息。
    实际数据由 _file_to_frontend_dict() 生成 camelCase 字典，
    此模型用于类型文档化，无需手动实例化。
    """

    model_config = {"from_attributes": True, "populate_by_name": True}

    id: int
    file_name: str = Field(alias="fileName")
    original_name: str = Field(alias="originalName")
    file_path: str = Field(alias="filePath")
    file_size: int = Field(alias="fileSize")
    file_size_readable: Optional[str] = Field(default=None, alias="fileSizeReadable")
    mime_type: Optional[str] = Field(default=None, alias="mimeType")
    file_extension: Optional[str] = Field(default=None, alias="fileExtension")
    file_category: Optional[str] = Field(default=None, alias="fileCategory")
    md5: Optional[str] = None
    sha256: Optional[str] = None
    uploader_id: Optional[int] = Field(default=None, alias="uploaderId")
    uploader_name: Optional[str] = Field(default=None, alias="uploaderName")
    team_id: Optional[int] = Field(default=None, alias="teamId")
    access_level: int = Field(default=0, alias="accessLevel", description="访问权限: 0=私有, 1=团队, 2=公开")
    storage_type: str = Field(default="LOCAL", alias="storageType", description="存储类型: LOCAL/S3/RUSTFS")
    status: int = Field(default=1, description="状态: 0=已删除, 1=正常, 2=临时")
    url: Optional[str] = None
    remark: Optional[str] = None
    created_at: Optional[datetime] = Field(default=None, alias="createdAt")
    updated_at: Optional[datetime] = Field(default=None, alias="updatedAt")


class FileMetadataQueryDTO(BaseModel):
    """文件元数据查询 DTO —— 对应 Java FileMetadataQueryDTO。

    支持按文件名、分类、上传者、团队、存储类型和状态组合查询。
    注意: team_id 和 storage_type 在 Python 模型中无对应列，查询时忽略。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    original_name: Optional[str] = Field(default=None, max_length=255, description="按原文件名模糊搜索")
    file_category: Optional[str] = Field(default=None, max_length=50, description="按文件分类筛选")
    uploader_id: Optional[int] = Field(default=None, ge=1, description="按上传者 ID 筛选")
    team_id: Optional[int] = Field(default=None, ge=1, description="按团队 ID 筛选（暂不支持）")
    storage_type: Optional[str] = Field(default=None, max_length=20, description="按存储类型筛选（暂不支持）")
    status: Optional[int] = Field(default=None, ge=0, le=2, description="按状态筛选")
    sort_field: Optional[str] = Field(default="created_at", description="排序字段")
    sort_order: Optional[str] = Field(default="desc", description="排序方向: asc / desc")


class FilePageVO(BaseModel):
    """文件元数据分页响应 VO —— 对应 Java FilePageVO。"""

    records: list[FileMetadataVO] = Field(default_factory=list, description="当前页的文件元数据列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")
