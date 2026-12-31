import type { CandidateSummary, RecommendationTier, StatusBadgeKind } from '@/types/hirejudge'

export const fmtInt = new Intl.NumberFormat('zh-CN')
export const fmtScore = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})

export function safeText(val: unknown, fallback = '-'): string {
  if (val === null || val === undefined) return fallback
  const s = String(val).replace(/\s+/g, ' ').trim()
  return s.length > 0 ? s : fallback
}

/** 将内部系统编号 CAND-001 转为直观中文「候选人 001」，保留原始值兜底。 */
export function formatCandidateLabel(code?: string | null, fallback = '当前候选人'): string {
  const s = (code ?? '').trim()
  if (!s) return fallback
  const m = /^CAND[-_\s]*(\d+)$/i.exec(s)
  if (m) return `候选人 ${m[1].padStart(3, '0')}`
  return s
}

/** 优先展示候选人真实姓名；未提取到姓名时回退至系统编号展示。 */
export function resolveCandidateName(
  realName?: string | null,
  code?: string | null,
  fallback = '当前候选人'
): string {
  const clean = (realName ?? '').trim()
  if (clean && clean !== '-' && clean !== '匿名候选人') {
    return clean
  }
  return formatCandidateLabel(code, fallback)
}

/** 将内部证据角标 E1 / 1 转为直观中文「依据 1」。 */
export function formatEvidenceTag(tagOrIndex?: string | number | null): string {
  if (typeof tagOrIndex === 'number' && Number.isFinite(tagOrIndex)) {
    return `依据 ${tagOrIndex}`
  }
  const s = String(tagOrIndex ?? '').trim()
  const m = /^(?:E|依据\s*)(\d+)$/i.exec(s)
  if (m) return `依据 ${m[1]}`
  return s || '依据'
}

/** 将评估模型模式 1M / 3M 转为易懂中文。 */
export function formatModelMode(mode?: string | null): string {
  if (mode === '3M') return '三模型复核'
  if (mode === '1M') return '单模型'
  return mode || '单模型'
}

/** 将面试题优先级 P0 / P1 转为易懂中文。 */
export function formatQuestionPriority(priority?: string | null): string {
  if (priority === 'P0') return '必问'
  if (priority === 'P1') return '加分追问'
  return priority || '必问'
}

const PII_PLACEHOLDER_LABELS: Record<string, string> = {
  PERSON: '[姓名已脱敏]',
  NAME: '[姓名已脱敏]',
  PHONE: '[手机已脱敏]',
  MOBILE: '[手机已脱敏]',
  TEL: '[电话已脱敏]',
  EMAIL: '[邮箱已脱敏]',
  ID_CARD: '[证件已脱敏]',
  IDCARD: '[证件已脱敏]',
  GENDER: '[性别已脱敏]',
  AGE: '[年龄已脱敏]',
  BIRTH: '[出生日期已脱敏]',
  MARITAL: '[婚育已脱敏]',
  ADDRESS: '[地址已脱敏]',
  WECHAT: '[微信已脱敏]',
  QQ: '[QQ已脱敏]',
}

/**
 * 将历史或后端返回的晦涩内部标记转为面向业务人员的可读文本：
 * - `<PERSON_1>` / `<PHONE_1>` 等脱敏占位符 -> `[姓名已隐藏]` / `[手机已隐藏]`
 * - `[E1]` -> `[依据1]`
 * - `CAND-001` -> `候选人 001`
 */
export function formatDisplayText(text?: string | null): string {
  if (!text) return ''
  return text
    .replace(/<([A-Z_]+?)(?:_\d+)?>/g, (full, key: string) => PII_PLACEHOLDER_LABELS[key] ?? full)
    .replace(/\[E(\d+)\]/gi, '[依据$1]')
    .replace(/\bCAND-(\d{1,5})\b/gi, (_, num: string) => `候选人 ${num.padStart(3, '0')}`)
    .replace(
      /[（(]?\s*(?:jobId|candidateId|fileId|threadId)\s*[=：:]\s*[0-9a-f-]{8,36}\s*[）)]?[，,、;；]?/gi,
      ''
    )
    .replace(/[（(]\s*(?:lark_cli|dingtalk_cli|wecom_cli|lark-cli|wecom-cli|dws|read_kb_doc)\s*[)）]/gi, '')
    .replace(/通过飞书工具连接飞书查询或执行您指定的操作/g, '连接您的飞书账号查询或处理这项操作')
    .replace(/\bOmniSupervisor\b/g, '智能助手')
}

const AGENT_LABELS_CN: Record<string, string> = {
  OmniSupervisor: '总控调度',
  JobAgent: '岗位规则助手',
  ResumeAgent: '简历核查助手',
  MatchingAgent: '人才匹配助手',
  SummaryAgent: '对比与面试助手',
  OutreachAgent: '沟通与录用助手',
  DataAgent: '文档表格助手',
  ResearchAgent: '制度与调研助手',
}

const TOOL_LABELS_CN: Record<string, string> = {
  delegate: '任务委派',
  delegate_parallel: '并行委派',
  plan_tasks: '任务规划',
  submit_action: '权限审批提交',
  ask_user: '需求澄清',
  search_jobs: '查询岗位',
  get_job_rules: '读取岗位规则',
  parse_jd: '拆解岗位 JD',
  diagnose_funnel: '诊断招聘漏斗',
  simulate_weights: '权重模拟试算',
  search_evidence: '检索简历依据',
  get_parse_report: '检查解析质量',
  audit_timeline: '核验工作时间线',
  search_candidates: '检索候选人',
  match_skills: '核验核心技能',
  check_knockout: '核查硬门槛',
  score_candidate: '复核四维评分',
  build_pk_table: '生成横向对比',
  get_candidate_context: '读取候选人档案',
  generate_interview_guide: '生成核心面试题',
  digest_interview_notes: '整理面试评价',
  build_recruiting_report: '汇总招聘周报',
  read_office_file: '读取办公文档',
  profile_table: '分析表格结构',
  analyze_table: '统计分析表格',
  export_file: '导出文件',
  search_kb: '检索企业知识库',
  read_kb_doc: '读取知识库文档',
  lark_cli: '飞书协同',
  dingtalk_cli: '钉钉协同',
  wecom_cli: '企业微信协同',
  memory_read: '读取办公习惯',
  memory_write: '保存办公习惯',
  undo_action: '撤销操作',
  artifact_self_heal: '页面质检自愈',
  html_continuation: '补全页面代码',
  fallback_router: '规则兜底',
  loop_guard: '防重复拦截',
  budget_converge: '阶段成果汇总',
  web_search: '联网市场调研',
  fetch_url: '读取网页资料',
  check_outbox: '核查发件记录',
  list_pending_offers: '巡检待审批 Offer',
  parse_meeting_invite: '解析会议邀请',
}

/** 将执行链路中的英文智能体与工具名映射为直观中文标签。 */
export function formatAgentTraceBadge(kind: 'agent' | 'tool', agent: string, toolName?: string): string {
  const agentCn = AGENT_LABELS_CN[agent] ?? agent
  if (kind === 'agent' || !toolName) return agentCn
  const toolCn = TOOL_LABELS_CN[toolName] ?? toolName
  return `${agentCn} · ${toolCn}`
}

export function effectiveScore(c: Pick<CandidateSummary, 'aiScore' | 'overrideScore'>): number {
  const raw =
    c.overrideScore !== null && c.overrideScore !== undefined && !Number.isNaN(Number(c.overrideScore))
      ? Number(c.overrideScore)
      : Number(c.aiScore ?? 0)
  return Number.isFinite(raw) ? raw : 0
}

export const TIER_BADGE_VARIANT: Record<RecommendationTier, 'success' | 'warning' | 'danger'> = {
  强烈推荐: 'success',
  建议复核: 'warning',
  不予推荐: 'danger',
}

export const TIER_ANCHOR_CLASS: Record<RecommendationTier, string> = {
  强烈推荐: 'bg-success-solid',
  建议复核: 'bg-warning-solid',
  不予推荐: 'bg-danger-solid',
}

export const TIER_BAR_COLOR: Record<RecommendationTier, string> = {
  强烈推荐: 'var(--success-solid)',
  建议复核: 'var(--warning-solid)',
  不予推荐: 'var(--danger-solid)',
}

export const STATUS_BADGE_META: Record<
  StatusBadgeKind,
  { variant: 'calibrated' | 'warning' | 'danger'; label: string }
> = {
  calibrated: { variant: 'calibrated', label: '已人工校准' },
  model_divergence: { variant: 'warning', label: '分歧待复核' },
  rule_changed: { variant: 'warning', label: '规则变更待复核' },
  prompt_injection: { variant: 'danger', label: '注入已拦截' },
  knockout_failed: { variant: 'danger', label: '未过硬门槛' },
}
