"""标签管理路由 - 匹配 Java TagController 全部端点。

提供文档标签的完整 CRUD 功能：
标签列表查询、热门标签、创建标签、批量创建标签、更新标签及删除标签。
"""

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from common.operation_log import operation_log
from apps.document.services.tag_service import TagService
from apps.document.schemas.tag import (
    TagCreateDTO,
    TagUpdateDTO,
    TagVO,
    TagQueryDTO,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# GET /  -- 查询标签列表
# ---------------------------------------------------------------------------

@router.get("/")
async def list_tags(
    tag_name: str = Query(default=None, max_length=50, description="按标签名模糊搜索"),
    category_id: int = Query(default=None, ge=1, description="按所属分类筛选"),
    status: int = Query(default=None, ge=0, le=1, description="状态: 0=禁用, 1=启用"),
) -> Result:
    """查询标签列表（可选过滤条件）。

    支持按标签名、分类和状态进行筛选。
    """
    logger.debug(f"标签列表查询: name={tag_name}, category_id={category_id}, status={status}")
    try:
        query = TagQueryDTO(
            tag_name=tag_name,
            category_id=category_id,
            status=status,
        )
        result = await TagService.list_tags(query)
        logger.info(f"标签列表查询成功: count={len(result)}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取标签列表失败: error={e}")
        return Result.error(message="获取标签列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /hot  -- 热门标签（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/hot")
async def get_hot_tags(
    limit: int = Query(default=20, ge=1, le=100, description="返回的热门标签数量上限"),
) -> Result:
    """获取最热门的标签（按文档使用次数 doc_count 降序排列）。

    仅返回启用状态的标签。

    Args:
        limit: 返回数量上限
    """
    logger.debug(f"热门标签查询: limit={limit}")
    try:
        result = await TagService.get_hot_tags(limit=limit)
        logger.info(f"热门标签查询成功: count={len(result)}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取热门标签失败: error={e}")
        return Result.error(message="获取热门标签失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 创建标签
# ---------------------------------------------------------------------------

@router.post("/")
@operation_log(module="标签管理", operation="创建标签", description="创建新标签")
async def create_tag(
    dto: TagCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """创建新标签。

    验证标签名和标签编码的唯一性。

    Args:
        dto: 标签创建数据（名称、编码、颜色、图标等）
    """
    logger.info(f"标签创建请求: name={dto.tag_name}, code={dto.tag_code}")
    try:
        result = await TagService.create_tag(dto, user_id=user.user_id)
        logger.info(f"标签创建成功: id={result.id}, name={result.tag_name}")
        return Result.success(message="标签创建成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"标签创建失败: name={dto.tag_name}, error={e}")
        return Result.error(message="标签创建失败").model_dump()


# ---------------------------------------------------------------------------
# POST /batch  -- 批量创建标签（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.post("/batch")
async def batch_create_tags(
    dto_list: list[TagCreateDTO],
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量创建标签。

    一次性创建多个标签，已存在的标签会跳过。

    Args:
        dto_list: 标签创建数据列表
    """
    logger.info(f"批量创建标签请求: count={len(dto_list)}")
    try:
        result = await TagService.batch_create_tags(dto_list, user_id=user.user_id)
        logger.info(f"批量创建标签成功: created={len(result)}")
        return Result.success(message="批量创建标签成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"批量创建标签失败: count={len(dto_list)}, error={e}")
        return Result.error(message="批量创建标签失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}  -- 更新标签
# ---------------------------------------------------------------------------

@router.put("/{id}")
@operation_log(module="标签管理", operation="更新标签", description="更新标签信息")
async def update_tag(
    id: int,
    dto: TagUpdateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新现有标签的信息。

    若修改标签名或编码，会进行唯一性检查。

    Args:
        id: 标签 ID
        dto: 标签更新数据
    """
    logger.info(f"标签更新请求: id={id}, user_id={user.user_id}")
    try:
        result = await TagService.update_tag(
            tag_id=id,
            dto=dto,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"标签更新失败-不存在: id={id}")
            return Result.error(
                code=ResultCode.NOT_FOUND,
                message="标签不存在",
            ).model_dump()
        logger.info(f"标签更新成功: id={id}")
        return Result.success(message="标签更新成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"标签更新失败: id={id}, error={e}")
        return Result.error(message="标签更新失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{id}  -- 删除标签
# ---------------------------------------------------------------------------

@router.delete("/{id}")
@operation_log(module="标签管理", operation="删除标签", description="删除标签")
async def delete_tag(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """删除标签（软删除）。

    Args:
        id: 标签 ID
    """
    logger.info(f"标签删除请求: id={id}, user_id={user.user_id}")
    try:
        await TagService.delete_tag(tag_id=id, user_id=user.user_id)
        logger.info(f"标签删除成功: id={id}")
        return Result.success(message="标签删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"标签删除失败: id={id}, error={e}")
        return Result.error(message="标签删除失败").model_dump()
