# 企业智能知识库系统本地运行（指南）

企业智能知识库 Python 后端是一套基于 FastAPI 框架的企业级智能知识管理平台。本文介绍如何在本地环境中运行该项目。

## 1. 环境准备

- **Python**：3.12+（推荐 3.13）
- **MySQL**：8.0
- **Redis**：7.2+
- **Elasticsearch**：8.x
- **MongoDB**：7.0
- **Neo4j**：5.x
- **MinIO**：S3 兼容对象存储
- **RabbitMQ**：3.x
- **UV**：Python 包管理器
- **Git**：代码版本管理

### 1.1 安装 Python

**macOS：**

```bash
brew install python@3.13
```

或者访问 https://www.python.org/downloads/ 下载 `.pkg` 安装包。

**Windows：**

访问 https://www.python.org/downloads/ 下载 3.12 或 3.13 版本安装包，安装时**务必勾选 "Add Python to PATH"**。

验证：

```bash
python --version
```

### 1.2 安装 UV

**macOS / Linux：**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Windows：**

访问 https://docs.astral.sh/uv/getting-started/installation/ 下载 Windows 安装包。

安装后**重启终端**，验证：

```bash
uv --version
```

### 1.3 安装 Git

**macOS：**

```bash
brew install git
# 或：已安装 Xcode Command Line Tools 则自带 git
```

**Windows：**

访问 https://git-scm.com/download/win 下载安装。

验证：

```bash
git --version
```

---

## 2. 获取代码

```bash
cd ~
mkdir -p projects && cd projects
git clone <项目Git地址> enterprise-knowledge-base
cd enterprise-knowledge-base/project/knowledge-base-python
```

---

## 3. 安装并启动基础服务

### 3.1 MySQL 8.0

**macOS：**

```bash
brew install mysql@8.0
brew services start mysql@8.0
```

设置 root 密码：

```bash
mysql -uroot -e "ALTER USER 'root'@'localhost' IDENTIFIED BY '<YOUR_PASSWORD>'; FLUSH PRIVILEGES;"
```

**Windows：**

1. 访问 https://dev.mysql.com/downloads/mysql/ 下载 MySQL Installer（选 8.0 版本）
2. 运行安装程序，选择 "Developer Default" 安装类型
3. 安装过程中设置 root 密码为 `<YOUR_PASSWORD>`
4. 安装完成后 MySQL 会作为 Windows 服务自动启动

验证：

```bash
mysql -uroot -p<YOUR_PASSWORD> -e "SELECT VERSION();"
```

### 3.2 Redis

> Windows 原生不支持 Redis，需通过 WSL 或使用 Memurai 替代。推荐使用 WSL。

**macOS：**

```bash
brew install redis
brew services start redis
```

**Windows（WSL）：**

在 WSL 终端中执行：

```bash
sudo apt update
sudo apt install redis-server
sudo service redis-server start
```

**Windows（Memurai，无 WSL 替代方案）：**

访问 https://www.memurai.com/ 下载安装 Memurai（Redis 的 Windows 兼容版），安装后自动作为服务启动。

验证：

```bash
redis-cli PING   # 返回 PONG 表示正常
```

### 3.3 Elasticsearch

**macOS：**

```bash
brew tap elastic/tap
brew install elastic/tap/elasticsearch-full
```

添加单节点配置：

```bash
echo "discovery.type: single-node" >> /opt/homebrew/etc/elasticsearch/elasticsearch.yml
echo "xpack.security.enabled: false" >> /opt/homebrew/etc/elasticsearch/elasticsearch.yml
```

启动：

```bash
brew services start elasticsearch-full
```

**Windows：**

1. 访问 https://www.elastic.co/downloads/elasticsearch 下载 Windows ZIP 包
2. 解压到本地目录（如 `C:\elasticsearch`）
3. 编辑 `config\elasticsearch.yml`，添加：
   ```yaml
   discovery.type: single-node
   xpack.security.enabled: false
   ```
4. 双击 `bin\elasticsearch.bat` 启动，或执行 `bin\elasticsearch-service.bat install` 安装为 Windows 服务后启动

验证（首次启动需稍等 10-20 秒）：

```bash
curl http://localhost:9200
```

### 3.4 MongoDB

**macOS：**

```bash
brew tap mongodb/brew
brew install mongodb-community@7.0
brew services start mongodb-community@7.0
```

**Windows：**

1. 访问 https://www.mongodb.com/try/download/community 下载 MSI 安装包（选 7.0 版本）
2. 运行安装程序，选择 "Complete" 安装，勾选 "Install MongoDB as a Service"
3. 安装完成后 MongoDB 会作为 Windows 服务自动启动

验证：

```bash
mongosh --eval "db.adminCommand('ping')"
```

### 3.5 Neo4j

**macOS：**

```bash
brew install neo4j
neo4j-admin dbms set-initial-password <YOUR_PASSWORD>
brew services start neo4j
```

**Windows：**

1. 访问 https://neo4j.com/download/ 下载 Community Edition ZIP 包
2. 解压到本地目录（如 `C:\neo4j`）
3. 在命令行中进入 `C:\neo4j` 目录，执行：
   ```bash
   bin\neo4j-admin.bat dbms set-initial-password <YOUR_PASSWORD>
   bin\neo4j.bat console
   ```
   或执行 `bin\neo4j.bat windows-service install` 安装为 Windows 服务后启动

验证：

```bash
cypher-shell -u neo4j -p <YOUR_PASSWORD> "RETURN 1;"
```

### 3.6 MinIO

**macOS：**

```bash
brew install minio/stable/minio
mkdir -p ~/minio-data
MINIO_ROOT_USER=rustfs MINIO_ROOT_PASSWORD=<YOUR_PASSWORD> minio server ~/minio-data --console-address ":9001" &
```

**Windows：**

1. 访问 https://min.io/download 下载 Windows 版本（minio.exe）
2. 将 `minio.exe` 放到某个目录（如 `C:\minio\minio.exe`）
3. 创建数据目录：`C:\minio\data`
4. 打开命令行，设置环境变量并启动：
   ```bash
   set MINIO_ROOT_USER=rustfs
   set MINIO_ROOT_PASSWORD=<YOUR_PASSWORD>
   C:\minio\minio.exe server C:\minio\data --console-address ":9001"
   ```

验证：

```bash
curl http://localhost:9000/minio/health/live
```

### 3.7 RabbitMQ

> RabbitMQ 依赖 Erlang，安装时会自动安装 Erlang。

**macOS：**

```bash
brew install rabbitmq
brew services start rabbitmq
```

添加管理员用户：

```bash
rabbitmqctl add_user admin <YOUR_PASSWORD>
rabbitmqctl set_user_tags admin administrator
rabbitmqctl set_permissions -p / admin ".*" ".*" ".*"
```

**Windows：**

1. 访问 https://www.rabbitmq.com/docs/install-windows 下载安装包
2. 先安装 Erlang（https://www.erlang.org/downloads）
3. 再安装 RabbitMQ
4. 以管理员身份打开命令行，进入 RabbitMQ 的 `sbin` 目录（默认 `C:\Program Files\RabbitMQ Server\rabbitmq_server-3.x\sbin`），执行：
   ```bash
   rabbitmq-plugins.bat enable rabbitmq_management
   rabbitmq-service.bat start

   rabbitmqctl.bat add_user admin <YOUR_PASSWORD>
   rabbitmqctl.bat set_user_tags admin administrator
   rabbitmqctl.bat set_permissions -p / admin ".*" ".*" ".*"
   ```

验证：

```bash
rabbitmqctl status
```

---

## 4. 数据库初始化

### 4.1 创建 MySQL 数据库

**macOS / Linux：**

```bash
mysql -uroot -p<YOUR_PASSWORD> <<'SQL'
CREATE DATABASE IF NOT EXISTS kb_user       DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_document   DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_search     DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_file       DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_ai         DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_statistics DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_graph      DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_foundation DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS kb_common     DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
SHOW DATABASES;
SQL
```

**Windows：**

打开 MySQL 命令行客户端（开始菜单搜索 "MySQL Command Line Client"），逐条执行上述 SQL。或者使用 Navicat / DBeaver 等可视化工具，连接 `127.0.0.1:3306`，用户名 `root`，密码 `<YOUR_PASSWORD>`，执行上述 SQL。

看到 9 个 `kb_` 开头的数据库即表示创建成功。

### 4.2 执行数据库迁移（建表）

```bash
uv run alembic upgrade head
```

看到 `Running upgrade ... -> ...` 表示建表成功。

### 4.3 初始化 MinIO 存储桶

1. 浏览器打开 http://127.0.0.1:9001
2. 登录：用户名 `rustfs`，密码 `<YOUR_PASSWORD>`
3. 点击 "Buckets" → "Create Bucket"，名称填写 `knowledge-dev`

> Elasticsearch 索引会在后端首次启动时自动创建，无需手动操作。

---

## 5. 项目配置

### 5.1 创建环境变量文件

```bash
# macOS/Linux
cp .env.example .env

# Windows
copy .env.example .env
```

### 5.2 编辑 .env 文件

用编辑器打开 `.env`，修改以下关键配置。

**必填配置：**

```ini
# ── MySQL ──
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=<YOUR_PASSWORD>

# ── Redis ──
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=2
REDIS_PASSWORD=

# ── Elasticsearch ──
ES_HOST=127.0.0.1
ES_PORT=9200
ES_USER=
ES_PASSWORD=

# ── MongoDB ──
MONGO_HOST=127.0.0.1
MONGO_PORT=27017
MONGO_USER=
MONGO_PASSWORD=
MONGO_DB=knowledge_base

# ── Neo4j ──
NEO4J_URI=bolt://127.0.0.1:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=<YOUR_PASSWORD>

# ── MinIO / S3 ──
S3_ENDPOINT=http://127.0.0.1:9000
S3_ACCESS_KEY=rustfs
S3_SECRET_KEY=<YOUR_PASSWORD>
S3_BUCKET=knowledge-dev
S3_REGION=us-east-1
S3_USE_SSL=false

# ── RabbitMQ ──
RABBITMQ_HOST=127.0.0.1
RABBITMQ_PORT=5672
RABBITMQ_USER=admin
RABBITMQ_PASSWORD=<YOUR_PASSWORD>

# ── Celery ──
CELERY_BROKER_URL=redis://127.0.0.1:6379/3
CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/3
```

**AI 大模型配置（如果使用 AI 功能必须配置）：**

```ini
# ── 通义千问 ──
QWEN_API_KEY=your-qwen-api-key
QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_MODEL=qwen3-max

# ── DeepSeek ──
DEEPSEEK_API_KEY=your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-chat
```

**JWT 密钥配置（生产环境务必修改）：**

```ini
JWT_SECRET_KEY=your-secret-key-change-in-production
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=120
REFRESH_TOKEN_EXPIRE_DAYS=7
```

### 5.3 安装 Python 依赖

```bash
uv sync
uv pip install pymupdf
```

---

## 6. IDEA 配置（PyCharm / IntelliJ IDEA）

在 PyCharm 或 IntelliJ IDEA 中运行项目，需要配置以下关键参数。

### 6.1 打开项目

1. 打开 PyCharm / IntelliJ IDEA（需安装 Python 插件）
2. 点击 `File` → `Open`，选择 `knowledge-base-python` 目录
3. IDEA 会自动检测到 `pyproject.toml`，提示创建虚拟环境

### 6.2 配置 Python 解释器

1. `File` → `Settings` → `Project: knowledge-base-python` → `Python Interpreter`
2. 点击齿轮图标 → `Add` → 选择 `Existing environment`
3. 指向 UV 创建的虚拟环境路径：
   - **macOS**：`/Users/<用户名>/projects/enterprise-knowledge-base/project/knowledge-base-python/.venv/bin/python`
   - **Windows**：`C:\Users\<用户名>\projects\enterprise-knowledge-base\project\knowledge-base-python\.venv\Scripts\python.exe`
   > 也可在终端中执行 `uv run which python` 查看虚拟环境路径。

### 6.3 配置环境变量（关键）

项目通过 `config.py` 读取 `.env` 文件，也可以直接在 IDEA 中配置环境变量。

**方式一：加载 .env 文件（推荐）**

1. `Run` → `Edit Configurations`
2. 在 `Environment variables` 区域点击右侧文件夹图标
3. 点击 `+` → 选择项目根目录下的 `.env` 文件
4. 勾选 `Load .env file`

**方式二：手动添加环境变量**

在 `Environment variables` 中逐条添加：

```
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=<YOUR_PASSWORD>
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=2
ES_HOST=127.0.0.1
ES_PORT=9200
MONGO_HOST=127.0.0.1
MONGO_PORT=27017
MONGO_DB=knowledge_base
NEO4J_URI=bolt://127.0.0.1:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=<YOUR_PASSWORD>
S3_ENDPOINT=http://127.0.0.1:9000
S3_ACCESS_KEY=rustfs
S3_SECRET_KEY=<YOUR_PASSWORD>
S3_BUCKET=knowledge-dev
S3_REGION=us-east-1
S3_USE_SSL=false
RABBITMQ_HOST=127.0.0.1
RABBITMQ_PORT=5672
RABBITMQ_USER=admin
RABBITMQ_PASSWORD=<YOUR_PASSWORD>
CELERY_BROKER_URL=redis://127.0.0.1:6379/3
CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/3
```

> **注意**：如果需要使用 AI 功能，还需添加 `QWEN_API_KEY`、`DEEPSEEK_API_KEY` 等 AI 相关的 Key。生产环境务必修改 `JWT_SECRET_KEY`。

### 6.4 创建运行配置

1. `Run` → `Edit Configurations` → 点击 `+` → `Python`
2. 配置以下参数：

   | 参数 | 值 |
   |------|-----|
   | Name | `knowledge-base` |
   | Script path | 选择项目根目录下的 `main.py` |
   | Python interpreter | 选择 6.2 中配置的虚拟环境 |
   | Environment variables | 按 6.3 的方式加载 `.env` |
   | Working directory | 项目根目录（`knowledge-base-python`） |

3. 或者在 `Module name` 中输入 `uvicorn`，`Parameters` 中输入 `main:app --host 0.0.0.0 --port 8080 --reload`

4. 点击 `OK` 保存

### 6.5 启动项目

点击工具栏的 ▶ 按钮，或右键 `main.py` → `Run 'main'`。

看到以下输出表示启动成功：

```
INFO:     Uvicorn running on http://0.0.0.0:8080
INFO:     Starting knowledge-base v0.1.0
INFO:     Environment: development
```

---

## 7. 启动后端（命令行）

```bash
uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

看到以下输出表示启动成功：

```
INFO:     Uvicorn running on http://0.0.0.0:8080
INFO:     Starting knowledge-base v0.1.0
INFO:     Environment: development
```

---

## 8. 访问系统

- **Swagger UI**：http://127.0.0.1:8080/doc.html
- **OpenAPI JSON**：http://127.0.0.1:8080/openapi.json

Swagger 页面上可以直接测试所有 API 接口。

---

## 9. 常用管理命令

**macOS（brew services）：**

```bash
brew services list              # 查看所有服务状态
brew services start mysql@8.0   # 启动
brew services stop redis        # 停止
brew services restart rabbitmq  # 重启
```

查看日志：

```bash
tail -f /opt/homebrew/var/log/mysql@8.0/mysqld.log
# Elasticsearch: /opt/homebrew/var/log/elasticsearch/
# MongoDB:      /opt/homebrew/var/log/mongodb/
# RabbitMQ:     /opt/homebrew/var/log/rabbitmq/
```

**Windows（服务管理）：**

通过 `services.msc`（Win + R 输入 `services.msc`）图形化管理所有服务，或在命令行中使用 `sc query`、`net start`、`net stop` 等命令管理。

---

## 10. 常见问题排查

### MySQL 连接失败

```
Can't connect to MySQL server on '127.0.0.1'
```

- **macOS**：`brew services list | grep mysql` 确认运行状态
- **Windows**：通过 `services.msc` 确认 MySQL 服务状态
- 确认 `.env` 中 `MYSQL_PASSWORD=<YOUR_PASSWORD>`
- 测试：`mysql -uroot -p<YOUR_PASSWORD>`

### Redis 连接失败

- **macOS**：`brew services list | grep redis`
- **Windows**：通过 `services.msc` 确认 Redis / Memurai 服务状态
- WSL 用户：`wsl sudo service redis-server status`

### Elasticsearch 启动失败

**macOS：**

```bash
tail -f /opt/homebrew/var/log/elasticsearch/elasticsearch.log
```

**Windows：**

查看 `C:\elasticsearch\logs\` 目录下的日志文件。

> Linux 还需要设置 `sudo sysctl -w vm.max_map_count=262144`。

### 端口被占用

**macOS：**

```bash
lsof -i :3306    # MySQL
lsof -i :6379    # Redis
lsof -i :9200    # Elasticsearch
lsof -i :27017   # MongoDB
lsof -i :7687    # Neo4j
lsof -i :5672    # RabbitMQ
lsof -i :9000    # MinIO
lsof -i :8080    # Python 后端
kill -9 <PID>
```

**Windows：**

```bash
netstat -ano | findstr :3306
# 最后一列是 PID，然后用：
taskkill /PID <PID> /F
```

### uv sync 失败（cryptography 编译失败）

**macOS：**

```bash
brew install openssl
export LDFLAGS="-L$(brew --prefix openssl)/lib"
export CFLAGS="-I$(brew --prefix openssl)/include"
uv sync
```

**Windows：**

安装 Visual C++ Build Tools（https://visualstudio.microsoft.com/visual-cpp-build-tools/），或使用预编译 Python 版本。

### Alembic 迁移失败

1. 确认 9 个数据库已创建：`mysql -uroot -p<YOUR_PASSWORD> -e "SHOW DATABASES;"`
2. 确认 `.env` 中 MySQL 密码正确
3. 重试：`uv run alembic upgrade head`

### IDEA 中环境变量不生效

如果 IDEA 中运行项目提示数据库连接失败，但命令行 `uv run uvicorn ...` 正常：

1. 确认 `Run Configuration` 中已正确加载 `.env` 文件
2. 检查 `Working directory` 是否设置为项目根目录
3. 尝试重启 IDEA
4. 临时方案：在 `Environment variables` 中逐条手动添加所有环境变量

### 上传 PDF 后内容显示为 `[文件: xxx]`

缺少 `pymupdf` 库：

```bash
uv pip install pymupdf
```

重启后端即可。

### 知识图谱无法使用（Neo4j 未连接）

```bash
cypher-shell -u neo4j -p <YOUR_PASSWORD> "RETURN 1;"
```

- **macOS**：`brew services list | grep neo4j`
- **Windows**：通过 `services.msc` 确认 Neo4j 服务状态

### 文件上传失败（MinIO 未启动）

1. 检查 MinIO 进程是否在运行
2. 确认已创建存储桶 `knowledge-dev`：打开 http://127.0.0.1:9001 查看
3. 确认 `.env` 中 S3 配置正确

### 后端启动报错，某个服务连不上

这种情况通常是某项基础服务未启动或未正确配置。逐一排查：

1. `uv run uvicorn main:app --host 0.0.0.0 --port 8080`（不加 `--reload` 能看到完整报错信息）
2. 根据报错信息检查对应的服务是否已启动（参考上面的排查项）
3. 确认 `.env` 配置与该服务的实际端口、用户名、密码一致
