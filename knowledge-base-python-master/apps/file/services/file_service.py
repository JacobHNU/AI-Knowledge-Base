"""文件管理服务层 - 与 Java FileServiceImpl 完全对应。

处理文件上传（到 S3 兼容存储）、下载、预览、流式传输、删除和分页查询。
支持 MIME 类型自动检测、文件分类识别和人类可读的文件大小格式化。

核心功能:
  - 单文件/批量上传（到 S3 兼容存储: MinIO / RustFS）
  - 文件下载（含 Content-Disposition 头）
  - 文件预览（返回预签名 URL 用于内联渲染）
  - 流式播放（支持 HTTP Range 断点续传，适用于视频/音频）
  - 文件删除（S3 + 数据库软删除）
  - 分页查询（支持分类和关键字筛选）
  - 批量删除（NEW - 与 Java 后端对齐）
  - 从 URL 上传（NEW - 与 Java 后端对齐）
"""
from __future__ import annotations

import hashlib
import asyncio
import os
import uuid
import tempfile
import httpx
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import UploadFile
from loguru import logger
from sqlalchemy import and_, func, select, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession

from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException, NotFoundException
from common.serializer import model_to_dict
from apps.file.models import FileInfo
from apps.file.schemas.file import FileUploadResponse, FileInfoVO, FileQueryDTO
from apps.file.storage import S3Storage

# ------------------------------------------------------------------
# MIME 类型检测辅助函数（优先使用 python-magic，回退到 mimetypes）
# ------------------------------------------------------------------
try:
    import magic as _magic  # type: ignore[import-untyped]

    _MAGIC_AVAILABLE = True
except ImportError:
    _MAGIC_AVAILABLE = False
    logger.warning("python-magic 未安装，将回退使用 mimetypes 进行 MIME 类型检测")

import mimetypes


def _detect_mime_type(file_data: bytes, filename: str) -> str:
    """检测文件的 MIME 类型。

    优先使用 python-magic 库（通过文件内容签名检测，更准确），
    如果不可用则回退到标准库 mimetypes（通过扩展名推断）。

    Args:
        file_data: 文件的二进制内容
        filename: 原始文件名（用于扩展名推断）

    Returns:
        MIME 类型字符串，如 "application/pdf"
    """
    if _MAGIC_AVAILABLE:
        try:
            return _magic.from_buffer(file_data, mime=True)
        except Exception:
            pass
    # 回退：根据文件名扩展名推断 MIME 类型
    mime_type, _ = mimetypes.guess_type(filename)
    return mime_type or "application/octet-stream"


def _detect_file_category(mime_type: str) -> str:
    """根据 MIME 类型映射到文件大类。

    分类规则:
      - image/*  → image（图片）
      - video/*  → video（视频）
      - audio/*  → audio（音频）
      - text/* 或文档相关 → document（文档）
      - 其他所有 → other

    Args:
        mime_type: MIME 类型字符串

    Returns:
        文件分类字符串: image/video/audio/document/other
    """
    mime_lower = mime_type.lower()
    if mime_lower.startswith("image/"):
        return "image"
    if mime_lower.startswith("video/"):
        return "video"
    if mime_lower.startswith("audio/"):
        return "audio"
    if mime_lower.startswith("text/") or any(
        sub in mime_lower
        for sub in ("pdf", "word", "document", "spreadsheet", "presentation", "msword", "opendocument", "ms-excel", "ms-powerpoint")
    ):
        return "document"
    return "other"


def _format_file_size(size_bytes: int) -> str:
    """将文件大小（字节）格式化为人类可读的字符串。

    格式规则:
      - < 1 KB: 显示为 "X B"
      - < 1 MB: 显示为 "X.X KB"
      - < 1 GB: 显示为 "X.X MB"
      - >= 1 GB: 显示为 "X.XX GB"

    Args:
        size_bytes: 文件大小（字节）

    Returns:
        人类可读的文件大小字符串，如 "1.5 MB"
    """
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _generate_stored_filename(original_name: str) -> str:
    """生成唯一的存储文件名。

    格式: YYYY/MM/DD/<uuid前缀><原始扩展名>
    例如: 2024/01/15/a1b2c3d4e5f6.pdf

    Args:
        original_name: 用户上传时的原始文件名

    Returns:
        带日期前缀和 UUID 的唯一存储路径
    """
    now = datetime.now(timezone.utc)
    date_prefix = now.strftime("%Y/%m/%d")
    uid = uuid.uuid4().hex[:16]
    _, ext = os.path.splitext(original_name)
    return f"{date_prefix}/{uid}{ext}"


def _compute_hash(file_data: bytes, algo: str = "md5") -> str:
    """计算文件数据的哈希值。

    Args:
        file_data: 文件的二进制内容
        algo: 哈希算法名称，支持 md5、sha256 等（默认 md5）

    Returns:
        十六进制哈希字符串
    """
    h = hashlib.new(algo)
    h.update(file_data)
    return h.hexdigest()


# ------------------------------------------------------------------
# 服务类
# ------------------------------------------------------------------


class FileService:
    """文件管理业务逻辑服务。

    负责所有文件相关操作的核心业务逻辑，包括:
      - 上传到 S3 兼容存储
      - 从 S3 下载文件
      - 生成预览 URL
      - 流式播放（支持 HTTP Range）
      - 软删除及批量删除
      - 分页列表查询（带权限控制）
    """

    # 最大上传文件大小限制: 500 MB
    MAX_UPLOAD_SIZE = 500 * 1024 * 1024

    @staticmethod
    def _storage() -> S3Storage:
        """获取 S3 存储单例实例的便捷方法。

        Returns:
            S3Storage 全局单例实例
        """
        return S3Storage.get_instance()

    # ----------------------------------------------------------------
    # 上传
    # ----------------------------------------------------------------

    @staticmethod
    async def upload_file(
        file: UploadFile,
        uploader_id: int,
        uploader_name: Optional[str] = None,
        team_id: Optional[int] = None,
    ) -> FileUploadResponse:
        """上传单个文件并持久化元数据到数据库。

        完整流程:
          1. 读取文件内容并校验文件大小
          2. 生成唯一的存储路径名
          3. 检测 MIME 类型和文件分类
          4. 计算文件哈希值
          5. 上传到 S3 兼容存储
          6. 保存 FileInfo 元数据到数据库

        Args:
            file: FastAPI UploadFile 对象
            uploader_id: 上传者的用户 ID
            uploader_name: 上传者的用户名（可选）
            team_id: 所属团队 ID（可选）

        Returns:
            包含文件元数据和访问 URL 的上传响应对象

        Raises:
            BusinessException: 当文件名为空或文件大小超限时抛出
        """
        # 1. 校验文件名
        if not file.filename:
            raise BusinessException(code=ResultCode.PARAM_ERROR, message="文件名不能为空")

        # 2. 读取文件内容
        file_data = await file.read()

        # 3. 校验文件大小
        if len(file_data) > FileService.MAX_UPLOAD_SIZE:
            raise BusinessException(
                code=ResultCode.FILE_SIZE_EXCEEDED,
                message=f"文件大小超过限制 ({FileService.MAX_UPLOAD_SIZE // (1024 * 1024)} MB)",
            )

        original_name = file.filename

        # 4. 生成唯一存储路径名: YYYY/MM/DD/<uuid>.<ext>
        stored_name = _generate_stored_filename(original_name)
        _, ext = os.path.splitext(original_name)
        file_extension = ext.lstrip(".").lower() if ext else ""

        # 5. 检测 MIME 类型
        mime_type = _detect_mime_type(file_data, original_name)

        # 6. 检测文件分类
        file_category = _detect_file_category(mime_type)

        # 7. 计算哈希值和可读大小
        md5_hash = _compute_hash(file_data, "md5")
        file_size = len(file_data)
        file_size_readable = _format_file_size(file_size)

        # 8. 上传到 S3 兼容存储
        storage = FileService._storage()
        logger.info(f"[文件服务] 开始上传文件到S3: original={original_name}, stored={stored_name}, size={file_size_readable}")
        url = storage.upload(file_data, stored_name, content_type=mime_type)

        # 9. 保存元数据到数据库
        async with db_manager.get_file_session() as session:
            file_info = FileInfo(
                file_name=stored_name,
                original_name=original_name,
                file_path=stored_name,
                file_size=file_size,
                mime_type=mime_type,
                file_extension=file_extension,
                file_type=file_category,
                storage_type="S3",
                upload_user_id=uploader_id,
                upload_user_name=uploader_name or "",
            )
            session.add(file_info)
            await session.flush()

            file_id = file_info.id

        logger.info(f"[文件服务] 文件上传完成: id={file_id}, original={original_name}, stored={stored_name}")
        return FileUploadResponse(
            id=file_id,
            originalName=original_name,
            fileSize=file_size,
            fileSizeReadable=file_size_readable,
            fileType=file_category,
            mimeType=mime_type,
            fileUrl=url,
            previewUrl=url,
            uploaderId=uploader_id,
            uploaderName=uploader_name or "",
            accessLevel=0,
            downloadCount=0,
            storageType="S3",
        )

    @staticmethod
    async def upload_from_url(
        url: str,
        uploader_id: int,
        uploader_name: Optional[str] = None,
        file_name: Optional[str] = None,
    ) -> FileUploadResponse:
        """从远程 URL 下载文件并上传到 S3 存储。

        与 Java 后端 POST /files/upload-from-url 端点对齐。

        流程:
          1. 从远程 URL 下载文件内容
          2. 提取/生成文件名
          3. 后续流程与 upload_file 相同

        Args:
            url: 远程文件的 URL 地址
            uploader_id: 上传者的用户 ID
            uploader_name: 上传者的用户名（可选）
            file_name: 自定义文件名（可选，不传则从 URL 路径提取）

        Returns:
            包含文件元数据和访问 URL 的上传响应对象

        Raises:
            BusinessException: 当下载失败或文件大小超限时抛出
        """
        logger.info(f"[文件服务] 从URL上传文件: url={url}, user_id={uploader_id}")

        # 1. 从 URL 提取或使用指定的文件名
        if not file_name:
            parsed_url = urlparse(url)
            path = parsed_url.path
            file_name = os.path.basename(path) if path else "download"
            if not file_name or "." not in file_name:
                file_name = f"{file_name}.bin"

        original_name = file_name

        # 2. 下载远程文件内容
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.get(url)
                response.raise_for_status()
                file_data = response.content
        except Exception as e:
            logger.error(f"[文件服务] 从URL下载文件失败: url={url}, error={e}")
            raise BusinessException(ResultCode.ERROR, f"从URL下载文件失败: {e}")

        # 3. 校验文件大小
        if len(file_data) > FileService.MAX_UPLOAD_SIZE:
            raise BusinessException(
                code=ResultCode.FILE_SIZE_EXCEEDED,
                message=f"文件大小超过限制 ({FileService.MAX_UPLOAD_SIZE // (1024 * 1024)} MB)",
            )

        # 4. 后续流程与普通上传一致
        stored_name = _generate_stored_filename(original_name)
        _, ext = os.path.splitext(original_name)
        file_extension = ext.lstrip(".").lower() if ext else ""

        mime_type = _detect_mime_type(file_data, original_name)
        file_category = _detect_file_category(mime_type)
        md5_hash = _compute_hash(file_data, "md5")
        file_size = len(file_data)
        file_size_readable = _format_file_size(file_size)

        # 上传到 S3
        storage = FileService._storage()
        logger.info(f"[文件服务] 从URL下载完成，上传到S3: original={original_name}, stored={stored_name}, size={file_size_readable}")
        s3_url = storage.upload(file_data, stored_name, content_type=mime_type)

        # 保存到数据库
        async with db_manager.get_file_session() as session:
            file_info = FileInfo(
                file_name=stored_name,
                original_name=original_name,
                file_path=stored_name,
                file_size=file_size,
                mime_type=mime_type,
                file_extension=file_extension,
                file_type=file_category,
                storage_type="S3",
                upload_user_id=uploader_id,
                upload_user_name=uploader_name or "",
            )
            session.add(file_info)
            await session.flush()
            file_id = file_info.id

        logger.info(f"[文件服务] URL上传完成: id={file_id}, original={original_name}, source_url={url}")
        return FileUploadResponse(
            id=file_id,
            originalName=original_name,
            fileSize=file_size,
            fileSizeReadable=file_size_readable,
            fileType=file_category,
            mimeType=mime_type,
            fileUrl=s3_url,
            previewUrl=s3_url,
            uploaderId=uploader_id,
            uploaderName=uploader_name or "",
            accessLevel=0,
            downloadCount=0,
            storageType="S3",
        )

    @staticmethod
    async def convert_from_url(
        image_url: str,
        uploader_id: int = 1,
        uploader_name: Optional[str] = None,
    ) -> dict:
        """从外部 URL 下载图片并转存到系统（对应 Java ``convertFromUrl``）。

        与 ``upload_from_url`` 的区别：本方法**不抛异常**，而是返回
        ``UrlConvertResponse`` 结构的字典（成功/失败都带结果），
        供批量转换与前端展示使用。

        Args:
            image_url: 外部图片 URL
            uploader_id: 上传者用户 ID（Java 固定为 1L，这里用当前登录用户）
            uploader_name: 上传者用户名

        Returns:
            dict: {originalUrl, newUrl, success, errorMessage}
        """
        logger.info(f"[文件服务] URL转换: url={image_url}")
        try:
            uploaded = await FileService.upload_from_url(
                image_url, uploader_id=uploader_id, uploader_name=uploader_name
            )
            return {
                "originalUrl": image_url,
                "newUrl": uploaded.fileUrl,
                "success": True,
                "errorMessage": None,
            }
        except Exception as exc:
            logger.error(f"[文件服务] URL转换失败: url={image_url}, error={exc}")
            return {
                "originalUrl": image_url,
                "newUrl": None,
                "success": False,
                "errorMessage": f"转换失败: {exc}",
            }

    @staticmethod
    async def batch_convert_urls(
        image_urls: List[str],
        uploader_id: int = 1,
        uploader_name: Optional[str] = None,
    ) -> dict:
        """批量把外部图片 URL 转存到系统（对应 Java ``batchConvertUrls``）。

        Java 用线程池并发处理；这里用 ``asyncio.gather`` 并发。

        Args:
            image_urls: 外部图片 URL 列表
            uploader_id: 上传者用户 ID
            uploader_name: 上传者用户名

        Returns:
            dict: {urlMappings, errorMappings, successCount, failureCount}
        """
        logger.info(f"[文件服务] 批量URL转换: count={len(image_urls)}")
        results = await asyncio.gather(
            *(
                FileService.convert_from_url(url, uploader_id, uploader_name)
                for url in image_urls
            ),
            return_exceptions=True,
        )

        url_mappings: Dict[str, str] = {}
        error_mappings: Dict[str, str] = {}
        success_count = 0
        failure_count = 0

        for url, result in zip(image_urls, results):
            if isinstance(result, BaseException):
                error_mappings[url] = f"转换失败: {result}"
                failure_count += 1
            elif result.get("success"):
                url_mappings[url] = result["newUrl"]
                success_count += 1
            else:
                error_mappings[url] = result.get("errorMessage") or "转换失败"
                failure_count += 1

        logger.info(f"[文件服务] 批量URL转换完成: 成功={success_count}, 失败={failure_count}")
        return {
            "urlMappings": url_mappings,
            "errorMappings": error_mappings,
            "successCount": success_count,
            "failureCount": failure_count,
        }

    @staticmethod
    async def upload_multiple(
        files: List[UploadFile],
        uploader_id: int,
        uploader_name: Optional[str] = None,
        team_id: Optional[int] = None,
    ) -> List[FileUploadResponse]:
        """批量上传多个文件。

        Args:
            files: UploadFile 对象列表
            uploader_id: 上传者的用户 ID
            uploader_name: 上传者的用户名（可选）
            team_id: 团队 ID（可选）

        Returns:
            上传响应对象列表
        """
        logger.info(f"[文件服务] 批量上传: 文件数量={len(files)}, user_id={uploader_id}")
        results: List[FileUploadResponse] = []
        for file in files:
            try:
                result = await FileService.upload_file(
                    file, uploader_id, uploader_name, team_id
                )
                results.append(result)
            except Exception as exc:
                logger.error(f"[文件服务] 批量上传中文件失败: {file.filename}, error={exc}")
                raise
        logger.info(f"[文件服务] 批量上传完成: 成功={len(results)}/{len(files)}")
        return results

    # ----------------------------------------------------------------
    # 下载
    # ----------------------------------------------------------------

    @staticmethod
    async def download_file(file_id: int) -> Tuple[bytes, str, str]:
        """根据文件 ID 下载文件内容。

        从数据库获取文件元数据，从 S3 获取实际文件内容。

        Args:
            file_id: 文件记录 ID

        Returns:
            元组: (文件二进制内容, 原始文件名, MIME 类型)

        Raises:
            NotFoundException: 当文件不存在或已删除时抛出
        """
        logger.info(f"[文件服务] 下载文件: id={file_id}")
        async with db_manager.get_file_session() as session:
            file_info = await FileService._get_file_info(session, file_id)

        storage = FileService._storage()
        content = storage.download(file_info.file_path)
        logger.info(f"[文件服务] 文件下载完成: id={file_id}, original={file_info.original_name}, size={len(content)}")
        return content, file_info.original_name, file_info.mime_type

    # ----------------------------------------------------------------
    # 预览
    # ----------------------------------------------------------------

    @staticmethod
    async def preview_file(file_id: int) -> dict:
        """返回文件预览信息。

        对于图片/视频/音频文件，生成预签名 URL 供前端内联渲染。
        对于文档文件，返回预览 URL 由前端决定渲染方式。

        Args:
            file_id: 文件记录 ID

        Returns:
            包含 file_id、URL、MIME 类型等预览信息的字典
        """
        logger.info(f"[文件服务] 预览文件: id={file_id}")
        async with db_manager.get_file_session() as session:
            file_info = await FileService._get_file_info(session, file_id)

        storage = FileService._storage()
        url = storage.get_url(file_info.file_path)

        # 判断是否可内联预览（图片/视频/音频）
        # 注意：kb_file 表的分类列名为 file_type（值为 image/video/audio/document/other）
        inline = (file_info.file_type or "").lower() in ("image", "video", "audio")

        logger.info(f"[文件服务] 文件预览信息: id={file_id}, category={file_info.file_type}, inline={inline}")
        d = model_to_dict(file_info)
        d["url"] = url
        d["inline"] = inline
        return d

    # ----------------------------------------------------------------
    # 流式播放（支持 HTTP Range 断点续传）
    # ----------------------------------------------------------------

    @staticmethod
    async def stream_file(
        file_id: int, range_header: Optional[str] = None
    ) -> Tuple:
        """返回 S3 流式响应体及元数据，用于支持 HTTP Range 请求的视频/音频播放。

        支持浏览器拖动进度条时的断点续传。
        如果传入 range_header，返回 HTTP 206 Partial Content 状态。

        Args:
            file_id: 文件记录 ID
            range_header: HTTP Range 请求头值（可选），如 "bytes=0-1048575"

        Returns:
            元组: (s3_body, content_length, mime_type, content_range_header, http_status_code)
        """
        logger.info(f"[文件服务] 流式播放: id={file_id}, range={'yes' if range_header else 'no'}")
        async with db_manager.get_file_session() as session:
            file_info = await FileService._get_file_info(session, file_id)

        storage = FileService._storage()
        resp = storage.stream(file_info.file_path, range_header=range_header)

        body = resp["Body"]
        content_length = resp.get("ContentLength", file_info.file_size)
        content_range = resp.get("ContentRange", "")
        mime_type = resp.get("ContentType", file_info.mime_type)

        status_code = 206 if range_header else 200

        logger.info(f"[文件服务] 流式播放就绪: id={file_id}, status={status_code}, content_length={content_length}")
        return body, content_length, mime_type, content_range, status_code

    # ----------------------------------------------------------------
    # 删除
    # ----------------------------------------------------------------

    @staticmethod
    async def delete_file(file_id: int) -> None:
        """删除单个文件（S3 对象 + 数据库软删除）。

        流程:
          1. 从数据库中获取文件信息
          2. 从 S3 中删除文件对象
          3. 将数据库记录标记为已删除（deleted=1）

        Args:
            file_id: 文件记录 ID
        """
        logger.info(f"[文件服务] 删除文件: id={file_id}")
        async with db_manager.get_file_session() as session:
            file_info = await FileService._get_file_info(session, file_id)

            # 1. 从 S3 删除
            storage = FileService._storage()
            deleted = storage.delete(file_info.file_path)
            if not deleted:
                logger.warning(f"[文件服务] S3对象删除失败(可能已不存在): {file_info.file_path}")

            # 2. 软删除数据库记录
            file_info.deleted = 1
            file_info.status = 0
            await session.flush()
            logger.info(f"[文件服务] 文件删除成功: id={file_id}, path={file_info.file_path}")

    @staticmethod
    async def batch_delete(file_ids: List[int]) -> int:
        """批量删除文件。

        与 Java 后端 DELETE /files/batch 端点对齐。

        遍历传入的文件 ID 列表并逐个执行软删除操作。
        单个文件删除失败不会影响其他文件的删除（只记录日志）。

        Args:
            file_ids: 要删除的文件 ID 列表

        Returns:
            成功删除的文件数量
        """
        logger.info(f"[文件服务] 批量删除文件: ids={file_ids}")
        success_count = 0
        for file_id in file_ids:
            try:
                await FileService.delete_file(file_id)
                success_count += 1
            except Exception as e:
                logger.error(f"[文件服务] 批量删除中文件失败: id={file_id}, error={e}")
        logger.info(f"[文件服务] 批量删除完成: 成功={success_count}/{len(file_ids)}")
        return success_count

    # ----------------------------------------------------------------
    # 列表 / 分页
    # ----------------------------------------------------------------

    @staticmethod
    async def page_files(query: FileQueryDTO, user_id: int) -> PageResult[FileInfoVO]:
        """分页查询文件列表，支持分类和关键字筛选。

        权限控制（访问级别）:
          - access_level=0 (私有): 仅上传者可见
          - access_level=1 (团队): 同团队成员可见（当前实现简化）
          - access_level=2 (公开): 所有人可见

        当前实现简化了团队权限判断，仅显示"我的文件 + 公开文件"。

        Args:
            query: 分页查询条件对象
            user_id: 当前用户的 ID（用于权限过滤）

        Returns:
            分页结果对象
        """
        logger.info(f"[文件服务] 分页查询: current={query.current}, size={query.size}, category={query.file_category}, keyword={query.keyword}")
        async with db_manager.get_file_session() as session:
            conditions = [FileInfo.deleted == 0]

            # 分类筛选
            if query.file_category:
                conditions.append(FileInfo.file_type == query.file_category)
                logger.debug(f"[文件服务] 按分类筛选: {query.file_category}")

            # 关键字搜索（按原始文件名）
            if query.keyword:
                conditions.append(FileInfo.original_name.contains(query.keyword))
                logger.debug(f"[文件服务] 按关键字搜索: {query.keyword}")

            # 访问控制：kb_file 表无 access_level 列，这里展示全部未删除文件
            # （与 Java FileServiceImpl 的简化权限策略一致：文件模块不做按人隔离）
            logger.debug(f"[文件服务] 文件列表权限过滤: user_id={user_id}（当前为全量可见）")

            # 统计总数
            count_stmt = (
                select(func.count())
                .select_from(FileInfo)
                .where(and_(*conditions))
            )
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询，按创建时间倒序
            stmt = (
                select(FileInfo)
                .where(and_(*conditions))
                .offset((query.current - 1) * query.size)
                .limit(query.size)
                .order_by(FileInfo.created_at.desc())
            )
            result = await session.execute(stmt)
            files = result.scalars().all()

            # 转换为视图对象列表
            records: List[dict] = []
            for f in files:
                d = model_to_dict(f)
                # kb_file 表无 url 列，按存储路径拼出公开访问地址
                d["url"] = FileService._storage().get_public_url(f.file_path)
                records.append(d)

            logger.info(f"[文件服务] 分页查询完成: total={total}, current_page={len(records)}")
            return PageResult.of(query.current, query.size, total, records)

    # ----------------------------------------------------------------
    # 获取单个文件信息
    # ----------------------------------------------------------------

    @staticmethod
    async def get_file_info_by_id(file_id: int) -> FileInfoVO:
        """根据 ID 获取文件元数据（不下载文件内容）。

        返回的文件信息中包含刷新后的预签名 URL。

        Args:
            file_id: 文件记录 ID

        Returns:
            文件详情视图对象
        """
        logger.info(f"[文件服务] 查询文件详情: id={file_id}")
        async with db_manager.get_file_session() as session:
            file_info = await FileService._get_file_info(session, file_id)

        # 刷新预签名 URL
        storage = FileService._storage()
        url = storage.get_url(file_info.file_path)

        logger.debug(f"[文件服务] 文件详情: id={file_id}, name={file_info.original_name}")
        d = model_to_dict(file_info)
        d["url"] = url
        # 播放与缩略图 URL（仅转码完成后提供，与 Java FileInfoVO 对齐）
        d["playUrl"] = (
            f"/api/files/stream/{file_id}/master.m3u8"
            if file_info.transcode_status == "DONE" and file_info.hls_path
            else None
        )
        d["thumbnailUrl"] = (
            f"/api/files/thumbnail/{file_id}" if file_info.thumbnail_path else None
        )
        return d

    # ----------------------------------------------------------------
    # 内部辅助方法
    # ----------------------------------------------------------------

    @staticmethod
    async def _get_file_info(
        session: AsyncSession, file_id: int
    ) -> FileInfo:
        """从数据库获取一条未删除的文件记录，若不存在则抛出 404 异常。

        Args:
            session: 数据库异步会话对象
            file_id: 文件记录 ID

        Returns:
            FileInfo ORM 对象

        Raises:
            NotFoundException: 当文件不存在或已被删除时抛出
        """
        stmt = select(FileInfo).where(
            and_(FileInfo.id == file_id, FileInfo.deleted == 0)
        )
        result = await session.execute(stmt)
        file_info = result.scalar_one_or_none()
        if file_info is None:
            logger.warning(f"[文件服务] 文件不存在: id={file_id}")
            raise NotFoundException("文件不存在或已被删除")
        return file_info
