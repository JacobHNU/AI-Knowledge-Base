"""轻量级异步定时任务调度器。

对应 Java 侧的 Spring ``@Scheduled`` 能力，支持两种调度方式：

1. **固定间隔**（``interval_seconds``）—— 等价于 Java ``@Scheduled(fixedRate = ?)``
2. **每日定点**（``daily_at=(hour, minute)``）—— 等价于 Java ``@Scheduled(cron = "0 m h * * ?")``

另外支持 ``run_on_startup``（等价于 Java ``@PostConstruct`` 启动即执行一次）。

设计说明：项目当前未引入 APScheduler / Celery（且部署环境无法联网安装依赖），
因此这里用 ``asyncio`` 实现一个零依赖的多任务调度器：每个任务一个协程，
异常被捕获并记录，单个任务失败不影响其它任务。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Awaitable, Callable, List, Optional, Tuple

from loguru import logger


@dataclass
class ScheduledJob:
    """一个定时任务的定义。"""

    name: str
    func: Callable[[], Awaitable[None]]
    interval_seconds: int = 0
    daily_at: Optional[Tuple[int, int]] = None
    run_on_startup: bool = False
    startup_delay_seconds: int = 5

    def next_delay_seconds(self, now: datetime) -> float:
        """计算距离下次执行的秒数。"""
        if self.interval_seconds > 0:
            return float(self.interval_seconds)
        if self.daily_at:
            hour, minute = self.daily_at
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            return (target - now).total_seconds()
        return 0.0


class TaskScheduler:
    """零依赖的异步定时任务调度器。"""

    def __init__(self) -> None:
        self._jobs: List[ScheduledJob] = []
        self._tasks: List[asyncio.Task] = []
        self._running = False

    # ------------------------------------------------------------------
    # 注册 / 查询
    # ------------------------------------------------------------------

    def add(self, job: ScheduledJob) -> "TaskScheduler":
        self._jobs.append(job)
        return self

    @property
    def jobs(self) -> List[ScheduledJob]:
        return list(self._jobs)

    @property
    def is_running(self) -> bool:
        return self._running

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """启动调度器（为每个任务创建一个常驻协程）。"""
        if self._running:
            return
        self._running = True
        for job in self._jobs:
            self._tasks.append(
                asyncio.create_task(self._loop(job), name=f"scheduler:{job.name}")
            )
        logger.info(
            f"[调度器] 已启动，共 {len(self._jobs)} 个任务: "
            f"{[j.name for j in self._jobs]}"
        )

    async def stop(self) -> None:
        """停止调度器并取消所有任务协程。"""
        if not self._running:
            return
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        logger.info("[调度器] 已停止")

    async def run_once(self, name: str) -> None:
        """立即执行指定任务一次（便于手动触发 / 测试）。"""
        for job in self._jobs:
            if job.name == name:
                await self._execute(job)
                return
        raise KeyError(f"未找到定时任务: {name}")

    # ------------------------------------------------------------------
    # 内部执行
    # ------------------------------------------------------------------

    async def _execute(self, job: ScheduledJob) -> None:
        started = datetime.now()
        try:
            await job.func()
            elapsed = (datetime.now() - started).total_seconds()
            logger.info(f"[调度器] 任务执行完成: {job.name}, 耗时={elapsed:.2f}s")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"[调度器] 任务执行失败: {job.name}, error={exc}")

    async def _loop(self, job: ScheduledJob) -> None:
        if job.run_on_startup:
            # 稍作延迟，等待应用完成启动（连接池 / 中间件就绪）
            await asyncio.sleep(job.startup_delay_seconds)
            await self._execute(job)

        while self._running:
            delay = job.next_delay_seconds(datetime.now())
            try:
                await asyncio.sleep(max(delay, 1.0))
            except asyncio.CancelledError:
                raise
            if not self._running:
                break
            await self._execute(job)
