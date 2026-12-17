"""文件管理数据模型 - 匹配 kb_file 数据库实际表结构。"""
from typing import Optional
from sqlalchemy import String, Integer, BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import BaseModel, FullAuditModel


class FileInfo(BaseModel):
    """文件信息实体 - kb_file 表（仅 id + created_at + deleted）。"""
    __tablename__ = "kb_file"

    file_name: Mapped[str] = mapped_column(String(255), comment="存储文件名")
    original_name: Mapped[str] = mapped_column(String(255), comment="原始文件名")
    file_path: Mapped[str] = mapped_column(String(500), comment="文件存储路径")
    file_size: Mapped[int] = mapped_column(BigInteger, comment="文件大小（字节）")
    file_type: Mapped[str] = mapped_column(
        String(50), index=True, comment="文件类型：image/video/document/other"
    )
    mime_type: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="MIME类型"
    )
    file_extension: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="文件扩展名"
    )
    storage_type: Mapped[str] = mapped_column(
        String(20), default="local", comment="存储类型"
    )
    upload_user_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="上传用户ID"
    )
    upload_user_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="上传用户名"
    )
    related_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True, comment="关联类型"
    )
    related_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="关联ID"
    )
    download_count: Mapped[int] = mapped_column(Integer, default=0, comment="下载次数")
    deleted: Mapped[int] = mapped_column(Integer, default=0, comment="逻辑删除标记")

    # ── 音视频扩展字段（对应 Java FileInfo / `alter_tb_file_media.sql`）──
    duration: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="时长(秒)"
    )
    resolution: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="分辨率，如 1920x1080"
    )
    bitrate: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="码率(kbps)"
    )
    transcode_status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="转码状态：PENDING/PROCESSING/DONE/FAILED"
    )
    hls_path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="HLS播放列表目录路径（相对 bucket）"
    )
    thumbnail_path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="缩略图路径（相对 bucket）"
    )


class FileCategory(FullAuditModel):
    """文件分类实体 - kb_file.tb_category 表。

    与 Java ``com.knowledge.base.file.entity.Category``（``@TableName("tb_category")``）
    完全对应，字段包括 id / name / parent_id / level / sort_order /
    icon / description / status / deleted / created_at / updated_at /
    create_by / update_by。

    ⚠️ 注意：该表与文档模块的 ``kb_document.kb_category`` 是**两张不同的表**，
       本表位于 ``kb_file`` 库，专用于文件分类。
    """
    __tablename__ = "tb_category"

    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="分类名称")
    parent_id: Mapped[int] = mapped_column(
        BigInteger, default=0, index=True, comment="父分类ID，0=顶级分类"
    )
    level: Mapped[int] = mapped_column(Integer, default=1, comment="分类层级")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, comment="排序序号")
    icon: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, comment="分类图标"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="分类描述"
    )
    status: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="状态：0=禁用，1=启用"
    )
