import type { SystemRole, WorkbenchId } from '@/types/hirejudge'
import type { WorkspaceView } from '@/stores/workbench-store'

export interface WorkbenchMeta {
  id: WorkbenchId
  name: string
  shortName: string
  subtitle: string
  description: string
  badge: string
  isDefault: boolean
  removable: boolean
  allowedRoles: readonly SystemRole[]
  views: readonly WorkspaceView[]
}

export const WORKBENCH_REGISTRY: Record<WorkbenchId, WorkbenchMeta> = {
  general: {
    id: 'general',
    name: '智能工作',
    shortName: '智能工作',
    subtitle: 'OmniWork',
    description: '日常通用 AI 办公工作台：自由问答、文档与表格分析、企业知识库检索、联网调研与飞书协同。',
    badge: '默认',
    isDefault: true,
    removable: false,
    allowedRoles: ['admin', 'hr', 'interviewer', 'approver', 'member'],
    views: ['agent', 'knowledge', 'users', 'governance'],
  },
  hiring: {
    id: 'hiring',
    name: '智筛 · 简历筛选工作台',
    shortName: '简历筛选工作台',
    subtitle: 'HireJudge',
    description: '智能简历解析脱敏、四维岗位匹配打分、原文证据核验、招聘看板、人才库复捞与 Offer 审批。',
    badge: '招聘',
    isDefault: false,
    removable: true,
    allowedRoles: ['admin', 'hr', 'interviewer', 'approver'],
    views: ['agent', 'screening', 'pipeline', 'talent_pool', 'offers', 'queue'],
  },
}

export const WORKBENCH_ORDER: readonly WorkbenchId[] = ['general', 'hiring']

export function canRoleAccessWorkbench(role: SystemRole | null, workbenchId: WorkbenchId): boolean {
  if (!role) return workbenchId === 'general'
  return WORKBENCH_REGISTRY[workbenchId].allowedRoles.includes(role)
}

export function getDefaultWorkbenchForRole(role: SystemRole | null): WorkbenchId {
  if (role === 'hr' || role === 'interviewer' || role === 'approver') {
    return 'hiring'
  }
  return 'general'
}

export function getDefaultPinnedForRole(role: SystemRole | null): WorkbenchId[] {
  if (role === 'admin' || role === 'hr' || role === 'interviewer' || role === 'approver') {
    return ['general', 'hiring']
  }
  return ['general']
}

export function getDefaultViewForWorkbench(
  workbenchId: WorkbenchId,
  role: SystemRole | null
): WorkspaceView {
  if (workbenchId === 'general') {
    return 'agent'
  }
  if (role === 'approver') return 'offers'
  if (role === 'interviewer') return 'screening'
  return 'agent'
}

export function parseWorkbenchFromPath(pathname: string): WorkbenchId | null {
  const clean = pathname.replace(/\/+$/, '') || '/'
  if (clean === '/w/general') return 'general'
  if (clean === '/w/hiring') return 'hiring'
  return null
}

export function getWorkbenchPath(workbenchId: WorkbenchId): string {
  return `/w/${workbenchId}`
}

export function isViewValidForWorkbench(workbenchId: WorkbenchId, view: WorkspaceView): boolean {
  return WORKBENCH_REGISTRY[workbenchId].views.includes(view)
}
