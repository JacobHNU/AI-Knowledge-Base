"""Neo4j 异步驱动客户端 - 对应 Java Neo4jConfig。

该模块负责管理 Neo4j 图数据库的异步驱动客户端生命周期，包括：
- 驱动的延迟初始化（懒加载单例模式）
- 连接池参数配置
- 连接验证
- Cypher 查询执行
- 约束和索引的自动创建

连接池参数：
- max_connection_lifetime=3600: 连接最大生命周期1小时
- max_connection_pool_size=50: 最大连接池大小
- connection_acquisition_timeout=30: 获取连接超时30秒

图数据库 Schema：
- 节点类型: Document, Concept, Entity, Category, Tag
- 关系类型: RELATED_TO, BELONGS_TO, CONTAINS, HAS_TAG 等
- 约束: Document.document_id UNIQUE, Concept.name UNIQUE 等
- 索引: B-tree 索引 + 全文索引（用于关键词搜索）

使用示例：
    driver = await get_neo4j_driver()
    records = await run_cypher("MATCH (n) RETURN n LIMIT 10")
"""

from typing import Optional

from neo4j import AsyncGraphDatabase, AsyncDriver
from loguru import logger

from config import settings

# 全局 Neo4j 驱动实例，延迟初始化

_neo4j_driver: Optional[AsyncDriver] = None


async def get_neo4j_driver() -> AsyncDriver:
    """获取或延迟初始化 Neo4j 异步驱动。

    采用单例模式管理连接，首次调用时创建连接并通过 verify_connectivity()
    验证可用性，后续调用复用同一连接。

    Returns:
        AsyncDriver: Neo4j 异步驱动实例

    Raises:
        Exception: 当连接配置错误或 Neo4j 服务不可达时抛出异常

    连接配置：
        - URI: 从 settings.neo4j_uri 读取（如 bolt://localhost:7687）
        - 认证: 从 settings.neo4j_user 和 settings.neo4j_password 读取
        - 连接池: 最大50个连接，生命周期1小时

    安全注意事项：
        - 连接失败后 _neo4j_driver 置为 None，允许下次重试
        - 不会抛出 credentials 明文到日志
    """
    global _neo4j_driver
    if _neo4j_driver is None:
        try:
            logger.info(
                f"正在初始化 Neo4j 驱动，目标地址: {settings.neo4j_uri}"
            )
            _neo4j_driver = AsyncGraphDatabase.driver(
                settings.neo4j_uri,
                auth=(settings.neo4j_user, settings.neo4j_password),
                max_connection_lifetime=3600,
                max_connection_pool_size=50,
                connection_acquisition_timeout=30,
            )
            # 验证连接可用性
            await _neo4j_driver.verify_connectivity()
            logger.info(f"Neo4j 连接成功: {settings.neo4j_uri}")
        except Exception as e:
            logger.error(f"Neo4j 连接失败: {e}")
            _neo4j_driver = None
            raise
    return _neo4j_driver


async def close_neo4j_driver() -> None:
    """关闭 Neo4j 驱动，释放连接池资源。

    在应用关闭时调用，确保所有连接正确释放，避免连接泄漏。
    关闭后将全局变量 _neo4j_driver 设置为 None。

    使用场景：
        - 应用正常关闭（shutdown 事件处理器）
        - 连接池异常需要重置
    """
    global _neo4j_driver
    if _neo4j_driver is not None:
        try:
            logger.info("正在关闭 Neo4j 驱动...")
            await _neo4j_driver.close()
            logger.info("Neo4j 驱动已关闭")
        except Exception as e:
            logger.error(f"关闭 Neo4j 驱动时出错: {e}")
        finally:
            _neo4j_driver = None


async def run_cypher(query: str, parameters: dict | None = None) -> list:
    """执行 Cypher 查询语句并返回结果记录列表。

    该函数自动管理 Neo4j 会话的生命周期（session -> transaction -> result）。
    每个查询创建独立会话，执行完毕后自动关闭。

    Args:
        query: Cypher 查询语句（支持参数化查询）
        parameters: 查询参数字典，用于防止 Cypher 注入攻击。
                    默认为空字典。示例: {"doc_id": 123}

    Returns:
        list: Neo4j Record 对象列表，每个 Record 包含查询返回的字段

    安全说明：
        - 始终使用 $parameter 参数化查询，不要用字符串拼接构建 Cypher
        - 参数会自动进行类型安全的绑定

    使用示例：
        records = await run_cypher(
            "MATCH (d:Document {document_id: $doc_id}) RETURN d",
            {"doc_id": 123}
        )
    """
    if parameters is None:
        parameters = {}

    # 获取驱动实例（包含连接验证）
    driver = await get_neo4j_driver()
    records = []

    logger.trace(f"执行 Cypher: {query[:200]}..., params={parameters}")
    # 使用 async session 上下文管理器自动管理会话生命周期
    async with driver.session() as session:
        result = await session.run(query, parameters)
        # 异步迭代结果集
        async for record in result:
            records.append(record)

    logger.trace(f"Cypher 执行完成，返回 {len(records)} 条记录")
    return records


async def ensure_constraints() -> None:
    """确保 Neo4j 中的约束和索引存在，不存在则自动创建。

    知识图谱需要以下约束以确保数据完整性：
    - Document: document_id 唯一（一个文档对应一个图节点）
    - Concept: name 唯一（概念名全局唯一）
    - Entity: name 唯一（实体名全局唯一）
    - Category: name 唯一（分类名全局唯一）
    - Tag: name 唯一（标签名全局唯一）

    索引用于加速查询：
    - Concept: type 属性索引
    - Entity: type 属性索引
    - Document: title 属性索引
    - 全文索引: Concept/Entity/Document 的 name/title 全文搜索索引

    幂等性：
        - 使用 IF NOT EXISTS 语法，已存在的约束和索引不会重复创建
        - 创建失败的单个约束/索引不影响其他约束/索引的创建

    使用场景：
        - 应用启动时调用以确保 Schema 就绪
        - 每次图操作前调用（幂等，性能开销小）
    """
    # 唯一性约束列表（用于保证节点属性唯一性）
    constraints = [
        "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Document) REQUIRE n.document_id IS UNIQUE",
        "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Concept) REQUIRE n.name IS UNIQUE",
        "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Entity) REQUIRE n.name IS UNIQUE",
        "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Category) REQUIRE n.name IS UNIQUE",
        "CREATE CONSTRAINT IF NOT EXISTS FOR (n:Tag) REQUIRE n.name IS UNIQUE",
    ]

    # 索引列表（用于加速属性查询和全文搜索）
    indexes = [
        "CREATE INDEX IF NOT EXISTS FOR (n:Concept) ON (n.type)",
        "CREATE INDEX IF NOT EXISTS FOR (n:Entity) ON (n.type)",
        "CREATE INDEX IF NOT EXISTS FOR (n:Document) ON (n.title)",
        # 全文索引：用于 search_nodes 的关键词搜索
        "CREATE FULLTEXT INDEX IF NOT EXISTS FOR (n:Concept|Entity|Document) ON EACH [n.name, n.title]",
    ]

    logger.info("正在确保 Neo4j 约束和索引...")
    try:
        driver = await get_neo4j_driver()
        async with driver.session() as session:
            # 逐个创建约束（每个约束独立异常处理，互不影响）
            constraint_success = 0
            for constraint in constraints:
                try:
                    await session.run(constraint)
                    constraint_success += 1
                except Exception as e:
                    logger.warning(f"Neo4j 约束创建警告: {constraint[:80]}..., error={e}")

            # 逐个创建索引
            index_success = 0
            for index in indexes:
                try:
                    await session.run(index)
                    index_success += 1
                except Exception as e:
                    logger.warning(f"Neo4j 索引创建警告: {index[:80]}..., error={e}")

        logger.info(
            f"Neo4j 约束和索引检查完成: "
            f"{constraint_success}/{len(constraints)} 约束, "
            f"{index_success}/{len(indexes)} 索引"
        )
    except Exception as e:
        logger.error(f"Neo4j 约束和索引设置失败: {e}")
