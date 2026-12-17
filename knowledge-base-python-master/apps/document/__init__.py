"""文档模块 —— 知识库系统中最大的功能模块。

负责管理文档、分类、标签、评论、点赞、审核、版本、分享、
访问记录、收藏和文件元数据等全部文档相关业务。

数据存储：
  - MySQL kb_document 数据库（SQLAlchemy ORM，含 11 张业务表）
  - MongoDB knowledge_base 数据库（Motor 异步驱动，文档正文 + 自动保存历史）
  - S3 兼容对象存储（MinIO / RustFS，文件实体存储）
"""
