# 前言
企业智能知识库 Python 后端是一套基于 FastAPI 框架的企业级智能知识管理平台。

本文介绍如何在本地环境中运行该项目。

## 1. 环境准备
+ **Python**：3.12+（推荐 3.13）
+ **MySQL**：8.0
+ **Neo4j**：5.x
+ **UV**：Python 包管理器
+ **Git**：代码版本管理

### 1.1 安装 Python
**macOS：**

```bash
brew install python@3.13
```

或者访问 [https://www.python.org/downloads/](https://www.python.org/downloads/) 下载 `.pkg` 安装包。

**Windows：**

访问 [https://www.python.org/downloads/](https://www.python.org/downloads/) 下载 3.12 或 3.13 版本安装包，安装时**务必勾选 "Add Python to PATH"**。

验证：

```bash
python --version   # macOS/Linux
python --version   # Windows
```

### 1.2 安装 UV
**macOS / Linux：**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Windows（PowerShell）：**

```powershell
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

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

访问 [https://git-scm.com/download/win](https://git-scm.com/download/win) 下载安装。

验证：

```bash
git --version
```

---

## 2. 获取代码
```bash
cd ~
mkdir -p projects && cd projects
git clone https://gitcode.com/dv-susan/knowledge-base-python.git
cd project/knowledge-base-python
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

1. 访问 [https://dev.mysql.com/downloads/mysql/](https://dev.mysql.com/downloads/mysql/) 下载 MySQL Installer（选 8.0 版本）
2. 运行安装程序，选择 "Developer Default" 安装类型
3. 安装过程中设置 root 密码为 `<YOUR_PASSWORD>`
4. 安装完成后 MySQL 会作为 Windows 服务自动启动

验证：

```bash
mysql -uroot -p<YOUR_PASSWORD> -e "SELECT VERSION();"
```

### 3.2 Neo4j
**macOS：**

```bash
brew install neo4j
neo4j-admin dbms set-initial-password <YOUR_PASSWORD>
brew services start neo4j
```

**Windows：**

1. 访问 [https://neo4j.com/download/](https://neo4j.com/download/) 下载 Community Edition ZIP 包
2. 解压到本地目录（如 `C:\neo4j`）
3. 初始化密码（PowerShell）：

```powershell
cd C:\neo4j
.\bin\neo4j-admin.bat dbms set-initial-password <YOUR_PASSWORD>
```

4. 启动（PowerShell）：

```powershell
.\bin\neo4j.bat console
```

或安装为 Windows 服务：

```powershell
.\bin\neo4j.bat windows-service install
.\bin\neo4j.bat windows-service start
```

验证：

```bash
cypher-shell -u neo4j -p <YOUR_PASSWORD> "RETURN 1;"
```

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
CREATE DATABASE IF NOT EXISTS kb_foundation DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;
SHOW DATABASES;
SQL
```

**Windows：**

打开 MySQL 命令行客户端（开始菜单搜索 "MySQL Command Line Client"），逐条执行上述 SQL。

或者使用 Navicat / DBeaver 等可视化工具，连接 `127.0.0.1:3306`，用户名 `root`，密码 `<YOUR_PASSWORD>`，执行上述 SQL。

看到 7 个 `kb_` 开头的数据库即表示创建成功。



数据库初始化脚本通过文章《[企业智能知识库系统本地运行（指南）](https://www.yuque.com/susan-swvgd/tvfmt8/sovw2bbdh0vr0cxh)》获取。

### 4.2 执行数据库迁移（建表）
```bash
uv run alembic upgrade head
```

看到 `Running upgrade ... -> ...` 表示建表成功。



## 5. 项目配置
### 5.1 创建环境变量文件
```bash
# macOS/Linux
cp .env.example .env

# Windows PowerShell
Copy-Item .env.example .env
```

### 5.2 编辑 .env 文件
用编辑器打开 `.env`，修改以下关键配置：

```properties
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

**AI 相关（可选）：**

```properties
QWEN_API_KEY=your-qwen-api-key
DEEPSEEK_API_KEY=your-deepseek-api-key
```

### 5.3 安装 Python 依赖
```bash
uv sync
uv pip install pymupdf
```

---

### 5.4 idea中配置密钥
咱们的企业智能知识库python项目中包含了：邮件、大模型等功能，需要配置自己的专属密码和key。



在idea中找到KB Startup（Shell），点击Edit Configurations，打开配置窗口。

<!-- 这是一张图片，ocr 内容为：KB STARTUP(SHELL) KP KI KNOWLEDGE-BASE-PYTHON MASTER M+LOCAL_SETUP_GUIDE.MD 三 RABBITMQ.PY 0 M2项目系统介绍.MD PROJECT DOCKER-COMPO CONFIG.PY GITIGNORE 提示创建虚拟环境 会自动检测到 IDEA 486 PYPROJECT.TOML KNOWLEDGE-BASE-PYTHON~/DOCU 487 ###6.2 配置 PYTHON 解释器 488 489 ALEMBIC 1. FILE" 9 SETTINGS' 4 PROJECT: KNOWLEDGE-BASE-PYTHON' 2 PYTHON INTERPRETERPRETER 490 APPS 2.点击齿轮图标 选择日 EXISTING ENVIRONMENT' 491 COMMON 3.指向 UV 创建的虚拟环境路径: 492 DOCS 493 -  本和ASOS名://USERS/ENTEDGE/OROJECTS/ENTEDGE/DYTHONLEDGE-DASE/DROJECT/KNOMLEDGE-DASE-DYTHON/.VENV/BYTH M`LOCAL_SETUP_GUIDE.MD 址:::(USERS/(用户格>/PROJECTSLENTERPRISE-KNOWLEASE-BASE(PROJE(PROJECTLKNOMLEA99-BASS-PYTHONYISGRLPTS PYTH 494 *WINDOWS:C:\ M4项目系统介绍.MD 'UV RUN WHICH PYTHON' 查看虚拟环境路径. 也可在终端中执行 495 SCRIPTS 496 拼#6.3 配置环境变量(关键) 497 ENV 三ENVEXAMPLE 498 读取? 项目通过 ENV 文件,也可以直接在 IDEA 中配置环境变量. 499 CONFIG.PY GITIGNORE 500 ALEMBIC.INI 方式一:加载,ENV 文件(推荐) 501 CONFIG.PY 502 DOCKER-COMPOSE.YML 1. 'RUN' 9 'EDIT CONFIGURATIONS' 503 MAIN.PY ;FNVINANMENT VANIAHLES'区域占未大侧立任事图标 -->
![](https://cdn.nlark.com/yuque/0/2026/png/38453472/1782787273923-bd0e14c6-6fd6-4006-96e2-9c43cbbfc2d3.png)

在窗口中找到Environment variables 

<!-- 这是一张图片，ocr 内容为：STORE AS PROJECT FILE ALLOW MULTIPLE INSTANCES KB STARTUR NAME: SHELL SCRIPT KB STARTUP(SHELL) SCRIPT TEXT SCRIPT FILE EXECUTE: UNKNOWN NOWLEDGE-BASE/PROJECT/KNOWLEDGE-BASE-PYTHON/START.SH SCRIPT PATH: SCRIPT OPTIONS: WORKING DIRECTORY: RPRISE-KNOWLEDGE-BASE/PROJECT/KNOWLEDGE-BASE-PYTHON N;SMTP_FROM1. )三P 63.COM ENVIRONMENT VARIABLES: INTERPRETER /BIN/ZSH INTERPRETER PATH: INTERPRETER OPTIONS: EXECUTE IN THE TERMINAL BEFORE LAUNCH +-82了 THERE ARE NO TASKS TO RUN BEFORE LAUNCH FOCUS TOOL WINDOW SHOW THIS PAGE ACTIVATE TOOL WINDOW EDIT CONFIGURATION TEMPLATES... OK CANCEL DEBUG APPLY -->
![](https://cdn.nlark.com/yuque/0/2026/png/38453472/1782787245683-25ddb694-0d12-496e-b48c-96089ed5cdec.png)



在里面配置如下参数：

```bash
PYTHONUNBUFFERED=1;QWEN_API_KEY=你们的千问key;DEEPSEEK_API_KEY=你的deepseek key;SMTP_USER=发件人邮箱;SMTP_PASSWORD=发件人密码;SMTP_FROM=发件人邮箱
```



## 6. 启动后端
```bash
uv run uvicorn main:app --host 0.0.0.0 --port 8080 --reload
```

看到以下输出表示启动成功：

```plain
INFO:     Uvicorn running on http://0.0.0.0:8080
INFO:     Starting knowledge-base v0.1.0
INFO:     Environment: development
```

---

## 7. 访问系统
+ **Swagger UI**：[http://127.0.0.1:8080/doc.html](http://127.0.0.1:8080/doc.html)
+ **OpenAPI JSON**：[http://127.0.0.1:8080/openapi.json](http://127.0.0.1:8080/openapi.json)

Swagger 页面上可以直接测试所有 API 接口。



## 8. 常见问题排查
### MySQL 连接失败
```plain
Can't connect to MySQL server on '127.0.0.1'
```

+ **macOS**：`brew services list | grep mysql` 确认运行状态
+ **Windows**：`Get-Service MySQL80` 确认服务状态
+ 确认 `.env` 中 `MYSQL_PASSWORD=<YOUR_PASSWORD>`
+ 测试：`mysql -uroot -p<YOUR_PASSWORD>`

### uv sync 失败（cryptography 编译失败）
**macOS：**

```bash
brew install openssl
export LDFLAGS="-L$(brew --prefix openssl)/lib"
export CFLAGS="-I$(brew --prefix openssl)/include"
uv sync
```

**Windows：**

安装 Visual C++ Build Tools（[https://visualstudio.microsoft.com/visual-cpp-build-tools/），或使用预编译](https://visualstudio.microsoft.com/visual-cpp-build-tools/），或使用预编译) Python 版本。

### Alembic 迁移失败
1. 确认 9 个数据库已创建：`mysql -uroot -p<YOUR_PASSWORD> -e "SHOW DATABASES;"`
2. 确认 `.env` 中 MySQL 密码正确
3. 重试：`uv run alembic upgrade head`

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

+ **macOS**：`brew services list | grep neo4j`
+ **Windows**：`Get-Service Neo4j`



### 后端启动报错，某个服务连不上
这种情况通常是某项基础服务未启动或未正确配置。逐一排查：

1. `uv run uvicorn main:app --host 0.0.0.0 --port 8080`（不加 `--reload` 能看到完整报错信息）
2. 根据报错信息检查对应的服务是否已启动（参考上面的排查项）
3. 确认 `.env` 配置与该服务的实际端口、用户名、密码一致
+ **MongoDB**：7.0
+ **Neo4j**：5.x
+ **MinIO**：S3 兼容对象存储
+ **RabbitMQ**：3.x
+ **UV**：Python 包管理器
+ **Git**：代码版本管理



