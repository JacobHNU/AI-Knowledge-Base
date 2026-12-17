# 代理配置说明

## 问题说明

你看到的URL是 `http://localhost:3002/api/auth/auth/login`，这是**完全正常**的！

### 为什么是3002而不是8080？

这是Vite代理的工作原理：

```
浏览器                  Vite开发服务器              后端服务器
  ↓                         ↓                          ↓
http://localhost:3002  →  代理转发  →  http://localhost:8080
/api/auth/auth/login                 /api/auth/auth/login
```

**关键点：**
1. 浏览器只能看到前端服务器（3002端口）
2. Vite代理在服务器端透明地将请求转发到后端（8080端口）
3. 对浏览器来说，所有请求都是同源的（localhost:3002）
4. 这避免了CORS跨域问题

## 验证代理是否工作

### 方法1：查看网络请求

1. 打开浏览器开发者工具（F12）
2. 切换到Network标签
3. 发起一个API请求
4. 查看请求详情：
   - Request URL: `http://localhost:3002/api/...`（正常）
   - 如果看到`Remote Address: [::1]:8080`，说明代理成功了！

### 方法2：使用测试页面

访问：`http://localhost:3002/proxy-test.html`

这个页面会测试：
- 当前URL信息
- 代理请求是否正常
- 直接请求后端会失败（证明需要代理）

### 方法3：查看Vite控制台

启动开发服务器后，控制台会显示代理日志：

```
🔄 Proxying: POST /api/auth/auth/login -> http://localhost:8080/api/auth/auth/login
✅ Proxy response: 200 /api/auth/auth/login
```

## 如果确实需要直接访问8080端口

### 选项1：配置后端CORS（不推荐用于开发）

后端需要添加：

**Spring Boot:**
```java
@Configuration
public class WebConfig implements WebMvcConfigurer {
    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/api/**")
            .allowedOrigins("http://localhost:3002")
            .allowedMethods("*")
            .allowedHeaders("*")
            .allowCredentials(true);
    }
}
```

然后修改前端配置：
```typescript
// src/services/request.ts
const request = axios.create({
  baseURL: 'http://localhost:8080/api', // 直接访问后端
  withCredentials: true,
});
```

**缺点：**
- 失去了代理的优势
- 生产环境配置不同
- 需要额外的CORS配置

### 选项2：使用代理（推荐）

**优点：**
- 开发环境与生产环境一致
- 不需要CORS配置
- 更安全，不暴露后端端口
- 可以在代理中添加认证、日志等

## 当前配置总结

✅ **前端端口**: 3002
✅ **后端端口**: 8080
✅ **代理规则**: `/api/*` → `http://localhost:8080/api/*`
✅ **后端状态**: 已验证运行正常

## 常见问题

### Q: 我在浏览器中看到的是3002端口，这是否正确？
**A:** 是的！这是代理的正常行为。实际的后端请求发生在8080端口，但对浏览器是透明的。

### Q: 如何确认请求真的到了后端？
**A:**
1. 查看Network标签中的Remote Address
2. 查看Vite控制台的代理日志
3. 查看后端服务器的日志

### Q: 生产环境怎么办？
**A:** 生产环境通常使用Nginx等反向代理，配置类似：
```nginx
location /api/ {
    proxy_pass http://backend:8080/api/;
}
```

### Q: 我想看到真实的8080端口怎么办？
**A:** 你可以：
1. 直接访问后端API（会有CORS问题）
2. 查看浏览器开发者工具中的Remote Address
3. 查看后端服务器日志

## 测试步骤

1. **确保后端运行**
```bash
curl http://localhost:8080/api/auth/auth/login
# 应该返回200状态码
```

2. **启动前端开发服务器**
```bash
npm run dev
```

3. **访问测试页面**
```
http://localhost:3002/proxy-test.html
```

4. **查看代理日志**
在Vite控制台应该看到：
```
🔄 Proxying: POST /api/auth/auth/login -> http://localhost:8080/api/auth/auth/login
```

5. **检查浏览器Network**
- Request URL应该是`http://localhost:3002/api/...`
- Remote Address应该显示`[::1]:8080`或其他8080端口的地址

## 结论

当前配置是**正确的**：
- 浏览器看到的是`http://localhost:3002/api/...`
- 实际后端处理的是`http://localhost:8080/api/...`
- 这正是代理应该工作的方式

如果你确实想要在浏览器中看到8080端口，那就需要配置后端CORS，但这样做没有实际好处，反而增加了复杂度。
