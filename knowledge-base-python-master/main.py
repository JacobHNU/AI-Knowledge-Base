"""企业知识库系统 - Python后端主入口。

基于FastAPI框架的统一后端服务，使用模块化APIRouter架构。
与Java Spring Boot项目的所有控制器端点一一对应。
"""

# ────────────────────────────────────────────────────────────────
# macOS Python 3.8+ 默认使用 spawn 而非 fork 启动子进程。
# spawn 要求子进程重新导入整个 main 模块，这会级联触发所有
# router/schema/model/service 的 import 以及数据库连接池初始化，
# 不仅极慢而且可能在 CI/CD 等受限环境中失败。
# 在 Python 3.13+ / macOS 上 fork 已被移除，回退为 spawn。
# ────────────────────────────────────────────────────────────────
import multiprocessing
import platform
import sys

def _configure_multiprocessing() -> None:
    """Try to set 'fork' as the multiprocessing start method.

    Python 3.13+ on macOS has removed fork support entirely.
    Falls back gracefully to spawn on unsupported platforms.
    """
    if sys.platform != "darwin":
        # On Linux, fork is preferred and well-supported
        try:
            multiprocessing.set_start_method("fork", force=True)
        except (RuntimeError, ValueError):
            multiprocessing.set_start_method("spawn", force=True)
        return

    # macOS: only try fork on Python < 3.13
    py_version = sys.version_info[:2]
    if py_version < (3, 13):
        try:
            multiprocessing.set_start_method("fork", force=True)
        except (RuntimeError, ValueError):
            multiprocessing.set_start_method("spawn", force=True)
    else:
        # Python 3.13+ macOS: fork is unavailable, spawn is the only option
        pass  # spawn is already the default

_configure_multiprocessing()

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.openapi.docs import get_swagger_ui_html
from loguru import logger

from config import settings
from common.exceptions import (
    BusinessException,
    UnauthorizedException,
    ForbiddenException,
    global_exception_handler,
    business_exception_handler,
    validation_exception_handler,
)
from common.database import db_manager
from common.redis import RedisManager
from common.mongo import MongoManager
from common.rabbitmq import rabbitmq_manager, review_notification_queue_name
from common.json_response import LongSafeJSONResponse
from apps.gateway.middleware import setup_gateway


async def _migrate_ai_tables():
    """AI 模块 DDL 迁移：补全与 Java 实体对齐的列。

    kb_ai_conversation 新增: system_prompt, tokens_used, status, deleted
    kb_ai_message 新增:      deleted

    仅当列不存在时执行 ALTER TABLE ADD COLUMN，幂等安全。
    """
    from sqlalchemy import text

    async with db_manager.get_ai_session() as session:
        # Conversation 表迁移
        conv_cols = [
            ("system_prompt", "TEXT DEFAULT NULL COMMENT '系统提示词'"),
            ("tokens_used", "INT NOT NULL DEFAULT 0 COMMENT '累计Token消耗量'"),
            ("status", "INT NOT NULL DEFAULT 0 COMMENT '状态：0=进行中，1=已结束'"),
            ("deleted", "INT NOT NULL DEFAULT 0 COMMENT '逻辑删除：0=正常，1=已删除'"),
        ]
        for col_name, col_def in conv_cols:
            try:
                await session.execute(
                    text(f"ALTER TABLE kb_ai_conversation ADD COLUMN {col_name} {col_def}")
                )
                logger.info(f"[AI DDL] kb_ai_conversation.{col_name} 已添加")
            except Exception as e:
                if "Duplicate column" in str(e) or "already exists" in str(e):
                    logger.debug(f"[AI DDL] kb_ai_conversation.{col_name} 已存在，跳过")
                else:
                    logger.warning(f"[AI DDL] kb_ai_conversation.{col_name} 添加失败: {e}")

        # Message 表迁移
        msg_cols = [
            ("deleted", "INT NOT NULL DEFAULT 0 COMMENT '逻辑删除：0=正常，1=已删除'"),
        ]
        for col_name, col_def in msg_cols:
            try:
                await session.execute(
                    text(f"ALTER TABLE kb_ai_message ADD COLUMN {col_name} {col_def}")
                )
                logger.info(f"[AI DDL] kb_ai_message.{col_name} 已添加")
            except Exception as e:
                if "Duplicate column" in str(e) or "already exists" in str(e):
                    logger.debug(f"[AI DDL] kb_ai_message.{col_name} 已存在，跳过")
                else:
                    logger.warning(f"[AI DDL] kb_ai_message.{col_name} 添加失败: {e}")

        await session.commit()
        logger.info("[AI DDL] AI 表迁移完成")


async def _ensure_file_category_table():
    """文件分类表 DDL 保障：确保 kb_file.tb_category 存在。

    对应 Java ``com.knowledge.base.file.entity.Category``（``@TableName("tb_category")``）。
    该表在两端的建表脚本中均缺失，此处以 ``CREATE TABLE IF NOT EXISTS`` 幂等创建，
    保证文件分类功能开箱可用；已存在时不做任何修改。
    """
    from sqlalchemy import text

    ddl = """
    CREATE TABLE IF NOT EXISTS `tb_category` (
      `id` BIGINT NOT NULL COMMENT '分类ID',
      `name` VARCHAR(100) NOT NULL COMMENT '分类名称',
      `parent_id` BIGINT NOT NULL DEFAULT 0 COMMENT '父分类ID，0=顶级分类',
      `level` INT NOT NULL DEFAULT 1 COMMENT '分类层级',
      `sort_order` INT NOT NULL DEFAULT 0 COMMENT '排序序号',
      `icon` VARCHAR(255) DEFAULT NULL COMMENT '分类图标',
      `description` VARCHAR(500) DEFAULT NULL COMMENT '分类描述',
      `status` TINYINT NOT NULL DEFAULT 1 COMMENT '状态：0=禁用，1=启用',
      `deleted` TINYINT NOT NULL DEFAULT 0 COMMENT '逻辑删除：0=正常，1=已删除',
      `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
      `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
      `create_by` BIGINT DEFAULT NULL COMMENT '创建人ID',
      `update_by` BIGINT DEFAULT NULL COMMENT '更新人ID',
      PRIMARY KEY (`id`),
      KEY `idx_parent_id` (`parent_id`),
      KEY `idx_status` (`status`),
      KEY `idx_deleted` (`deleted`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='文件分类'
    """
    try:
        async with db_manager.get_session("file") as session:
            await session.execute(text(ddl))
            await session.commit()
        logger.info("[文件分类 DDL] kb_file.tb_category 已就绪")
    except Exception as e:
        logger.warning(f"[文件分类 DDL] 创建 tb_category 失败（非致命）: {e}")


async def _migrate_file_media_columns():
    """为 kb_file 表补齐音视频扩展列（HLS 转码 / 缩略图）。

    对应 Java 的 ``sql/alter_tb_file_media.sql``（Java 加在 tb_file 上，
    本项目的文件模块使用 kb_file，故在此对 kb_file 补齐同名列）：
    duration / resolution / bitrate / transcode_status / hls_path / thumbnail_path。

    采用「逐列 ALTER + 忽略 Duplicate column」的幂等方式，重复启动安全。
    """
    from sqlalchemy import text

    columns = [
        ("duration", "INT DEFAULT NULL COMMENT '时长(秒)'"),
        ("resolution", "VARCHAR(50) DEFAULT NULL COMMENT '分辨率，如 1920x1080'"),
        ("bitrate", "INT DEFAULT NULL COMMENT '码率(kbps)'"),
        ("transcode_status", "VARCHAR(20) DEFAULT NULL COMMENT '转码状态：PENDING/PROCESSING/DONE/FAILED'"),
        ("hls_path", "VARCHAR(500) DEFAULT NULL COMMENT 'HLS播放列表目录路径'"),
        ("thumbnail_path", "VARCHAR(500) DEFAULT NULL COMMENT '缩略图路径'"),
    ]
    try:
        async with db_manager.get_session("file") as session:
            for col_name, col_def in columns:
                try:
                    await session.execute(
                        text(f"ALTER TABLE kb_file ADD COLUMN {col_name} {col_def}")
                    )
                    logger.info(f"[文件媒体 DDL] kb_file.{col_name} 已添加")
                except Exception as e:
                    if "Duplicate column" in str(e) or "already exists" in str(e):
                        logger.debug(f"[文件媒体 DDL] kb_file.{col_name} 已存在，跳过")
                    else:
                        logger.warning(f"[文件媒体 DDL] kb_file.{col_name} 添加失败: {e}")
            # 转码状态索引（加速前端轮询）
            try:
                await session.execute(
                    text("CREATE INDEX idx_transcode_status ON kb_file(transcode_status)")
                )
                logger.info("[文件媒体 DDL] idx_transcode_status 已创建")
            except Exception as e:
                if "Duplicate key name" in str(e) or "already exists" in str(e):
                    logger.debug("[文件媒体 DDL] idx_transcode_status 已存在，跳过")
                else:
                    logger.warning(f"[文件媒体 DDL] 索引创建失败: {e}")
            await session.commit()
        logger.info("[文件媒体 DDL] kb_file 媒体列迁移完成")
    except Exception as e:
        logger.warning(f"[文件媒体 DDL] 迁移失败（非致命）: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理 - 启动和关闭事件。

    Args:
        app: FastAPI应用实例。

    Yields:
        None: 在启动后yield，在关闭前恢复执行以释放资源。
    """
    logger.info(f"Starting {settings.app_name} v0.1.0")
    logger.info(f"Environment: {settings.app_env}")
    logger.info(f"MySQL: {settings.mysql_host}:{settings.mysql_port}")
    logger.info(f"Redis: {settings.redis_host}:{settings.redis_port}")
    logger.info(f"RabbitMQ: {settings.rabbitmq_host}:{settings.rabbitmq_port}")

    # 启动校验 — 生产环境下关键 Secret 缺失时抛出 RuntimeError 阻止启动
    settings.validate_on_startup()

    # ── AI 模块 DDL 迁移：添加 Java 对齐的额外列 ──────────────────
    try:
        await _migrate_ai_tables()
    except Exception as e:
        logger.warning(f"[AI DDL] Migration failed (non-fatal): {e}")

    # ── 文件分类表 DDL 保障：kb_file.tb_category ────────────────
    await _ensure_file_category_table()

    # ── 文件媒体列 DDL 迁移：HLS 转码 / 缩略图 ──────────────────
    await _migrate_file_media_columns()

    # ── RabbitMQ 连接 + 消费者启动 ──────────────────────────────
    try:
        await rabbitmq_manager.connect()
        from apps.foundation.mq.review_notification_listener import review_notification_listener
        await rabbitmq_manager.consume(
            queue_name=review_notification_queue_name(),
            callback=review_notification_listener.on_message,
            consumer_tag="review-notification-consumer",
        )
        logger.info("[RabbitMQ] Review notification consumer started")
    except Exception as e:
        logger.warning(f"[RabbitMQ] Connect/consume failed (notifications will use sync fallback): {e}")

    # ── 转码消息消费者（对应 Java TranscodeConsumer）─────────────
    from apps.file.mq.transcode import transcode_mq
    if not await transcode_mq.start():
        logger.warning("[转码MQ] 未启动，转码任务将回退为进程内后台执行")

    # ── 操作日志消费者（对应 Java OperationLogMQListener）─────────
    from apps.foundation.mq.operation_log_mq import operation_log_mq
    if not await operation_log_mq.start():
        logger.warning("[操作日志MQ] 未启动，操作日志将回退为直写数据库")

    # ── 定时任务调度器（对应 Java @Scheduled）───────────────────────
    from apps.scheduler import build_scheduler
    scheduler = build_scheduler()
    await scheduler.start()

    yield
    logger.info("Shutting down...")
    await scheduler.stop()
    await transcode_mq.stop()
    await operation_log_mq.stop()
    await rabbitmq_manager.close()
    await db_manager.close_all()
    await RedisManager.close()
    await MongoManager.close()


app = FastAPI(
    title="企业知识库系统",
    description="Enterprise Knowledge Base System - Python Backend",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
    default_response_class=LongSafeJSONResponse,
)

# Setup gateway middleware (CORS, auth, logging)
setup_gateway(app)

# Register exception handlers
app.add_exception_handler(BusinessException, business_exception_handler)
app.add_exception_handler(UnauthorizedException, business_exception_handler)
app.add_exception_handler(ForbiddenException, business_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)
# Note: validation_exception_handler requires proper FastAPI setup
# which is done automatically for RequestValidationError


# ============================================================
# Swagger UI at /doc.html (matches Knife4j)
# ============================================================
@app.get("/doc.html", include_in_schema=False)
async def custom_swagger_ui():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="企业知识库系统 - API文档",
    )


# ============================================================
# Health check
# ============================================================
@app.get("/health", include_in_schema=False)
async def health_check():
    return {"status": "UP", "service": settings.app_name}


# ============================================================
# Register routers
# ============================================================

# Phase 3: User Auth
# Java 网关将 /api/auth/** 路由到 kb-user-auth 服务（StripPrefix=2）
# 需要在两个前缀下注册以兼容所有前端调用方式
from apps.user_auth.routers import auth_router, user_router, role_router, permission_router, team_router
app.include_router(auth_router, prefix="/api/auth", tags=["认证管理"])
app.include_router(user_router, prefix="/api/users", tags=["用户管理"])
app.include_router(user_router, prefix="/api/auth/users", tags=["用户管理"], include_in_schema=False)
app.include_router(role_router, prefix="/api/roles", tags=["角色管理"])
app.include_router(role_router, prefix="/api/auth/roles", tags=["角色管理"], include_in_schema=False)
app.include_router(permission_router, prefix="/api/permissions", tags=["权限管理"])
app.include_router(permission_router, prefix="/api/auth/permissions", tags=["权限管理"], include_in_schema=False)
app.include_router(team_router, prefix="/api/teams", tags=["团队管理"])
app.include_router(team_router, prefix="/api/auth/teams", tags=["团队管理"], include_in_schema=False)

# Phase 4: Foundation
from apps.foundation.routers import (
    notification_router, notification_template_router, system_config_router, dict_router,
    settings_router, operation_log_router,
)
from apps.foundation.websocket.ws_router import notification_websocket_endpoint, _sockjs_info
app.include_router(notification_router, prefix="/api/notifications", tags=["通知管理"])
app.include_router(notification_template_router, prefix="/api/notifications", tags=["通知模板"])
app.include_router(settings_router, prefix="/api/config/settings", tags=["系统设置"])
app.include_router(system_config_router, prefix="/api/config", tags=["系统配置"])
app.include_router(dict_router, prefix="/api/dicts", tags=["数据字典"])
app.include_router(operation_log_router, prefix="/api/logs", tags=["操作日志"])

# WebSocket 端点 - 对应 Java /ws/notification (STOMP/SockJS)
from apps.foundation.websocket.sockjs_handler import sockjs_http_transport, sockjs_websocket_handler

# HTTP GET /ws/notification/info - SockJS 握手信息（前端 SockJS 首次请求）
app.add_api_route("/ws/notification/info", _sockjs_info, methods=["GET"], include_in_schema=False)

# HTTP /ws/notification/{server}/{session}/{transport} - SockJS HTTP 传输
# (xhr_streaming / eventsource / xhr 等)
app.add_api_route(
    "/ws/notification/{server_id}/{session_id}/{transport}",
    sockjs_http_transport,
    methods=["GET", "POST"],
    include_in_schema=False,
)

# WebSocket /ws/notification/{server}/{session}/websocket - SockJS WebSocket 传输
app.add_api_websocket_route(
    "/ws/notification/{server_id}/{session_id}/websocket",
    sockjs_websocket_handler,
)

# WebSocket /ws/notification - SockJS 基础路径 + 原生 WebSocket 兼容
app.add_api_websocket_route("/ws/notification", notification_websocket_endpoint)

# Phase 5: File
from apps.file.routers import file_router, file_category_router
app.include_router(file_router, prefix="/api/files", tags=["文件管理"])
app.include_router(file_router, prefix="/api/file/files", tags=["文件管理"], include_in_schema=False)
app.include_router(file_category_router, prefix="/api/file/categories", tags=["文件分类"])

# Phase 6: Document
from apps.document.routers import (
    document_router, category_router, tag_router, comment_router,
    review_router, version_router, share_router, favorite_router,
    file_management_router, access_router,
)
app.include_router(document_router, prefix="/api/document", tags=["文档管理"])
app.include_router(category_router, prefix="/api/document/config/categories", tags=["分类管理"])
app.include_router(tag_router, prefix="/api/document/config/tags", tags=["标签管理"])
app.include_router(comment_router, prefix="/api/document/comments", tags=["评论管理"])
app.include_router(review_router, prefix="/api/document/documents/reviews", tags=["审阅管理"])
app.include_router(review_router, prefix="/api/document/review", tags=["审阅管理(公开)"])
app.include_router(version_router, prefix="/api/document/documents/versions", tags=["版本管理"])
app.include_router(share_router, prefix="/api/document/documents/share", tags=["分享管理"])
app.include_router(share_router, prefix="/api/document/share", tags=["公开分享"])
app.include_router(favorite_router, prefix="/api/document/favorites", tags=["收藏管理"])
app.include_router(favorite_router, prefix="/api/document/favorite", tags=["收藏管理(公开)"])
app.include_router(file_management_router, prefix="/api/document", tags=["文件管理"])
app.include_router(access_router, prefix="/api/document", tags=["访问记录"])

# Phase 7: Search
from apps.search.routers import search_router
app.include_router(search_router, prefix="/api/search", tags=["搜索"])

# Phase 8: Statistics
from apps.statistics.routers import statistics_router
app.include_router(statistics_router, prefix="/api/statistics", tags=["统计分析"])

# Phase 9: Graph
from apps.graph.routers import graph_router
app.include_router(graph_router, prefix="/api/graph", tags=["知识图谱"])

# Phase 10: AI
from apps.ai.routers import ai_chat_router, ai_conversation_router, ai_writing_router, ai_document_router, ai_feedback_router, ai_suggestion_router
app.include_router(ai_chat_router, prefix="/api/ai", tags=["AI智能助手"])
app.include_router(ai_conversation_router, prefix="/api/ai/conversations", tags=["AI对话"])
app.include_router(ai_writing_router, prefix="/api/ai/writing", tags=["AI写作"])
app.include_router(ai_document_router, prefix="/api/ai", tags=["AI文档处理"])
app.include_router(ai_feedback_router, prefix="/api/ai", tags=["AI反馈"])
app.include_router(ai_suggestion_router, prefix="/api/ai", tags=["AI建议"])

from apps.ai.rag.routers import rag_chat_router, rag_search_router, rag_reindex_router
app.include_router(rag_chat_router, prefix="/api/ai/rag", tags=["RAG检索增强"])
app.include_router(rag_search_router, prefix="/api/ai/rag/search", tags=["RAG搜索"])
app.include_router(rag_reindex_router, prefix="/api/ai/rag/reindex", tags=["RAG重建索引"])

from apps.ai.kag.routers import kag_chat_router, kag_reindex_router
app.include_router(kag_chat_router, prefix="/api/ai/kag", tags=["KAG知识增强"])
app.include_router(kag_reindex_router, prefix="/api/ai/kag/reindex", tags=["KAG重建"])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=settings.app_port,
        reload=settings.app_debug,
        log_level="info",
    )
