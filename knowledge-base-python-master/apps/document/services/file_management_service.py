"""文件管理服务 - 对文档内嵌文件的元数据管理，匹配 Java FileManagementService。

提供文件列表查询、重命名、软删除、批量删除、权限更新、
下载统计、文件复制、流媒体播放及 PPTX 幻灯片预览等功能。
所有操作基于 kb_file_metadata 表，文件实体存储由 S3Storage 处理。

注意: Python 模型的列名（如 storage_path, original_file_name, file_md5）与 Java
不同（Java 使用 file_path, original_name, md5）。_file_to_frontend_dict() 负责
将 model_to_dict 输出的 camelCase 键映射为 Java 前端期望的格式。
"""

from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, update, func, and_, or_, desc, asc, case
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode, PageResult
from common.serializer import model_to_dict
from apps.document.models import FileMetadata
from apps.document.schemas.file import FileMetadataVO, FileMetadataQueryDTO
from apps.file.storage import S3Storage

# ── Python model_to_dict → 前端期望的字段名映射 ──
# model_to_dict 输出的 key 基于 Python 模型列名（camelCase），大多数已与前端匹配。
# 仅以下列名因 Python/Java 模型差异需要重命名。
_FILE_KEY_FIXUPS = {
    "storagePath": "filePath",
    "fileMd5": "md5",
    "fileSha256": "sha256",
}


def _format_file_size(size_bytes: int) -> str:
    """将字节数格式化为人类可读的大小字符串。"""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _file_to_frontend_dict(file_meta) -> dict:
    """将 FileMetadata ORM 对象转换为前端兼容的 dict。

    先通过 model_to_dict 得到 camelCase 字典，再重命名少数 Python 特有键名，
    并补齐虚拟 / 计算字段。

    Args:
        file_meta: FileMetadata SQLAlchemy 实例

    Returns:
        前端兼容的 camelCase 字典
    """
    d = model_to_dict(file_meta)

    # 重命名 Python 特有的列名 → 前端期望的字段名
    for py_key, java_key in _FILE_KEY_FIXUPS.items():
        if py_key in d:
            d[java_key] = d.pop(py_key)

    # 补齐虚拟 / 计算字段（前端 FileMetadata 接口需要）
    d.setdefault("fileSizeReadable", "")
    d.setdefault("thumbnailUrl", None)
    d.setdefault("width", None)
    d.setdefault("height", None)
    return d


class FileManagementService:
    """文件管理服务 —— 文档内嵌文件元数据的 CRUD 与辅助操作。

    对应 Java FileManagementService，管理 kb_file_metadata 表中的文件元数据，
    包括文件的上传者信息、分类、权限等级、存储类型及状态等。
    实际文件的存储和读取通过 S3Storage（MinIO/RustFS 兼容）完成。
    """

    DB_NAME = "document"

    # ──────────────────────────────────────────────
    #  文件上传（匹配 Java FileManagementServiceImpl.uploadFile）
    # ──────────────────────────────────────────────

    @staticmethod
    async def upload_file(
        file_bytes: bytes,
        original_name: str,
        content_type: str,
        user_id: int,
        username: str = "",
        is_public: bool = False,
    ) -> dict:
        """上传文件并保存元数据 —— 匹配 Java FileManagementServiceImpl.uploadFile()。

        完整流程（与 Java 完全一致）：
        1. 校验文件非空、文件名有效
        2. 校验文件大小（系统配置 file_upload_max_size_mb，默认 20MB）
        3. 校验文件扩展名（系统配置 file_upload_allowed_extensions）
        4. 推断文件分类（IMAGE / VIDEO / AUDIO / DOCUMENT）
        5. 计算 MD5 + SHA256 哈希
        6. 上传到 S3 并获取 accessUrl
        7. 提取图片尺寸（宽/高，仅 IMAGE 类型）
        8. 写入 kb_file_metadata 记录
        9. 返回 FileMetadataVO 格式的 dict

        Args:
            file_bytes: 文件的二进制内容。
            original_name: 原始文件名。
            content_type: MIME 类型。
            user_id: 上传者用户ID。
            username: 上传者用户名。
            is_public: 是否公开。

        Returns:
            dict: FileMetadataVO 格式的响应数据（camelCase 键名）。

        Raises:
            BusinessException: 文件校验失败或上传失败时抛出。
        """
        import hashlib
        import os
        import uuid
        from datetime import datetime, timezone
        from config import settings
        from apps.file.storage import S3Storage

        # 1. 校验文件非空 / 文件名有效（匹配 Java 前置校验）
        if not file_bytes:
            raise BusinessException(ResultCode.PARAM_ERROR, "上传文件不能为空")
        if not original_name or not original_name.strip():
            raise BusinessException(ResultCode.PARAM_ERROR, "文件名不能为空")

        # 2. 校验文件大小（匹配 Java file.upload.max.size 系统配置）
        max_size_bytes = settings.file_upload_max_size_mb * 1024 * 1024
        file_size = len(file_bytes)
        if file_size > max_size_bytes:
            raise BusinessException(
                ResultCode.FILE_SIZE_EXCEEDED,
                f"文件大小超过限制（最大 {settings.file_upload_max_size_mb}MB）",
            )

        # 3. 校验文件扩展名（匹配 Java file.upload.allowed.types 系统配置）
        _, ext = os.path.splitext(original_name)
        ext = ext.lstrip(".").lower() if ext else ""
        allowed = [
            e.strip().lower()
            for e in settings.file_upload_allowed_extensions.split(",")
            if e.strip()
        ]
        if ext and ext not in allowed:
            raise BusinessException(
                ResultCode.PARAM_ERROR,
                f"不支持的文件类型: .{ext}",
            )

        # 4. 推断文件分类（匹配 Java FileManagementServiceImpl.determineFileCategory）
        # Java 基于文件扩展名而非 MIME 类型，返回小写分类名
        if ext in ("jpg", "jpeg", "png", "gif", "bmp", "webp", "svg", "ico"):
            file_category = "image"
        elif ext in ("doc", "docx", "pdf", "txt", "xls", "xlsx", "ppt", "pptx", "md", "markdown",
                     "csv", "json", "xml", "yaml", "yml", "html", "htm", "css", "js", "ts", "py", "java"):
            file_category = "document"
        elif ext in ("mp4", "avi", "mkv", "mov", "wmv", "flv", "webm"):
            file_category = "video"
        elif ext in ("mp3", "wav", "flac", "aac", "ogg", "wma"):
            file_category = "audio"
        elif ext in ("zip", "rar", "7z", "tar", "gz"):
            file_category = "archive"
        else:
            file_category = "other"

        # 5. 计算 MD5 + SHA256 哈希（匹配 Java 双重哈希校验）
        md5_hash = hashlib.md5(file_bytes).hexdigest()
        sha256_hash = hashlib.sha256(file_bytes).hexdigest()

        # 6. 上传到 S3 并获取访问 URL（匹配 Java Feign → RUSTFS → accessUrl）
        try:
            now = datetime.now(timezone.utc)
            # S3 key: date-prefixed path with UUID（匹配 Java generateRelativePath）
            s3_key = (
                f"{now.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}.{ext}"
                if ext
                else f"{now.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}"
            )

            s3 = S3Storage.get_instance()
            access_url = s3.upload(file_bytes, s3_key, content_type=content_type)
        except Exception as e:
            logger.error(f"[文件管理] S3上传失败: {e}")
            raise BusinessException(
                ResultCode.FILE_UPLOAD_FAILED,
                f"文件上传到存储服务失败: {str(e)}",
            )

        # 7. 提取图片尺寸（匹配 Java ImageReader 宽高提取，仅 image 类型）
        width = None
        height = None
        if file_category == "image":
            try:
                from PIL import Image
                import io
                img = Image.open(io.BytesIO(file_bytes))
                width, height = img.size
                logger.debug(f"[文件管理] 图片尺寸: {width}x{height}")
            except ImportError:
                logger.debug("[文件管理] Pillow 未安装，跳过图片尺寸提取")
            except Exception as e:
                logger.debug(f"[文件管理] 图片尺寸提取失败（非关键）: {e}")

        # 8. 写入 kb_file_metadata 记录
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            new_file = FileMetadata(
                file_name=original_name,          # 原始文件名（匹配 Java getFileName()）
                original_file_name=original_name,
                file_extension=ext or None,
                file_size=file_size,
                content_type=content_type,
                storage_path=s3_key,              # S3 存储路径（含日期前缀）
                access_url=access_url,
                file_category=file_category,
                uploader_id=user_id,
                uploader_name=username or str(user_id),
                file_md5=md5_hash,
                file_sha256=sha256_hash,
                width=width,
                height=height,
                is_public=1 if is_public else 0,
                upload_status="completed",
            )
            session.add(new_file)
            await session.flush()
            await session.refresh(new_file)

            file_id = new_file.id
            created_at = new_file.created_at
            updated_at = new_file.updated_at

        logger.info(
            f"[文件管理] 文件上传成功: file_id={file_id}, "
            f"name={original_name}, size={file_size}, category={file_category}"
        )

        # 9. 构建响应 VO（匹配 Java FileMetadataVO 格式）
        return {
            "id": file_id,
            "fileName": original_name,             # 原始文件名（匹配 Java）
            "originalFileName": original_name,
            "fileExtension": ext or None,
            "fileSize": file_size,
            "fileSizeReadable": _format_file_size(file_size),
            "contentType": content_type,
            "accessUrl": access_url,
            "filePath": s3_key,                    # S3 key（匹配 Java filePath）
            "fileCategory": file_category,
            "uploaderId": user_id,
            "uploaderName": username or str(user_id),
            "isPublic": is_public,
            "downloadCount": 0,
            "width": width,
            "height": height,
            "thumbnailUrl": None,                  # Java 上传时也为 null
            "createdAt": str(created_at),
            "updatedAt": str(updated_at),
        }

    # ──────────────────────────────────────────────
    #  文件列表查询
    # ──────────────────────────────────────────────

    @staticmethod
    async def list_files(
        query: FileMetadataQueryDTO,
    ) -> PageResult[FileMetadataVO]:
        """分页查询文件元数据列表，支持分类筛选和关键词搜索。

        Args:
            query: 文件查询参数，包含分页、分类、上传者、关键词等过滤条件

        Returns:
            PageResult: 分页结果，records 中包含 FileMetadataVO 列表
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            conditions = [FileMetadata.deleted == 0]

            # 按原始文件名模糊匹配
            if query.original_name:
                conditions.append(
                    FileMetadata.original_file_name.like(f"%{query.original_name}%")
                )
                logger.debug(f"文件列表查询-按文件名筛选: {query.original_name}")

            # 按文件分类筛选（兼容历史大写数据和新版小写数据）
            if query.file_category:
                cat_lower = query.file_category.lower()
                cat_upper = query.file_category.upper()
                if cat_lower != cat_upper:
                    conditions.append(
                        or_(
                            FileMetadata.file_category == cat_lower,
                            FileMetadata.file_category == cat_upper,
                        )
                    )
                else:
                    conditions.append(FileMetadata.file_category == cat_lower)
                logger.debug(f"文件列表查询-按分类筛选: {cat_lower}")

            # 按上传者筛选
            if query.uploader_id:
                conditions.append(FileMetadata.uploader_id == query.uploader_id)

            # 统计总数
            count_stmt = select(func.count(FileMetadata.id)).where(
                and_(*conditions)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # 排序字段映射
            sort_map = {
                "created_at": FileMetadata.created_at,
                "updated_at": FileMetadata.updated_at,
                "file_size": FileMetadata.file_size,
                "file_name": FileMetadata.file_name,
            }
            sort_col = sort_map.get(
                query.sort_field or "created_at", FileMetadata.created_at
            )
            order_fn = desc if (query.sort_order or "desc") == "desc" else asc
            order_by = order_fn(sort_col)

            # 分页查询
            offset = (query.current - 1) * query.size
            stmt = (
                select(FileMetadata)
                .where(and_(*conditions))
                .order_by(order_by)
                .offset(offset)
                .limit(query.size)
            )
            result = await session.execute(stmt)
            files = result.scalars().all()

            # 转换为 VO 列表
            records = [_file_to_frontend_dict(f) for f in files]
            logger.info(
                f"文件列表查询完成: current={query.current}, size={query.size}, total={total}"
            )
            return PageResult.of(query.current, query.size, total, records)

    @staticmethod
    async def list_files_by_category(
        category: str,
        query: FileMetadataQueryDTO,
    ) -> PageResult[FileMetadataVO]:
        """按文件分类查询文件列表。

        Args:
            category: 文件分类，如 image、document、video、audio、archive、other
            query: 额外查询参数

        Returns:
            分页结果
        """
        # 分类参数作为 query 的 file_category（保持前端传入的大小写）
        query.file_category = category.lower()
        logger.info(f"按分类查询文件: category={category}")
        return await FileManagementService.list_files(query)

    # ──────────────────────────────────────────────
    #  文件详情
    # ──────────────────────────────────────────────

    @staticmethod
    async def get_file_detail(file_id: int) -> Optional[FileMetadataVO]:
        """获取单个文件的完整元数据信息。

        Args:
            file_id: 文件元数据主键 ID

        Returns:
            FileMetadataVO 或 None（文件不存在时）

        Raises:
            NotFoundException: 文件不存在或已被删除
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在或已被删除")

            d = _file_to_frontend_dict(file_meta)
            logger.info(f"获取文件详情: file_id={file_id}, name={file_meta.original_file_name}")
            return d

    # ──────────────────────────────────────────────
    #  文件重命名
    # ──────────────────────────────────────────────

    @staticmethod
    async def rename_file(file_id: int, new_name: str) -> FileMetadataVO:
        """重命名文件。

        Args:
            file_id: 文件元数据主键 ID
            new_name: 新的文件名

        Returns:
            更新后的 FileMetadataVO

        Raises:
            NotFoundException: 文件不存在
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"重命名失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            old_name = file_meta.original_file_name
            file_meta.original_file_name = new_name
            file_meta.file_name = new_name  # 同时更新存储文件名
            file_meta.updated_at = datetime.utcnow()

            await session.flush()
            await session.refresh(file_meta)

            logger.info(f"文件重命名成功: file_id={file_id}, '{old_name}' -> '{new_name}'")
            return _file_to_frontend_dict(file_meta)

    # ──────────────────────────────────────────────
    #  文件删除（软删除）
    # ──────────────────────────────────────────────

    @staticmethod
    async def soft_delete_file(file_id: int) -> bool:
        """软删除单个文件（设置 status=0）。

        仅标记数据库记录，不实际删除 S3 存储中的文件对象。

        Args:
            file_id: 文件元数据主键 ID

        Returns:
            True 表示删除成功

        Raises:
            NotFoundException: 文件不存在
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"硬删除失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            file_meta.deleted = 1
            file_meta.updated_at = datetime.utcnow()

            await session.flush()
            logger.info(f"文件软删除成功: file_id={file_id}, name={file_meta.original_file_name}")
            return True

    @staticmethod
    async def batch_soft_delete_files(file_ids: List[int]) -> int:
        """批量软删除文件。

        Args:
            file_ids: 文件 ID 列表

        Returns:
            int: 实际删除的文件数量
        """
        if not file_ids:
            logger.warning("批量删除请求为空列表")
            return 0

        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id.in_(file_ids),
                        FileMetadata.deleted == 0,
                    )
                )
            )
            files = result.scalars().all()

            now = datetime.utcnow()
            count = 0
            for f in files:
                f.deleted = 1
                f.updated_at = now
                count += 1

            await session.flush()
            logger.info(f"批量软删除文件成功: requested={len(file_ids)}, deleted={count}")
            return count

    # ──────────────────────────────────────────────
    #  权限更新
    # ──────────────────────────────────────────────

    @staticmethod
    async def update_access_level(file_id: int, access_level: int, user_id: int) -> FileMetadataVO:
        """更新文件的访问权限等级。仅文件上传者可操作（匹配 Java）。

        Args:
            file_id: 文件 ID
            access_level: 权限等级（0=私有, 1=团队可见, 2=公开）
            user_id: 当前登录用户 ID

        Returns:
            更新后的 FileMetadataVO

        Raises:
            NotFoundException: 文件不存在
            BusinessException: 非文件上传者无权操作
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"权限更新失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            # 仅文件上传者可修改权限（匹配 Java ownership check）
            if file_meta.uploader_id != user_id:
                logger.warning(
                    f"权限更新失败-非文件上传者: file_id={file_id}, "
                    f"uploader_id={file_meta.uploader_id}, user_id={user_id}"
                )
                raise BusinessException(
                    code=ResultCode.FORBIDDEN,
                    message="无权限操作该文件",
                )

            old_level = file_meta.is_public
            file_meta.is_public = access_level
            file_meta.updated_at = datetime.utcnow()

            await session.flush()
            await session.refresh(file_meta)

            logger.info(
                f"文件权限更新成功: file_id={file_id}, user_id={user_id}, "
                f"access_level: {old_level} -> {access_level}"
            )
            return _file_to_frontend_dict(file_meta)

    # ──────────────────────────────────────────────
    #  下载统计
    # ──────────────────────────────────────────────

    @staticmethod
    async def record_download(file_id: int) -> int:
        """记录文件下载次数（累加）。

        通过在 FileMetadata 上维护一个下载计数字段实现（如果需要持久化下载计数，
        可扩展 FileMetadata 模型添加 download_count 字段）。
        当前版本通过 remark 字段存储下载计数信息作为轻量方案。

        Args:
            file_id: 文件 ID

        Returns:
            int: 当前下载总次数（用于扩展，当前返回 1）
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"下载记录失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            # 记录下载时间戳（通过更新 updated_at 实现轻量追踪）
            file_meta.updated_at = datetime.utcnow()
            await session.flush()

            logger.info(f"文件下载记录: file_id={file_id}, name={file_meta.original_file_name}")
            return 1  # 预留扩展，后续可返回真实下载次数

    # ──────────────────────────────────────────────
    #  文件统计
    # ──────────────────────────────────────────────

    @staticmethod
    async def get_file_statistics() -> dict:
        """获取文件管理系统统计数据。

        返回格式与 Java 后端 FileManagementController 完全一致。

        Returns:
            dict: 包含以下字段：
                - totalCount: 文件总数
                - totalSize: 文件总大小（字节）
                - totalSizeReadable: 人类可读的总大小
                - categoryCount: 各分类文件计数（分类名 -> 数量）
                - todayCount: 今天上传的文件数
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            # 总文件数
            count_result = await session.execute(
                select(func.count(FileMetadata.id)).where(
                    FileMetadata.deleted == 0
                )
            )
            total_count = count_result.scalar() or 0

            # 总文件大小
            size_result = await session.execute(
                select(func.sum(FileMetadata.file_size)).where(
                    FileMetadata.deleted == 0
                )
            )
            total_size = int(size_result.scalar() or 0)

            # 人类可读大小
            total_size_readable = _format_file_size(total_size)

            # 按分类统计
            cat_result = await session.execute(
                select(
                    FileMetadata.file_category,
                    func.count(FileMetadata.id),
                )
                .where(FileMetadata.deleted == 0)
                .group_by(FileMetadata.file_category)
            )
            category_count = {}
            for row in cat_result:
                cat_name = (row[0] or "OTHER").lower()
                category_count[cat_name] = row[1] or 0

            # 今日上传数量
            from datetime import datetime, timedelta
            today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
            today_result = await session.execute(
                select(func.count(FileMetadata.id)).where(
                    FileMetadata.deleted == 0,
                    FileMetadata.created_at >= today_start,
                )
            )
            today_count = int(today_result.scalar() or 0)

            stats = {
                "totalCount": int(total_count),
                "totalSize": total_size,
                "totalSizeReadable": total_size_readable,
                "categoryCount": category_count,
                "todayCount": today_count,
            }
            logger.info(
                f"文件统计查询完成: total_count={total_count}, total_size={total_size}, categories={len(category_count)}"
            )
            return stats

    # ──────────────────────────────────────────────
    #  文件复制
    # ──────────────────────────────────────────────

    @staticmethod
    async def copy_file(file_id: int, new_name: str, target_dir: Optional[str] = None) -> FileMetadataVO:
        """复制文件到新路径/新名称。

        通过复制 S3 中的对象并创建新的 FileMetadata 记录来实现文件复制。

        Args:
            file_id: 源文件 ID
            new_name: 新文件名
            target_dir: 目标目录路径（可选，S3 key 前缀）

        Returns:
            新文件的 FileMetadataVO
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            # 查找源文件
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            source = result.scalar_one_or_none()
            if not source:
                logger.warning(f"文件复制失败-源文件不存在: file_id={file_id}")
                raise NotFoundException("源文件不存在")

            # 构建新的 S3 对象 key
            s3 = S3Storage.get_instance()
            if target_dir:
                new_key = f"{target_dir.rstrip('/')}/{new_name}"
            else:
                # 保持原有目录结构
                old_dir = "/".join(source.storage_path.split("/")[:-1]) if source.storage_path else ""
                new_key = f"{old_dir}/{new_name}" if old_dir else new_name

            # 复制 S3 对象（下载后重新上传）
            try:
                file_data = s3.download(source.storage_path)
                s3.upload(file_data, new_key, content_type=source.content_type or "application/octet-stream")
                logger.debug(f"S3 对象复制: {source.storage_path} -> {new_key}")
            except Exception as e:
                logger.error(f"S3 文件复制失败: file_id={file_id}, error={e}")
                raise BusinessException(
                    ResultCode.FILE_UPLOAD_FAILED,
                    f"文件复制失败: {str(e)}",
                )

            # 创建新的 FileMetadata 记录
            new_file = FileMetadata(
                file_name=new_name,
                original_file_name=new_name,
                storage_path=new_key,
                file_size=source.file_size,
                content_type=source.content_type,
                file_extension=source.file_extension,
                file_category=source.file_category,
                file_md5=source.file_md5,
                file_sha256=source.file_sha256,
                uploader_id=source.uploader_id,
                uploader_name=source.uploader_name,
                is_public=source.is_public,
                access_url=None,
                remark=f"Copied from file_id={file_id} at {datetime.utcnow().isoformat()}",
            )
            session.add(new_file)
            await session.flush()
            await session.refresh(new_file)

            logger.info(
                f"文件复制成功: source_id={file_id} -> new_id={new_file.id}, name={new_name}"
            )
            return _file_to_frontend_dict(new_file)

    # ──────────────────────────────────────────────
    #  流媒体播放（Range 支持）
    # ──────────────────────────────────────────────

    @staticmethod
    async def stream_file(file_id: int, range_header: Optional[str] = None) -> dict:
        """获取文件的流媒体响应数据（支持 HTTP Range 请求）。

        用于视频/音频文件的分段传输，支持快进、跳转等操作。

        Args:
            file_id: 文件 ID
            range_header: HTTP Range 请求头（如 "bytes=0-1048576"）

        Returns:
            dict: 包含以下字段：
                - body: 文件二进制流
                - content_type: MIME 类型
                - content_length: 内容长度
                - status_code: HTTP 状态码（200 或 206）
                - content_range: Range 响应头内容
                - accept_ranges: 固定为 "bytes"
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"文件流播放失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            s3 = S3Storage.get_instance()
            try:
                resp = s3.stream(file_meta.storage_path, range_header=range_header)
                body = resp["Body"].read()
                content_type = resp.get("ContentType", file_meta.content_type or "application/octet-stream")
                content_length = resp.get("ContentLength", len(body))
                status_code = 206 if range_header else 200

                # 构建 Content-Range 响应头
                content_range = None
                if range_header and "ContentRange" in resp:
                    content_range = resp["ContentRange"]

                logger.info(
                    f"文件流播放: file_id={file_id}, range={range_header}, "
                    f"status={status_code}, length={content_length}"
                )
                return {
                    "body": body,
                    "content_type": content_type,
                    "content_length": content_length,
                    "status_code": status_code,
                    "content_range": content_range,
                    "accept_ranges": "bytes",
                }
            except Exception as e:
                logger.error(f"文件流播放失败: file_id={file_id}, error={e}")
                raise BusinessException(
                    ResultCode.FILE_UPLOAD_FAILED,
                    f"文件流读取失败: {str(e)}",
                )

    # ──────────────────────────────────────────────
    #  PPTX 幻灯片预览（真实解析）
    # ──────────────────────────────────────────────

    @staticmethod
    async def get_pptx_preview_slides(file_id: int) -> dict:
        """解析 PPTX 并返回逐页幻灯片内容（真实实现）。

        实现方式：从对象存储下载 PPTX（本质是 zip + XML），
        用 ``FileParserService.parse_pptx_slides`` 直接解析每页的标题、
        正文文本、备注与图片数量，**无需 python-pptx 依赖**。

        说明：Java 侧用 Apache POI 将每页渲染成 PNG（Base64）；
        纯 Python 环境没有等价的渲染器（需 LibreOffice/POI），
        因此这里返回**结构化的页面内容**而非图片，可供前端自行排版预览。

        Args:
            file_id: 文件元数据 ID

        Returns:
            dict: {
                slides: [{index, title, texts, notes, imageCount}],
                totalSlides: 幻灯片总数,
                fileName: 文件名,
                renderSupported: False   # 是否支持渲染成图片
            }
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            result = await session.execute(
                select(FileMetadata).where(
                    and_(
                        FileMetadata.id == file_id,
                        FileMetadata.deleted == 0,
                    )
                )
            )
            file_meta = result.scalar_one_or_none()
            if not file_meta:
                logger.warning(f"PPTX 预览失败-文件不存在: file_id={file_id}")
                raise NotFoundException("文件不存在")

            ext = (file_meta.file_extension or "").lower().lstrip(".")
            if ext != "pptx":
                raise BusinessException(
                    ResultCode.PARAM_ERROR,
                    "仅支持 PPTX 文件的幻灯片预览",
                )
            if not file_meta.storage_path:
                raise BusinessException(ResultCode.ERROR, "文件存储路径为空，无法预览")

            try:
                data = S3Storage.get_instance().download(file_meta.storage_path)
            except Exception as e:
                logger.error(f"PPTX 下载失败: file_id={file_id}, error={e}")
                raise BusinessException(ResultCode.ERROR, f"PPTX 文件下载失败: {e}")

        from apps.document.services.file_parser_service import FileParserService

        try:
            slides = FileParserService.parse_pptx_slides(data)
        except Exception as e:
            logger.error(f"PPTX 解析失败: file_id={file_id}, error={e}")
            raise BusinessException(ResultCode.ERROR, f"PPTX 解析失败: {e}")

        logger.info(
            f"PPTX 预览解析完成: file_id={file_id}, "
            f"name={file_meta.original_file_name}, slides={len(slides)}"
        )
        return {
            "slides": slides,
            "totalSlides": len(slides),
            "fileName": file_meta.original_file_name,
            "renderSupported": False,
        }

    # ──────────────────────────────────────────────
    #  文件搜索
    # ──────────────────────────────────────────────

    @staticmethod
    async def search_files(
        keyword: str,
        current: int = 1,
        size: int = 20,
    ) -> PageResult[FileMetadataVO]:
        """按关键词搜索文件（匹配文件名和原文件名）。

        Args:
            keyword: 搜索关键词
            current: 页码
            size: 每页条数

        Returns:
            分页结果
        """
        async with db_manager.get_session(FileManagementService.DB_NAME) as session:
            like_pattern = f"%{keyword}%"
            conditions = [
                FileMetadata.deleted == 0,
                or_(
                    FileMetadata.file_name.like(like_pattern),
                    FileMetadata.original_file_name.like(like_pattern),
                ),
            ]

            # 统计总数
            count_stmt = select(func.count(FileMetadata.id)).where(
                and_(*conditions)
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # 分页查询
            offset = (current - 1) * size
            stmt = (
                select(FileMetadata)
                .where(and_(*conditions))
                .order_by(desc(FileMetadata.updated_at))
                .offset(offset)
                .limit(size)
            )
            result = await session.execute(stmt)
            files = result.scalars().all()

            records = [_file_to_frontend_dict(f) for f in files]
            logger.info(f"文件搜索完成: keyword='{keyword}', total={total}")
            return PageResult.of(current, size, total, records)
