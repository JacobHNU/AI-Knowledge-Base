"""分类管理路由 - 匹配 Java CategoryController 全部端点。

提供文档分类的完整 CRUD 及树形结构查询功能：
获取分类树、创建分类、更新分类、删除分类、查询子分类及分类文档数统计。
"""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException, NotFoundException
from apps.document.services.category_service import CategoryService
from apps.document.schemas.category import (
    CategoryCreateDTO,
    CategoryUpdateDTO,
    CategoryVO,
    CategoryTree,
    CategoryQueryDTO,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# GET /  -- 获取分类树
# ---------------------------------------------------------------------------

@router.get("/")
async def get_category_tree(
    category_name: str = Query(default=None, max_length=100, description="按分类名模糊筛选"),
    status: int = Query(default=None, ge=0, le=1, description="分类状态: 0=禁用, 1=启用"),
    parent_id: int = Query(default=None, ge=0, description="父级 ID 筛选"),
) -> Result:
    """获取完整的分类树（层级结构）。

    支持按分类名、状态和父级 ID 进行过滤。
    返回根分类及其递归嵌套的子分类。

    Args:
        category_name: 按分类名模糊筛选
        status: 按状态筛选
        parent_id: 按父级 ID 筛选
    """
    logger.debug(f"分类树查询: name={category_name}, status={status}, parent_id={parent_id}")
    try:
        result = await CategoryService.get_category_tree()
        logger.info(f"分类树查询成功: tree_nodes={len(result) if result else 0}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取分类树失败: error={e}")
        return Result.error(message="获取分类树失败").model_dump()


# ---------------------------------------------------------------------------
# GET /list  -- 获取所有分类（平铺）
# 对应 Java: CategoryController.getAllCategories()
# ⚠️ 必须声明在 GET /{id} 之前，否则 "list" 会被当作 {id}
# ---------------------------------------------------------------------------

@router.get("/list")
async def list_all_categories() -> Result:
    """获取所有**启用**分类的平铺列表（无 children 嵌套）。

    与 `GET /`（返回树）对应 Java 的 `/categories` 与 `/categories/list` 两个端点，
    本方法对应其中的**平铺列表**语义。
    """
    logger.debug("分类平铺列表查询")
    try:
        result = await CategoryService.get_all_categories()
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取分类平铺列表失败: error={e}")
        return Result.error(message="获取分类列表失败").model_dump()


# ---------------------------------------------------------------------------
# POST /move  -- 移动分类（前端调用形式：body 携带 categoryId/targetParentId）
# ---------------------------------------------------------------------------

class CategoryMoveDTO(BaseModel):
    """移动分类请求体（前端 category.service.ts 使用 POST /document/categories/move）。"""

    model_config = {"populate_by_name": True}

    category_id: str = Field(..., alias="categoryId", description="被移动的分类ID")
    target_parent_id: Optional[str] = Field(
        default="0", alias="targetParentId", description="目标父分类ID，0=顶级"
    )


@router.post("/move")
async def move_category_by_body(
    dto: CategoryMoveDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """移动分类到新的父分类下（请求体形式，供前端 `POST /categories/move` 使用）。

    等价于 Java 的 `PUT /categories/{categoryId}/move`，只是参数从
    路径 + query 换成请求体，两者最终调用同一个服务方法。
    """
    logger.info(
        f"移动分类请求(body): category_id={dto.category_id}, "
        f"target_parent_id={dto.target_parent_id}"
    )
    try:
        await CategoryService.move_category(
            category_id=int(dto.category_id),
            new_parent_id=int(dto.target_parent_id or 0),
        )
        return Result.success(message="移动分类成功").model_dump()
    except (BusinessException, NotFoundException):
        raise
    except Exception as e:
        logger.error(f"移动分类失败: error={e}")
        return Result.error(message="移动分类失败").model_dump()


# ---------------------------------------------------------------------------
# POST /  -- 创建分类
# ---------------------------------------------------------------------------

@router.post("/")
async def create_category(
    dto: CategoryCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """创建新的文档分类。

    验证父分类存在性（若非根级）并检查分类编码唯一性。

    Args:
        dto: 分类创建数据（名称、编码、父级 ID 等）
    """
    logger.info(f"分类创建请求: name={dto.category_name}, parent_id={dto.parent_id}")
    try:
        result = await CategoryService.create_category(dto)
        logger.info(f"分类创建成功: id={result.get('id')}, name={result.get('name')}")
        return Result.success(message="分类创建成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分类创建失败: name={dto.category_name}, error={e}")
        return Result.error(message="分类创建失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}/move  -- 移动分类（Java 形式：路径 id + query newParentId）
# 对应 Java: CategoryController.moveCategory(categoryId, newParentId)
# 必须声明在 PUT /{id} 之前
# ---------------------------------------------------------------------------

@router.put("/{id}/move")
async def move_category(
    id: int,
    new_parent_id: int = Query(
        ..., alias="newParentId", ge=0, description="新父分类ID，0=移动到顶级"
    ),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """把分类移动到新的父分类下（对应 Java ``PUT /categories/{categoryId}/move``）。

    校验：分类存在、不能移动到自己、父分类存在、不能移动到自己的子分类下。

    Args:
        id: 被移动的分类 ID
        new_parent_id: 新父分类 ID（0 表示移动到顶级）
    """
    logger.info(f"移动分类请求: category_id={id}, new_parent_id={new_parent_id}")
    try:
        await CategoryService.move_category(
            category_id=id, new_parent_id=new_parent_id
        )
        return Result.success(data=True, message="移动分类成功").model_dump()
    except (BusinessException, NotFoundException):
        raise
    except Exception as e:
        logger.error(f"移动分类失败: category_id={id}, error={e}")
        return Result.error(message="移动分类失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{id}  -- 分类详情
# 对应 Java: CategoryController.getCategoryById(categoryId)
# 必须声明在 GET /list 之后
# ---------------------------------------------------------------------------

@router.get("/{id}")
async def get_category_detail(id: int) -> Result:
    """根据 ID 查询分类详情（对应 Java ``GET /categories/{categoryId}``）。

    Args:
        id: 分类 ID
    """
    logger.debug(f"分类详情查询: id={id}")
    try:
        category = await CategoryService.get_category_by_id(id)
        if category is None:
            return Result.error(
                code=ResultCode.CATEGORY_NOT_EXIST, message="分类不存在"
            ).model_dump()
        return Result.success(data=category).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"查询分类详情失败: id={id}, error={e}")
        return Result.error(message="查询分类详情失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /{id}  -- 更新分类
# ---------------------------------------------------------------------------

@router.put("/{id}")
async def update_category(
    id: int,
    dto: CategoryUpdateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新现有分类的信息。

    禁止将分类的父级设为自己或其子孙节点（防止循环引用）。

    Args:
        id: 分类 ID
        dto: 更新数据
    """
    logger.info(f"分类更新请求: id={id}, user_id={user.user_id}")
    try:
        result = await CategoryService.update_category(
            category_id=id,
            dto=dto,
        )
        if result is None:
            logger.warning(f"分类更新失败-不存在: id={id}")
            return Result.error(
                code=ResultCode.CATEGORY_NOT_EXIST,
                message="分类不存在",
            ).model_dump()
        logger.info(f"分类更新成功: id={id}")
        return Result.success(message="分类更新成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分类更新失败: id={id}, error={e}")
        return Result.error(message="分类更新失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{id}  -- 删除分类
# ---------------------------------------------------------------------------

@router.delete("/{id}")
async def delete_category(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """删除分类（软删除）。

    删除前会检查是否存在子分类和关联文档，
    如果存在则拒绝删除并返回提示信息。

    Args:
        id: 分类 ID
    """
    logger.info(f"分类删除请求: id={id}, user_id={user.user_id}")
    try:
        await CategoryService.delete_category(category_id=id)
        logger.info(f"分类删除成功: id={id}")
        return Result.success(message="分类删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"分类删除失败: id={id}, error={e}")
        return Result.error(message="分类删除失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{id}/children  -- 获取子分类
# ---------------------------------------------------------------------------

@router.get("/{id}/children")
async def get_category_children(
    id: int,
    status: int = Query(default=None, ge=0, le=1, description="按状态筛选子分类"),
) -> Result:
    """获取指定父分类的直接子分类列表。

    Args:
        id: 父分类 ID
        status: 按状态筛选
    """
    logger.debug(f"子分类查询: parent_id={id}, status={status}")
    try:
        result = await CategoryService.get_category_children(
            parent_id=id,
            status=status,
        )
        logger.info(f"子分类查询成功: parent_id={id}, children_count={len(result)}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取子分类失败: parent_id={id}, error={e}")
        return Result.error(message="获取子分类失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{id}/documents/count  -- 获取分类文档数
# ---------------------------------------------------------------------------

@router.get("/{id}/documents/count")
async def get_category_document_count(
    id: int,
    include_children: bool = Query(default=True, description="是否包含子分类中的文档数"),
) -> Result:
    """获取指定分类中的文档总数。

    可选择是否将子分类的文档数也纳入统计。

    Args:
        id: 分类 ID
        include_children: 是否包含子分类
    """
    logger.debug(f"分类文档计数查询: category_id={id}, include_children={include_children}")
    try:
        count = await CategoryService.get_category_document_count(
            category_id=id,
            include_children=include_children,
        )
        logger.info(f"分类文档计数: category_id={id}, count={count}")
        return Result.success(data={"count": count}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取分类文档数失败: category_id={id}, error={e}")
        return Result.error(message="获取分类文档数失败").model_dump()
