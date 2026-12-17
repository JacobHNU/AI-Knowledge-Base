"""数据字典 REST API 路由 - 与 Java DictController 完全对应。

提供数据字典类型和字典数据项的 CRUD 接口：
  字典类型 (Dict Type):
    - GET    /dicts        获取所有字典类型列表
    - GET    /dicts/page   分页查询字典类型列表（NEW - 与 Java 后端对齐）
    - GET    /dicts/{dict_type}  根据 dict_type 获取字典类型及其数据项
    - POST   /dicts        创建字典类型
    - PUT    /dicts/{dict_id}    更新字典类型
    - DELETE /dicts/{dict_id}    删除字典类型（软删除，同时删除关联数据项）
  字典数据项 (Dict Data):
    - POST   /dicts/data         创建字典数据项
    - PUT    /dicts/data/{data_id}  更新字典数据项
    - DELETE /dicts/data/{data_id}  删除字典数据项（软删除）
    - DELETE /dicts/{dict_code}/data/{data_id}  根据字典编码删除数据项（NEW - 与 Java 后端对齐）
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.deps import get_optional_user, get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.dict import (
    DictCreateDTO, DictUpdateDTO, DictDataDTO, DictDataUpdateDTO,
)
from apps.foundation.services.dict_service import DictService

router = APIRouter()


# ============================================================
# Dict Type 端点 - 字典类型管理
# ============================================================

@router.get("/page")
async def page_dicts(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    keyword: Optional[str] = Query(None, description="按字典名称或编码模糊搜索"),
    user: UserContext = Depends(get_current_user),
):
    """分页查询字典类型列表。

    支持按关键字（keyword）对字典名称和字典编码进行模糊搜索。
    返回标准分页结果，包含当前页数据、总记录数等。

    Args:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-100
        keyword: 搜索关键字，模糊匹配字典名称和编码（可选）
        user: 当前登录用户上下文（通过 JWT Token 注入）

    Returns:
        分页字典类型列表的统一响应
    """
    logger.info(f"[字典路由] 分页查询字典类型: current={current}, size={size}, keyword={keyword}, user_id={user.user_id}")
    result = await DictService.page_dicts(current=current, size=size, keyword=keyword)
    logger.info(f"[字典路由] 分页查询字典类型完成: total={result.total}")
    return Result.success(data=result.model_dump())


@router.get("")
async def list_dicts(
    user: UserContext = Depends(get_optional_user),
):
    """获取所有字典类型列表（不分页）。

    按 sort 字段和 id 升序排列。

    Args:
        user: 当前用户上下文（可选认证）

    Returns:
        所有字典类型的列表
    """
    logger.debug("[字典路由] 查询所有字典类型")
    dicts = await DictService.list_dicts()
    logger.info(f"[字典路由] 获取字典类型列表完成, 数量={len(dicts)}")
    return Result.success(data=dicts)


@router.get("/{dict_type}")
async def get_dict_data_by_type(
    dict_type: str,
    user: UserContext = Depends(get_optional_user),
):
    """根据字典类型编码（dict_type）获取字典类型及其数据项详情。

    返回包含字典类型信息和关联的字典数据项列表的完整数据。

    Args:
        dict_type: 字典类型编码，例如 'document_status'、'user_role_type' 等
        user: 当前用户上下文（可选认证）

    Returns:
        字典类型及数据项的综合信息，不存在时返回 404 错误
    """
    logger.info(f"[字典路由] 查询字典类型及数据: dict_type={dict_type}")
    result = await DictService.get_dict_data_by_type(dict_type)
    if not result:
        logger.warning(f"[字典路由] 字典类型不存在: dict_type={dict_type}")
        return Result.error(message=f"字典类型 '{dict_type}' 不存在")
    logger.info(f"[字典路由] 字典类型查询成功: dict_type={dict_type}, 数据项数量={len(result.get('dict_data_list', []))}")
    return Result.success(data=result)


@router.post("")
async def create_dict(
    dto: DictCreateDTO,
    user: UserContext = Depends(get_current_user),
):
    """创建新的字典类型。

    字典编码（dict_code）必须唯一，重复创建会返回业务异常。

    Args:
        dto: 字典类型创建请求体，包含 dict_code、dict_name、dict_type 等
        user: 当前登录用户上下文

    Returns:
        创建成功的字典类型数据
    """
    logger.info(f"[字典路由] 创建字典类型: code={dto.dict_code}, name={dto.dict_name}, user_id={user.user_id}")
    data = await DictService.create_dict(dto)
    logger.info(f"[字典路由] 字典类型创建成功: id={data['id']}")
    return Result.success(data=data, message="创建成功")


@router.put("/{dict_id}")
async def update_dict(
    dict_id: int,
    dto: DictUpdateDTO,
    user: UserContext = Depends(get_current_user),
):
    """更新已有字典类型。

    仅更新传入的非空字段（部分更新）。

    Args:
        dict_id: 要更新的字典类型 ID
        dto: 字典类型更新请求体，所有字段均为可选
        user: 当前登录用户上下文

    Returns:
        更新后的字典类型数据
    """
    logger.info(f"[字典路由] 更新字典类型: id={dict_id}, user_id={user.user_id}")
    data = await DictService.update_dict(dict_id, dto)
    logger.info(f"[字典路由] 字典类型更新成功: id={dict_id}")
    return Result.success(data=data, message="更新成功")


@router.delete("/{dict_id}")
async def delete_dict(
    dict_id: int,
    user: UserContext = Depends(get_current_user),
):
    """软删除字典类型及其所有关联的字典数据项。

    字典类型和关联数据项均会被标记为 deleted=1，不会物理删除。

    Args:
        dict_id: 要删除的字典类型 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[字典路由] 删除字典类型: id={dict_id}, user_id={user.user_id}")
    await DictService.delete_dict(dict_id)
    logger.info(f"[字典路由] 字典类型删除成功: id={dict_id}")
    return Result.success(message="删除成功")


# ============================================================
# Dict Data 端点 - 字典数据项管理
# 静态路径 (/data) 优先于参数化路径 (/{dict_type})
# ============================================================

@router.post("/data")
async def create_dict_data(
    dto: DictDataDTO,
    user: UserContext = Depends(get_current_user),
):
    """创建新的字典数据项。

    创建前会验证父级字典类型是否存在。

    Args:
        dto: 字典数据项创建请求体，包含 dict_id、dict_label、dict_value 等
        user: 当前登录用户上下文

    Returns:
        创建成功的字典数据项
    """
    logger.info(f"[字典路由] 创建字典数据项: dict_id={dto.dict_id}, label={dto.dict_label}, user_id={user.user_id}")
    data = await DictService.create_dict_data(dto)
    logger.info(f"[字典路由] 字典数据项创建成功: id={data['id']}")
    return Result.success(data=data, message="创建成功")


@router.put("/data/{data_id}")
async def update_dict_data(
    data_id: int,
    dto: DictDataUpdateDTO,
    user: UserContext = Depends(get_current_user),
):
    """更新已有字典数据项。

    仅更新传入的非空字段（部分更新）。

    Args:
        data_id: 要更新的字典数据项 ID
        dto: 字典数据项更新请求体
        user: 当前登录用户上下文

    Returns:
        更新后的字典数据项
    """
    logger.info(f"[字典路由] 更新字典数据项: id={data_id}, user_id={user.user_id}")
    data = await DictService.update_dict_data(data_id, dto)
    logger.info(f"[字典路由] 字典数据项更新成功: id={data_id}")
    return Result.success(data=data, message="更新成功")


@router.delete("/data/{data_id}")
async def delete_dict_data(
    data_id: int,
    user: UserContext = Depends(get_current_user),
):
    """软删除字典数据项。

    将数据项的 deleted 标记设置为 1。

    Args:
        data_id: 要删除的字典数据项 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[字典路由] 删除字典数据项: id={data_id}, user_id={user.user_id}")
    await DictService.delete_dict_data(data_id)
    logger.info(f"[字典路由] 字典数据项删除成功: id={data_id}")
    return Result.success(message="删除成功")


@router.delete("/{dict_code}/data/{data_id}")
async def delete_dict_data_by_code(
    dict_code: str,
    data_id: int,
    user: UserContext = Depends(get_current_user),
):
    """根据字典编码（dict_code）和字典数据项 ID 删除字典数据项。

    该端点先根据 dict_code 查找字典类型，再验证数据项属于该字典类型后软删除。
    与 Java 后端 `DELETE /dicts/{code}/data/{id}` 端点对齐。

    Args:
        dict_code: 字典编码，如 'document_status'
        data_id: 要删除的字典数据项 ID
        user: 当前登录用户上下文

    Returns:
        操作结果消息
    """
    logger.info(f"[字典路由] 根据编码删除字典数据项: dict_code={dict_code}, data_id={data_id}, user_id={user.user_id}")
    await DictService.delete_dict_data_by_code(dict_code, data_id)
    logger.info(f"[字典路由] 根据编码删除字典数据项成功: dict_code={dict_code}, data_id={data_id}")
    return Result.success(message="删除成功")
