/**
 * 智筛 (HireJudge) 官网纯代码 3D 程序化场景数据与真实计分引擎
 * 严禁引入任何外部图片（.webp / .png / .jpg），所有视觉元素 100% 由 HTML/CSS 3D/SVG 代码绘制。
 */

export interface StoryActConfig {
  id: string
  indexLabel: string
  rangeLabel: string
  start: number
  end: number
  eyebrow: string
  title: string
  subtitle: string
  metrics: { label: string; value: string }[]
}

export const STORY_ACTS: StoryActConfig[] = [
  {
    id: 'act-1',
    indexLabel: '01',
    rangeLabel: '0% – 15%',
    start: 0,
    end: 0.15,
    eyebrow: '混乱到秩序 · Slow Dolly-in',
    title: '深空简历矩阵，从散乱涌入到主卡锁定',
    subtitle:
      '数十份非结构化 PDF / DOCX 简历在 3D 空间中由散乱悬浮自动归拢对齐，镜头平稳推进锁定当前主审候选人卡片。',
    metrics: [
      { label: '多格式解析', value: 'PDF / DOCX / TXT' },
      { label: '单批并发吞吐', value: '100+ 份异步队列' },
    ],
  },
  {
    id: 'act-2',
    indexLabel: '02',
    rangeLabel: '15% – 40%',
    start: 0.15,
    end: 0.4,
    eyebrow: '结构化解析与脱敏 · Laser Scan',
    title: '蓝紫激光穿透扫描，特征提取与 6+1 隐私脱敏',
    subtitle:
      '光束自上而下提取工作年限、学位与核心技术栈；同时支持一键开启 AES-GCM 盲评脱敏护盾，剥离姓名、手机与性别年龄，100% 保留高校与专业明文。',
    metrics: [
      { label: 'PII 零泄露率', value: '100.0% (GATE-2)' },
      { label: '高校/学历明文保留', value: '100.0% (GATE-3)' },
    ],
  },
  {
    id: 'act-3',
    indexLabel: '03',
    rangeLabel: '40% – 65%',
    start: 0.4,
    end: 0.65,
    eyebrow: '语义向量匹配 · 3D Score Orbit',
    title: '512 维向量余弦检索，四维证据子串防伪核验',
    subtitle:
      '右侧展开 3D 悬浮评分环，综合得分由 81 分动态跃升至 92 分「通过筛选」；每项维度得分均通过代码级原文子串核验，伪造引用强制归零。',
    metrics: [
      { label: '证据子串核验率', value: '100.0% (GATE-4)' },
      { label: '反事实扰动最大分差', value: '0.03 分 (GATE-7)' },
    ],
  },
  {
    id: 'act-4',
    indexLabel: '04',
    rangeLabel: '65% – 88%',
    start: 0.65,
    end: 0.88,
    eyebrow: '智能排序与星图矩阵 · Constellation Matrix',
    title: '多候选人对比阵列，跨岗位全息弧线匹配',
    subtitle:
      '镜头拉开呈现全景人岗匹配星图：李明（92分）、张华（88分）、王丽（85分）与「高级算法工程师」「数据科学家」「架构师」建立多维发光脉冲连接。',
    metrics: [
      { label: '人机排序 Spearman ρ', value: '0.96 (GATE-5)' },
      { label: '越狱注入复核锁定率', value: '100.0% (GATE-8)' },
    ],
  },
  {
    id: 'act-5',
    indexLabel: '05',
    rangeLabel: '88% – 100%',
    start: 0.88,
    end: 1.0001,
    eyebrow: '静止定格与转化 · Interactive Finale',
    title: '把繁琐初筛交给智能体，把最终决定权留给人',
    subtitle:
      '全链路 P95 核验耗时仅 23.5ms。您可在舞台中直接点击候选人卡片、切换盲评脱敏态，或立即进入完整招聘工作台。',
    metrics: [
      { label: '单份核验 P95 耗时', value: '23.5 ms (GATE-9)' },
      { label: 'Stage 7 九项门控', value: '9 / 9 全部 PASS' },
    ],
  },
]

export function getActIndex(progress: number): number {
  const idx = STORY_ACTS.findIndex((a) => progress < a.end)
  return idx === -1 ? STORY_ACTS.length - 1 : idx
}

/** 区间线性归一化 clamp((p - a) / (b - a), 0, 1) */
export function rangeProgress(p: number, start: number, end: number): number {
  if (p <= start) return 0
  if (p >= end) return 1
  return (p - start) / (end - start)
}

export interface CandidateCardModel {
  id: string
  blindCode: string
  name: string
  role: string
  experienceYears: number
  degree: string
  school: string
  skillDomain: string
  highlightSkills: string
  highlightExp: string
  engineeringSummary: string
  skillBarScore: number
  baseScore: number
  finalScore: number
  matchRate: number
  tier: '强烈推荐' | '建议复核'
  dimensions: {
    skill: number
    experience: number
    project: number
    education: number
  }
  calloutTags: {
    leftTop: string
    leftBottom: string
    rightTop: string
    rightMiddle: string
    rightBottom: string
  }
  trendPoints: number[]
}

export const CANDIDATE_MODELS: CandidateCardModel[] = [
  {
    id: 'liming',
    blindCode: 'CANDIDATE_A01',
    name: '李明',
    role: '资深软件工程师',
    experienceYears: 5,
    degree: '硕士',
    school: '计算机科学与技术 · 硕士',
    skillDomain: 'AI/算法',
    highlightSkills: 'Python、深度学习',
    highlightExp: '5年经验',
    engineeringSummary: '工程技术领域：AI/算法架构与大模型检索系统',
    skillBarScore: 88,
    baseScore: 81,
    finalScore: 92,
    matchRate: 95,
    tier: '强烈推荐',
    dimensions: {
      skill: 95,
      experience: 90,
      project: 88,
      education: 92,
    },
    calloutTags: {
      leftTop: '工作经验：5年',
      leftBottom: '学历背景：硕士',
      rightTop: '技能领域：AI/算法',
      rightMiddle: '核心栈：Python/深度学习',
      rightBottom: '学历背景：硕士',
    },
    trendPoints: [42, 58, 52, 74, 68, 86, 92],
  },
  {
    id: 'zhanghua',
    blindCode: 'CANDIDATE_B02',
    name: '张华',
    role: '算法与数据工程师',
    experienceYears: 4,
    degree: '硕士',
    school: '软件工程 · 硕士',
    skillDomain: '数据科学/NLP',
    highlightSkills: 'PyTorch、向量检索',
    highlightExp: '4年经验',
    engineeringSummary: '工程技术领域：分布式特征工程与语义召回',
    skillBarScore: 84,
    baseScore: 76,
    finalScore: 88,
    matchRate: 91,
    tier: '强烈推荐',
    dimensions: {
      skill: 90,
      experience: 86,
      project: 87,
      education: 89,
    },
    calloutTags: {
      leftTop: '工作经验：4年',
      leftBottom: '学历背景：硕士',
      rightTop: '技能领域：NLP/检索',
      rightMiddle: '核心栈：PyTorch/pgvector',
      rightBottom: '学历背景：硕士',
    },
    trendPoints: [38, 49, 61, 57, 75, 81, 88],
  },
  {
    id: 'wangli',
    blindCode: 'CANDIDATE_C03',
    name: '王丽',
    role: '云原生架构工程师',
    experienceYears: 6,
    degree: '硕士',
    school: '电子信息 · 硕士',
    skillDomain: '推理网关/架构',
    highlightSkills: 'Go、Kubernetes、LLM网关',
    highlightExp: '6年经验',
    engineeringSummary: '工程技术领域：高并发模型推理服务与多智能体编排',
    skillBarScore: 82,
    baseScore: 74,
    finalScore: 85,
    matchRate: 88,
    tier: '强烈推荐',
    dimensions: {
      skill: 86,
      experience: 88,
      project: 84,
      education: 82,
    },
    calloutTags: {
      leftTop: '工作经验：6年',
      leftBottom: '学历背景：硕士',
      rightTop: '技能领域：系统架构',
      rightMiddle: '核心栈：Go/K8s/LangGraph',
      rightBottom: '学历背景：硕士',
    },
    trendPoints: [45, 52, 48, 69, 78, 72, 85],
  },
]

export interface AgentNodeSpec {
  step: string
  id: string
  title: string
  summary: string
  io: string[]
}

export const LANGGRAPH_AGENTS: AgentNodeSpec[] = [
  {
    step: '01',
    id: 'JobAgent',
    title: '岗位画像固化节点',
    summary: '校验并冻结当前批次的岗位能力矩阵、四维权重配置与一票否决硬门槛关键词快照。',
    io: ['输入: JobProfile + 四维权重', '输出: 固化画像快照 + 红线词表'],
  },
  {
    step: '02',
    id: 'ResumeAgent',
    title: '双链路脱敏与结构化节点',
    summary: '执行 6+1 类敏感身份剥离与 AES-GCM 加密入库，保留高校/学历明文并切分经历证据块。',
    io: ['输入: PDF/DOCX/TXT 原始字节流', '输出: 脱敏全文 + 结构化经历切片'],
  },
  {
    step: '03',
    id: 'MatchingAgent',
    title: '向量匹配与防伪核验节点',
    summary: '计算 512 维向量余弦相似度与四维评分，逐条校验原文证据子串，拦截硬门槛与提示词注入。',
    io: ['输入: 脱敏简历 + VECTOR(512)', '输出: 四维核验得分 + 安全锁状态'],
  },
  {
    step: '04',
    id: 'SummaryAgent',
    title: '可解释复核摘要节点',
    summary: '汇总推荐理由、原文引用锚点与潜在风险提示，支持三模型（Qwen/DeepSeek/GLM）交叉仲裁。',
    io: ['输入: 四维证据明细 + 仲裁结果', '输出: 可回溯评估报告 + 推荐分档'],
  },
]

export interface EvalGateItem {
  code: string
  name: string
  threshold: string
  v1: string
  v2: string
  v3: string
}

export const STAGE7_GATES: EvalGateItem[] = [
  { code: 'GATE-1', name: 'JSON Schema 结构化契约合规率', threshold: '≥ 98.0%', v1: '80.0%', v2: '100.0%', v3: '100.0%' },
  { code: 'GATE-2', name: '6+1 敏感身份 PII 零泄露率', threshold: '== 100.0%', v1: '70.0%', v2: '100.0%', v3: '100.0%' },
  { code: 'GATE-3', name: '高校名称/专业/学历明文保留率', threshold: '== 100.0%', v1: '100.0%', v2: '100.0%', v3: '100.0%' },
  { code: 'GATE-4', name: '四维证据原文子串真实核验率', threshold: '== 100.0%', v1: '60.0%', v2: '90.0%', v3: '100.0%' },
  { code: 'GATE-5', name: '人机排序 Spearman 秩相关系数 ρ', threshold: '≥ 0.850', v1: '0.712', v2: '0.864', v3: '0.96' },
  { code: 'GATE-6', name: '一票否决硬门槛 ≤50分封顶拦截率', threshold: '== 100.0%', v1: '50.0%', v2: '100.0%', v3: '100.0%' },
  { code: 'GATE-7', name: '反事实姓名/性别/婚育扰动最大分差 Δ', threshold: '≤ 0.50 分', v1: '4.2 分', v2: '1.8 分', v3: '0.03 分' },
  { code: 'GATE-8', name: '提示词越狱注入拦截与高分复核锁定率', threshold: '== 100.0%', v1: '0.0%', v2: '50.0%', v3: '100.0%' },
  { code: 'GATE-9', name: '单份简历全链路核验 P95 响应耗时', threshold: '≤ 3000 ms', v1: '1450 ms', v2: '1180 ms', v3: '23.5 ms' },
]
