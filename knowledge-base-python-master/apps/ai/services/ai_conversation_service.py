"""AI对话管理服务 - 对话和消息的增删改查操作。

提供对话的创建、查询、更新标题、软删除等完整的CRUD功能。
与Java后端的 AiConversationServiceImpl 功能一一对应。
"""

from datetime import datetime, timezone
from typing import Optional, List, Any, Tuple

from sqlalchemy import select, and_, update, func
from loguru import logger

from common.database import db_manager
from common.result import ResultCode
from common.exceptions import BusinessException, NotFoundException
from apps.ai.models import Conversation, Message


class ConversationService:
    """AI对话管理CRUD服务。

    所有方法均为静态方法，可直接通过类名调用，无需实例化。
    每个方法内部管理自己的数据库会话生命周期。

    响应字段命名与 Java ConversationVO / MessageVO 保持一致（camelCase）。
    """

    # ---- 序列化辅助 ----

    @staticmethod
    def _to_conversation_vo(c: Conversation, messages: list = None) -> dict:
        """将 Conversation ORM 对象转为 Java ConversationVO 格式的 dict。

        与 Java AiConversationServiceImpl.convertToVO() 输出完全一致。
        """
        d: dict[str, Any] = {
            "id": str(c.id) if isinstance(c.id, int) and c.id > 2_000_000_000 else c.id,
            "title": c.title,
            "model": c.model_name or "qwen-turbo",
            "tokensUsed": c.tokens_used if hasattr(c, "tokens_used") and c.tokens_used is not None else 0,
            "messageCount": c.message_count or 0,
            "status": c.status if hasattr(c, "status") and c.status is not None else 0,
            "createdAt": c.created_at.isoformat() if hasattr(c, "created_at") and c.created_at else None,
            "updatedAt": c.updated_at.isoformat() if c.updated_at else None,
        }
        if messages is not None:
            d["messages"] = messages
        return d

    @staticmethod
    def _to_message_vo(m: Message) -> dict:
        """将 Message ORM 对象转为 Java MessageVO 格式的 dict。"""
        return {
            "id": str(m.id) if isinstance(m.id, int) and m.id > 2_000_000_000 else m.id,
            "conversationId": str(m.conversation_id) if isinstance(m.conversation_id, int) and m.conversation_id > 2_000_000_000 else m.conversation_id,
            "role": m.role,
            "content": m.content,
            "tokens": m.tokens or 0,
            "createdAt": m.created_at.isoformat() if hasattr(m, "created_at") and m.created_at else None,
        }

    # ---- 对话 CRUD ----

    @staticmethod
    async def list_conversations(
        user_id: int,
        current: int = 1,
        size: int = 10,
    ) -> Tuple[List[dict], int]:
        """分页获取用户对话列表（匹配 Java listConversations）。

        按最后消息时间降序排列，只返回未删除的对话。

        Args:
            user_id: 用户ID。
            current: 当前页码，从1开始。
            size: 每页条数。

        Returns:
            tuple: (对话VO列表, 总条数)。
        """
        logger.info(f"查询对话列表: user_id={user_id}, page={current}/{size}")
        if user_id == 0:
            return [], 0

        async with db_manager.get_ai_session() as session:
            # 查询总数
            count_stmt = (
                select(func.count())
                .select_from(Conversation)
                .where(
                    and_(
                        Conversation.user_id == user_id,
                        Conversation.deleted == 0,
                    )
                )
            )
            count_result = await session.execute(count_stmt)
            total = count_result.scalar() or 0

            # 分页查询
            offset = (current - 1) * size
            result = await session.execute(
                select(Conversation)
                .where(
                    and_(
                        Conversation.user_id == user_id,
                        Conversation.deleted == 0,
                    )
                )
                .order_by(Conversation.updated_at.desc())
                .offset(offset)
                .limit(size)
            )
            conversations = result.scalars().all()
            logger.info(f"查询到 {len(conversations)} 个对话 (total={total})")

            return (
                [ConversationService._to_conversation_vo(c) for c in conversations],
                total,
            )

    @staticmethod
    async def get_conversation(conv_id: int, include_messages: bool = True) -> dict:
        """获取单个对话详情（可选包含消息列表）。

        Args:
            conv_id: 对话ID。
            include_messages: 是否在响应中包含消息列表，默认True。

        Returns:
            dict: 对话详情 camelCase 字典。

        Raises:
            NotFoundException: 对话不存在或已被删除时。
        """
        logger.info(f"查询对话详情: conv_id={conv_id}, include_messages={include_messages}")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                logger.warning(f"对话不存在: conv_id={conv_id}")
                raise NotFoundException("对话不存在")

            messages = None
            if include_messages:
                logger.debug(f"查询对话消息: conv_id={conv_id}")
                msg_result = await session.execute(
                    select(Message)
                    .where(
                        and_(
                            Message.conversation_id == conv_id,
                            Message.deleted == 0,
                        )
                    )
                    .order_by(Message.created_at.asc())
                )
                msgs = msg_result.scalars().all()
                messages = [ConversationService._to_message_vo(m) for m in msgs]
                logger.debug(f"查询到 {len(messages)} 条消息")

            d = ConversationService._to_conversation_vo(conversation, messages=messages)
            return d

    @staticmethod
    async def get_by_id(conv_id: int) -> Optional[Conversation]:
        """根据ID查询对话实体（不做权限检查）。
        匹配 Java conversationService.getById()。

        Args:
            conv_id: 对话ID。

        Returns:
            Conversation ORM 对象或 None。
        """
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            return result.scalar_one_or_none()

    @staticmethod
    async def create_conversation(
        user_id: int,
        title: str = "新对话",
        model_type: str = "qwen",
    ) -> dict:
        """创建新对话（用户显式新建会话）。

        对应 Java createConversation(String title, Long userId)。

        Args:
            user_id: 用户ID。
            title: 对话标题。
            model_type: 模型类型。

        Returns:
            dict: 新创建的对话信息 camelCase 字典。
        """
        logger.info(f"创建对话(显式): user_id={user_id}, title='{title}', model={model_type}")
        async with db_manager.get_ai_session() as session:
            conversation = Conversation(
                user_id=user_id,
                title=title,
                model_name=model_type,
                system_prompt=None,
                tokens_used=0,
                message_count=0,
                status=0,
                deleted=0,
            )
            session.add(conversation)
            await session.flush()

            logger.info(f"对话创建成功: conv_id={conversation.id}")
            return ConversationService._to_conversation_vo(conversation)

    @staticmethod
    async def create_conversation_from_chat(
        user_id: int,
        content: Optional[str] = None,
        model: str = "qwen",
        system_prompt: Optional[str] = None,
    ) -> int:
        """从聊天请求创建新对话（AI聊天时隐式创建）。

        完全对应 Java AiConversationServiceImpl.createConversation(ChatRequestDTO, userId)。
        使用用户第一条消息内容作为标题。

        Args:
            user_id: 用户ID。
            content: 用户第一条消息内容（用作标题，截断至30字）。
            model: 模型名称。
            system_prompt: 系统提示词。

        Returns:
            int: 新创建的对话ID。
        """
        # 标题：使用消息前30个字符（对应Java title.substring(0,30)）
        title = content[:30] if content else "新对话"

        logger.info(
            f"创建对话(聊天隐式): user_id={user_id}, title='{title}', model={model}"
        )

        async with db_manager.get_ai_session() as session:
            conversation = Conversation(
                user_id=user_id,
                title=title,
                model_name=model or "qwen",
                system_prompt=system_prompt,
                tokens_used=0,
                message_count=0,
                status=0,
                deleted=0,
            )
            session.add(conversation)
            await session.flush()

            conv_id = conversation.id
            logger.info(f"对话创建成功: conv_id={conv_id}")
            return conv_id

    @staticmethod
    async def update_conversation(conv_id: int, title: str) -> dict:
        """更新对话标题。

        Args:
            conv_id: 对话ID。
            title: 新的对话标题。

        Returns:
            dict: 更新后的对话信息。

        Raises:
            NotFoundException: 对话不存在或已被删除时。
        """
        logger.info(f"更新对话标题: conv_id={conv_id}, title='{title}'")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                logger.warning(f"更新对话标题 - 对话不存在: conv_id={conv_id}")
                raise NotFoundException("对话不存在")

            old_title = conversation.title
            conversation.title = title
            conversation.updated_at = datetime.now(timezone.utc)
            await session.flush()

            logger.info(f"对话标题已更新: conv_id={conv_id}, '{old_title}' -> '{title}'")
            return ConversationService._to_conversation_vo(conversation)

    @staticmethod
    async def update_tokens(conv_id: int, tokens: int) -> bool:
        """累加对话的 Token 消耗量。匹配 Java updateTokens()。

        Args:
            conv_id: 对话ID。
            tokens: 本次消耗的Token数（会累加到 tokens_used）。

        Returns:
            bool: 是否更新成功。
        """
        logger.debug(f"更新Token统计: conv_id={conv_id}, tokens={tokens}")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                logger.warning(f"更新Token - 对话不存在: conv_id={conv_id}")
                return False

            conversation.tokens_used = (conversation.tokens_used or 0) + tokens
            conversation.updated_at = datetime.now(timezone.utc)
            await session.flush()
            return True

    @staticmethod
    async def update_title(conv_id: int, title: str) -> bool:
        """更新对话标题（内部调用）。匹配 Java updateTitle()。

        Args:
            conv_id: 对话ID。
            title: 新标题。

        Returns:
            bool: 是否更新成功。
        """
        logger.debug(f"更新对话标题(内部): conv_id={conv_id}, title='{title}'")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                return False

            conversation.title = title
            conversation.updated_at = datetime.now(timezone.utc)
            await session.flush()
            return True

    @staticmethod
    async def increment_message_count(conv_id: int, count: int = 1) -> bool:
        """增加消息计数。匹配 Java incrementMessageCount()。

        Args:
            conv_id: 对话ID。
            count: 增加数量。

        Returns:
            bool: 是否成功。
        """
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                return False

            conversation.message_count = (conversation.message_count or 0) + count
            conversation.updated_at = datetime.now(timezone.utc)
            await session.flush()
            return True

    @staticmethod
    async def delete_conversation(conv_id: int):
        """软删除对话及其所有消息。

        将对话和关联消息的 deleted 字段设为 1，不物理删除数据。

        Args:
            conv_id: 对话ID。

        Raises:
            NotFoundException: 对话不存在或已被删除时。
        """
        logger.info(f"删除对话: conv_id={conv_id}")
        async with db_manager.get_ai_session() as session:
            result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            conversation = result.scalar_one_or_none()
            if not conversation:
                logger.warning(f"删除对话 - 对话不存在: conv_id={conv_id}")
                raise NotFoundException("对话不存在")

            # 软删除对话
            conversation.deleted = 1
            conversation.updated_at = datetime.now(timezone.utc)

            # 级联软删除所有消息
            await session.execute(
                update(Message)
                .where(Message.conversation_id == conv_id)
                .values(deleted=1)
            )

            await session.flush()
            logger.info(f"对话已软删除: conv_id={conv_id}, 关联消息已标记删除")

    # ---- 消息查询 ----

    @staticmethod
    async def get_conversation_messages_paginated(
        conv_id: int,
        current: int = 1,
        size: int = 10,
    ) -> Tuple[List[dict], int]:
        """分页获取对话消息列表。

        Args:
            conv_id: 对话ID。
            current: 当前页码，从1开始。
            size: 每页条数。

        Returns:
            tuple: (消息VO列表, 总消息数)。

        Raises:
            NotFoundException: 对话不存在时。
        """
        logger.info(f"分页查询消息: conv_id={conv_id}, page={current}, size={size}")
        async with db_manager.get_ai_session() as session:
            # 验证对话是否存在
            conv_result = await session.execute(
                select(Conversation).where(
                    and_(Conversation.id == conv_id, Conversation.deleted == 0)
                )
            )
            if not conv_result.scalar_one_or_none():
                logger.warning(f"分页查询消息 - 对话不存在: conv_id={conv_id}")
                raise NotFoundException("对话不存在")

            # 查询消息总数
            count_result = await session.execute(
                select(func.count())
                .select_from(Message)
                .where(
                    and_(
                        Message.conversation_id == conv_id,
                        Message.deleted == 0,
                    )
                )
            )
            total = count_result.scalar() or 0

            # 分页查询消息
            offset = (current - 1) * size
            msg_result = await session.execute(
                select(Message)
                .where(
                    and_(
                        Message.conversation_id == conv_id,
                        Message.deleted == 0,
                    )
                )
                .order_by(Message.created_at.asc())
                .offset(offset)
                .limit(size)
            )
            msgs = msg_result.scalars().all()

            message_vos = [ConversationService._to_message_vo(m) for m in msgs]

            logger.info(f"分页查询消息完成: conv_id={conv_id}, total={total}, returned={len(message_vos)}")
            return message_vos, total
