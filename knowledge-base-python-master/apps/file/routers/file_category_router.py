"""文件分类 REST API 路由 - 与 Java CategoryController 完全对应。

路由前缀：``/api/file/categories``（在 main.py 中注册）

| 方法   | 路径                        | 说明                     |
|--------|-----------------------------|--------------------------|
| GET    | ``/``                       | 获取所有分类（平铺列表） |
| GET    | ``/tree``                   | 获取分类树               |
| GET    | ``/children/{parent_id}``   | 获取直接子分类           |
| POST   | ``/``                       | 创建分类                 |
| PUT    | ``/``                       | 更新分类（ID 在请求体）  |
| GET    | ``/{category_id}``          | 获取分类详情             |
| PUT    | ``/{category_id}/enable``   | 启用分类                 |
| PUT    | ``/{category_id}/disable``  | 禁用分类                 |
| DELETE | ``/{category_id}``          | 删除分类（逻辑删除）     |

⚠️ FastAPI 按注册顺序匹配路由：``/tree``、``/children/...`` 等静态路径
   必须声明在 ``/{category_id}`` 之前，否则会被参数化路径抢先匹配。
"""

from fastapi import APIRouter, Depends
from loguru import logger

from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException, NotFoundException
from common.result import Result
from apps.file.schemas.file_category import FileCategoryCreate, FileCategoryUpdate
from apps.file.services.file_category_service import FileCategoryService

router = APIRouter()

_CurrentUser = Depends(get_current_user)


# ---------------------------------------------------------------------------
# GET "" - 获取所有分类（平铺列表）
# ---------------------------------------------------------------------------

@router.get("")
async def list_categories(user: UserContext = _CurrentUser) -> Result:
    """获取所有未删除的文件分类（平铺列表，含层级与排序）。"""
    logger.info(f"[文件分类] 查询分类列表: user={user.user_id}")
    records = await FileCategoryService.list_all()
    return Result.success(data=records).model_dump()


# ---------------------------------------------------------------------------
# GET /tree - 获取分类树
# ---------------------------------------------------------------------------

@router.get("/tree")
async def get_category_tree(user: UserContext = _CurrentUser) -> Result:
    """获取启用状态的分类树结构（递归嵌套 children）。"""
    logger.info(f"[文件分类] 查询分类树: user={user.user_id}")
    tree = await FileCategoryService.get_tree()
    return Result.success(data=tree).model_dump()


# ---------------------------------------------------------------------------
# GET /children/{parent_id} - 获取直接子分类
# ---------------------------------------------------------------------------

@router.get("/children/{parent_id}")
async def get_children(
    parent_id: int,
    user: UserContext = _CurrentUser,
) -> Result:
    """获取指定父分类下启用状态的直接子分类（parent_id=0 表示顶级）。"""
    logger.info(f"[文件分类] 查询子分类: parent_id={parent_id}, user={user.user_id}")
    records = await FileCategoryService.get_children(parent_id)
    return Result.success(data=records).model_dump()


# ---------------------------------------------------------------------------
# POST "" - 创建分类
# ---------------------------------------------------------------------------

@router.post("")
async def create_category(
    dto: FileCategoryCreate,
    user: UserContext = _CurrentUser,
) -> Result:
    """创建文件分类（名称唯一，层级最多 5 级）。"""
    logger.info(f"[文件分类] 创建分类: name={dto.name}, user={user.user_id}")
    try:
        result = await FileCategoryService.create(dto)
        return Result.success(data=result, message="分类创建成功").model_dump()
    except (BusinessException, NotFoundException):
        raise
    except Exception as e:
        logger.error(f"[文件分类] 创建失败: name={dto.name}, error={e}")
        return Result.error(message="分类创建失败").model_dump()


# ---------------------------------------------------------------------------
# PUT "" - 更新分类（ID 在请求体，与 Java 一致）
# ---------------------------------------------------------------------------

@router.put("")
async def update_category(
    dto: FileCategoryUpdate,
    user: UserContext = _CurrentUser,
) -> Result:
    """更新文件分类信息（ID 来自请求体，仅更新非空字段）。"""
    logger.info(f"[文件分类] 更新分类: id={dto.id}, user={user.user_id}")
    try:
        result = await FileCategoryService.update(dto)
        return Result.success(data=result, message="分类更新成功").model_dump()
    except (BusinessException, NotFoundException):
        raise
    except Exception as e:
        logger.error(f"[文件分类] 更新失败: id={dto.id}, error={e}")
        return Result.error(message="分类更新失败").model_dump()


# ---------------------------------------------------------------------------
# GET /{category_id} - 获取分类详情
# ---------------------------------------------------------------------------

@router.get("/{category_id}")
async def get_category(
    category_id: int,
    user: UserContext = _CurrentUser,
) -> Result:
    """根据 ID 获取文件分类详情。"""
    logger.info(f"[文件分类] 查询分类详情: id={category_id}, user={user.user_id}")
    record = await FileCategoryService.get_by_id(category_id)
    if not record:
        return Result.error(message="分类不存在").model_dump()
    return Result.success(data=record).model_dump()


# ---------------------------------------------------------------------------
# PUT /{category_id}/enable - 启用分类
# ---------------------------------------------------------------------------

@router.put("/{category_id}/enable")
async def enable_category(
    category_id: int,
    user: UserContext = _CurrentUser,
) -> Result:
    """启用指定文件分类。"""
    logger.info(f"[文件分类] 启用分类: id={category_id}, user={user.user_id}")
    result = await FileCategoryService.enable(category_id)
    return Result.success(data=result, message="分类已启用").model_dump()


# ---------------------------------------------------------------------------
# PUT /{category_id}/disable - 禁用分类
# ---------------------------------------------------------------------------

@router.put("/{category_id}/disable")
async def disable_category(
    category_id: int,
    user: UserContext = _CurrentUser,
) -> Result:
    """禁用指定文件分类。"""
    logger.info(f"[文件分类] 禁用分类: id={category_id}, user={user.user_id}")
    result = await FileCategoryService.disable(category_id)
    return Result.success(data=result, message="分类已禁用").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{category_id} - 删除分类
# ---------------------------------------------------------------------------

@router.delete("/{category_id}")
async def delete_category(
    category_id: int,
    user: UserContext = _CurrentUser,
) -> Result:
    """逻辑删除指定文件分类（存在子分类时禁止删除）。"""
    logger.info(f"[文件分类] 删除分类: id={category_id}, user={user.user_id}")
    await FileCategoryService.delete(category_id)
    return Result.success(message="分类已删除").model_dump()
