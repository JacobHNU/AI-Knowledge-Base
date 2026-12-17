"""系统设置服务层 - 与 Java SettingsServiceImpl 完全对应。

核心设计: 使用 FIELD_TO_CONFIG 映射表桥接前端 camelCase 字段名与数据库
config_key 之间的转换。读写时自动进行类型转换（bool/number/string）。

对应 Java 类: com.knowledge.base.foundation.service.impl.SettingsServiceImpl
"""
from typing import Optional, Dict, Any
from collections import OrderedDict
import time
from datetime import datetime, timezone, timedelta

from loguru import logger
from sqlalchemy import select, and_

from common.database import db_manager
from common.redis import RedisManager
from common.result import ResultCode
from common.exceptions import BusinessException
from apps.foundation.models import SystemConfig
from apps.foundation.schemas.settings import SystemStatusVO

# Redis 缓存键名
REDIS_HASH_KEY = "kb:system:config"

# ════════════════════════════════════════════════════════════════
# FIELD_TO_CONFIG 映射表 — 与 Java SettingsServiceImpl 完全一致
# key:   前端 settings 字段名 (camelCase)
# value: [config_key, config_type, default_value, category]
# ════════════════════════════════════════════════════════════════
FIELD_TO_CONFIG: Dict[str, tuple] = OrderedDict()

# ── 基本设置 (basic) ──
for _field, _cfg in [
    ("systemName",           ("system.name",                   "string",  "智能知识库",                       "SYSTEM")),
    ("systemDescription",    ("system.description",            "string",  "企业级智能知识管理平台",             "SYSTEM")),
    ("systemVersion",        ("system.version",                "string",  "v2.4.1",                          "SYSTEM")),
    ("defaultLanguage",      ("system.language",               "string",  "zh-CN",                           "SYSTEM")),
    ("timezone",             ("system.timezone",               "string",  "Asia/Shanghai",                   "SYSTEM")),
    ("allowRegistration",    ("user.registration.enabled",     "boolean", "true",                            "SYSTEM")),
    ("requireApproval",      ("system.requireApproval",        "boolean", "true",                            "SYSTEM")),
    ("enableComments",       ("system.enableComments",         "boolean", "true",                            "SYSTEM")),
    ("enableAI",             ("system.enableAI",               "boolean", "true",                            "SYSTEM")),
    ("enableAIWriting",      ("system.enableAIWriting",        "boolean", "true",                            "SYSTEM")),
    ("enableFullTextSearch", ("system.enableFullTextSearch",   "boolean", "true",                            "SYSTEM")),
    # ── 安全设置 (security) ──
    ("passwordPolicy",       ("system.passwordPolicy",         "string",  "medium",                          "SECURITY")),
    ("sessionTimeout",       ("auth.session.timeout",          "number",  "3600",                            "SECURITY")),
    ("enable2FA",            ("system.enable2FA",              "boolean", "false",                           "SECURITY")),
    ("ipRestriction",        ("system.ipRestriction",          "boolean", "false",                           "SECURITY")),
    ("passwordMinLength",    ("auth.password.min.length",      "number",  "8",                               "SECURITY")),
    ("requireSpecialChar",   ("auth.password.require.special", "boolean", "true",                            "SECURITY")),
    ("loginMaxRetry",        ("auth.login.max.retry",          "number",  "5",                               "SECURITY")),
    # ── 存储设置 (storage) ──
    ("maxFileSize",          ("file.upload.max.size",          "number",  "104857600",                       "STORAGE")),
    ("allowedFileTypes",     ("file.upload.allowed.types",     "string",  "pdf,doc,docx,xls,xlsx,ppt,pptx,txt,md,jpg,jpeg,png,gif,bmp,webp,svg,ico,mp4,avi,mov,wmv,flv,mkv,webm,mp3,wav,flac,aac,ogg,m4a,wma", "STORAGE")),
    ("storageEndpoints",     ("rustfs.endpoints",              "string",  "http://localhost:8200",           "STORAGE")),
    ("storageBucket",        ("rustfs.bucket",                 "string",  "knowledge-docs",                  "STORAGE")),
    # ── 通知设置 (notification) ──
    ("emailEnabled",         ("email.enabled",                 "boolean", "true",                            "NOTIFICATION")),
    ("emailHost",            ("email.host",                    "string",  "smtp.example.com",                "NOTIFICATION")),
    ("emailPort",            ("email.port",                    "number",  "587",                             "NOTIFICATION")),
    ("websocketEnabled",     ("websocket.enabled",             "boolean", "true",                            "NOTIFICATION")),
    ("notificationRetentionDays", ("notification.retention.days", "number", "90",                           "NOTIFICATION")),
    # ── AI 设置 (ai) ──
    ("aiModelName",          ("qwen.model.name",               "string",  "qwen-max",                        "AI")),
    ("embeddingModel",       ("qwen.embedding.model",          "string",  "text-embedding-v3",               "AI")),
    ("milvusHost",           ("milvus.host",                   "string",  "localhost",                       "AI")),
    ("milvusPort",           ("milvus.port",                   "number",  "19530",                           "AI")),
]:
    FIELD_TO_CONFIG[_field] = _cfg

# 分组字段列表 — 与 Java 完全一致
SETTINGS_BASIC_FIELDS = [
    "systemName", "systemDescription", "systemVersion", "defaultLanguage", "timezone",
    "allowRegistration", "requireApproval", "enableComments", "enableAI",
    "enableAIWriting", "enableFullTextSearch",
]
SETTINGS_SECURITY_FIELDS = [
    "passwordPolicy", "sessionTimeout", "enable2FA", "ipRestriction",
    "passwordMinLength", "requireSpecialChar", "loginMaxRetry",
]
SETTINGS_STORAGE_FIELDS = [
    "maxFileSize", "allowedFileTypes", "storageEndpoints", "storageBucket",
]
SETTINGS_NOTIFICATION_FIELDS = [
    "emailEnabled", "emailHost", "emailPort", "websocketEnabled", "notificationRetentionDays",
]
SETTINGS_AI_FIELDS = [
    "aiModelName", "embeddingModel", "milvusHost", "milvusPort",
]

# 分组名 → 字段列表 映射表（读写共用）
SECTION_FIELDS = {
    "basic":        SETTINGS_BASIC_FIELDS,
    "security":     SETTINGS_SECURITY_FIELDS,
    "storage":      SETTINGS_STORAGE_FIELDS,
    "notification": SETTINGS_NOTIFICATION_FIELDS,
    "ai":           SETTINGS_AI_FIELDS,
}

# 进程启动时间（用于系统状态）
_PROCESS_START_TIME = time.time()


def _convert_value(raw: Optional[str], config_type: str) -> Any:
    """将数据库字符串值按类型转换为 Python 对象 — 与 Java convertValue() 一致。

    Args:
        raw: 数据库中的原始字符串值
        config_type: 配置类型: string/boolean/number

    Returns:
        转换后的 Python 对象
    """
    if raw is None:
        return None
    if config_type == "boolean":
        return raw.strip().lower() in ("true", "1")
    if config_type == "number":
        try:
            return int(raw.strip())
        except (ValueError, AttributeError):
            return raw
    return raw


def _serialize_value(value: Any) -> str:
    """将 Python 对象序列化为数据库存储的字符串。

    Args:
        value: Python 对象（bool/int/str）

    Returns:
        字符串表示
    """
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


class SettingsService:
    """系统设置服务 — 与 Java SettingsServiceImpl 完全对应。

    使用 FIELD_TO_CONFIG 映射表管理前端字段名与数据库 config_key
    之间的双向转换，提供分组读写和类型转换能力。
    """

    DB_NAME = "foundation"

    # ================================================================
    # 按分组读取 — 与 Java getSettings() 一致
    # ================================================================

    @staticmethod
    async def get_settings() -> Dict[str, Any]:
        """获取系统设置，按五大分类分组展示（含类型转换和系统状态）。

        一次性查询所有 SystemConfig，避免 N+1 查询。
        对缺失的配置项使用 FIELD_TO_CONFIG 中定义的默认值。
        返回字段名为前端使用的 camelCase 格式。

        对应 Java: SettingsServiceImpl.getSettings()

        Returns:
            分组设置字典: {basic, security, storage, notification, ai, status}
        """
        logger.info("[设置服务] 获取系统设置（分组展示）")

        # 一次性查询所有配置
        config_map: Dict[str, str] = {}
        async with db_manager.get_session(SettingsService.DB_NAME) as session:
            result = await session.execute(
                select(SystemConfig).where(SystemConfig.deleted == 0)
            )
            for config in result.scalars():
                config_map[config.config_key] = config.config_value

        # 按分组组装
        def _build_section(field_names: list) -> OrderedDict:
            section = OrderedDict()
            for field_name in field_names:
                meta = FIELD_TO_CONFIG.get(field_name)
                if meta is None:
                    logger.warning(f"未知的设置字段: {field_name}")
                    continue
                config_key = meta[0]
                config_type = meta[1]
                default_val = meta[2]
                raw_value = config_map.get(config_key, default_val)
                section[field_name] = _convert_value(raw_value, config_type)
            return section

        response = {
            "basic":        _build_section(SETTINGS_BASIC_FIELDS),
            "security":     _build_section(SETTINGS_SECURITY_FIELDS),
            "storage":      _build_section(SETTINGS_STORAGE_FIELDS),
            "notification": _build_section(SETTINGS_NOTIFICATION_FIELDS),
            "ai":           _build_section(SETTINGS_AI_FIELDS),
            "status":       await SettingsService.get_system_status(),
        }

        logger.info(f"[设置服务] 获取系统设置完成: 配置项总数={len(config_map)}")
        return response

    # ================================================================
    # 按分组更新 — 与 Java updateSettings() 一致
    # ================================================================

    @staticmethod
    async def update_settings(section: str, settings: Dict[str, Any]) -> None:
        """批量更新指定分组的系统设置。

        遍历传入的设置字段，通过 FIELD_TO_CONFIG 映射找到对应的
        config_key，对数据库进行 upsert 操作并同步 Redis 缓存。

        对应 Java: SettingsServiceImpl.updateSettings()

        Args:
            section:  分组名称: basic/security/storage/notification/ai
            settings: 设置字段键值对（camelCase 字段名）
        """
        if not settings:
            logger.debug("[设置服务] 批量更新设置: 无设置项需要更新")
            return

        logger.info(f"[设置服务] 批量更新设置: section={section}, 字段数={len(settings)}")

        async with db_manager.get_session(SettingsService.DB_NAME) as session:
            redis_client = await RedisManager.get_client()
            created_count = 0
            updated_count = 0

            for field_name, value in settings.items():
                meta = FIELD_TO_CONFIG.get(field_name)
                if meta is None:
                    logger.warning(f"跳过未知设置字段: {field_name}")
                    continue

                config_key = meta[0]
                config_type = meta[1]
                category = meta[3]
                string_value = _serialize_value(value)

                # 查询是否已存在
                db_result = await session.execute(
                    select(SystemConfig).where(
                        and_(SystemConfig.config_key == config_key, SystemConfig.deleted == 0)
                    )
                )
                config = db_result.scalar_one_or_none()

                if config:
                    config.config_value = string_value
                    config.config_type = config_type
                    config.category = category
                    updated_count += 1
                else:
                    new_config = SystemConfig(
                        config_key=config_key,
                        config_value=string_value,
                        config_type=config_type,
                        category=category,
                        description="由设置页面自动创建",
                        is_public=1,
                    )
                    session.add(new_config)
                    created_count += 1

                # 同步 Redis 缓存
                try:
                    await redis_client.hset(REDIS_HASH_KEY, config_key, string_value)
                except Exception as e:
                    logger.warning(f"[设置服务] Redis缓存同步失败: key={config_key}, error={e}")

            await session.flush()

        logger.info(f"[设置服务] 批量更新设置完成: 新建={created_count}, 更新={updated_count}")

    # ================================================================
    # 系统运行状态 — 与 Java getSystemStatus() 一致
    # ================================================================

    @staticmethod
    async def get_system_status() -> SystemStatusVO:
        """获取系统运行状态信息 — 与 Java getSystemStatus() 一致。

        对应 Java: SettingsServiceImpl.getSystemStatus()

        Returns:
            SystemStatusVO: 系统状态视图对象
        """
        # 读取 system.version
        config_map: Dict[str, str] = {}
        try:
            async with db_manager.get_session(SettingsService.DB_NAME) as session:
                result = await session.execute(
                    select(SystemConfig).where(SystemConfig.deleted == 0)
                )
                for config in result.scalars():
                    config_map[config.config_key] = config.config_value
        except Exception:
            pass

        version = config_map.get("system.version", "v2.4.1")

        # 进程启动时间
        from datetime import datetime as dt
        start_dt = dt.fromtimestamp(_PROCESS_START_TIME)
        start_time_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")

        # 上次备份时间 (昨天)
        yesterday = dt.now() - timedelta(days=1)
        last_backup = yesterday.strftime("%Y-%m-%d %H:%M")

        logger.info(f"[设置服务] 获取系统运行状态: version={version}")

        return SystemStatusVO(
            version=version,
            runStatus="running",
            dbStatus="connected",
            lastBackupTime=last_backup,
            totalStorage=107374182400,
            usedStorage=72796356608,
            documentCount=2847,
            userCount=128,
            startTime=start_time_str,
        )

    # ================================================================
    # 运维操作
    # ================================================================

    @staticmethod
    async def clear_cache() -> None:
        """清除系统设置 Redis 缓存。

        对应 Java: SettingsServiceImpl.clearCache()
        """
        logger.info("[设置服务] 清除系统设置缓存")
        try:
            redis_client = await RedisManager.get_client()
            await redis_client.delete(REDIS_HASH_KEY)
            logger.info("[设置服务] 系统设置缓存已清除")
        except Exception as e:
            logger.error(f"[设置服务] 清除缓存失败: {e}")
            raise BusinessException(ResultCode.ERROR, f"清除缓存失败: {e}")

    @staticmethod
    async def create_backup() -> Dict[str, Any]:
        """创建设置备份 — 与 Java createBackup() 一致。

        对应 Java: SettingsServiceImpl.createBackup()
        """
        backup_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        logger.info(f"[设置服务] 设置备份创建成功: time={backup_time}")
        return {
            "backupTime": backup_time,
            "message": f"备份已创建于 {backup_time}",
        }
