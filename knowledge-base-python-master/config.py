"""Global application configuration using pydantic-settings.

敏感参数（SMTP 密码 / LLM API Key）通过以下方式注入，与 Java Spring Boot
${env.PROPERTY_NAME} 模式一致：

  优先级: 环境变量 > .env 文件 > config.py 默认值

  方式一: 环境变量（Docker / K8s Secrets / CI/CD）
    export QWEN_API_KEY=sk-xxx
    export SMTP_PASSWORD=xxx

  方式二: .env 文件（本地开发，需加入 .gitignore）
    cp .env.example .env
    # 编辑 .env 填入真实值

  方式三: 启动脚本注入
    SMTP_PASSWORD=xxx QWEN_API_KEY=sk-xxx uvicorn main:app

SecretStr 字段在日志/错误信息中自动脱敏（显示为 **********）。
"""
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class Settings(BaseSettings):
    """Global application configuration.

    SecretStr values are automatically stripped of leading/trailing whitespace
    to prevent copy-paste errors from IDEA Run Configuration or .env files.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    @model_validator(mode="after")
    def _strip_secret_whitespace(self) -> "Settings":
        """自动去除 SecretStr 字段的尾随空格。

        IDEA Run Configuration 或 .env 文件中粘贴 API Key 时
        容易带入尾随空格，导致认证失败。此验证器统一去除。
        """
        for name in self.model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr):
                raw = value.get_secret_value()
                stripped = raw.strip()
                if stripped != raw:
                    object.__setattr__(self, name, SecretStr(stripped))
        return self
    # ================================================================
    # Application
    # ================================================================
    app_name: str = "knowledge-base"
    app_env: str = "development"
    app_debug: bool = True
    app_port: int = 8080

    # ================================================================
    # JWT
    # ================================================================
    jwt_secret: str = (
        "knowledge-base-secret-key-for-jwt-token-generation-must-be-long-enough"
    )
    jwt_expiration: int = 7200  # seconds
    jwt_refresh_expiration: int = 604800  # seconds (7 days)
    jwt_issuer: str = "knowledge-base"

    # ================================================================
    # MySQL — 9 数据库（与 Java 架构一致）
    # ================================================================
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = "123456"

    mysql_db_user: str = "kb_user"
    mysql_db_document: str = "kb_document"
    mysql_db_search: str = "kb_search"
    mysql_db_file: str = "kb_file"
    mysql_db_ai: str = "kb_ai"
    mysql_db_statistics: str = "kb_statistics"
    mysql_db_graph: str = "kb_graph"
    mysql_db_foundation: str = "kb_foundation"
    mysql_db_common: str = "kb_common"

    # ================================================================
    # Redis
    # ================================================================
    redis_host: str = "117.72.88.11"
    redis_port: int = 6379
    redis_db: int = 2
    redis_password: Optional[str] = "susan123"

    # ================================================================
    # Elasticsearch
    # ================================================================
    es_host: str = "117.72.88.11"
    es_port: int = 9200
    es_user: str = "elastic"
    es_password: str = "susan123"

    # ================================================================
    # MongoDB
    # ================================================================
    mongo_host: str = "117.72.88.11"
    mongo_port: int = 27017
    mongo_user: Optional[str] = "mongodb"
    mongo_password: Optional[str] = "susan123"
    mongo_db: str = "knowledge_base"

    # ================================================================
    # Neo4j
    # ================================================================
    neo4j_uri: str = "bolt://117.72.88.11:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "susan123"

    # ================================================================
    # S3 / RustFS
    # ================================================================
    s3_endpoint: str = "http://117.72.88.11:9091"
    s3_access_key: str = "IPL4GZeFumv8g9ANj3b7"
    s3_secret_key: str = "IFil9yzO520VLE8f7qoXHgBNkUG4TmWvDrSc1ReQ"
    s3_bucket: str = "knowledge-dev"
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = False
    # 上传后返回的 URL 形态：
    #   True  → 返回稳定的公开直链（http://endpoint/bucket/key），适合 public-read 的 bucket，
    #           这是默认值——预签名 URL 有 1 小时有效期，存库后过期会导致图片/文件打不开。
    #   False → 返回预签名 URL（bucket 为私有、必须临时授权访问时才改这个）
    s3_public_url: bool = True

    # ================================================================
    # 文件上传 — 对应 Java SystemConfigService 中的 file.upload.* 配置
    # ================================================================
    file_upload_max_size_mb: int = 20  # 最大上传文件大小（MB）
    file_upload_allowed_extensions: str = (
        "jpg,jpeg,png,gif,bmp,svg,webp,ico,"
        "mp4,avi,mkv,mov,wmv,flv,"
        "mp3,wav,flac,aac,ogg,wma,"
        "pdf,doc,docx,xls,xlsx,ppt,pptx,"
        "txt,csv,json,xml,yaml,yml,md,html,htm,css,js,ts,py,java,"
        "zip,rar,7z,tar,gz"
    )  # 逗号分隔的允许上传的文件扩展名列表

    # ================================================================
    # FFmpeg / 媒体处理 — 对应 Java FileStorageProperties.ffmpeg
    # 用于视频 HLS 转码（360p/720p）与缩略图生成
    # ================================================================
    ffmpeg_enabled: bool = True
    # 可执行文件路径：可为 PATH 中的命令名（ffmpeg）或绝对路径（/usr/bin/ffmpeg）
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    ffmpeg_hls_segment_time: int = 10   # HLS 分片时长（秒），对应 Java hlsSegmentTime
    ffmpeg_thumbnail_time: int = 5      # 截取缩略图的时间点（秒），对应 Java thumbnailTime
    ffmpeg_timeout_seconds: int = 300   # 单次转码超时（秒），对应 Java 5 分钟超时

    # ================================================================
    # AI / LLM — API Key 必须通过环境变量或 .env 注入
    # ================================================================
    qwen_api_key: SecretStr = SecretStr("")
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    # 模型名与 Java 项目业务配置保持一致（kb_system_config: qwen.model.name=qwen-max）。
    # 注意：DashScope 上不存在 "qwen3-max"，填错会导致 404 Model not exist。
    qwen_model: str = "qwen-max"
    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"

    # ================================================================
    # RAG — 对应 Java RagProperties
    # ================================================================
    rag_embedding_model: str = "text-embedding-v3"
    rag_embedding_dimension: int = 1024
    rag_embedding_batch_size: int = 10          # 批量嵌入大小（Java YAML: 10）
    rag_embedding_cache_enabled: bool = True    # 是否缓存嵌入结果
    rag_embedding_cache_ttl: int = 86400        # 嵌入缓存 TTL（秒），默认 24h

    # ================================================================
    # Email / SMTP — 密码必须通过环境变量或 .env 注入
    # ================================================================
    smtp_host: str = "smtp.163.com"
    smtp_port: int = 465
    smtp_user: SecretStr = SecretStr("")
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""

    # ================================================================
    # Celery
    # ================================================================
    celery_broker_url: str = "redis://:susan123@117.72.88.11:6379/3"
    celery_result_backend: str = "redis://:susan123@117.72.88.11:6379/3"

    # ================================================================
    # CORS
    # ================================================================
    cors_origins: str = "*"

    # ================================================================
    # RabbitMQ
    # ================================================================
    rabbitmq_host: str = "117.72.88.11"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = "admin"
    rabbitmq_password: str = "susan123"
    rabbitmq_vhost: str = "/"

    # Instance identifier for queue isolation (matching Java InstanceIdentifier)
    # Priority: RABBITMQ_INSTANCE_ID env var → hostname → random UUID first 8 chars
    rabbitmq_instance_id: str = "python"

    # ================================================================
    # 属性：构建连接 URL
    # ================================================================

    @property
    def mysql_url_template(self) -> str:
        return f"mysql+asyncmy://{self.mysql_user}:{self.mysql_password}@{self.mysql_host}:{self.mysql_port}/{{db}}?charset=utf8mb4"

    @property
    def redis_url(self) -> str:
        if self.redis_password:
            pw = f":{self.redis_password}@"
        else:
            pw = "@"
        return f"redis://{pw}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def es_url(self) -> str:
        return f"http://{self.es_user}:{self.es_password}@{self.es_host}:{self.es_port}"

    @property
    def mongo_url(self) -> str:
        if self.mongo_user and self.mongo_password:
            return f"mongodb://{self.mongo_user}:{self.mongo_password}@{self.mongo_host}:{self.mongo_port}/"
        return f"mongodb://{self.mongo_host}:{self.mongo_port}/"

    @property
    def rabbitmq_url(self) -> str:
        return f"amqp://{self.rabbitmq_user}:{self.rabbitmq_password}@{self.rabbitmq_host}:{self.rabbitmq_port}/{self.rabbitmq_vhost}"

    @property
    def is_smtp_configured(self) -> bool:
        """SMTP 是否已配置（用户/密码/发件人均非空）。"""
        return bool(
            self.smtp_user.get_secret_value()
            and self.smtp_password.get_secret_value()
            and self.smtp_from
        )

    @property
    def is_qwen_configured(self) -> bool:
        """Qwen / DashScope API Key 是否已配置。"""
        return bool(self.qwen_api_key.get_secret_value())

    @property
    def is_deepseek_configured(self) -> bool:
        """DeepSeek API Key 是否已配置。"""
        return bool(self.deepseek_api_key.get_secret_value())

    @property
    def is_any_llm_configured(self) -> bool:
        """至少有一个 LLM API Key 已配置。"""
        return self.is_qwen_configured or self.is_deepseek_configured

    # ================================================================
    # 启动校验 — 关键缺失时 FastAPI 启动即报错
    # ================================================================

    def validate_on_startup(self) -> None:
        """在应用启动后调用，校验关键配置。

        生产环境下缺少关键 Secret 时抛出 RuntimeError，阻止启动。
        开发环境仅发出警告日志。
        """
        from loguru import logger

        warnings: list[str] = []
        errors: list[str] = []

        # 生产环境：JWT 必须使用非默认密钥
        if self.app_env == "production":
            if "knowledge-base-secret-key" in self.jwt_secret:
                errors.append(
                    "JWT_SECRET 在生产环境不能使用默认值，请设置环境变量 JWT_SECRET"
                )

        # MySQL 密码
        if not self.mysql_password:
            warnings.append("MYSQL_PASSWORD 未设置，数据库连接可能失败")

        # AI / LLM
        if not self.is_any_llm_configured:
            warnings.append(
                "QWEN_API_KEY / DEEPSEEK_API_KEY 均未设置，"
                "AI 对话、RAG 检索、嵌入等功能不可用"
            )

        # SMTP
        if not self.is_smtp_configured:
            warnings.append(
                "SMTP_USER / SMTP_PASSWORD / SMTP_FROM 未完整配置，"
                "邮件发送（注册验证、密码重置）功能不可用"
            )

        if warnings:
            level = "WARNING" if self.app_env == "production" else "INFO"
            for msg in warnings:
                logger.opt(depth=1).log(level, f"[配置校验] {msg}")

        if errors:
            for msg in errors:
                logger.error(f"[配置校验] 致命错误: {msg}")
            raise RuntimeError(
                "配置校验失败，请设置必要的环境变量。"
                "参考 .env.example 了解所需配置。"
            )



# 模块级单例 — 与 Java @ConfigurationProperties 行为一致
settings = Settings()
