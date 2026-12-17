import React from 'react';
import { useNavigate } from 'react-router-dom';

/** 演示模式：资料管理（建库）步骤页 —— 上传 → 管理 → 查找 */
const STEPS = [
  {
    no: 1,
    title: '上传',
    desc: '支持 PDF / Word / TXT 批量导入，自动解析正文，一键入库',
    to: '/documents/import',
  },
  {
    no: 2,
    title: '管理',
    desc: '文档列表 + 「国别 — 装备 — 手册」分类树，结构化沉淀全部手册资料',
    to: '/documents',
  },
  {
    no: 3,
    title: '查找',
    desc: '关键词 + 智能语义检索，快速定位所需手册与章节内容',
    to: '/search',
  },
];

const BuildLibraryPage: React.FC = () => {
  const navigate = useNavigate();

  return (
    <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '40px 32px' }}>
      <div style={{ maxWidth: 1000, margin: '0 auto' }}>
        <div style={{ marginBottom: 36 }}>
          <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700, color: '#16294d' }}>
            资料管理 · 建库
          </h1>
          <p style={{ margin: '8px 0 0', fontSize: 14, color: '#6b7280' }}>
            上传 → 管理 → 查找，三步完成手册资料入库
          </p>
        </div>
        <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
          {STEPS.map((step) => (
            <div
              key={step.no}
              onClick={() => navigate(step.to)}
              style={{
                flex: 1,
                minWidth: 260,
                background: '#fff',
                borderRadius: 14,
                border: '1px solid #e5e9f0',
                padding: '32px 28px',
                cursor: 'pointer',
                transition: 'transform 0.2s ease, box-shadow 0.2s ease',
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.transform = 'translateY(-3px)';
                e.currentTarget.style.boxShadow = '0 10px 24px rgba(22, 41, 77, 0.12)';
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.transform = 'none';
                e.currentTarget.style.boxShadow = 'none';
              }}
            >
              <div
                style={{
                  width: 40,
                  height: 40,
                  borderRadius: 10,
                  background: '#16294d',
                  color: '#fff',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 18,
                  fontWeight: 700,
                  marginBottom: 18,
                }}
              >
                {step.no}
              </div>
              <h3 style={{ margin: '0 0 10px', fontSize: 18, fontWeight: 600, color: '#1f2937' }}>
                {step.title}
              </h3>
              <p style={{ margin: 0, fontSize: 13, color: '#6b7280', lineHeight: 1.8 }}>{step.desc}</p>
              <p style={{ margin: '14px 0 0', fontSize: 13, color: '#2b5288', fontWeight: 500 }}>
                进入 →
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

export default BuildLibraryPage;
