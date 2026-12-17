"""
文档模块数据模型 - 匹配 kb_document 数据库实际表结构。

注：tb_like 表在数据库中已存在（Java 创建），这里复用该表。
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, DateTime, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import BaseModel, FullAuditModel, _utcnow


class Document(FullAuditModel):
    """文档实体 - kb_document 表。"""
    __tablename__ = "kb_document"

    title: Mapped[str] = mapped_column(String(200), index=True, comment="文档标题")
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="文档内容（longtext）")
    content_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, comment="MongoDB content _id 引用"
    )
    content_length: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="内容字符长度"
    )
    summary: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="文档摘要"
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="分类ID"
    )
    team_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="团队ID"
    )
    author_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="作者用户ID")
    author_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="作者用户名"
    )
    cover_image: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="封面图片URL"
    )
    tags: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="标签（逗号分隔）"
    )
    remark: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="备注"
    )
    status: Mapped[int] = mapped_column(
        Integer, default=0, index=True, comment="状态：0=草稿，1=已发布，2=已归档"
    )
    is_public: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="0=私有，1=公开"
    )
    is_top: Mapped[int] = mapped_column(Integer, default=0, comment="是否置顶")
    is_recommend: Mapped[int] = mapped_column(Integer, default=0, comment="是否推荐")
    allow_comment: Mapped[int] = mapped_column(
        Integer, default=1, comment="0=禁止评论，1=允许评论"
    )
    view_count: Mapped[int] = mapped_column(Integer, default=0, comment="浏览次数")
    like_count: Mapped[int] = mapped_column(Integer, default=0, comment="点赞数")
    comment_count: Mapped[int] = mapped_column(Integer, default=0, comment="评论数")
    favorite_count: Mapped[int] = mapped_column(Integer, default=0, comment="收藏数")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="当前版本号")
    word_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="字数统计"
    )
    document_type: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, comment="1=文章，2=文件"
    )
    file_path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="文件存储路径"
    )
    file_size: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="文件大小"
    )
    file_extension: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="文件扩展名"
    )
    mime_type: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="MIME类型"
    )
    source: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, comment="来源：1=原创，2=转载"
    )
    source_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="来源URL"
    )
    sort: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="排序权重"
    )
    publish_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, index=True, comment="发布时间"
    )
    auto_save_dismissed: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="是否关闭自动保存提示"
    )


class Category(FullAuditModel):
    """文档分类实体 - kb_category 表。"""
    __tablename__ = "kb_category"

    category_name: Mapped[str] = mapped_column(String(50), comment="分类名称")
    category_code: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="分类编码"
    )
    remark: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="备注"
    )
    parent_id: Mapped[int] = mapped_column(
        BigInteger, default=0, index=True, comment="父级ID，0=根级"
    )
    category_icon: Mapped[Optional[str]] = mapped_column(
        String(50), default="tech", comment="分类图标"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="描述"
    )
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序权重")
    document_count: Mapped[int] = mapped_column(Integer, default=0, comment="文档数量")
    status: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="状态：0=禁用，1=启用"
    )


class Tag(BaseModel):
    """标签实体 - kb_tag 表（有 updated_at, deleted, create_by，无 update_by）。"""
    __tablename__ = "kb_tag"

    tag_name: Mapped[str] = mapped_column(String(50), index=True, comment="标签名称")
    tag_color: Mapped[Optional[str]] = mapped_column(
        String(20), default="#1890ff", comment="标签颜色"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="描述"
    )
    use_count: Mapped[int] = mapped_column(Integer, default=0, comment="使用次数")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, comment="更新时间"
    )
    deleted: Mapped[int] = mapped_column(Integer, default=0, comment="逻辑删除")
    create_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="创建者ID"
    )


class Comment(BaseModel):
    """评论实体 - kb_comment 表（有 updated_at, deleted，无 create_by/update_by）。"""
    __tablename__ = "kb_comment"

    document_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="文档ID"
    )
    parent_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="父评论ID"
    )
    root_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="根评论ID"
    )
    content: Mapped[str] = mapped_column(Text, comment="评论内容")
    commenter_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="评论者用户ID"
    )
    commenter_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="评论者用户名"
    )
    commenter_avatar: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="评论者头像"
    )
    reply_to_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="回复目标用户ID"
    )
    reply_to_user_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="回复目标用户名"
    )
    like_count: Mapped[int] = mapped_column(Integer, default=0, comment="点赞数")
    reply_count: Mapped[int] = mapped_column(Integer, default=0, comment="回复数")
    status: Mapped[int] = mapped_column(Integer, default=1, comment="状态：0=隐藏，1=可见")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, comment="更新时间"
    )
    deleted: Mapped[int] = mapped_column(Integer, default=0, comment="逻辑删除")


class DocumentReview(BaseModel):
    """文档审核实体 - tb_document_review 表（与 Java 一致）。"""
    __tablename__ = "tb_document_review"

    document_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="文档ID")
    reviewer_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="审核人ID"
    )
    reviewer_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="审核人姓名"
    )
    review_result: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=0, comment="审核结果: 0=待审核, 1=通过, 2=驳回"
    )
    review_comment: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="审核意见"
    )
    before_status: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="审核前文档状态"
    )
    review_round: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=1, comment="审核轮次"
    )
    review_level: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, default=1, comment="审核级别"
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="审核完成时间"
    )


class DocumentVersion(BaseModel):
    """文档版本实体 - kb_document_version 表（仅有 id + created_at）。"""
    __tablename__ = "kb_document_version"

    document_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="文档ID")
    version: Mapped[int] = mapped_column(Integer, comment="版本号")
    title: Mapped[str] = mapped_column(String(200), comment="版本标题")
    content: Mapped[str] = mapped_column(Text, comment="版本内容（longtext）")
    change_log: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="变更日志"
    )
    author_id: Mapped[int] = mapped_column(BigInteger, comment="作者用户ID")
    author_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="作者用户名"
    )
    is_current: Mapped[int] = mapped_column(Integer, default=0, comment="是否当前版本")


class DocumentShare(FullAuditModel):
    """文档分享实体 - kb_document_share 表。"""
    __tablename__ = "kb_document_share"

    share_id: Mapped[str] = mapped_column(String(32), unique=True, comment="分享唯一标识")
    document_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="文档ID")
    title: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, comment="分享标题"
    )
    share_type: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, comment="分享类型：1=链接，2=密码保护"
    )
    share_code: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, comment="分享短码"
    )
    expire_type: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, comment="过期类型：1=永久，2=按天，3=指定日期"
    )
    expire_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="过期时间"
    )
    access_limit: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="访问次数上限"
    )
    access_count: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="实际访问次数"
    )
    require_password: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="需要密码：0=否，1=是"
    )
    password: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, comment="密码哈希"
    )
    sharer_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="分享者用户ID"
    )
    sharer_name: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, comment="分享者用户名"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="分享描述"
    )
    status: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, index=True, comment="状态：0=停用，1=活跃，2=已过期"
    )
    share_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, index=True, comment="分享时间"
    )


class DocumentAccess(BaseModel):
    """文档访问记录 - kb_document_access 表（列名是 created_by/updated_by 带下划线）。"""
    __tablename__ = "kb_document_access"

    user_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="访问用户ID")
    document_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="文档ID")
    document_title: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="文档标题"
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="分类ID"
    )
    category_name: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="分类名称"
    )
    access_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, index=True, comment="访问时间"
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="IP地址"
    )
    user_agent: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="用户代理"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, comment="更新时间"
    )
    deleted: Mapped[int] = mapped_column(Integer, default=0, comment="逻辑删除")
    # 注意列名为 created_by / updated_by（带下划线，与 BaseModel 的 create_by / update_by 不同）
    created_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="创建者ID"
    )
    updated_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="更新者ID"
    )


class UserFavorite(FullAuditModel):
    """用户收藏实体 - kb_user_favorite 表。"""
    __tablename__ = "kb_user_favorite"

    user_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="用户ID")
    document_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="文档ID")
    document_title: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="文档标题"
    )
    document_category_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="分类ID"
    )
    favorite_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, index=True, comment="收藏时间"
    )


class FileMetadata(FullAuditModel):
    """文件元数据实体 - kb_file_metadata 表。"""
    __tablename__ = "kb_file_metadata"

    file_name: Mapped[str] = mapped_column(String(255), comment="存储文件名")
    original_file_name: Mapped[str] = mapped_column(
        String(255), comment="原始文件名"
    )
    file_extension: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, comment="文件扩展名"
    )
    file_size: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="文件大小"
    )
    content_type: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="MIME类型"
    )
    storage_path: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="存储路径"
    )
    access_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="访问URL"
    )
    file_category: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True, comment="文件分类"
    )
    uploader_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="上传者用户ID"
    )
    uploader_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="上传者用户名"
    )
    file_md5: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, comment="MD5哈希"
    )
    file_sha256: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, comment="SHA256哈希"
    )
    width: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="图片宽度"
    )
    height: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="图片高度"
    )
    thumbnail_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="缩略图URL"
    )
    is_public: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, comment="是否公开"
    )
    download_count: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, comment="下载次数"
    )
    last_access_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="最后访问时间"
    )
    upload_status: Mapped[Optional[str]] = mapped_column(
        String(50), default="completed", comment="上传状态"
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="错误信息"
    )


class Like(BaseModel):
    """点赞实体 - tb_like 表（与 Java Like 实体完全一致）。

    通过 target_type 区分点赞目标（1=文档, 2=评论）。
    不使用软删除，通过 UNIQUE KEY (target_id, user_id, target_type) 保证唯一性。
    """
    __tablename__ = "tb_like"

    target_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True, comment="点赞目标ID（文档ID或评论ID）"
    )
    target_type: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, comment="点赞目标类型: 1=文档, 2=评论"
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True, comment="点赞用户ID"
    )
