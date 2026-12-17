"""收藏管理路由 - 匹配 Java FavoriteController 全部端点。

提供文档收藏/书签的完整管理功能：
添加收藏、查询收藏列表、删除收藏及检查收藏状态。
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, get_optional_user, UserContext
from common.exceptions import BusinessException
from apps.document.services.user_favorite_service import UserFavoriteService

router = APIRouter()


# ---------------------------------------------------------------------------
# POST /toggle/{doc_id}  -- 切换收藏（匹配 Java POST /favorite/toggle/{documentId}）
# ---------------------------------------------------------------------------

@router.post("/toggle/{doc_id}")
async def toggle_favorite(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """切换文档的收藏状态（收藏 / 取消收藏）。

    对应 Java UserFavoriteController.toggleFavorite()，返回 Result<Boolean>。
    若已收藏则取消，未收藏则添加。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"收藏切换请求: doc_id={doc_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="未授权，请先登录").model_dump()
        favorited = await UserFavoriteService.toggle_favorite(
            document_id=doc_id,
            user_id=user.user_id,
        )
        logger.info(f"收藏切换完成: doc_id={doc_id}, favorited={favorited}")
        return Result.success(data=favorited).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"收藏切换失败: doc_id={doc_id}, error={e}")
        return Result.error(message="收藏操作失败").model_dump()


# ---------------------------------------------------------------------------
# POST /add/{doc_id}  -- 添加收藏（匹配 Java POST /favorite/add/{documentId}）
# ---------------------------------------------------------------------------

@router.post("/add/{doc_id}")
async def add_favorite_by_path(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """将文档添加到收藏列表。

    对应 Java UserFavoriteController.addFavorite()。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"收藏添加请求(路径): doc_id={doc_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        result = await UserFavoriteService.add_favorite(
            user_id=user.user_id,
            document_id=doc_id,
        )
        message = "收藏成功" if not result.get("already_favorited") else "已收藏"
        return Result.success(message=message, data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"收藏添加失败: doc_id={doc_id}, error={e}")
        return Result.error(message="收藏失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /remove/{doc_id}  -- 取消收藏（匹配 Java DELETE /favorite/remove/{documentId}）
# ---------------------------------------------------------------------------

@router.delete("/remove/{doc_id}")
async def remove_favorite_by_path(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """从收藏列表中移除指定文档。

    对应 Java UserFavoriteController.removeFavorite()。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"取消收藏请求(路径): doc_id={doc_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        await UserFavoriteService.remove_favorite(
            user_id=user.user_id,
            document_id=doc_id,
        )
        logger.info(f"取消收藏成功: doc_id={doc_id}")
        return Result.success(message="已取消收藏").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"取消收藏失败: doc_id={doc_id}, error={e}")
        return Result.error(message="取消收藏失败").model_dump()


# ---------------------------------------------------------------------------
# GET /count/{doc_id}  -- 收藏计数（匹配 Java GET /favorite/count/{documentId}）
# ---------------------------------------------------------------------------

@router.get("/count/{doc_id}")
async def count_favorites(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取指定文档的收藏总数。

    对应 Java UserFavoriteController.getFavoriteCount()。

    Args:
        doc_id: 文档 ID
    """
    logger.debug(f"收藏计数查询: doc_id={doc_id}")
    try:
        total = await UserFavoriteService.get_favorite_count(document_id=doc_id)
        return Result.success(
            data={"document_id": doc_id, "count": total},
            message="收藏计数查询成功",
        ).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"收藏计数查询失败: doc_id={doc_id}, error={e}")
        return Result.error(message="查询收藏计数失败").model_dump()


# ---------------------------------------------------------------------------
# GET /check/{doc_id}  -- 检查收藏状态（静态路径，放在 /{doc_id} 之前）
# ---------------------------------------------------------------------------

@router.get("/check/{doc_id}")
async def check_favorited(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """检查当前用户是否已收藏指定文档。

    Args:
        doc_id: 文档 ID
    """
    logger.debug(f"收藏状态检查: doc_id={doc_id}, user_id={user.user_id}")
    try:
        favorited = await UserFavoriteService.check_favorited(
            user_id=user.user_id,
            document_id=doc_id,
        )
        logger.info(f"收藏状态: doc_id={doc_id}, favorited={favorited}")
        return Result.success(data={"favorited": favorited}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"检查收藏状态失败: doc_id={doc_id}, error={e}")
        return Result.error(message="检查收藏状态失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 添加收藏
# ---------------------------------------------------------------------------

@router.post("")
async def add_favorite(
    document_id: int = Query(..., ge=1, description="要收藏的文档 ID"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """将文档添加到当前用户的收藏列表中。

    若已收藏则返回已有记录，并递增 document.favorite_count。

    Args:
        document_id: 文档 ID
    """
    logger.info(f"收藏添加请求: doc_id={document_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        result = await UserFavoriteService.add_favorite(
            user_id=user.user_id,
            document_id=document_id,
        )
        message = "收藏成功" if not result.get("already_favorited") else "已收藏"
        logger.info(f"收藏添加成功: doc_id={document_id}")
        return Result.success(message=message, data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"收藏添加失败: doc_id={document_id}, error={e}")
        return Result.error(message="收藏失败").model_dump()


# ---------------------------------------------------------------------------
# GET /  -- 查询收藏列表（兼容前端 /api/document/favorites 根路径调用）
# ---------------------------------------------------------------------------

@router.get("")
async def list_favorites_root(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """查询当前用户的所有收藏文档（完整列表，非分页）。

    兼容前端直接调用 /api/document/favorites 根路径。
    """
    return await _list_favorites(user)


# ---------------------------------------------------------------------------
# GET /list  -- 查询收藏列表（匹配 Java GET /favorite/list）
# ---------------------------------------------------------------------------

@router.get("/list")
async def list_favorites(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """查询当前用户的所有收藏文档（完整列表，非分页）。

    对应 Java UserFavoriteController.list() → Result<List<UserFavoriteVO>>。
    """
    return await _list_favorites(user)


async def _list_favorites(user: UserContext) -> Result:
    """收藏列表查询的核心实现。"""
    logger.info(f"收藏列表查询: user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.success(data=[], message="收藏列表查询成功").model_dump()

        favorites = await UserFavoriteService.get_user_favorites(user.user_id)
        logger.info(f"收藏列表查询成功: user_id={user.user_id}, count={len(favorites)}")
        return Result.success(data=favorites).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取收藏列表失败: user_id={user.user_id}, error={e}")
        return Result.error(message="获取收藏列表失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{doc_id}  -- 取消收藏
# ---------------------------------------------------------------------------

@router.delete("/{doc_id}")
async def remove_favorite(
    doc_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """从用户收藏列表中移除指定文档。

    递减 document.favorite_count。

    Args:
        doc_id: 文档 ID
    """
    logger.info(f"取消收藏请求: doc_id={doc_id}, user_id={user.user_id}")
    try:
        if not user or user.user_id == 0:
            return Result.error(message="请先登录").model_dump()
        await UserFavoriteService.remove_favorite(
            user_id=user.user_id,
            document_id=doc_id,
        )
        logger.info(f"取消收藏成功: doc_id={doc_id}")
        return Result.success(message="已取消收藏").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"取消收藏失败: doc_id={doc_id}, error={e}")
        return Result.error(message="取消收藏失败").model_dump()
