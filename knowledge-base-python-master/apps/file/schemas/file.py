"""文件相关 Pydantic 数据模型 - 与 Java FileInfoVO / FileQueryDTO 完全对应。

提供文件上传响应、文件详情视图对象和分页查询条件的数据模型。
所有响应 VO 使用 camelCase 字段名，匹配 Java 返回格式。
"""
from typing import Optional, List
from pydantic import BaseModel, Field


class FileUploadResponse(BaseModel):
    """文件上传响应体 - 匹配 Java FileInfoVO（FileController.uploadFile() 返回格式）。

    属性:
        id:                  文件 ID
        originalName:        用户上传时的原始文件名
        fileSize:            文件大小（字节）
        fileSizeReadable:    文件大小（人类可读格式，如 "1.5 MB"）
        fileType:            文件类型: image/video/document/other
        mimeType:            MIME 类型
        fileUrl:             文件访问 URL
        previewUrl:          文件预览 URL（与 fileUrl 相同）
        uploaderId:          上传者用户 ID
        uploaderName:        上传者用户名
        accessLevel:         访问级别
        downloadCount:       下载次数
        storageType:         存储类型
        createdAt:           创建时间
    """
    id: int = Field(..., description="文件ID")
    originalName: str = Field(..., description="原始文件名")
    fileSize: int = Field(..., description="文件大小(字节)")
    fileSizeReadable: str = Field(..., description="文件大小(人类可读)")
    fileType: str = Field(..., description="文件类型")
    mimeType: str = Field(..., description="MIME类型")
    fileUrl: str = Field(..., description="文件访问URL")
    previewUrl: str = Field(..., description="文件预览URL")
    uploaderId: int = Field(..., description="上传者用户ID")
    uploaderName: Optional[str] = Field(None, description="上传者用户名")
    accessLevel: int = Field(default=0, description="访问级别")
    downloadCount: int = Field(default=0, description="下载次数")
    storageType: str = Field(default="S3", description="存储类型")
    createdAt: Optional[str] = Field(None, description="创建时间")


class FileInfoVO(BaseModel):
    """文件详情视图对象 - 匹配 Java FileInfoVO（完整信息）。

    属性:
        id:                  文件 ID
        originalName:        原始文件名
        fileSize:            文件大小（字节）
        fileSizeReadable:    文件大小（人类可读）
        fileType:            文件类型
        mimeType:            MIME 类型
        fileUrl:             文件访问 URL
        previewUrl:          文件预览 URL
        uploaderId:          上传者用户 ID
        uploaderName:        上传者用户名
        accessLevel:         访问级别
        downloadCount:       下载次数
        storageType:         存储类型
        createdAt:           创建时间
    """
    id: int = Field(..., description="文件ID")
    originalName: str = Field(..., description="原始文件名")
    fileSize: int = Field(..., description="文件大小(字节)")
    fileSizeReadable: str = Field(..., description="文件大小(人类可读)")
    fileType: str = Field(..., description="文件类型")
    mimeType: str = Field(..., description="MIME类型")
    fileUrl: str = Field(..., description="文件访问URL")
    previewUrl: str = Field(..., description="文件预览URL")
    uploaderId: int = Field(..., description="上传者用户ID")
    uploaderName: Optional[str] = Field(None, description="上传者用户名")
    accessLevel: int = Field(default=0, description="访问级别")
    downloadCount: int = Field(default=0, description="下载次数")
    storageType: str = Field(default="S3", description="存储类型")
    createdAt: Optional[str] = Field(None, description="创建时间")


class FileQueryDTO(BaseModel):
    """文件列表分页查询条件 - 与 Java FileQueryDTO 对应。

    属性:
        current:       当前页码，从 1 开始
        size:          每页条数，范围 1-100
        file_category: 按文件分类筛选（可选）: document/image/video/audio/other
        keyword:       按文件名关键字模糊搜索（可选）
    """
    current: int = Field(default=1, ge=1, description="当前页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    file_category: Optional[str] = Field(None, description="按文件分类筛选")
    keyword: Optional[str] = Field(None, description="按文件名关键字搜索")


class FileBatchDeleteDTO(BaseModel):
    """文件批量删除请求体。

    属性:
        ids: 要批量删除的文件 ID 列表（至少包含一个 ID）
    """
    ids: List[int] = Field(..., min_length=1, description="要删除的文件ID列表")


class FileUploadFromUrlDTO(BaseModel):
    """从 URL 上传文件请求体。

    属性:
        url:       文件资源的远程 URL 地址
        file_name: 自定义文件名（可选，不传则从 URL 路径中提取）
    """
    url: str = Field(..., description="文件远程URL地址")
    file_name: Optional[str] = Field(None, description="自定义文件名(可选)")
