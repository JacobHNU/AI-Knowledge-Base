"""KAG实体提取服务 - 从文本中抽取实体和关系，构建知识图谱。

本模块是KAG（Knowledge Augmented Generation）系统的核心组件，负责：

1. 实体提取 - 使用本地规则/模式识别文本中的实体（TECH_STACK, API, CONFIG, CONCEPT, TOOL, PROCESS等）
2. 关系识别 - 识别实体间的语义关系（DEPENDS_ON, USES, CONFIGURES, HAS_PART, RELATED_TO）
3. 知识图谱构建 - 在Neo4j中创建节点和关系，形成结构化知识网络
4. 图谱管理 - 删除指定文档的图谱数据、获取图谱统计

完整构建流程（匹配 Java GraphBuildServiceImpl.buildGraphForDocument）：
Step 0: 清除旧图谱数据
Step 1: 创建 KnowledgeDocument 节点
Step 2: 文档内容分块
Step 3: 创建 DocumentChunk 节点 + HAS_CHUNK 关系
Step 4: 对每块进行本地规则实体提取（不依赖大模型）
Step 5: 实体规范化/去重/合并
Step 6: 写入 KnowledgeEntity 节点 + RELATED_TO 关系 + MENTIONS 关系
Step 7: 清除图谱缓存

本地提取策略:
- 正则匹配技术术语（反引号包裹、CamelCase、大写缩写等）
- Markdown标题提取为核心概念
- 技术关键词表匹配
- 同块共现实体间建立关系
"""
import json
import re
import uuid
from typing import List, Dict, Any, Optional, Set

from neo4j import AsyncGraphDatabase
from loguru import logger

from config import settings

# ============================================================
# Neo4j连接管理
# ============================================================

_neo4j_driver: Optional[Any] = None


async def _get_neo4j_driver():
    """获取或创建Neo4j异步驱动（单例模式）。"""
    global _neo4j_driver
    if _neo4j_driver is None:
        logger.info(f"[图谱构建] 连接Neo4j: uri={settings.neo4j_uri}, user={settings.neo4j_user}")
        _neo4j_driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
    return _neo4j_driver


async def _close_neo4j_driver():
    """关闭Neo4j驱动连接。"""
    global _neo4j_driver
    if _neo4j_driver:
        logger.info("[图谱构建] 关闭Neo4j连接")
        await _neo4j_driver.close()
        _neo4j_driver = None


# 索引是否已确保创建（进程级缓存，避免每次构建都重复执行 DDL）
_neo4j_indexes_ready = False

# 图谱查询依赖的索引：(标签, 属性)
_NEO4J_INDEX_SPECS = [
    ("KnowledgeDocument", "docId"),
    ("DocumentChunk", "chunkId"),
    ("KnowledgeEntity", "name"),
]


async def _ensure_neo4j_indexes(driver) -> None:
    """确保图谱关键标签/属性上存在索引（幂等，仅首次执行 DDL）。

    没有索引时 `MATCH (e:KnowledgeEntity {name: $name})` 与
    `MATCH (c:DocumentChunk {chunkId: $id})` 会退化为全标签扫描，
    批量写入时整体复杂度接近 O(N^2)，是图谱重建慢的主因之一。
    """
    global _neo4j_indexes_ready
    if _neo4j_indexes_ready:
        return

    try:
        async with driver.session() as session:
            for label, prop in _NEO4J_INDEX_SPECS:
                index_name = f"idx_{label.lower()}_{prop.lower()}"
                try:
                    await session.run(
                        f"CREATE INDEX {index_name} IF NOT EXISTS "
                        f"FOR (n:{label}) ON (n.{prop})"
                    )
                except Exception as e:
                    # 老版本 Neo4j 不支持 IF NOT EXISTS，忽略"已存在"类错误
                    logger.debug(
                        f"[图谱构建] 创建索引 {index_name} 跳过: {e}"
                    )
        _neo4j_indexes_ready = True
        logger.info("[图谱构建] Neo4j 索引已就绪（docId/chunkId/name）")
    except Exception as e:
        logger.warning(f"[图谱构建] 确保 Neo4j 索引失败（不影响构建）: {e}")


# ============================================================
# 预定义实体类型和关系类型（匹配 Java LLMExtractionServiceImpl）
# ============================================================

ENTITY_TYPES = ["TECH_STACK", "API", "CONFIG", "CONCEPT", "TOOL", "PROCESS"]
RELATION_TYPES = ["DEPENDS_ON", "USES", "CONFIGURES", "HAS_PART", "RELATED_TO"]

# ============================================================
# 技术关键词表 - 用于本地实体识别（不依赖大模型）
# ============================================================

# 技术栈关键词 -> 类型映射
TECH_KEYWORDS: Dict[str, str] = {
    # 编程语言
    "python": "TECH_STACK", "java": "TECH_STACK", "javascript": "TECH_STACK",
    "typescript": "TECH_STACK", "go": "TECH_STACK", "golang": "TECH_STACK",
    "rust": "TECH_STACK", "c++": "TECH_STACK", "c#": "TECH_STACK",
    "kotlin": "TECH_STACK", "swift": "TECH_STACK", "scala": "TECH_STACK",
    "php": "TECH_STACK", "ruby": "TECH_STACK",
    # 框架和库
    "spring boot": "TECH_STACK", "spring cloud": "TECH_STACK",
    "spring mvc": "TECH_STACK", "mybatis": "TECH_STACK", "mybatis-plus": "TECH_STACK",
    "hibernate": "TECH_STACK", "jpa": "TECH_STACK", "django": "TECH_STACK",
    "flask": "TECH_STACK", "fastapi": "TECH_STACK", "express": "TECH_STACK",
    "react": "TECH_STACK", "vue": "TECH_STACK", "angular": "TECH_STACK",
    "next.js": "TECH_STACK", "nuxt": "TECH_STACK", "bootstrap": "TECH_STACK",
    "tailwind css": "TECH_STACK", "jquery": "TECH_STACK",
    "flask": "TECH_STACK", "gin": "TECH_STACK", "echo": "TECH_STACK",
    # 数据库和存储
    "mysql": "TECH_STACK", "postgresql": "TECH_STACK", "mongodb": "TECH_STACK",
    "redis": "TECH_STACK", "elasticsearch": "TECH_STACK", "neo4j": "TECH_STACK",
    "cassandra": "TECH_STACK", "oracle": "TECH_STACK", "sql server": "TECH_STACK",
    "sqlite": "TECH_STACK", "mariadb": "TECH_STACK", "dynamodb": "TECH_STACK",
    "etcd": "TECH_STACK", "zookeeper": "TECH_STACK", "consul": "TECH_STACK",
    "minio": "TECH_STACK", "ceph": "TECH_STACK", "hbase": "TECH_STACK",
    # 消息队列
    "kafka": "TECH_STACK", "rabbitmq": "TECH_STACK", "rocketmq": "TECH_STACK",
    "activemq": "TECH_STACK", "pulsar": "TECH_STACK", "nsq": "TECH_STACK",
    # 容器化和编排
    "docker": "TOOL", "kubernetes": "TOOL", "k8s": "TOOL",
    "docker compose": "TOOL", "helm": "TOOL", "rancher": "TOOL",
    "podman": "TOOL", "containerd": "TOOL",
    # CI/CD 和工具
    "jenkins": "TOOL", "gitlab ci": "TOOL", "github actions": "TOOL",
    "maven": "TOOL", "gradle": "TOOL", "npm": "TOOL", "yarn": "TOOL", "pnpm": "TOOL",
    "webpack": "TOOL", "vite": "TOOL", "babel": "TOOL", "esbuild": "TOOL",
    "ansible": "TOOL", "terraform": "TOOL", "puppet": "TOOL", "chef": "TOOL",
    "nginx": "TOOL", "apache": "TOOL", "haproxy": "TOOL", "traefik": "TOOL",
    "git": "TOOL", "svn": "TOOL", "jira": "TOOL", "confluence": "TOOL",
    # 监控和日志
    "prometheus": "TOOL", "grafana": "TOOL", "elk": "TOOL",
    "logstash": "TOOL", "filebeat": "TOOL", "skywalking": "TOOL",
    "jaeger": "TOOL", "zipkin": "TOOL", "sentry": "TOOL",
    "nacos": "TOOL", "apollo": "TOOL", "zabbix": "TOOL",
    # 云服务
    "aws": "TECH_STACK", "azure": "TECH_STACK", "google cloud": "TECH_STACK",
    "aliyun": "TECH_STACK", "tencent cloud": "TECH_STACK", "huawei cloud": "TECH_STACK",
    # 协议和标准
    "rest api": "API", "restful": "API", "graphql": "API",
    "grpc": "API", "websocket": "API", "soap": "API",
    "http": "CONCEPT", "https": "CONCEPT", "tcp": "CONCEPT", "udp": "CONCEPT",
    "mqtt": "CONCEPT", "amqp": "CONCEPT",
    # 架构和设计模式
    "微服务": "CONCEPT", "微服务架构": "CONCEPT", "单体架构": "CONCEPT",
    "soa": "CONCEPT", "ddd": "CONCEPT", "领域驱动设计": "CONCEPT",
    "cqrs": "CONCEPT", "事件驱动": "CONCEPT", "事件溯源": "CONCEPT",
    "分布式": "CONCEPT", "高可用": "CONCEPT", "高并发": "CONCEPT",
    "负载均衡": "CONCEPT", "读写分离": "CONCEPT", "分库分表": "CONCEPT",
    "缓存": "CONCEPT", "消息队列": "CONCEPT", "rpc": "CONCEPT",
    "分布式事务": "CONCEPT", "分布式锁": "CONCEPT", "分布式缓存": "CONCEPT",
    "api 网关": "CONCEPT", "服务网格": "CONCEPT", "注册中心": "CONCEPT",
    "配置中心": "CONCEPT", "熔断": "CONCEPT", "降级": "CONCEPT", "限流": "CONCEPT",
    # 安全性
    "jwt": "CONCEPT", "oauth2": "CONCEPT", "sso": "CONCEPT",
    "ssl": "CONCEPT", "tls": "CONCEPT", "https": "CONCEPT",
    "sql注入": "CONCEPT", "xss": "CONCEPT", "csrf": "CONCEPT",
    # 数据处理
    "json": "CONCEPT", "xml": "CONCEPT", "yaml": "CONCEPT", "protobuf": "CONCEPT",
    "avro": "CONCEPT", "parquet": "CONCEPT", "arrow": "CONCEPT",
    # 秒杀/电商
    "秒杀": "CONCEPT", "秒杀系统": "CONCEPT", "秒杀架构": "CONCEPT",
    "预扣库存": "CONCEPT", "异步下单": "CONCEPT", "削峰填谷": "CONCEPT",
    "流量削峰": "CONCEPT", "验证码": "CONCEPT", "防刷": "CONCEPT",
    "购物车": "CONCEPT", "订单": "CONCEPT", "支付": "CONCEPT",
    "库存": "CONCEPT", "商品": "CONCEPT", "秒杀活动": "CONCEPT",
}

# 已知技术名称正则（大小写不敏感匹配）
_KNOWN_NAMES = set(TECH_KEYWORDS.keys())


def _classify_entity(name: str) -> str:
    """根据名称分类实体类型。

    优先查关键词表，否则根据名称特征推断。
    """
    key = name.lower().strip()
    if key in TECH_KEYWORDS:
        return TECH_KEYWORDS[key]
    # 根据模式推断
    if re.search(r'(?i)\b(api|endpoint|接口|gateway)\b', name):
        return "API"
    if re.search(r'(?i)\b(config|setting|property|参数|配置|选项)\b', name):
        return "CONFIG"
    if re.search(r'(?i)\b(工具|组件|插件|plugin|tool|驱动|driver)\b', name):
        return "TOOL"
    if re.search(r'(?i)\b(流程|过程|步骤|流程|pipeline|workflow|阶段)\b', name):
        return "PROCESS"
    return "CONCEPT"


# ============================================================
# 本地实体提取（规则/模式匹配，不依赖大模型）
# ============================================================

def _extract_code_identifiers(text: str) -> List[Dict]:
    """从文本中提取代码风格的标识符（反引号包裹、CamelCase、大写下划线等）。

    识别模式：
    - `backtick` 包裹的术语
    - CamelCase 标识符 (如 SpringBoot, RedisTemplate)
    - UPPER_CASE 常量/配置键 (如 MAX_TIMEOUT, REDIS_HOST)
    - dot.separated 路径 (如 com.example.Service)

    Returns:
        List[Dict]: 实体列表，每个包含 name, type, description。
    """
    entities = []
    seen = set()

    # 1. 反引号包裹的术语 (Markdown inline code)
    backtick_pattern = re.compile(r'`([^`]+)`')
    for match in backtick_pattern.finditer(text):
        name = match.group(1).strip()
        if not name or len(name) < 2:
            continue
        # 排除纯数字、纯标点
        if re.match(r'^[\d\s.,;:!?+\-*/=<>()[\]{}|&^%$#@~\'"]+$', name):
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            etype = _classify_entity(name)
            entities.append({"name": name, "type": etype, "description": f"代码术语: {name}"})

    # 2. CamelCase / PascalCase 标识符
    camel_pattern = re.compile(r'\b([A-Z][a-z]+(?:[A-Z][a-z]+)+)\b')
    for match in camel_pattern.finditer(text):
        name = match.group(1)
        if len(name) < 4 or len(name) > 50:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            etype = _classify_entity(name)
            entities.append({"name": name, "type": etype, "description": f"组件/类名: {name}"})

    # 3. UPPER_CASE 常量/配置键
    upper_pattern = re.compile(r'\b([A-Z][A-Z0-9_]{3,})\b')
    for match in upper_pattern.finditer(text):
        name = match.group(1)
        # 不要匹配已经是 CamelCase 一部分的
        key = name.lower()
        if key not in seen:
            seen.add(key)
            entities.append({
                "name": name,
                "type": "CONFIG",
                "description": f"配置项/常量: {name}"
            })

    # 4. 点分隔的包名/路径
    dot_pattern = re.compile(r'\b([a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*){2,})\b')
    for match in dot_pattern.finditer(text):
        name = match.group(1)
        key = name.lower()
        if key not in seen and len(name) > 5:
            seen.add(key)
            entities.append({
                "name": name,
                "type": "API",
                "description": f"包/路径: {name}"
            })

    return entities


def _extract_keyword_entities(text: str) -> List[Dict]:
    """从文本中匹配已知技术关键词。

    对 TECH_KEYWORDS 表中的每个关键词进行大小写不敏感匹配。

    Returns:
        List[Dict]: 匹配到的已知技术实体列表。
    """
    entities = []
    text_lower = text.lower()
    seen = set()

    for keyword, etype in TECH_KEYWORDS.items():
        if keyword in text_lower:
            seen.add(keyword)
            # 从原始文本中找出实际大小写形式
            idx = text_lower.find(keyword)
            actual_name = text[idx:idx + len(keyword)]
            entities.append({
                "name": actual_name,
                "type": etype,
                "description": f"技术关键词: {actual_name}",
            })

        # 也检查大写或首字母大写形式
        if len(keyword) <= 20:
            for form in (keyword.upper(), keyword.title()):
                if form != keyword and form in text:
                    key = form.lower()
                    if key not in seen:
                        seen.add(key)
                        entities.append({
                            "name": form,
                            "type": etype,
                            "description": f"技术关键词: {form}",
                        })

    return entities


def _extract_heading_entities(heading: str, doc_title: str) -> List[Dict]:
    """从章节标题提取概念实体。

    去除 Markdown 标记（#, *, emoji等）后作为 CONCEPT 实体。

    Returns:
        List[Dict]: 标题实体列表。
    """
    entities = []
    # 去除 Markdown 标记
    clean = re.sub(r'^#{1,3}\s+', '', heading)
    clean = re.sub(r'\*\*([^*]+)\*\*', r'\1', clean)
    # 提取主要文本（去除 emoji 和序号标记）
    clean = re.sub(r'[🌟📌🎯💡🔥⭐✅❌⚠️]', '', clean)
    clean = re.sub(r'[,，]\s*', ' ', clean)
    clean = clean.strip()
    if clean and len(clean) > 2:
        entities.append({
            "name": clean[:120],
            "type": "CONCEPT",
            "description": f"来自文档'{doc_title}'的章节: {clean[:100]}"
        })
    return entities


def _extract_list_item_entities(text: str) -> List[Dict]:
    """从 Markdown 列表项中提取概念实体。

    识别模式：
    - 无序列表 (- item, * item)
    - 有序列表 (1. item, 1) item)
    - 冒号分隔的定义 (: key)

    Returns:
        List[Dict]: 列表项实体。
    """
    entities = []
    seen = set()

    # 匹配列表项
    list_pattern = re.compile(r'(?:^|\n)\s*(?:[-*+]|\d+[.)])\s+([^\n]+)', re.MULTILINE)
    for match in list_pattern.finditer(text):
        item = match.group(1).strip()
        if not item or len(item) < 3:
            continue
        # 提取前60个字符作为实体名
        name = item[:80].strip().rstrip('.。，,;；')
        key = name.lower()
        if key not in seen and len(name) > 2:
            seen.add(key)
            # 如果是中文或以关键词开头
            entities.append({
                "name": name,
                "type": "CONCEPT",
                "description": f"要点: {item[:120]}"
            })

    # 匹配冒号定义 (Key: value 格式)
    define_pattern = re.compile(r'(?:^|\n)\s*(\w[\w\s]{1,40}?)\s*[:：]\s*\S', re.MULTILINE)
    for match in define_pattern.finditer(text):
        name = match.group(1).strip()
        key = name.lower()
        if key not in seen and len(name) > 2 and not re.match(r'^\d+$', name):
            seen.add(key)
            entities.append({
                "name": name,
                "type": "CONFIG" if re.search(r'(?i)(config|setting|env|param|参数)', name) else "CONCEPT",
                "description": f"定义项: {name}"
            })

    return entities


def _build_relations(entities: List[Dict]) -> List[Dict]:
    """为同一上下文中提取的实体构建关系。

    规则：
    - 同类型实体之间建立 RELATED_TO 关系
    - TECH_STACK → TOOL 建立 USES 关系
    - TOOL → TECH_STACK 建立 USES 关系

    Returns:
        List[Dict]: 关系列表。
    """
    relations = []
    if len(entities) < 2:
        return relations

    names = [e["name"] for e in entities]
    types = {e["name"]: e["type"] for e in entities}
    seen_pairs = set()

    for i in range(len(entities)):
        for j in range(i + 1, len(entities)):
            src = names[i]
            tgt = names[j]
            pair = (src, tgt)

            if pair in seen_pairs or (tgt, src) in seen_pairs:
                continue
            seen_pairs.add(pair)

            src_type = types.get(src, "CONCEPT")
            tgt_type = types.get(tgt, "CONCEPT")

            # 确定关系类型
            if src_type == "TECH_STACK" and tgt_type in ("TOOL", "API"):
                rel_type = "USES"
            elif src_type == "TOOL" and tgt_type == "TECH_STACK":
                rel_type = "USES"
            elif src_type == tgt_type:
                rel_type = "RELATED_TO"
            else:
                rel_type = "RELATED_TO"

            relations.append({
                "source": src,
                "target": tgt,
                "relation": rel_type,
            })

    return relations


# ============================================================
# 公开提取接口
# ============================================================

async def extract_entities(text: str, model: str = "") -> Dict[str, Any]:
    """从文本中提取实体和关系（本地规则引擎，不调用大模型）。

    Args:
        text: 输入文本。
        model: 忽略（保持接口兼容）。

    Returns:
        Dict: 包含 entities 和 relations。
    """
    if not text or not text.strip():
        return {"entities": [], "relations": []}

    logger.info(f"[图谱构建] 本地实体提取: text_len={len(text)}")

    entities = []
    entities.extend(_extract_keyword_entities(text))
    entities.extend(_extract_code_identifiers(text))
    entities.extend(_extract_list_item_entities(text))

    # 去重
    seen = set()
    deduped = []
    for e in entities:
        key = e["name"].lower()
        if key not in seen:
            seen.add(key)
            deduped.append(e)

    relations = _build_relations(deduped)

    logger.info(
        f"[图谱构建] 本地提取完成: 实体数={len(deduped)}, 关系数={len(relations)}"
    )
    return {"entities": deduped, "relations": relations}


async def _extract_entities_from_chunk(
    content: str,
    heading: str,
    doc_id: int,
    document_title: str,
    model: str = "",
) -> Dict[str, Any]:
    """从单个文档块中提取实体和关系（本地规则引擎）。

    Args:
        content: 块文本内容。
        heading: 块的章节标题。
        doc_id: 文档ID。
        document_title: 文档标题。
        model: 忽略（保持接口兼容）。

    Returns:
        Dict: 包含 entities 和 relations。
    """
    if not content or not content.strip():
        return {"entities": [], "relations": []}

    logger.debug(
        f"[图谱构建] 块实体提取: doc_id={doc_id}, heading='{heading[:50]}', "
        f"chunk_len={len(content)}"
    )

    entities: List[Dict] = []

    # 1. 提取标题作为概念
    entities.extend(_extract_heading_entities(heading, document_title))

    # 2. 匹配已知技术关键词
    entities.extend(_extract_keyword_entities(content))

    # 3. 提取代码标识符
    entities.extend(_extract_code_identifiers(content))

    # 4. 提取列表项
    entities.extend(_extract_list_item_entities(content))

    # 去重
    seen: Set[str] = set()
    deduped = []
    for e in entities:
        key = e["name"].lower().strip()
        if key and key not in seen:
            seen.add(key)
            # 验证类型
            if e.get("type", "CONCEPT") not in ENTITY_TYPES:
                e["type"] = "CONCEPT"
            deduped.append(e)

    # 限制每块最多提取实体数
    deduped = deduped[:15]

    # 构建关系
    relations = _build_relations(deduped)
    # 验证关系类型、限制数量
    validated_relations = []
    for r in relations[:20]:
        rel_type = r.get("relation", "RELATED_TO").upper()
        if rel_type not in RELATION_TYPES:
            rel_type = "RELATED_TO"
        r["relation"] = rel_type
        validated_relations.append(r)

    logger.debug(
        f"[图谱构建] 块提取完成: heading='{heading[:30]}...', "
        f"实体={len(deduped)}, 关系={len(validated_relations)}"
    )
    return {"entities": deduped, "relations": validated_relations}


# ============================================================
# 实体规范化（匹配 Java EntityNormalizer）
# ============================================================

def _clean_entity_name(raw: str) -> Optional[str]:
    """清洗实体名；不合格的返回 None（会被丢弃）。

    图谱实体应当是**短名词**，但本地规则抽取常把整句、Markdown 标记、
    代码块（如整段 ``<dependency>...</dependency>``）当成实体，
    导致前端「关联实体 / 推理路径」里塞满长文本，可读性极差。

    规则：
      1. 去掉 Markdown 标记（``#``、``**``、反引号、列表符号）与多余空白
      2. 去掉首尾标点
      3. 丢弃：多行内容、长度 > 30、含代码/结构化符号、无中英文字符
    """
    if not raw:
        return None
    name = str(raw).strip()
    if "\n" in name or "\r" in name:
        return None  # 多行内容（代码块/长段落）不是实体名
    name = re.sub(r"^[#>*\-\s]+", "", name)          # 标题/列表/引用符号
    name = re.sub(r"^[一二三四五六七八九十\d]+[、.．]\s*", "", name)  # 去掉“二、”“1.”标题编号
    name = name.replace("**", "").replace("`", "")   # 强调 / 行内代码标记
    name = re.sub(r"\s+", " ", name).strip()
    name = name.strip("：:，,。.;；!！?？\"'“”‘’()（）[]【】{}")
    if len(name) < 2:
        return None
    # 代码 / 结构化内容（XML、依赖片段、表达式等）
    if re.search(r"[<>{}]|</|/>|\(\)|;\s*$|=|::|\bxml\b|groupId|artifactId", name):
        return None
    # 含句内标点说明这是一句话，不是实体名
    if re.search(r"[，。；;]", name):
        return None
    if len(name) > 24:  # 实体名应是短名词
        return None
    if not re.search(r"[\u4e00-\u9fa5A-Za-z]", name):
        return None
    return name


def _normalize_entities(all_entities: List[Dict]) -> List[Dict]:
    """规范化并去重实体列表（匹配 Java EntityNormalizer.mergeDuplicateNames）。

    按 name（小写）去重，对于同名实体合并 attributes/description。

    Args:
        all_entities: 所有块提取的实体列表。

    Returns:
        List[Dict]: 去重合并后的实体列表。
    """
    merged: Dict[str, Dict] = {}
    dropped = 0

    for e in all_entities:
        name = _clean_entity_name(e.get("name", ""))
        if not name:
            dropped += 1
            continue

        key = name.lower()
        if key in merged:
            # 合并：保留更有信息的 description
            existing = merged[key]
            if e.get("description") and not existing.get("description"):
                existing["description"] = e["description"]
            # 合并 attributes
            attrs = e.get("attributes", {})
            if attrs:
                existing_attrs = existing.get("attributes", {})
                existing_attrs.update(attrs)
                existing["attributes"] = existing_attrs
        else:
            merged[key] = {
                "name": name,
                "type": e.get("type", "CONCEPT"),
                "description": e.get("description", ""),
                "attributes": e.get("attributes", {}),
            }

    logger.info(
        f"[图谱构建] 实体规范化: 输入={len(all_entities)}, "
        f"清洗丢弃={dropped}, 去重后={len(merged)}"
    )
    return list(merged.values())


def _normalize_relations(all_relations: List[Dict], valid_entity_names: set) -> List[Dict]:
    """过滤掉引用不存在实体的关系。

    Args:
        all_relations: 所有关系列表。
        valid_entity_names: 有效实体名称集合。

    Returns:
        List[Dict]: 过滤后的关系列表。
    """
    # 预计算小写名集合，避免在循环内重复构造（原先为 O(R×E)）
    valid_lower = {n.lower() for n in valid_entity_names}

    valid = []
    for r in all_relations:
        source = r.get("source", "").strip()
        target = r.get("target", "").strip()
        if not source or not target:
            continue
        # 只保留引用有效实体的关系
        if source in valid_entity_names or source.lower() in valid_lower:
            valid.append(r)

    logger.debug(f"[图谱构建] 关系规范化: 输入={len(all_relations)}, 有效={len(valid)}")
    return valid


# ============================================================
# 文本分块（使用简单的段落感知分块）
# ============================================================

def _chunk_document(content: str, chunk_size: int = 800, overlap: int = 100) -> List[Dict[str, str]]:
    """将文档内容分割成块，保留章节标题上下文。

    采用段落感知 + 固定大小混合策略（匹配 Java ChunkingServiceImpl）：
    1. 按 Markdown 标题（#， ##， ###）分章节
    2. 每个章节内按空行分段落
    3. 合并段落以达到目标块大小
    4. 添加当前章节标题作为 heading 上下文

    Args:
        content: 文档内容（Markdown格式）。
        chunk_size: 目标块大小（字符数），默认800。
        overlap: 块重叠大小，默认100。

    Returns:
        List[Dict]: [{heading, content}] 块列表。
    """
    if not content:
        return []

    import re
    lines = content.split("\n")
    chunks = []

    current_heading = ""
    current_chunk_lines: List[str] = []
    current_chunk_size = 0

    for line in lines:
        # 检测 Markdown 标题
        heading_match = re.match(r"^(#{1,3})\s+(.+)", line)
        if heading_match:
            # 保存当前块
            if current_chunk_lines:
                chunk_text = "\n".join(current_chunk_lines).strip()
                if chunk_text:
                    chunks.append({
                        "heading": current_heading or "正文",
                        "content": chunk_text,
                    })
                current_chunk_lines = []
                current_chunk_size = 0

            current_heading = heading_match.group(2).strip()
            continue

        current_chunk_lines.append(line)
        current_chunk_size += len(line) + 1  # +1 for newline

        # 达到目标大小时分块
        if current_chunk_size >= chunk_size:
            chunk_text = "\n".join(current_chunk_lines).strip()
            if chunk_text:
                chunks.append({
                    "heading": current_heading or "正文",
                    "content": chunk_text,
                })
            # 保留重叠部分
            if overlap > 0 and len(current_chunk_lines) > 3:
                # 保留最后几行作为下一个块的重叠
                overlap_lines = min(3, len(current_chunk_lines) - 1)
                current_chunk_lines = current_chunk_lines[-overlap_lines:]
                current_chunk_size = sum(len(l) + 1 for l in current_chunk_lines)
            else:
                current_chunk_lines = []
                current_chunk_size = 0

    # 保存最后一个块
    if current_chunk_lines:
        chunk_text = "\n".join(current_chunk_lines).strip()
        if chunk_text:
            chunks.append({
                "heading": current_heading or "正文",
                "content": chunk_text,
            })

    logger.debug(f"[图谱构建] 文档分块完成: 总块数={len(chunks)}")
    return chunks


# ============================================================
# 旧版图谱构建函数（保持向后兼容）
# ============================================================

async def build_knowledge_graph(doc_id: int, extraction_result: Dict[str, Any]) -> Dict[str, Any]:
    """在Neo4j中创建知识图谱的节点和关系（旧版兼容接口）。

    Args:
        doc_id: 源文档ID。
        extraction_result: extract_entities() 的返回结果。

    Returns:
        Dict: 包含 node_count 和 relationship_count。
    """
    entities = extraction_result.get("entities", [])
    relations = extraction_result.get("relations", [])

    if not entities:
        logger.info(f"[图谱构建] 旧版 - 无实体: doc_id={doc_id}")
        return {"node_count": 0, "relationship_count": 0}

    logger.info(f"[图谱构建] 旧版 - 开始: doc_id={doc_id}, 实体数={len(entities)}, 关系数={len(relations)}")

    driver = await _get_neo4j_driver()
    node_count = 0
    relationship_count = 0

    async with driver.session() as session:
        for entity in entities:
            name = entity.get("name", "").strip()
            entity_type = entity.get("type", "Entity")
            attrs = entity.get("attributes", {})

            if not name:
                continue

            try:
                await session.run(
                    """
                    MERGE (n:KnowledgeEntity {name: $name})
                    SET n.type = $type,
                        n.doc_id = $doc_id,
                        n += $attributes
                    """,
                    name=name,
                    type=entity_type,
                    doc_id=doc_id,
                    attributes=attrs,
                )
                node_count += 1
            except Exception as e:
                logger.warning(f"[图谱构建] 创建实体节点失败: name='{name}', error={e}")

        for rel in relations:
            source = rel.get("source", "").strip()
            target = rel.get("target", "").strip()
            rel_type = rel.get("type", "RELATED_TO")
            attrs = rel.get("attributes", {})

            if not source or not target:
                continue

            safe_rel_type = rel_type.upper().replace(" ", "_").replace("-", "_")
            if not safe_rel_type.isidentifier():
                safe_rel_type = "RELATED_TO"

            try:
                await session.run(
                    f"""
                    MATCH (a:KnowledgeEntity {{name: $source}})
                    MATCH (b:KnowledgeEntity {{name: $target}})
                    MERGE (a)-[r:{safe_rel_type}]->(b)
                    SET r.doc_id = $doc_id,
                        r += $attributes
                    """,
                    source=source,
                    target=target,
                    doc_id=doc_id,
                    attributes=attrs,
                )
                relationship_count += 1
            except Exception as e:
                logger.warning(f"[图谱构建] 创建关系失败: '{source}'-[{rel_type}]->'{target}', error={e}")

    logger.info(
        f"[图谱构建] 旧版 - 完成: doc_id={doc_id}, "
        f"节点数={node_count}, 关系数={relationship_count}"
    )

    return {"node_count": node_count, "relationship_count": relationship_count}


# ============================================================
# 核心：为文档构建知识图谱（匹配 Java GraphBuildServiceImpl.buildGraphForDocument）
# ============================================================

async def build_knowledge_graph_for_document(
    doc_id: int,
    title: str,
    content: str,
    model: str = "",
    chunk_size: int = 800,
    clear_before_build: bool = True,
) -> Dict[str, Any]:
    """为单个文档构建完整的知识图谱（匹配 Java buildGraphForDocument）。

    完整流水线:
    Step 0: 清除旧图谱数据（可选）
    Step 1: 创建/合并 KnowledgeDocument 节点
    Step 2: 文档内容分块
    Step 3: 创建 DocumentChunk 节点 + HAS_CHUNK 关系
    Step 4: 对每块进行本地规则实体提取（不依赖大模型）
    Step 5: 实体规范化/去重/合并
    Step 6: 写入 KnowledgeEntity 节点 + RELATED_TO 关系 + MENTIONS 关系
    Step 7: 清除图缓存

    Args:
        doc_id: 文档ID。
        title: 文档标题。
        content: 文档正文内容。
        model: 忽略（保持接口兼容）。
        chunk_size: 分块大小。
        clear_before_build: 是否在构建前清除旧数据。

    Returns:
        Dict: 构建统计信息。
    """
    logger.info(
        f"[图谱构建] ========================================\n"
        f"[图谱构建] 开始为文档构建知识图谱: doc_id={doc_id}, title='{title[:80]}'\n"
        f"[图谱构建] 内容长度={len(content) if content else 0}, "
        f"chunk_size={chunk_size}, 提取方式=本地规则\n"
        f"[图谱构建] 清除旧数据={clear_before_build}\n"
        f"[图谱构建] ========================================"
    )

    if not content or not content.strip():
        logger.warning(f"[图谱构建] 文档内容为空，跳过: doc_id={doc_id}, title='{title}'")
        return {
            "doc_id": doc_id,
            "title": title,
            "success": False,
            "error": "文档内容为空",
            "document_node": 0,
            "chunks": 0,
            "entities_extracted": 0,
            "relations_extracted": 0,
            "entity_nodes": 0,
            "relationships": 0,
            "mentions": 0,
        }

    driver = None
    try:
        driver = await _get_neo4j_driver()
        await _ensure_neo4j_indexes(driver)

        # ----------------------------------------------------------------
        # Step 0: 清除旧图谱数据
        # ----------------------------------------------------------------
        if clear_before_build:
            logger.info(f"[图谱构建] Step 0: 清除文档旧图谱数据 doc_id={doc_id}")
            delete_result = await delete_document_graph(doc_id)
            logger.info(
                f"[图谱构建] Step 0 完成: 删除节点={delete_result['deleted_nodes']}, "
                f"关系={delete_result['deleted_relationships']}"
            )

        # ----------------------------------------------------------------
        # Step 1: 创建 KnowledgeDocument 节点
        # ----------------------------------------------------------------
        logger.info(f"[图谱构建] Step 1: 创建 KnowledgeDocument 节点 doc_id={doc_id}")
        async with driver.session() as session:
            await session.run(
                """
                MERGE (doc:KnowledgeDocument {docId: $doc_id})
                SET doc.title = $title,
                    doc.documentId = $doc_id_str,
                    doc.status = 1
                """,
                doc_id=doc_id,
                title=title,
                doc_id_str=str(doc_id),
            )
        logger.info(f"[图谱构建] Step 1 完成: KnowledgeDocument 节点已创建 doc_id={doc_id}")

        # ----------------------------------------------------------------
        # Step 2: 文档内容分块
        # ----------------------------------------------------------------
        logger.info(f"[图谱构建] Step 2: 开始文档内容分块 chunk_size={chunk_size}")
        chunks = _chunk_document(content, chunk_size=chunk_size)
        logger.info(f"[图谱构建] Step 2 完成: 共生成 {len(chunks)} 个块")

        if not chunks:
            logger.warning(f"[图谱构建] 分块结果为空: doc_id={doc_id}")
            return {
                "doc_id": doc_id,
                "title": title,
                "success": True,
                "document_node": 1,
                "chunks": 0,
                "entities_extracted": 0,
                "relations_extracted": 0,
                "entity_nodes": 0,
                "relationships": 0,
                "mentions": 0,
            }

        # ----------------------------------------------------------------
        # Step 3: 创建 DocumentChunk 节点 + HAS_CHUNK 关系
        # ----------------------------------------------------------------
        logger.info(f"[图谱构建] Step 3: 创建 {len(chunks)} 个 DocumentChunk 节点 + HAS_CHUNK 关系")
        chunk_ids = []
        chunk_rows = []
        for i, chunk in enumerate(chunks):
            chunk_id = f"{doc_id}_chunk_{i}"
            chunk_ids.append(chunk_id)
            chunk_rows.append(
                {
                    "chunk_id": chunk_id,
                    "content": chunk["content"][:5000],  # 截断存储
                    "heading": chunk["heading"],
                    "index": i,
                }
            )

        async with driver.session() as session:
            # 批量写入：所有分块一次 UNWIND，避免 N 次网络往返
            await session.run(
                """
                MATCH (doc:KnowledgeDocument {docId: $doc_id})
                UNWIND $rows AS row
                MERGE (c:DocumentChunk {chunkId: row.chunk_id})
                SET c.content = row.content,
                    c.heading = row.heading,
                    c.chunkIndex = row.index,
                    c.docId = $doc_id_str
                MERGE (doc)-[r:HAS_CHUNK]->(c)
                SET r.chunkIndex = row.index
                """,
                doc_id=doc_id,
                doc_id_str=str(doc_id),
                rows=chunk_rows,
            )

            # 更新文档节点的分块计数
            await session.run(
                """
                MATCH (doc:KnowledgeDocument {docId: $doc_id})
                SET doc.chunkCount = $count
                """,
                doc_id=doc_id,
                count=len(chunks),
            )
        logger.info(f"[图谱构建] Step 3 完成: 创建了 {len(chunk_ids)} 个 DocumentChunk 节点 + HAS_CHUNK 关系")

        # ----------------------------------------------------------------
        # Step 4: 对每块调用LLM提取实体和关系
        # ----------------------------------------------------------------
        logger.info(f"[图谱构建] Step 4: 开始对 {len(chunks)} 个块进行本地规则实体提取")
        all_entities: List[Dict] = []
        all_relations: List[Dict] = []
        chunk_entity_map: Dict[str, List[str]] = {}  # chunk_id -> [entity_names]

        for i, (chunk_id, chunk) in enumerate(zip(chunk_ids, chunks)):
            logger.info(
                f"[图谱构建] Step 4[{i+1}/{len(chunks)}]: "
                f"提取块 '{chunk['heading'][:50]}...' ({len(chunk['content'])}字符)"
            )

            result = await _extract_entities_from_chunk(
                content=chunk["content"],
                heading=chunk["heading"],
                doc_id=doc_id,
                document_title=title,
                model=model,
            )

            chunk_entities = result.get("entities", [])
            chunk_relations = result.get("relations", [])

            # 记录块与实体的关联
            chunk_entity_map[chunk_id] = [e["name"] for e in chunk_entities]

            all_entities.extend(chunk_entities)
            all_relations.extend(chunk_relations)

            logger.info(
                f"[图谱构建] Step 4[{i+1}/{len(chunks)}] 结果: "
                f"实体={len(chunk_entities)}, 关系={len(chunk_relations)}"
            )

        total_entities = len(all_entities)
        total_relations = len(all_relations)
        logger.info(
            f"[图谱构建] Step 4 完成: 总共提取 {total_entities} 个实体, "
            f"{total_relations} 个关系"
        )

        # ----------------------------------------------------------------
        # Step 5: 实体规范化/去重/合并
        # ----------------------------------------------------------------
        logger.info(
            f"[图谱构建] Step 5: 开始实体规范化 "
            f"(输入实体={total_entities}, 关系={total_relations})"
        )
        normalized_entities = _normalize_entities(all_entities)
        entity_names = {e["name"] for e in normalized_entities}
        normalized_relations = _normalize_relations(all_relations, entity_names)

        logger.info(
            f"[图谱构建] Step 5 完成: "
            f"去重实体={len(normalized_entities)} (减少 {total_entities - len(normalized_entities)}), "
            f"有效关系={len(normalized_relations)} (过滤 {total_relations - len(normalized_relations)})"
        )

        # ----------------------------------------------------------------
        # Step 6: 写入 Neo4j（KnowledgeEntity + RELATED_TO + MENTIONS）
        # ----------------------------------------------------------------
        logger.info(
            f"[图谱构建] Step 6: 写入Neo4j - "
            f"实体={len(normalized_entities)}, 关系={len(normalized_relations)}"
        )

        entity_node_count = 0
        relationship_count = 0
        mention_count = 0

        async with driver.session() as session:
            # 6a. 创建 KnowledgeEntity 节点
            logger.info("[图谱构建] Step 6a: 创建 KnowledgeEntity 节点...")
            entity_rows = [
                {
                    "name": e["name"],
                    "type": e.get("type", "CONCEPT"),
                    "description": e.get("description", ""),
                }
                for e in normalized_entities
                if e.get("name")
            ]
            if entity_rows:
                # 批量 MERGE：所有实体一次 UNWIND
                await session.run(
                    """
                    UNWIND $rows AS row
                    MERGE (e:KnowledgeEntity {name: row.name})
                    SET e.type = row.type,
                        e.description = coalesce(e.description, row.description)
                    """,
                    rows=entity_rows,
                )
                entity_node_count = len(entity_rows)

            logger.info(
                f"[图谱构建] Step 6a 完成: 创建/更新 {entity_node_count} 个 KnowledgeEntity 节点"
            )

            # 6b. 创建 RELATED_TO 关系（实体间关系）
            logger.info("[图谱构建] Step 6b: 创建 RELATED_TO 关系...")
            # 关系类型无法作为 Cypher 参数传递，需按类型分组后每种类型一次批量 MERGE
            rels_by_type: Dict[str, List[Dict[str, str]]] = {}
            for rel in normalized_relations:
                source = rel.get("source", "").strip()
                target = rel.get("target", "").strip()
                rel_type = rel.get("relation", "RELATED_TO").upper()

                if not source or not target:
                    continue
                if rel_type not in RELATION_TYPES:
                    rel_type = "RELATED_TO"

                rels_by_type.setdefault(rel_type, []).append(
                    {"source": source, "target": target}
                )

            for rel_type, rel_rows in rels_by_type.items():
                try:
                    await session.run(
                        f"""
                        UNWIND $rows AS row
                        MATCH (a:KnowledgeEntity {{name: row.source}})
                        MATCH (b:KnowledgeEntity {{name: row.target}})
                        MERGE (a)-[r:{rel_type}]->(b)
                        SET r.docId = $doc_id_str,
                            r.weight = 0.8
                        """,
                        rows=rel_rows,
                        doc_id_str=str(doc_id),
                    )
                    relationship_count += len(rel_rows)
                except Exception as e:
                    logger.warning(
                        f"[图谱构建] 批量创建 {rel_type} 关系失败: "
                        f"count={len(rel_rows)}, error={e}"
                    )

            logger.info(
                f"[图谱构建] Step 6b 完成: 创建 {relationship_count} 个 RELATED_TO 关系"
            )

            # 6c. 创建 MENTIONS 关系（DocumentChunk -> KnowledgeEntity）
            logger.info("[图谱构建] Step 6c: 创建 MENTIONS 关系...")
            # 分块记录的是**原始**实体名，而节点是按**清洗后**的名字创建的，
            # 直接按原始名 MATCH 会大量落空 → 实体成为孤立节点。
            # 这里统一把原始名清洗后映射到实际存在的节点名。
            canonical_by_lower = {e["name"].lower(): e["name"] for e in normalized_entities}
            mention_rows = []
            mention_missed = 0
            for chunk_id, entity_name_list in chunk_entity_map.items():
                for entity_name in entity_name_list:
                    if not chunk_id or not entity_name:
                        continue
                    cleaned = _clean_entity_name(entity_name)
                    canonical = canonical_by_lower.get(cleaned.lower()) if cleaned else None
                    if canonical:
                        mention_rows.append({"chunk_id": chunk_id, "entity_name": canonical})
                    else:
                        mention_missed += 1

            if mention_rows:
                # 批量 MERGE：所有 MENTIONS 关系一次 UNWIND（最大瓶颈项）
                await session.run(
                    """
                    UNWIND $rows AS row
                    MATCH (c:DocumentChunk {chunkId: row.chunk_id})
                    MATCH (e:KnowledgeEntity {name: row.entity_name})
                    MERGE (c)-[m:MENTIONS]->(e)
                    SET m.docId = $doc_id_str
                    """,
                    rows=mention_rows,
                    doc_id_str=str(doc_id),
                )
                mention_count = len(mention_rows)

            logger.info(
                f"[图谱构建] Step 6c 完成: 创建 {mention_count} 个 MENTIONS 关系 "
                f"(跳过未匹配 {mention_missed})"
            )

        # ----------------------------------------------------------------
        # Step 7: 清除图缓存
        # ----------------------------------------------------------------
        logger.info("[图谱构建] Step 7: 清除图缓存...")
        try:
            # 简单清除：删除 graph:* 缓存键
            from common.redis import get_redis
            redis = await get_redis()
            cursor = 0
            deleted = 0
            while True:
                cursor, keys = await redis.scan(cursor, match="graph:*", count=100)
                if keys:
                    await redis.delete(*keys)
                    deleted += len(keys)
                if cursor == 0:
                    break
            logger.info(f"[图谱构建] Step 7 完成: 清除 {deleted} 个缓存键")
        except Exception as e:
            logger.warning(f"[图谱构建] Step 7: 缓存清除失败（不影响构建结果）: {e}")

        # ----------------------------------------------------------------
        # 构建完成统计
        # ----------------------------------------------------------------
        stats = {
            "doc_id": doc_id,
            "title": title,
            "success": True,
            "document_node": 1,
            "chunks": len(chunks),
            "entities_extracted": total_entities,
            "relations_extracted": total_relations,
            "entity_nodes": entity_node_count,
            "relationships": relationship_count,
            "mentions": mention_count,
        }

        logger.info(
            f"[图谱构建] ========================================\n"
            f"[图谱构建] ✅ 知识图谱构建成功! doc_id={doc_id}, title='{title[:80]}'\n"
            f"[图谱构建] 统计:\n"
            f"[图谱构建]   - KnowledgeDocument 节点: {stats['document_node']}\n"
            f"[图谱构建]   - DocumentChunk 块: {stats['chunks']}\n"
            f"[图谱构建]   - 本地提取实体(含重复): {stats['entities_extracted']}\n"
            f"[图谱构建]   - 本地提取关系(含重复): {stats['relations_extracted']}\n"
            f"[图谱构建]   - KnowledgeEntity 节点(去重): {stats['entity_nodes']}\n"
            f"[图谱构建]   - RELATED_TO 关系: {stats['relationships']}\n"
            f"[图谱构建]   - MENTIONS 关系: {stats['mentions']}\n"
            f"[图谱构建] ========================================"
        )

        return stats

    except Exception as e:
        logger.error(f"[图谱构建] ❌ 知识图谱构建失败: doc_id={doc_id}, title='{title}', error={e}")
        return {
            "doc_id": doc_id,
            "title": title,
            "success": False,
            "error": str(e),
            "document_node": 0,
            "chunks": 0,
            "entities_extracted": 0,
            "relations_extracted": 0,
            "entity_nodes": 0,
            "relationships": 0,
            "mentions": 0,
        }


# ============================================================
# 全量重建所有已发布文档的知识图谱
# ============================================================

async def rebuild_all_graphs(
    document_service=None,
    model: str = "",
    chunk_size: int = 800,
) -> Dict[str, Any]:
    """重建所有已发布文档的知识图谱（匹配 Java rebuildAllGraphs）。

    从 MySQL 获取所有 status=1 的文档，对每篇调用 build_knowledge_graph_for_document。

    Args:
        document_service: DocumentService 类引用（用于查询文档）。
        model: 忽略（保持接口兼容）。
        chunk_size: 分块大小。

    Returns:
        Dict: 重建统计 {total_docs, success_count, failure_count, results}.
    """
    logger.info("[图谱构建] ==================== 全量图谱重建 ====================")
    logger.info(f"[图谱构建] chunk_size={chunk_size}, 提取方式=本地规则")

    if document_service is None:
        logger.error("[图谱构建] 全量重建失败: document_service 未提供")
        return {"total_docs": 0, "success_count": 0, "failure_count": 0, "results": []}

    # 获取所有已发布文档
    from apps.document.models import Document
    from common.database import db_manager

    async with db_manager.get_session("kb_document") as session:
        from sqlalchemy import select, and_
        result = await session.execute(
            select(Document).where(
                and_(Document.status == 1, Document.deleted == 0)
            ).order_by(Document.id.asc())
        )
        published_docs = result.scalars().all()

    logger.info(f"[图谱构建] 找到 {len(published_docs)} 篇已发布文档")

    results = []
    success_count = 0
    failure_count = 0

    for i, doc in enumerate(published_docs):
        logger.info(
            f"[图谱构建] [{i+1}/{len(published_docs)}] "
            f"处理文档: doc_id={doc.id}, title='{doc.title[:60] if doc.title else ''}'"
        )

        # 获取文档内容
        content = doc.content
        if not content and doc.content_id:
            # 尝试从 MongoDB 加载
            try:
                from apps.document.services.document_content_service import DocumentContentService
                content = await DocumentContentService.get_content(doc.content_id) or ""
            except Exception as e:
                logger.warning(f"[图谱构建] 无法加载MongoDB内容: doc_id={doc.id}, error={e}")

        if not content:
            logger.warning(f"[图谱构建] 文档无内容，跳过: doc_id={doc.id}")
            results.append({"doc_id": doc.id, "success": False, "error": "无内容"})
            failure_count += 1
            continue

        stats = await build_knowledge_graph_for_document(
            doc_id=doc.id,
            title=doc.title or f"文档{doc.id}",
            content=content,
            model=model,
            chunk_size=chunk_size,
            clear_before_build=True,
        )

        results.append(stats)
        if stats.get("success"):
            success_count += 1
        else:
            failure_count += 1

    # 清理无引用实体：全量重建后，任何不再被 DocumentChunk 引用的
    # KnowledgeEntity 都是历史遗留（旧版本构建产生、名称含代码块/整句等脏数据），
    # 一并删除，避免前端「关联实体 / 推理路径」里混入垃圾节点。
    pruned_entities = await _prune_unreferenced_entities()

    summary = {
        "total_docs": len(published_docs),
        "success_count": success_count,
        "failure_count": failure_count,
        "pruned_entities": pruned_entities,
        "results": results,
    }

    logger.info(
        f"[图谱构建] ==================== 全量重建完成 ====================\n"
        f"[图谱构建] 总数={summary['total_docs']}, "
        f"成功={summary['success_count']}, 失败={summary['failure_count']}, "
        f"清理无引用实体={pruned_entities}"
    )

    return summary


# ============================================================
# 图谱清理
# ============================================================

async def _prune_unreferenced_entities() -> int:
    """删除不再被任何 DocumentChunk 引用的 KnowledgeEntity 节点。

    返回删除的节点数量。旧版本的实体名未做清洗（可能是一整段 XML/代码/句子），
    重建只覆盖当前有内容的文档，这些历史节点会一直残留在图里。
    """
    try:
        driver = await _get_neo4j_driver()
        async with driver.session() as session:
            result = await session.run(
                """
                MATCH (e:KnowledgeEntity)
                WHERE NOT (e)<-[:MENTIONS]-()
                WITH collect(e) AS stale
                FOREACH (n IN stale | DETACH DELETE n)
                RETURN size(stale) AS pruned
                """
            )
            record = await result.single()
            pruned = record["pruned"] if record else 0
        if pruned:
            logger.info(f"[图谱构建] 清理无引用实体: {pruned} 个")
        return pruned
    except Exception as exc:
        logger.warning(f"[图谱构建] 清理无引用实体失败（不影响构建）: {exc}")
        return 0


# ============================================================
# 图谱删除（更新版 - 支持 KnowledgeDocument/DocumentChunk/KnowledgeEntity）
# ============================================================

async def delete_document_graph(doc_id: int) -> Dict[str, Any]:
    """删除指定文档在Neo4j中的所有图谱数据。

    删除 KnowledgeDocument 节点及其关联的 DocumentChunk 和关系，
    同时清理 MENTIONS 和 RELATED_TO 关系。

    Args:
        doc_id: 文档ID。

    Returns:
        Dict: 包含 deleted_nodes 和 deleted_relationships。
    """
    logger.info(f"[图谱构建] 删除文档图谱: doc_id={doc_id}")
    driver = await _get_neo4j_driver()

    async with driver.session() as session:
        # 方案：使用 DETACH DELETE 删除 KnowledgeDocument 及其关联关系
        result = await session.run(
            """
            MATCH (doc:KnowledgeDocument {docId: $doc_id})
            OPTIONAL MATCH (doc)-[r1]-(c:DocumentChunk)
            OPTIONAL MATCH (c)-[r2]-(e:KnowledgeEntity)
            DETACH DELETE doc, c, r1, r2
            RETURN count(DISTINCT doc) + count(DISTINCT c) AS deleted_nodes,
                   count(DISTINCT r1) + count(DISTINCT r2) AS deleted_rels
            """,
            doc_id=doc_id,
        )

        record = await result.single()
        deleted_nodes = record["deleted_nodes"] if record else 0
        deleted_rels = record["deleted_rels"] if record else 0

        logger.info(
            f"[图谱构建] 文档图谱已删除: doc_id={doc_id}, "
            f"节点={deleted_nodes}, 关系={deleted_rels}"
        )

        return {
            "deleted_nodes": deleted_nodes,
            "deleted_relationships": deleted_rels,
        }


# ============================================================
# 图谱统计
# ============================================================

async def get_graph_stats() -> Dict[str, Any]:
    """获取Neo4j知识图谱的详细统计信息。

    Returns:
        Dict: 包含各种节点和关系计数的字典。
    """
    driver = await _get_neo4j_driver()
    stats = {}

    async with driver.session() as session:
        # 总节点数
        node_result = await session.run("MATCH (n) RETURN count(n) as count")
        stats["node_count"] = (await node_result.single())["count"]

        # 总关系数
        rel_result = await session.run("MATCH ()-[r]->() RETURN count(r) as count")
        stats["relationship_count"] = (await rel_result.single())["count"]

        # 各类型节点数
        for label in ["KnowledgeDocument", "DocumentChunk", "KnowledgeEntity", "Entity", "Concept"]:
            try:
                r = await session.run(f"MATCH (n:{label}) RETURN count(n) as count")
                count = (await r.single())["count"]
                if count > 0:
                    stats[f"{label}_count"] = count
            except Exception:
                pass

        # 各类型关系数
        for rel_type in ["HAS_CHUNK", "MENTIONS", "RELATED_TO", "DEPENDS_ON", "USES", "CONFIGURES", "HAS_PART"]:
            try:
                r = await session.run(
                    f"MATCH ()-[r:{rel_type}]->() RETURN count(r) as count"
                )
                count = (await r.single())["count"]
                if count > 0:
                    stats[f"{rel_type}_count"] = count
            except Exception:
                pass

    logger.info(
        f"[图谱构建] 图谱统计: "
        f"总节点={stats['node_count']}, 总关系={stats['relationship_count']}"
    )
    for k, v in stats.items():
        if k not in ("node_count", "relationship_count"):
            logger.info(f"[图谱构建]   {k}={v}")

    return stats
