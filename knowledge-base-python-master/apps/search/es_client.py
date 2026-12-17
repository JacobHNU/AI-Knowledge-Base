"""Elasticsearch 异步客户端 - 对应 Java ElasticsearchConfig / ES 客户端配置。

该模块负责管理 Elasticsearch 异步客户端的生命周期，包括：
- 客户端懒加载初始化
- 连接参数配置（超时、重试策略）
- 索引存在性检查和自动创建
- 中文分词器配置（IK Analyzer）
- Completion Suggester 配置（用于搜索自动补全）

索引映射策略：
- title/content/summary 字段使用 IK 分词器（ik_max_word 索引时细粒度分词，
  ik_smart 搜索时粗粒度分词），提升中文搜索召回率和精度
- 通过 fields 子字段保留 keyword 类型用于精确匹配和聚合
- suggest 字段使用 completion 类型支持前缀补全

连接参数：
- request_timeout=30s: 单次请求超时时间
- max_retries=3: 连接失败最大重试次数
- retry_on_timeout=True: 超时后自动重试
- verify_certs=False: 跳过 SSL 证书验证（内网环境）

使用示例：
    es = await get_es_client()
    result = await es.search(index="kb_documents", body={...})
"""

from elasticsearch import AsyncElasticsearch
from loguru import logger

from config import settings

# 全局 ES 客户端实例，延迟初始化
es_client: AsyncElasticsearch | None = None


async def get_es_client() -> AsyncElasticsearch:
    """获取或延迟初始化 Elasticsearch 异步客户端。

    采用单例模式，首次调用时创建连接，后续调用复用同一连接。
    连接参数从全局配置 settings 中读取。

    Returns:
        AsyncElasticsearch: ES 异步客户端实例

    连接配置说明：
        - hosts: ES 服务地址，从 settings.es_url 读取
        - verify_certs=False: 内网环境跳过 SSL 证书验证
        - request_timeout=30: 单次请求超时30秒
        - max_retries=3: 失败重试3次
        - retry_on_timeout=True: 超时自动重试

    注意事项：
        - 该函数是幂等的，多次调用返回同一客户端实例
        - 使用完毕后应调用 close_es_client() 关闭连接
        - 全局变量 es_client 用于进程内单例
    """
    global es_client
    if es_client is None:
        logger.info(
            f"正在初始化 Elasticsearch 客户端，目标地址: {settings.es_url}"
        )
        try:
            es_client = AsyncElasticsearch(
                hosts=[settings.es_url],
                verify_certs=False,
                request_timeout=30,
                max_retries=3,
                retry_on_timeout=True,
            )
            logger.info("Elasticsearch 客户端初始化成功")
        except Exception as e:
            logger.error(f"Elasticsearch 客户端初始化失败: {e}")
            raise
    return es_client


async def close_es_client() -> None:
    """关闭 Elasticsearch 客户端连接，释放资源。

    在应用关闭时调用，确保 ES 连接被正确关闭，避免连接泄漏。
    关闭后将全局变量 es_client 重置为 None，允许下次重新初始化。

    副作用：
        - 将全局 es_client 设置为 None
        - 所有后续 ES 操作需要重新创建连接

    使用场景：
        - 应用正常关闭（shutdown 事件处理器）
        - 连接池耗尽需要重置
    """
    global es_client
    if es_client is not None:
        logger.info("正在关闭 Elasticsearch 客户端连接...")
        try:
            await es_client.close()
            logger.info("Elasticsearch 客户端连接已关闭")
        except Exception as e:
            logger.error(f"关闭 Elasticsearch 客户端时出错: {e}")
        finally:
            es_client = None


def _build_index_body(use_ik: bool) -> dict:
    """构建搜索索引的 settings + mappings。

    Args:
        use_ik: True 使用 IK 中文分词器（需 ES 安装 analysis-ik 插件）；
                False 退化为 ES 内置 standard 分词器（中文按单字切分，仍可检索）。
    """
    if use_ik:
        title_conf = {
            "type": "text",
            "analyzer": "ik_max_word_analyzer",
            "search_analyzer": "ik_smart_analyzer",
            "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
        }
        content_conf = {
            "type": "text",
            "analyzer": "ik_max_word_analyzer",
            "search_analyzer": "ik_smart_analyzer",
        }
        summary_conf = {"type": "text", "analyzer": "ik_smart_analyzer"}
        tags_conf = {"type": "text", "analyzer": "ik_smart_analyzer"}
        suggest_conf = {"type": "completion", "analyzer": "ik_smart_analyzer"}
        analysis = {
            "analyzer": {
                "ik_smart_analyzer": {"type": "ik_smart"},
                "ik_max_word_analyzer": {"type": "ik_max_word"},
            }
        }
    else:
        title_conf = {
            "type": "text",
            "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
        }
        content_conf = {"type": "text"}
        summary_conf = {"type": "text"}
        tags_conf = {"type": "text"}
        suggest_conf = {"type": "completion"}
        analysis = None

    settings: dict = {"number_of_shards": 1, "number_of_replicas": 0}
    if analysis:
        settings["analysis"] = analysis

    return {
        "settings": settings,
        "mappings": {
            "properties": {
                "id": {"type": "long"},
                "title": title_conf,
                "content": content_conf,
                "summary": summary_conf,
                "category_name": {"type": "keyword"},
                "tags": tags_conf,
                "author_name": {"type": "keyword"},
                "author_id": {"type": "long"},
                "category_id": {"type": "long"},
                "status": {"type": "integer"},
                "document_type": {"type": "integer"},
                "created_at": {"type": "date"},
                "updated_at": {"type": "date"},
                "view_count": {"type": "long"},
                "like_count": {"type": "long"},
                "suggest": suggest_conf,
            }
        },
    }


async def ensure_index_exists(index_name: str = "kb_documents") -> None:
    """确保 ES 索引存在，不存在则自动创建并配置中文分词映射。

    该函数在每次搜索前调用，保证索引已就绪。

    索引配置说明：
        - 分片数：1（开发/小规模部署适用）
        - 副本数：0（单节点部署，生产环境建议配置≥1）
        - 中文分析器：
          - ik_smart_analyzer: 粗粒度分词，适合搜索查询
          - ik_max_word_analyzer: 细粒度分词，适合索引文档

    字段映射策略：
        - title: ik_max_word 索引 + ik_smart 搜索 + keyword 子字段
        - content: ik_max_word 索引 + ik_smart 搜索
        - summary: ik_smart 索引和搜索
        - category_name/author_name: keyword 类型用于精确过滤
        - suggest: completion 类型用于搜索自动补全

    Args:
        index_name: 索引名称，默认为 "kb_documents"

    注意事项：
        - 已存在的索引不会被覆盖，避免数据丢失
        - 索引创建是幂等的，多次调用效果相同
        - 生产环境建议手动创建索引并调整分片/副本配置
    """
    es = await get_es_client()
    exists = await es.indices.exists(index=index_name)
    if not exists:
        logger.info(
            f"索引 '{index_name}' 不存在，正在创建并配置中文分词映射..."
        )
        try:
            await es.indices.create(index=index_name, body=_build_index_body(use_ik=True))
            logger.info(f"索引 '{index_name}' 创建成功，已配置 IK 中文分词器")
        except Exception as e:
            # IK 分词器插件缺失时（Unknown analyzer type: ik_max_word），
            # 退化为内置 standard 分词器重建，保证索引与搜索仍可用
            logger.warning(
                f"使用 IK 分词器创建索引 '{index_name}' 失败（ES 可能未安装 analysis-ik 插件）: {e}；"
                f"改用内置 standard 分词器重试"
            )
            try:
                await es.indices.create(
                    index=index_name, body=_build_index_body(use_ik=False)
                )
                logger.info(
                    f"索引 '{index_name}' 已用 standard 分词器创建"
                    f"（中文按单字切分，检索仍可用；建议安装 IK 插件以获得更好的中文分词）"
                )
            except Exception as e2:
                logger.error(f"创建索引 '{index_name}' 失败: {e2}")
                raise
    else:
        logger.debug(f"索引 '{index_name}' 已存在，跳过创建")
