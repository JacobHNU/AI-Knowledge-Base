"""
雪花算法 ID 生成器 (Snowflake ID Generator)。

─────────────────────────────────────────────────────────────
模块定位：
  本模块实现 Twitter Snowflake 分布式唯一 ID 生成算法，为所有数据库实体
  提供全局唯一的主键 ID，替代传统的数据库自增 ID。

Java 对标关系：
  | Python 组件            | Java 组件                  | 说明              |
  |------------------------|----------------------------|-------------------|
  | SnowflakeIdGenerator   | SnowflakeIdGenerator       | 算法实现          |
  | id_generator (全局实例) | @Bean + @Autowired         | 全局单例          |

为什么选用 Snowflake 而非数据库自增 ID？
  1. 分布式友好：无需数据库序列，每个服务实例独立生成 ID
  2. 趋势递增：ID 整体按时间趋势递增，对数据库 B+Tree 索引友好
  3. 高性能：纯内存计算，不涉及 I/O，毫秒级可产生数千个 ID
  4. 信息内嵌：可从 ID 中提取生成时间戳（用于排序和调试）

ID 结构（64 bits）：
  ┌─┬───────────────────────────┬───────────┬───────────┬────────────────┐
  │0│      41 bits 时间戳        │ 5 bits    │ 5 bits    │  12 bits       │
  │ │     (毫秒级，69年)         │ 数据中心ID │ 机器ID    │  序列号         │
  └─┴───────────────────────────┴───────────┴───────────┴────────────────┘
   bit 63 (符号位，始终为0，保证 ID 为正数)
   bit 62-22 (41位，毫秒时间戳，偏移量 2024-01-01 00:00:00 UTC)
   bit 21-17 (5位，数据中心ID，0-31)
   bit 16-12 (5位，工作机器ID，0-31)
   bit 11-0  (12位，同毫秒内序列号，0-4095)

理论上限：
  - 每个数据中心最多 32 台机器
  - 每台机器每毫秒最多产生 4096 个 ID
  - 每秒理论峰值：4096 * 1000 = 4,096,000 个 ID
  - 可用年限：~69年（从 START_TIMESTAMP 起算）

时钟回拨处理策略：
  本实现采用"容忍 + 等待"策略：
  1. 时钟回拨 <= 5ms：等待至时间追上，继续生成 ID
  2. 时钟回拨 > 5ms：抛出 RuntimeError，拒绝生成 ID
  这个策略平衡了可用性和数据正确性。
─────────────────────────────────────────────────────────────
"""
import time
import threading

from loguru import logger


class SnowflakeIdGenerator:
    """
    雪花算法分布式唯一 ID 生成器。

    采用 Twitter Snowflake 算法的经典实现，支持多数据中心和多机器部署。

    Attributes:
        START_TIMESTAMP: 起始时间戳（2024-01-01 00:00:00 UTC），用于压缩时间位宽
        DATACENTER_ID_BITS: 数据中心ID的位数（5位）
        WORKER_ID_BITS: 工作机器ID的位数（5位）
        SEQUENCE_BITS: 序列号的位数（12位）
    """

    # 起始时间戳：2024-01-01 00:00:00 UTC（毫秒）
    # 此值用于对当前时间戳取偏移量，使41位时间戳能用到 2093 年左右
    START_TIMESTAMP = 1704067200000  # 2024-01-01 00:00:00 UTC

    # 各部分位数定义
    DATACENTER_ID_BITS = 5    # 数据中心ID：5位，范围 0-31
    WORKER_ID_BITS = 5        # 机器ID：5位，范围 0-31
    SEQUENCE_BITS = 12        # 序列号：12位，范围 0-4095

    # 计算各部分最大值（掩码）
    MAX_DATACENTER_ID = (1 << DATACENTER_ID_BITS) - 1    # 31
    MAX_WORKER_ID = (1 << WORKER_ID_BITS) - 1            # 31
    MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1              # 4095

    # 计算各部分在最终 ID 中的左移位数
    WORKER_ID_SHIFT = SEQUENCE_BITS                                      # 12
    DATACENTER_ID_SHIFT = SEQUENCE_BITS + WORKER_ID_BITS                 # 17
    TIMESTAMP_SHIFT = SEQUENCE_BITS + WORKER_ID_BITS + DATACENTER_ID_BITS  # 22

    # 全局单例相关
    _instance = None
    _lock = threading.Lock()  # 类级别的锁，用于单例创建

    def __init__(self, datacenter_id: int = 1, worker_id: int = 1):
        """
        初始化 Snowflake ID 生成器。

        Args:
            datacenter_id: 数据中心ID（0-31），标识部署的数据中心
            worker_id: 工作机器ID（0-31），标识数据中心内的具体机器

        Raises:
            ValueError: 当 datacenter_id 或 worker_id 超出有效范围时

        注意：不同机器实例必须使用不同的 (datacenter_id, worker_id) 组合，
        否则会产生重复 ID。在生产环境中应通过环境变量或配置中心动态分配。
        """
        # 参数校验：确保数据中心ID和机器ID在有效范围内
        if datacenter_id > self.MAX_DATACENTER_ID or datacenter_id < 0:
            raise ValueError(f"datacenter_id must be 0-{self.MAX_DATACENTER_ID}")
        if worker_id > self.MAX_WORKER_ID or worker_id < 0:
            raise ValueError(f"worker_id must be 0-{self.MAX_WORKER_ID}")

        self.datacenter_id = datacenter_id
        self.worker_id = worker_id
        self.sequence = 0                     # 序列号从0开始
        self.last_timestamp = -1              # 上次生成 ID 的时间戳，-1 表示尚未生成过
        self._lock = threading.Lock()         # 实例级别的锁，保证线程安全

        logger.info(
            f"雪花算法 ID 生成器已初始化: datacenter_id={datacenter_id}, "
            f"worker_id={worker_id}, start_timestamp={self.START_TIMESTAMP}"
        )

    @classmethod
    def get_instance(cls, datacenter_id: int = 1, worker_id: int = 1) -> "SnowflakeIdGenerator":
        """
        获取 SnowflakeIdGenerator 的单例实例（双重检查锁定）。

        线程安全的单例模式实现：
        - 外层 if：快速路径，避免大多数情况下的锁竞争
        - 内层 if + with lock：保证只会创建一个实例

        Args:
            datacenter_id: 数据中心ID（仅首次创建时使用）
            worker_id: 工作机器ID（仅首次创建时使用）

        Returns:
            SnowflakeIdGenerator: 全局唯一实例
        """
        if cls._instance is None:
            with cls._lock:
                # 双重检查：在获取锁后再次检查，防止在等待锁期间其他线程已创建实例
                if cls._instance is None:
                    cls._instance = cls(datacenter_id, worker_id)
        return cls._instance

    def _current_millis(self) -> int:
        """
        获取当前系统时间的毫秒表示。

        time.time() 返回浮点秒数（精度到微秒），乘以 1000 转换为毫秒。

        Returns:
            int: 当前 UTC 时间的毫秒数
        """
        return int(time.time() * 1000)

    def _wait_next_millis(self, last_timestamp: int) -> int:
        """
        等待直到系统时间超过上次记录的时间戳。

        适用于同毫秒内序列号用尽（达到 4095）的场景。
        忙等待（busy-loop）直到时钟推进到下一毫秒。

        Args:
            last_timestamp: 上次生成 ID 时的毫秒时间戳

        Returns:
            int: 一个新的毫秒时间戳（严格大于 last_timestamp）
        """
        timestamp = self._current_millis()
        while timestamp <= last_timestamp:
            timestamp = self._current_millis()
        return timestamp

    def next_id(self) -> int:
        """
        生成下一个全局唯一的 Snowflake ID。

        核心算法流程：
        1. 获取当前毫秒时间戳
        2. 处理时钟回拨（如果当前时间 < 上次时间）
        3. 序列号处理：
           - 同一毫秒内：序列号递增
           - 序列号用尽：等待下一毫秒
           - 不同毫秒：序列号归零
        4. 组装最终 ID：时间戳 << 22 | 数据中心 << 17 | 机器 << 12 | 序列号

        线程安全：通过实例级别的 threading.Lock() 保证。

        Returns:
            int: 64位的全局唯一 ID

        Raises:
            RuntimeError: 当系统时钟回拨超过5ms且无法恢复时

        ID 生成示例：
          输入: datacenter_id=1, worker_id=1
          输出: 1234567890123456789
          解析: [时间戳偏移: ~300000000][数据中心: 1][机器: 1][序列号: 0]
        """
        with self._lock:
            timestamp = self._current_millis()

            # ── 时钟回拨检测与处理 ──
            # 时钟回拨可能由 NTP 时间同步、虚拟机暂停恢复等导致
            if timestamp < self.last_timestamp:
                drift = self.last_timestamp - timestamp
                # 策略1：小幅回拨（<=5ms）等待追回
                if drift <= 5:
                    logger.warning(
                        f"检测到时钟回拨 {drift}ms（<=5ms，容忍范围内），"
                        f"正在等待时间追回..."
                    )
                    time.sleep(drift / 1000.0)
                    timestamp = self._current_millis()
                # 策略2：等待后仍未恢复，或回拨过大，拒绝生成
                if timestamp < self.last_timestamp:
                    logger.error(
                        f"时钟回拨超过容忍范围: 上次={self.last_timestamp}, "
                        f"当前={timestamp}, 差值={self.last_timestamp - timestamp}ms"
                    )
                    raise RuntimeError(
                        f"Clock moved backwards. Refusing to generate id for {drift}ms"
                    )

            # ── 序列号处理 ──
            if timestamp == self.last_timestamp:
                # 同一毫秒内：序列号递增（& MAX_SEQUENCE 实现取模回绕）
                self.sequence = (self.sequence + 1) & self.MAX_SEQUENCE
                if self.sequence == 0:
                    # 序列号在4096次后回绕到0 → 本毫秒内 ID 用尽，等待下一毫秒
                    timestamp = self._wait_next_millis(self.last_timestamp)
            else:
                # 新的毫秒：序列号从0重新开始
                self.sequence = 0

            # 记录本次生成使用的时间戳
            self.last_timestamp = timestamp

            # ── 组装最终 ID ──
            # 通过位或运算将四部分拼接为 64 位整数
            generated_id = (
                ((timestamp - self.START_TIMESTAMP) << self.TIMESTAMP_SHIFT)
                | (self.datacenter_id << self.DATACENTER_ID_SHIFT)
                | (self.worker_id << self.WORKER_ID_SHIFT)
                | self.sequence
            )

            logger.debug(
                f"生成 Snowflake ID: {generated_id} "
                f"(timestamp={timestamp}, dc={self.datacenter_id}, "
                f"worker={self.worker_id}, seq={self.sequence})"
            )
            return generated_id

    def next_id_str(self) -> str:
        """
        生成下一个 ID 并转换为字符串格式。

        适用于需要字符串 ID 的场景（如对外 API 返回）。

        Returns:
            str: 雪花算法 ID 的字符串表示
        """
        return str(self.next_id())


# ─────────────────────────────────────────────
# 全局默认实例
# 使用默认的 datacenter_id=1, worker_id=1
# 在多机器部署时，应通过环境变量为每个实例分配不同的 worker_id
# ─────────────────────────────────────────────
logger.info("正在初始化全局 Snowflake ID 生成器 (datacenter_id=1, worker_id=1)...")
id_generator = SnowflakeIdGenerator()
logger.info("全局 Snowflake ID 生成器已就绪")
