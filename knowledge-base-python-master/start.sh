#!/usr/bin/env bash
# ============================================================================
# 企业知识库系统 - Python 后端启动脚本（先 Kill 再启动）
#
# 使用方式:
#   ./start.sh              # 开发模式（热重载）
#   ./start.sh --prod       # 生产模式
#   ./start.sh --port 9000  # 自定义端口
# ============================================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

APP_MODE="development"
APP_PORT=""
APP_RELOAD="true"

while [[ $# -gt 0 ]]; do
  case $1 in
    --prod)
      APP_MODE="production"
      APP_RELOAD="false"
      shift
      ;;
    --port)
      APP_PORT="$2"
      shift 2
      ;;
    --no-reload)
      APP_RELOAD="false"
      shift
      ;;
    -h|--help)
      echo "用法: $0 [选项]"
      echo "  --prod        生产模式（关闭热重载）"
      echo "  --port PORT   指定监听端口（默认 8080）"
      echo "  --no-reload   关闭热重载"
      echo "  -h, --help    显示帮助信息"
      exit 0
      ;;
    *)
      echo -e "${RED}未知参数: $1${NC}"
      exit 1
      ;;
  esac
done

PORT=${APP_PORT:-8080}

echo ""
echo -e "${CYAN}${BOLD}╔══════════════════════════════════════════════════════╗${NC}"
echo -e "${CYAN}${BOLD}║        企业知识库系统 - Python 后端启动脚本          ║${NC}"
echo -e "${CYAN}${BOLD}╚══════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "  项目路径: ${BLUE}$PROJECT_DIR${NC}"
echo -e "  运行模式: ${YELLOW}$APP_MODE${NC}"
echo ""

# ============================================================================
# Step 1: Kill 已有进程
# ============================================================================

echo -e "${BOLD}[1/4]${NC} 检查端口 $PORT ..."

# 先按进程名杀整个 uvicorn 进程树（--reload 模式下有 watcher 进程，会重启 worker）
uvicorn_pids=$(pgrep -f "uvicorn.*main" 2>/dev/null || true)
uv_pids=$(pgrep -f "uv run uvicorn" 2>/dev/null || true)
all_related_pids=$(echo "$uvicorn_pids $uv_pids" | tr ' ' '\n' | sort -u | tr '\n' ' ' | xargs)

if [ -n "$all_related_pids" ]; then
  echo -e "  ${YELLOW}发现相关进程: $all_related_pids${NC}"
  echo -e "  ${BLUE}▶${NC} 正在终止..."
  echo "$all_related_pids" | xargs kill 2>/dev/null && echo -e "    kill all ${GREEN}✓${NC}" || true
  sleep 2

  # 检查是否还活着，活着就强杀
  still_alive=""
  for pid in $all_related_pids; do
    kill -0 "$pid" 2>/dev/null && still_alive="$still_alive $pid"
  done
  if [ -n "$still_alive" ]; then
    echo -e "  ${YELLOW}强制终止残留进程...${NC}"
    echo "$still_alive" | xargs kill -9 2>/dev/null && echo -e "    kill -9 $still_alive ${GREEN}✓${NC}" || true
    sleep 1
  fi
  echo -e "  ${GREEN}✓${NC} 进程已终止"
fi

# 再通过端口兜底检查
pids_on_port=$(lsof -ti :"$PORT" 2>/dev/null)
if [ -n "$pids_on_port" ]; then
  echo -e "  ${YELLOW}端口仍有残留, PID: $pids_on_port${NC}"
  for pid in $pids_on_port; do
    kill -9 "$pid" 2>/dev/null && echo -e "    kill -9 $pid ${GREEN}✓${NC}" || echo -e "    kill -9 $pid ${RED}✗${NC}"
  done
  sleep 1
fi

# 最终验证
pids_on_port=$(lsof -ti :"$PORT" 2>/dev/null)
if [ -n "$pids_on_port" ]; then
  echo -e "  ${RED}✗ 端口 $PORT 仍被占用，请手动执行: kill -9 $pids_on_port${NC}"
  exit 1
else
  echo -e "  ${GREEN}✓${NC} 端口 $PORT 已释放"
fi
echo ""

# ============================================================================
# Step 2: 检查 Python 环境
# ============================================================================

echo -e "${BOLD}[2/4]${NC} 检查 Python 环境..."

if ! command -v uv &> /dev/null; then
  echo -e "  ${RED}✗ uv 未安装，请先安装: curl -LsSf https://astral.sh/uv/install.sh | sh${NC}"
  exit 1
fi

echo -e "  ${GREEN}✓${NC} uv $(uv --version 2>/dev/null)"
echo -e "  ${GREEN}✓${NC} $(uv run python --version 2>/dev/null)"
echo ""

# ============================================================================
# Step 3: 安装依赖
# ============================================================================

echo -e "${BOLD}[3/4]${NC} 同步项目依赖..."
uv sync 2>&1 | tail -3
echo -e "  ${GREEN}✓${NC} 依赖就绪"
echo ""

# ============================================================================
# Step 4: 启动 FastAPI 应用
# ============================================================================

export APP_ENV="$APP_MODE"

echo -e "${BOLD}[4/4]${NC} 启动 FastAPI 应用..."
echo ""

# 后台启动，轮询端口确认启动成功后再输出日志
uv run uvicorn main:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  $([ "$APP_RELOAD" = "true" ] && echo "--reload") \
  --log-level info &
UVICORN_PID=$!

# 轮询等待端口就绪（最多等 30 秒）
WAITED=0
MAX_WAIT=30
while [ $WAITED -lt $MAX_WAIT ]; do
  if lsof -ti :"$PORT" >/dev/null 2>&1; then
    echo ""
    echo -e "  ${CYAN}═════════════════════════════════════════════════${NC}"
    echo -e "  ${GREEN}${BOLD}✓ 启动成功${NC}"
    echo -e "  ${CYAN}─────────────────────────────────────────────────${NC}"
    echo -e "  📡 API 地址:    ${BLUE}http://localhost:$PORT${NC}"
    echo -e "  📖 API 文档:    ${BLUE}http://localhost:$PORT/doc.html${NC}"
    echo -e "  ❤️  Health:     ${BLUE}http://localhost:$PORT/health${NC}"
    echo -e "  📋 运行模式:    ${YELLOW}$APP_MODE${NC}"
    echo -e "  🔄 热重载:      ${YELLOW}$APP_RELOAD${NC}"
    echo -e "  ${CYAN}═════════════════════════════════════════════════${NC}"
    echo ""
    # 切回前台
    wait $UVICORN_PID
    exit 0
  fi
  sleep 0.5
  WAITED=$((WAITED + 1))
done

echo -e "  ${RED}✗ 启动超时（${MAX_WAIT}s），请检查日志${NC}"
kill $UVICORN_PID 2>/dev/null
exit 1
