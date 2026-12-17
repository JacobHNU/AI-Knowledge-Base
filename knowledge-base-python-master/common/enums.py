"""
公共枚举定义 - 系统中所有枚举类型集中管理。

─────────────────────────────────────────────────────────────
模块定位：
  本模块统一定义企业知识库系统中所有枚举值，包括 IntEnum（数据库存储）
  和字符串常量类（用于事件类型等），避免代码中出现魔法数字和魔法字符串。

Java 对标关系：
  | Python 类             | Java 类                          | 说明                      |
  |-----------------------|----------------------------------|---------------------------|
  | DocumentStatus(IntEnum) | DocumentStatus enum              | 文档状态                   |
  | UserStatus(IntEnum)     | UserStatus enum                  | 用户状态                   |
  | UserType(IntEnum)       | UserType / UserRole enum         | 用户角色/类型              |
  | OperationType(IntEnum)  | OperationType enum               | 操作日志类型               |
  | ReviewResult(IntEnum)   | ReviewResult enum                | 审核结果                   |
  | DocumentType(IntEnum)   | DocumentType enum                | 文档类型                   |
  | TagType(IntEnum)        | TagType enum                     | 标签类型                   |
  | ShareType(IntEnum)      | ShareType enum                   | 分享方式                   |
  | LikeTargetType(IntEnum) | LikeTargetType enum              | 点赞目标类型               |
  | ReviewEventType (class) | ReviewEventType (string constants)| 审核事件类型（字符串常量）|
  | StatisticsEventType     | StatisticsEventType              | 统计事件类型（字符串常量）|
  | NotificationType        | NotificationType                 | 通知类型（字符串常量）    |
  | NotificationChannel     | NotificationChannel              | 通知渠道（字符串常量）    |
  | FileStorageType         | FileStorageType                  | 文件存储方式（字符串常量）|

枚举设计原则：
  1. IntEnum vs 字符串常量类：
     - IntEnum：枚举值映射为整数，直接存入 MySQL INT 字段
     - 字符串常量类：用于 Kafka 消息、事件标识等需要人类可读的场景
  2. 数值型枚举采用从0开始的连续整数，与 Java 端完全对齐
  3. 每个枚举都有明确的业务语义注释

枚举值对照表：
  DocumentStatus:
    0-DRAFT          草稿状态，仅创建者和有权限的编辑者可见
    1-PUBLISHED      已发布，所有有权限用户可见
    2-ARCHIVED       已归档，只读，不可编辑
    3-PENDING_REVIEW 待审核，提交审核中

  UserStatus:
    0-DISABLED       已禁用，无法登录
    1-NORMAL         正常，可正常使用系统
    2-LOCKED         已锁定，密码错误次数过多导致

  UserType:
    0-SUPER_ADMIN    超级管理员，最高权限
    1-KNOWLEDGE_ADMIN 知识库管理员，管理知识库内容
    2-CONTENT_ADMIN   内容管理员，管理文档内容
    3-TEAM_LEADER     团队负责人，管理团队成员
    4-CONTRIBUTOR     贡献者，可创建和编辑文档
    5-VIEWER          访客，仅有查看权限

  OperationType:
    1-QUERY    查询操作
    2-CREATE   创建操作
    3-UPDATE   更新操作
    4-DELETE   删除操作
    5-EXPORT   导出操作
    6-IMPORT   导入操作
    7-LOGIN    登录操作
    8-LOGOUT   登出操作
    9-REVIEW   审核操作
    10-OTHER   其他操作

  ReviewResult:
    0-PENDING   待审核
    1-APPROVED  已通过
    2-REJECTED  已驳回

  DocumentType:
    1-ARTICLE   富文本文章（在线编辑器创建）
    2-FILE      上传的文件（PDF、Word 等）

  TagType:
    0-SYSTEM    系统预置标签（管理员创建）
    1-USER      用户自定义标签

  ShareType:
    1-LINK      通过链接分享（任何人可通过链接访问）
    2-PASSWORD  通过密码分享（需要输入密码才能访问）

  LikeTargetType:
    1-DOCUMENT  点赞目标为文档
    2-COMMENT   点赞目标为评论
─────────────────────────────────────────────────────────────
"""
from enum import IntEnum


class DocumentStatus(IntEnum):
    """
    文档状态枚举。

    定义文档在生命周期中的各个阶段状态。
    在 Java 中对应 DocumentStatus enum。

    状态流转：
      DRAFT → PENDING_REVIEW → PUBLISHED → ARCHIVED
                ↓
              REJECTED → DRAFT
    """
    DRAFT = 0           # 草稿：仅创建者可见，可随意编辑
    PUBLISHED = 1       # 已发布：正式对外可见，需审核后方可修改
    ARCHIVED = 2        # 已归档：只读状态，不可再编辑，保留历史
    PENDING_REVIEW = 3  # 待审核：已提交但尚未通过审核


class UserStatus(IntEnum):
    """
    用户状态枚举。

    管理用户账号的激活状态。
    在 Java 中对应 UserStatus enum。
    """
    DISABLED = 0  # 已禁用：管理员手动禁用，无法登录
    NORMAL = 1    # 正常：可正常登录和使用系统
    LOCKED = 2    # 已锁定：因多次登录失败被临时锁定，通常一段时间后自动解锁


class UserType(IntEnum):
    """
    用户类型/角色枚举。

    定义系统的 RBAC 角色层级。数字越小权限越高。
    在 Java 中对应 UserType 或 RoleEnum。

    权限层级（从高到低）：
      SUPER_ADMIN > KNOWLEDGE_ADMIN > CONTENT_ADMIN > TEAM_LEADER > CONTRIBUTOR > VIEWER
    """
    SUPER_ADMIN = 0     # 超级管理员：系统最高权限，可管理所有资源和用户
    KNOWLEDGE_ADMIN = 1 # 知识库管理员：管理知识库配置、分类、标签等
    CONTENT_ADMIN = 2   # 内容管理员：管理文档内容，审核文档
    TEAM_LEADER = 3     # 团队负责人：管理团队范围内的文档和成员
    CONTRIBUTOR = 4     # 贡献者：可创建、编辑文档，但不可管理他人
    VIEWER = 5          # 访客：仅可查看已发布的文档


class OperationType(IntEnum):
    """
    操作类型枚举。

    用于操作日志记录，标识用户执行了何种操作。
    在 Java 中对应 OperationType enum。

    使用场景：sys_operation_log 表的 operation_type 字段。
    """
    QUERY = 1     # 查询：读取操作
    CREATE = 2    # 创建：新增操作
    UPDATE = 3    # 更新：修改操作
    DELETE = 4    # 删除：移除操作
    EXPORT = 5    # 导出：数据导出操作
    IMPORT = 6    # 导入：数据导入操作
    LOGIN = 7     # 登录：用户登录
    LOGOUT = 8    # 登出：用户登出
    REVIEW = 9    # 审核：文档审核操作
    OTHER = 10    # 其他：不属于以上分类的操作


class ReviewResult(IntEnum):
    """
    审核结果枚举。

    用于文档审核流程的记录。
    在 Java 中对应 ReviewResult enum。
    """
    PENDING = 0   # 待审核：已提交但尚未处理
    APPROVED = 1  # 已通过：审核通过
    REJECTED = 2  # 已驳回：审核未通过，需要修改后重新提交


class ReviewEventType:
    """
    审核事件类型（字符串常量类）。

    用于 Kafka 消息或事件总线的 topic/event_type 字段。
    在 Java 中对应字符串常量或 enum。

    使用方式：ReviewEventType.SUBMITTED
    """
    SUBMITTED = "SUBMITTED"  # 已提交审核
    APPROVED = "APPROVED"    # 审核通过
    REJECTED = "REJECTED"    # 审核驳回


class StatisticsEventType:
    """
    统计事件类型（字符串常量类）。

    用于记录和聚合用户行为统计数据。
    在 Java 中对应 StatisticsEventType 字符串常量。

    这些事件通常通过消息队列异步处理，最终聚合到 statistics 数据库。
    """
    VIEW = "VIEW"          # 浏览：用户查看了文档
    LIKE = "LIKE"          # 点赞：用户点赞了文档
    FAVORITE = "FAVORITE"  # 收藏：用户收藏了文档
    COMMENT = "COMMENT"    # 评论：用户发表了评论
    CREATE = "CREATE"      # 创建：用户创建了文档


class DocumentType(IntEnum):
    """
    文档类型枚举。

    区分文档的创建来源和存储形式。
    在 Java 中对应 DocumentType enum。
    """
    ARTICLE = 1  # 文章：通过在线编辑器创建的富文本文档
    FILE = 2     # 文件：上传的附件文件（PDF、Word、Excel 等）


class TagType(IntEnum):
    """
    标签类型枚举。

    区分标签的来源（系统预置 vs 用户自定义）。
    在 Java 中对应 TagType enum。
    """
    SYSTEM = 0  # 系统标签：由管理员创建，所有用户可使用
    USER = 1    # 用户标签：由普通用户创建，仅创建者可见


class ShareType(IntEnum):
    """
    分享方式枚举。

    定义文档外部分享的访问控制方式。
    在 Java 中对应 ShareType enum。
    """
    LINK = 1      # 链接分享：生成唯一链接，知道链接即可访问
    PASSWORD = 2  # 密码分享：生成链接 + 访问密码，需要输入密码才能访问


class NotificationType:
    """
    通知类型（字符串常量类）。

    定义系统通知消息的分类，用于前端展示不同的通知卡片样式。
    在 Java 中对应 NotificationType 字符串常量。
    """
    SYSTEM = "system"    # 系统通知：系统公告、维护通知等
    COMMENT = "comment"  # 评论通知：有人评论了你的文档
    MENTION = "mention"  # 提及通知：有人在文档或评论中 @ 了你
    REVIEW = "review"    # 审核通知：文档审核结果通知
    LIKE = "like"        # 点赞通知：有人点赞了你的内容


class NotificationChannel:
    """
    通知渠道（字符串常量类）。

    定义消息通知的发送渠道。
    在 Java 中对应 NotificationChannel 字符串常量。
    可用于通知偏好设置中让用户选择接收通知的方式。
    """
    EMAIL = "EMAIL"      # 邮件通知
    SMS = "SMS"          # 短信通知
    WECHAT = "WECHAT"    # 微信通知（企业微信或公众号）
    SYSTEM = "SYSTEM"    # 站内通知（系统内消息中心）
    BROWSER = "BROWSER"  # 浏览器通知（Web Push Notification）


class LikeTargetType(IntEnum):
    """
    点赞目标类型枚举。

    用于点赞系统，标识点赞的是文档还是评论。
    在 Java 中对应 LikeTargetType enum。
    """
    DOCUMENT = 1  # 点赞文档
    COMMENT = 2   # 点赞评论


class FileStorageType:
    """
    文件存储方式（字符串常量类）。

    定义文件上传后的存储后端类型。
    在 Java 中对应 FileStorageType 或 StorageProvider enum。
    用于文件服务的策略模式：根据此类型选择对应的存储适配器。
    """
    LOCAL = "LOCAL"    # 本地存储：文件存储在服务器本地磁盘
    S3 = "S3"          # S3 存储：兼容 Amazon S3 协议的对象存储（MinIO、阿里云 OSS 等）
    RUSTFS = "RUSTFS"  # RustFS：自研的高性能分布式文件系统
