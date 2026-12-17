import React from 'react';
import { useNavigate } from 'react-router-dom';

/** 演示模式：编写校对（编校）步骤页 —— 文风文体 → 手册模板 → 术语规范 → 中英对照 */
const TOOLS = [
  {
    title: '文风文体',
    desc: '统一用语、句式、数字与单位规范，禁用词一目了然',
    to: '/demo/style',
  },
  {
    title: '手册模板',
    desc: '操作 / 维护 / 故障排查手册标准模板，章节结构开箱即用',
    to: '/demo/templates',
  },
  {
    title: '术语规范',
    desc: '统一术语表，编写时即查即用，全文术语一致可控',
    to: '/documents',
  },
  {
    title: '中英对照',
    desc: '关键术语中英双语对照表，双语手册编写不纠结',
    to: '/demo/bilingual',
  },
];

const EditingPage: React.FC = () => {
  const navigate = useNavigate();

  return (
    <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '40px 32px' }}>
      <div style={{ maxWidth: 1000, margin: '0 auto' }}>
        <div style={{ marginBottom: 36 }}>
          <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700, color: '#16294d' }}>
            编写校对 · 编校
          </h1>
          <p style={{ margin: '8px 0 0', fontSize: 14, color: '#6b7280' }}>
            文风文体 → 手册模板 → 术语规范 → 中英对照
          </p>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 24 }}>
          {TOOLS.map((tool, idx) => (
            <div
              key={tool.title}
              onClick={() => navigate(tool.to)}
              style={{
                background: '#fff',
                borderRadius: 14,
                border: '1px solid #e5e9f0',
                padding: '28px 26px',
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
                  background: '#1d3f73',
                  color: '#fff',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 18,
                  fontWeight: 700,
                  marginBottom: 18,
                }}
              >
                {idx + 1}
              </div>
              <h3 style={{ margin: '0 0 10px', fontSize: 18, fontWeight: 600, color: '#1f2937' }}>
                {tool.title}
              </h3>
              <p style={{ margin: 0, fontSize: 13, color: '#6b7280', lineHeight: 1.8 }}>{tool.desc}</p>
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

export default EditingPage;
