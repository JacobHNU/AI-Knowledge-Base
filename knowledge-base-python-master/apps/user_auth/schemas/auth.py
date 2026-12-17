"""
认证相关的 Pydantic 数据校验模型（Auth Schemas）

对应 Java AuthController 中的 DTO/VO 类：
- LoginDTO: 登录请求体
- RegisterDTO: 注册请求体
- LoginVO: 登录返回体（含 Token）
- TokenRefreshDTO: Token 刷新请求
- TokenValidateVO: Token 校验返回
- PasswordResetSendCodeDTO: 发送重置验证码请求
- PasswordResetVerifyCodeDTO: 验证重置验证码请求
- PasswordResetDTO: 密码重置请求
- ChangePasswordDTO: 修改密码请求
- EmailVerifyDTO: 邮箱验证请求
"""
from typing import Optional
from pydantic import BaseModel, EmailStr, Field


class LoginDTO(BaseModel):
    """
    登录请求 DTO

    对应用户登录时提交的用户名和密码。
    """
    username: str = Field(
        ..., min_length=1, max_length=50,
        description="登录用户名"
    )
    password: str = Field(
        ..., min_length=1, max_length=100,
        description="登录密码（明文，传输层需要 HTTPS 保护）"
    )


class RegisterDTO(BaseModel):
    """
    注册请求 DTO

    与 Java RegisterDTO 完全一致，所有字段校验规则对齐。
    """
    username: str = Field(
        ..., min_length=4, max_length=20,
        description="注册用户名（4-20字符）"
    )
    password: str = Field(
        ..., min_length=6, max_length=50,
        description="注册密码（6-50字符）"
    )
    confirmPassword: str = Field(
        ..., min_length=1,
        description="确认密码（需与 password 一致）"
    )
    email: EmailStr = Field(
        ..., description="电子邮箱（必填）"
    )
    realName: str = Field(
        ..., max_length=50,
        description="真实姓名（必填，最多50字符）"
    )
    phone: Optional[str] = Field(
        None, max_length=20,
        description="手机号码（可选）"
    )
    teamId: Optional[str] = Field(
        None, description="团队空间ID"
    )


class LoginVO(BaseModel):
    """
    登录成功返回体 VO

    包含 JWT 访问令牌、刷新令牌及相关信息。
    """
    access_token: str = Field(description="JWT 访问令牌")
    refresh_token: str = Field(description="JWT 刷新令牌")
    token_type: str = Field(
        default="Bearer", description="令牌类型，固定为 Bearer"
    )
    expires_in: int = Field(description="令牌过期秒数")
    user: Optional[dict] = Field(
        None, description="当前登录用户基本信息"
    )


class TokenRefreshDTO(BaseModel):
    """
    Token 刷新请求 DTO

    使用刷新令牌换取新的访问令牌。
    """
    refresh_token: str = Field(description="当前有效的刷新令牌")


class TokenValidateVO(BaseModel):
    """
    Token 校验返回体 VO

    用于外部服务校验 Token 有效性的返回格式。
    """
    valid: bool = Field(description="Token 是否有效")
    user_id: Optional[int] = Field(None, description="用户ID（Token有效时返回）")
    username: Optional[str] = Field(None, description="用户名（Token有效时返回）")


class PasswordResetSendCodeDTO(BaseModel):
    """
    发送密码重置验证码请求 DTO

    输入注册邮箱，系统向该邮箱发送 6 位验证码。
    """
    email: EmailStr = Field(description="接收验证码的邮箱地址")


class PasswordResetVerifyCodeDTO(BaseModel):
    """
    验证密码重置验证码请求 DTO

    输入邮箱和收到的 6 位验证码，验证是否匹配。
    """
    email: EmailStr = Field(description="邮箱地址")
    code: str = Field(
        ..., min_length=6, max_length=6,
        description="6位数字验证码"
    )


class PasswordResetDTO(BaseModel):
    """
    密码重置请求 DTO

    验证通过后，提交新密码完成重置。
    """
    email: EmailStr = Field(description="邮箱地址")
    code: str = Field(
        ..., min_length=6, max_length=6,
        description="已验证通过的6位验证码"
    )
    new_password: str = Field(
        ..., min_length=6, max_length=100,
        description="新密码（最少6字符）"
    )


class ChangePasswordDTO(BaseModel):
    """
    修改密码请求 DTO

    已登录用户修改密码时需要提供原密码和新密码。
    """
    old_password: str = Field(description="当前（旧）密码")
    new_password: str = Field(
        ..., min_length=6, max_length=100,
        description="新密码（最少6字符）"
    )


class EmailVerifyDTO(BaseModel):
    """
    邮箱验证请求 DTO

    用于验证邮箱地址的所有权，传入邮件中的验证令牌。
    """
    token: str = Field(description="邮箱验证令牌")
