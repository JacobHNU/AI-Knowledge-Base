import React from 'react';
import { useNavigate } from 'react-router-dom';
import { Table, Tag } from 'antd';

/** 演示模式：编校工具小页面（文风文体 / 手册模板 / 中英对照） */

interface StyleRule {
  key: string;
  title: string;
  items: string[];
}

const STYLE_RULES: StyleRule[] = [
  {
    key: 'diction',
    title: '用语规范',
    items: ['使用规范书面语，不用口语、方言、网络用语', '军事术语以现行标准术语表为准', '缩略语首次出现时给出全称'],
  },
  {
    key: 'sentence',
    title: '句式规范',
    items: ['多用短句，一句只说一件事', '操作步骤用祈使句："按下按钮"而非"按钮应被按下"', '避免双重否定与长定语'],
  },
  {
    key: 'number',
    title: '数字与单位',
    items: ['物理量采用法定计量单位，单位与数值间留空格（如 35 kN）', '型号代号保持原文（如 F-16C/D、99A 式）', '百分比、公差写法全文统一'],
  },
  {
    key: 'forbidden',
    title: '禁用词',
    items: ['"大概""左右""差不多"等模糊表述', '"非常""极其"等程度夸张词', '主观评价性词语（"优秀""完美"）'],
  },
];

const TEMPLATES = [
  {
    name: '操作手册模板',
    desc: '面向装备操作人员，覆盖准备、操作、结束全流程',
    chapters: ['概述与适用范围', '装备组成与性能参数', '使用前检查', '操作程序', '常见操作故障处置', '维护保养要求', '安全注意事项'],
  },
  {
    name: '维护手册模板',
    desc: '面向维护保障人员，按系统展开维护工艺',
    chapters: ['总则', '维护分级与周期', '分系统维护规程', '检测与调校', '换件与修理', '工具与器材清单', '维护记录要求'],
  },
  {
    name: '故障排查手册模板',
    desc: '面向一线排除故障，现象 → 定位 → 排除',
    chapters: ['使用说明', '故障现象索引', '分系统故障分析', '故障树与排查流程', '排故工艺与验证', '典型故障案例'],
  },
];

const BILINGUAL_TERMS = [
  { key: '1', zh: '发动机', en: 'Engine', note: '动力装置统称' },
  { key: '2', zh: '推力矢量', en: 'Thrust Vectoring', note: '发动机喷口偏转控制' },
  { key: '3', zh: '火控雷达', en: 'Fire Control Radar', note: '目标探测与武器引导' },
  { key: '4', zh: '电传飞控', en: 'Fly-by-Wire (FBW)', note: '数字式飞行控制系统' },
  { key: '5', zh: '平视显示器', en: 'Head-Up Display (HUD)', note: '飞行员前方显示' },
  { key: '6', zh: '挂架', en: 'Pylon', note: '外挂武器/吊舱安装结构' },
  { key: '7', zh: '抗荷服', en: 'Anti-G Suit', note: '过载防护服装' },
  { key: '8', zh: '定期维护', en: 'Scheduled Maintenance', note: '按周期执行的维护' },
];

const PAGE_META: Record<string, { title: string; subtitle: string }> = {
  style: { title: '文风文体', subtitle: '统一行文风格：用语、句式、数字单位、禁用词' },
  templates: { title: '手册模板', subtitle: '标准手册模板，章节结构开箱即用' },
  bilingual: { title: '中英对照', subtitle: '关键术语中英双语对照表' },
};

const EditingToolPage: React.FC<{ tool: 'style' | 'templates' | 'bilingual' }> = ({ tool }) => {
  const navigate = useNavigate();
  const meta = PAGE_META[tool];

  const header = (
    <div style={{ marginBottom: 32 }}>
      <p style={{ margin: '0 0 6px', fontSize: 13, color: '#2b5288', cursor: 'pointer', fontWeight: 500 }} onClick={() => navigate('/demo/edit')}>
        ← 返回 编写校对
      </p>
      <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700, color: '#16294d' }}>{meta.title}</h1>
      <p style={{ margin: '8px 0 0', fontSize: 14, color: '#6b7280' }}>{meta.subtitle}</p>
    </div>
  );

  if (tool === 'style') {
    return (
      <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '40px 32px' }}>
        <div style={{ maxWidth: 900, margin: '0 auto' }}>
          {header}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 }}>
            {STYLE_RULES.map((rule) => (
              <div key={rule.key} style={{ background: '#fff', borderRadius: 14, border: '1px solid #e5e9f0', padding: '26px 24px' }}>
                <h3 style={{ margin: '0 0 14px', fontSize: 16, fontWeight: 600, color: '#1f2937' }}>{rule.title}</h3>
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {rule.items.map((item) => (
                    <li key={item} style={{ fontSize: 13, color: '#4b5563', lineHeight: 2 }}>{item}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (tool === 'templates') {
    return (
      <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '40px 32px' }}>
        <div style={{ maxWidth: 1000, margin: '0 auto' }}>
          {header}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: 20 }}>
            {TEMPLATES.map((tpl) => (
              <div key={tpl.name} style={{ background: '#fff', borderRadius: 14, border: '1px solid #e5e9f0', padding: '26px 24px' }}>
                <h3 style={{ margin: '0 0 8px', fontSize: 16, fontWeight: 600, color: '#1f2937' }}>{tpl.name}</h3>
                <p style={{ margin: '0 0 14px', fontSize: 13, color: '#6b7280' }}>{tpl.desc}</p>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {tpl.chapters.map((ch, i) => (
                    <Tag key={ch} style={{ borderRadius: 6, background: '#f1f4f9', border: 'none', color: '#374151', fontSize: 12 }}>
                      {i + 1}. {ch}
                    </Tag>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={{ minHeight: '100%', background: '#f4f6f9', padding: '40px 32px' }}>
      <div style={{ maxWidth: 900, margin: '0 auto' }}>
        {header}
        <div style={{ background: '#fff', borderRadius: 14, border: '1px solid #e5e9f0', padding: 8 }}>
          <Table
            dataSource={BILINGUAL_TERMS}
            pagination={false}
            size="middle"
            columns={[
              { title: '中文术语', dataIndex: 'zh', key: 'zh' },
              { title: '英文术语', dataIndex: 'en', key: 'en', render: (v: string) => <span style={{ color: '#2b5288', fontWeight: 500 }}>{v}</span> },
              { title: '说明', dataIndex: 'note', key: 'note', render: (v: string) => <span style={{ color: '#6b7280' }}>{v}</span> },
            ]}
          />
        </div>
      </div>
    </div>
  );
};

export default EditingToolPage;
