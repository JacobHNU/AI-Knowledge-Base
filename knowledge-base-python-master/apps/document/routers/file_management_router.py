"""文件管理路由 - 匹配 Java FileManagementController 端点。

提供文档内嵌文件的完整管理功能：列表查询、详情查看、重命名、
软删除/批量删除、权限更新、下载统计、文件复制、上传、流媒体播放、
PPTX 预览及关键词搜索。

所有响应格式与 Java 后端完全一致，确保前端无缝对接。
"""

from fastapi import APIRouter, Body, Depends, Query, Request, Response, UploadFile, File as FileParam
from fastapi.responses import StreamingResponse
from loguru import logger
from typing import Optional, List

from common.result import Result, ResultCode, PageResult
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from apps.document.services.file_management_service import FileManagementService
from apps.document.services.document_service import DocumentService
from apps.document.schemas.file import FileMetadataVO, FileMetadataQueryDTO

router = APIRouter()


# ---------------------------------------------------------------------------
# GET /file-management/list  -- 分页文件列表
# ---------------------------------------------------------------------------

@router.get("/file-management/list")
async def list_files(
    current: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    originalName: Optional[str] = Query(default=None, max_length=255, description="按原文件名模糊搜索"),
    fileCategory: Optional[str] = Query(default=None, max_length=50, description="文件分类"),
    uploaderId: Optional[int] = Query(default=None, ge=1, description="上传者 ID"),
    teamId: Optional[int] = Query(default=None, ge=1, description="团队 ID"),
    storageType: Optional[str] = Query(default=None, max_length=20, description="存储类型"),
    sortField: Optional[str] = Query(default="created_at", description="排序字段"),
    sortOrder: Optional[str] = Query(default="desc", description="排序方向: asc/desc"),
    keyword: Optional[str] = Query(default=None, max_length=200, description="搜索关键词"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """分页查询文件列表，支持多种过滤条件。返回 JSON data 为扁平数组。"""
    logger.info(f"文件列表查询请求: user_id={user.user_id}, category={fileCategory}, keyword={keyword}")
    try:
        if keyword:
            page_result = await FileManagementService.search_files(
                keyword=keyword,
                current=current,
                size=size,
            )
            return Result.success(data=page_result.records, message="文件搜索完成").model_dump()

        query = FileMetadataQueryDTO(
            current=current,
            size=size,
            original_name=originalName,
            file_category=fileCategory,
            uploader_id=uploaderId,
            team_id=teamId,
            storage_type=storageType,
            sort_field=sortField,
            sort_order=sortOrder,
        )
        page_result = await FileManagementService.list_files(query)
        logger.info(f"文件列表查询成功: user_id={user.user_id}, total={page_result.total}")
        return Result.success(data=page_result.records, message="文件列表查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件列表查询失败: {e}")
        return Result.error(message="文件列表查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /file-management/list/{category}  -- 按分类查询文件列表
# ---------------------------------------------------------------------------

@router.get("/file-management/list/{category}")
async def list_files_by_category(
    category: str,
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    sortField: Optional[str] = Query(default="created_at"),
    sortOrder: Optional[str] = Query(default="desc"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """按文件分类查询文件列表。返回 JSON data 为扁平数组。"""
    logger.info(f"按分类查询文件: category={category}, user_id={user.user_id}")
    try:
        query = FileMetadataQueryDTO(
            current=current,
            size=size,
            file_category=category,
            sort_field=sortField,
            sort_order=sortOrder,
        )
        page_result = await FileManagementService.list_files_by_category(category, query)
        logger.info(f"分类文件查询成功: category={category}, total={page_result.total}")
        return Result.success(data=page_result.records, message=f"分类 {category} 文件查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分类文件查询失败: {e}")
        return Result.error(message="分类文件查询失败").model_dump()


# ---------------------------------------------------------------------------
# GET /file-management/detail/{fileId}  -- 文件详情
# ---------------------------------------------------------------------------

@router.get("/file-management/detail/{file_id}")
async def get_file_detail(
    file_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取单个文件的完整元数据详情。"""
    logger.info(f"文件详情请求: file_id={file_id}, user_id={user.user_id}")
    try:
        vo = await FileManagementService.get_file_detail(file_id)
        logger.info(f"文件详情查询成功: file_id={file_id}")
        return Result.success(data=vo, message="文件详情查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件详情查询失败: file_id={file_id}, error={e}")
        return Result.error(message="文件详情查询失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /file-management/rename/{fileId}  -- 文件重命名
# ---------------------------------------------------------------------------

@router.put("/file-management/rename/{file_id}")
async def rename_file(
    file_id: int,
    newFileName: str = Query(..., min_length=1, max_length=255, description="新文件名"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """重命名指定文件。"""
    logger.info(f"文件重命名请求: file_id={file_id}, new_name={newFileName}, user_id={user.user_id}")
    try:
        await FileManagementService.rename_file(file_id, newFileName)
        logger.info(f"文件重命名成功: file_id={file_id}")
        return Result.success(data=True, message="文件重命名成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件重命名失败: file_id={file_id}, error={e}")
        return Result.error(message="文件重命名失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /file-management/delete/{fileId}  -- 软删除文件
# ---------------------------------------------------------------------------

@router.delete("/file-management/delete/{file_id}")
async def delete_file(
    file_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """软删除单个文件。"""
    logger.info(f"文件删除请求: file_id={file_id}, user_id={user.user_id}")
    try:
        await FileManagementService.soft_delete_file(file_id)
        logger.info(f"文件软删除成功: file_id={file_id}")
        return Result.success(data=True, message="文件删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件删除失败: file_id={file_id}, error={e}")
        return Result.error(message="文件删除失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /file-management/batch-delete  -- 批量软删除文件
# ---------------------------------------------------------------------------

@router.delete("/file-management/batch-delete")
async def batch_delete_files(
    ids: List[int] = Query(..., description="要删除的文件 ID 列表"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量软删除文件。"""
    logger.info(f"批量文件删除请求: ids={ids}, user_id={user.user_id}")
    try:
        deleted_count = await FileManagementService.batch_soft_delete_files(ids)
        logger.info(f"批量文件删除成功: requested={len(ids)}, deleted={deleted_count}")
        return Result.success(data=deleted_count, message="批量删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"批量文件删除失败: ids={ids}, error={e}")
        return Result.error(message="批量文件删除失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /file-management/permission/{fileId}  -- 更新文件访问权限
# ---------------------------------------------------------------------------

@router.put("/file-management/permission/{file_id}")
async def update_file_permission(
    file_id: int,
    isPublic: bool = Query(..., description="是否公开"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新文件的公开/私有权限。"""
    access_level = 2 if isPublic else 0
    logger.info(f"文件权限更新请求: file_id={file_id}, isPublic={isPublic}, user_id={user.user_id}")
    try:
        await FileManagementService.update_access_level(file_id, access_level, user.user_id)
        logger.info(f"文件权限更新成功: file_id={file_id}, isPublic={isPublic}")
        return Result.success(data=True, message="文件权限更新成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件权限更新失败: file_id={file_id}, error={e}")
        return Result.error(message="文件权限更新失败").model_dump()


# ---------------------------------------------------------------------------
# POST /file-management/download/{fileId}  -- 记录下载
# ---------------------------------------------------------------------------

@router.post("/file-management/download/{file_id}")
async def record_download(
    file_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """记录一次文件下载事件。"""
    logger.info(f"文件下载记录请求: file_id={file_id}, user_id={user.user_id}")
    try:
        count = await FileManagementService.record_download(file_id)
        logger.info(f"文件下载记录成功: file_id={file_id}")
        return Result.success(data=count, message="下载记录成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件下载记录失败: file_id={file_id}, error={e}")
        return Result.error(message="下载记录失败").model_dump()


# ---------------------------------------------------------------------------
# GET /file-management/statistics  -- 文件统计
# ---------------------------------------------------------------------------

@router.get("/file-management/statistics")
async def get_file_statistics(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取文件管理统计数据。返回格式与 Java 后端完全一致。"""
    logger.info(f"文件统计请求: user_id={user.user_id}")
    try:
        stats = await FileManagementService.get_file_statistics()
        logger.info(
            f"文件统计查询成功: total_count={stats['totalCount']}, "
            f"total_size={stats['totalSize']}"
        )
        return Result.success(data=stats, message="文件统计查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件统计查询失败: {e}")
        return Result.error(message="文件统计查询失败").model_dump()


# ---------------------------------------------------------------------------
# POST /file-management/copy/{fileId}  -- 复制文件
# ---------------------------------------------------------------------------

@router.post("/file-management/copy/{file_id}")
async def copy_file(
    file_id: int,
    newName: str = Query(..., min_length=1, max_length=255, description="新文件名"),
    targetDir: Optional[str] = Query(default=None, max_length=500, description="目标目录"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """复制文件到新路径/新文件名。"""
    logger.info(
        f"文件复制请求: source_id={file_id}, newName={newName}, targetDir={targetDir}, user_id={user.user_id}"
    )
    try:
        vo = await FileManagementService.copy_file(file_id, newName, targetDir)
        logger.info(f"文件复制成功: source_id={file_id} -> new_id={vo.id}")
        return Result.success(data=vo, message="文件复制成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件复制失败: file_id={file_id}, error={e}")
        return Result.error(message="文件复制失败").model_dump()


# ---------------------------------------------------------------------------
# POST /file-management/upload  -- 上传文件（db 记录 + S3 存储）
# ---------------------------------------------------------------------------

@router.post("/file-management/upload")
async def upload_file(
    file: UploadFile = FileParam(..., description="上传的文件"),
    isPublic: bool = Query(default=False, description="是否公开"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """上传文件 —— 匹配 Java FileManagementController.uploadFile()。

    完整流程（与 Java 完全一致）：
    1. 校验文件非空、文件名有效
    2. 校验文件大小（系统配置，默认 20MB）
    3. 校验文件扩展名（系统配置允许列表）
    4. 推断文件分类 → 计算 MD5 + SHA256
    5. 上传到 S3 并获取 accessUrl
    6. 提取图片尺寸（仅 IMAGE 类型）
    7. 写入 kb_file_metadata 记录
    8. 返回 FileMetadataVO 格式响应
    """
    logger.info(
        f"文件上传请求: user_id={user.user_id}, "
        f"filename={file.filename}, isPublic={isPublic}"
    )
    try:
        file_bytes = await file.read()
        vo = await FileManagementService.upload_file(
            file_bytes=file_bytes,
            original_name=file.filename or "unnamed",
            content_type=file.content_type or "application/octet-stream",
            user_id=user.user_id,
            username=user.username or str(user.user_id),
            is_public=isPublic,
        )
        logger.info(
            f"文件上传成功: file_id={vo['id']}, name={vo['originalFileName']}"
        )
        return Result.success(data=vo, message="上传成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件上传失败: {e}")
        raise BusinessException(
            ResultCode.FILE_UPLOAD_FAILED,
            message=f"文件上传失败: {str(e)}",
        )


# ---------------------------------------------------------------------------
# GET /file-management/stream/{fileId}  -- 流媒体播放（支持 Range）
# ---------------------------------------------------------------------------

@router.get("/file-management/stream/{file_id}")
async def stream_file(
    file_id: int,
    request: Request,
    user: UserContext = Depends(get_current_user),
) -> Response:
    """流式播放文件，支持 HTTP Range 断点续传。"""
    range_header = request.headers.get("Range") or request.headers.get("range")
    logger.info(f"文件流媒体请求: file_id={file_id}, range={range_header}, user_id={user.user_id}")
    try:
        stream_data = await FileManagementService.stream_file(file_id, range_header)

        headers = {
            "Content-Type": stream_data["content_type"],
            "Accept-Ranges": "bytes",
        }
        if stream_data.get("content_range"):
            headers["Content-Range"] = stream_data["content_range"]

        logger.info(f"文件流媒体响应: file_id={file_id}, status={stream_data['status_code']}")

        return StreamingResponse(
            content=iter([stream_data["body"]]),
            status_code=stream_data["status_code"],
            headers=headers,
            media_type=stream_data["content_type"],
        )
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件流媒体播放失败: file_id={file_id}, error={e}")
        return Response(
            content=str(Result.error(message="文件流媒体播放失败").model_dump()),
            media_type="application/json",
            status_code=200,
        )


# ---------------------------------------------------------------------------
# GET /file-management/preview/{fileId}/slides  -- PPTX 幻灯片预览
# ---------------------------------------------------------------------------

@router.get("/file-management/preview/{file_id}/slides")
async def preview_pptx_slides(
    file_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取 PPTX 文件的幻灯片预览信息。"""
    logger.info(f"PPTX 预览请求: file_id={file_id}, user_id={user.user_id}")
    try:
        result = await FileManagementService.get_pptx_preview_slides(file_id)
        logger.info(f"PPTX 预览响应: file_id={file_id}")
        return Result.success(data=result, message="幻灯片预览查询成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"PPTX 预览失败: file_id={file_id}, error={e}")
        return Result.error(message="幻灯片预览失败").model_dump()


# ---------------------------------------------------------------------------
# GET /file-management/search  -- 搜索文件
# ---------------------------------------------------------------------------

@router.get("/file-management/search")
async def search_files(
    keyword: str = Query(..., min_length=1, max_length=200, description="搜索关键词"),
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=20, ge=1, le=100, description="每页条数"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """按关键词搜索文件。返回 JSON data 为扁平数组。"""
    logger.info(f"文件搜索请求: keyword='{keyword}', page={current}/{size}, user_id={user.user_id}")
    try:
        page_result = await FileManagementService.search_files(keyword, current, size)
        logger.info(f"文件搜索完成: keyword='{keyword}', total={page_result.total}")
        return Result.success(data=page_result.records, message="文件搜索完成").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文件搜索失败: keyword='{keyword}', error={e}")
        return Result.error(message="文件搜索失败").model_dump()


# ---------------------------------------------------------------------------
# POST /file-management/upload-from-url  -- 从URL上传图片（对应 Java FileUploadController.uploadFromUrl）
# 网关将 /api/document/files/upload-from-url 重写为此路径
# ---------------------------------------------------------------------------

@router.post("/file-management/upload-from-url")
async def upload_from_url(
    image_url: str = Query(..., alias="imageUrl", description="外部图片URL"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """从外部 URL 下载图片并转存到内部存储。

    对应 Java ``FileUploadController.uploadFromUrl()``，
    返回 ``ImageConvertResponse``：``{originalUrl, convertedUrl}``。

    前端 `file.service.ts` 的 `uploadFromUrl()` 调用的正是本端点
    （经网关重写：`/document/files/upload-from-url` → 本路径）。
    """
    logger.info(f"从URL上传图片: url={image_url}, user_id={user.user_id}")
    try:
        new_url = await DocumentService.convert_image_url(image_url)
        return Result.success(
            message="上传成功",
            data={"originalUrl": image_url, "convertedUrl": new_url},
        ).model_dump()
    except Exception as e:
        logger.error(f"从URL上传图片失败: url={image_url}, error={e}")
        raise BusinessException(ResultCode.FILE_UPLOAD_FAILED, f"从URL上传图片失败: {e}")


# ---------------------------------------------------------------------------
# POST /file-management/convert-url  -- 转换图片URL（对应 Java FileUploadController.convertImageUrl）
# 网关将 /api/document/files/convert-url 重写为此路径
# ---------------------------------------------------------------------------

@router.post("/file-management/convert-url")
async def convert_image_url(
    image_url: str = Query(..., alias="imageUrl", description="外部图片URL"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """把外部图片 URL 转换为本站 URL。

    对应 Java ``FileUploadController.convertImageUrl()``，
    返回 ``ImageConvertResponse``：``{originalUrl, convertedUrl}``。
    与 ``upload-from-url`` 行为一致（Java 两者调用同一个服务方法）。
    """
    logger.info(f"转换图片URL: url={image_url}, user_id={user.user_id}")
    try:
        new_url = await DocumentService.convert_image_url(image_url)
        return Result.success(
            message="URL转换成功",
            data={"originalUrl": image_url, "convertedUrl": new_url},
        ).model_dump()
    except Exception as e:
        logger.error(f"转换图片URL失败: url={image_url}, error={e}")
        raise BusinessException(ResultCode.FILE_UPLOAD_FAILED, f"转换图片URL失败: {e}")


# ---------------------------------------------------------------------------
# POST /file-management/batch-upload  -- 批量上传文件（对应 Java FileUploadController.batchUpload）
# 网关将 /api/document/files/batch-upload 重写为此路径
# ---------------------------------------------------------------------------

@router.post("/file-management/batch-upload")
async def batch_upload_files(
    files: List[UploadFile] = FileParam(..., description="文件列表（表单字段名 files）"),
    is_public: bool = Query(default=False, description="是否公开"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量上传文件，返回「文件名 → 访问URL」映射（对应 Java ``batchUpload``）。

    返回 ``BatchUploadResponse``：``{fileUrls, successCount, failureCount}``。
    单个文件失败不影响其它文件（失败项在 fileUrls 中的值为 null）。

    前端以表单字段名 ``files`` 提交（支持多选）。
    """
    logger.info(f"批量上传文件: count={len(files)}, user_id={user.user_id}")
    if not files:
        raise BusinessException(ResultCode.PARAM_MISSING, "上传文件列表不能为空")

    file_urls: dict = {}
    success_count = 0
    failure_count = 0

    for upload in files:
        name = upload.filename or "unnamed"
        try:
            file_bytes = await upload.read()
            vo = await FileManagementService.upload_file(
                file_bytes=file_bytes,
                original_name=name,
                content_type=upload.content_type or "application/octet-stream",
                user_id=user.user_id,
                username=user.username or str(user.user_id),
                is_public=is_public,
            )
            file_urls[name] = vo.get("accessUrl")
            success_count += 1
        except Exception as e:
            logger.error(f"批量上传-单文件失败: name={name}, error={e}")
            file_urls[name] = None
            failure_count += 1

    logger.info(f"批量上传完成: 成功={success_count}, 失败={failure_count}")
    return Result.success(
        message="批量上传完成",
        data={
            "fileUrls": file_urls,
            "successCount": success_count,
            "failureCount": failure_count,
        },
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /file-management/batch-convert  -- 批量转换外部图片URL（对应 Java FileUploadController）
# 网关将 /api/document/files/batch-convert 重写为此路径
# ---------------------------------------------------------------------------

@router.post("/file-management/batch-convert")
async def batch_convert_urls(
    image_urls: list[str] = Body(..., description="外部图片URL列表"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量转换外部图片 URL 为内部存储 URL —— 对应 Java FileUploadController.batchConvertUrls()。

    下载每个外部图片 → 上传到内部存储 → 返回新的内部 URL。
    前端在编辑器粘贴图片时调用此接口。

    注意：网关中间件将 /files/batch-convert 重写为 /file-management/batch-convert，
    因此该端点同时挂载在两个路径下。

    Args:
        image_urls: 外部图片 URL 列表
        user: 当前登录用户上下文

    Returns:
        Result: { urlMappings, errorMappings, successCount, failureCount }
    """
    logger.info(f"批量图片转换请求: count={len(image_urls)}, user_id={user.user_id}")
    try:
        result = await DocumentService.batch_convert_urls(image_urls)
        logger.info(f"批量图片转换完成: 成功={result['successCount']}, 失败={result['failureCount']}")
        return Result.success(message="批量转换完成", data=result).model_dump()
    except Exception as e:
        logger.error(f"批量图片转换失败: error={e}")
        return Result.error(message=f"批量图片转换失败: {str(e)}").model_dump()
