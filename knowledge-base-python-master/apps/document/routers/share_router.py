"""分享管理路由 - 匹配 Java DocumentShareController 全部端点。

提供文档分享链接的完整管理功能：
创建分享链接、访问分享文档、查询个人分享列表及删除分享。
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from common.serializer import model_to_dict
from apps.document.services.document_share_service import DocumentShareService
from apps.document.schemas.share import (
    ShareCreateDTO,
    ShareUpdateDTO,
    ShareAccessDTO,
    ShareVO,
    ShareQueryDTO,
    SharePageVO,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# GET /my  -- 我的分享列表（静态路径，放在 /{share_code} 和 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/my")
async def get_my_shares(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    status: int = Query(default=None, ge=0, le=2, description="分享状态: 0=停用, 1=活跃, 2=已过期"),
    sort_field: str = Query(default="created_at", description="排序字段"),
    sort_order: str = Query(default="desc", description="排序方向"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取当前用户创建的分享链接列表（分页）。

    仅返回当前登录用户创建的分享记录。
    """
    logger.info(f"我的分享列表查询: user_id={user.user_id}, page={current}/{size}")
    try:
        query = ShareQueryDTO(
            current=current,
            size=size,
            sharer_id=user.user_id,
            status=status,
            sort_field=sort_field,
            sort_order=sort_order,
        )
        result = await DocumentShareService.get_my_shares(query)
        logger.info(f"我的分享列表查询成功: user_id={user.user_id}, total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取我的分享列表失败: user_id={user.user_id}, error={e}")
        return Result.error(message="获取我的分享列表失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 创建分享链接
# ---------------------------------------------------------------------------

@router.post("")
async def create_share(
    dto: ShareCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """为文档创建分享链接。

    生成唯一的 share_id (UUID) 和 share_code（短码），并可选设置：
    - 访问密码（服务端哈希后存储）
    - 过期时间（永久、按天数或指定日期）
    - 访问次数上限

    Args:
        dto: 分享创建数据（文档 ID、分享类型、密码、有效期等）
    """
    logger.info(
        f"分享创建请求: doc_id={dto.document_id}, type={dto.share_type}, "
        f"user_id={user.user_id}"
    )
    try:
        result = await DocumentShareService.create_share(
            dto.document_id,
            dto=dto,
            sharer_id=user.user_id,
            sharer_name=user.username or str(user.user_id),
        )
        logger.info(f"分享创建成功: share_code={result.share_code}, doc_id={dto.document_id}")
        return Result.success(message="分享创建成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分享创建失败: doc_id={dto.document_id}, error={e}")
        return Result.error(message="分享创建失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{share_id}  -- 更新分享设置（匹配 Java DocumentController.updateShare()）
# ---------------------------------------------------------------------------

@router.put("/{share_id}")
async def update_share(
    share_id: str,
    dto: ShareUpdateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新分享链接的设置（仅分享创建者可操作）。

    与 Java ``PUT /documents/share/{shareId}`` 对齐：
    - 路径参数为分享 UUID（32 位十六进制），同时也兼容数字主键 ID
    - 仅更新请求体中传入的字段（有效期、访问上限、密码、描述、状态等）
    - 需要密码保护时，明文密码由服务端哈希后存储

    Args:
        share_id: 分享 UUID 或数字主键 ID。
        dto: 更新请求数据。
        user: 当前登录用户上下文。
    """
    logger.info(f"分享更新请求: share_id={share_id}, user_id={user.user_id}")
    try:
        await DocumentShareService.update_share(
            share_ref=share_id,
            dto=dto,
            user_id=user.user_id,
        )
        logger.info(f"分享更新成功: share_id={share_id}")
        # 与 Java 保持一致：返回 Boolean
        return Result.success(data=True, message="分享设置已更新").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分享更新失败: share_id={share_id}, error={e}")
        return Result.error(message="分享更新失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{share_id}  -- 获取分享信息（匹配 Java ShareController.getShareInfo()）
# ---------------------------------------------------------------------------


@router.get("/{share_id}")
async def get_share_info(
    share_id: str,
) -> Result:
    """获取分享链接的基本信息（无需登录，不增加访问计数）。

    返回分享的元数据（分享者、分享时间、过期设置等），但隐藏 documentId。

    Args:
        share_id: 分享 UUID（32 位十六进制）
    """
    logger.info(f"获取分享信息: share_id={share_id}")
    try:
        result = await DocumentShareService.get_share_by_uuid(share_id)
        if result is None:
            logger.warning(f"分享信息不存在: share_id={share_id}")
            return Result.error(
                code=ResultCode.NOT_FOUND,
                message="分享链接不存在或已过期",
            ).model_dump()
        # 隐藏敏感字段（匹配 Java: shareVO.setDocumentId(null)）
        if isinstance(result, dict):
            result["documentId"] = None
        logger.info(f"获取分享信息成功: share_id={share_id}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取分享信息失败: share_id={share_id}, error={e}")
        return Result.error(message="获取分享信息失败").model_dump()


# ---------------------------------------------------------------------------
# POST /{share_id}/verify  -- 验证分享访问（匹配 Java ShareController.verifyShare()）
# ---------------------------------------------------------------------------

@router.post("/{share_id}/verify")
async def verify_share_access(
    share_id: str,
    password: str = Query(default=None, max_length=20, description="访问密码（可选）"),
) -> Result:
    """验证分享访问权限（无需登录，**不增加访问计数**）。

    与 Java ``POST /share/{shareId}/verify`` 对齐：校验分享是否有效、
    密码是否正确，返回布尔值。前端用它判断是否需要弹出密码框 / 密码是否正确。

    Args:
        share_id: 分享 UUID（32 位十六进制）
        password: 访问密码（分享设置了密码保护时必填）
    """
    logger.info(f"验证分享访问: share_id={share_id}, has_password={bool(password)}")
    try:
        valid = await DocumentShareService.verify_share_access(
            share_id=share_id, password=password
        )
        logger.info(f"验证分享访问结果: share_id={share_id}, valid={valid}")
        return Result.success(data=valid).model_dump()
    except Exception as e:
        logger.error(f"验证分享访问失败: share_id={share_id}, error={e}")
        return Result.success(data=False).model_dump()


# ---------------------------------------------------------------------------
# POST /{share_id}/access  -- 公开访问分享的文档（匹配 Java ShareController.accessShare()）
# ---------------------------------------------------------------------------

@router.post("/{share_id}/access")
async def access_shared_document_public(
    share_id: str,
    password: str = Query(default=None, max_length=20, description="访问密码（可选）"),
) -> Result:
    """公开访问分享链接，验证并返回文档内容（无需登录）。

    验证分享状态、过期时间、密码（如设置），验证通过后递增访问计数并返回文档。

    Args:
        share_id: 分享 UUID（32 位十六进制）
        password: 密码（若分享设置了密码保护则为必填）
    """
    logger.info(f"公开访问分享链接: share_id={share_id}")
    try:
        result = await DocumentShareService.access_share(
            share_id=share_id,
            password=password,
        )
        logger.info(f"公开访问分享成功: share_id={share_id}, doc_id={result.get('id')}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"公开访问分享失败: share_id={share_id}, error={e}")
        return Result.error(message="访问分享文档失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{id}  -- 删除分享
# ---------------------------------------------------------------------------

@router.delete("/{id}")
async def delete_share(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """删除或停用分享链接。

    仅分享创建者可以删除自己的分享。

    Args:
        id: 分享记录的主键 ID
    """
    logger.info(f"分享删除请求: id={id}, user_id={user.user_id}")
    try:
        await DocumentShareService.delete_share(
            share_id=id,
            user_id=user.user_id,
        )
        logger.info(f"分享删除成功: id={id}")
        return Result.success(message="分享已删除").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"删除分享失败: id={id}, error={e}")
        return Result.error(message="删除分享失败").model_dump()
