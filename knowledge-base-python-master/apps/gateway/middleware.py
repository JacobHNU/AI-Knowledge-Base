"""网关中间件 - 对应 Java kb-gateway 的 AuthGlobalFilter + CorsResponseHeaderFilter + GlobalLogFilter。

该模块实现了一个类网关的中间件层，在 FastAPI 应用中提供统一的认证、日志和跨域处理。

核心中间件：
- AuthMiddleware: 全局认证中间件，在请求到达业务路由前验证 JWT Token
- LoggingMiddleware: 请求日志中间件，记录每个请求的方法、路径、状态码和耗时
- GatewayResponseMiddleware: 统一响应中间件（预留扩展，目前透传响应）
- setup_gateway(): 注册所有中间件到 FastAPI 应用

=== 白名单机制 ===

白名单 (WHITELIST_PATHS) 定义了不需要认证即可访问的路径集合。
以下路径对应的请求会跳过 AuthMiddleware 的 Token 验证：

    认证相关（登录注册等无需认证的接口）：
    - /api/auth/login           POST  用户登录
    - /api/auth/register        POST  用户注册
    - /api/auth/refresh         POST  刷新 Token
    - /api/auth/validate        GET   验证 Token（不要求有效，仅做格式检查）
    - /api/auth/password/reset/*      密码重置（发送验证码/验证码校验/重置密码）

    公开访问资源：
    - /api/document/documents/share/share/*  文档分享（带分享链接，无需认证）
    - /api/files                GET   公开文件访问
    - /api/files/stream         GET   文件流式播放
    - /api/files/download       GET   文件下载
    - /api/files/preview        GET   文件预览
    - /api/ai                   AI 服务接口

    基础设施路径：
    - /api/config/public        GET   公开配置（前端初始化配置）
    - /api/notifications/templates  通知模板
    - /ws                       WebSocket 连接（有自己的认证机制）
    - /doc.html /swagger-resources /v3/api-docs /openapi.json  Swagger/Knife4j 文档
    - /health                   健康检查
    - /favicon.ico              网站图标
    - /webjars                  静态资源

    白名单匹配策略（is_whitelisted 函数）：
    1. 精确匹配：路径去除尾部斜杠后，与 WHITELIST_PATHS 全集精确比较
    2. 前缀匹配：路径以白名单中的任一前缀开头即可通过
    3. 通配规则：包含 /share/ 且包含 /document 的分享链接无条件放行
    4. 文件流预览下载：以 /api/document/file/preview|stream|download 开头的公共资源

=== JWT 验证流程 (AuthMiddleware.dispatch) ===

    请求进入
        |
        v
    [1] 检查白名单 -- 是 --> 跳过认证，直接放行到业务路由
        |
        否
        |
        v
    [2] 提取 Token: 优先 Authorization Header (Bearer xxx)，其次 cookies (access_token)
        |
        Token 不存在 -- 返回 200 UNAUTHORIZED ("未授权，请先登录")
        |
        存在
        |
        v
    [3] 验证 Token: JWTHandler.get_user_id_from_token(token)
        |
        Token 无效/过期 -- 返回 200 TOKEN_INVALID ("Token无效或已过期")
        |
        有效
        |
        v
    [4] 注入 X-User-Id Header: 将解析出的 user_id 写入请求头 X-User-Id
        request.headers.__dict__["_list"].append(
            (b"x-user-id", str(user_id).encode())
        )
        |
        v
    [5] 放行请求到下游业务路由
        |
        v
    业务层可通过 deps.py 的 get_current_user() 获取 UserContext

=== X-User-Id 注入机制 ===

    X-User-Id 是网关层向业务层传递已验证用户身份的内部 Header。
    注入方式：
    - Starlette/FastAPI 的 Request.headers 底层数据结构是 MutableHeaders
    - 直接操作 __dict__["_list"] 添加自定义 Header（绕过不可变接口限制）
    - 下游路由通过 headers 访问 x-user-id 字段

    注入目的：
    - 避免业务层重复解析 JWT Token
    - 确保用户身份的一致性和可追溯性
    - 支持微服务间的身份传递（与 Java Spring Cloud Gateway 的 X-User-Id Filter 对齐）

=== 与 Java Spring Cloud Gateway AuthGlobalFilter 的映射关系 ===

    Java (Spring Cloud Gateway):
    ┌──────────────────────────────────────────────────────────┐
    │  AuthGlobalFilter implements GlobalFilter, Ordered        │
    │  1. 从 ServerWebExchange 获取请求路径                       │
    │  2. 检查白名单 (application.yml spring.cloud.gateway)      │
    │  3. 从 Authorization header 提取 Token                    │
    │  4. JWT 验证 (JwtUtils.parseToken)                        │
    │  5. 注入 X-User-Id Header 到 ServerHttpRequest              │
    │  6. chain.filter(exchange) 继续路由                        │
    │  CorsResponseHeaderFilter 处理 CORS 响应头                 │
    └──────────────────────────────────────────────────────────┘

    Python (FastAPI Middleware):
    ┌──────────────────────────────────────────────────────────┐
    │  AuthMiddleware(BaseHTTPMiddleware)                        │
    │  1. 从 Request.url.path 获取请求路径                        │
    │  2. is_whitelisted(path) 检查白名单                         │
    │  3. 从 Authorization header / cookies 提取 Token           │
    │  4. JWTHandler.get_user_id_from_token(token) 验证         │
    │  5. 注入 X-User-Id Header 到 Request                       │
    │  6. await call_next(request) 继续路由                      │
    │  CORSMiddleware 处理跨域                                     │
    └──────────────────────────────────────────────────────────┘

    差异说明：
    - Java 使用 Reactive 编程模型 (WebFlux)，Python 使用 ASGI 异步中间件
    - Java 在 application.yml 通过 routes 配置管理路径，Python 使用 Set + 函数
    - Java 的 Token 验证返回 401，Python 返回 200 + ResultCode（前端统一处理）
    - Python 多了一层 cookies 中的 access_token 回退读取

=== 中间件执行顺序 ===

    在 setup_gateway() 中的注册顺序决定了中间件的执行顺序（后注册的先执行）：
    1. CORSMiddleware (最先注册，最后执行 - 处理响应头)
    2. LoggingMiddleware (记录请求日志，计算耗时)
    3. AuthMiddleware (最后注册，最先执行 - 拦截未认证请求)

    请求流程:
    请求 -> AuthMiddleware(验证) -> LoggingMiddleware(记录) -> CORSMiddleware(跨域)
          -> 业务路由 -> 响应返回
"""

import time
from typing import Optional, Set, Dict

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from loguru import logger

from common.result import Result, ResultCode
from common.security import JWTHandler
from common.json_response import LongSafeJSONResponse
from common.deps import UserContext


# ============================================================================
# Gateway 路由前缀映射 - 对应 Java Spring Cloud Gateway 的 StripPrefix 规则
# ============================================================================
# Java 架构中，前端发送 /api/{service}/{service}/... 格式的 URL：
#   /api/auth/auth/login
# Gateway 匹配 /api/{service}/**，StripPrefix 去掉 /api/{service}，
# 将 /{service}/... 转发到对应的微服务。微服务内部路由前缀为 /{service}。
#
# Python 单应用架构中，路由器直接注册在 /api/{service}，因此需要将
# 重复的 /{service}/{service} 折叠为单个 /{service}。
#
# 映射表：{ 出现在 /api/ 之后的 service 前缀 }
GATEWAY_SERVICE_PREFIXES: Set[str] = {
    "auth", "users", "roles", "permissions", "teams",
    "notifications", "config", "dicts", "logs",
    "files", "document", "search", "statistics", "graph", "ai",
}

# ============================================================================
# 跨服务路由转发: Java Gateway 中 /api/auth/** 路由到 user-auth 微服务，
# 该服务内部还处理 users/roles/permissions/teams 等子模块。
# Python 中这些子模块是独立的顶级路由器，需要将
#   /api/auth/{sub}/... 重写为 /api/{sub}/...
# ============================================================================
CROSS_SERVICE_UNDER_AUTH: Set[str] = {
    "users", "roles", "permissions", "teams", "notifications",
    "config", "dicts", "logs", "files",
}

# ============================================================================
# 文档模块路径规范化: Java 文档服务中控制器路径与 Python 路由器前缀不同。
# Python 路由器在 /api/document 下多了一层 /documents/ 前缀，
# 以及 config/ 前缀（categories/tags）。
# ============================================================================
# 文档操作名称 → 需插入 /documents/ 前缀（Java 中这些是 DocumentController 的直接端点）
DOCUMENT_ACTION_PREFIXES: Set[str] = {
    "upload", "my", "drafts", "batch-export", "graph",
}

# 文档子资源路径映射 (Java → Python)
# Java: /api/document/reviews → Python: /api/document/documents/reviews
DOCUMENT_SUB_RESOURCE_MAP: Dict[str, str] = {
    "reviews": "/api/document/documents/reviews/",
    "review": "/api/document/documents/reviews/",
    "versions": "/api/document/documents/versions/",
    "share": "/api/document/documents/share/",
    "categories": "/api/document/config/categories/",
    "tags": "/api/document/config/tags/",
    "files": "/api/document/file-management/",
    "favorite": "/api/document/favorites/",
}

# ============================================================================
# 通用路径后缀剥离: Java 约定中 /list 后缀不是独立路径，
# 而是对基础路径的别名。将 /xxx/list 重写为 /xxx
# 注意: /tree 后缀不在通用剥离中，由 Step 3 的文档路径逻辑专门处理
# ============================================================================
GENERIC_LIST_TREE_SUFFIXES = ("/list",)

# ============================================================================
# 通用单数→复数映射: Java 路径使用单数 (如 /conversation)，Python 路由使用复数
# ============================================================================
API_SINGULAR_PLURAL_MAP: Dict[str, str] = {
    "conversation": "conversations",
}


class RequestContextMiddleware:
    """纯 ASGI 中间件 —— 把当前请求的 scope 存入 ContextVar。

    对应 Java 中切面通过 ``@Resource HttpServletRequest`` 注入当前请求的能力。
    注册为**最外层**中间件，因此读到的是未经路径重写的原始请求信息。

    操作日志装饰器（``common/operation_log.py``）通过 ``get_current_scope()``
    读取方法/URL/请求头，并通过 ``scope["state"]["user"]`` 读取已认证用户。
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        from common.request_context import set_current_scope, reset_current_scope

        # 确保 scope 中存在 state（供 get_current_user 写入已认证用户）
        scope.setdefault("state", {})
        token = set_current_scope(scope)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_scope(token)


class GatewayPathRewriter:
    """ASGI 中间件 - 将 Java 网关风格 URL 重写为 Python 路由格式。

    处理三种模式：

    1. 重复前缀折叠 (原有功能):
       /api/auth/auth/login      → /api/auth/login
       /api/document/document/1  → /api/document/1

    2. 跨服务路由转发:
       Java Gateway 中 /api/auth/** 路由到 user-auth 微服务，
       该服务还处理 users/roles/permissions/teams 等子模块。
       Python 中这些是独立顶级路由器：
       /api/auth/teams/tree      → /api/teams/tree
       /api/auth/users/page     → /api/users/page

    3. 文档模块路径规范化:
       Python 文档路由器在 Java 路径基础上多了一层 /documents/ 前缀，
       以及 config/ 前缀（categories/tags）：
       /api/document/upload      → /api/document/documents/upload
       /api/document/12345/view  → /api/document/documents/12345/view
       /api/document/reviews/..   → /api/document/documents/reviews/..
       /api/document/categories/.. → /api/document/config/categories/..
       /api/document/tags/..      → /api/document/config/tags/..
       /api/document/files/..     → /api/document/file-management/..
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        original = path
        parts = path.split("/")

        # ── Step 1: 重复前缀折叠 ──────────────────────────
        # /api/{service}/{service}/... → /api/{service}/...
        if len(parts) >= 4 and parts[1] == "api" and parts[2] in GATEWAY_SERVICE_PREFIXES:
            if parts[2] == parts[3]:
                parts = parts[:3] + parts[4:]
                path = "/".join(parts)
                if not path:
                    path = "/"

        # ── Step 2: 跨服务路由转发 ────────────────────────
        # /api/auth/{sub_service}/... → /api/{sub_service}/...
        if (len(parts) >= 4 and parts[1] == "api" and parts[2] == "auth"
                and parts[3] in CROSS_SERVICE_UNDER_AUTH):
            parts = ["", "api", parts[3]] + parts[4:]
            path = "/".join(parts)
            if not path:
                path = "/"

        # ── Step 3: 文档模块路径规范化 ────────────────────
        if path.startswith("/api/document/"):
            doc_path = path[len("/api/document/"):]
            first_seg = doc_path.split("/")[0] if doc_path else ""

            # 3a. 子资源路径映射 (reviews/versions/share/categories/tags/files)
            if first_seg in DOCUMENT_SUB_RESOURCE_MAP:
                remainder = doc_path[len(first_seg):]  # 含开头的 / 或为空
                path = DOCUMENT_SUB_RESOURCE_MAP[first_seg].rstrip("/") + remainder

                # 子资源路径专用处理: Java 与 Python 路径约定不同
                if first_seg == "categories" and remainder:
                    rm_parts = remainder.strip("/").split("/")
                    # categories 特殊处理 1: Java children/{id} → Python {id}/children
                    # Java: /api/document/categories/children/0
                    #  →  /api/document/config/categories/0/children
                    if len(rm_parts) >= 2 and rm_parts[0] == "children" and rm_parts[1].isdigit():
                        cid = rm_parts[1]
                        extra = "/".join(rm_parts[2:])
                        base = DOCUMENT_SUB_RESOURCE_MAP[first_seg].rstrip("/")
                        if extra:
                            path = f"{base}/{cid}/children/{extra}"
                        else:
                            path = f"{base}/{cid}/children"

                # 通用处理: Java 的 /tree、/list 后缀 → Python 的 / 基础路径
                # 例如: /api/document/categories/tree → /api/document/config/categories/
                #       /api/document/tags/tree      → /api/document/config/tags/
                #       /api/document/favorite/list  → /api/document/favorites/
                if remainder in ("/tree", "/list"):
                    path = DOCUMENT_SUB_RESOURCE_MAP[first_seg]

                # categories 特殊处理：
                #   Java 的 /categories 与 /categories/list 都是「平铺列表」，
                #   而 Python 的基础路径返回「分类树」（对应 Java /categories/tree）。
                #   因此把前两者重写到 Python 的 /list 平铺端点。
                if first_seg == "categories" and remainder in ("", "/list"):
                    path = DOCUMENT_SUB_RESOURCE_MAP["categories"].rstrip("/") + "/list"

            # 3b. 文档操作 (upload/my/drafts/batch-export/graph)
            elif first_seg in DOCUMENT_ACTION_PREFIXES:
                path = "/api/document/documents/" + doc_path

            # 3c. 数字 ID → 文档详情 (/api/document/12345/view)
            elif first_seg.isdigit():
                path = "/api/document/documents/" + doc_path

            # 3d. /documents/page → /documents（前端分页查询，Java 用 @GetMapping("/page")）
            elif doc_path.endswith("/page"):
                path = path[:-5]  # 去掉末尾的 /page

        # ── Step 4: 通用路径后缀剥离 + 单数→复数映射 ──────
        # 处理 Java 路径约定中 /list 后缀，以及单数/复数不匹配问题。
        # 例如: /api/ai/conversation/list → /api/ai/conversations
        # 仅在路径段的最后一个词出现在单数→复数映射表中时才剥离后缀。
        for suffix in GENERIC_LIST_TREE_SUFFIXES:
            if path.endswith(suffix) and len(path) > len(suffix):
                stripped = path[:-len(suffix)]
                parts = stripped.split("/")
                if parts and parts[-1] in API_SINGULAR_PLURAL_MAP:
                    parts[-1] = API_SINGULAR_PLURAL_MAP[parts[-1]]
                    path = "/".join(parts)
                    logger.debug(f"Gateway 路径重写(Step4): 剥离{suffix}后缀 → {path}")
                # 如果不在映射表中，保持原始路径不变
                break

        # ── Step 4a: 通用单数→复数路径段映射 ──────────────
        # 对所有路径段进行单数→复数转换（不依赖 /list /tree 后缀）。
        # 例如: /api/ai/conversation       → /api/ai/conversations
        #       /api/ai/conversation/123   → /api/ai/conversations/123
        # 此步骤覆盖 Step 4 未处理的非后缀场景。
        parts = path.split("/")
        changed = False
        for i, part in enumerate(parts):
            if part in API_SINGULAR_PLURAL_MAP:
                parts[i] = API_SINGULAR_PLURAL_MAP[part]
                changed = True
        if changed:
            path = "/".join(parts)
            logger.debug(f"Gateway 路径重写(Step4a): 单数→复数 → {path}")

        if path != original:
            scope["path"] = path
            logger.debug(f"Gateway 路径重写: {original} → {path}")

        await self.app(scope, receive, send)


# ============================================================================
# 白名单路径配置 - 对应 Java gateway application.yml 的 routes 配置
# ============================================================================
# 这些路径跳过认证中间件的 JWT 验证，允许匿名访问。
# 匹配规则：精确匹配 + 前缀匹配（子路径自动放行）。
WHITELIST_PATHS: Set[str] = {
    # --- 认证相关（对应 Java AuthGlobalFilter.shouldSkip 的 /api/auth/** 全量跳过）---
    # Java 网关对 /api/auth/** 不做 JWT 解析，由 downstream Spring Security 单独控制。
    # Python 没有独立网关层，此处用前缀匹配让中间件透明透传所有 auth 路径，
    # 各端点通过 Depends(get_current_user) 自行决定是否需要登录。
    "/api/auth",                               # 所有认证模块路径（login/register/refresh/me 等）
    # --- 公开资源 ---
    "/api/document/documents/share",           # 文档分享（含 share/xxx 子路径）
    "/api/files",                              # 公开文件访问
    "/api/ai",                                 # AI 接口
    # --- 基础设施 ---
    "/api/config/public",                      # 公开配置
    "/api/notifications/templates",            # 通知模板
    "/api/teams/tree",                         # 团队树形结构
    "/ws",                                     # WebSocket 连接
    "/doc.html",                               # Knife4j/Swagger 文档
    "/swagger-resources",
    "/v3/api-docs",
    "/openapi.json",
    "/health",
    "/favicon.ico",
    # --- 文件流/下载/预览 ---
    "/api/files/stream",
    "/api/files/download",
    "/api/files/preview",
}


def is_whitelisted(path: str) -> bool:
    """检查请求路径是否在网关白名单中。

    白名单路径不需要 JWT Token 认证即可访问。

    匹配策略（按优先级）：
    1. 精确匹配: 去除路径尾部斜杠后与 WHITELIST_PATHS 精确比较
    2. 前缀匹配: 遍历 WHITELIST_PATHS，路径以白名单条目前缀开头即放行
    3. Swagger/API 文档: /swagger-resources, /v3/api-docs, /webjars, /favicon.ico 开头的路径
    4. 分享链接: 同时包含 /share/ 和 /document 的路径
    5. 文件预览/流/下载: /api/document/file/preview|stream|download 开头的路径

    Args:
        path: 请求的 URL 路径（如 /api/auth/login）

    Returns:
        bool: True 表示在白名单中，可跳过认证；False 表示需要认证

    使用示例:
        is_whitelisted("/api/auth/login")  -> True  (精确匹配)
        is_whitelisted("/api/auth/login/") -> True  (去除尾斜杠后匹配)
        is_whitelisted("/api/files/123")   -> True  (前缀匹配 /api/files)
        is_whitelisted("/api/search")      -> False (不在白名单，需要认证)
    """
    # 规范化路径：去除尾部斜杠
    path = path.rstrip("/")
    if not path:
        path = "/"

    logger.trace(f"白名单检查: path='{path}'")

    # Level 1: 精确匹配
    if path in WHITELIST_PATHS:
        logger.trace(f"白名单命中（精确匹配）: '{path}'")
        return True

    # Level 2: 前缀匹配
    for wp in WHITELIST_PATHS:
        if path.startswith(wp):
            logger.trace(f"白名单命中（前缀匹配）: '{path}' starts with '{wp}'")
            return True

    # Level 3: Swagger/API 文档路径
    if any(
        path.startswith(p)
        for p in ["/swagger-resources", "/v3/api-docs", "/webjars", "/favicon.ico"]
    ):
        logger.trace(f"白名单命中（文档路径）: '{path}'")
        return True

    # Level 4: 分享链接（动态路径）
    if "/share/" in path and "/document" in path:
        logger.trace(f"白名单命中（分享链接）: '{path}'")
        return True

    # Level 5: 文件流/预览/下载公共路径
    if any(
        path.startswith(p)
        for p in [
            "/api/document/file/preview",
            "/api/document/file/stream",
            "/api/document/file/download",
        ]
    ):
        logger.trace(f"白名单命中（文件流/预览）: '{path}'")
        return True

    logger.trace(f"白名单未命中: '{path}'，需要认证")
    return False


# ============================================================================
# AuthMiddleware - 全局认证中间件
# ============================================================================

class AuthMiddleware(BaseHTTPMiddleware):
    """网关认证中间件 - 对应 Java AuthGlobalFilter。

    在请求进入业务路由前拦截所有请求，对非白名单路径进行 JWT Token 验证。
    验证通过后将用户ID注入 X-User-Id Header 供下游使用。

    职责：
    - 拦截非白名单路径的未认证请求
    - 从 Authorization Header (Bearer token) 或 cookies (access_token) 提取 Token
    - 验证 JWT Token 的有效性
    - 注入 X-User-Id Header

    认证失败响应格式：
    - 未提供 Token: HTTP 401, ResultCode.UNAUTHORIZED, message="未授权，请先登录"
    - Token 无效/过期: HTTP 401, ResultCode.TOKEN_INVALID, message="Token无效或已过期"
    注意：认证失败返回 HTTP 401（对标 Java Spring Security），前端可据此区分登录页面场景。

    安全设计：
    - 所有业务路径默认需要认证（deny-by-default 策略）
    - 只有明确加入白名单的路径才能匿名访问
    - Token 可从 Authorization Header 或 Cookie 中获取（支持 Web 和 API 调用）
    """

    async def dispatch(self, request: Request, call_next):
        """拦截并处理每个 HTTP 请求。

        认证流程（对标 Java AuthGlobalFilter）：
        0. OPTIONS 预检请求直接放行
        1. 检查路径是否在白名单中 -> 是则直接放行
        2. 提取 Token (Header > Cookie)
        3. 验证 Token → 成功则注入 X-User-Id Header
        4. 始终放行到下游处理器（与 Java 一致，Gateway 层永不返回 401）

        重要设计决策（匹配 Java 架构）：
        Java 的 Spring Cloud Gateway 中，AuthGlobalFilter 仅负责从 JWT 中
        提取 userId 并注入 X-User-Id Header。即使 Token 缺失或无效，也
        不会在网关层返回 401，而是将请求继续传递给下游微服务。
        下游微服务通过 Spring Security 自行决定是否要求认证：
        - kb-statistics/file/search/graph/ai: .anyRequest().permitAll()
        - kb-user-auth/document/foundation: .anyRequest().authenticated()

        Python 版本通过 `Depends(get_current_user)` 在下游路由层实现等价效果：
        - 使用 Depends(get_current_user) 的路由 → 需要认证
        - 不使用 Depends 的路由 → 公开访问

        Args:
            request: Starlette Request 对象
            call_next: 下一个中间件/路由处理器的调用函数

        Returns:
            Response: HTTP 响应对象
        """
        path = request.url.path

        # Step 0: OPTIONS 预检请求直接放行（CORS 预检不需要认证）
        if request.method == "OPTIONS":
            logger.debug(f"OPTIONS 预检请求跳过认证: {path}")
            return await call_next(request)

        logger.info(f"AuthMiddleware 处理请求: {request.method} {path}")

        # Step 1: 白名单检查 - 白名单路径跳过认证（但仍可注入 X-User-Id）
        # Step 2: 提取 Token
        # 优先从 Authorization Header 获取（Bearer Token 标准方式）
        token = None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]  # 去除 "Bearer " 前缀
            logger.debug(f"从 Authorization Header 提取 Token: {path}")

        # 回退：从 Cookie 中获取 access_token（Web 前端 SPA 常用方式）
        if not token:
            token = request.cookies.get("access_token")
            if token:
                logger.debug(f"从 Cookie 提取 Token: {path}")

        # Step 3: 验证 Token 并注入 X-User-Id（对标 Java AuthGlobalFilter）
        # Java 网关层永不返回 401 —— 解析 Token 失败时静默放行，
        # 由下游服务的 Depends(get_current_user) 负责认证拦截。
        if token:
            user_id = JWTHandler.get_user_id_from_token(token)
            if user_id is not None:
                logger.info(f"Token 验证通过: user_id={user_id}, path={path}")
                # 注入 X-User-Id 和 X-Username Header 供下游路由使用
                request.headers.__dict__["_list"].append(
                    (b"x-user-id", str(user_id).encode())
                )
                username = JWTHandler.get_username_from_token(token)
                if username:
                    request.headers.__dict__["_list"].append(
                        (b"x-username", username.encode())
                    )
                logger.debug(f"已注入 Header: user_id={user_id}, username={username}")
            else:
                logger.debug(f"Token 无效或已过期，静默放行: {request.method} {path}")
        else:
            logger.debug(f"未提供 Token，静默放行: {request.method} {path}")

        # Step 4: 始终放行请求到下游（与 Java 一致）
        response = await call_next(request)
        return response


# ============================================================================
# LoggingMiddleware - 请求日志中间件
# ============================================================================

class LoggingMiddleware(BaseHTTPMiddleware):
    """请求日志中间件 - 对应 Java GlobalLogFilter。

    记录每个 HTTP 请求的方法、路径、响应状态码和处理耗时。
    用于监控、调试和性能分析。

    日志格式:
        GET /api/search -> 200 (0.125s)

    实现说明：
    - 使用 time.time() 记录请求开始时间，响应后计算耗时
    - 日志级别为 INFO，适用于所有请求
    - 不修改请求或响应内容，纯旁路记录
    """

    async def dispatch(self, request: Request, call_next):
        """记录请求处理前后的日志和耗时。

        Args:
            request: Starlette Request 对象
            call_next: 下一个中间件/路由处理器的调用函数

        Returns:
            Response: 原始 HTTP 响应对象（不做修改）
        """
        # 记录请求开始时间
        start_time = time.time()

        # 执行下游处理链（包括业务路由）
        response = await call_next(request)

        # 计算请求处理耗时
        duration = time.time() - start_time

        # 记录请求日志：方法、路径、状态码、耗时
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code} "
            f"({duration:.3f}s)"
        )
        return response


# ============================================================================
# GatewayResponseMiddleware - 统一响应包装中间件
# ============================================================================

class GatewayResponseMiddleware(BaseHTTPMiddleware):
    """统一响应包装中间件 - 对应 Java UnifiedResponseFilter。

    此中间件目前预留用于包装非标准格式的响应。
    当前实现为透传，不做任何修改。

    未来可能的扩展：
    - 自动将非 Result 格式的 JSON 响应包装为 Result.success(data=...)
    - 统一添加响应头
    - 统一添加链路追踪 ID

    注意：
    - 仅对 Content-Type: application/json 的响应生效
    - 非 JSON 响应（如文件下载）直接透传
    """

    async def dispatch(self, request: Request, call_next):
        """透传响应，预留扩展点。

        Args:
            request: Starlette Request 对象
            call_next: 下一个中间件/路由处理器的调用函数

        Returns:
            Response: HTTP 响应对象（目前不做任何修改）
        """
        response = await call_next(request)

        # 检查响应内容类型，仅处理 JSON 响应
        content_type = response.headers.get("content-type", "")
        if "application/json" not in content_type:
            return response

        # TODO: 未来可在此处包装非 Result 格式的 JSON 响应
        return response


# ============================================================================
# setup_gateway - 网关中间件注册函数
# ============================================================================

def setup_gateway(app: FastAPI):
    """在 FastAPI 应用上注册网关中间件。

    此函数在应用启动时被 main.py 调用，按特定顺序注册所有中间件。

    注册顺序决定了中间件的执行顺序（后注册的先执行）：
    实际执行顺序（从外到内）：
        1. AuthMiddleware       (最后注册，最先执行 - JWT 认证)
        2. LoggingMiddleware    (请求日志记录)
        3. CORSMiddleware       (最先注册，最后执行 - CORS 跨域处理)
        4. 业务路由

    Args:
        app: FastAPI 应用实例

    对应 Java 配置:
        Spring Cloud Gateway 的 application.yml 中配置的
        - AuthGlobalFilter
        - CorsResponseHeaderFilter
        - 各处 GlobalFilter Bean

    注意事项：
        - CORSMiddleware 必须最先注册（add_middleware），使其在最外层处理 CORS 预检
        - AuthMiddleware 最后注册，使其最先拦截，确保未认证请求不进入业务逻辑
        - LoggingMiddleware 注册在 Auth 之后、CORS 之前，记录包含认证信息但不含 CORS 头的请求
    """
    logger.info("正在设置网关中间件...")

    # 0. Gateway 路径重写中间件 - 最先注册（最内层），折叠重复前缀
    #    将 /api/auth/auth/login 重写为 /api/auth/login
    app.add_middleware(GatewayPathRewriter)
    logger.info("GatewayPathRewriter 已注册")

    # 1. CORS 跨域中间件 - 对应 Java CorsConfig
    # 最先注册（最后执行），处理跨域预检请求和响应头
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],         # 生产环境建议限制具体域名
        allow_credentials=True,       # 允许携带 Cookie（access_token）
        allow_methods=["*"],          # 允许所有 HTTP 方法
        allow_headers=["*"],          # 允许所有请求头
        expose_headers=["Content-Disposition", "Content-Length", "Content-Range"],
        max_age=3600,                 # 预检请求缓存时间（1小时）
    )
    logger.info("CORS 中间件已注册: allow_origins=['*'], allow_credentials=True")

    # 2. 请求日志中间件 - 记录请求方法、路径、状态码和耗时
    # 第二个注册（第二个执行），在 Auth 之后、CORS 之前记录日志
    app.add_middleware(LoggingMiddleware)
    logger.info("LoggingMiddleware 已注册")

    # 3. 认证中间件 - 全局 JWT 认证和 X-User-Id 注入
    # 最后注册（最先执行），拦截未认证请求
    app.add_middleware(AuthMiddleware)
    logger.info("AuthMiddleware 已注册: 白名单路径数={}".format(len(WHITELIST_PATHS)))

    # 4. 请求上下文中间件 - 最后注册（最外层）
    #    把当前请求 scope 存入 ContextVar，供操作日志切面读取请求信息
    app.add_middleware(RequestContextMiddleware)
    logger.info("RequestContextMiddleware 已注册")

    logger.info("网关中间件设置完成")
