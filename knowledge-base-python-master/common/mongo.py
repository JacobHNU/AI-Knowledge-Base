"""
MongoDB 异步客户端管理器 (Motor)。

─────────────────────────────────────────────────────────────
模块定位：
  本模块封装了与 MongoDB 服务器的异步连接管理，基于 Motor 驱动
  提供协程友好的 MongoDB 操作接口，供所有微服务模块使用。

Java 对标关系：
  | Python 组件       | Java 组件                              | 说明                  |
  |-------------------|----------------------------------------|-----------------------|
  | MongoManager      | MongoConfig / AbstractMongoClientConfiguration | MongoDB 配置管理      |
  | AsyncIOMotorClient| com.mongodb.reactivestreams.client.MongoClient | 异步 MongoDB 客户端   |
  | AsyncIOMotorDatabase | MongoDatabase / ReactiveMongoDatabase  | 数据库操作            |
  | AsyncIOMotorCollection | MongoCollection / ReactiveMongoCollection | 集合操作           |

技术选型说明：
  - 使用 Motor (motor_asyncio) 作为 MongoDB 异步驱动
  - Motor 是 pymongo 的异步封装，使用 asyncio 事件循环
  - 与 Java 端的 Spring Data MongoDB Reactive (ReactiveMongoTemplate) 对应

MongoDB 在企业知识库中的用途：
  - 文档内容存储：Markdown/HTML 格式的长文本内容
  - 自动保存历史：编辑器自动保存的草稿版本
  - 版本快照：文档的历史版本（MongoDB 的文档模型更适合存放大文本内容）
  - 相比 MySQL 的优势：
    - 无 Schema 约束，适合内容长度变化大的场景
    - 文档模型自然映射文档内容结构
    - 写入性能高，适合频繁自动保存

管理的数据库和集合：
  | 数据库           | 集合                    | 用途                       |
  |------------------|-------------------------|----------------------------|
  | settings.mongo_db| document_content        | 文档完整内容（Markdown/HTML）|
  | settings.mongo_db| auto_save_history       | 编辑器自动保存历史记录      |

连接生命周期：
  ┌────────────────────────────────┐
  │ 应用启动                        │
  │   ↓                            │
  │ 第一次调用 get_client() 时      │
  │ 创建 AsyncIOMotorClient 实例    │
  │   ↓                            │
  │ 正常运行期间复用客户端实例      │
  │   ↓                            │
  │ 应用关闭时调用 close() 释放     │
  └────────────────────────────────┘
─────────────────────────────────────────────────────────────
"""
from typing import Optional, Dict

from loguru import logger
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase, AsyncIOMotorCollection

from config import settings


class MongoManager:
    """
    MongoDB 异步客户端管理器 - 单例模式，全局共享一个 Client 实例。

    特点：
      - 延迟初始化：首次调用 get_client() 时才建立 MongoDB 连接
      - 集合缓存：get_collection() 会缓存已获取的集合对象，避免重复创建
      - 类型安全：使用 static typing 明确返回类型

    Java 对标：
      - MongoConfig: 管理 com.mongodb.MongoClient 或 ReactiveMongoClient
      - Spring Data MongoDB: MongoTemplate / ReactiveMongoTemplate

    注意事项：
      - Motor 的 AsyncIOMotorClient 实例内部维护连接池，无需额外配置
      - 客户端的连接池由 pymongo 底层自动管理
      - 一个应用通常只需要一个 Client 实例
    """

    _client: Optional[AsyncIOMotorClient] = None
    _db: Optional[AsyncIOMotorDatabase] = None
    _collections: Dict[str, AsyncIOMotorCollection] = {}

    @classmethod
    def get_client(cls) -> AsyncIOMotorClient:
        """
        获取或创建 MongoDB 异步客户端。

        采用延迟初始化模式：
        - 首次调用时根据 settings.mongo_url 创建客户端
        - 后续调用直接返回缓存的客户端实例

        Motor AsyncIOMotorClient 底层使用 pymongo 的连接池，
        默认连接池大小为 100，通常无需调整。

        Args:
            无

        Returns:
            AsyncIOMotorClient: MongoDB 异步客户端实例
        """
        if cls._client is None:
            logger.info(f"正在创建 MongoDB 客户端: {settings.mongo_url}")
            # 创建 Motor 异步客户端
            # 注意：这里使用同步方式创建客户端，因为 Motor 的构造函数本身不涉及 I/O
            # 实际的连接建立发生在第一次数据库操作时
            cls._client = AsyncIOMotorClient(settings.mongo_url)
            logger.info("MongoDB 客户端创建成功")
        return cls._client

    @classmethod
    def get_db(cls) -> AsyncIOMotorDatabase:
        """
        获取知识库 MongoDB 数据库实例。

        数据库名从 settings.mongo_db 读取。

        MongoDB 的数据库和集合采用延迟创建策略：
        - 获取 Database 对象不会立即创建数据库
        - 第一次写入数据时 MongoDB 才会自动创建数据库和集合

        Args:
            无

        Returns:
            AsyncIOMotorDatabase: 知识库数据库实例
        """
        client = cls.get_client()
        return client[settings.mongo_db]

    @classmethod
    def get_collection(cls, name: str) -> AsyncIOMotorCollection:
        """
        获取指定的 MongoDB 集合（Collection）。

        集合对象会被缓存，后续通过同一名称获取时直接返回缓存值，
        避免重复创建 Collection 包装对象。

        Args:
            name: 集合名称，如 "document_content", "auto_save_history"

        Returns:
            AsyncIOMotorCollection: MongoDB 集合实例，可直接执行 CRUD 操作

        MongoDB 集合使用示例：
          ```python
          collection = MongoManager.get_collection("document_content")
          doc = await collection.find_one({"_id": "xxx"})
          await collection.insert_one({"title": "Hello", "content": "..."})
          ```
        """
        if name not in cls._collections:
            db = cls.get_db()
            cls._collections[name] = db[name]
            logger.debug(f"MongoDB 集合 [{name}] 已获取")
        return cls._collections[name]

    @classmethod
    def get_document_content(cls) -> AsyncIOMotorCollection:
        """
        获取 document_content 集合。

        用途：存储文档的完整正文内容（Markdown/HTML 格式）。
        与 MySQL 的 document 表分离，将大文本内容存储在 MongoDB 中，
        利用 MongoDB 的文档模型更好地处理长文本。

        Returns:
            AsyncIOMotorCollection: document_content 集合
        """
        return cls.get_collection("document_content")

    @classmethod
    def get_auto_save_history(cls) -> AsyncIOMotorCollection:
        """
        获取 auto_save_history 集合。

        用途：存储编辑器自动保存的草稿版本历史。
        支持文档编辑过程中的频繁自动保存，不丢失用户的编辑内容。

        Returns:
            AsyncIOMotorCollection: auto_save_history 集合
        """
        return cls.get_collection("auto_save_history")

    @classmethod
    async def close(cls):
        """
        关闭 MongoDB 客户端连接。

        释放所有连接资源，清空集合缓存。
        通常在应用关闭（shutdown 事件）时调用。

        注意：
          - Motor 客户端的 close() 是同步方法（不需要 await）
          - 关闭后再次调用 get_client() 会重新创建客户端
          - 清空 _collections 缓存，防止持有已关闭连接的过期引用
        """
        if cls._client:
            logger.info("正在关闭 MongoDB 客户端...")
            cls._client.close()
            cls._client = None
            cls._collections.clear()
            logger.info("MongoDB 客户端已关闭")
