"""
数据库管理器 - 管理9个MySQL数据库的异步连接与会话。

─────────────────────────────────────────────────────────────
模块定位：
  本模块是企业知识库后端的数据访问基础设施层，负责为每个微服务模块
  创建并管理独立的 SQLAlchemy AsyncEngine 和 AsyncSession。

Java 对标关系：
  - 对应 Java 项目中的多个 `DataSourceConfig` 配置类
    （如 UserDataSourceConfig、DocumentDataSourceConfig 等）
  - 对应 Spring Boot 的 `@ConfigurationProperties` + HikariCP 连接池
  - 本模块在一个 Python 类中统一管理9个库，而非 Java 中分散的配置类

架构说明：
  - 每个数据库由独立的 Engine + sessionmaker 组成
  - 采用 Lazy Initialization 策略：首次访问时才创建连接池，避免启动时全部初始化
  - 通过 asynccontextmanager 提供安全的异步会话上下文，自动提交/回滚/关闭

管理的9个数据库：
  1. user       ── 用户认证与权限
  2. document   ── 文档内容与管理
  3. search     ── 全文搜索索引
  4. file       ── 文件存储元数据
  5. ai         ── AI/LLM 相关数据
  6. statistics ── 统计数据
  7. graph      ── 知识图谱
  8. foundation ── 组织架构等基础数据
  9. common     ── 公共/共享数据

数据库连接参数（来自 config.settings）：
  - mysql_url_template: 连接 URL 模板，形如 mysql+aiomysql://user:pass@host:port/{db}
  - pool_size=10: 常驻连接数
  - max_overflow=20: 额外可创建的最大连接数（峰值可达30）
  - pool_recycle=3600: 连接回收时间（秒），防止 MySQL wait_timeout 断连
  - pool_pre_ping=True: 每次从池中取出连接前先 ping，确保连接有效
─────────────────────────────────────────────────────────────
"""
from typing import Dict, Optional
from contextlib import asynccontextmanager

from loguru import logger
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config import settings


class DatabaseManager:
    """
    数据库管理器 - 为所有微服务数据库提供异步连接与会话管理。

    设计原则：
      - Lazy Initialization：只有被访问过的数据库才会创建 Engine 和连接池，
        避免为未使用的服务创建不必要的连接。
      - 线程安全：通过字典存储，在单线程的 asyncio 事件循环中安全使用。
      - 连接池隔离：各数据库的连接池完全独立，一个库的故障不影响其他库。

    Java 对标：
      - 对应 Spring Boot 中通过 @Configuration + @Bean 为每个库创建的
        DataSource + TransactionManager + SqlSessionFactory
    """

    def __init__(self):
        """初始化数据库管理器。

        创建三个核心字典用于存储各数据库资源：
          - _engines: AsyncEngine 实例（底层连接池）
          - _session_makers: async_sessionmaker 工厂函数
          - _db_names: 逻辑库名到物理库名的映射表

        所有资源采用 Lazy Initialization，在 __init__ 中仅建立映射关系，
        真正的连接池在首次调用 _get_engine() 时创建。
        """
        self._engines: Dict[str, AsyncEngine] = {}
        self._session_makers: Dict[str, async_sessionmaker[AsyncSession]] = {}
        # 逻辑库名 -> 物理库名映射，支持逻辑名与物理名不同的场景
        # 实际库名从 settings 中读取，可灵活配置
        self._db_names = {
            "user": settings.mysql_db_user,
            "document": settings.mysql_db_document,
            "search": settings.mysql_db_search,
            "file": settings.mysql_db_file,
            "ai": settings.mysql_db_ai,
            "statistics": settings.mysql_db_statistics,
            "graph": settings.mysql_db_graph,
            "foundation": settings.mysql_db_foundation,
            "common": settings.mysql_db_common,
        }
        logger.info(f"数据库管理器已初始化，管理 {len(self._db_names)} 个数据库")

    def _get_engine(self, db_name: str) -> AsyncEngine:
        """
        获取或创建指定数据库的 AsyncEngine。

        采用 Lazy Initialization 策略：首次调用时创建连接池，
        后续调用直接返回已缓存的 Engine 实例。

        Args:
            db_name: 逻辑数据库名称（如 "user", "document"）

        Returns:
            AsyncEngine: SQLAlchemy 异步引擎实例

        连接池配置说明：
          - pool_size=10:   常驻连接，保证常规并发下的响应速度
          - max_overflow=20: 峰值时可额外创建20个连接，总共30个
          - pool_pre_ping=True: 每次检出连接前发送 SELECT 1，避免使用已断开的连接
          - pool_recycle=3600: 每小时回收连接，防止 MySQL 8小时 wait_timeout
          - echo: 跟随 app_debug 设置，调试时打印 SQL
        """
        if db_name not in self._engines:
            # 获取物理库名：优先使用映射表，若未配置则直接使用逻辑名
            actual_db = self._db_names.get(db_name, db_name)
            url = settings.mysql_url_template.format(db=actual_db)
            logger.info(f"正在为数据库 [{db_name}] 创建连接池，物理库: {actual_db}")
            logger.debug(f"数据库 [{db_name}] 连接 URL: {url}")
            self._engines[db_name] = create_async_engine(
                url,
                echo=settings.app_debug,
                pool_size=10,
                max_overflow=20,
                pool_pre_ping=True,
                pool_recycle=3600,
            )
            logger.debug(f"数据库 [{db_name}] 连接池创建完成")
        return self._engines[db_name]

    def _get_session_maker(self, db_name: str) -> async_sessionmaker[AsyncSession]:
        """
        获取或创建指定数据库的会话工厂。

        会话工厂是基于 Engine 创建 Session 的工厂对象，
        配置了 expire_on_commit=False 以避免异步环境下
        提交后属性过期的问题。

        Args:
            db_name: 逻辑数据库名称

        Returns:
            async_sessionmaker: 异步会话工厂
        """
        if db_name not in self._session_makers:
            engine = self._get_engine(db_name)
            # expire_on_commit=False: 提交后不使属性过期，适合 FastAPI 异步模式
            # 避免在返回响应体时触发隐式 I/O 导致异常
            self._session_makers[db_name] = async_sessionmaker(
                engine, class_=AsyncSession, expire_on_commit=False
            )
            logger.debug(f"数据库 [{db_name}] 会话工厂已创建")
        return self._session_makers[db_name]

    @asynccontextmanager
    async def get_session(self, db_name: str):
        """
        获取指定数据库的异步会话上下文管理器。

        提供自动提交/回滚/关闭的会话管理，确保：
          - 成功执行后自动提交
          - 发生异常时自动回滚
          - 无论成功与否，最终都会关闭会话归还连接

        Args:
            db_name: 逻辑数据库名称（如 "user", "document", "search" 等）

        Yields:
            AsyncSession: 可用于执行数据库操作的异步会话

        Raises:
            Exception: 数据库操作异常会触发回滚并向上传播

        Example:
            >>> async with db_manager.get_session("user") as session:
            >>>     result = await session.execute(select(User))
            >>>     users = result.scalars().all()
        """
        session_maker = self._get_session_maker(db_name)
        async with session_maker() as session:
            try:
                yield session
                # 正常流程：提交事务
                await session.commit()
            except Exception:
                # 异常流程：回滚事务，保证数据一致性
                logger.warning(f"数据库 [{db_name}] 会话发生异常，正在回滚事务")
                await session.rollback()
                raise
            finally:
                # 先 expunge 所有对象，防止 close() 时属性过期
                # 这样返回给调用方的 ORM 对象可以安全地访问已加载的属性
                session.expunge_all()
                # 最终流程：关闭会话，归还连接到池中
                await session.close()

    # ─────────────────────────────────────────────
    # 以下为各数据库的便捷访问方法
    # 每个方法返回对应数据库的异步会话上下文管理器
    # 注意: 这些方法不能是 async，因为 get_session 使用 yield，
    # 返回的是 async generator，需要直接传给 async with
    # ─────────────────────────────────────────────

    def get_user_session(self):
        """获取 user 数据库的异步会话。用户、角色、权限相关数据。"""
        return self.get_session("user")

    def get_document_session(self):
        """获取 document 数据库的异步会话。文档、文章、版本相关数据。"""
        return self.get_session("document")

    def get_search_session(self):
        """获取 search 数据库的异步会话。全文搜索索引数据。"""
        return self.get_session("search")

    def get_file_session(self):
        """获取 file 数据库的异步会话。文件上传、存储元数据。"""
        return self.get_session("file")

    def get_ai_session(self):
        """获取 ai 数据库的异步会话。AI/LLM 调用记录与配置。"""
        return self.get_session("ai")

    def get_statistics_session(self):
        """获取 statistics 数据库的异步会话。访问统计、用户行为分析。"""
        return self.get_session("statistics")

    def get_graph_session(self):
        """获取 graph 数据库的异步会话。知识图谱节点与关系数据。"""
        return self.get_session("graph")

    def get_foundation_session(self):
        """获取 foundation 数据库的异步会话。组织架构、部门、基础设置。"""
        return self.get_session("foundation")

    def get_common_session(self):
        """获取 common 数据库的异步会话。公共配置、共享数据。"""
        return self.get_session("common")

    async def close_all(self):
        """
        关闭所有数据库连接池。

        释放所有 Engine 管理的连接资源，清空内部缓存字典。
        通常在应用关闭（shutdown 事件）时调用。

        注意：该方法会 dispose 所有 Engine，之后无法再创建会话，
        仅应在应用生命周期结束时调用。
        """
        logger.info(f"正在关闭所有数据库连接池，共 {len(self._engines)} 个")
        for name, engine in self._engines.items():
            logger.debug(f"正在释放数据库 [{name}] 的连接池")
            await engine.dispose()
        self._engines.clear()
        self._session_makers.clear()
        logger.info("所有数据库连接池已关闭")


# ─────────────────────────────────────────────
# 全局数据库管理器单例
# 整个应用共享一个 DatabaseManager 实例，
# 所有微服务模块通过此实例获取对应数据库的会话
# ─────────────────────────────────────────────
db_manager = DatabaseManager()
