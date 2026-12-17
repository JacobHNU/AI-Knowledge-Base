"""操作日志服务层 - 与 Java OperationLogService 完全对应。

提供操作日志的分页查询、统计分析和日志清理功能。
支持按模块、操作类型、操作用户、状态和时间范围进行多维度筛选。
"""
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone

from sqlalchemy import select, func, and_, or_, delete
from loguru import logger

from common.serializer import model_to_dict
from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException
from apps.foundation.models import OperationLog


class OperationLogService:
    """操作日志管理服务。

    负责操作日志的查询、统计和清理：
      - 分页查询与多维度条件筛选
      - 统计分析（总次数、成功率、平均耗时、模块分布等）
      - 按日期范围清理历史日志
      - 创建操作日志记录（供中间件使用）
    """

    DB_NAME = "foundation"

    @staticmethod
    async def page(query) -> PageResult[dict]:
        """分页查询操作日志列表。

        支持按模块、操作类型、操作用户、状态和时间范围进行组合筛选。

        Args:
            query: 分页查询条件对象

        Returns:
            分页结果对象，包含当前页日志记录和总记录数
        """
        logger.info(f"[操作日志服务] 分页查询: current={query.current}, size={query.size}")
        async with db_manager.get_session(OperationLogService.DB_NAME) as session:
            conditions = [OperationLog.deleted == 0]

            # 构建筛选条件
            if query.module:
                conditions.append(OperationLog.module == query.module)
                logger.debug(f"[操作日志服务] 按模块筛选: {query.module}")
            if query.operation_type:
                conditions.append(OperationLog.operation_type == query.operation_type)
                logger.debug(f"[操作日志服务] 按操作类型筛选: {query.operation_type}")
            if query.username:
                conditions.append(OperationLog.username.contains(query.username))
                logger.debug(f"[操作日志服务] 按用户名模糊搜索: {query.username}")
            if query.status is not None:
                conditions.append(OperationLog.status == query.status)
                logger.debug(f"[操作日志服务] 按状态筛选: {query.status}")
            if query.start_time:
                conditions.append(OperationLog.created_at >= query.start_time)
                logger.debug(f"[操作日志服务] 时间范围起: {query.start_time}")
            if query.end_time:
                conditions.append(OperationLog.created_at <= query.end_time)
                logger.debug(f"[操作日志服务] 时间范围止: {query.end_time}")

            # 统计总记录数
            count_stmt = select(func.count()).select_from(OperationLog).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询，按创建时间倒序
            stmt = select(OperationLog).where(and_(*conditions))
            stmt = stmt.offset((query.current - 1) * query.size).limit(query.size)
            stmt = stmt.order_by(OperationLog.created_at.desc())

            result = await session.execute(stmt)
            logs = result.scalars().all()

            # 转换为字典列表
            records = [model_to_dict(log) for log in logs]

            logger.info(f"[操作日志服务] 分页查询完成: total={total}, current_page={len(records)}")
            return PageResult.of(query.current, query.size, total, records)

    @staticmethod
    async def get_by_id(log_id: int) -> Optional[dict]:
        """根据 ID 获取单条操作日志详情。

        Args:
            log_id: 日志 ID

        Returns:
            日志字典数据，不存在时返回 None
        """
        logger.debug(f"[操作日志服务] 查询日志详情: id={log_id}")
        async with db_manager.get_session(OperationLogService.DB_NAME) as session:
            result = await session.execute(
                select(OperationLog).where(
                    and_(OperationLog.id == log_id, OperationLog.deleted == 0)
                )
            )
            log = result.scalar_one_or_none()
            if not log:
                logger.debug(f"[操作日志服务] 日志不存在: id={log_id}")
                return None

            return model_to_dict(log)

    @staticmethod
    async def get_statistics(start_time: Optional[str] = None,
                              end_time: Optional[str] = None) -> dict:
        """获取操作日志的聚合统计数据。

        包括：
          - 总操作数和成功/失败数量
          - 平均执行耗时
          - 按模块的操作分布
          - 按操作类型的操作分布

        Args:
            start_time: 统计时间范围起始（可选，ISO 格式）
            end_time: 统计时间范围截止（可选，ISO 格式）

        Returns:
            包含各项统计指标的字典
        """
        logger.info(f"[操作日志服务] 获取统计数据: start={start_time}, end={end_time}")
        async with db_manager.get_session(OperationLogService.DB_NAME) as session:
            # 基础条件（未删除 + 时间范围）
            base_conditions = [OperationLog.deleted == 0]
            if start_time:
                base_conditions.append(OperationLog.created_at >= start_time)
            if end_time:
                base_conditions.append(OperationLog.created_at <= end_time)

            # 操作总数
            total_stmt = select(func.count()).select_from(OperationLog).where(and_(*base_conditions))
            total = (await session.execute(total_stmt)).scalar() or 0

            # 成功操作数 (status=1)
            success_conditions = base_conditions + [OperationLog.status == 1]
            success_stmt = select(func.count()).select_from(OperationLog).where(and_(*success_conditions))
            success_count = (await session.execute(success_stmt)).scalar() or 0

            # 失败操作数 (status=0)
            fail_conditions = base_conditions + [OperationLog.status == 0]
            fail_stmt = select(func.count()).select_from(OperationLog).where(and_(*fail_conditions))
            fail_count = (await session.execute(fail_stmt)).scalar() or 0

            # 平均执行耗时（毫秒）
            avg_time_stmt = select(func.avg(OperationLog.execute_time)).select_from(OperationLog).where(and_(*base_conditions))
            avg_time = (await session.execute(avg_time_stmt)).scalar()
            avg_execute_time = round(float(avg_time), 2) if avg_time else 0.0

            # 按模块分布统计
            module_stmt = (
                select(OperationLog.module, func.count())
                .select_from(OperationLog)
                .where(and_(*base_conditions))
                .group_by(OperationLog.module)
            )
            module_result = await session.execute(module_stmt)
            module_distribution = {row[0] or "unknown": row[1] for row in module_result}

            # 按操作类型分布统计
            op_type_stmt = (
                select(OperationLog.operation_type, func.count())
                .select_from(OperationLog)
                .where(and_(*base_conditions))
                .group_by(OperationLog.operation_type)
            )
            op_type_result = await session.execute(op_type_stmt)
            operation_distribution = {row[0] or "unknown": row[1] for row in op_type_result}

            logger.info(f"[操作日志服务] 统计完成: total={total}, success={success_count}, fail={fail_count}, avg_time={avg_execute_time}ms")
            return {
                "total": total,
                "successCount": success_count,
                "failCount": fail_count,
                "avgExecuteTime": avg_execute_time,
                "moduleDistribution": module_distribution,
                "operationDistribution": operation_distribution,
            }

    @staticmethod
    async def clean_before_date(before_date: str) -> int:
        """清理指定日期之前的操作日志（软删除）。

        将指定日期之前的所有未删除日志标记为 deleted=1。
        用于定期清理历史日志以释放数据库存储空间。

        Args:
            before_date: 截止日期（ISO 格式字符串），清理该日期之前的所有日志

        Returns:
            已清理的日志条数
        """
        logger.info(f"[操作日志服务] 开始清理日志: before={before_date}")
        async with db_manager.get_session(OperationLogService.DB_NAME) as session:
            result = await session.execute(
                select(OperationLog).where(
                    and_(
                        OperationLog.deleted == 0,
                        OperationLog.created_at < before_date,
                    )
                )
            )
            logs = result.scalars().all()

            count = 0
            for log in logs:
                log.deleted = 1
                count += 1

            await session.flush()
            logger.info(f"[操作日志服务] 日志清理完成: 已清理 {count} 条（截止日期: {before_date}）")
            return count

    @staticmethod
    async def create_log(
        module: Optional[str] = None,
        operation_type: Optional[str] = None,
        operation_desc: Optional[str] = None,
        request_method: Optional[str] = None,
        request_url: Optional[str] = None,
        request_params: Optional[str] = None,
        response_result: Optional[str] = None,
        user_id: Optional[int] = None,
        username: Optional[str] = None,
        ip_address: Optional[str] = None,
        location: Optional[str] = None,
        user_agent: Optional[str] = None,
        execute_time: Optional[int] = None,
        status: int = 1,
        error_msg: Optional[str] = None,
    ) -> None:
        """创建一条操作日志记录（非阻塞方法，供中间件调用）。

        该方法设计为 fire-and-forget 模式，创建失败不会抛出异常，
        避免日志记录影响主业务流程。

        Args:
            module: 操作模块名称
            operation_type: 操作类型
            operation_desc: 操作描述
            request_method: HTTP 请求方法
            request_url: 请求 URL
            request_params: 请求参数
            response_result: 响应结果
            user_id: 操作用户 ID
            username: 操作用户名
            ip_address: 客户端 IP 地址
            location: IP 归属地
            user_agent: 客户端 User-Agent
            execute_time: 执行耗时（毫秒）
            status: 操作结果: 0=失败, 1=成功
            error_msg: 失败时的错误信息
        """
        try:
            async with db_manager.get_session(OperationLogService.DB_NAME) as session:
                log_entry = OperationLog(
                    module=module,
                    operation_type=operation_type,
                    operation_desc=operation_desc,
                    request_method=request_method,
                    request_url=request_url,
                    request_params=request_params,
                    response_result=response_result,
                    user_id=user_id,
                    username=username,
                    ip_address=ip_address,
                    location=location,
                    user_agent=user_agent,
                    execute_time=execute_time,
                    status=status,
                    error_msg=error_msg,
                )
                session.add(log_entry)
                await session.flush()
                logger.debug(f"[操作日志服务] 日志记录成功: module={module}, type={operation_type}, user={username}")
        except Exception as e:
            logger.error(f"[操作日志服务] 创建日志失败: {e}")
