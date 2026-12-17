"""文件管理模块路由集合。

导出所有 File 子模块的路由器对象，供 main.py 注册使用。
包含以下子模块:
  - file_router:          文件上传/下载/预览/流媒体管理
  - file_category_router: 文件分类管理（kb_file.tb_category）
"""
from .file_router import router as file_router
from .file_category_router import router as file_category_router

__all__ = [
    "file_router",
    "file_category_router",
]
