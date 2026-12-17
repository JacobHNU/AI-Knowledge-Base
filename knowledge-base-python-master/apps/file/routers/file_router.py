"""文件管理 REST API 路由 - 与 Java FileController 完全对应。

提供文件的完整生命周期管理接口：
  上传:
    POST /files/upload             单文件上传
    POST /files/upload/multiple    多文件上传
    POST /files/upload/batch       批量上传（别名）
    POST /files/upload-from-url    从 URL 上传文件（NEW - 与 Java 对齐）
  下载/预览:
    GET  /files/download/{id}      下载文件
    GET  /files/preview/{id}       预览文件信息
    GET  /files/stream/{id}        流式播放（支持 HTTP Range）
    GET  /files/stream/{id}/master.m3u8  HLS 播放列表
    GET  /files/stream/{id}/{segment}    HLS 分片 / 子播放列表
    GET  /files/thumbnail/{id}     获取视频缩略图
 转码:
    POST /files/convert/{id}       提交音视频 HLS 转码任务（异步）
 删除:
    DELETE /files/{id}             删除单个文件
    DELETE /files/batch            批量删除文件（NEW - 与 Java 对齐）
  查询:
    GET  /files/page               分页查询文件列表
    GET  /files/{id}               获取文件详情
"""
from __future__ import annotations

import asyncio
from typing import List
from typing import Set

from fastapi import APIRouter, Body, Depends, Path, Query, Request, UploadFile, File as FileParam
from fastapi.responses import StreamingResponse, Response
from loguru import logger

from common.result import Result, ResultCode
from common.exceptions import BusinessException
from common.deps import get_current_user, UserContext
from common.operation_log import operation_log
from apps.file.schemas.file import (
    FileUploadResponse,
    FileInfoVO,
    FileQueryDTO,
    FileBatchDeleteDTO,
    FileUploadFromUrlDTO,
)
from apps.file.services.file_service import FileService
from apps.file.services.media_service import MediaService
from apps.file.mq.transcode import transcode_mq

router = APIRouter()

# 可复用的认证依赖
_CurrentUser = Depends(get_current_user)

# 持有转码后台任务引用，防止被垃圾回收提前取消（MQ 不可用时的回退路径）
_transcode_tasks: Set[asyncio.Task] = set()


def _spawn_transcode(file_id: int, target_format: str = "hls") -> None:
    """在进程内后台执行转码（RabbitMQ 不可用时的回退方案）。"""
    task = asyncio.create_task(MediaService.handle_transcode(file_id, target_format))
    _transcode_tasks.add(task)
    task.add_done_callback(_transcode_tasks.discard)


def _extract_file_id(raw: str) -> int:
    """从路径参数中提取真实文件ID（对应 Java ``extractFileId``）。

    兼容 ``123``、``123.pdf``、``123.pdf/文件名`` 等写法：
    取第一个路径段、再去掉第一个点号之后的部分。

    Raises:
        BusinessException: 无法解析为合法数字时
    """
    first_segment = (raw or "").split("/")[0]
    real_id = first_segment.split(".")[0]
    try:
        return int(real_id)
    except (TypeError, ValueError):
        raise BusinessException(
            ResultCode.PARAM_INVALID, f"无效的文件ID格式: {raw}"
        )


# ------------------------------------------------------------------
# 上传
# ------------------------------------------------------------------


@router.post("/upload", response_model=Result[FileUploadResponse], summary="单文件上传")
@operation_log(module="文件管理", operation="上传文件", description="上传文件")
async def upload_file(
    file: UploadFile = FileParam(..., description="要上传的文件"),
    team_id: int | None = Query(None, description="团队ID"),
    user: UserContext = _CurrentUser,
) -> Result[FileUploadResponse]:
    """上传单个文件。

    完整流程:
      1. 读取文件内容并校验大小
      2. 生成唯一的存储路径
      3. 检测 MIME 类型和文件分类
      4. 上传到 S3 兼容存储
      5. 持久化元数据到数据库

    Args:
        file: 要上传的文件对象
        team_id: 所属团队 ID（可选）
        user: 当前登录用户上下文

    Returns:
        包含文件元数据和访问 URL 的上传响应
    """
    logger.info(f"[文件路由] 单文件上传: name={file.filename}, user_id={user.user_id}")
    try:
        result = await FileService.upload_file(
            file=file,
            uploader_id=user.user_id,
            uploader_name=user.username,
            team_id=team_id,
        )
        logger.info(f"[文件路由] 单文件上传成功: id={result.id}, name={result.originalName}")
        return Result.success(data=result, message="文件上传成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 文件上传失败: {exc}", exc_info=True)
        raise BusinessException(
            code=ResultCode.FILE_UPLOAD_FAILED,
            message=f"文件上传失败: {exc}",
        )


@router.post("/upload/multiple", response_model=Result[List[FileUploadResponse]], summary="多文件上传")
async def upload_multiple_files(
    files: List[UploadFile] = FileParam(..., description="要上传的多个文件"),
    team_id: int | None = Query(None, description="团队ID"),
    user: UserContext = _CurrentUser,
) -> Result[List[FileUploadResponse]]:
    """上传多个文件。

    批量上传请求中的所有文件，单个文件失败不影响其他文件上传。

    Args:
        files: 要上传的文件列表
        team_id: 所属团队 ID（可选）
        user: 当前登录用户上下文

    Returns:
        上传结果列表（成功和失败的信息汇总）
    """
    logger.info(f"[文件路由] 多文件上传: count={len(files)}, user_id={user.user_id}")
    if not files:
        raise BusinessException(code=ResultCode.PARAM_ERROR, message="请选择要上传的文件")

    try:
        results = []
        errors = []
        for file in files:
            try:
                result = await FileService.upload_file(
                    file=file,
                    uploader_id=user.user_id,
                    uploader_name=user.username,
                    team_id=team_id,
                )
                results.append(result)
            except Exception as exc:
                logger.error(f"[文件路由] 多文件上传中单个文件失败: {file.filename}, error={exc}")
                errors.append({"file_name": file.filename, "error": str(exc)})

        if errors and not results:
            raise BusinessException(
                code=ResultCode.FILE_UPLOAD_FAILED,
                message=f"所有文件上传失败: {len(errors)} 个错误",
            )
        logger.info(f"[文件路由] 多文件上传完成: 成功={len(results)}, 失败={len(errors)}")
        return Result.success(
            data=results,
            message=f"成功上传 {len(results)} 个文件"
            + (f"，{len(errors)} 个文件失败" if errors else ""),
        )
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 多文件上传失败: {exc}", exc_info=True)
        raise BusinessException(
            code=ResultCode.FILE_UPLOAD_FAILED,
            message=f"文件上传失败: {exc}",
        )


@router.post("/upload/batch", response_model=Result[List[FileUploadResponse]], summary="批量上传")
@operation_log(module="文件管理", operation="批量上传", description="批量上传文件")
async def batch_upload(
    files: List[UploadFile] = FileParam(..., description="批量上传的文件"),
    team_id: int | None = Query(None, description="团队ID"),
    user: UserContext = _CurrentUser,
) -> Result[List[FileUploadResponse]]:
    """批量上传（别名端点，与 /upload/multiple 行为一致）。

    Args:
        files: 要上传的文件列表
        team_id: 所属团队 ID（可选）
        user: 当前登录用户上下文

    Returns:
        上传结果列表
    """
    logger.info(f"[文件路由] 批量上传: count={len(files)}, user_id={user.user_id}")
    return await upload_multiple_files(files=files, team_id=team_id, user=user)


@router.post("/upload-from-url", response_model=Result[FileUploadResponse], summary="从URL上传文件")
@operation_log(module="文件管理", operation="URL转换", description="从URL转换图片")
async def upload_from_url(
    dto: FileUploadFromUrlDTO,
    user: UserContext = _CurrentUser,
) -> Result[FileUploadResponse]:
    """从远程 URL 下载文件并上传到系统存储。

    与 Java 后端 POST /files/upload-from-url 端点对齐。

    流程:
      1. 从指定的远程 URL 下载文件内容
      2. 生成唯一存储路径并上传到 S3
      3. 持久化文件元数据

    Args:
        dto: 上传请求体，包含源 URL 和可选的自定义文件名
        user: 当前登录用户上下文

    Returns:
        包含文件元数据和访问 URL 的上传响应
    """
    logger.info(f"[文件路由] 从URL上传: url={dto.url}, file_name={dto.file_name}, user_id={user.user_id}")
    try:
        result = await FileService.upload_from_url(
            url=dto.url,
            uploader_id=user.user_id,
            uploader_name=user.username,
            file_name=dto.file_name,
        )
        logger.info(f"[文件路由] URL上传成功: id={result.file_id}, name={result.original_name}")
        return Result.success(data=result, message="从URL上传成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] URL上传失败: {exc}", exc_info=True)
        raise BusinessException(
            code=ResultCode.FILE_UPLOAD_FAILED,
            message=f"从URL上传失败: {exc}",
        )


# ------------------------------------------------------------------
# 下载
# ------------------------------------------------------------------


@router.get("/download/{file_id}", summary="下载文件")
@operation_log(module="文件管理", operation="下载文件", description="下载文件")
async def download_file(
    file_id: str = Path(..., description="文件ID（可带扩展名，如 123 或 123.pdf）"),
    user: UserContext = _CurrentUser,
):
    """根据文件 ID 下载文件内容（对应 Java ``GET /files/download/{fileId}/**``）。

    返回带 Content-Disposition 头的 HTTP 响应，浏览器将自动触发下载。
    路径参数兼容三种写法：``123``、``123.pdf``、``123.pdf/文件名.pdf``
    （与 Java ``extractFileId`` 一致：取第一个点号之前的部分作为真实文件ID）。

    Args:
        file_id: 文件 ID（可带扩展名）
        user: 当前登录用户上下文

    Returns:
        文件二进制内容的 HTTP 响应
    """
    return await _serve_download(_extract_file_id(file_id), user)


@router.get("/download/{file_id:path}", summary="下载文件（通配路径）")
@operation_log(module="文件管理", operation="下载文件", description="下载文件")
async def download_file_wildcard(
    file_id: str = Path(..., description="文件ID（可带扩展名与额外路径段）"),
    user: UserContext = _CurrentUser,
):
    """下载文件 —— 支持 Java ``/download/{fileId}/**`` 的多段通配路径。

    例如 ``/files/download/123.pdf/任选文件名.pdf`` 会取 ``123`` 作为真实文件ID。
    """
    return await _serve_download(_extract_file_id(file_id), user)


async def _serve_download(real_file_id: int, user: UserContext) -> Response:
    """下载文件的公共实现（供普通路径与通配路径复用）。"""
    logger.info(f"[文件路由] 下载文件: id={real_file_id}, user_id={user.user_id}")
    try:
        content, original_name, mime_type = await FileService.download_file(real_file_id)
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 文件下载失败: id={real_file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"文件下载失败: {exc}")

    # 构建 RFC 5987 标准的 Content-Disposition 头
    from urllib.parse import quote

    encoded_name = quote(original_name, safe="")
    content_disposition = (
        f"attachment; filename*=UTF-8''{encoded_name}; filename=\"{original_name}\""
    )

    logger.info(
        f"[文件路由] 文件下载完成: id={real_file_id}, name={original_name}, size={len(content)}"
    )
    return Response(
        content=content,
        media_type=mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": content_disposition,
            "Content-Length": str(len(content)),
        },
    )


# ------------------------------------------------------------------
# 预览
# ------------------------------------------------------------------


@router.get("/preview/{file_id}", response_model=Result[dict], summary="预览文件")
async def preview_file(
    file_id: str = Path(..., description="文件ID（可带扩展名，如 123 或 123.pdf）"),
    user: UserContext = _CurrentUser,
) -> Result[dict]:
    """返回文件预览信息（对应 Java ``GET /files/preview/{fileId}``）。

    对于图片/视频/音频文件，返回可直接内联渲染的预签名 URL。
    对于文档文件，返回预览 URL 由前端决定渲染方式。

    Args:
        file_id: 文件 ID（可带扩展名）
        user: 当前登录用户上下文

    Returns:
        包含 URL、MIME 类型和内联标志的预览信息
    """
    real_file_id = _extract_file_id(file_id)
    logger.info(f"[文件路由] 预览文件: id={real_file_id}, user_id={user.user_id}")
    try:
        preview_info = await FileService.preview_file(real_file_id)
        logger.info(
            f"[文件路由] 预览信息获取成功: id={real_file_id}, "
            f"category={preview_info.get('fileCategory')}"
        )
        return Result.success(data=preview_info, message="获取预览信息成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 预览失败: id={real_file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"预览失败: {exc}")


@router.get("/preview/{file_id:path}", summary="预览文件内容（通配路径）")
async def preview_file_content(
    file_id: str = Path(..., description="文件ID（可带扩展名与额外路径段）"),
    user: UserContext = _CurrentUser,
):
    """直接返回文件内容用于内联预览（对应 Java ``GET /files/preview/{fileId}/**``）。

    与 ``GET /preview/{fileId}``（返回 JSON 预览信息）不同，本端点**返回文件字节流**，
    以 ``inline`` 方式呈现，便于浏览器/前端直接渲染。

    注意：仅在路径包含额外段（``/preview/123.png/xxx``）时才会命中本端点；
    单段路径（``/preview/123``、``/preview/123.png``）由上一个端点处理。
    """
    real_file_id = _extract_file_id(file_id)
    logger.info(
        f"[文件路由] 预览文件内容: id={real_file_id}, raw={file_id}, user={user.user_id}"
    )
    try:
        content, original_name, mime_type = await FileService.download_file(real_file_id)
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 预览内容失败: id={real_file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"预览失败: {exc}")

    from urllib.parse import quote

    encoded_name = quote(original_name, safe="")
    return Response(
        content=content,
        media_type=mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{encoded_name}",
            "Content-Length": str(len(content)),
        },
    )


# ------------------------------------------------------------------
# 流式播放（支持 HTTP Range 断点续传）
# ------------------------------------------------------------------


@router.get("/stream/{file_id}", summary="流式播放文件")
async def stream_file(
    file_id: int = Path(..., ge=1, description="文件ID"),
    request: Request = None,
    user: UserContext = _CurrentUser,
):
    """流式播放文件，支持 HTTP Range 断点续传。

    适用于视频/音频播放场景，浏览器拖动进度条时将发送 Range 请求。
    有 Range 头时返回 HTTP 206 Partial Content，否则返回 200。

    Args:
        file_id: 文件记录 ID
        request: FastAPI Request 对象（用于提取 Range 请求头）
        user: 当前登录用户上下文

    Returns:
        流式 HTTP 响应
    """
    range_header = request.headers.get("range") if request else None
    logger.info(f"[文件路由] 流式播放: id={file_id}, has_range={'yes' if range_header else 'no'}")

    try:
        body, content_length, mime_type, content_range, status_code = await FileService.stream_file(
            file_id, range_header=range_header
        )
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 流式播放失败: id={file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"文件流播放失败: {exc}")

    headers = {
        "Content-Type": mime_type or "application/octet-stream",
        "Content-Length": str(content_length),
        "Accept-Ranges": "bytes",
    }
    if content_range:
        headers["Content-Range"] = content_range

    return StreamingResponse(
        body.iter_chunks(),
        status_code=status_code,
        media_type=mime_type or "application/octet-stream",
        headers=headers,
    )


# ------------------------------------------------------------------
# HLS 流媒体（与 Java FileController 对齐）
# 说明：master.m3u8 路由必须声明在 {segment:path} 之前
# ------------------------------------------------------------------


@router.get("/stream/{file_id}/master.m3u8", summary="HLS播放列表")
async def hls_playlist(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user: UserContext = _CurrentUser,
):
    """获取 HLS master 播放列表（对应 Java ``streamMasterPlaylist``）。"""
    logger.info(f"[文件路由] HLS播放列表请求: id={file_id}, user={user.user_id}")
    file_info = await MediaService.get_file_record(file_id)
    if not file_info.hls_path:
        raise BusinessException(code=ResultCode.NOT_FOUND, message="HLS播放列表不存在")

    key = f"{file_info.hls_path}/master.m3u8"
    try:
        data = await asyncio.to_thread(MediaService._storage().download, key)
    except Exception as exc:
        logger.error(f"[文件路由] HLS播放列表下载失败: key={key}, error={exc}")
        raise BusinessException(code=ResultCode.NOT_FOUND, message="HLS播放列表不存在")

    return Response(
        content=data,
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/stream/{file_id}/{segment:path}", summary="HLS分片/子播放列表")
async def hls_segment(
    file_id: int = Path(..., ge=1, description="文件ID"),
    segment: str = Path(..., description="分片或子播放列表路径，如 360p/000.ts"),
    user: UserContext = _CurrentUser,
):
    """获取 HLS TS 分片 / 子级 m3u8（对应 Java ``streamSegment``）。

    ``segment`` 使用 ``path`` 转换器以支持 ``360p/000.ts`` 这类带斜杠的路径。
    """
    logger.info(f"[文件路由] HLS分片请求: id={file_id}, segment={segment}")
    file_info = await MediaService.get_file_record(file_id)
    if not file_info.hls_path:
        raise BusinessException(code=ResultCode.NOT_FOUND, message="HLS分片不存在")

    key = f"{file_info.hls_path}/{segment}"
    try:
        data = await asyncio.to_thread(MediaService._storage().download, key)
    except Exception as exc:
        logger.error(f"[文件路由] HLS分片下载失败: key={key}, error={exc}")
        raise BusinessException(code=ResultCode.NOT_FOUND, message="HLS分片不存在")

    content_type = (
        "application/vnd.apple.mpegurl" if segment.endswith(".m3u8") else "video/mp2t"
    )
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "max-age=86400, public"},
    )


# ------------------------------------------------------------------
# 缩略图（与 Java FileController.getThumbnail 对齐）
# ------------------------------------------------------------------


@router.get("/thumbnail/{file_id}", summary="获取缩略图")
async def get_thumbnail(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user: UserContext = _CurrentUser,
):
    """获取视频缩略图（对应 Java ``getThumbnail``）。

    缩略图由 FFmpeg 在转码流程中生成并上传，路径存于 ``thumbnail_path``。
    """
    logger.info(f"[文件路由] 缩略图请求: id={file_id}, user={user.user_id}")
    file_info = await MediaService.get_file_record(file_id)
    if not file_info.thumbnail_path:
        raise BusinessException(code=ResultCode.NOT_FOUND, message="缩略图不存在")

    try:
        data = await asyncio.to_thread(
            MediaService._storage().download, file_info.thumbnail_path
        )
    except Exception as exc:
        logger.error(f"[文件路由] 缩略图下载失败: id={file_id}, error={exc}")
        raise BusinessException(code=ResultCode.NOT_FOUND, message="缩略图不存在")

    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "max-age=86400, public"},
    )


# ------------------------------------------------------------------
# 转码任务提交（与 Java FileController.convertFileFormat 对齐）
# ------------------------------------------------------------------


@router.post("/convert/{file_id}", summary="提交音视频转码任务")
@operation_log(module="文件管理", operation="格式转换", description="文件格式转换")
async def convert_file_format(
    file_id: int = Path(..., ge=1, description="文件ID"),
    target_format: str = Query("hls", description="目标格式，固定为 hls"),
    user: UserContext = _CurrentUser,
) -> Result:
    """提交音视频 HLS 转码任务（异步）。

    与 Java ``POST /files/convert/{fileId}`` 对齐：
    1. 校验是否为音视频文件
    2. 状态置为 PENDING 并发布转码消息到 RabbitMQ
    3. MQ 不可用时回退为进程内后台任务（保证功能可用）

    转码完成后可通过 ``GET /files/{id}`` 查看
    ``transcodeStatus`` / ``playUrl`` / ``thumbnailUrl``。
    """
    logger.info(
        f"[文件路由] 提交转码任务: id={file_id}, target={target_format}, user={user.user_id}"
    )
    file_info = await MediaService.get_file_record(file_id)
    if (file_info.file_type or "").lower() not in ("video", "audio"):
        return Result.error(message="仅音视频文件支持格式转换").model_dump()

    if not MediaService.ffmpeg_available():
        return Result.error(
            message="HLS转码服务不可用，请安装 ffmpeg 后重试"
        ).model_dump()

    await MediaService.update_transcode_status(file_id, MediaService.STATUS_PENDING)

    published = await transcode_mq.publish(file_id, target_format)
    if not published:
        logger.warning(f"[文件路由] MQ 不可用，转码任务回退为后台执行: id={file_id}")
        _spawn_transcode(file_id, target_format)

    return Result.success(data=file_id, message="转码任务已提交").model_dump()


# ------------------------------------------------------------------
# 删除
# ------------------------------------------------------------------


@router.delete("/batch", response_model=Result, summary="批量删除文件")
@operation_log(module="文件管理", operation="批量删除", description="批量删除文件")
async def batch_delete_files(
    dto: FileBatchDeleteDTO,
    user: UserContext = _CurrentUser,
) -> Result:
    """批量删除文件（软删除）。

    与 Java 后端 DELETE /files/batch 端点对齐。

    Args:
        dto: 批量删除请求体，包含文件 ID 列表
        user: 当前登录用户上下文

    Returns:
        包含删除数量的操作结果
    """
    logger.info(f"[文件路由] 批量删除文件: ids={dto.ids}, user_id={user.user_id}")
    try:
        success_count = await FileService.batch_delete(dto.ids)
        logger.info(f"[文件路由] 批量删除完成: 成功={success_count}/{len(dto.ids)}")
        return Result.success(
            data={"deleted": success_count, "total": len(dto.ids)},
            message=f"成功删除 {success_count} 个文件",
        )
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 批量删除失败: {exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"批量删除失败: {exc}")


@router.delete("/{file_id}", response_model=Result, summary="删除文件")
@operation_log(module="文件管理", operation="删除文件", description="删除文件")
async def delete_file(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user: UserContext = _CurrentUser,
) -> Result:
    """删除单个文件（S3 + 数据库软删除）。

    同时从 S3 存储和数据库中移除文件。

    Args:
        file_id: 要删除的文件记录 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[文件路由] 删除文件: id={file_id}, user_id={user.user_id}")
    try:
        await FileService.delete_file(file_id)
        logger.info(f"[文件路由] 文件删除成功: id={file_id}")
        return Result.success(message="文件删除成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 文件删除失败: id={file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"文件删除失败: {exc}")


# ------------------------------------------------------------------
# 查询 / 列表
# ------------------------------------------------------------------


# ------------------------------------------------------------------
# POST /page  -- 分页查询（Java 形式：请求体携带查询条件）
# ------------------------------------------------------------------


@router.post("/page", response_model=Result, summary="分页查询文件列表（请求体）")
async def page_files_by_body(
    query: FileQueryDTO,
    user: UserContext = _CurrentUser,
) -> Result:
    """分页查询文件列表（对应 Java ``POST /files/page``）。

    与 ``GET /page`` 语义完全一致，只是查询条件通过请求体（``FileQueryDTO``）
    传递，保持与 Java 端点的方法/参数形式一致。
    """
    logger.info(
        f"[文件路由] 分页查询文件(body): current={query.current}, size={query.size}, "
        f"category={query.file_category}, keyword={query.keyword}"
    )
    try:
        page_result = await FileService.page_files(query, user_id=user.user_id)
        return Result.success(data=page_result, message="查询成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 分页查询失败(body): {exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"查询失败: {exc}")


# ------------------------------------------------------------------
# POST /convert-url  -- 从 URL 转换图片（Java 形式）
# ------------------------------------------------------------------


@router.post("/convert-url", summary="从URL转换图片")
@operation_log(module="文件管理", operation="URL转换", description="从URL转换图片")
async def convert_from_url(
    image_url: str = Query(..., alias="imageUrl", description="外部图片URL"),
    user: UserContext = _CurrentUser,
) -> Result:
    """下载外部图片并转存到系统（对应 Java ``POST /files/convert-url``）。

    返回结构对齐 Java ``UrlConvertResponse``：
    ``{originalUrl, newUrl, success, errorMessage}``
    """
    logger.info(f"[文件路由] URL转换请求: url={image_url}, user={user.user_id}")
    result = await FileService.convert_from_url(
        image_url, uploader_id=user.user_id, uploader_name=user.username
    )
    return Result.success(
        data=result, message="转换成功" if result.get("success") else "转换失败"
    ).model_dump()


# ------------------------------------------------------------------
# POST /batch-convert  -- 批量转换图片 URL（Java 形式）
# ------------------------------------------------------------------


@router.post("/batch-convert", summary="批量转换图片URL")
@operation_log(module="文件管理", operation="批量转换", description="批量转换图片URL")
async def batch_convert_urls(
    image_urls: List[str] = Body(..., description="外部图片URL列表"),
    user: UserContext = _CurrentUser,
) -> Result:
    """批量下载外部图片并转存到系统（对应 Java ``POST /files/batch-convert``）。

    请求体为 URL 字符串数组；返回结构对齐 Java ``BatchConvertResponse``：
    ``{urlMappings, errorMappings, successCount, failureCount}``
    """
    logger.info(
        f"[文件路由] 批量URL转换请求: count={len(image_urls)}, user={user.user_id}"
    )
    result = await FileService.batch_convert_urls(
        image_urls, uploader_id=user.user_id, uploader_name=user.username
    )
    return Result.success(data=result, message="批量转换完成").model_dump()


# ------------------------------------------------------------------
# 查询 / 列表
# ------------------------------------------------------------------


@router.get("/page", response_model=Result, summary="分页查询文件列表")
async def page_files(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    file_category: str | None = Query(None, description="按文件分类筛选: document/image/video/audio/other"),
    keyword: str | None = Query(None, description="按文件名关键字模糊搜索"),
    user: UserContext = _CurrentUser,
) -> Result:
    """分页查询文件列表。

    支持按文件分类和关键字进行筛选过滤。
    权限控制: 当前用户仅可查看"自己的文件"和"公开文件"。

    Args:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-100
        file_category: 按文件分类筛选（可选）
        keyword: 按文件名关键字搜索（可选）
        user: 当前登录用户上下文

    Returns:
        分页文件列表的统一响应
    """
    query = FileQueryDTO(
        current=current,
        size=size,
        file_category=file_category,
        keyword=keyword,
    )
    logger.info(f"[文件路由] 分页查询文件: current={current}, size={size}, category={file_category}, keyword={keyword}")
    try:
        page_result = await FileService.page_files(query, user_id=user.user_id)
        logger.info(f"[文件路由] 分页查询完成: total={page_result.total}")
        return Result.success(data=page_result, message="查询成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 分页查询失败: {exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"查询失败: {exc}")


# ------------------------------------------------------------------
# 获取单个文件信息
# ------------------------------------------------------------------


@router.get("/{file_id}", response_model=Result[FileInfoVO], summary="获取文件信息")
async def get_file_info(
    file_id: int = Path(..., ge=1, description="文件ID"),
    user: UserContext = _CurrentUser,
) -> Result[FileInfoVO]:
    """根据 ID 获取文件元数据（不下载文件内容）。

    返回的文件信息中包含刷新后的预签名 URL。

    Args:
        file_id: 文件记录 ID
        user: 当前登录用户上下文

    Returns:
        文件详情视图对象
    """
    logger.info(f"[文件路由] 获取文件信息: id={file_id}")
    try:
        vo = await FileService.get_file_info_by_id(file_id)
        logger.info(f"[文件路由] 文件信息获取成功: id={file_id}, name={vo.original_name}")
        return Result.success(data=vo, message="查询成功")
    except BusinessException:
        raise
    except Exception as exc:
        logger.error(f"[文件路由] 获取文件信息失败: id={file_id}, error={exc}", exc_info=True)
        raise BusinessException(code=ResultCode.ERROR, message=f"查询文件信息失败: {exc}")
