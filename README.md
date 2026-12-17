# 企业智能知识库（AI Knowledge Base）

> 一个「文档 + 文件 + 检索 + 知识图谱 + AI」一体化的企业级知识管理平台。
> 前端 Vite + React + TypeScript，后端 FastAPI + Python 3.12，依赖 MySQL / Redis / Elasticsearch / MongoDB / Neo4j / MinIO / RabbitMQ 七类基础服务。

- 版本：`v0.1.0`
- 前端入口：<http://localhost:3002>
- 后端健康检查：<http://127.0.0.1:8080/health>
- API 文档：<http://127.0.0.1:8080/doc.html>
- 默认管理员：`admin` / `<YOUR_PASSWORD>`（首次登录后请立即修改）

---

## 一、核心功能

| 能力 | 说明 |
|------|------|
| 文档管理 | 新建、导入（PDF/DOCX/TXT）、富文本/Markdown 编辑、自动保存、版本历史、草稿、发布、审核、分享 |
| 文件管理 | 上传、在线预览、下载、重命名、复制、删除、分类（基于 MinIO 对象存储） |
| 全文搜索 | 关键词检索（BM25）与混合智能检索（BM25 + 向量语义 + RRF 融合 + LLM 重排） |
| 知识图谱 | 自动抽取实体与关系，力导向图可视化，节点筛选与跳转（基于 Neo4j） |
| AI 助手 | 基于知识库的 RAG 多轮问答，支持 Qwen / DeepSeek 模型切换与流式输出 |
| AI 写作 | 按主题生成、模板套用、扩写、续写，结果可一键插入文档 |
| 协作 | 评论、回复、点赞、收藏、最近访问、分享链接（访客免登录只读）、站内通知 |
| 系统管理 | 用户、角色（6 种）、菜单/按钮/接口三级权限、分类、团队空间、审核、统计、系统配置、操作日志 |

支持的文档状态流转：

```text
新建/导入 ──► 草稿(0) ──提交审核──► 审核中(3) ──通过──► 已发布(1) ──下架──► 已归档(2)
                                     └──驳回──► 草稿/驳回(0)
```

---

## 二、技术架构

### 2.1 系统组成

```mermaid
flowchart TB
    U[浏览器] -->|HTTP / WS| FE["前端 :3002<br/>Vite + React 18 + TS"]
    FE -->|/api 代理| GW["后端 FastAPI :8080"]
    FE -.->|/ws| GW
    GW --> DB[("MySQL 8<br/>9 个 kb_* 库")]
    GW --> R[("Redis<br/>缓存 / Celery Broker")]
    GW --> ES[("Elasticsearch<br/>全文检索")]
    GW --> M[("MongoDB<br/>文档存储")]
    GW --> N[("Neo4j<br/>知识图谱")]
    GW --> O[("MinIO<br/>对象存储")]
    GW --> MQ[("RabbitMQ<br/>消息队列")]
    GW --> AI["LLM API<br/>Qwen / DeepSeek"]
```

### 2.2 技术栈

| 层 | 技术 |
|----|------|
| 前端 | Vite 5、React 18、TypeScript 5、Ant Design 5、React Router 6、Axios、Zustand 4、ECharts / @ant-design/charts、react-markdown、dayjs |
| 后端 | FastAPI、Uvicorn、SQLAlchemy 2（async）、asyncmy、Alembic、Pydantic 2、python-jose（JWT）、passlib/bcrypt、Celery、Loguru |
| 检索与 AI | Elasticsearch 8、LangChain（text-splitters / community / openai）、Qwen / DeepSeek API、text-embedding-v3（RAG） |
| 存储与中间件 | MySQL 8、Redis、MongoDB、Neo4j、MinIO（S3 兼容）、RabbitMQ、WeasyPrint、python-docx、openpyxl |
| 工具链 | `uv`（Python 依赖）、npm（前端依赖）、Docker Compose（基础服务） |

各服务端口（前端 `/api`、`/ws` 由 Vite 代理转发到后端 8080）：

| 服务 | 容器名 | 端口 |
|------|--------|------|
| 前端 | — | 3002 |
| 后端 FastAPI | — | 8080 |
| MySQL | `kb-mysql` | 3306 |
| Redis | `kb-redis` | 6379 |
| Elasticsearch | `kb-es` | 9200 |
| MongoDB | `kb-mongo` | 27017 |
| Neo4j | `kb-neo4j` | 7474 / 7687 |
| MinIO | `kb-minio` | 9000 / 9001 |
| RabbitMQ | `kb-rabbitmq` | 5672 / 15672 |

### 2.3 目录结构

```text
AI-Knowledge-Base/
├── knowledge-base-frontend-master/   # 前端（Vite + React + TS）
│   └── knowledge-base-frontend-master/
│       ├── src/pages/               # 页面（文档、搜索、图谱、AI、admin/ 等）
│       ├── src/components/          # 通用 / 布局 / 业务组件
│       ├── src/services/            # API 封装
│       ├── src/stores/              # Zustand 状态
│       └── vite.config.ts           # 端口 3002、/api 与 /ws 代理
├── knowledge-base-python-master/    # 后端（FastAPI）
│   ├── apps/                        # 业务模块（按领域拆分）
│   ├── common/                      # 公共组件
│   ├── alembic/                     # 数据库迁移
│   ├── config.py / main.py          # 配置与应用入口
│   ├── docker-compose.yml           # 7 个基础服务编排
│   ├── .env.example                 # 环境变量模板
│   └── pyproject.toml               # 依赖定义（uv 管理）
├── knowledge_base_export_*.sql      # MySQL 数据库导出（含初始化数据）
├── 企业知识库使用手册.md             # 面向使用者的完整功能手册
├── 项目启动教程.md                   # Windows 环境启动 / 重启 / 排障指南
└── README.md                        # 本文件
```

---

## 三、快速开始

### 3.1 环境要求

- Docker Desktop（已启动）
- Python 3.12+ 与 [`uv`](https://docs.astral.sh/uv/) 包管理器
- Node.js 18+

验证：

```bash
docker --version
uv --version
node --version
python --version
```

### 3.2 首次启动（冷启动 / 换电脑）

**1. 启动基础服务**（在 `knowledge-base-python-master/` 目录下）：

```bash
cd knowledge-base-python-master
docker compose up -d
docker compose ps
```

7 个容器全部显示 `Up (healthy)` 才算就绪。若 MinIO 镜像拉取失败，可改用替代镜像：

```bash
docker pull bitnamilegacy/minio:latest
docker tag bitnamilegacy/minio:latest minio/minio:latest
docker compose up -d minio
```

**2. 准备环境变量**：复制 `.env.example` 为 `.env`，按本机情况修改数据库、中间件地址与密钥，并填入 `QWEN_API_KEY` / `DEEPSEEK_API_KEY`（AI 功能必需）。

```bash
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
```

**3. 导入数据库**（使用仓库内的 `knowledge_base_export_*.sql`）：

```bash
docker cp ../knowledge_base_export_2026-06-23.sql kb-mysql:/knowledge_base_export.sql
# 随后在 kb-mysql 内用 mysql 客户端 source 导入，或用数据库工具导入
```

**4. 执行数据库迁移**（如导出 SQL 未含表结构）：

```bash
uv run alembic upgrade head
```

**5. 安装依赖并启动后端**：

```bash
uv sync
uv pip install pymupdf        # PDF 解析所需
uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

看到 `Uvicorn running on http://0.0.0.0:8080` 表示启动成功（约 10–20 秒，需初始化 9 个数据库连接、RabbitMQ 消费者与定时任务）。

**6. 启动前端**（新终端）：

```bash
cd knowledge-base-frontend-master/knowledge-base-frontend-master
npm install
npm run dev
```

看到 `Local: http://localhost:3002/` 即成功。

### 3.3 日常启动 / 重启

后端是开发进程，终端关闭即停止；基础服务容器通常保持运行。日常只需重启后端和前端：

```bash
# 后端
cd knowledge-base-python-master
uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload

# 前端（另一个终端）
cd knowledge-base-frontend-master/knowledge-base-frontend-master
npm run dev
```

> 排查问题时后端**不要加** `--reload`，以便看到完整报错。
> Windows PowerShell 详细重启/杀端口步骤见 [项目启动教程.md](项目启动教程.md)。

---

## 四、配置说明

后端通过 `.env` 读取配置，**改完必须重启后端才生效**。关键项：

| 分组 | 配置项 | 说明 |
|------|--------|------|
| 应用 | `APP_ENV` / `APP_PORT` | 运行环境与端口（默认 8080） |
| 认证 | `JWT_SECRET` / `JWT_EXPIRATION` | JWT 密钥与有效期，生产环境务必修改 |
| 数据库 | `MYSQL_HOST` / `MYSQL_PASSWORD` / `MYSQL_DB_*` | MySQL 地址与 9 个库名 |
| 缓存 | `REDIS_HOST` / `REDIS_DB` / `REDIS_PASSWORD` | Redis 及 Celery broker |
| 检索 | `ES_HOST` / `ES_PORT` | Elasticsearch |
| 文档 | `MONGO_HOST` / `MONGO_DB` | MongoDB |
| 图谱 | `NEO4J_URI` / `NEO4J_PASSWORD` | Neo4j |
| 对象存储 | `S3_ENDPOINT` / `S3_ACCESS_KEY` / `S3_SECRET_KEY` / `S3_BUCKET` | MinIO / S3 |
| 消息队列 | `RABBITMQ_HOST` / `RABBITMQ_PASSWORD` | RabbitMQ |
| AI | `QWEN_API_KEY` / `DEEPSEEK_API_KEY` | 聊天与 RAG 向量嵌入（Qwen 必需） |
| 邮件 | `SMTP_HOST` / `SMTP_USER` / `SMTP_PASSWORD` | 注册激活、找回密码依赖 |

前端环境变量（`knowledge-base-frontend-master/knowledge-base-frontend-master/.env`）：

```env
VITE_API_BASE_URL=http://localhost:8080/api
```

> 注意：注册默认走邮箱激活，本地未配置 SMTP 时注册账号会因激活邮件发送失败而被软删除，表现为"注册成功但登录失败"。本地开发可关闭该机制或由管理员直接创建用户，详见使用手册「常见问题」。

---

## 五、常用命令速查

| 目的 | 命令 |
|------|------|
| 启动全部基础服务 | `docker compose up -d` |
| 查看服务健康 | `docker compose ps` / `<http://127.0.0.1:8080/health>` |
| 后端建表迁移 | `uv run alembic upgrade head` |
| 启动后端 | `uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload` |
| 启动前端 | `npm run dev` |
| 前端类型检查 | `npm run type-check` |
| 前端生产构建 | `npm run build` |
| 停止某端口进程（PowerShell） | `Get-NetTCPConnection -LocalPort 8080 -State Listen \| ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }` |

---

## 六、文档索引

| 文档 | 内容 |
|------|------|
| [企业知识库使用手册.md](企业知识库使用手册.md) | 面向使用者：角色权限、文档全流程、搜索、图谱、AI、系统管理、16 类常见问题与路由对照 |
| [项目启动教程.md](项目启动教程.md) | 面向运维/开发：Windows 环境冷启动、前后端重启、配置修改与故障排查 |
| 后端 `knowledge-base-python-master/README.md` | 后端环境准备、依赖安装、配置与 API 访问 |
| 前端 `knowledge-base-frontend-master/README.md` | 前端技术栈、功能特性与项目结构 |

---

## 七、安全提示

- `.env` 已被 Git 忽略，请勿将真实 API Key、数据库密码提交到仓库。
- 使用默认管理员 `admin/<YOUR_PASSWORD>` 登录后请立即修改密码（初始密码以实际部署配置为准）。
- 生产环境请替换 `JWT_SECRET`，并为各中间件设置独立强密码。
- 文档与配置模板中的示例密钥、IP、密码已替换为占位符；后端 `config.py`、`docker-compose.yml` 等源码中仍保留本地开发用的默认值，正式上线前请通过 `.env` 覆盖并轮换相关凭据。
