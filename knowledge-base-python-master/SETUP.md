# 企业知识库系统 - Python 后端环境安装与启动文档

## 1. 环境要求

| 组件 | 版本要求 | 说明 |
|------|---------|------|
| Python | >= 3.12 | 推荐 3.13 |
| uv | 最新版 | Python 包管理工具 |
| MySQL | 8.0+ | 9 个数据库（见下方） |
| Redis | 7.2+ | 缓存、Token 黑名单、验证码 |
| Elasticsearch | 8.x | 全文搜索 + 向量检索 |
| MongoDB | 7.0+ | 文档内容、自动保存历史 |
| Neo4j | 5.x | 知识图谱 |
| MinIO / S3 | 任意 | 文件存储 |
| Rust / Cargo | - | `cryptography` 库需要（可选） |

---

## 2. 快速启动（Docker Compose）

项目根目录提供了 `docker-compose.yml`，一键启动所有基础设施：

```bash
# 启动所有基础设施服务
docker compose up -d

# 查看运行状态
docker compose ps
```

启动的服务：

| 服务 | 端口 | 账号/密码 |
|------|------|----------|
| MySQL | 3306 | root / <YOUR_PASSWORD> |
| Redis | 6379 | 无密码 |
| Elasticsearch | 9200 | elastic / elastic123 |
| MongoDB | 27017 | 无认证 |
| Neo4j | 7687 (Bolt), 7474 (HTTP) | neo4j / <YOUR_PASSWORD> |
| MinIO | 9000 (API), 9001 (Console) | rustfs / <YOUR_PASSWORD> |

---

## 3. 数据库初始化

### 3.1 创建 MySQL 数据库

连接 MySQL 后执行（9 个数据库，与 Java 版本一致）：

```sql
CREATE DATABASE IF NOT EXISTS kb_user       DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_document   DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_search     DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_file       DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_ai         DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_statistics DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_graph      DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_foundation DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_common     DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 3.2 执行数据库迁移（Alembic）

```bash
# 生成迁移脚本
uv run alembic revision --autogenerate -m "init"

# 执行迁移
uv run alembic upgrade head
```

### 3.3 Elasticsearch 索引

项目启动后会自动创建索引。也可手动触发：

```bash
curl -X POST http://127.0.0.1:8080/api/search/index/rebuild
```

---

## 4. 环境变量配置

复制 `.env.example` 为 `.env` 并根据实际环境修改：

```bash
cp .env.example .env
```

关键配置项（使用 Docker Compose 无需修改）：

```ini
# 应用
APP_NAME=knowledge-base
APP_ENV=development
APP_DEBUG=true
APP_PORT=8080

# JWT
JWT_SECRET=<CHANGE_ME_TO_LONG_RANDOM_SECRET>
JWT_EXPIRATION=7200          # Access Token 有效期（秒）
JWT_REFRESH_EXPIRATION=604800 # Refresh Token 有效期（秒）

# MySQL（对应 docker-compose 中的 9 个数据库）
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=<YOUR_PASSWORD>

# Redis
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=2

# Elasticsearch
ES_HOST=127.0.0.1
ES_PORT=9200
ES_USER=elastic
ES_PASSWORD=elastic123

# MongoDB
MONGO_HOST=127.0.0.1
MONGO_PORT=27017
MONGO_DB=knowledge_base

# Neo4j
NEO4J_URI=bolt://127.0.0.1:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=<YOUR_PASSWORD>

# S3 / MinIO
S3_ENDPOINT=http://127.0.0.1:9000
S3_ACCESS_KEY=rustfs
S3_SECRET_KEY=<YOUR_PASSWORD>
S3_BUCKET=knowledge-base
S3_REGION=us-east-1
S3_USE_SSL=false

# AI / LLM（按需配置）
QWEN_API_KEY=your-qwen-api-key
QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_MODEL=qwen3-max
DEEPSEEK_API_KEY=your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-chat
EMBEDDING_MODEL=text-embedding-v3
EMBEDDING_DIMENSION=1024

# 邮箱（按需配置）
SMTP_HOST=smtp.163.com
SMTP_PORT=465
SMTP_USER=your-email@163.com
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=noreply@knowledge-base.com
```

---

## 5. Python 环境安装

### 5.1 安装 uv（若未安装）

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# 或使用 pip
pip install uv
```

### 5.2 安装项目依赖

```bash
# 进入项目目录
cd knowledge-base-python

# 创建虚拟环境
uv venv --python 3.13

# 激活虚拟环境
source .venv/bin/activate  # macOS / Linux

# 安装依赖
uv pip install -e .
```

> **注意**：macOS 上如果 `cryptography` 安装失败（需要 Rust），可以使用预编译版本：
>
> ```bash
> uv pip install "cryptography<45"
> uv pip install -e . --no-build-isolation
> ```
>
> 或直接安装 Rust 编译器：
> ```bash
> curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
> ```

---

## 6. 启动项目

### 6.1 开发模式（推荐）

```bash
# 方式一：直接运行
uv run python main.py

# 方式二：使用 uvicorn（支持热重载）
uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

### 6.2 生产模式

```bash
uv run uvicorn main:app \
  --host 0.0.0.0 \
  --port 8080 \
  --workers 4 \
  --log-level info
```

### 6.3 验证启动

```bash
# 健康检查
curl http://127.0.0.1:8080/health
# 返回: {"status":"UP","service":"knowledge-base"}

# API 文档
open http://127.0.0.1:8080/doc.html

# OpenAPI JSON
curl http://127.0.0.1:8080/openapi.json
```

---

## 7. API 端点概览（149 个）

| 模块 | 路径前缀 | 端点数 | 说明 |
|------|---------|--------|------|
| 认证管理 | `/api/auth` | 13 | 登录、注册、Token 刷新、密码重置 |
| 用户管理 | `/api/users` | 12 | 用户 CRUD、角色/权限分配 |
| 角色管理 | `/api/roles` | 7 | 角色 CRUD、权限分配 |
| 权限管理 | `/api/permissions` | 5 | 权限树、CRUD |
| 团队管理 | `/api/teams` | 9 | 团队 CRUD、成员管理、树结构 |
| 通知管理 | `/api/notifications` | 7 | 通知推送、已读/未读 |
| 系统配置 | `/api/config` | 6 | 系统配置 CRUD、公共配置 |
| 系统设置 | `/api/config/settings` | 5 | 设置获取/更新、缓存清理 |
| 数据字典 | `/api/dicts` | 8 | 字典类型 + 字典数据 |
| 操作日志 | `/api/logs` | 4 | 日志分页、统计、清理 |
| 文档管理 | `/api/document/documents` | 16 | 文档 CRUD、发布、归档、收藏 |
| 分类管理 | `/api/document/config/categories` | 6 | 分类 CRUD、树结构 |
| 标签管理 | `/api/document/config/tags` | 6 | 标签 CRUD、热门标签 |
| 评论管理 | `/api/document/comments` | 4 | 评论 CRUD、点赞 |
| 审阅管理 | `/api/document/documents/reviews` | 4 | 提交审阅、批准/驳回 |
| 版本管理 | `/api/document/documents/versions` | 4 | 版本列表、对比、恢复 |
| 分享管理 | `/api/document/documents/share` | 4 | 创建分享、密码验证 |
| 收藏管理 | `/api/document/favorites` | 4 | 添加收藏、列表、移除 |
| 文件管理 | `/api/files` | 9 | 上传、下载、预览、流媒体 |
| 搜索 | `/api/search` | 9 | 全文搜索、热词、历史、索引 |
| 统计分析 | `/api/statistics` | 9 | 概览、趋势、热度、仪表盘 |
| 知识图谱 | `/api/graph` | 10 | 节点查询、路径、社区发现 |
| AI 助手 | `/api/ai` | 17 | 对话、写作、RAG、KAG |

---

## 8. 项目结构

```
knowledge-base-python/
├── main.py                  # FastAPI 应用入口
├── config.py                # pydantic-settings 全局配置
├── pyproject.toml           # 项目元数据 + 依赖
├── .env / .env.example      # 环境变量
├── alembic.ini              # 数据库迁移配置
├── alembic/                 # 数据库迁移脚本
├── docker-compose.yml       # 基础设施服务
├── common/                  # 公共库
│   ├── base_model.py        # SQLAlchemy 基础模型
│   ├── database.py          # 9 数据库引擎/会话管理
│   ├── security.py          # JWT + BCrypt
│   ├── deps.py              # FastAPI 依赖注入
│   ├── redis.py             # Redis 客户端
│   ├── mongo.py             # MongoDB (Motor) 客户端
│   ├── result.py            # 统一响应格式 Result[T]
│   ├── exceptions.py        # 全局异常处理
│   ├── id_generator.py      # Snowflake ID 生成器
│   ├── constants.py         # 公共常量
│   └── enums.py             # 枚举定义
└── apps/
    ├── gateway/             # 网关中间件（Auth、CORS、日志）
    ├── user_auth/           # 用户认证（RBAC）
    ├── foundation/          # 基础服务（通知、配置、字典、WebSocket）
    ├── file/                # 文件管理（S3 存储）
    ├── document/            # 文档管理（最大模块）
    ├── search/              # 搜索（Elasticsearch）
    ├── statistics/          # 统计分析
    ├── graph/               # 知识图谱（Neo4j）
    └── ai/                  # AI 能力
        ├── rag/             # RAG 检索增强生成
        └── kag/             # KAG 知识增强生成
```

---

## 9. 常见问题

### Q: 启动时报 `ModuleNotFoundError: No module named 'elasticsearch'`

```bash
uv pip install "elasticsearch[async]>=8.0"
```

### Q: `cryptography` 安装失败，提示需要 Rust

使用预编译版本：
```bash
uv pip install "cryptography<45"
```

或安装 Rust：
```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

### Q: 启动后接口返回 500，日志显示 MySQL 连接被拒绝

确认 MySQL 已启动且 `.env` 中的配置正确：
```bash
docker compose up -d mysql
mysql -h 127.0.0.1 -P 3306 -u root -p<YOUR_PASSWORD> -e "SHOW DATABASES;"
```

### Q: 登录接口返回 401 "未授权，请先登录"

登录接口在白名单中（无需 Token）。如果仍返回 401，检查 `apps/gateway/middleware.py` 中 `WHITELIST_PATHS` 是否正确。

### Q: 如何查看所有已注册的 API 端点？

```bash
curl -s http://127.0.0.1:8080/openapi.json | python3 -m json.tool | grep '"\/api\/'
```

或访问 Swagger UI：`http://127.0.0.1:8080/doc.html`
