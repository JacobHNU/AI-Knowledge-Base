"""
应用常量定义 - 系统中所有固定不变的值集中管理。

─────────────────────────────────────────────────────────────
模块定位：
  本模块统一定义企业知识库系统中所有魔法数字、魔法字符串和
  配置常量的引用，避免硬编码散落在业务代码各处。

Java 对标关系：
  | Python 组件    | Java 组件                        | 说明              |
  |----------------|----------------------------------|-------------------|
  | Constants 类   | Constants.java (接口或 final 类)  | 全局常量           |

设计原则：
  1. 单一来源：所有常量在一处定义，修改时无需搜索全局
  2. 语义化命名：常量名直接表达其用途，如 TOKEN_CACHE_PREFIX = "token:"
  3. 分组管理：相关常量放在一起，用注释分隔区域
  4. 便于重构：当 Redis key 前缀等需要变更时，只需修改此处

常量分类：
  ┌─────────────────────────────────────┐
  │ 字符编码 & 分页配置                  │
  │ - UTF8, DEFAULT_PAGE_SIZE, ...      │
  ├─────────────────────────────────────┤
  │ HTTP 协议 & 认证相关                 │
  │ - TOKEN_HEADER, TOKEN_PREFIX        │
  ├─────────────────────────────────────┤
  │ Redis 缓存 Key 前缀                  │
  │ - TOKEN_CACHE_PREFIX, USER_CACHE_.. │
  ├─────────────────────────────────────┤
  │ 系统默认值                           │
  │ - DEFAULT_PASSWORD, SUPER_ADMIN_ID  │
  └─────────────────────────────────────┘
─────────────────────────────────────────────────────────────
"""


class Constants:
    """
    应用全局常量类。

    所有常量均为类属性，不实例化此类。
    在 Java 中此类通常设计为 public static final class 或接口。

    使用方式：
      from common.constants import Constants
      cache_key = f"{Constants.USER_CACHE_PREFIX}{user_id}"
    """

    # ── 通用编码与分页配置 ──
    UTF8 = "UTF-8"
    """字符编码：UTF-8，Java/Spring 默认编码，保证中文字符正确处理"""

    DEFAULT_PAGE_SIZE = 10
    """默认分页大小：当请求未指定 page_size 时使用"""

    MAX_PAGE_SIZE = 100
    """最大分页大小：防止单次查询过多数据导致内存溢出或响应超时"""

    # ── HTTP 协议相关 ──
    TOKEN_HEADER = "Authorization"
    """HTTP 请求头字段名：用于携带认证令牌"""

    TOKEN_PREFIX = "Bearer "
    """Authorization 头中令牌的前缀，与 JWT 标准一致"""

    # ── Redis 缓存 Key 前缀 ──
    # 使用冒号(:)作为分隔符是 Redis 社区的约定，有助于：
    # 1. 可视化工具中按层级展示 Key
    # 2. 使用 SCAN 命令的 MATCH 模式批量操作
    # 3. 配合 Redis Cluster 的 hash tag 机制
    TOKEN_CACHE_PREFIX = "token:"
    """Redis Key 前缀：用户登录令牌缓存，格式 token:{userId}"""

    USER_CACHE_PREFIX = "user:"
    """Redis Key 前缀：用户信息缓存，格式 user:{userId}"""

    DOC_CACHE_PREFIX = "doc:"
    """Redis Key 前缀：文档元数据缓存，格式 doc:{docId}"""

    CATEGORY_CACHE_PREFIX = "category:"
    """Redis Key 前缀：类目信息缓存，格式 category:{categoryId}"""

    TAG_CACHE_PREFIX = "tag:"
    """Redis Key 前缀：标签信息缓存，格式 tag:{tagId}"""

    PERMISSION_CACHE_PREFIX = "permission:"
    """Redis Key 前缀：用户权限缓存，格式 permission:{userId}"""

    LOCK_PREFIX = "lock:"
    """Redis Key 前缀：分布式锁，格式 lock:{resource}:{id}"""

    # ── 系统默认值 ──
    DEFAULT_PASSWORD = "123456"
    """系统默认密码：新创建用户或重置密码时的初始密码。
       安全注意：生产环境应强制用户在首次登录时修改密码！"""

    SUPER_ADMIN_ID = 1000000000000000001
    """超级管理员用户 ID：系统内置的最高权限用户。
       此 ID 在系统初始化时写入，具有所有模块的完全访问权限。
       格式为 19 位雪花算法 ID。"""

    SYSTEM_USER_ID = 0
    """系统用户 ID：表示系统自动执行的操作（如定时任务、数据迁移）。
       与 MySQL 中 create_by/update_by 字段的 NULL 语义对应。"""
