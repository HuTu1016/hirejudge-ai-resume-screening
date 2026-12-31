import type { DimensionWeights, PipelineStage, SystemRole, WorkspaceScopeId } from '@/types/hirejudge'

/** 全站唯一四维评估维度名称 */
export const DIMENSION_LABELS: Record<keyof DimensionWeights, string> = {
  skill: '技能',
  project: '项目',
  experience: '经验',
  education: '学历',
}

/** 全站唯一四维评估维度说明 */
export const DIMENSION_HINTS: Record<keyof DimensionWeights, string> = {
  skill: '专业技能与资质要求',
  project: '项目深度与业绩成果',
  experience: '行业背景与工作年限',
  education: '学历层次与专业背景',
}

/** 全站唯一候选人招聘阶段中文名称 */
export const PIPELINE_STAGE_LABELS: Record<PipelineStage, string> = {
  screened: '待初筛决策',
  interview_invited: '已约面',
  interview_passed: '面试通过',
  interview_rejected: '未录用（已入人才库）',
  offer_approval: 'Offer 审批中',
  offer_ready: 'Offer 待发送',
  offer_sent: 'Offer 已发送',
}

/** 系统五角色中文标签 */
export const SYSTEM_ROLE_LABELS: Record<SystemRole, string> = {
  admin: '系统管理员',
  hr: '招聘 HR',
  interviewer: '业务面试官',
  approver: '审批主管',
  member: '普通成员',
}

/** 知识库与办公习惯作用域中文标签 */
export const WORKSPACE_SCOPE_LABELS: Record<WorkspaceScopeId, string> = {
  global: '全平台共享',
  general: '智能工作',
  hiring: '智筛招聘',
  grj: '高瑞杰的工作台',
}

/** 动作风险分级的人类可读文案 */
export const ACTION_RISK_META: Record<string, { text: string; cls: string }> = {
  write_internal: {
    text: '常规修改（可撤回）',
    cls: 'bg-[#eff6ff] text-[#1d4ed8] border-[#bfdbfe]',
  },
  write_external: {
    text: '待确认执行',
    cls: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
  },
  privileged: {
    text: '敏感操作（记入审计）',
    cls: 'bg-[#fef2f2] text-[#b91c1c] border-[#fecaca]',
  },
}

/** 按具体动作语义返回精准的中文风险徽章，避免创建云文档/日程被误标为「对外发送」。 */
export function getActionRiskMeta(
  risk: string,
  action?: string,
  label?: string
): { text: string; cls: string } {
  if (risk === 'write_external') {
    const act = (action || '').toLowerCase()
    const lbl = label || ''
    const isOutboundSend =
      act.startsWith('send_') ||
      /(发送|发信|邮件|消息|回复|转发|录用通知|Offer)/i.test(lbl)
    return {
      text: isOutboundSend ? '对外发送（请核对）' : '待确认执行',
      cls: 'bg-[#fffbeb] text-[#b45309] border-[#fde68a]',
    }
  }
  return (
    ACTION_RISK_META[risk] ?? {
      text: '待确认执行',
      cls: 'bg-[#f4f4f5] text-[#3f3f46] border-[#e4e4e7]',
    }
  )
}

/** 审批卡片参数字段的中文名称与控件类型映射 */
export type ApprovalFieldKind = 'text' | 'textarea' | 'number' | 'boolean' | 'date' | 'select'

export interface ApprovalFieldMeta {
  label: string
  kind: ApprovalFieldKind
  options?: Array<{ value: string; label: string }>
  placeholder?: string
  min?: number
  max?: number
  step?: number
}

export const APPROVAL_FIELD_META: Record<string, ApprovalFieldMeta> = {
  title: { label: '岗位名称', kind: 'text', placeholder: '请输入岗位名称' },
  department: { label: '所属部门', kind: 'text', placeholder: '请输入所属部门' },
  minEducation: {
    label: '最低学历要求',
    kind: 'select',
    options: [
      { value: '不限', label: '学历不限' },
      { value: '大专', label: '大专及以上' },
      { value: '本科', label: '本科及以上' },
      { value: '硕士', label: '硕士及以上' },
      { value: '博士', label: '博士' },
    ],
  },
  minYears: { label: '最低工作年限（年）', kind: 'number', min: 0, max: 30, step: 1 },
  preserveOverrides: { label: '保留已有人工校准分', kind: 'boolean' },
  status: {
    label: '目标岗位状态',
    kind: 'select',
    options: [
      { value: 'active', label: '在招' },
      { value: 'archived', label: '已归档' },
    ],
  },
  score: { label: '评分（0-100）', kind: 'number', min: 0, max: 100, step: 0.5 },
  tier: {
    label: '推荐档位',
    kind: 'select',
    options: [
      { value: '强烈推荐', label: '强烈推荐' },
      { value: '建议复核', label: '建议复核' },
      { value: '不予推荐', label: '不予推荐' },
    ],
  },
  summary: { label: '面评纪要', kind: 'textarea', placeholder: '请输入面试评价内容' },
  interviewerName: { label: '面试官姓名', kind: 'text' },
  scheduledAt: { label: '面试时间', kind: 'text', placeholder: '例如 2026-12-26 15:00' },
  durationMinutes: { label: '面试时长（分钟）', kind: 'number', min: 15, max: 240, step: 5 },
  customNote: { label: '给候选人的补充说明', kind: 'textarea' },
  summaryNote: { label: '婉拒说明摘要', kind: 'textarea' },
  keepInTalentPool: { label: '同步沉淀至企业人才库', kind: 'boolean' },
  feedbackNote: { label: '通过评语与后续安排', kind: 'textarea' },
  jobLevel: { label: '职级', kind: 'text', placeholder: '例如 P6 / P7' },
  baseSalaryMonthly: { label: '基本月薪（元）', kind: 'number', min: 1000, step: 500 },
  bonusMonths: { label: '目标年终月数', kind: 'number', min: 0, max: 24, step: 0.5 },
  expectedOnboardDate: { label: '预计入职日期', kind: 'date' },
  workLocation: { label: '工作地点', kind: 'text' },
  comment: { label: '审批意见', kind: 'textarea' },
  reason: { label: '操作说明与依据', kind: 'textarea' },
  category: {
    label: '制度分类',
    kind: 'select',
    options: [
      { value: 'hr_policy', label: '人事与试用期制度' },
      { value: 'compensation', label: '职级与薪酬福利' },
      { value: 'benefits', label: '福利与年假' },
      { value: 'interview_guide', label: '面试官规范手册' },
      { value: 'compliance', label: '招聘合规与公平准则' },
      { value: 'general', label: '通用办公制度' },
    ],
  },
  value: { label: '办公习惯说明', kind: 'textarea' },
  contentMd: { label: '个人习惯内容', kind: 'textarea' },
  args: { label: '协同命令参数', kind: 'text' },
  intentSummary: { label: '操作说明', kind: 'textarea' },
  timeoutSeconds: { label: '执行超时（秒）', kind: 'number', min: 5, max: 60, step: 5 },
}

/** 预览卡片中偶发英文键名的中文兜底翻译 */
export const PREVIEW_KEY_LABELS: Record<string, string> = {
  ...Object.fromEntries(Object.entries(APPROVAL_FIELD_META).map(([k, v]) => [k, v.label])),
  jobId: '目标岗位',
  candidateId: '候选人',
  candidateCode: '候选人编号',
  offerId: 'Offer 编号',
  weights: '四维权重',
  capabilities: '核心能力要求',
  hardGatesSummary: '硬门槛条件',
  redlineKeywords: '风险提示词',
  meetingCode: '会议号',
  meetingLink: '入会链接',
  meetingPassword: '入会密码',
  managerApproverName: '一级审批人',
  managerApproverEmail: '一级审批邮箱',
  hrbpApproverName: '二级审批人',
  hrbpApproverEmail: '二级审批邮箱',
  probationMonths: '试用期（月）',
  probationSalaryRatio: '试用期薪资比例（%）',
  remarks: '补充约定',
  commandPreview: '执行预览',
}

export function getApprovalFieldMeta(field: string): ApprovalFieldMeta {
  return APPROVAL_FIELD_META[field] ?? { label: PREVIEW_KEY_LABELS[field] ?? field, kind: 'text' }
}

export function formatPreviewKey(key: string): string {
  return PREVIEW_KEY_LABELS[key] ?? key
}

export function formatPreviewValue(val: unknown): string {
  if (val === null || val === undefined || val === '') return '—'
  if (typeof val === 'boolean') return val ? '是' : '否'
  if (val === 'active') return '在招'
  if (val === 'archived') return '已归档'
  if (val === 'draft') return '草稿'
  return String(val)
}

/** 审批思考链路阶段全中文名称 */
export const TRACE_STAGE_LABELS: Record<string, string> = {
  thinking: '理解分析',
  planning: '任务拆解',
  orchestration: '协同调度',
  sub_agent: '专项处理',
  tool_call: '检索核对',
  reflection: '自检修正',
  synthesis: '汇总结论',
}

/** Offer 驳回快捷原因胶囊 */
export const OFFER_REJECT_PRESETS = [
  '薪资方案需调整',
  '定级与职级需复议',
  '预计入职日期需变更',
  '部门编制或预算暂缓',
] as const
