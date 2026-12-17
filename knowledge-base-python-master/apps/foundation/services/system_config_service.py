"""系统配置服务层 - 与 Java SystemConfigService 完全对应。

提供系统配置键值对的 CRUD 操作，并通过 Redis 哈希缓存加速读取。
写入操作会自动同步缓存，删除操作会自动清除缓存。
"""
from typing import Optional, List

from sqlalchemy import select, and_
from redis.asyncio import Redis
from loguru import logger

from common.database import db_manager
from common.redis import RedisManager
from common.result import ResultCode
from common.exceptions import BusinessException
from common.serializer import model_to_dict
from apps.foundation.models import SystemConfig

# Redis 缓存键名：系统配置使用 Hash 结构存储，key 为 config_key，value 为 config_value
REDIS_HASH_KEY = "kb:system:config"


class SystemConfigService:
    """系统配置管理服务。

    采用"数据库为主，Redis 缓存为辅"的架构：
      - 写入: 先写 DB，再更新 Redis 缓存
      - 读取: 优先从 Redis 读取（仅 config_value），完整对象仍从 DB 获取
      - 删除: 先清除 Redis 缓存，再软删除 DB 记录

    支持批量缓存重载（_reload_cache），用于缓存数据丢失时的全量恢复。
    """

    DB_NAME = "foundation"

    @staticmethod
    async def _get_redis() -> Redis:
        """获取 Redis 客户端连接的便捷方法。

        Returns:
            Redis 异步客户端实例
        """
        return await RedisManager.get_client()

    @staticmethod
    async def _cache_config(redis_client: Redis, config: SystemConfig) -> None:
        """将单个配置项缓存到 Redis Hash 中。

        使用 HSET 命令，key 为 config_key，value 为 config_value。

        Args:
            redis_client: Redis 客户端
            config: 要缓存的配置 ORM 对象
        """
        await redis_client.hset(REDIS_HASH_KEY, config.config_key, config.config_value)
        logger.debug(f"[系统配置服务] Redis缓存写入: key={config.config_key}")

    @staticmethod
    async def _evict_cache(redis_client: Redis, config_key: str) -> None:
        """从 Redis Hash 中移除指定配置项。

        使用 HDEL 命令删除指定的 config_key。

        Args:
            redis_client: Redis 客户端
            config_key: 要移除的配置键名
        """
        await redis_client.hdel(REDIS_HASH_KEY, config_key)
        logger.debug(f"[系统配置服务] Redis缓存移除: key={config_key}")

    @staticmethod
    async def _reload_cache() -> None:
        """从数据库全量重载所有配置到 Redis Hash 缓存。

        适用于以下场景：
          - 缓存数据因 Redis 重启丢失
          - 缓存与数据库数据不一致

        使用 HMSET 一次性写入所有配置，比逐条 HSET 更高效。
        """
        logger.info("[系统配置服务] 开始全量重载缓存...")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig).where(SystemConfig.deleted == 0)
            )
            configs = result.scalars().all()

            redis_client = await SystemConfigService._get_redis()
            # 构建 mapping 并一次性写入
            mapping = {c.config_key: c.config_value for c in configs}
            if mapping:
                await redis_client.hset(REDIS_HASH_KEY, mapping=mapping)
            logger.info(f"[系统配置服务] 缓存重载完成: {len(mapping)} 条配置已缓存")

    @staticmethod
    async def create(dto) -> dict:
        """创建新的系统配置项。

        创建前检查 config_key 唯一性，创建后自动同步到 Redis 缓存。

        Args:
            dto: 配置创建请求对象

        Returns:
            创建成功的配置字典

        Raises:
            BusinessException: 当 config_key 已存在时抛出
        """
        logger.info(f"[系统配置服务] 创建配置: key={dto.config_key}, type={dto.config_type}")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            # 检查 config_key 唯一性
            existing = await session.execute(
                select(SystemConfig).where(
                    and_(SystemConfig.config_key == dto.config_key, SystemConfig.deleted == 0)
                )
            )
            if existing.scalar_one_or_none():
                logger.warning(f"[系统配置服务] 配置键已存在: key={dto.config_key}")
                raise BusinessException(ResultCode.PARAM_ERROR, f"配置键 '{dto.config_key}' 已存在")

            config = SystemConfig(
                config_key=dto.config_key,
                config_value=dto.config_value,
                config_type=dto.config_type,
                category=dto.category,
                description=dto.description,
                is_public=dto.is_public,
            )
            session.add(config)
            await session.flush()

            # 同步到 Redis 缓存
            redis_client = await SystemConfigService._get_redis()
            await SystemConfigService._cache_config(redis_client, config)

            logger.info(f"[系统配置服务] 配置创建成功: id={config.id}, key={config.config_key}")
            return SystemConfigService._to_dict(config)

    @staticmethod
    async def update(config_id: int, dto) -> dict:
        """更新已有系统配置项。

        仅更新传入的非空字段，更新后自动同步 Redis 缓存。
        如果 config_key 被修改，会自动清理旧的缓存键。

        Args:
            config_id: 配置记录 ID
            dto: 更新数据对象

        Returns:
            更新后的配置字典

        Raises:
            BusinessException: 当配置不存在时抛出
        """
        logger.info(f"[系统配置服务] 更新配置: id={config_id}")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig).where(
                    and_(SystemConfig.id == config_id, SystemConfig.deleted == 0)
                )
            )
            config = result.scalar_one_or_none()
            if not config:
                logger.warning(f"[系统配置服务] 配置不存在: id={config_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "系统配置不存在")

            old_key = config.config_key  # 记录原始键名，用于检测键名变更

            # 部分更新
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(config, key, value)

            await session.flush()

            # 更新 Redis 缓存
            redis_client = await SystemConfigService._get_redis()
            if old_key != config.config_key:
                # 键名被修改，需要先移除旧键
                await SystemConfigService._evict_cache(redis_client, old_key)
                logger.debug(f"[系统配置服务] 配置键名变更: {old_key} -> {config.config_key}")
            await SystemConfigService._cache_config(redis_client, config)

            logger.info(f"[系统配置服务] 配置更新成功: id={config_id}")
            return SystemConfigService._to_dict(config)

    @staticmethod
    async def list_all() -> List[dict]:
        """获取所有未删除的系统配置列表。

        结果按分类（category）和键名（config_key）排序。

        Returns:
            配置字典列表
        """
        logger.debug("[系统配置服务] 查询所有配置")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig)
                .where(SystemConfig.deleted == 0)
                .order_by(SystemConfig.category, SystemConfig.config_key)
            )
            configs = result.scalars().all()
            logger.info(f"[系统配置服务] 查询所有配置完成: 数量={len(configs)}")
            return [SystemConfigService._to_dict(c) for c in configs]

    @staticmethod
    async def get_by_key(key: str) -> Optional[dict]:
        """根据配置键名获取系统配置。

        优先尝试 Redis 缓存（仅用于快速检测键是否存在），
        完整的对象信息始终从数据库获取。

        Args:
            key: 配置键名，如 'system.name'

        Returns:
            配置字典，不存在时返回 None
        """
        logger.debug(f"[系统配置服务] 根据键名查询配置: key={key}")
        # 先尝试 Redis 缓存确认键存在（非必需，仅用于快速失败）
        try:
            redis_client = await SystemConfigService._get_redis()
            cached = await redis_client.hget(REDIS_HASH_KEY, key)
            if cached is not None:
                logger.debug(f"[系统配置服务] Redis缓存命中: key={key}")
        except Exception as e:
            logger.warning(f"[系统配置服务] Redis缓存查询失败: key={key}, error={e}")

        # 从数据库获取完整对象
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig).where(
                    and_(SystemConfig.config_key == key, SystemConfig.deleted == 0)
                )
            )
            config = result.scalar_one_or_none()
            if not config:
                logger.debug(f"[系统配置服务] 配置不存在: key={key}")
                return None
            return SystemConfigService._to_dict(config)

    @staticmethod
    async def get_config_value(key: str, default: Optional[str] = None) -> Optional[str]:
        """获取配置的原始值（仅返回 config_value）。

        优先从 Redis 缓存读取纯值，缓存未命中时回源数据库。

        Args:
            key: 配置键名
            default: 默认值，配置不存在时返回

        Returns:
            配置值字符串，不存在时返回 default
        """
        logger.debug(f"[系统配置服务] 获取配置值: key={key}")
        # 优先 Redis 缓存
        try:
            redis_client = await SystemConfigService._get_redis()
            cached = await redis_client.hget(REDIS_HASH_KEY, key)
            if cached is not None:
                return cached
        except Exception:
            pass  # Redis 不可用时回源数据库

        # 回源数据库
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig.config_value).where(
                    and_(SystemConfig.config_key == key, SystemConfig.deleted == 0)
                )
            )
            row = result.scalar_one_or_none()
            return row if row is not None else default

    @staticmethod
    async def list_public() -> List[dict]:
        """获取所有公开的系统配置列表。

        仅返回 is_public=1 的配置项，按分类和键名排序。
        适用于前端无需认证即可获取的公共配置场景。

        Returns:
            公开配置字典列表
        """
        logger.debug("[系统配置服务] 查询公开配置")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig)
                .where(and_(SystemConfig.deleted == 0, SystemConfig.is_public == 1))
                .order_by(SystemConfig.category, SystemConfig.config_key)
            )
            configs = result.scalars().all()
            logger.info(f"[系统配置服务] 查询公开配置完成: 数量={len(configs)}")
            return [SystemConfigService._to_dict(c) for c in configs]

    @staticmethod
    async def delete(config_id: int) -> None:
        """软删除系统配置项。

        先清除 Redis 缓存，再将数据库记录标记为 deleted=1。

        Args:
            config_id: 配置记录 ID

        Raises:
            BusinessException: 当配置不存在时抛出
        """
        logger.info(f"[系统配置服务] 删除配置: id={config_id}")
        async with db_manager.get_session(SystemConfigService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig).where(
                    and_(SystemConfig.id == config_id, SystemConfig.deleted == 0)
                )
            )
            config = result.scalar_one_or_none()
            if not config:
                logger.warning(f"[系统配置服务] 配置不存在: id={config_id}")
                raise BusinessException(ResultCode.NOT_FOUND, "系统配置不存在")

            # 先清除 Redis 缓存
            redis_client = await SystemConfigService._get_redis()
            await SystemConfigService._evict_cache(redis_client, config.config_key)

            # 软删除数据库记录
            config.deleted = 1
            await session.flush()

            logger.info(f"[系统配置服务] 配置删除成功: id={config_id}, key={config.config_key}")

    @staticmethod
    def _to_dict(config: SystemConfig) -> dict:
        """将 SystemConfig ORM 对象转换为与 Java 完全一致的 camelCase 字典。

        委托给通用序列化器 model_to_dict()，自动处理:
        - snake_case → camelCase 列名转换
        - DateTime → ISO 格式 (带 T 分隔符)
        - BigInteger → 字符串 (避免 JS 精度丢失)

        Args:
            config: 系统配置 ORM 对象

        Returns:
            与 Java 格式完全一致的配置字典
        """
        return model_to_dict(config)
