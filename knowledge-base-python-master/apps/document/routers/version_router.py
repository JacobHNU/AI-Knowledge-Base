"""版本管理路由 - 匹配 Java DocumentVersionController 全部端点。

提供文档版本历史的完整管理功能：
版本对比、创建版本快照、版本列表查询及版本恢复。
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from apps.document.services.document_version_service import DocumentVersionService
from apps.document.schemas.version import (
    DocumentVersionRestoreDTO,
    DocumentVersionVO,
    VersionCompareVO,
    VersionQueryDTO,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# GET /compare  -- 版本对比（静态路径，放在 /{doc_id} 之前）
# ---------------------------------------------------------------------------

@router.get("/compare")
async def compare_versions(
    document_id: int = Query(..., ge=1, description="文档 ID"),
    from_version_number: int = Query(..., ge=1, description="起始版本号"),
    to_version_number: int = Query(..., ge=1, description="目标版本号"),
) -> Result:
    """对比文档的两个历史版本（并排差异视图）。

    返回两个版本的内容和元数据供前端进行 diff 比较展示。

    Args:
        document_id: 文档 ID
        from_version_number: 起始版本号
        to_version_number: 目标版本号
    """
    logger.info(
        f"版本对比请求: doc_id={document_id}, v{from_version_number} -> v{to_version_number}"
    )
    try:
        result = await DocumentVersionService.compare_versions(
            document_id=document_id,
            from_version_number=from_version_number,
            to_version_number=to_version_number,
        )
        if result is None:
            logger.warning(f"版本对比失败-版本不存在: doc_id={document_id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="版本不存在",
            ).model_dump()
        logger.info(
            f"版本对比成功: doc_id={document_id}, v{from_version_number} vs v{to_version_number}"
        )
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"版本对比失败: doc_id={document_id}, error={e}")
        return Result.error(message="版本对比失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 创建版本快照
# ---------------------------------------------------------------------------

@router.post("/")
async def create_version(
    document_id: int = Query(..., ge=1, description="文档 ID"),
    change_summary: str = Query(default=None, max_length=500, description="版本变更摘要"),
    change_type: str = Query(default="UPDATE", description="变更类型: CREATE/UPDATE/MINOR/MAJOR"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """为文档创建新的版本快照。

    将当前文档内容和元数据复制到版本历史记录中。
    版本号自动递增。

    Args:
        document_id: 文档 ID
        change_summary: 变更说明
        change_type: 变更类型
    """
    logger.info(
        f"版本创建请求: doc_id={document_id}, type={change_type}, user_id={user.user_id}"
    )
    try:
        result = await DocumentVersionService.create_version(
            document_id=document_id,
            change_summary=change_summary,
            change_type=change_type,
            user_id=user.user_id,
            username=user.username or str(user.user_id),
        )
        if result is None:
            logger.warning(f"版本创建失败-文档不存在: doc_id={document_id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        logger.info(f"版本创建成功: doc_id={document_id}, ver={result.version_number}")
        return Result.success(message="版本创建成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"版本创建失败: doc_id={document_id}, error={e}")
        return Result.error(message="版本创建失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{doc_id}  -- 查询文档版本列表
# ---------------------------------------------------------------------------

@router.get("/{doc_id}")
async def list_versions(
    doc_id: int,
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=20, ge=1, le=100, description="每页条数"),
) -> Result:
    """查询指定文档的所有历史版本列表（分页）。

    按版本号倒序排列（最新版本在前）。

    Args:
        doc_id: 文档 ID
        current: 页码
        size: 每页条数
    """
    logger.info(f"版本列表查询: doc_id={doc_id}, page={current}/{size}")
    try:
        query = VersionQueryDTO(
            current=current,
            size=size,
            document_id=doc_id,
        )
        result = await DocumentVersionService.list_versions(query)
        logger.info(f"版本列表查询成功: doc_id={doc_id}, total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取版本列表失败: doc_id={doc_id}, error={e}")
        return Result.error(message="获取版本列表失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}/restore  -- 恢复版本
# ---------------------------------------------------------------------------

@router.put("/{id}/restore")
async def restore_version(
    id: int,
    create_new_version: bool = Query(default=True, description="恢复前是否将当前状态保存为新版本"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """将文档恢复到指定的历史版本。

    恢复前可以选择将当前状态保存为一个新版本（防止数据丢失）。
    恢复操作会将历史版本的内容从 MongoDB 复制回活跃文档。

    Args:
        id: 版本记录 ID
        create_new_version: 是否在恢复前创建当前状态的快照
    """
    logger.info(
        f"版本恢复请求: version_id={id}, create_new_ver={create_new_version}, "
        f"user_id={user.user_id}"
    )
    try:
        dto = DocumentVersionRestoreDTO(
            version_id=id,
            document_id=0,  # 将从版本记录中解析
            create_new_version=create_new_version,
        )
        result = await DocumentVersionService.restore_version(
            dto=dto,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"版本恢复失败-版本不存在: version_id={id}")
            return Result.error(
                code=ResultCode.NOT_FOUND,
                message="版本不存在",
            ).model_dump()
        logger.info(
            f"版本恢复成功: version_id={id}, doc_id={result.id}, "
            f"ver={result.title}"
        )
        return Result.success(message="版本恢复成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"版本恢复失败: version_id={id}, error={e}")
        return Result.error(message="版本恢复失败").model_dump()
