"""数据字典服务层 - 与 Java DictService 完全对应。

提供数据字典类型和字典数据项的完整 CRUD 操作。
所有数据库操作均包含详细的中文日志记录，便于追踪和运维排查。
"""
from typing import Optional, List, Dict

from sqlalchemy import select, func, and_, or_
from loguru import logger

from common.serializer import model_to_dict
from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException
from apps.foundation.models import Dict as DictModel, DictData


class DictService:
    """数据字典管理服务。

    负责字典类型和字典数据项的全生命周期管理，包括：
      - 字典类型的增删改查
      - 字典数据项的增删改查
      - 按字典编码关联查询数据项
      - 分页查询与关键字搜索
    """

    DB_NAME = "foundation"

    # ---- Dict Type CRUD ----

    @staticmethod
    async def create_dict(dto) -> dict:
        """创建新的字典类型。

        在创建前检查 dict_code 是否已存在（唯一性校验）。

        Args:
            dto: 字典类型创建请求对象，包含 dict_code、dict_name、dict_type 等

        Returns:
            创建成功的字典类型字典数据

        Raises:
            BusinessException: 当 dict_code 已存在时抛出
        """
        logger.info(f"[字典服务] 开始创建字典类型: code={dto.dict_code}, name={dto.dict_name}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            # 检查字典编码唯一性
            existing = await session.execute(
                select(DictModel).where(
                    and_(DictModel.dict_code == dto.dict_code, DictModel.deleted == 0)
                )
            )
            if existing.scalar_one_or_none():
                logger.warning(f"[字典服务] 字典编码已存在: code={dto.dict_code}")
                raise BusinessException(ResultCode.PARAM_ERROR, f"字典编码 '{dto.dict_code}' 已存在")

            dict_obj = DictModel(
                dict_code=dto.dict_code,
                dict_name=dto.dict_name,
                dict_type=dto.dict_type,
                description=dto.description,
                sort=dto.sort,
                status=dto.status,
            )
            session.add(dict_obj)
            await session.flush()
            logger.info(f"[字典服务] 字典类型创建成功: id={dict_obj.id}, code={dto.dict_code}")
            return model_to_dict(dict_obj)

    @staticmethod
    async def update_dict(dict_id: int, dto) -> dict:
        """更新已有字典类型。

        仅更新传入的非空字段（部分更新模式）。

        Args:
            dict_id: 要更新的字典类型 ID
            dto: 更新数据对象，所有字段均为可选

        Returns:
            更新后的字典类型字典数据

        Raises:
            BusinessException: 当字典类型不存在时抛出
        """
        logger.info(f"[字典服务] 开始更新字典类型: id={dict_id}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            result = await session.execute(
                select(DictModel).where(
                    and_(DictModel.id == dict_id, DictModel.deleted == 0)
                )
            )
            dict_obj = result.scalar_one_or_none()
            if not dict_obj:
                logger.warning(f"[字典服务] 字典类型不存在: id={dict_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典类型不存在")

            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(dict_obj, key, value)

            await session.flush()
            logger.info(f"[字典服务] 字典类型更新成功: id={dict_id}")
            return model_to_dict(dict_obj)

    @staticmethod
    async def delete_dict(dict_id: int) -> None:
        """软删除字典类型及其所有关联的数据项。

        同时将字典类型和所有关联的 DictData 记录标记为 deleted=1。

        Args:
            dict_id: 要删除的字典类型 ID

        Raises:
            BusinessException: 当字典类型不存在时抛出
        """
        logger.info(f"[字典服务] 开始删除字典类型及其数据项: id={dict_id}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            result = await session.execute(
                select(DictModel).where(
                    and_(DictModel.id == dict_id, DictModel.deleted == 0)
                )
            )
            dict_obj = result.scalar_one_or_none()
            if not dict_obj:
                logger.warning(f"[字典服务] 字典类型不存在: id={dict_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典类型不存在")

            # 软删除字典类型
            dict_obj.deleted = 1

            # 软删除关联的字典数据项
            data_result = await session.execute(
                select(DictData).where(
                    and_(DictData.dict_id == dict_id, DictData.deleted == 0)
                )
            )
            data_items = data_result.scalars().all()
            deleted_count = 0
            for data in data_items:
                data.deleted = 1
                deleted_count += 1

            await session.flush()
            logger.info(f"[字典服务] 字典类型及数据项删除成功: id={dict_id}, code={dict_obj.dict_code}, 关联数据项数量={deleted_count}")

    @staticmethod
    async def list_dicts() -> List[dict]:
        """获取所有未删除的字典类型列表（不分页）。

        结果按 sort 字段和 id 升序排列。

        Returns:
            字典类型字典列表
        """
        logger.debug("[字典服务] 查询所有字典类型")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            result = await session.execute(
                select(DictModel)
                .where(DictModel.deleted == 0)
                .order_by(DictModel.sort, DictModel.id)
            )
            dicts = result.scalars().all()
            logger.info(f"[字典服务] 获取字典类型列表完成, 数量={len(dicts)}")
            return [model_to_dict(d) for d in dicts]

    @staticmethod
    async def page_dicts(
        current: int = 1,
        size: int = 10,
        keyword: Optional[str] = None,
    ) -> PageResult[dict]:
        """分页查询字典类型列表。

        支持按关键字对字典名称和字典编码进行模糊搜索。

        Args:
            current: 当前页码，从 1 开始
            size: 每页条数
            keyword: 搜索关键字，模糊匹配 dict_name 和 dict_code（可选）

        Returns:
            分页结果对象，包含当前页数据和总记录数
        """
        logger.info(f"[字典服务] 分页查询字典类型: current={current}, size={size}, keyword={keyword}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            # 构建查询条件
            conditions = [DictModel.deleted == 0]

            if keyword:
                # 对字典名称和编码进行模糊搜索
                conditions.append(
                    or_(
                        DictModel.dict_name.contains(keyword),
                        DictModel.dict_code.contains(keyword),
                    )
                )
                logger.debug(f"[字典服务] 搜索关键字: {keyword}")

            # 统计总数
            count_stmt = select(func.count()).select_from(DictModel).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询
            stmt = select(DictModel).where(and_(*conditions))
            stmt = stmt.offset((current - 1) * size).limit(size)
            stmt = stmt.order_by(DictModel.sort, DictModel.id)

            result = await session.execute(stmt)
            dicts = result.scalars().all()

            records = [model_to_dict(d) for d in dicts]
            logger.info(f"[字典服务] 分页查询字典类型完成: total={total}, current_page={len(records)}")
            return PageResult.of(current, size, total, records)

    @staticmethod
    async def get_dict_data_by_type(dict_type: str) -> Optional[dict]:
        """根据字典类型编码（dict_type）获取字典类型及其数据项。

        返回包含字典类型详情和所有启用状态的数据项列表。

        Args:
            dict_type: 字典类型编码，如 'document_status'

        Returns:
            包含字典类型信息和数据项列表的字典，类型不存在时返回 None
        """
        logger.info(f"[字典服务] 查询字典类型及数据: dict_type={dict_type}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            # 获取字典类型
            result = await session.execute(
                select(DictModel).where(
                    and_(DictModel.dict_type == dict_type, DictModel.deleted == 0)
                )
            )
            dict_obj = result.scalar_one_or_none()
            if not dict_obj:
                logger.debug(f"[字典服务] 字典类型不存在: dict_type={dict_type}")
                return None

            # 获取该类型下所有启用状态的字典数据项
            data_result = await session.execute(
                select(DictData)
                .where(
                    and_(
                        DictData.dict_id == dict_obj.id,
                        DictData.deleted == 0,
                        DictData.status == 1,
                    )
                )
                .order_by(DictData.dict_sort, DictData.id)
            )
            data_list = data_result.scalars().all()

            result_dict = model_to_dict(dict_obj)
            result_dict["dictDataList"] = [model_to_dict(d) for d in data_list]
            logger.info(f"[字典服务] 字典类型查询成功: dict_type={dict_type}, 数据项数量={len(data_list)}")
            return result_dict

    # ---- Dict Data CRUD ----

    @staticmethod
    async def create_dict_data(dto) -> dict:
        """创建新的字典数据项。

        在创建前验证父级字典类型是否存在。

        Args:
            dto: 字典数据项创建请求对象，包含 dict_id、dict_label、dict_value 等

        Returns:
            创建成功的字典数据项字典

        Raises:
            BusinessException: 当父级字典类型不存在时抛出
        """
        logger.info(f"[字典服务] 创建字典数据项: dict_id={dto.dict_id}, label={dto.dict_label}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            # 验证父级字典类型是否存在
            dict_result = await session.execute(
                select(DictModel).where(
                    and_(DictModel.id == dto.dict_id, DictModel.deleted == 0)
                )
            )
            parent = dict_result.scalar_one_or_none()
            if not parent:
                logger.warning(f"[字典服务] 父级字典类型不存在: dict_id={dto.dict_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典类型不存在")

            # 使用提供的 dict_code 或继承自父级字典类型
            dict_code = dto.dict_code if dto.dict_code else parent.dict_code

            data = DictData(
                dict_id=dto.dict_id,
                dict_code=dict_code,
                dict_label=dto.dict_label,
                dict_value=dto.dict_value,
                dict_sort=dto.dict_sort,
                css_class=dto.css_class,
                list_class=dto.list_class,
                is_default=dto.is_default,
                status=dto.status,
            )
            session.add(data)
            await session.flush()
            logger.info(f"[字典服务] 字典数据项创建成功: id={data.id}, dict_id={dto.dict_id}")
            return model_to_dict(data)

    @staticmethod
    async def update_dict_data(data_id: int, dto) -> dict:
        """更新已有字典数据项。

        仅更新传入的非空字段（部分更新模式）。

        Args:
            data_id: 要更新的数据项 ID
            dto: 更新数据对象

        Returns:
            更新后的字典数据项字典

        Raises:
            BusinessException: 当数据项不存在时抛出
        """
        logger.info(f"[字典服务] 更新字典数据项: id={data_id}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            result = await session.execute(
                select(DictData).where(
                    and_(DictData.id == data_id, DictData.deleted == 0)
                )
            )
            data = result.scalar_one_or_none()
            if not data:
                logger.warning(f"[字典服务] 字典数据项不存在: id={data_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典数据不存在")

            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(data, key, value)

            await session.flush()
            logger.info(f"[字典服务] 字典数据项更新成功: id={data_id}")
            return model_to_dict(data)

    @staticmethod
    async def delete_dict_data(data_id: int) -> None:
        """软删除字典数据项。

        将数据项的 deleted 标记设置为 1。

        Args:
            data_id: 要删除的数据项 ID

        Raises:
            BusinessException: 当数据项不存在时抛出
        """
        logger.info(f"[字典服务] 删除字典数据项: id={data_id}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            result = await session.execute(
                select(DictData).where(
                    and_(DictData.id == data_id, DictData.deleted == 0)
                )
            )
            data = result.scalar_one_or_none()
            if not data:
                logger.warning(f"[字典服务] 字典数据项不存在: id={data_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典数据不存在")

            data.deleted = 1
            await session.flush()
            logger.info(f"[字典服务] 字典数据项删除成功: id={data_id}")

    @staticmethod
    async def delete_dict_data_by_code(dict_code: str, data_id: int) -> None:
        """根据字典编码（dict_code）和数据项 ID 删除字典数据项。

        首先根据 dict_code 查找字典类型，然后验证数据项属于该字典类型后软删除。
        与 Java 后端 `DictService.deleteDictDataByCode` 方法对齐。

        Args:
            dict_code: 字典编码，如 'document_status'
            data_id: 要删除的数据项 ID

        Raises:
            BusinessException: 当字典类型不存在或数据项不属于该类型时抛出
        """
        logger.info(f"[字典服务] 根据编码删除字典数据项: dict_code={dict_code}, data_id={data_id}")
        async with db_manager.get_session(DictService.DB_NAME) as session:
            # 根据 dict_code 查找字典类型
            dict_result = await session.execute(
                select(DictModel).where(
                    and_(DictModel.dict_code == dict_code, DictModel.deleted == 0)
                )
            )
            dict_obj = dict_result.scalar_one_or_none()
            if not dict_obj:
                logger.warning(f"[字典服务] 字典编码不存在: dict_code={dict_code}")
                raise BusinessException(ResultCode.NOT_FOUND, f"字典编码 '{dict_code}' 不存在")

            # 查找该数据项并验证属于该字典类型
            data_result = await session.execute(
                select(DictData).where(
                    and_(
                        DictData.id == data_id,
                        DictData.dict_id == dict_obj.id,
                        DictData.deleted == 0,
                    )
                )
            )
            data = data_result.scalar_one_or_none()
            if not data:
                logger.warning(f"[字典服务] 字典数据项不存在或不属于该类型: dict_code={dict_code}, data_id={data_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "字典数据不存在或不属于指定的字典类型")

            data.deleted = 1
            await session.flush()
            logger.info(f"[字典服务] 根据编码删除字典数据项成功: dict_code={dict_code}, data_id={data_id}")
