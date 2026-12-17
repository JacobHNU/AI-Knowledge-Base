# 前后端登录功能测试说明

## 📋 功能说明

### Token存储策略
- **Cookie存储**：主要存储方式，存储JWT Token
- **LocalStorage存储**：备用存储方式，存储用户信息

### 认证流程
1. 用户登录 → 后端返回JWT Token
2. 前端将Token保存到Cookie
3. 前端从Cookie读取Token
4. 将Token添加到Authorization Header
5. 后端从Header读取Token并验证

---

## 🔧 后端配置

### 已完成的配置

#### 1. Spring Security配置（无Session）
```java
// SecurityConfig.java
.sessionManagement(session -> session
    .sessionCreationPolicy(SessionCreationPolicy.STATELESS)) // 无状态，不使用Session
```

#### 2. JWT认证过滤器
```java
// JwtAuthenticationFilter.java
- 从Authorization Header读取Token
- 解析Token并验证
- 将用户信息设置到ThreadLocal上下文
- 请求结束后清理上下文
```

#### 3. 接口路径
```
登录接口: /api/auth/auth/login
用户信息: /api/auth/auth/me
```

---

## 🎯 前端配置

### 已完成的配置

#### 1. Cookie管理（`utils/cookie.ts`）
```typescript
// 保存Token到Cookie
cookieManager.set('access_token', token, {
  expires: 7,           // 7天过期
  path: '/',             // 所有路径可用
  sameSite: 'lax',      // 防止CSRF
});
```

#### 2. Token存储（`utils/token-storage.ts`）
```typescript
// 登录成功后保存Token
saveToken(loginResponse: LoginResponse) {
  // 保存到Cookie（主要）
  cookieManager.set('access_token', accessToken);

  // 保存到LocalStorage（备用）
  localStorage.setItem('access_token', accessToken);
}

// 获取Token（优先从Cookie）
getAccessToken(): string | null {
  return cookieManager.get('access_token') ||
         localStorage.getItem('access_token');
}
```

#### 3. Axios拦截器（`services/request.ts`）
```typescript
// 请求拦截器：从Cookie读取Token并添加到Header
request.interceptors.request.use((config) => {
  const authHeader = tokenStorage.getAuthorizationHeader();
  if (authHeader) {
    config.headers.Authorization = authHeader;
  }
  return config;
});
```

---

## ✅ 测试步骤

### 步骤1：测试登录接口

```bash
curl -X POST http://localhost:8080/api/auth/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "<YOUR_PASSWORD>"}'
```

**预期响应：**
```json
{
  "code": 200,
  "message": "操作成功",
  "data": {
    "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "refreshToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "tokenType": "Bearer",
    "expiresIn": 7200,
    "userInfo": {
      "userId": 1000000000000000001,
      "username": "admin",
      "nickname": "系统管理员"
    }
  },
  "timestamp": 1715905600000
}
```

### 步骤2：手动保存Token到Cookie

在浏览器控制台执行：
```javascript
// 保存Token到Cookie（7天过期）
document.cookie = "access_token=<your_access_token>; path=/; max-age=604800; SameSite=Lax";

// 验证Cookie已保存
console.log(document.cookie);
```

### 步骤3：测试获取用户信息接口

```bash
curl -X GET http://localhost:8080/api/auth/auth/me \
  -H "Authorization: Bearer <your_access_token>"
```

**预期响应：**
```json
{
  "code": 200,
  "message": "操作成功",
  "data": {
    "id": 1000000000000000001,
    "username": "admin",
    "realName": "系统管理员",
    "email": "admin@company.com",
    "avatar": "https://api.dicebear.com/7.x/avataaars/svg?seed=admin"
  },
  "timestamp": 1715905600000
}
```

### 步骤4：使用测试页面

访问：`http://localhost:3002/test-login.html`

测试页面包含完整的功能测试：
1. ✅ 登录并保存Token到Cookie
2. ✅ 从Cookie读取Token
3. ✅ 添加Token到Authorization Header
4. ✅ 调用/me接口获取用户信息

---

## 🐛 调试方法

### 1. 检查Cookie是否保存成功

在浏览器控制台执行：
```javascript
// 查看所有Cookie
console.log(document.cookie);

// 查看特定Cookie
const getCookie = (name) => {
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  return parts.length === 2 ? parts.pop().split(';').shift() : null;
};
console.log('access_token:', getCookie('access_token'));
```

### 2. 检查Token是否添加到Header

在浏览器开发者工具中：
1. 打开Network标签
2. 找到 `/api/auth/auth/me` 请求
3. 查看Request Headers
4. 确认 `Authorization: Bearer xxx` 存在

### 3. 查看后端日志

```bash
# 查看用户权限服务日志
tail -f kb-user-auth/logs/kb-user-auth.log

# 查看网关日志
tail -f kb-gateway/logs/kb-gateway.log
```

---

## 📝 验证清单

- [ ] 后端生成真实JWT Token（不是mock token）
- [ ] 前端登录成功后保存Token到Cookie
- [ ] 前端从Cookie读取Token
- [ ] 前端将Token添加到Authorization Header
- [ ] 后端从Header读取Token
- [ ] 后端验证Token并解析用户信息
- [ ] 后端将用户信息设置到上下文
- [ ] /me接口从上下文获取用户信息
- [ ] 返回正确的用户信息

---

## 🔑 关键点

1. **不使用Session**：后端配置`SessionCreationPolicy.STATELESS`
2. **Token存储在Cookie**：用于跨请求持久化
3. **从Cookie读取Token**：前端读取后添加到Header
4. **后端从Header读取**：不依赖Cookie自动携带
5. **Authorization Header**：`Bearer <token>`格式

---

## 📞 问题排查

### 问题：Cookie没有保存
**原因**：可能是CORS或Cookie配置问题
**解决**：检查CORS配置和Cookie属性

### 问题：Header中没有Token
**原因**：Cookie读取失败或拦截器问题
**解决**：检查浏览器控制台的调试日志

### 问题：后端401错误
**原因**：Token无效或已过期
**解决**：重新登录获取新Token

### 问题：后端无法从Header读取Token
**原因**：Header名称或格式错误
**解决**：确认使用`Authorization: Bearer <token>`格式
