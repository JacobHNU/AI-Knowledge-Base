"""通知模板服务层 - 与 Java NotificationTemplateService 完全对应。

提供通知模板的增删改查、启用状态管理及测试发送功能。
所有操作均包含详细的中文日志记录，便于运维排查问题。
"""
import json
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

from sqlalchemy import select, func, and_, update, delete
from loguru import logger

from common.serializer import model_to_dict
from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException
from apps.foundation.models import NotificationTemplate, Notification
from apps.foundation.schemas.notification_template import (
    NotificationTemplateCreate,
    NotificationTemplateUpdate,
    NotificationTemplateVO,
    NotificationTemplateQueryDTO,
)


class NotificationTemplateService:
    """通知模板管理服务。

    负责通知模板的全生命周期管理，包括：
      - 模板 CRUD 操作
      - 分页查询与条件筛选
      - 启用/停用状态切换
      - 模板测试发送（生成实际通知记录）
    """

    DB_NAME = "foundation"

    @staticmethod
    async def create(dto: NotificationTemplateCreate) -> dict:
        """创建新的通知模板。

        在创建前会检查 template_code 是否已存在（唯一性校验）。

        Args:
            dto: 通知模板创建请求数据

        Returns:
            创建成功的模板字典数据

        Raises:
            BusinessException: 当模板编码已存在时抛出
        """
        logger.info(f"[通知模板] 开始创建模板: code={dto.template_code}, name={dto.template_name}, type={dto.notification_type}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            # 检查 template_code 唯一性
            existing = await session.execute(
                select(NotificationTemplate).where(
                    and_(
                        NotificationTemplate.template_code == dto.template_code,
                        NotificationTemplate.deleted == 0,
                    )
                )
            )
            if existing.scalar_one_or_none():
                logger.warning(f"[通知模板] 模板编码已存在: code={dto.template_code}")
                raise BusinessException(ResultCode.PARAM_ERROR, f"模板编码 '{dto.template_code}' 已存在")

            template = NotificationTemplate(
                template_code=dto.template_code,
                template_name=dto.template_name,
                notification_type=dto.notification_type,
                title=dto.title,
                content=dto.content,
                variables=dto.variables,
                description=dto.description,
                is_active=dto.is_active,
            )
            session.add(template)
            await session.flush()

            logger.info(f"[通知模板] 模板创建成功: id={template.id}, code={template.template_code}")
            return model_to_dict(template)

    @staticmethod
    async def update(template_id: int, dto: NotificationTemplateUpdate) -> dict:
        """更新已有通知模板。

        仅更新传入的非空字段（部分更新）。

        Args:
            template_id: 要更新的模板 ID
            dto: 更新数据对象

        Returns:
            更新后的模板字典数据

        Raises:
            BusinessException: 当模板不存在时抛出
        """
        logger.info(f"[通知模板] 开始更新模板: id={template_id}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            result = await session.execute(
                select(NotificationTemplate).where(
                    and_(NotificationTemplate.id == template_id, NotificationTemplate.deleted == 0)
                )
            )
            template = result.scalar_one_or_none()
            if not template:
                logger.warning(f"[通知模板] 模板不存在: id={template_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "通知模板不存在")

            # 部分更新：仅设置非空字段
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(template, key, value)

            await session.flush()

            logger.info(f"[通知模板] 模板更新成功: id={template.id}, code={template.template_code}")
            return model_to_dict(template)

    @staticmethod
    async def delete(template_id: int) -> None:
        """软删除通知模板。

        将模板的 deleted 标记设置为 1，不会物理删除数据库记录。

        Args:
            template_id: 要删除的模板 ID

        Raises:
            BusinessException: 当模板不存在时抛出
        """
        logger.info(f"[通知模板] 开始删除模板: id={template_id}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            result = await session.execute(
                select(NotificationTemplate).where(
                    and_(NotificationTemplate.id == template_id, NotificationTemplate.deleted == 0)
                )
            )
            template = result.scalar_one_or_none()
            if not template:
                logger.warning(f"[通知模板] 模板不存在，无法删除: id={template_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "通知模板不存在")

            template.deleted = 1
            await session.flush()

            logger.info(f"[通知模板] 模板删除成功: id={template_id}, code={template.template_code}")

    @staticmethod
    async def get_by_id(template_id: int) -> Optional[dict]:
        """根据 ID 获取单个通知模板详情。

        Args:
            template_id: 模板 ID

        Returns:
            模板字典数据，不存在时返回 None
        """
        logger.debug(f"[通知模板] 查询模板详情: id={template_id}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            result = await session.execute(
                select(NotificationTemplate).where(
                    and_(NotificationTemplate.id == template_id, NotificationTemplate.deleted == 0)
                )
            )
            template = result.scalar_one_or_none()
            if not template:
                logger.debug(f"[通知模板] 模板不存在: id={template_id}")
                return None
            return model_to_dict(template)

    @staticmethod
    async def list_all(
        current: int = 1,
        size: int = 10,
        notification_type: Optional[str] = None,
        is_active: Optional[int] = None,
    ) -> PageResult[dict]:
        """分页查询通知模板列表。

        支持按通知类型和启用状态进行筛选。

        Args:
            current: 当前页码，从 1 开始
            size: 每页条数
            notification_type: 按通知类型筛选（可选）
            is_active: 按启用状态筛选（可选）：0=停用, 1=启用, None=全部

        Returns:
            分页结果对象，包含当前页数据、总记录数等
        """
        logger.info(f"[通知模板] 分页查询模板: current={current}, size={size}, type={notification_type}, active={is_active}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            # 构建查询条件
            conditions = [NotificationTemplate.deleted == 0]

            if notification_type:
                conditions.append(NotificationTemplate.notification_type == notification_type)
                logger.debug(f"[通知模板] 按通知类型筛选: {notification_type}")
            if is_active is not None:
                conditions.append(NotificationTemplate.is_active == is_active)
                logger.debug(f"[通知模板] 按启用状态筛选: {is_active}")

            # 统计总数
            count_stmt = select(func.count()).select_from(NotificationTemplate).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询
            stmt = select(NotificationTemplate).where(and_(*conditions))
            stmt = stmt.offset((current - 1) * size).limit(size)
            stmt = stmt.order_by(NotificationTemplate.created_at.desc())

            result = await session.execute(stmt)
            templates = result.scalars().all()

            records = [model_to_dict(t) for t in templates]
            logger.info(f"[通知模板] 分页查询完成: total={total}, current_page_records={len(records)}")
            return PageResult.of(current, size, total, records)

    @staticmethod
    async def list_active() -> List[dict]:
        """获取所有启用的通知模板列表。

        用于前端下拉选择或系统自动选择启用的模板。

        Returns:
            启用状态模板列表
        """
        logger.info("[通知模板] 查询所有启用模板")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            result = await session.execute(
                select(NotificationTemplate).where(
                    and_(
                        NotificationTemplate.deleted == 0,
                        NotificationTemplate.is_active == 1,
                    )
                ).order_by(NotificationTemplate.created_at.desc())
            )
            templates = result.scalars().all()

            records = [model_to_dict(t) for t in templates]
            logger.info(f"[通知模板] 启用模板数量: {len(records)}")
            return records

    @staticmethod
    async def test_send(template_id: int, user_id: int) -> dict:
        """测试发送：使用模板向指定用户发送一条测试通知。

        该方法会将模板内容中的变量替换后，创建一条实际的 Notification 记录。
        如果模板中包含未替换的变量占位符，会保留原样（不报错）。

        Args:
            template_id: 模板 ID
            user_id: 接收测试通知的目标用户 ID

        Returns:
            创建的通知记录字典

        Raises:
            BusinessException: 当模板不存在或已停用时抛出
        """
        logger.info(f"[通知模板] 测试发送: template_id={template_id}, user_id={user_id}")
        async with db_manager.get_session(NotificationTemplateService.DB_NAME) as session:
            # 获取模板
            result = await session.execute(
                select(NotificationTemplate).where(
                    and_(NotificationTemplate.id == template_id, NotificationTemplate.deleted == 0)
                )
            )
            template = result.scalar_one_or_none()
            if not template:
                logger.warning(f"[通知模板] 模板不存在，无法测试发送: id={template_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "通知模板不存在")

            if template.is_active != 1:
                logger.warning(f"[通知模板] 模板已停用，无法测试发送: id={template_id}, active={template.is_active}")
                raise BusinessException(ResultCode.PARAM_ERROR, "通知模板已停用，无法发送测试通知")

            # 变量替换（基础实现：替换常见占位符）
            title = template.title
            content = template.content
            # 替换常见系统变量
            replacements = {
                "{username}": f"user_{user_id}",
                "{user_id}": str(user_id),
                "{datetime}": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                "{system_name}": "企业知识库系统",
            }
            for var, val in replacements.items():
                title = title.replace(var, val)
                content = content.replace(var, val)

            # 创建通知记录
            notification = Notification(
                user_id=user_id,
                user_name=f"user_{user_id}",
                notification_type=template.notification_type.lower(),
                title=title,
                content=content,
            )
            session.add(notification)
            await session.flush()

            logger.info(f"[通知模板] 测试发送成功: template_id={template_id}, notification_id={notification.id}")
            d = model_to_dict(notification)
            d["templateId"] = template.id
            d["templateName"] = template.template_name
            d["sentAt"] = datetime.now(timezone.utc).isoformat()
            return d

