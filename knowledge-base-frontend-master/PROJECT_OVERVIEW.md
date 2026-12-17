# 项目概览

## 📋 项目信息

**项目名称**: Enterprise Knowledge Base Frontend
**版本**: 1.0.0
**技术栈**: React 18 + TypeScript + Vite 5 + Ant Design 5
**开发时间**: 2026-04-24

## 🎯 项目目标

构建一个现代化的企业知识库管理系统前端应用，提供：
- 直观的用户界面
- 高效的文档管理
- 智能的AI问答
- 实时的数据统计

## 🏗️ 架构设计

### 技术选型理由

| 技术 | 版本 | 用途 |
|-----|------|-----|
| React | 18.3.1 | UI框架 |
| TypeScript | 5.3.3 | 类型安全 |
| Vite | 5.1.0 | 构建工具 |
| Ant Design | 5.14.0 | UI组件库 |
| React Router | 6.22.0 | 路由管理 |
| Zustand | 4.5.0 | 状态管理 |
| Axios | 1.6.7 | HTTP客户端 |
| Day.js | 1.11.10 | 日期处理 |

### 目录结构

```
src/
├── components/          # 可复用组件
│   ├── common/         # 通用组件
│   └── layout/         # 布局组件
├── pages/             # 页面组件
├── services/          # API服务
├── stores/            # 状态管理
├── types/             # 类型定义
├── utils/             # 工具函数
├── hooks/             # 自定义Hooks
├── router/            # 路由配置
└── styles/            # 全局样式
```

## 🚀 核心功能

### 1. 用户认证模块
- **登录页面** (`/login`)
  - 用户名/密码登录
  - 邮箱注册
  - JWT Token存储
  - 自动登录

### 2. 文档管理模块
- **文档列表** (`/documents`)
  - 网格/列表视图
  - 搜索和筛选
  - 分类导航
  - 标签过滤

- **创建文档** (`/documents/new`)
  - Markdown编辑器
  - 实时预览
  - 分类选择
  - 标签管理

- **文档详情** (`/documents/:id`)
  - 内容展示
  - 元信息显示
  - 评论系统
  - 点赞功能

### 3. AI助手模块
- **智能问答** (`/ai`)
  - 自然语言交互
  - 流式响应
  - 对话历史
  - 上下文理解

### 4. 数据统计模块
- **仪表盘** (`/`)
  - 关键指标卡片
  - 趋势图表
  - 分类分布
  - 活跃用户

### 5. 个人中心模块
- **个人信息** (`/profile`)
  - 基本信息编辑
  - 头像上传
  - 密码修改
  - 活动统计

## 🎨 设计系统

### 色彩规范
- **主色调**: #2563eb (Blue)
- **成功色**: #10b981 (Green)
- **警告色**: #f59e0b (Amber)
- **错误色**: #ef4444 (Red)

### 字体规范
- **字体族**: 系统字体栈
- **基础字号**: 14px
- **行高**: 1.5

### 间距规范
- **基础单位**: 4px
- **常用间距**: 8px, 12px, 16px, 24px, 32px

### 圆角规范
- **小**: 8px
- **中**: 12px
- **大**: 16px

## 📦 核心组件

### 通用组件
- **PageHeader**: 页面头部
- **StatCard**: 统计卡片
- **LoadingCard**: 加载状态
- **EmptyState**: 空状态
- **MarkdownEditor**: Markdown编辑器

### 布局组件
- **MainLayout**: 主布局
- **AuthLayout**: 认证布局

### 页面组件
- **LoginPage**: 登录页面
- **DashboardPage**: 仪表盘
- **DocumentsPage**: 文档列表
- **CreateDocumentPage**: 创建文档
- **DocumentDetailPage**: 文档详情
- **AIAssistantPage**: AI助手
- **ProfilePage**: 个人中心

## 🔧 开发工具

### 构建工具
- **Vite**: 快速的构建工具
- **TypeScript**: 类型检查
- **ESLint**: 代码检查
- **Prettier**: 代码格式化

### 开发服务器
- **热模块替换 (HMR)**
- **快速刷新**
- **源码映射**

### 构建优化
- **代码分割**
- **懒加载**
- **Tree Shaking**
- **资源压缩**

## 📝 API集成

### 请求拦截
- 自动添加JWT Token
- 请求重试机制
- 错误处理

### 响应处理
- 统一响应格式
- 错误提示
- 数据转换

### 服务模块
- **auth.service**: 用户认证
- **document.service**: 文档管理
- **ai.service**: AI服务
- **dashboard.service**: 数据统计

## 🔄 状态管理

### Zustand Store
- **authStore**: 用户认证状态
- **documentStore**: 文档状态
- **aiStore**: AI对话状态

### 持久化
- LocalStorage存储
- 自动序列化
- 数据同步

## 🎯 性能优化

### 代码优化
- 懒加载路由
- 组件代码分割
- 图片懒加载

### 渲染优化
- React.memo使用
- useMemo/useCallback
- 虚拟滚动

### 网络优化
- 请求防抖
- 数据缓存
- 并行请求

## 🔐 安全特性

### 认证安全
- JWT Token存储
- 自动Token刷新
- 路由守卫

### 数据安全
- XSS防护
- CSRF防护
- 数据加密传输

## 📱 响应式设计

### 断点设置
- **移动端**: < 768px
- **平板**: 768px - 1024px
- **桌面**: > 1024px

### 适配策略
- 弹性布局
- 网格系统
- 媒体查询

## 🌐 浏览器兼容

### 支持浏览器
- Chrome >= 90
- Firefox >= 88
- Safari >= 14
- Edge >= 90

### Polyfill
- 无需额外Polyfill
- 使用现代浏览器特性

## 📈 未来规划

### 短期目标
- [ ] 完善单元测试
- [ ] 添加E2E测试
- [ ] 性能监控
- [ ] 错误追踪

### 长期目标
- [ ] PWA支持
- [ ] 离线功能
- [ ] 多语言支持
- [ ] 主题切换

## 📚 相关文档

- **快速开始**: [QUICKSTART.md](./QUICKSTART.md)
- **完整文档**: [README.md](./README.md)
- **API文档**: 待补充
- **组件文档**: 待补充

## 👥 开发团队

- **前端开发**: AI Assistant
- **设计参考**: 企业设计系统
- **技术支持**: 开发团队

## 📄 许可证

MIT License
