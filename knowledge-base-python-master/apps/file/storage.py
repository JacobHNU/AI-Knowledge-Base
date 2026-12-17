"""S3 兼容对象存储服务 - 与 Java S3Storage / MinIO 集成完全对应。

基于 boto3 库实现，支持对接 AWS S3、MinIO 和 RustFS（S3 兼容）等对象存储服务。
提供文件上传、下载、预签名 URL 生成、流式传输和元数据查询等功能。

支持的存储操作:
  - upload:         上传文件到 S3，返回预签名 URL
  - download:       从 S3 下载文件内容
  - get_url:        生成预签名下载 URL（有时效性）
  - get_public_url: 获取公开访问 URL（需 bucket 设置为 public-read）
  - delete:         删除 S3 对象
  - exists:         检查对象是否存在
  - stream:         流式读取对象（支持 HTTP Range 断点续传）
  - get_metadata:   获取对象元数据（ContentType、ContentLength 等）
"""
from __future__ import annotations

from typing import Optional, Dict, Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from loguru import logger

from config import settings


class S3Storage:
    """S3 兼容对象存储客户端。

    通过 boto3 库操作 S3 兼容的对象存储服务（AWS S3 / MinIO / RustFS）。
    采用单例模式和延迟初始化（lazy init），首次使用时才创建 boto3 客户端。

    属性:
        _client:     boto3 S3 客户端实例（延迟初始化）
        bucket:      目标存储桶名称
        _endpoint:   S3 兼容服务的端点 URL
    """

    _instance: Optional["S3Storage"] = None

    def __init__(self) -> None:
        """初始化 S3 存储客户端。

        _client 为 None，实际 boto3 客户端在首次访问 client 属性时延迟创建。
        """
        self._client = None
        self.bucket = settings.s3_bucket
        self._endpoint = settings.s3_endpoint
        logger.debug(f"[S3存储] 初始化: endpoint={self._endpoint}, bucket={self.bucket}")

    @classmethod
    def get_instance(cls) -> "S3Storage":
        """获取 S3Storage 单例实例。

        单例模式确保整个应用共享同一个 boto3 客户端连接池。

        Returns:
            S3Storage 全局单例实例
        """
        if cls._instance is None:
            cls._instance = cls()
            logger.info("[S3存储] 单例实例创建完成")
        return cls._instance

    @property
    def client(self):
        """延迟初始化获取 boto3 S3 客户端。

        首次调用时创建 boto3 客户端并确保目标存储桶存在。
        配置项包括:
          - endpoint_url: 自定义 S3 服务端点
          - 签名版本: s3v4（兼容 MinIO/RustFS）
          - 重试策略: 最多 3 次

        Returns:
            boto3 S3 客户端实例
        """
        if self._client is None:
            logger.info(f"[S3存储] 创建boto3客户端: endpoint={self._endpoint}")
            self._client = boto3.client(
                "s3",
                endpoint_url=self._endpoint,
                aws_access_key_id=settings.s3_access_key,
                aws_secret_access_key=settings.s3_secret_key,
                region_name=settings.s3_region,
                use_ssl=settings.s3_use_ssl,
                config=BotoConfig(
                    signature_version="s3v4",
                    retries={"max_attempts": 3, "mode": "standard"},
                ),
            )
            self._ensure_bucket()
        return self._client

    def _ensure_bucket(self) -> None:
        """确保目标存储桶存在，如果不存在则自动创建。

        使用 head_bucket 检查桶是否存在:
          - 如果返回 404/NoSuchBucket → 创建新桶
          - 其他 ClientError → 记录错误并抛出
        """
        try:
            self._client.head_bucket(Bucket=self.bucket)
            logger.debug(f"[S3存储] 存储桶已存在: '{self.bucket}'")
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code == "404" or error_code == "NoSuchBucket":
                logger.info(f"[S3存储] 创建存储桶: '{self.bucket}'")
                try:
                    self._client.create_bucket(Bucket=self.bucket)
                    logger.info(f"[S3存储] 存储桶创建成功: '{self.bucket}'")
                except ClientError as create_exc:
                    logger.error(f"[S3存储] 存储桶创建失败: {create_exc}")
                    raise
            else:
                logger.error(f"[S3存储] 检查存储桶时发生异常: {exc}")
                raise

    # ------------------------------------------------------------------
    # 核心操作
    # ------------------------------------------------------------------

    def upload(
        self,
        file_data: bytes,
        key: str,
        content_type: str = "application/octet-stream",
        metadata: Optional[Dict[str, str]] = None,
    ) -> str:
        """上传文件数据到对象存储并返回访问 URL。

        返回的 URL 形态由 ``settings.s3_public_url`` 决定（默认 True）：
        - **True（默认）**：返回稳定的公开直链 ``{endpoint}/{bucket}/{key}``。
          URL 会被业务长期保存（头像/封面/正文插图/文件元数据等），必须长期有效；
          预签名 URL 只有 1 小时有效期，存库后过期就会导致图片、文件打不开。
        - **False**：返回 1 小时有效的预签名 URL（适用于私有 bucket）。

        Args:
            file_data: 文件的二进制内容
            key: 对象存储键（路径），如 "2024/01/15/abc123.pdf"
            content_type: 文件的 MIME 类型
            metadata: 可选的自定义用户元数据键值对

        Returns:
            稳定的公开访问 URL（或按配置返回预签名 URL）
        """
        extra_args: Dict[str, Any] = {"ContentType": content_type}
        if metadata:
            extra_args["Metadata"] = metadata

        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=file_data,
            ContentType=content_type,
            Metadata=metadata or {},
        )
        logger.info(f"[S3存储] 文件上传成功: s3://{self.bucket}/{key} ({len(file_data)} bytes)")
        if settings.s3_public_url:
            return self.get_public_url(key)
        return self.get_url(key)

    @staticmethod
    def normalize_url(url: Optional[str]) -> Optional[str]:
        """把历史遗留的预签名 URL 归一化为稳定的公开直链。

        用于清理存量数据：早期版本会把带 ``X-Amz-Signature`` 的预签名 URL
        写进数据库，过期后失效，这里统一去掉签名查询串。
        """
        if not url:
            return url
        if (
            "X-Amz-Signature=" in url
            or "X-Amz-Expires=" in url
            or "X-Amz-Credential=" in url
        ):
            return url.split("?", 1)[0]
        return url

    def download(self, key: str) -> bytes:
        """从 S3 下载文件的完整内容。

        Args:
            key: 对象存储键（路径）

        Returns:
            文件的二进制内容
        """
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        content_length = resp.get("ContentLength", 0)
        logger.info(f"[S3存储] 文件下载成功: s3://{self.bucket}/{key} ({content_length} bytes)")
        return resp["Body"].read()

    def get_url(self, key: str, expires: int = 3600) -> str:
        """生成预签名 GET URL，用于临时文件下载/预览。

        预签名 URL 在有效期内无需认证即可访问文件。

        Args:
            key: 对象存储键（路径）
            expires: URL 有效期（秒），默认 3600（1 小时）

        Returns:
            预签名 URL 字符串
        """
        url = self.client.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires,
        )
        logger.debug(f"[S3存储] 生成预签名URL: key={key}, expires={expires}s")
        return url

    def get_public_url(self, key: str) -> str:
        """获取对象的公开直接访问 URL（需要 bucket 设置 public-read 策略）。

        Args:
            key: 对象存储键（路径）

        Returns:
            公开访问 URL 字符串
        """
        endpoint = self._endpoint.rstrip("/")
        return f"{endpoint}/{self.bucket}/{key}"

    def delete(self, key: str) -> bool:
        """从 S3 删除指定对象。

        删除操作失败不会抛出异常，而是返回 False。

        Args:
            key: 要删除的对象存储键（路径）

        Returns:
            True: 删除成功, False: 删除失败
        """
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
            logger.info(f"[S3存储] 对象删除成功: s3://{self.bucket}/{key}")
            return True
        except ClientError as exc:
            logger.error(f"[S3存储] 对象删除失败: key={key}, error={exc}")
            return False

    def exists(self, key: str) -> bool:
        """检查指定对象是否存在于 S3。

        使用 head_object 检查，不下载文件内容。

        Args:
            key: 对象存储键（路径）

        Returns:
            True: 对象存在, False: 对象不存在
        """
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            logger.debug(f"[S3存储] 对象存在: {key}")
            return True
        except ClientError:
            logger.debug(f"[S3存储] 对象不存在: {key}")
            return False

    def stream(
        self,
        key: str,
        range_header: Optional[str] = None,
    ):
        """流式读取 S3 对象，支持 HTTP Range 断点续传。

        适用于视频/音频文件的播放场景，支持拖动进度条。
        如果提供了 range_header（如 "bytes=0-1048575"），
        S3 将只返回指定范围的字节数据。

        Args:
            key: 对象存储键（路径）
            range_header: HTTP Range 请求头值（可选），如 "bytes=0-1048575"

        Returns:
            boto3 get_object 响应字典，包含流式 Body 和元数据
        """
        kwargs: Dict[str, Any] = {"Bucket": self.bucket, "Key": key}
        if range_header:
            kwargs["Range"] = range_header
            logger.debug(f"[S3存储] 流式读取(带Range): key={key}, range={range_header}")
        else:
            logger.debug(f"[S3存储] 流式读取(完整): key={key}")
        return self.client.get_object(**kwargs)

    def get_metadata(self, key: str) -> Optional[Dict[str, Any]]:
        """获取 S3 对象的元数据信息（不下载文件内容）。

        返回的元数据包括:
          - content_type:   文件 MIME 类型
          - content_length: 文件大小（字节）
          - etag:           文件 ETag 标识
          - last_modified:  最后修改时间
          - metadata:       用户自定义元数据

        Args:
            key: 对象存储键（路径）

        Returns:
            元数据字典，对象不存在时返回 None
        """
        try:
            resp = self.client.head_object(Bucket=self.bucket, Key=key)
            metadata = {
                "content_type": resp.get("ContentType"),
                "content_length": resp.get("ContentLength"),
                "etag": resp.get("ETag", "").strip('"'),
                "last_modified": resp.get("LastModified"),
                "metadata": resp.get("Metadata", {}),
            }
            logger.debug(f"[S3存储] 获取元数据成功: key={key}, size={metadata['content_length']}")
            return metadata
        except ClientError:
            logger.warning(f"[S3存储] 获取元数据失败(对象不存在): key={key}")
            return None
