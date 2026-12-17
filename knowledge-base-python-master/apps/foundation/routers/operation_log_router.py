"""操作日志 REST API 路由 - 与 Java OperationLogController 完全对应。

提供操作日志的分页查询、统计分析和清理功能：
  - GET  /logs/page       分页查询操作日志
  - GET  /logs/statistics 操作日志统计分析
  - GET  /logs/{id}       获取单条操作日志详情
  - DELETE /logs/clean/{before_date} 清理指定日期之前的日志
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.deps import get_current_user, UserContext
from common.result import Result
from apps.foundation.schemas.operation_log import OperationLogQueryDTO
from apps.foundation.services.operation_log_service import OperationLogService

router = APIRouter()

# 可复用的认证依赖
_CurrentUser = Depends(get_current_user)


# ============================================================
# 查询类接口 - 静态路径优先于参数化路径
# ============================================================

@router.get("/page")
async def page_logs(
    current: int = Query(default=1, ge=1, description="当前页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    module: Optional[str] = Query(None, description="按操作模块筛选"),
    operation_type: Optional[str] = Query(None, description="按操作类型筛选: INSERT/UPDATE/DELETE/QUERY等"),
    username: Optional[str] = Query(None, description="按操作用户名模糊搜索"),
    status: Optional[int] = Query(None, description="按操作状态筛选: 0=失败, 1=成功"),
    start_time: Optional[str] = Query(None, description="操作时间起(ISO格式)"),
    end_time: Optional[str] = Query(None, description="操作时间止(ISO格式)"),
    user: UserContext = _CurrentUser,
):
    """分页查询操作日志列表。

    支持按模块、操作类型、操作用户、状态和时间范围进行组合筛选。
    结果按创建时间倒序排列（最新的日志在前）。

    Args:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-100
        module: 按操作模块筛选（可选）
        operation_type: 按操作类型筛选（可选）
        username: 按操作用户名模糊搜索（可选）
        status: 按操作状态筛选: 0=失败, 1=成功（可选）
        start_time: 操作时间范围起始（可选，ISO 格式）
        end_time: 操作时间范围截止（可选，ISO 格式）
        user: 当前登录用户上下文

    Returns:
        分页日志列表的统一响应
    """
    query = OperationLogQueryDTO(
        current=current,
        size=size,
        module=module,
        operation_type=operation_type,
        username=username,
        status=status,
        start_time=start_time,
        end_time=end_time,
    )
    logger.info(f"[操作日志路由] 分页查询日志: current={current}, size={size}, module={module}, user_id={user.user_id}")
    result = await OperationLogService.page(query)
    logger.info(f"[操作日志路由] 分页查询日志完成: total={result.total}")
    return Result.success(data=result.model_dump())


@router.get("/statistics")
async def get_statistics(
    start_time: Optional[str] = Query(None, description="统计起始时间(ISO格式)"),
    end_time: Optional[str] = Query(None, description="统计截止时间(ISO格式)"),
    user: UserContext = _CurrentUser,
):
    """获取操作日志的统计数据。

    包括：
      - 操作总数、成功数、失败数
      - 平均执行耗时
      - 按模块分布统计
      - 按操作类型分布统计

    Args:
        start_time: 统计时间范围起始（可选）
        end_time: 统计时间范围截止（可选）
        user: 当前登录用户上下文

    Returns:
        包含各项统计指标的数据对象
    """
    logger.info(f"[操作日志路由] 获取统计数据: start={start_time}, end={end_time}, user_id={user.user_id}")
    stats = await OperationLogService.get_statistics(
        start_time=start_time, end_time=end_time
    )
    logger.info(f"[操作日志路由] 获取统计数据完成: total={stats.get('total', 0)}")
    return Result.success(data=stats)


@router.get("/{log_id}")
async def get_log(
    log_id: int,
    user: UserContext = _CurrentUser,
):
    """根据 ID 获取单条操作日志详情。

    返回完整的操作日志信息，包括请求参数、响应结果和执行耗时。

    Args:
        log_id: 日志 ID
        user: 当前登录用户上下文

    Returns:
        日志详情数据，不存在时返回错误信息
    """
    logger.info(f"[操作日志路由] 查询日志详情: id={log_id}")
    log_entry = await OperationLogService.get_by_id(log_id)
    if not log_entry:
        logger.warning(f"[操作日志路由] 日志不存在: id={log_id}")
        return Result.error(message="操作日志不存在")
    return Result.success(data=log_entry)


# ============================================================
# 清理
# ============================================================

@router.delete("/clean/{before_date}")
async def clean_logs_before(
    before_date: str,
    user: UserContext = _CurrentUser,
):
    """清理指定日期之前的操作日志（软删除）。

    将指定日期之前的所有未删除日志标记为 deleted=1。
    可用于定期清理历史日志以释放存储空间。

    Args:
        before_date: 截止日期（ISO 格式），清理该日期之前的所有日志
        user: 当前登录用户上下文

    Returns:
        包含清理数量的操作结果
    """
    logger.info(f"[操作日志路由] 清理日志: before={before_date}, user_id={user.user_id}")
    count = await OperationLogService.clean_before_date(before_date)
    logger.info(f"[操作日志路由] 清理日志完成: 已清理 {count} 条")
    return Result.success(data={"cleaned": count}, message=f"已清理 {count} 条日志")
