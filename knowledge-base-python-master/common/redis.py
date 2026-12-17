"""
Redis 异步客户端管理器。

─────────────────────────────────────────────────────────────
模块定位：
  本模块封装了与 Redis 服务器的异步连接管理，提供基于连接池的
  高性能 Redis 客户端，供所有微服务模块使用。

Java 对标关系：
  | Python 组件       | Java 组件                              | 说明                  |
  |-------------------|----------------------------------------|-----------------------|
  | RedisManager      | LettuceConfig (RedisConnectionFactory) | Redis 连接管理器       |
  | get_redis()       | @Autowired RedisTemplate               | FastAPI 依赖注入方式   |
  | redis.asyncio     | Spring Data Redis Reactive             | 异步 Redis 驱动        |

技术选型说明：
  - 使用 redis-py 的 asyncio 模块，提供原生 async/await 支持
  - 使用 Lettuce 风格的连接池配置（而非 Jedis）
    - 连接池大小: 50（与 Java 端 spring.redis.lettuce.pool.max-active 对应）
    - 连接超时: 3秒
    - 保持连接: socket_keepalive=True
    - 健康检查: 30秒间隔
    - 超时重试: retry_on_timeout=True

Redis 用途（在企业知识库中）：
  - Token 缓存：加速 JWT 验证，避免每次请求都查询数据库
  - 分布式锁：使用 SETNX + TTL 实现跨实例的资源锁定
  - 文档缓存：热点文档的分类、标签等元数据
  - 用户会话：存储登录状态、权限信息
  - 限流计数器：API 调用频率限制
  - 统计数据：实时访问计数，定期同步到 MySQL

连接池生命周期：
  ┌────────────────────────────────┐
  │ 应用启动                        │
  │   ↓                            │
  │ 第一次调用 get_client() 或      │
  │ get_redis() 时惰性创建连接池    │
  │   ↓                            │
  │ 正常运行期间连接池复用连接      │
  │   ↓                            │
  │ 应用关闭时调用 close() 释放     │
  └────────────────────────────────┘
─────────────────────────────────────────────────────────────
"""
from typing import Optional

from loguru import logger
from redis.asyncio import Redis as AsyncRedis, ConnectionPool

from config import settings


class RedisManager:
    """
    Redis 异步客户端管理器 - 单例模式，全局共享一个连接池。

    特点：
      - 延迟初始化：首次调用 get_client() 时才建立 Redis 连接
      - 连接池复用：所有请求共享一个 ConnectionPool，避免频繁创建/销毁连接
      - 自动解码：decode_responses=True，返回的字符串自动从 bytes 解码为 str
      - 线程安全：async Redis 客户端本身是协程安全的

    Java 对标：
      - LettuceConfig: 管理 LettuceConnectionFactory 和 ReactiveRedisTemplate
    """

    _instance: Optional["RedisManager"] = None
    _redis: Optional[AsyncRedis] = None
    _pool: Optional[ConnectionPool] = None

    @classmethod
    async def get_client(cls) -> AsyncRedis:
        """
        获取或创建 Redis 异步客户端。

        采用延迟初始化（Lazy Initialization）模式：
        - 首次调用时创建 ConnectionPool 和 AsyncRedis 客户端
        - 后续调用直接返回已创建的客户端

        Args:
            无（通过 cls 访问类级别的单例）

        Returns:
            AsyncRedis: 可用于执行 Redis 操作的异步客户端

        连接池配置说明：
          - max_connections=50: 最大连接数，与 Java 端 pool.max-active 对齐
          - socket_keepalive=True: TCP keepalive，防止长连接被中间网络设备断开
          - socket_connect_timeout=3: 连接超时 3 秒，防止长时间挂起
          - retry_on_timeout=True: 超时后自动重试，提高可用性
          - health_check_interval=30: 每 30 秒检查连接健康状态
          - decode_responses=True: 自动将 Redis 返回的 bytes 解码为 Python str
        """
        if cls._redis is None:
            logger.info(
                f"正在创建 Redis 连接池: {settings.redis_url[:settings.redis_url.index('@')+1]}*** "
                f"(max_connections=50)"
            )
            # 从 URL 创建连接池（URL 格式: redis://[user:pass@]host:port[/db]）
            cls._pool = ConnectionPool.from_url(
                settings.redis_url,
                max_connections=50,
                socket_keepalive=True,
                socket_connect_timeout=3,
                retry_on_timeout=True,
                health_check_interval=30,
            )
            cls._redis = AsyncRedis(connection_pool=cls._pool, decode_responses=True)
            logger.info("Redis 连接池创建成功")
        return cls._redis

    @classmethod
    async def close(cls):
        """
        关闭 Redis 连接池。

        释放所有 Redis 连接资源，通常在应用关闭（shutdown 事件）时调用。

        关闭顺序：
          1. 先关闭 AsyncRedis 客户端（释放所有活跃连接）
          2. 再断开 ConnectionPool（释放连接池资源）
          3. 将引用置为 None（允许后续重新初始化）

        注意：调用此方法后，如果再次调用 get_client()，会重新创建连接池。
        这适用于应用级别的优雅关闭，而非运行时的临时操作。
        """
        logger.info("正在关闭 Redis 连接池...")
        if cls._redis:
            await cls._redis.aclose()
            cls._redis = None
            logger.debug("Redis 客户端已关闭")
        if cls._pool:
            await cls._pool.disconnect()
            cls._pool = None
            logger.debug("Redis 连接池已断开")
        logger.info("Redis 连接池已完全关闭")


async def get_redis() -> AsyncRedis:
    """
    FastAPI 依赖注入函数 - 获取 Redis 异步客户端。

    使用方式：
      ```python
      @router.get("/some-endpoint")
      async def endpoint(redis: AsyncRedis = Depends(get_redis)):
          await redis.set("key", "value")
      ```

    这是一个薄封装层，委托给 RedisManager.get_client()。
    单独封装为函数便于 FastAPI 的 Depends 机制识别和使用。

    Returns:
        AsyncRedis: Redis 异步客户端实例
    """
    return await RedisManager.get_client()
