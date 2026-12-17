import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import dashboardService from '@/services/dashboard.service';
import statisticsService from '@/services/statistics.service';
import type { EntityId } from '@/types';
import { useAppStore, useAuthStore } from '@/stores';
import { PERMISSIONS, hasPermission } from '@/utils/permission';

const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const user = useAuthStore((state) => state.user);
  const systemName = useAppStore((s) => s.systemName);
  const enableAI = useAppStore((s) => s.enableAI);
  const demoMode = useAppStore((s) => s.demoMode);
  const canCreateDocument = hasPermission(user, PERMISSIONS.documentCreate);
  const [isListView, setIsListView] = useState(false);
  const [stats, setStats] = useState({
    totalDocuments: 0,
    aiSearchCount: 0,
    aiQaCount: 0,
    activeUserCount: 0,
  });
  const [loading, setLoading] = useState(true);
  const [latestDocuments, setLatestDocuments] = useState<any[]>([]);
  const [latestDocsLoading, setLatestDocsLoading] = useState(true);
  const [hotDocuments, setHotDocuments] = useState<any[]>([]);
  const [hotDocsLoading, setHotDocsLoading] = useState(true);

  // 获取最新文档
  useEffect(() => {
    statisticsService.getLatestDocuments({ limit: 6 })
      .then((docs) => setLatestDocuments(docs || []))
      .catch(err => console.error('获取最新文档失败:', err))
      .finally(() => setLatestDocsLoading(false));
  }, []);

  useEffect(() => {
    dashboardService.getStats()
      .then((res: any) => {
        // 响应拦截器已解包 data.data，res 即 DashboardVO
        const overview = res?.overview;
        if (overview) {
          setStats({
            totalDocuments: Number(overview.totalDocuments) || 0,
            aiSearchCount: Number(overview.aiSearchCount) || 0,
            aiQaCount: Number(overview.aiQaCount) || 0,
            activeUserCount: Number(overview.activeUserCount) || 0,
          });
        }
      })
      .catch((err: any) => {
        console.error('获取仪表盘数据失败:', err);
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  // 获取热门文档
  useEffect(() => {
    statisticsService.getPopularDocuments({ limit: 6 })
      .then((docs) => {
        setHotDocuments(docs || []);
      })
      .catch((err) => {
        console.error('获取热门文档失败:', err);
      })
      .finally(() => {
        setHotDocsLoading(false);
      });
  }, []);

  const formatNumber = (num: number): string => {
    if (num >= 10000) {
      return (num / 10000).toFixed(1).replace(/\.0$/, '') + '万';
    }
    return num.toLocaleString('zh-CN');
  };

  const cardGradients = [
    'linear-gradient(135deg, #dbeafe, #bfdbfe)',
    'linear-gradient(135deg, #ede9fe, #ddd6fe)',
    'linear-gradient(135deg, #d1fae5, #a7f3d0)',
    'linear-gradient(135deg, #ffedd5, #fed7aa)',
    'linear-gradient(135deg, #cffafe, #a5f3fc)',
    'linear-gradient(135deg, #fce7f3, #fbcfe8)',
  ];

  const categoryTypeMap: Record<string, string> = {
    '技术': 'tech',
    'AI': 'ai',
    '业务': 'business',
    '合规': 'business',
  };

  const techStack = [
    { name: 'Java 21', version: 'LTS版本', icon: 'Java', gradient: 'linear-gradient(135deg, #2563eb, #8b5cf6)' },
    { name: 'Spring Boot 3.2', version: '企业级框架', icon: 'S', gradient: 'linear-gradient(135deg, #6DB33F, #4CAF50)' },
    { name: 'Redis 7.2', version: '高性能缓存', icon: 'R', gradient: 'linear-gradient(135deg, #FF6B6B, #EE5A24)' },
    { name: 'MySQL 8.0', version: '关系型数据库', icon: 'M', gradient: 'linear-gradient(135deg, #4479A1, #274C77)' },
    { name: 'PostgreSQL 16', version: '高级数据库', icon: 'PG', gradient: 'linear-gradient(135deg, #336791, #205E75)' },
    { name: 'Elasticsearch 8', version: '搜索引擎', icon: 'ES', gradient: 'linear-gradient(135deg, #F29111, #D66D18)' },
    { name: 'Claude 3.5 Opus', version: 'AI模型', icon: 'AI', gradient: 'linear-gradient(135deg, #CD6799, #A020F0)' },
    { name: 'React 18', version: '前端框架', icon: 'Re', gradient: 'linear-gradient(135deg, #61DAFB, #21A4C7)' },
  ];

  const handleSuggestionClick = (text: string) => {
    // Navigate to AI assistant with the suggestion text
    navigate('/ai', { state: { query: text } });
  };

  const handleStatCardClick = () => {
    navigate('/documents');
  };

  const handleDocumentClick = (id: EntityId) => {
    window.open(`/documents/${id}`, '_blank');
  };

  const renderDocCard = (doc: any, index: number, badge?: { label: string; className: string }) => {
    const docId = doc.documentId || doc.id;
    const authorName = doc.authorName || '未知';
    const authorInitials = authorName.length > 0 ? authorName.substring(0, 2).toUpperCase() : '?';
    const categoryName = doc.categoryName || '文档';
    const categoryType = categoryTypeMap[categoryName] || 'tech';
    const excerpt = doc.summary || doc.excerpt || '';
    const publishTime = doc.createdAt || '';
    return (
      <div
        key={docId}
        className={`document-card ${isListView ? 'list-view' : ''}`}
        onClick={() => handleDocumentClick(docId)}
      >
        <div className="doc-preview" style={{ background: cardGradients[index % cardGradients.length] }}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
            <polyline points="14 2 14 8 20 8"></polyline>
          </svg>
          {badge && (
            <span className={`doc-trend-badge ${badge.className}`}>{badge.label}</span>
          )}
          <span className={`doc-badge ${categoryType}`}>{categoryName}</span>
        </div>
        <div className="doc-content">
          <div className="doc-content-main">
            <h3 className="doc-title">{doc.title}</h3>
            <p className="doc-excerpt">{excerpt}</p>
          </div>
          <div className="doc-meta">
            <div className="doc-author">
              <div className="doc-author-avatar">{authorInitials}</div>
              <span className="doc-author-name">{authorName}</span>
            </div>
            {publishTime && (
              <span className="doc-publish-time">{publishTime}</span>
            )}
            <div className="doc-stats">
              <span className="doc-stat">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path>
                  <circle cx="12" cy="12" r="3"></circle>
                </svg>
                {formatNumber(doc.viewCount || 0)}
              </span>
              <span className="doc-stat">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
                  <polyline points="7 10 12 15 17 10"></polyline>
                  <line x1="12" y1="15" x2="12" y2="3"></line>
                </svg>
                {formatNumber(doc.favoriteCount || 0)}
              </span>
            </div>
          </div>
        </div>
      </div>
    );
  };

  const renderDocSection = (title: string, docs: any[], loading: boolean, badge?: { label: string; className: string }) => (
    <>
      <div className="section-header">
        <h2 className="section-title">{title}</h2>
        <div className="section-header-right">
          <span className="section-more" onClick={() => navigate('/documents')}>
            更多 <span className="section-more-arrow">&rsaquo;</span>
          </span>
          <div className="view-toggle">
            <div
              className={`view-btn ${!isListView ? 'active' : ''}`}
              onClick={() => setIsListView(false)}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="3" y="3" width="7" height="7"></rect>
                <rect x="14" y="3" width="7" height="7"></rect>
                <rect x="14" y="14" width="7" height="7"></rect>
                <rect x="3" y="14" width="7" height="7"></rect>
              </svg>
            </div>
            <div
              className={`view-btn ${isListView ? 'active' : ''}`}
              onClick={() => setIsListView(true)}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="8" y1="6" x2="21" y2="6"></line>
                <line x1="8" y1="12" x2="21" y2="12"></line>
                <line x1="8" y1="18" x2="21" y2="18"></line>
                <line x1="3" y1="6" x2="3.01" y2="6"></line>
                <line x1="3" y1="12" x2="3.01" y2="12"></line>
                <line x1="3" y1="18" x2="3.01" y2="18"></line>
              </svg>
            </div>
          </div>
        </div>
      </div>
      <div className={`documents-grid ${isListView ? 'list-view' : ''}`}>
        {loading ? (
          <div style={{ textAlign: 'center', padding: '24px', color: 'var(--text-secondary)' }}>加载中...</div>
        ) : docs.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '24px', color: 'var(--text-secondary)' }}>暂无{title}</div>
        ) : (
          docs.map((doc, index) => renderDocCard(doc, index, badge))
        )}
      </div>
    </>
  );

  // ==================== 演示模式首页：三大色块 ====================
  const DEMO_BLOCKS = [
    {
      title: '资料管理',
      tag: '建库',
      steps: '上传 → 管理 → 查找',
      desc: '手册资料批量入库，按「国别—装备—手册」分类沉淀，随时快速定位',
      to: '/demo/build',
      bg: 'linear-gradient(135deg, #16294d 0%, #1e3a5f 100%)',
    },
    {
      title: '编写校对',
      tag: '编校',
      steps: '文风文体 → 手册模板 → 术语规范 → 中英对照',
      desc: '统一行文风格，套用标准模板，术语一致可控，中英双语对照',
      to: '/demo/edit',
      bg: 'linear-gradient(135deg, #1d3f73 0%, #2b5288 100%)',
    },
    {
      title: '知识应用',
      tag: '用库',
      steps: '检索问答 → 出处 → 说人话',
      desc: '基于知识库即问即答，回答条条有出处，附通俗解释',
      to: '/ai',
      bg: 'linear-gradient(135deg, #24487e 0%, #38659a 100%)',
    },
  ];

  if (demoMode) {
    return (
      <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '48px 32px' }}>
        <div style={{ maxWidth: 1080, margin: '0 auto' }}>
          <div style={{ textAlign: 'center', marginBottom: 48 }}>
            <h1 style={{ margin: 0, fontSize: 32, fontWeight: 700, color: '#16294d', letterSpacing: 1 }}>
              装备手册全周期管理
            </h1>
            <p style={{ margin: '12px 0 0', fontSize: 15, color: '#6b7280' }}>
              建库 · 编校 · 用库 —— 一只工具，三件事
            </p>
          </div>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
            {DEMO_BLOCKS.map((block) => (
              <div
                key={block.title}
                onClick={() => navigate(block.to)}
                style={{
                  flex: 1,
                  minWidth: 280,
                  background: block.bg,
                  borderRadius: 16,
                  padding: '40px 32px',
                  color: '#fff',
                  cursor: 'pointer',
                  transition: 'transform 0.2s ease, box-shadow 0.2s ease',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.transform = 'translateY(-4px)';
                  e.currentTarget.style.boxShadow = '0 12px 32px rgba(22, 41, 77, 0.35)';
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.transform = 'none';
                  e.currentTarget.style.boxShadow = 'none';
                }}
              >
                <div style={{ display: 'inline-block', padding: '2px 12px', borderRadius: 999, background: 'rgba(255,255,255,0.16)', fontSize: 13, letterSpacing: 2, marginBottom: 20 }}>
                  {block.tag}
                </div>
                <h2 style={{ margin: '0 0 12px', fontSize: 26, fontWeight: 700 }}>{block.title}</h2>
                <p style={{ margin: '0 0 10px', fontSize: 15, opacity: 0.92 }}>{block.steps}</p>
                <p style={{ margin: 0, fontSize: 13, opacity: 0.68, lineHeight: 1.7 }}>{block.desc}</p>
              </div>
            ))}
          </div>
          <p style={{ textAlign: 'center', margin: '40px 0 0', fontSize: 13, color: '#9ca3af' }}>
            点击色块进入对应工作区
          </p>
        </div>
      </div>
    );
  }

  return (
    <>
      {/* Page Header */}
      <div className="page-header">
        <div>
          <h1 className="page-title">{systemName}</h1>
          <p className="page-subtitle">基于AI技术的下一代企业知识管理平台</p>
        </div>
        <div className="action-buttons">
          {canCreateDocument && (
            <button className="btn btn-secondary" onClick={() => navigate('/documents/import')}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
                <polyline points="7 10 12 15 17 10"></polyline>
                <line x1="12" y1="15" x2="12" y2="3"></line>
              </svg>
              导入文档
            </button>
          )}
          {canCreateDocument && (
            <button className="btn btn-primary" onClick={() => navigate('/documents/new')}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="12" y1="5" x2="12" y2="19"></line>
                <line x1="5" y1="12" x2="19" y2="12"></line>
              </svg>
              新建文档
            </button>
          )}
        </div>
      </div>

      {/* Statistics Cards */}
      <div className="stats-grid">
        <div className="stat-card" onClick={handleStatCardClick}>
          <div className="stat-header">
            <div className="stat-icon blue">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
                <polyline points="14 2 14 8 20 8"></polyline>
              </svg>
            </div>
            <div className="stat-trend up">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="23 6 13.5 15.5 8.5 10.5 1 18"></polyline>
                <polyline points="17 6 23 6 23 12"></polyline>
              </svg>
              +12.5%
            </div>
          </div>
          <div className="stat-value">{loading ? '-' : formatNumber(stats.totalDocuments)}</div>
          <div className="stat-label">文档总数</div>
        </div>

        <div className="stat-card" onClick={handleStatCardClick}>
          <div className="stat-header">
            <div className="stat-icon green">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="11" cy="11" r="8"></circle>
                <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
              </svg>
            </div>
            <div className="stat-trend up">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="23 6 13.5 15.5 8.5 10.5 1 18"></polyline>
                <polyline points="17 6 23 6 23 12"></polyline>
              </svg>
              实时
            </div>
          </div>
          <div className="stat-value">{loading ? '-' : formatNumber(stats.aiSearchCount)}</div>
          <div className="stat-label">AI智能搜索</div>
        </div>

        <div className="stat-card" onClick={handleStatCardClick}>
          <div className="stat-header">
            <div className="stat-icon purple">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
              </svg>
            </div>
            <div className="stat-trend up">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="23 6 13.5 15.5 8.5 10.5 1 18"></polyline>
                <polyline points="17 6 23 6 23 12"></polyline>
              </svg>
              实时
            </div>
          </div>
          <div className="stat-value">{loading ? '-' : formatNumber(stats.aiQaCount)}</div>
          <div className="stat-label">AI问答次数</div>
        </div>

        <div className="stat-card" onClick={handleStatCardClick}>
          <div className="stat-header">
            <div className="stat-icon orange">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path>
                <circle cx="9" cy="7" r="4"></circle>
                <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
                <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
              </svg>
            </div>
            <div className="stat-trend up">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="23 6 13.5 15.5 8.5 10.5 1 18"></polyline>
                <polyline points="17 6 23 6 23 12"></polyline>
              </svg>
              近30天
            </div>
          </div>
          <div className="stat-value">{loading ? '-' : formatNumber(stats.activeUserCount)}</div>
          <div className="stat-label">活跃用户</div>
        </div>
      </div>

      {/* AI Assistant Section */}
      {enableAI && (
      <div className="ai-assistant-section" onClick={() => navigate('/ai')}>
        <div className="ai-header">
          <div className="ai-avatar">🤖</div>
          <div className="ai-info">
            <h3>AI知识助手</h3>
            <p>基于Claude 3.5 Opus的智能知识管理助手，随时为您提供专业的知识服务</p>
          </div>
          <div className="ai-status">
            <span className="dot"></span>
            在线服务中
          </div>
        </div>
        <div className="ai-input-area">
          <div className="ai-input">
            <textarea
              placeholder="向AI助手提问，例如：
- 如何优化Spring Boot应用的性能？
- 帮我总结微服务架构的最佳实践
- 分析公司最新的技术趋势报告..."
              readOnly
            />
            <div className="ai-suggestions">
              <span
                className="suggestion-chip"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSuggestionClick('智能搜索文档');
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="11" cy="11" r="8"></circle>
                  <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
                </svg>
                智能搜索文档
              </span>
              <span
                className="suggestion-chip"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSuggestionClick('生成数据分析报告');
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <line x1="18" y1="20" x2="18" y2="10"></line>
                  <line x1="12" y1="20" x2="12" y2="4"></line>
                  <line x1="6" y1="20" x2="6" y2="14"></line>
                </svg>
                生成数据分析报告
              </span>
              <span
                className="suggestion-chip"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSuggestionClick('辅助文档编写');
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path>
                  <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path>
                </svg>
                辅助文档编写
              </span>
              <span
                className="suggestion-chip"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSuggestionClick('提供创新建议');
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"></path>
                </svg>
                提供创新建议
              </span>
              <span
                className="suggestion-chip"
                onClick={(e) => {
                  e.stopPropagation();
                  handleSuggestionClick('知识点总结');
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="10"></circle>
                  <circle cx="12" cy="12" r="6"></circle>
                  <circle cx="12" cy="12" r="2"></circle>
                </svg>
                知识点总结
              </span>
            </div>
          </div>
          <button className="btn btn-primary">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <line x1="22" y1="2" x2="11" y2="13"></line>
              <polygon points="22 2 15 22 11 13 2 9 22 2"></polygon>
            </svg>
            发送
          </button>
        </div>
      </div>
      )}

      {/* 最新文档 */}
      {renderDocSection('最新文档', latestDocuments, latestDocsLoading, { label: 'NEW', className: 'new' })}

      {/* 热门文档 */}
      {renderDocSection('热门文档', hotDocuments, hotDocsLoading, { label: 'HOT', className: 'hot' })}

      {/* Tech Stack Section */}
      <div className="tech-stack-section">
        <h2 className="section-title" style={{ textAlign: 'center', marginBottom: '8px' }}>
          核心技术栈
        </h2>
        <p style={{ textAlign: 'center', color: 'var(--text-secondary)', marginBottom: '32px' }}>
          采用业界领先的技术架构，确保系统的高性能、高可用和可扩展性
        </p>

        <div className="tech-grid">
          {techStack.map((tech, index) => (
            <div key={index} className="tech-item">
              <div
                className="tech-icon"
                style={{
                  background: tech.gradient,
                }}
              >
                {tech.icon}
              </div>
              <div className="tech-name">{tech.name}</div>
              <div className="tech-version">{tech.version}</div>
            </div>
          ))}
        </div>
      </div>
    </>
  );
};

export default DashboardPage;
