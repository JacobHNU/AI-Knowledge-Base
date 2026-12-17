import React, { useRef, useEffect, useState, useCallback } from 'react';
import { Input, Spin, Button, message } from 'antd';

import dayjs from 'dayjs';
import {
  ZoomInOutlined,
  ZoomOutOutlined,
  ReloadOutlined,
  SearchOutlined,
  AimOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import type { ECharts, GraphicComponentOption } from 'echarts';
import { KnowledgeGraphData, KnowledgeGraphNode, GraphData, GraphRebuildTask } from '@/types';
import { graphService } from '@/services';
import './KnowledgeGraphPage.css';

const { Search } = Input;

// ── Category config ──────────────────────────────────────────
const CATEGORY_CONFIG: Record<string, { color: string; glow: string; label: string; size: number }> = {
  KnowledgeDocument: {
    color: '#818cf8',
    glow: 'rgba(129, 140, 248, 0.6)',
    label: '文档',
    size: 55,
  },
  KnowledgeEntity: {
    color: '#22d3ee',
    glow: 'rgba(34, 211, 238, 0.6)',
    label: '实体',
    size: 28,
  },
  DocumentChunk: {
    color: '#fbbf24',
    glow: 'rgba(251, 191, 36, 0.6)',
    label: '文档块',
    size: 22,
  },
};

type NodeTypeKey = 'KnowledgeDocument' | 'KnowledgeEntity' | 'DocumentChunk';

/** 精简视图下最多展示的实体数量（按关联度取 Top N） */
const CONCISE_MAX_ENTITIES = 60;

// ── 属性字段中英文映射及隐藏字段 ──────────────────────────────
const PROPERTY_LABEL_MAP: Record<string, string> = {
  title: '标题',
  summary: '摘要',
  content: '内容',
  heading: '章节',
  description: '描述',
  name: '名称',
  type: '实体类型',
  status: '状态',
  docId: '文档ID',
  chunkId: '片段ID',
  chunkIndex: '片段序号',
  totalChunks: '总片段数',
  authorId: '作者ID',
  authorName: '作者',
  categoryId: '分类ID',
  createdAt: '创建时间',
  updatedAt: '更新时间',
  publishTime: '发布时间',
  documentType: '文档类型',
  tags: '标签',
  aliases: '别名',
  confidence: '置信度',
  weight: '权重',
};

// 节点详情面板中不展示的技术字段
const HIDDEN_PROPERTY_KEYS = new Set([
  'docId', 'chunkId', 'chunkIndex', 'totalChunks',
  'authorId', 'categoryId', 'status', 'createdAt', 'updatedAt',
]);

const formatPropertyValue = (key: string, value: any): string => {
  if (value == null) return '';
  if (typeof value === 'object') return JSON.stringify(value);
  const str = String(value);
  // 时间字段格式化
  if (/^(createdAt|updatedAt|publishTime)$/.test(key) && str.match(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:/)) {
    const d = dayjs(str);
    return d.isValid() ? d.format('YYYY-MM-DD HH:mm:ss') : str;
  }
  // 文档状态
  if (key === 'status') {
    return { '0': '草稿', '1': '已发布', '2': '已归档' }[str] || str;
  }
  return str;
};
type EChartsModule = typeof import('echarts');

const VALID_NODE_TYPES: NodeTypeKey[] = ['KnowledgeDocument', 'KnowledgeEntity', 'DocumentChunk'];

const DEFAULT_GRAPH_DATA: KnowledgeGraphData = {
  nodes: [
    {
      id: 'default-doc-onboarding',
      label: '新员工入职指南',
      type: 'KnowledgeDocument',
      description: '帮助新成员快速了解企业制度、流程与协作方式。',
      value: 10,
      properties: {
        category: '人力资源',
        status: '已发布',
      },
    },
    {
      id: 'default-doc-review',
      label: '文档审核规范',
      type: 'KnowledgeDocument',
      description: '规范文档提交流程、审核标准与结果通知方式。',
      value: 9,
      properties: {
        category: '知识库规范',
        status: '已发布',
      },
    },
    {
      id: 'default-entity-training',
      label: '培训体系',
      type: 'KnowledgeEntity',
      description: '员工培训计划、课程安排与能力成长路径。',
      value: 8,
      properties: {
        tag: '组织发展',
      },
    },
    {
      id: 'default-entity-process',
      label: '审批流程',
      type: 'KnowledgeEntity',
      description: '覆盖文档、流程、权限等场景的标准审批节点。',
      value: 8,
      properties: {
        tag: '流程治理',
      },
    },
    {
      id: 'default-chunk-1',
      label: '入职准备事项',
      type: 'DocumentChunk',
      description: '账号开通、设备领取、制度学习等准备内容。',
      value: 6,
      properties: {
        source: '新员工入职指南',
      },
    },
    {
      id: 'default-chunk-2',
      label: '审核结论通知',
      type: 'DocumentChunk',
      description: '通过站内消息与 WebSocket 实时推送审核结果。',
      value: 6,
      properties: {
        source: '文档审核规范',
      },
    },
  ],
  links: [
    {
      source: 'default-doc-onboarding',
      target: 'default-entity-training',
      relation: '关联主题',
    },
    {
      source: 'default-doc-onboarding',
      target: 'default-chunk-1',
      relation: '包含片段',
    },
    {
      source: 'default-doc-review',
      target: 'default-entity-process',
      relation: '关联流程',
    },
    {
      source: 'default-doc-review',
      target: 'default-chunk-2',
      relation: '包含片段',
    },
    {
      source: 'default-entity-training',
      target: 'default-entity-process',
      relation: '协同关联',
    },
  ],
};

const buildStats = (data: KnowledgeGraphData) => {
  const initialStats = {
    totalNodes: data.nodes.length,
    totalEdges: data.links.length,
    docCount: 0,
    entityCount: 0,
    chunkCount: 0,
  };

  return data.nodes.reduce((stats, node) => {
    if (node.type === 'KnowledgeDocument') {
      stats.docCount += 1;
    } else if (node.type === 'KnowledgeEntity') {
      stats.entityCount += 1;
    } else if (node.type === 'DocumentChunk') {
      stats.chunkCount += 1;
    }
    return stats;
  }, initialStats);
};

const normalizeGraphData = (data?: GraphData | null): KnowledgeGraphData => {
  const nodes = Array.isArray(data?.nodes) ? data.nodes : [];
  const edges = Array.isArray(data?.edges) ? data.edges : [];

  return {
    nodes: nodes
      .filter((node) => {
        const type = Array.isArray(node?.type) ? node.type[0] : node?.type;
        return Boolean(node?.id) && node.id !== 'unknown' && VALID_NODE_TYPES.includes(type as NodeTypeKey);
      })
      .map((node) => ({
        id: String(node.id),
        label: String(node.name || node.label || 'Unknown'),
        type: (Array.isArray(node.type) ? node.type[0] : node.type) as NodeTypeKey,
        value: typeof node.properties?.value === 'number' ? node.properties.value : undefined,
        description: node.properties?.description || (Array.isArray(node.labels) ? node.labels.join(', ') : ''),
        properties: node.properties || {},
        documentId: (node as any).documentId || String(node.properties?.docId || '') || undefined,
      })),
    links: edges
      .filter((edge) => edge?.source && edge?.target && edge.source !== 'unknown' && edge.target !== 'unknown')
      .map((edge) => ({
        source: String(edge.source),
        target: String(edge.target),
        relation: String((edge as any).relation || edge.relationship || 'related'),
      })),
  };
};

// ── Generate background dot grid for canvas ───────────────────
function generateDotGrid(width: number, height: number): GraphicComponentOption[] {
  const graphics: GraphicComponentOption[] = [];
  const spacing = 60;
  for (let x = spacing; x < width; x += spacing) {
    for (let y = spacing; y < height; y += spacing) {
      graphics.push({
        type: 'circle',
        shape: { cx: x, cy: y, r: 1 },
        style: { fill: 'rgba(255,255,255,0.04)' },
        z: 0,
      });
    }
  }
  return graphics;
}

// ── Component ─────────────────────────────────────────────────
export const KnowledgeGraphPage: React.FC = () => {
  const chartRef = useRef<HTMLDivElement>(null);
  const chartInstance = useRef<ECharts | null>(null);
  const echartsModuleRef = useRef<EChartsModule | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const nodeDetailRef = useRef<HTMLDivElement>(null);

  const [loading, setLoading] = useState(true);
  const [graphData, setGraphData] = useState<KnowledgeGraphData>({ nodes: [], links: [] });
  const [selectedNode, setSelectedNode] = useState<KnowledgeGraphNode | null>(null);
  const [zoom, setZoom] = useState(100);
  const [searchTerm, setSearchTerm] = useState('');
  const [stats, setStats] = useState({
    totalNodes: 0,
    totalEdges: 0,
    docCount: 0,
    entityCount: 0,
    chunkCount: 0,
  });

  const [nodeTypes, setNodeTypes] = useState<Record<NodeTypeKey, boolean>>({
    KnowledgeDocument: true,
    KnowledgeEntity: true,
    DocumentChunk: true,
  });
  const [chartUnavailable, setChartUnavailable] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildTask, setRebuildTask] = useState<GraphRebuildTask | null>(null);
  const [conciseMode, setConciseMode] = useState(true);
  const rebuildPollRef = useRef<number | null>(null);
  const rebuildPollFailCountRef = useRef(0);
  const rebuildStartedAtRef = useRef<number | null>(null);

  const REBUILD_POLL_INTERVAL_MS = 2000;
  const REBUILD_POLL_MAX_FAILURES = 5;

  // Keep a ref of filtered node IDs for search
  const filteredNodeListRef = useRef<string[]>([]);
  useEffect(() => {
    filteredNodeListRef.current = graphData.nodes
      .filter((n) => nodeTypes[n.type as NodeTypeKey])
      .map((n) => String(n.id));
  }, [graphData, nodeTypes]);

  // ── Fetch data ──────────────────────────────────────────────
  useEffect(() => {
    fetchGraphData();
    return () => {
      stopPollingRebuild();
      if (chartInstance.current) {
        chartInstance.current.dispose();
        chartInstance.current = null;
      }
    };
  }, []);

  // ── Init chart ──────────────────────────────────────────────
  useEffect(() => {
    if (chartRef.current && graphData.nodes.length > 0 && !loading && !chartUnavailable) {
      const timer = window.setTimeout(() => {
        void initChart();
      }, 50);
      return () => clearTimeout(timer);
    }
  }, [graphData, nodeTypes, searchTerm, loading, chartUnavailable, conciseMode]);

  // ── Resize ──────────────────────────────────────────────────
  useEffect(() => {
    const handleResize = () => {
      if (chartInstance.current) chartInstance.current.resize();
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // 选中节点后，侧边栏滚动到节点详情区域
  useEffect(() => {
    if (selectedNode && nodeDetailRef.current) {
      nodeDetailRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [selectedNode]);

  const fetchGraphData = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data: GraphData = await graphService.getGraphData();
      const knowledgeGraphData = normalizeGraphData(data);
      const hasRenderableData = knowledgeGraphData.nodes.length > 0 && knowledgeGraphData.links.length > 0;

      if (hasRenderableData) {
        setGraphData(knowledgeGraphData);
        setStats(buildStats(knowledgeGraphData));
      } else {
        setGraphData(DEFAULT_GRAPH_DATA);
        setStats(buildStats(DEFAULT_GRAPH_DATA));
      }
    } catch (error) {
      console.error('Failed to fetch graph data:', error);
      setGraphData(DEFAULT_GRAPH_DATA);
      setStats(buildStats(DEFAULT_GRAPH_DATA));
    } finally {
      if (!silent) setLoading(false);
    }
  };

  const stopPollingRebuild = () => {
    if (rebuildPollRef.current != null) {
      window.clearInterval(rebuildPollRef.current);
      rebuildPollRef.current = null;
    }
    rebuildPollFailCountRef.current = 0;
    rebuildStartedAtRef.current = null;
  };

  const startPollingRebuild = (taskId: string) => {
    stopPollingRebuild();
    rebuildStartedAtRef.current = Date.now();
    rebuildPollRef.current = window.setInterval(async () => {
      try {
        const task = await graphService.getRebuildStatus(taskId);
        rebuildPollFailCountRef.current = 0;

        if (!task) {
          // 任务不存在（例如后端重启导致内存状态丢失），停止轮询并刷新数据
          stopPollingRebuild();
          setRebuilding(false);
          setRebuildTask(null);
          await fetchGraphData(true);
          message.warning('未查询到重建任务进度，已刷新当前图谱数据');
          return;
        }

        setRebuildTask(task);
        if (task.status === 'COMPLETED' || task.status === 'FAILED') {
          stopPollingRebuild();
          setRebuilding(false);
          setRebuildTask(null);
          await fetchGraphData(true);
          if (task.failed > 0) {
            message.warning(task.message || `知识图谱构建完成，${task.failed} 篇文档构建失败`);
          } else {
            message.success(task.message || '知识图谱构建完成，已展示最新数据');
          }
        }
      } catch (err: any) {
        rebuildPollFailCountRef.current += 1;
        if (rebuildPollFailCountRef.current >= REBUILD_POLL_MAX_FAILURES) {
          stopPollingRebuild();
          setRebuilding(false);
          setRebuildTask(null);
          await fetchGraphData(true);
          message.error(err?.message || '查询构建进度失败，已刷新当前图谱数据');
        }
      }
    }, REBUILD_POLL_INTERVAL_MS);
  };

  const getVisibleGraphData = useCallback(() => {
    const keyword = searchTerm.trim().toLowerCase();
    const searching = keyword.length > 0;

    // 精简视图（默认）：隐藏文档块，只展示文档 + 关联度最高的少量实体；
    // 搜索时保留全部文档/实体便于检索，但文档块在精简视图下始终不展示
    let baseNodes = graphData.nodes;
    if (conciseMode) {
      baseNodes = graphData.nodes.filter((node) => node.type !== 'DocumentChunk');
    }
    if (conciseMode && !searching) {
      const degreeMap = new Map<string, number>();
      graphData.links.forEach((link) => {
        const source = String(link.source);
        const target = String(link.target);
        degreeMap.set(source, (degreeMap.get(source) || 0) + 1);
        degreeMap.set(target, (degreeMap.get(target) || 0) + 1);
      });

      const topEntityIds = new Set(
        baseNodes
          .filter((node) => node.type === 'KnowledgeEntity')
          .sort((a, b) => {
            const degreeA = degreeMap.get(String(a.id)) || 0;
            const degreeB = degreeMap.get(String(b.id)) || 0;
            return degreeB - degreeA || String(a.label).localeCompare(String(b.label));
          })
          .slice(0, CONCISE_MAX_ENTITIES)
          .map((node) => String(node.id)),
      );

      baseNodes = baseNodes.filter((node) => {
        if (node.type === 'KnowledgeEntity') return topEntityIds.has(String(node.id));
        return true;
      });
    }

    const visibleNodes = baseNodes.filter((node) => {
      if (!nodeTypes[node.type]) {
        return false;
      }

      if (!searching) {
        return true;
      }

      const label = String(node.label || '').toLowerCase();
      const description = String(node.description || '').toLowerCase();
      return label.includes(keyword) || description.includes(keyword);
    });

    const nodeIds = new Set(visibleNodes.map((node) => String(node.id)));
    const visibleLinks = graphData.links.filter(
      (link) => nodeIds.has(String(link.source)) && nodeIds.has(String(link.target)),
    );

    return { visibleNodes, visibleLinks };
  }, [graphData, nodeTypes, searchTerm, conciseMode]);

  const loadECharts = useCallback(async (): Promise<EChartsModule | null> => {
    if (echartsModuleRef.current) {
      return echartsModuleRef.current;
    }

    try {
      const echartsModule = await import('echarts');
      echartsModuleRef.current = echartsModule;
      setChartUnavailable(false);
      return echartsModule;
    } catch (error) {
      console.error('Failed to load echarts:', error);
      if (chartInstance.current) {
        chartInstance.current.dispose();
        chartInstance.current = null;
      }
      setChartUnavailable(true);
      return null;
    }
  }, []);

  // ── Init ECharts ────────────────────────────────────────────
  const initChart = async () => {
    if (!chartRef.current) return;
    const echartsModule = await loadECharts();
    if (!echartsModule) return;

    const el = chartRef.current;
    const width = el.clientWidth || 800;
    const height = el.clientHeight || 600;

    if (chartInstance.current) chartInstance.current.dispose();

    const chart = echartsModule.init(el, undefined, { devicePixelRatio: window.devicePixelRatio });
    chartInstance.current = chart;

    const { visibleNodes, visibleLinks } = getVisibleGraphData();

    const option = {
      backgroundColor: 'transparent',
      graphic: generateDotGrid(width, height),

      tooltip: {
        trigger: 'item',
        backgroundColor: 'rgba(15,17,25,0.95)',
        borderColor: 'rgba(255,255,255,0.1)',
        borderWidth: 1,
        borderRadius: 12,
        padding: 0,
        textStyle: { color: '#f1f5f9', fontSize: 14 },
        formatter: (params: any) => {
          if (params.dataType === 'node') {
            const d = params.data;
            const cfg = CATEGORY_CONFIG[d.category || ''] || CATEGORY_CONFIG.KnowledgeEntity;
            const desc = d.description ? String(d.description) : '';
            return `
              <div style="padding:20px 22px;min-width:360px;max-width:480px;">
                <div style="display:flex;align-items:flex-start;gap:12px;margin-bottom:14px;padding-bottom:12px;border-bottom:1px solid rgba(255,255,255,0.06);">
                  <div style="width:14px;height:14px;border-radius:50%;background:${cfg.color};box-shadow:0 0 12px ${cfg.glow};flex-shrink:0;margin-top:4px;"></div>
                  <span style="flex:1;min-width:0;font-weight:700;font-size:17px;color:#ffffff;word-break:break-all;line-height:1.5;">${String(d.name || 'Unknown')}</span>
                </div>
                <div style="display:flex;flex-direction:column;gap:10px;">
                  <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span style="color:#94a3b8;font-size:13px;font-weight:500;">类型</span>
                    <span style="background:${cfg.color}22;color:${cfg.color};padding:3px 12px;border-radius:10px;font-size:13px;font-weight:600;">${cfg.label}</span>
                  </div>
                  ${desc ? `<div style="display:flex;flex-direction:column;gap:4px;"><span style="color:#94a3b8;font-size:13px;font-weight:500;">描述</span><span style="color:#f1f5f9;font-size:14px;word-break:break-all;line-height:1.6;">${desc}</span></div>` : ''}
                  ${d.value ? `<div style="display:flex;justify-content:space-between;align-items:center;"><span style="color:#94a3b8;font-size:13px;font-weight:500;">权重</span><span style="color:#f1f5f9;font-size:14px;font-weight:700;">${d.value}</span></div>` : ''}
                  ${d.documentId ? `<div style="margin-top:8px;padding-top:10px;border-top:1px solid rgba(255,255,255,0.06);text-align:center;"><span style="background:#6366f122;color:#818cf8;padding:4px 14px;border-radius:10px;font-size:13px;font-weight:600;">单击节点可跳转至文档</span></div>` : ''}
                </div>
              </div>
            `;
          }
          if (params.dataType === 'edge') {
            const srcName = String(params.data.source || '');
            const tgtName = String(params.data.target || '');
            const rel = String(params.data.value || params.data.relation || '关联');
            return `
              <div style="padding:16px 18px;">
                <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;">
                  <span style="display:inline-block;width:8px;height:2px;border-radius:1px;background:#818cf8;"></span>
                  <span style="font-weight:700;font-size:14px;color:#ffffff;">${rel}</span>
                </div>
                <div style="color:#94a3b8;font-size:13px;line-height:1.4;">${srcName} → ${tgtName}</div>
              </div>
            `;
          }
          return '';
        },
      },

      animationDuration: 800,
      animationEasingUpdate: 'cubicInOut',

      series: [
        {
          type: 'graph',
          layout: 'force',
          roam: true,
          draggable: true,
          scaleLimit: { min: 0.2, max: 3 },
          zoom: 1,
          cursor: 'grab',

          data: visibleNodes.map((node) => {
            const cfg = CATEGORY_CONFIG[node.type] || CATEGORY_CONFIG.KnowledgeEntity;
            return {
              id: node.id,
              name: node.label,
              category: node.type,
              value: node.value || 1,
              description: node.description,
              documentId: node.documentId || '',
              symbolSize: cfg.size,
              itemStyle: {
                color: cfg.color,
                borderColor: 'rgba(255,255,255,0.15)',
                borderWidth: 1.5,
                shadowBlur: 0,
                shadowColor: 'transparent',
                opacity: 0.9,
              },
              label: {
                show: true,
                position: 'right',
                distance: 10,
                color: '#94a3b8',
                fontSize: 11,
                fontWeight: 500,
                formatter: (p: any) => {
                  const name = String(p.data.name || '');
                  return name.length > 14 ? name.substring(0, 13) + '…' : name;
                },
              },
              emphasis: {
                scale: 1.4,
                focus: 'adjacency',
                itemStyle: {
                  shadowBlur: 24,
                  shadowColor: cfg.glow,
                  borderColor: 'rgba(255,255,255,0.4)',
                  borderWidth: 2,
                },
                label: { color: '#e2e8f0', fontWeight: 600 },
              },
              select: {
                itemStyle: {
                  shadowBlur: 20,
                  shadowColor: cfg.glow,
                  borderColor: '#ffffff',
                  borderWidth: 2.5,
                },
              },
            };
          }),

          links: visibleLinks.map((link) => ({
            source: link.source,
            target: link.target,
            value: link.relation,
            label: {
              show: false,
            },
            lineStyle: {
              color: 'rgba(148,163,184,0.35)',
              width: 1.2,
              curveness: 0.25,
              opacity: 1,
            },
            emphasis: {
              lineStyle: {
                color: 'rgba(99,102,241,0.6)',
                width: 2.5,
                opacity: 1,
              },
            },
          })),

          categories: [
            { name: 'KnowledgeDocument' },
            { name: 'KnowledgeEntity' },
            { name: 'DocumentChunk' },
          ],

          force: {
            initIterations: 200,
            repulsion: 200,
            edgeLength: [80, 160],
            gravity: 0.15,
            layoutAnimation: true,
          },

          emphasis: {
            focus: 'adjacency',
            blurScope: 'coordinateSystem',
            lineStyle: { width: 2.5 },
          },

          blur: {
            itemStyle: { opacity: 0.15 },
            label: { opacity: 0 },
            lineStyle: { opacity: 0.05 },
          },

          edgeSymbol: ['none', 'none'],
          edgeLabel: { show: false },
        },
      ],
    };

    chart.setOption(option as any);

    // ── Events ────────────────────────────────────────────────
    chart.off('click');
    chart.on('click', (params: any) => {
      if (params.dataType === 'node') {
        const nodeId = String(params.data.id || '');
        const node = graphData.nodes.find((n) => String(n.id) === nodeId);
        if (node) {
          // Ensure documentId is preserved from ECharts data if state lookup is missing it
          const echartsDocId = params.data.documentId;
          if (echartsDocId && !node.documentId) {
            node.documentId = echartsDocId;
          }
          setSelectedNode({ ...node });
        }
      } else {
        setSelectedNode(null);
      }
    });

    // Track zoom level
    const updateZoom = () => {
      const op = chart.getOption() as any;
      if (op?.series?.[0]?.zoom != null) {
        setZoom(Math.round(op.series[0].zoom * 100));
      }
    };
    chart.off('graphRoam');
    chart.on('graphRoam', updateZoom);
  };

  // ── Helpers ─────────────────────────────────────────────────
  const getCategoryConfig = useCallback(
    (type: string) => CATEGORY_CONFIG[type] || CATEGORY_CONFIG.KnowledgeEntity,
    [],
  );

  const handleZoomIn = () => {
    if (chartInstance.current) {
      const op = chartInstance.current.getOption() as any;
      const current = op?.series?.[0]?.zoom ?? 1;
      const next = Math.min(current * 1.3, 3);
      chartInstance.current.setOption({ series: [{ zoom: next }] });
      setZoom(Math.round(next * 100));
    }
  };

  const handleZoomOut = () => {
    if (chartInstance.current) {
      const op = chartInstance.current.getOption() as any;
      const current = op?.series?.[0]?.zoom ?? 1;
      const next = Math.max(current * 0.7, 0.2);
      chartInstance.current.setOption({ series: [{ zoom: next }] });
      setZoom(Math.round(next * 100));
    }
  };

  const handleReset = () => {
    if (chartInstance.current) {
      chartInstance.current.dispatchAction({ type: 'restore' });
      setZoom(100);
      setSelectedNode(null);
    }
  };

  const handleFit = () => {
    if (chartInstance.current) {
      chartInstance.current.dispatchAction({ type: 'restore' });
      setZoom(100);
    }
  };

  const handleSearch = (value: string) => {
    setSearchTerm(value.trim());
    setSelectedNode(null);
  };

  const handleRebuild = async () => {
    if (rebuilding) return;
    setRebuilding(true);
    setRebuildTask(null);
    try {
      const task = await graphService.rebuildGraph();
      setRebuildTask(task);
      if (task && task.taskId && task.status === 'RUNNING') {
        message.success(`已开始重建知识图谱（共 ${task.total} 篇文档），构建完成后将自动展示最新数据`);
        startPollingRebuild(task.taskId);
      } else if (task && task.status === 'COMPLETED') {
        message.success(task.message || '知识图谱构建完成');
        await fetchGraphData(true);
        setRebuilding(false);
      } else {
        setRebuilding(false);
      }
    } catch (err: any) {
      message.error(err?.message || '重建失败，请重试');
      setRebuilding(false);
    }
  };

  const toggleNodeType = (type: NodeTypeKey) => {
    setNodeTypes((prev) => ({ ...prev, [type]: !prev[type] }));
    setSelectedNode(null);
  };

  // ── Loading skeleton ────────────────────────────────────────
  if (loading) {
    return (
      <div className="knowledge-graph-page">
        <div className="skeleton-bar">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton-card" />
          ))}
        </div>
        <div className="graph-container" style={{ flex: 1 }}>
          <div className="skeleton-sidebar">
            <div className="skeleton-block h-36 w-100" />
            <div className="skeleton-block h-40 w-100" />
            <div className="skeleton-block h-40 w-100" />
            <div className="skeleton-block h-40 w-100" />
          </div>
          <div className="graph-main" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
            <Spin size="large" />
          </div>
        </div>
      </div>
    );
  }

  const { visibleNodes, visibleLinks } = getVisibleGraphData();
  const hasData = visibleNodes.length > 0;
  const visibleNodeMap = new Map(visibleNodes.map((node) => [String(node.id), node]));
  const showFallbackGraphView = hasData && chartUnavailable;
  // 统计数字始终与画布当前展示保持一致，避免左侧数字和右侧图谱对不上
  const visibleStats = buildStats({ nodes: visibleNodes, links: visibleLinks });

  return (
    <div className="knowledge-graph-page">
      {/* ── Stats Bar ─────────────────────────────────── */}
      <div className="graph-stats-bar">
        <div className="graph-stat-card">
          <span className="graph-stat-card-value">{visibleStats.totalNodes}</span>
          <span className="graph-stat-card-label">节点总数</span>
        </div>
        <div className="graph-stat-card">
          <span className="graph-stat-card-value">{visibleStats.totalEdges}</span>
          <span className="graph-stat-card-label">关系总数</span>
        </div>
        <div className="graph-stat-card">
          <span className="graph-stat-card-value">{visibleStats.docCount}</span>
          <span className="graph-stat-card-label">文档节点</span>
        </div>
        <div className="graph-stat-card">
          <span className="graph-stat-card-value">{visibleStats.entityCount}</span>
          <span className="graph-stat-card-label">实体节点</span>
        </div>
        <div className={`graph-view-badge ${conciseMode ? 'concise' : ''}`}>
          {conciseMode ? '精简视图 · 仅展示核心节点' : '完整视图 · 展示全部节点'}
        </div>
      </div>

      <div className="graph-container">
        {/* ── Sidebar ──────────────────────────────────── */}
        <div className="graph-sidebar">
          {/* Rebuild Button */}
          <div className="sidebar-section">
            <Button
              type="primary"
              icon={<ThunderboltOutlined spin={rebuilding} />}
              loading={rebuilding}
              onClick={handleRebuild}
              block
              style={{
                background: 'linear-gradient(135deg, #6366f1, #8b5cf6)',
                border: 'none',
                fontWeight: 600,
              }}
            >
              {rebuilding ? '图谱构建中...' : '生成知识图谱'}
            </Button>
          </div>

          {/* Search */}
          <div className="sidebar-section">
            <div className="graph-section-title">搜索节点</div>
            <Search
              placeholder="输入关键词搜索..."
              value={searchTerm}
              onChange={(e) => {
                const v = e.target.value;
                setSearchTerm(v);
                if (!v.trim()) {
                  setSelectedNode(null);
                }
              }}
              onSearch={handleSearch}
              onClear={() => {
                setSearchTerm('');
                setSelectedNode(null);
              }}
              className="search-box"
              prefix={<SearchOutlined />}
              allowClear
            />
          </div>

          {/* View Mode */}
          <div className="sidebar-section">
            <div className="graph-section-title">视图模式</div>
            <div className="graph-view-mode">
              <button
                className={`graph-view-btn ${conciseMode ? 'active' : ''}`}
                onClick={() => setConciseMode(true)}
              >
                精简视图
              </button>
              <button
                className={`graph-view-btn ${!conciseMode ? 'active' : ''}`}
                onClick={() => setConciseMode(false)}
              >
                完整视图
              </button>
            </div>
            <div className="graph-view-hint">
              {conciseMode
                ? `仅展示文档与关联度最高的 ${CONCISE_MAX_ENTITIES} 个实体（共 ${stats.entityCount} 个），文档块已隐藏`
                : `展示全部 ${stats.totalNodes} 个节点，数据量大时可能较密集`}
            </div>
          </div>

          {/* Type Filters */}
          <div className="sidebar-section">
            <div className="graph-section-title">节点筛选</div>
            <div className="graph-type-filters">
              {(
                [
                  ['KnowledgeDocument', 'doc'],
                  ['KnowledgeEntity', 'entity'],
                  ['DocumentChunk', 'chunk'],
                ] as [NodeTypeKey, string][]
              )
                // 精简视图下不展示文档块节点，因此筛选列表中也不显示文档块选项
                .filter(([type]) => !(conciseMode && type === 'DocumentChunk'))
                .map(([type, cls]) => {
                const cfg = CATEGORY_CONFIG[type];
                const active = nodeTypes[type];
                const count =
                  type === 'KnowledgeDocument'
                    ? stats.docCount
                    : type === 'KnowledgeEntity'
                      ? stats.entityCount
                      : stats.chunkCount;
                const visibleCount =
                  type === 'KnowledgeDocument'
                    ? visibleStats.docCount
                    : type === 'KnowledgeEntity'
                      ? visibleStats.entityCount
                      : visibleStats.chunkCount;
                const countText = visibleCount === count ? String(count) : `${visibleCount}/${count}`;
                return (
                  <button
                    key={type}
                    className={`graph-type-filter ${cls} ${active ? `active type-${cls}` : ''}`}
                    onClick={() => toggleNodeType(type)}
                  >
                    <span className={`graph-type-dot graph-type-dot-${cls}`} style={{ opacity: active ? 1 : 0.4 }} />
                    <div className="graph-type-info">
                      <span className="graph-type-name">{cfg.label}</span>
                      <span className="graph-type-count" title={`当前展示 ${visibleCount} 个，共 ${count} 个`}>
                        {countText}
                      </span>
                    </div>
                  </button>
                );
                })}
            </div>
          </div>

          {/* Node Detail */}
          {selectedNode && (
            <div className="sidebar-section" ref={nodeDetailRef}>
              <div className="graph-section-title">节点详情</div>
              <div className="node-detail-panel">
                <div className="node-detail-header">
                  <div
                    className="node-detail-icon"
                    style={{
                      background: `${getCategoryConfig(selectedNode.type).color}22`,
                      color: getCategoryConfig(selectedNode.type).color,
                    }}
                  >
                    {getCategoryConfig(selectedNode.type).label.charAt(0)}
                  </div>
                  <span className="node-detail-name">{selectedNode.label}</span>
                </div>
                <div className="node-detail-body">
                  <div className="node-detail-row">
                    <span className="node-detail-label">类型</span>
                    <span
                      className="node-detail-tag"
                      style={{
                        background: `${getCategoryConfig(selectedNode.type).color}18`,
                        color: getCategoryConfig(selectedNode.type).color,
                      }}
                    >
                      {getCategoryConfig(selectedNode.type).label}
                    </span>
                  </div>
                  {/* 查看文档按钮 - 放在顶部显眼位置 */}
                  {selectedNode.documentId ? (
                    <div style={{ marginTop: 12, marginBottom: 4 }}>
                      <Button
                        type="primary"
                        block
                        onClick={() => window.open(`/documents/${selectedNode.documentId}`, '_blank')}
                        style={{
                          height: 40,
                          borderRadius: 10,
                          fontWeight: 600,
                          fontSize: 14,
                        }}
                      >
                        查看文档
                      </Button>
                    </div>
                  ) : (
                    <div style={{
                      marginTop: 12, marginBottom: 4,
                      color: 'rgba(148, 163, 184, 0.6)',
                      fontSize: 11, textAlign: 'center',
                    }}>
                      {selectedNode.type === 'KnowledgeEntity'
                        ? '概念实体不关联特定文档，请点击「文档」或「文档块」节点'
                        : '此节点未关联文档'}
                    </div>
                  )}
                  {selectedNode.description && (
                    <div className="node-detail-row">
                      <span className="node-detail-label">描述</span>
                      <span className="node-detail-value">{selectedNode.description}</span>
                    </div>
                  )}
                  {selectedNode.value != null && (
                    <div className="node-detail-row">
                      <span className="node-detail-label">权重</span>
                      <span className="node-detail-value" style={{ fontWeight: 600 }}>
                        {selectedNode.value}
                      </span>
                    </div>
                  )}
                  {selectedNode.properties?.publishTime != null && (
                    <div className="node-detail-row">
                      <span className="node-detail-label">发布时间</span>
                      <span className="node-detail-value">
                        {formatPropertyValue('publishTime', selectedNode.properties.publishTime)}
                      </span>
                    </div>
                  )}
                  {selectedNode.properties &&
                    Object.entries(selectedNode.properties)
                      .filter(([k, v]) => v != null && String(v).length > 0 && !HIDDEN_PROPERTY_KEYS.has(k) && k !== 'publishTime')
                      .slice(0, 6)
                      .map(([k, v]) => (
                        <div className="node-detail-row" key={k}>
                          <span className="node-detail-label">{PROPERTY_LABEL_MAP[k] || k}</span>
                          <span className="node-detail-value">
                            {formatPropertyValue(k, v)}
                          </span>
                        </div>
                      ))}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* ── Graph Canvas ────────────────────────────── */}
        <div className="graph-main" ref={containerRef}>
          <div className="graph-canvas-wrapper">
            {hasData && !chartUnavailable ? (
              <div ref={chartRef} className="graph-canvas" />
            ) : showFallbackGraphView ? (
              <div
                style={{
                  height: '100%',
                  overflow: 'auto',
                  padding: '24px 24px 32px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 20,
                }}
              >
                <div
                  style={{
                    padding: '16px 18px',
                    borderRadius: 16,
                    background: 'rgba(15, 23, 42, 0.72)',
                    border: '1px solid rgba(148, 163, 184, 0.15)',
                    color: '#cbd5e1',
                  }}
                >
                  当前图谱渲染组件不可用，已切换为默认知识图谱视图，节点和关系数据仍可正常查看。
                </div>
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                    gap: 16,
                  }}
                >
                  {visibleNodes.map((node) => {
                    const config = getCategoryConfig(node.type);
                    return (
                      <div
                        key={node.id}
                        style={{
                          padding: 18,
                          borderRadius: 16,
                          background: 'rgba(15, 23, 42, 0.78)',
                          border: `1px solid ${config.color}33`,
                          boxShadow: `0 10px 30px ${config.glow}22`,
                        }}
                      >
                        <div
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: 8,
                            padding: '4px 10px',
                            borderRadius: 999,
                            background: `${config.color}1a`,
                            color: config.color,
                            fontSize: 12,
                            fontWeight: 600,
                            marginBottom: 12,
                          }}
                        >
                          <span
                            style={{
                              width: 8,
                              height: 8,
                              borderRadius: '50%',
                              background: config.color,
                            }}
                          />
                          {config.label}
                        </div>
                        <div style={{ color: '#f8fafc', fontSize: 16, fontWeight: 700, marginBottom: 8 }}>
                          {node.label}
                        </div>
                        <div style={{ color: '#94a3b8', fontSize: 13, lineHeight: 1.7 }}>
                          {node.description || '暂无节点说明'}
                        </div>
                      </div>
                    );
                  })}
                </div>
                <div
                  style={{
                    padding: '20px 22px',
                    borderRadius: 16,
                    background: 'rgba(15, 23, 42, 0.78)',
                    border: '1px solid rgba(148, 163, 184, 0.15)',
                  }}
                >
                  <div style={{ color: '#f8fafc', fontSize: 16, fontWeight: 700, marginBottom: 14 }}>关系概览</div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    {visibleLinks.map((link, index) => (
                      <div
                        key={`${link.source}-${link.target}-${index}`}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 12,
                          padding: '12px 14px',
                          borderRadius: 12,
                          background: 'rgba(255, 255, 255, 0.03)',
                          border: '1px solid rgba(148, 163, 184, 0.08)',
                        }}
                      >
                        <span style={{ color: '#e2e8f0', fontWeight: 600 }}>
                          {visibleNodeMap.get(String(link.source))?.label || link.source}
                        </span>
                        <span
                          style={{
                            padding: '3px 10px',
                            borderRadius: 999,
                            background: 'rgba(99, 102, 241, 0.14)',
                            color: '#c7d2fe',
                            fontSize: 12,
                            fontWeight: 600,
                            whiteSpace: 'nowrap',
                          }}
                        >
                          {link.relation}
                        </span>
                        <span style={{ color: '#e2e8f0', fontWeight: 600, textAlign: 'right' }}>
                          {visibleNodeMap.get(String(link.target))?.label || link.target}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="empty-state">
                <div className="empty-state-icon">
                  <SearchOutlined style={{ color: '#6366f1', fontSize: 28 }} />
                </div>
                <div className="empty-state-title">暂无知识图谱数据</div>
                <div className="empty-state-desc">
                  {searchTerm
                    ? '当前筛选条件下未找到匹配节点，请尝试调整关键词或筛选条件。'
                    : '导入文档后系统将自动构建知识图谱，展示文档、实体和文档块之间的关联关系。'}
                </div>
              </div>
            )}

            {/* ── Rebuild Progress Overlay ─────────────── */}
            {rebuilding && (
              <div className="graph-rebuild-overlay">
                <div className="graph-rebuild-visual">
                  <div className="graph-rebuild-node graph-rebuild-node-main" />
                  <div className="graph-rebuild-node graph-rebuild-node-a" />
                  <div className="graph-rebuild-node graph-rebuild-node-b" />
                  <div className="graph-rebuild-node graph-rebuild-node-c" />
                  <div className="graph-rebuild-link graph-rebuild-link-1" />
                  <div className="graph-rebuild-link graph-rebuild-link-2" />
                  <div className="graph-rebuild-pulse" />
                </div>
                <div className="graph-rebuild-title">正在构建知识图谱</div>
                <div className="graph-rebuild-desc">
                  {rebuildTask && rebuildTask.total > 0
                    ? `已完成 ${rebuildTask.completed + rebuildTask.failed} / ${rebuildTask.total} 篇文档`
                    : '正在提交构建任务，请稍候...'}
                </div>
                {rebuildStartedAtRef.current != null && (
                  <div className="graph-rebuild-elapsed">
                    {(() => {
                      const elapsedSeconds = Math.floor((Date.now() - (rebuildStartedAtRef.current as number)) / 1000);
                      const minutes = Math.floor(elapsedSeconds / 60);
                      const seconds = elapsedSeconds % 60;
                      return `已运行 ${minutes} 分 ${String(seconds).padStart(2, '0')} 秒，正在逐篇处理文档`;
                    })()}
                  </div>
                )}
                {rebuildTask && rebuildTask.total > 0 && (
                  <div className="graph-rebuild-progress-track">
                    <div
                      className="graph-rebuild-progress-fill"
                      style={{
                        width: `${Math.min(
                          100,
                          Math.max(0, Math.round(((rebuildTask.completed + rebuildTask.failed) / rebuildTask.total) * 100)),
                        )}%`,
                      }}
                    />
                  </div>
                )}
                <div className="graph-rebuild-tip">构建完成后将自动展示最新图谱数据</div>
              </div>
            )}

            {/* Floating Controls */}
            <div className="graph-floating-controls">
              {hasData && !chartUnavailable && !rebuilding && (
                <>
                  <button className="graph-btn" onClick={handleZoomOut} title="缩小">
                    <ZoomOutOutlined />
                  </button>
                  <span className="zoom-level-display">{zoom}%</span>
                  <button className="graph-btn" onClick={handleZoomIn} title="放大">
                    <ZoomInOutlined />
                  </button>
                  <span className="zoom-divider" />
                  <button className="graph-btn" onClick={handleFit} title="适应画布">
                    <AimOutlined />
                  </button>
                  <button className="graph-btn" onClick={handleReset} title="重置视图">
                    <ReloadOutlined />
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default KnowledgeGraphPage;
