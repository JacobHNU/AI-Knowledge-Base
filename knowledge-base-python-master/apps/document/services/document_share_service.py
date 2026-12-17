"""文档分享服务 —— 文档分享链接的创建、访问与管理。

匹配 Java DocumentShareService，管理 kb_document_share 表。
提供分享链接创建（UUID + 短码）、密码保护访问、
过期校验、分享列表查询、删除及过期状态更新等功能。
"""
import uuid
import secrets
import string
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select, and_
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from common.security import PasswordHandler
from common.serializer import model_to_dict
from apps.document.models import DocumentShare, Document
from apps.document.schemas.share import ShareCreateDTO, ShareUpdateDTO, ShareVO
from apps.document.services.document_content_service import DocumentContentService


class DocumentShareService:
    """文档分享服务 —— 管理文档分享链接的创建、访问、校验与生命周期。

    管理 kb_document_share 表，提供分享链接创建（自动生成 UUID + 短码）、
    密码保护访问验证、过期时间管理（永久/按天数/指定日期）、
    访问次数限制、分享状态管理（活跃/停用/过期）、
    分享列表查询、软删除等功能。
    """

    DB_NAME = "document"
    SHARE_BASE_URL = "/share/"

    @staticmethod
    def _convert_to_share_vo(share: DocumentShare) -> dict:
        """将 DocumentShare ORM 对象转换为 Java ShareVO 格式字典。

        完全匹配 Java DocumentShareServiceImpl.convertToShareVO() 的逻辑。

        Args:
            share: DocumentShare ORM 对象

        Returns:
            包含 14 个字段的 ShareVO 字典（camelCase keys）
        """
        now = datetime.utcnow()

        # Calculate expired (matching Java logic exactly)
        expired = False
        if (
            share.expire_type is not None
            and share.expire_type == 2
            and share.expire_time is not None
            and share.expire_time < now
        ):
            expired = True

        return {
            "shareId": share.share_id,
            "shareUrl": f"{DocumentShareService.SHARE_BASE_URL}{share.share_id}",
            "documentId": str(share.document_id),
            "title": share.title,
            "shareType": share.share_type,
            "shareTypeDesc": "私信分享" if share.share_type == 2 else "公开链接",
            "expireType": share.expire_type,
            "expireTime": share.expire_time.strftime("%Y-%m-%dT%H:%M:%S") if share.expire_time else None,
            "expired": expired,
            "requirePassword": share.require_password is not None and share.require_password == 1,
            "sharerName": share.sharer_name,
            "shareTime": share.share_time.strftime("%Y-%m-%dT%H:%M:%S") if share.share_time else None,
            "accessCount": share.access_count or 0,
            "description": share.description,
        }

    @staticmethod
    async def create_share(
        doc_id: int, dto: ShareCreateDTO, sharer_id: int, sharer_name: str = None
    ) -> DocumentShare:
        """创建文档分享链接。

        处理流程：
        1. 验证被分享的文档存在
        2. 生成唯一的 UUID 作为 share_id
        3. 生成短字母数字码作为 share_code
        4. 根据过期类型计算过期时间（永久/按天数/指定日期）
        5. 如果设置了密码保护，对密码进行哈希存储
        6. 创建分享记录

        Args:
            doc_id: 要分享的文档ID
            dto: 分享创建请求数据，包含分享类型、过期策略、密码等
            sharer_id: 分享者用户ID
            sharer_name: 分享者用户名（可选）

        Returns:
            创建成功的 DocumentShare ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            # Validate document exists
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Generate share_id (UUID without hyphens, 32 chars for String(32) column)
            share_uuid = uuid.uuid4().hex

            # Generate share_code (short alphanumeric code)
            share_code = DocumentShareService._generate_share_code()

            # Calculate expire_time
            expire_time = None
            if dto.expire_type == 2 and dto.expire_days:  # days
                expire_time = datetime.utcnow() + timedelta(days=dto.expire_days)
            elif dto.expire_type == 3 and dto.expire_time:  # specific date
                expire_time = dto.expire_time

            # Hash password if required
            hashed_password = None
            if dto.require_password == 1 and dto.password:
                hashed_password = PasswordHandler.hash_password(dto.password)

            share = DocumentShare(
                share_id=share_uuid,
                document_id=doc_id,
                title=document.title,
                share_type=dto.share_type,
                share_code=share_code,
                expire_type=dto.expire_type,
                expire_time=expire_time,
                access_limit=dto.access_limit,
                require_password=dto.require_password,
                password=hashed_password,
                sharer_id=sharer_id,
                sharer_name=sharer_name,
                description=dto.description,
                status=1,
                share_time=datetime.utcnow(),
            )
            session.add(share)
            await session.flush()
            await session.refresh(share)

            logger.info(
                f"Created share: share_id={share_uuid}, doc={doc_id}, by user={sharer_id}"
            )
            return share

    @staticmethod
    async def _find_share(session, share_ref: str) -> Optional[DocumentShare]:
        """按分享 UUID 或数字主键查找分享记录。

        Java 侧 ``updateShare`` / ``deleteShare`` 使用分享 UUID 作为路径参数，
        而本项目的删除接口使用数字主键，这里同时兼容两者。

        Args:
            session: 数据库会话。
            share_ref: 分享 UUID（32 位十六进制）或数字主键 ID。

        Returns:
            Optional[DocumentShare]: 分享记录，未找到返回 None。
        """
        conditions = [DocumentShare.deleted == 0]
        if share_ref.isdigit():
            conditions.append(DocumentShare.id == int(share_ref))
        else:
            conditions.append(DocumentShare.share_id == share_ref)

        result = await session.execute(
            select(DocumentShare).where(and_(*conditions))
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_share(
        share_ref: str, dto: ShareUpdateDTO, user_id: int
    ) -> Optional[DocumentShare]:
        """更新分享设置（匹配 Java DocumentShareServiceImpl.updateShare）。

        处理流程：
        1. 按 UUID（或数字主键）查找分享记录
        2. 校验当前用户是否为分享创建者（仅创建者可修改）
        3. 仅更新传入的非空字段
        4. 需要密码时对明文密码哈希后存储

        Args:
            share_ref: 分享 UUID 或数字主键 ID。
            dto: 更新请求数据（所有字段可选）。
            user_id: 当前登录用户 ID。

        Returns:
            Optional[DocumentShare]: 更新后的分享记录。

        Raises:
            NotFoundException: 分享不存在。
            BusinessException: 非分享创建者操作时抛出（403）。
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            share = await DocumentShareService._find_share(session, share_ref)
            if not share:
                raise NotFoundException("分享不存在")
            if share.sharer_id != user_id:
                raise BusinessException(ResultCode.FORBIDDEN, "无权限修改此分享")

            if dto.share_type is not None:
                share.share_type = dto.share_type

            if dto.expire_type is not None:
                share.expire_type = dto.expire_type
                if dto.expire_type == 2 and dto.expire_days:
                    share.expire_time = datetime.utcnow() + timedelta(days=dto.expire_days)
                elif dto.expire_type == 3 and dto.expire_time:
                    share.expire_time = dto.expire_time
                elif dto.expire_type == 1:
                    # 永久有效：清除过期时间，并恢复为活跃状态
                    share.expire_time = None
                    if share.status == 2:
                        share.status = 1

            if dto.access_limit is not None:
                share.access_limit = dto.access_limit

            if dto.require_password is not None:
                share.require_password = dto.require_password
                if dto.require_password == 1 and dto.password:
                    share.password = PasswordHandler.hash_password(dto.password)
                elif dto.require_password == 0:
                    # 关闭密码保护：清除密码哈希
                    share.password = None

            if dto.description is not None:
                share.description = dto.description

            if dto.status is not None:
                share.status = dto.status

            await session.flush()
            await session.refresh(share)

            logger.info(
                f"Updated share: ref={share_ref}, share_id={share.share_id}, "
                f"by user={user_id}"
            )
            return share

    @staticmethod
    async def verify_share_access(
        share_id: str, password: Optional[str] = None
    ) -> bool:
        """验证分享访问是否有效（不增加访问计数）。

        对应 Java ``DocumentShareServiceImpl.verifyShareAccess``：
        校验分享存在、未停用/过期、未超访问上限，密码正确则返回 True。
        与 ``access_share`` 的区别是**不会**递增 access_count，也不会抛异常。

        Args:
            share_id: 分享 UUID。
            password: 访问密码（分享设置了密码保护时必填）。

        Returns:
            bool: True 表示校验通过。
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            share = await DocumentShareService._find_share(session, share_id)
            if share is None:
                return False

            # 状态：0=停用，2=已过期
            if share.status in (0, 2):
                return False
            # 过期时间
            if share.expire_time and share.expire_time < datetime.utcnow():
                return False
            # 访问次数上限
            if share.access_limit > 0 and (share.access_count or 0) >= share.access_limit:
                return False
            # 密码校验
            if share.require_password == 1:
                if not password:
                    return False
                if not share.password:
                    return False
                return PasswordHandler.verify_password(password, share.password)
            return True

    @staticmethod
    async def access_share(
        share_id: str, password: Optional[str] = None
    ) -> Optional[dict]:
        """通过分享链接访问文档。

        处理流程：
        1. 查找分享记录（通过 share_id UUID）
        2. 验证分享状态（停用/过期/达到访问上限则拒绝）
        3. 检查过期时间（如已过期，自动将状态置为"已过期"）
        4. 检查访问次数上限
        5. 如果设置了密码保护，验证密码
        6. 查询关联的文档记录
        7. 递增访问计数
        8. 从 MongoDB 加载文档正文内容

        Args:
            share_id: 分享 UUID 标识
            password: 访问密码（如分享设置了密码保护，则为必填）

        Returns:
            包含文档完整信息（含 content 字段）的字典，若文档不存在则返回 None

        Raises:
            NotFoundException: 分享链接不存在或文档已删除
            BusinessException: 分享链接已停用/过期/访问达到上限/密码错误
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            # Find the share record
            share_result = await session.execute(
                select(DocumentShare).where(
                    and_(
                        DocumentShare.share_id == share_id,
                        DocumentShare.deleted == 0,
                    )
                )
            )
            share = share_result.scalar_one_or_none()
            if not share:
                raise NotFoundException("分享链接不存在")

            # Check share status
            if share.status == 0:
                raise BusinessException(ResultCode.FORBIDDEN, "分享链接已停用")
            if share.status == 2:
                raise BusinessException(ResultCode.FORBIDDEN, "分享链接已过期")

            # Check expire_time
            if share.expire_time and share.expire_time < datetime.utcnow():
                share.status = 2
                await session.flush()
                raise BusinessException(ResultCode.FORBIDDEN, "分享链接已过期")

            # Check access_limit
            if share.access_limit > 0 and share.access_count >= share.access_limit:
                raise BusinessException(ResultCode.FORBIDDEN, "分享链接访问次数已达上限")

            # Verify password if required
            if share.require_password == 1 and share.password:
                if not password:
                    raise BusinessException(
                        ResultCode.PARAM_MISSING, "该分享需要输入密码"
                    )
                if not PasswordHandler.verify_password(password, share.password):
                    raise BusinessException(
                        ResultCode.PARAM_ERROR, "分享密码错误"
                    )

            # Get the document
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == share.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在或已删除")

            # Increment access_count
            share.access_count = share.access_count + 1
            await session.flush()

            # Convert ORM to dict and load MongoDB content
            result_dict = model_to_dict(document)
            if document.content_id:
                try:
                    result_dict["content"] = await DocumentContentService.get_content(
                        document.content_id
                    )
                except Exception as e:
                    logger.warning(
                        f"获取文档 MongoDB 内容失败: doc_id={document.id}, "
                        f"content_id={document.content_id}, error={e}"
                    )
                    result_dict["content"] = None

            logger.info(f"Accessed share: share_id={share_id}, doc={share.document_id}")
            return result_dict

    @staticmethod
    async def list_user_shares(user_id: int) -> list[ShareVO]:
        """列出用户创建的所有分享记录。

        处理流程：
        1. 按分享者ID查询所有未被软删除的分享记录
        2. 按创建时间降序排列

        Args:
            user_id: 用户ID

        Returns:
            该用户创建的 ShareVO 列表
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare)
                .where(
                    and_(
                        DocumentShare.sharer_id == user_id,
                        DocumentShare.deleted == 0,
                    )
                )
                .order_by(DocumentShare.created_at.desc())
            )
            shares = result.scalars().all()

            return [model_to_dict(s) for s in shares]

    @staticmethod
    async def delete_share(share_id: int) -> None:
        """软删除一条分享记录。

        处理流程：
        1. 按主键 ID 查找分享记录
        2. 设置 deleted=1 和 status=0（停用）

        Args:
            share_id: 分享记录的主键 ID

        Raises:
            NotFoundException: 分享记录不存在
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare).where(
                    and_(DocumentShare.id == share_id, DocumentShare.deleted == 0)
                )
            )
            share = result.scalar_one_or_none()
            if not share:
                raise NotFoundException("分享记录不存在")

            share.deleted = 1
            share.status = 0
            await session.flush()
            logger.info(f"Deleted share: id={share_id}")

    @staticmethod
    async def get_share_by_id(share_id: int) -> Optional[ShareVO]:
        """根据主键 ID 获取分享记录详情。

        Args:
            share_id: 分享记录的主键 ID

        Returns:
            ShareVO 对象，若记录不存在则返回 None
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare).where(
                    and_(DocumentShare.id == share_id, DocumentShare.deleted == 0)
                )
            )
            share = result.scalar_one_or_none()
            if share is None:
                return None
            return DocumentShareService._convert_to_share_vo(share)

    @staticmethod
    async def get_share_by_uuid(share_uuid: str) -> Optional[ShareVO]:
        """根据 UUID 字符串获取分享记录详情。

        Args:
            share_uuid: 分享的 UUID 标识

        Returns:
            ShareVO 对象，若记录不存在则返回 None
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare).where(
                    and_(
                        DocumentShare.share_id == share_uuid,
                        DocumentShare.deleted == 0,
                    )
                )
            )
            share = result.scalar_one_or_none()
            if share is None:
                return None
            return DocumentShareService._convert_to_share_vo(share)

    @staticmethod
    async def list_document_shares(doc_id: int) -> list[ShareVO]:
        """列出指定文档的所有活跃分享记录。

        处理流程：
        1. 按文档ID查询所有未被软删除的分享记录
        2. 按创建时间降序排列

        Args:
            doc_id: 文档ID

        Returns:
            该文档的 ShareVO 列表
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare)
                .where(
                    and_(
                        DocumentShare.document_id == doc_id,
                        DocumentShare.deleted == 0,
                    )
                )
                .order_by(DocumentShare.created_at.desc())
            )
            shares = result.scalars().all()
            return [DocumentShareService._convert_to_share_vo(s) for s in shares]

    @staticmethod
    async def check_share_expired(share_id: str) -> bool:
        """检查分享链接是否已过期并自动更新状态。

        处理流程：
        1. 查找分享记录
        2. 检查过期时间是否已过（如过期则自动将状态更新为"已过期"）
        3. 检查访问次数是否已达上限

        Args:
            share_id: 分享 UUID 标识

        Returns:
            True 表示已过期（或记录不存在），False 表示仍然有效
        """
        async with db_manager.get_session(DocumentShareService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentShare).where(
                    and_(
                        DocumentShare.share_id == share_id,
                        DocumentShare.deleted == 0,
                    )
                )
            )
            share = result.scalar_one_or_none()
            if not share:
                return True  # Non-existent should be treated as expired

            if share.expire_time and share.expire_time < datetime.utcnow():
                share.status = 2
                await session.flush()
                return True

            if share.access_limit > 0 and share.access_count >= share.access_limit:
                return True

            return False

    @staticmethod
    def _generate_share_code(length: int = 8) -> str:
        """生成随机的短字母数字分享码。

        使用 secrets 模块生成加密安全的随机字符串，
        字符集包含大小写英文字母和数字。

        Args:
            length: 分享码长度，默认为 8

        Returns:
            随机生成的短码字符串
        """
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(length))
