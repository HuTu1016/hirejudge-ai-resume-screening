import { apiRequest, resolveApiUrl } from '@/api/client'
import { getMemoryAdminToken } from '@/api/auth-token'
import type { RoleMode } from '@/types/hirejudge'
import type {
  PersonalActiveRulesSummary,
  PersonalGoalItem,
  PersonalOverviewData,
  PersonalProfile,
  PersonalProfilePrefs,
  PersonalRepeatRule,
  PersonalRuleApplyMode,
  PersonalRuleItem,
  PersonalRuleKind,
  PersonalRuleTemplate,
  PersonalScene,
  PersonalSubtaskItem,
  PersonalTodoBucket,
  PersonalTodoItem,
  PersonalTodoItemType,
  StudyDocumentDetail,
  StudyDocumentSummary,
  StudyFeynmanAttempt,
  StudyNodeItem,
  StudyReviewCardItem,
  StudyTransferDrill,
} from '@/types/personal'

interface AuthContext {
  viewEpoch: number
  roleMode: RoleMode
  signal?: AbortSignal
}

export function fetchPersonalOverview(ctx: AuthContext) {
  return apiRequest<PersonalOverviewData>('/api/v1/personal/overview', {
    method: 'GET',
    ...ctx,
  })
}

// =============================================================================
// 我的规则（ME.md + 场景规则包 + /快捷技能 + 个人习惯 + 导入导出）
// =============================================================================

export function fetchPersonalProfile(ctx: AuthContext) {
  return apiRequest<PersonalProfile>('/api/v1/personal/rules/profile', {
    method: 'GET',
    ...ctx,
  })
}

export function updatePersonalProfile(
  payload: {
    constitutionMd?: string
    constitutionEnabled?: boolean
    versionNote?: string
    prefs?: Partial<PersonalProfilePrefs>
  },
  ctx: AuthContext
) {
  return apiRequest<PersonalProfile>('/api/v1/personal/rules/profile', {
    method: 'PUT',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function rollbackPersonalProfile(targetVersion: number, ctx: AuthContext) {
  return apiRequest<PersonalProfile>('/api/v1/personal/rules/profile/rollback', {
    method: 'POST',
    body: JSON.stringify({ targetVersion }),
    ...ctx,
  })
}

export function generateConstitutionDraft(
  payload: { roleBackground: string; communicationStyle: string; taboosAndGoals: string },
  ctx: AuthContext
) {
  return apiRequest<{ constitutionMd: string }>('/api/v1/personal/rules/profile/generate', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function previewChatWithConstitution(
  payload: { draftConstitutionMd: string; testPrompt: string; scene?: PersonalScene },
  ctx: AuthContext
) {
  return apiRequest<{ reply: string; modelSlot: string; usedDraftChars: number; degraded: boolean }>(
    '/api/v1/personal/rules/preview-chat',
    {
      method: 'POST',
      body: JSON.stringify(payload),
      ...ctx,
    }
  )
}

export function fetchPersonalRuleTemplates(ctx: AuthContext) {
  return apiRequest<PersonalRuleTemplate[]>('/api/v1/personal/rules/templates', {
    method: 'GET',
    ...ctx,
  })
}

export function fetchPersonalActiveRules(scene: PersonalScene, ctx: AuthContext) {
  return apiRequest<PersonalActiveRulesSummary>(
    `/api/v1/personal/rules/active-context?scene=${encodeURIComponent(scene)}`,
    {
      method: 'GET',
      ...ctx,
    }
  )
}

export function fetchPersonalRules(ctx: AuthContext, kind?: PersonalRuleKind) {
  const qs = kind ? `?kind=${encodeURIComponent(kind)}` : ''
  return apiRequest<PersonalRuleItem[]>(`/api/v1/personal/rules/items${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function createPersonalRule(
  payload: {
    kind: PersonalRuleKind
    name: string
    slug?: string
    description?: string
    contentMd: string
    applyMode?: PersonalRuleApplyMode
    scenes?: string[]
    aliases?: string[]
    source?: string
    priority?: number
    enabled?: boolean
  },
  ctx: AuthContext
) {
  return apiRequest<PersonalRuleItem>('/api/v1/personal/rules/items', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function updatePersonalRule(
  ruleId: string,
  payload: Partial<{
    name: string
    slug: string
    description: string
    contentMd: string
    applyMode: PersonalRuleApplyMode
    scenes: string[]
    aliases: string[]
    priority: number
    enabled: boolean
  }>,
  ctx: AuthContext
) {
  return apiRequest<PersonalRuleItem>(`/api/v1/personal/rules/items/${encodeURIComponent(ruleId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function deletePersonalRule(ruleId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/personal/rules/items/${encodeURIComponent(ruleId)}`,
    {
      method: 'DELETE',
      ...ctx,
    }
  )
}

export function importPersonalDotFile(
  payload: { filename: string; contentMd: string; targetKind?: 'auto' | 'constitution' | 'rule' | 'command' },
  ctx: AuthContext
) {
  return apiRequest<{ importedAs: string; item?: PersonalRuleItem; profile?: PersonalProfile }>(
    '/api/v1/personal/rules/import',
    {
      method: 'POST',
      body: JSON.stringify(payload),
      ...ctx,
    }
  )
}

export async function downloadPersonalDotZip(ctx: AuthContext): Promise<Blob> {
  const token = getMemoryAdminToken()
  const headers: Record<string, string> = {
    'X-Role-Mode': ctx.roleMode,
    'X-View-Epoch': String(ctx.viewEpoch),
    'X-Admin-Scope': 'true',
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
    headers['X-HireJudge-Token'] = token
  }
  const resp = await fetch(resolveApiUrl('/api/v1/personal/rules/export'), {
    method: 'GET',
    headers,
  })
  if (!resp.ok) {
    throw new Error(`导出配置包失败（HTTP ${resp.status}）`)
  }
  return resp.blob()
}

// =============================================================================
// 待办与短/长期目标
// =============================================================================

export function fetchPersonalGoals(ctx: AuthContext, includeArchived = false) {
  return apiRequest<PersonalGoalItem[]>(
    `/api/v1/personal/goals?include_archived=${includeArchived ? 'true' : 'false'}`,
    { method: 'GET', ...ctx }
  )
}

export function createPersonalGoal(
  payload: {
    parentGoalId?: string | null
    horizon: 'short_term' | 'long_term'
    title: string
    description?: string
    targetDate?: string | null
    progressMode?: 'auto' | 'manual'
    manualProgress?: number
  },
  ctx: AuthContext
) {
  return apiRequest<PersonalGoalItem>('/api/v1/personal/goals', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function updatePersonalGoal(
  goalId: string,
  payload: Partial<{
    parentGoalId: string | null
    horizon: 'short_term' | 'long_term'
    title: string
    description: string
    targetDate: string | null
    status: 'active' | 'completed' | 'archived'
    progressMode: 'auto' | 'manual'
    manualProgress: number
  }>,
  ctx: AuthContext
) {
  return apiRequest<PersonalGoalItem>(`/api/v1/personal/goals/${encodeURIComponent(goalId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function deletePersonalGoal(goalId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/personal/goals/${encodeURIComponent(goalId)}`,
    { method: 'DELETE', ...ctx }
  )
}

export function fetchPersonalTodos(
  ctx: AuthContext,
  params?: {
    bucket?: 'all' | PersonalTodoBucket
    status?: 'todo' | 'done' | 'all'
    goalId?: string
    maxMinutes?: number
  }
) {
  const qs = new URLSearchParams()
  if (params?.bucket) qs.set('bucket', params.bucket)
  if (params?.status) qs.set('status', params.status)
  if (params?.goalId) qs.set('goal_id', params.goalId)
  if (params?.maxMinutes) qs.set('max_minutes', String(params.maxMinutes))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiRequest<PersonalTodoItem[]>(`/api/v1/personal/todos${suffix}`, {
    method: 'GET',
    ...ctx,
  })
}

export function createPersonalTodo(
  payload: {
    goalId?: string | null
    title: string
    notes?: string
    itemType?: PersonalTodoItemType
    bucket?: PersonalTodoBucket
    priority?: 1 | 2 | 3
    energyMinutes?: number | null
    subtasks?: PersonalSubtaskItem[]
    scheduledDate?: string | null
    remindAt?: string | null
    repeatRule?: PersonalRepeatRule
  },
  ctx: AuthContext
) {
  return apiRequest<PersonalTodoItem>('/api/v1/personal/todos', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function updatePersonalTodo(
  todoId: string,
  payload: Partial<{
    goalId: string | null
    clearGoal: boolean
    title: string
    notes: string
    itemType: PersonalTodoItemType
    bucket: PersonalTodoBucket
    status: 'todo' | 'done' | 'dropped'
    priority: 1 | 2 | 3
    energyMinutes: number | null
    subtasks: PersonalSubtaskItem[]
    scheduledDate: string | null
    clearSchedule: boolean
    remindAt: string | null
    clearRemind: boolean
    repeatRule: PersonalRepeatRule
  }>,
  ctx: AuthContext
) {
  return apiRequest<PersonalTodoItem>(`/api/v1/personal/todos/${encodeURIComponent(todoId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function togglePersonalTodo(todoId: string, ctx: AuthContext) {
  return apiRequest<PersonalTodoItem>(`/api/v1/personal/todos/${encodeURIComponent(todoId)}/toggle`, {
    method: 'POST',
    ...ctx,
  })
}

export function deferPersonalTodo(
  todoId: string,
  target: 'tomorrow' | 'next_week' | 'anytime',
  ctx: AuthContext
) {
  return apiRequest<PersonalTodoItem>(`/api/v1/personal/todos/${encodeURIComponent(todoId)}/defer`, {
    method: 'POST',
    body: JSON.stringify({ target }),
    ...ctx,
  })
}

export function ackPersonalTodoReminder(
  todoId: string,
  action: 'ack' | 'snooze_15m' | 'snooze_1h' | 'done',
  ctx: AuthContext
) {
  return apiRequest<PersonalTodoItem>(`/api/v1/personal/todos/${encodeURIComponent(todoId)}/ack-reminder`, {
    method: 'POST',
    body: JSON.stringify({ action }),
    ...ctx,
  })
}

export function deletePersonalTodo(todoId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/personal/todos/${encodeURIComponent(todoId)}`,
    { method: 'DELETE', ...ctx }
  )
}

export function aiCapturePersonalTodos(
  payload: { text: string; defaultGoalId?: string | null },
  ctx: AuthContext
) {
  return apiRequest<{ created: PersonalTodoItem[]; count: number }>('/api/v1/personal/todos/ai-capture', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function aiPlanTodayTodos(ctx: AuthContext) {
  return apiRequest<{ focusIds: string[]; planMarkdown: string; overloadWarning: string }>(
    '/api/v1/personal/todos/ai-plan-today',
    { method: 'POST', ...ctx }
  )
}

export function aiWeeklyReviewTodos(ctx: AuthContext) {
  return apiRequest<{ reviewMd: string; suggestedHabit: string; doneCount: number; stuckCount: number }>(
    '/api/v1/personal/todos/ai-weekly-review',
    { method: 'POST', ...ctx }
  )
}

export function aiBreakdownTodo(todoId: string, ctx: AuthContext) {
  return apiRequest<PersonalTodoItem>(
    `/api/v1/personal/todos/${encodeURIComponent(todoId)}/ai-breakdown`,
    { method: 'POST', ...ctx }
  )
}

// =============================================================================
// 学习工坊（Markdown / PDF 举一反三引擎）
// =============================================================================

export function fetchStudyDocuments(ctx: AuthContext) {
  return apiRequest<StudyDocumentSummary[]>('/api/v1/personal/study/documents', {
    method: 'GET',
    ...ctx,
  })
}

export function uploadStudyDocument(formData: FormData, ctx: AuthContext) {
  return apiRequest<StudyDocumentDetail>('/api/v1/personal/study/documents', {
    method: 'POST',
    body: formData,
    ...ctx,
  })
}

export function fetchStudyDocumentDetail(docId: string, ctx: AuthContext) {
  return apiRequest<StudyDocumentDetail>(
    `/api/v1/personal/study/documents/${encodeURIComponent(docId)}`,
    { method: 'GET', ...ctx }
  )
}

export function deleteStudyDocument(docId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/personal/study/documents/${encodeURIComponent(docId)}`,
    { method: 'DELETE', ...ctx }
  )
}

export function customizeStudyRoadmap(
  docId: string,
  payload: {
    masteryTarget: 'overview' | 'practical' | 'transfer'
    paceMode: 'single_session' | 'multi_day'
    paceDays?: number
    goalId?: string | null
  },
  ctx: AuthContext
) {
  return apiRequest<StudyDocumentDetail>(
    `/api/v1/personal/study/documents/${encodeURIComponent(docId)}/customize`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
      ...ctx,
    }
  )
}

export function submitFeynmanExplanation(nodeId: string, explanation: string, ctx: AuthContext) {
  return apiRequest<{ attempt: StudyFeynmanAttempt; node: StudyNodeItem }>(
    `/api/v1/personal/study/nodes/${encodeURIComponent(nodeId)}/feynman`,
    {
      method: 'POST',
      body: JSON.stringify({ explanation }),
      ...ctx,
    }
  )
}

export function generateStudyNodeDrills(nodeId: string, forceRefresh: boolean, ctx: AuthContext) {
  return apiRequest<{ drills: StudyTransferDrill[]; node: StudyNodeItem }>(
    `/api/v1/personal/study/nodes/${encodeURIComponent(nodeId)}/drills?force_refresh=${forceRefresh ? 'true' : 'false'}`,
    { method: 'POST', ...ctx }
  )
}

export function answerStudyNodeDrill(
  nodeId: string,
  drillId: string,
  answer: string,
  ctx: AuthContext
) {
  return apiRequest<{ drill: StudyTransferDrill; node: StudyNodeItem }>(
    `/api/v1/personal/study/nodes/${encodeURIComponent(nodeId)}/drills/${encodeURIComponent(drillId)}/answer`,
    {
      method: 'POST',
      body: JSON.stringify({ answer }),
      ...ctx,
    }
  )
}

export function addStudyNodeToTodo(
  nodeId: string,
  payload: {
    bucket?: 'now' | 'scheduled' | 'anytime'
    scheduledDate?: string | null
    goalId?: string | null
    energyMinutes?: number
  },
  ctx: AuthContext
) {
  return apiRequest<{ todo: PersonalTodoItem; nodeId: string }>(
    `/api/v1/personal/study/nodes/${encodeURIComponent(nodeId)}/add-to-todo`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
      ...ctx,
    }
  )
}

export function requestStudySelectionAssist(
  docId: string,
  payload: { selectedText: string; mode: 'analogy' | 'drill' | 'card'; sectionId?: string },
  ctx: AuthContext
) {
  return apiRequest<{
    title: string
    answerMd?: string
    referenceAnswer?: string
    frontPrompt?: string
    backAnswer?: string
  }>(`/api/v1/personal/study/documents/${encodeURIComponent(docId)}/selection-assist`, {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function exportStudyMasteryNotes(docId: string, ctx: AuthContext) {
  return apiRequest<{ masteryNotesMd: string; filename: string }>(
    `/api/v1/personal/study/documents/${encodeURIComponent(docId)}/export-notes`,
    { method: 'POST', ...ctx }
  )
}

export function updateStudyMasteryNotes(docId: string, masteryNotesMd: string, ctx: AuthContext) {
  return apiRequest<{ saved: boolean; masteryNotesMd: string }>(
    `/api/v1/personal/study/documents/${encodeURIComponent(docId)}/notes`,
    {
      method: 'PUT',
      body: JSON.stringify({ masteryNotesMd }),
      ...ctx,
    }
  )
}

export function fetchStudyReviewCards(ctx: AuthContext, opts?: { dueOnly?: boolean; documentId?: string }) {
  const qs = new URLSearchParams()
  if (opts?.dueOnly) qs.set('due_only', 'true')
  if (opts?.documentId) qs.set('document_id', opts.documentId)
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiRequest<StudyReviewCardItem[]>(`/api/v1/personal/study/review-cards${suffix}`, {
    method: 'GET',
    ...ctx,
  })
}

export function createStudyReviewCard(
  payload: {
    documentId: string
    nodeId?: string | null
    cardType?: 'concept' | 'feynman_gap' | 'transfer' | 'counterexample'
    frontPrompt: string
    backAnswer: string
    sourceQuote?: string
    sourceSectionId?: string
  },
  ctx: AuthContext
) {
  return apiRequest<StudyReviewCardItem>('/api/v1/personal/study/review-cards', {
    method: 'POST',
    body: JSON.stringify(payload),
    ...ctx,
  })
}

export function gradeStudyReviewCard(
  cardId: string,
  rating: 'forgot' | 'fuzzy' | 'mastered',
  ctx: AuthContext
) {
  return apiRequest<StudyReviewCardItem>(
    `/api/v1/personal/study/review-cards/${encodeURIComponent(cardId)}/grade`,
    {
      method: 'POST',
      body: JSON.stringify({ rating }),
      ...ctx,
    }
  )
}

export function deleteStudyReviewCard(cardId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/personal/study/review-cards/${encodeURIComponent(cardId)}`,
    { method: 'DELETE', ...ctx }
  )
}
