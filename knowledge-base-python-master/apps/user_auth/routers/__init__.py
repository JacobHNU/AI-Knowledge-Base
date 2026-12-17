"""User auth routers."""
from .auth_router import router as auth_router
from .user_router import router as user_router
from .role_router import router as role_router
from .permission_router import router as permission_router
from .team_router import router as team_router

__all__ = [
    "auth_router",
    "user_router",
    "role_router",
    "permission_router",
    "team_router",
]
