"""媒体处理服务 - 对应 Java ``MediaServiceImpl``。

通过命令行调用 ``ffmpeg`` / ``ffprobe`` 实现：

1. **元数据提取**（``probe_media_info``）—— 时长/分辨率/码率/编解码器
2. **HLS 多码率转码**（``transcode_to_hls``）—— 360p + 720p，输出
   ``master.m3u8`` 与各级 ``index.m3u8`` / ``*.ts`` 分片
3. **缩略图生成**（``generate_thumbnail``）—— 关键帧截图（jpg）
4. **转码状态维护**（``update_transcode_status``）—— PENDING/PROCESSING/DONE/FAILED

产物统一上传到 S3 兼容存储（RustFS/MinIO），路径规则与 Java 一致：
    HLS：   {原文件路径去扩展名}/hls/master.m3u8
    缩略图： {原文件路径去扩展名}/thumbnail.jpg

ffmpeg 不可用时不抛异常崩溃，而是抛出业务异常提示安装，
与 Java ``MediaServiceImpl`` 的行为保持一致。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import select, and_

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from config import settings
from apps.file.models import FileInfo
from apps.file.storage import S3Storage

# 转码状态（与 Java 一致）
STATUS_PENDING = "PENDING"
STATUS_PROCESSING = "PROCESSING"
STATUS_DONE = "DONE"
STATUS_FAILED = "FAILED"

# 多码率档位： (目录名, 宽, 高, CRF, 音频码率kbps)
HLS_LADDER = (
    ("360p", 640, 360, 28, 64),
    ("720p", 1280, 720, 23, 128),
)

# Master 播放列表（与 Java generateMasterPlaylist 完全一致）
MASTER_PLAYLIST = (
    "#EXTM3U\n"
    "#EXT-X-STREAM-INF:BANDWIDTH=600000,RESOLUTION=640x360\n"
    "360p/index.m3u8\n"
    "#EXT-X-STREAM-INF:BANDWIDTH=1500000,RESOLUTION=1280x720\n"
    "720p/index.m3u8\n"
)


def _resolve_binary(path: str) -> Optional[str]:
    """解析 ffmpeg/ffprobe 可执行文件路径（支持 PATH 命令名与绝对路径）。"""
    if not path:
        return None
    if os.path.isabs(path):
        return path if os.path.exists(path) else None
    return shutil.which(path)


def _format_seconds(seconds: int) -> str:
    """秒数格式化为 HH:MM:SS（对应 Java formatTime）。"""
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"


class MediaService:
    """音视频处理服务（ffmpeg / ffprobe）。"""

    DB_NAME = "file"

    # ------------------------------------------------------------------
    # 通用能力
    # ------------------------------------------------------------------

    @staticmethod
    def ffmpeg_available() -> bool:
        """ffmpeg 是否可用。"""
        return settings.ffmpeg_enabled and _resolve_binary(settings.ffmpeg_path) is not None

    @staticmethod
    def ffprobe_available() -> bool:
        """ffprobe 是否可用。"""
        return settings.ffmpeg_enabled and _resolve_binary(settings.ffprobe_path) is not None

    @staticmethod
    def _storage() -> S3Storage:
        return S3Storage.get_instance()

    @staticmethod
    async def get_file_record(file_id: int) -> FileInfo:
        """获取未删除的文件记录（不存在则抛 404）。"""
        async with db_manager.get_file_session() as session:
            result = await session.execute(
                select(FileInfo).where(
                    and_(FileInfo.id == file_id, FileInfo.deleted == 0)
                )
            )
            file_info = result.scalar_one_or_none()
        if file_info is None:
            raise NotFoundException("文件不存在或已被删除")
        return file_info

    @staticmethod
    async def update_transcode_status(
        file_id: int, status: Optional[str] = None, **extra: Any
    ) -> None:
        """更新转码状态（可选）及媒体元数据字段。

        ``status`` 为 None 时只更新 ``extra`` 中的字段，不改动转码状态。
        """
        async with db_manager.get_file_session() as session:
            result = await session.execute(
                select(FileInfo).where(FileInfo.id == file_id)
            )
            file_info = result.scalar_one_or_none()
            if file_info is None:
                logger.warning(f"[媒体服务] 更新转码状态失败（文件不存在）: id={file_id}")
                return
            if status is not None:
                file_info.transcode_status = status
            for key, value in extra.items():
                if hasattr(file_info, key):
                    setattr(file_info, key, value)
            await session.flush()
        logger.info(
            f"[媒体服务] 文件媒体字段更新: id={file_id}, status={status}, extra={list(extra)}"
        )

    @staticmethod
    def _is_media_file(file_info: FileInfo) -> bool:
        """是否为音视频文件（对应 Java isMediaFile）。"""
        return (file_info.file_type or "").lower() in ("video", "audio")

    # ------------------------------------------------------------------
    # 子进程调用
    # ------------------------------------------------------------------

    @staticmethod
    async def _run_command(cmd: list, timeout: int) -> Tuple[int, str, str]:
        """异步执行外部命令，返回 (exit_code, stdout, stderr)。超时则终止进程。"""
        logger.info(f"[媒体服务] 执行命令: {' '.join(cmd)}")
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            raise BusinessException(f"媒体处理超时（{timeout}s）")
        return (
            process.returncode or 0,
            (stdout or b"").decode("utf-8", "ignore"),
            (stderr or b"").decode("utf-8", "ignore"),
        )

    @staticmethod
    async def _download_to_temp(file_info: FileInfo) -> Path:
        """从对象存储下载原文件到本地临时文件。"""
        extension = (file_info.file_extension or "tmp").lstrip(".")
        storage = MediaService._storage()
        data = await asyncio.to_thread(storage.download, file_info.file_path)
        fd, tmp_path = tempfile.mkstemp(prefix="media_", suffix=f".{extension}")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        logger.info(f"[媒体服务] 原文件已下载到临时路径: {tmp_path} ({len(data)} bytes)")
        return Path(tmp_path)

    # ------------------------------------------------------------------
    # 元数据提取
    # ------------------------------------------------------------------

    @staticmethod
    async def probe_media_info(file_id: int) -> Dict[str, Any]:
        """提取媒体元数据（对应 Java ``probeMediaInfo``）。ffprobe 不可用时返回空字典。"""
        file_info = await MediaService.get_file_record(file_id)
        if not MediaService.ffprobe_available():
            logger.warning(
                f"[媒体服务] ffprobe 不可用（{settings.ffprobe_path}），跳过元数据提取: id={file_id}"
            )
            return {}

        temp_file: Optional[Path] = None
        try:
            temp_file = await MediaService._download_to_temp(file_info)
            code, stdout, stderr = await MediaService._run_command(
                [
                    _resolve_binary(settings.ffprobe_path),
                    "-v", "quiet",
                    "-print_format", "json",
                    "-show_format",
                    "-show_streams",
                    str(temp_file),
                ],
                timeout=30,
            )
            if code != 0:
                logger.error(f"[媒体服务] ffprobe 执行失败: id={file_id}, error={stderr[:500]}")
                return {}
            return MediaService._parse_ffprobe_output(stdout, file_id=file_id)
        except Exception as exc:
            logger.warning(f"[媒体服务] 提取媒体元数据异常（不影响主流程）: id={file_id}, error={exc}")
            return {}
        finally:
            MediaService._cleanup(temp_file)

    @staticmethod
    def _parse_ffprobe_output(raw_output: str, file_id: Optional[int] = None) -> Dict[str, Any]:
        """解析 ffprobe JSON 输出。（注意：本方法接收的是 stdout 内容）"""
        try:
            root = json.loads(raw_output) if raw_output.strip() else {}
        except json.JSONDecodeError:
            logger.warning("[媒体服务] 解析 ffprobe 输出失败（非 JSON）")
            return {}

        fmt = root.get("format") or {}
        streams = root.get("streams") or []

        duration = None
        if fmt.get("duration"):
            try:
                duration = int(float(fmt["duration"]))
            except (TypeError, ValueError):
                duration = None

        bitrate = None
        if fmt.get("bit_rate"):
            try:
                bitrate = int(fmt["bit_rate"]) // 1000  # bps → kbps
            except (TypeError, ValueError):
                bitrate = None

        resolution = None
        video_codec = None
        audio_codec = None
        for stream in streams:
            if stream.get("codec_type") == "video":
                width, height = stream.get("width"), stream.get("height")
                if width and height:
                    resolution = f"{width}x{height}"
                video_codec = stream.get("codec_name")
            elif stream.get("codec_type") == "audio":
                audio_codec = stream.get("codec_name")

        metadata = {
            "duration": duration,
            "resolution": resolution,
            "bitrate": bitrate,
            "videoCodec": video_codec,
            "audioCodec": audio_codec,
        }
        if file_id is not None:
            logger.info(f"[媒体服务] 元数据提取完成: id={file_id}, {metadata}")
        return metadata

    # ------------------------------------------------------------------
    # HLS 转码
    # ------------------------------------------------------------------

    @staticmethod
    async def transcode_to_hls(file_id: int) -> str:
        """将视频转码为 HLS 多码率（360p + 720p），返回 HLS 相对路径。

        对应 Java ``MediaServiceImpl.transcodeToHls``。
        """
        file_info = await MediaService.get_file_record(file_id)
        if not MediaService.ffmpeg_available():
            logger.warning(
                f"[媒体服务] ffmpeg 不可用（{settings.ffmpeg_path}），跳过HLS转码: id={file_id}"
            )
            raise BusinessException("HLS转码服务不可用，请安装 ffmpeg 后重试")

        ffmpeg = _resolve_binary(settings.ffmpeg_path)
        segment_time = settings.ffmpeg_hls_segment_time
        base_path = os.path.splitext(file_info.file_path)[0]
        hls_relative_path = f"{base_path}/hls"

        temp_file: Optional[Path] = None
        hls_dir: Optional[Path] = None
        try:
            temp_file = await MediaService._download_to_temp(file_info)
            hls_dir = Path(tempfile.mkdtemp(prefix=f"hls_{file_id}_"))
            logger.info(f"[媒体服务] 开始HLS转码: id={file_id}, temp={temp_file}")

            for quality, width, height, crf, audio_bitrate in HLS_LADDER:
                quality_dir = hls_dir / quality
                quality_dir.mkdir(parents=True, exist_ok=True)
                code, _, stderr = await MediaService._run_command(
                    [
                        ffmpeg,
                        "-i", str(temp_file),
                        "-c:v", "libx264",
                        "-preset", "fast",
                        "-crf", str(crf),
                        "-vf", f"scale={width}:{height}",
                        "-c:a", "aac",
                        "-b:a", f"{audio_bitrate}k",
                        "-hls_time", str(segment_time),
                        "-hls_list_size", "0",
                        "-hls_segment_filename", str(quality_dir / "%03d.ts"),
                        "-y",
                        str(quality_dir / "index.m3u8"),
                    ],
                    timeout=settings.ffmpeg_timeout_seconds,
                )
                if code != 0:
                    raise BusinessException(f"转码{height}P失败: {stderr[:500]}")
                logger.info(f"[媒体服务] {quality} 转码完成: id={file_id}")

            # 生成 master 播放列表
            (hls_dir / "master.m3u8").write_text(MASTER_PLAYLIST, encoding="utf-8")

            # 上传 HLS 产物
            await MediaService._upload_hls_files(hls_dir, hls_relative_path)

            # 更新数据库
            await MediaService.update_transcode_status(
                file_id, STATUS_DONE, hls_path=hls_relative_path
            )
            logger.info(f"[媒体服务] HLS转码完成: id={file_id}, hlsPath={hls_relative_path}")
            return hls_relative_path
        except BusinessException:
            raise
        except Exception as exc:
            logger.error(f"[媒体服务] HLS转码失败: id={file_id}, error={exc}", exc_info=True)
            raise BusinessException(f"HLS转码失败: {exc}")
        finally:
            MediaService._cleanup(temp_file)
            MediaService._cleanup_dir(hls_dir)

    @staticmethod
    async def _upload_hls_files(hls_dir: Path, hls_relative_path: str) -> None:
        """上传 master.m3u8 与各分辨率目录下的全部分片。"""
        storage = MediaService._storage()

        async def _upload(local: Path, key: str, content_type: str) -> None:
            data = await asyncio.to_thread(local.read_bytes)
            await asyncio.to_thread(
                storage.upload, data, key, content_type
            )

        master = hls_dir / "master.m3u8"
        await _upload(master, f"{hls_relative_path}/master.m3u8", "application/vnd.apple.mpegurl")

        for quality, *_ in HLS_LADDER:
            quality_dir = hls_dir / quality
            if not quality_dir.is_dir():
                continue
            for file in sorted(quality_dir.iterdir()):
                content_type = (
                    "application/vnd.apple.mpegurl"
                    if file.suffix == ".m3u8"
                    else "video/mp2t"
                )
                await _upload(
                    file, f"{hls_relative_path}/{quality}/{file.name}", content_type
                )

    # ------------------------------------------------------------------
    # 缩略图
    # ------------------------------------------------------------------

    @staticmethod
    async def generate_thumbnail(file_id: int) -> str:
        """从视频中截取关键帧生成缩略图，返回缩略图相对路径。

        对应 Java ``MediaServiceImpl.generateThumbnail``。
        """
        file_info = await MediaService.get_file_record(file_id)
        if not MediaService.ffmpeg_available():
            logger.warning(
                f"[媒体服务] ffmpeg 不可用（{settings.ffmpeg_path}），跳过缩略图生成: id={file_id}"
            )
            raise BusinessException("缩略图服务不可用，请安装 ffmpeg 后重试")

        ffmpeg = _resolve_binary(settings.ffmpeg_path)
        thumbnail_time = _format_seconds(settings.ffmpeg_thumbnail_time)
        base_path = os.path.splitext(file_info.file_path)[0]
        thumbnail_relative_path = f"{base_path}/thumbnail.jpg"

        temp_file: Optional[Path] = None
        thumb_file: Optional[Path] = None
        try:
            temp_file = await MediaService._download_to_temp(file_info)
            fd, thumb_tmp = tempfile.mkstemp(prefix="thumbnail_", suffix=".jpg")
            os.close(fd)
            thumb_file = Path(thumb_tmp)

            code, _, stderr = await MediaService._run_command(
                [
                    ffmpeg,
                    "-i", str(temp_file),
                    "-ss", thumbnail_time,
                    "-vframes", "1",
                    "-q:v", "2",
                    "-y",
                    str(thumb_file),
                ],
                timeout=60,
            )
            if code != 0:
                raise BusinessException(f"生成缩略图失败: {stderr[:500]}")

            data = await asyncio.to_thread(thumb_file.read_bytes)
            storage = MediaService._storage()
            await asyncio.to_thread(
                storage.upload, data, thumbnail_relative_path, "image/jpeg"
            )

            # 仅写入缩略图路径，不改变转码状态（避免覆盖已置为 DONE 的状态）
            await MediaService.update_transcode_status(
                file_id, thumbnail_path=thumbnail_relative_path
            )
            logger.info(
                f"[媒体服务] 缩略图生成完成: id={file_id}, path={thumbnail_relative_path}"
            )
            return thumbnail_relative_path
        except BusinessException:
            raise
        except Exception as exc:
            logger.error(f"[媒体服务] 缩略图生成失败: id={file_id}, error={exc}", exc_info=True)
            raise BusinessException(f"生成缩略图失败: {exc}")
        finally:
            MediaService._cleanup(temp_file)
            MediaService._cleanup(thumb_file)

    # ------------------------------------------------------------------
    # 异步任务编排（对应 Java TranscodeConsumer.handleTranscodeMessage）
    # ------------------------------------------------------------------

    @staticmethod
    async def handle_transcode(file_id: int, target_format: str = "hls") -> None:
        """执行完整转码流程：PROCESSING → HLS + 缩略图 → DONE / FAILED。"""
        logger.info(f"[媒体服务] 开始处理转码任务: id={file_id}, targetFormat={target_format}")
        try:
            await MediaService.update_transcode_status(file_id, STATUS_PROCESSING)

            # 元数据提取（ffprobe 可用时）
            metadata = await MediaService.probe_media_info(file_id)
            if metadata:
                await MediaService.update_transcode_status(
                    file_id,
                    STATUS_PROCESSING,
                    duration=metadata.get("duration"),
                    resolution=metadata.get("resolution"),
                    bitrate=metadata.get("bitrate"),
                )

            await MediaService.transcode_to_hls(file_id)
            await MediaService.generate_thumbnail(file_id)
            await MediaService.update_transcode_status(file_id, STATUS_DONE)
            logger.info(f"[媒体服务] 转码任务完成: id={file_id}")
        except Exception as exc:
            logger.error(f"[媒体服务] 转码任务失败: id={file_id}, error={exc}", exc_info=True)
            await MediaService.update_transcode_status(file_id, STATUS_FAILED)

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    @staticmethod
    def _cleanup(path: Optional[Path]) -> None:
        """删除临时文件。"""
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except Exception as exc:
                logger.warning(f"[媒体服务] 删除临时文件失败: {path}, error={exc}")

    @staticmethod
    def _cleanup_dir(path: Optional[Path]) -> None:
        """递归删除临时目录。"""
        if path is not None:
            try:
                shutil.rmtree(path, ignore_errors=True)
            except Exception as exc:
                logger.warning(f"[媒体服务] 删除临时目录失败: {path}, error={exc}")
