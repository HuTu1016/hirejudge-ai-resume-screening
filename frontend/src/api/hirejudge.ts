import { apiRequest, resolveApiUrl } from '@/api/client'
import { getMemoryAdminToken } from '@/api/auth-token'
import type {
  AgentActionExecuted,
  AgentApprovalRequest,
  AgentDoneMeta,
  AgentFileListItem,
  AgentMemoryItem,
  AgentPlanItem,
  AgentStageEvent,
  AgentStepEvent,
  AgentThreadDetail,
  AgentThreadSummary,
  AgentToolCallEvent,
  AgentToolResultEvent,
  AgentUploadedFile,
  ArtifactMutationResponse,
  BatchEmailSendResponse,
  BatchQueueItem,
  CandidateDetail,
  CandidateSummary,
  CopilotActionCard,
  CopilotCitationItem,
  CopilotDoneMeta,
  CopilotToolTraceItem,
  CreateJobInput,
  CreateUserInput,
  DimensionWeights,
  DingTalkBindingStatus,
  DingTalkLoginStartResponse,
  EmailOutboxItem,
  EvalRunSnapshot,
  ExecutionMode,
  ExecutionModeSnapshot,
  FunnelStats,
  InterviewQuestionItem,
  JobMemberItem,
  JobProfile,
  KbDocumentItem,
  KbSearchResponse,
  OfferRecordItem,
  OfferSendEmailResponse,
  ParsedJdDraft,
  PiiAuditLogItem,
  QuarantineDocument,
  RecommendationTier,
  RoleMode,
  SafetyPreviewResult,
  SafetyRuleItem,
  SystemHealthSnapshot,
  SystemRole,
  TalentPoolItem,
  TalentPoolRecommendItem,
  UnmaskedPiiPayload,
  UpdateUserInput,
  UserItem,
  WorkbenchesResponse,
  WorkbenchHandoffEvent,
  WorkbenchId,
  WorkspaceScopeId,
} from '@/types/hirejudge'

export interface AuthContext {
  viewEpoch: number
  roleMode: RoleMode
  signal?: AbortSignal
}

export interface CandidateFeedResponse {
  job: JobProfile
  funnel: FunnelStats
  candidates: CandidateSummary[]
  quarantined: QuarantineDocument[]
}

export function fetchJobs(
  ctx: AuthContext,
  status: 'active' | 'archived' | 'all' = 'active'
) {
  const qs = status === 'active' ? '' : `?status=${encodeURIComponent(status)}`
  return apiRequest<JobProfile[]>(`/api/v1/jobs${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function updateJobStatus(
  jobId: string,
  status: 'active' | 'draft' | 'archived',
  ctx: AuthContext
) {
  return apiRequest<{ id: string; title: string; status: string }>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/status`,
    {
      method: 'POST',
      adminOnly: true,
      body: JSON.stringify({ status }),
      ...ctx,
    }
  )
}

export function deleteArchivedJob(jobId: string, ctx: AuthContext) {
  return apiRequest<{ id: string; title: string; deletedResumes: number }>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}`,
    {
      method: 'DELETE',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function fetchCandidateFeed(jobId: string, ctx: AuthContext) {
  return apiRequest<CandidateFeedResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/candidates`, {
    method: 'GET',
    ...ctx,
  })
}

export function fetchCandidateDetail(jobId: string, candidateId: string, ctx: AuthContext) {
  return apiRequest<CandidateDetail>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}`,
    {
      method: 'GET',
      ...ctx,
    }
  )
}

export function unlockCandidatePii(jobId: string, candidateId: string, ctx: AuthContext) {
  return apiRequest<UnmaskedPiiPayload>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/unlock-pii`,
    {
      method: 'POST',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function submitScoreOverride(
  jobId: string,
  candidateId: string,
  body: {
    score: number
    tier: RecommendationTier
    reason: string
    highRiskAcknowledged: boolean
    expectedVersion?: number
  },
  ctx: AuthContext
) {
  return apiRequest<CandidateDetail>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/override`,
    {
      method: 'POST',
      adminOnly: true,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function resetScoreOverride(jobId: string, candidateId: string, ctx: AuthContext) {
  return apiRequest<CandidateDetail>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/override`,
    {
      method: 'DELETE',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function recalculateJobWeights(
  jobId: string,
  body: { weights: DimensionWeights; preserveOverrides: boolean },
  ctx: AuthContext
) {
  return apiRequest<CandidateFeedResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}/recalculate`, {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function triggerMultiModelArbitration(jobId: string, candidateIds: string[], ctx: AuthContext) {
  return apiRequest<{ batchId: string }>(`/api/v1/jobs/${encodeURIComponent(jobId)}/arbitrate`, {
    method: 'POST',
    adminOnly: true,
    timeoutMs: 60000,
    body: JSON.stringify({ candidateIds }),
    ...ctx,
  })
}

export function uploadResumeBatch(jobId: string, formData: FormData, ctx: AuthContext) {
  return apiRequest<{ batchId: string; items: BatchQueueItem[] }>('/api/v1/batches', {
    method: 'POST',
    adminOnly: true,
    body: formData,
    ...ctx,
    headers: { 'X-Job-Id': jobId },
  })
}

export function fetchBatchStatus(batchId: string, ctx: AuthContext) {
  return apiRequest<{ batchId: string; items: BatchQueueItem[] }>(
    `/api/v1/batches/${encodeURIComponent(batchId)}`,
    {
      method: 'GET',
      ...ctx,
    }
  )
}

export function resolveBatchConflict(
  batchId: string,
  itemId: string,
  decision: 'overwrite_reassess' | 'keep_existing_skip',
  ctx: AuthContext
) {
  return apiRequest<BatchQueueItem>(
    `/api/v1/batches/${encodeURIComponent(batchId)}/items/${encodeURIComponent(itemId)}/resolve-conflict`,
    {
      method: 'POST',
      adminOnly: true,
      body: JSON.stringify({ decision }),
      ...ctx,
    }
  )
}

export function retryBatchItem(batchId: string, itemId: string, ctx: AuthContext) {
  return apiRequest<BatchQueueItem>(
    `/api/v1/batches/${encodeURIComponent(batchId)}/items/${encodeURIComponent(itemId)}/retry`,
    {
      method: 'POST',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function forceRescreenQuarantined(jobId: string, docId: string, ctx: AuthContext) {
  return apiRequest<{ batchId: string }>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/quarantine/${encodeURIComponent(docId)}/rescreen`,
    {
      method: 'POST',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function previewSafetyRules(
  body: { sampleText: string; redlineWords: string[]; customMaskWords: string[] },
  ctx: AuthContext
) {
  return apiRequest<SafetyPreviewResult>('/api/v1/safety-rules/preview', {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function createJob(body: CreateJobInput, ctx: AuthContext) {
  return apiRequest<JobProfile>('/api/v1/jobs', {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function updateJob(jobId: string, body: CreateJobInput, ctx: AuthContext) {
  return apiRequest<JobProfile>(`/api/v1/jobs/${encodeURIComponent(jobId)}`, {
    method: 'PUT',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function parseJobDescription(
  body: { title: string; department?: string; description: string },
  ctx: AuthContext
) {
  return apiRequest<ParsedJdDraft>('/api/v1/jobs/parse-jd', {
    method: 'POST',
    adminOnly: true,
    timeoutMs: 90000,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function fetchSafetyRules(ctx: AuthContext) {
  return apiRequest<SafetyRuleItem[]>('/api/v1/safety-rules', {
    method: 'GET',
    ...ctx,
  })
}

export function createSafetyRule(
  body: { ruleTrack: 'privacy_mask' | 'risk_redline'; keyword: string; note?: string },
  ctx: AuthContext
) {
  return apiRequest<SafetyRuleItem>('/api/v1/safety-rules', {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function deleteSafetyRule(ruleId: string, ctx: AuthContext) {
  return apiRequest<void>(`/api/v1/safety-rules/${encodeURIComponent(ruleId)}`, {
    method: 'DELETE',
    adminOnly: true,
    ...ctx,
  })
}

export function fetchPiiAuditLogs(jobId: string | null, ctx: AuthContext) {
  const qs = jobId ? `?jobId=${encodeURIComponent(jobId)}&limit=30` : '?limit=30'
  return apiRequest<PiiAuditLogItem[]>(`/api/v1/safety-rules/audit-logs${qs}`, {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function fetchEvalRuns(ctx: AuthContext) {
  return apiRequest<EvalRunSnapshot[]>('/api/v1/eval/runs', {
    method: 'GET',
    ...ctx,
  })
}

export function triggerEvalSuite(ctx: AuthContext) {
  return apiRequest<EvalRunSnapshot[]>('/api/v1/eval/run', {
    method: 'POST',
    adminOnly: true,
    timeoutMs: 120000,
    ...ctx,
  })
}

export interface AdminLoginResult {
  accessToken: string
  tokenType: string
  expiresIn: number
  userId: string
  username: string
  displayName: string
  department: string
  systemRole: SystemRole
  role: RoleMode
  blindView: boolean
}

export interface AuthMeResult {
  authenticated: boolean
  role: RoleMode
  systemRole?: SystemRole | null
  userId?: string | null
  username?: string | null
  displayName?: string | null
  department?: string | null
  blindView?: boolean
  exp?: number | null
}

export function loginAccount(body: { username: string; password: string }) {
  return apiRequest<AdminLoginResult>('/api/v1/auth/login', {
    method: 'POST',
    roleMode: 'interviewer_blind',
    viewEpoch: 1,
    body: JSON.stringify(body),
  })
}

export const loginHrAdmin = loginAccount

export function fetchAuthMe(ctx: AuthContext) {
  return apiRequest<AuthMeResult>('/api/v1/auth/me', {
    method: 'GET',
    ...ctx,
  })
}

export function changeOwnPassword(
  body: { currentPassword: string; newPassword: string },
  ctx: AuthContext
) {
  return apiRequest<{ status: string }>('/api/v1/auth/change-password', {
    method: 'POST',
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function fetchUsers(ctx: AuthContext) {
  return apiRequest<UserItem[]>('/api/v1/users', {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function createUser(body: CreateUserInput, ctx: AuthContext) {
  return apiRequest<UserItem>('/api/v1/users', {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function updateUser(userId: string, body: UpdateUserInput, ctx: AuthContext) {
  return apiRequest<UserItem>(`/api/v1/users/${encodeURIComponent(userId)}`, {
    method: 'PUT',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function deleteUser(userId: string, ctx: AuthContext) {
  return apiRequest<{ status: string; id: string; username: string }>(
    `/api/v1/users/${encodeURIComponent(userId)}`,
    {
      method: 'DELETE',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function fetchJobMembers(jobId: string, ctx: AuthContext) {
  return apiRequest<JobMemberItem[]>(`/api/v1/jobs/${encodeURIComponent(jobId)}/members`, {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function updateJobMembers(jobId: string, userIds: string[], ctx: AuthContext) {
  return apiRequest<JobMemberItem[]>(`/api/v1/jobs/${encodeURIComponent(jobId)}/members`, {
    method: 'PUT',
    adminOnly: true,
    body: JSON.stringify({ userIds }),
    ...ctx,
  })
}

export async function logoutHrAdmin(token: string | null): Promise<void> {
  if (!token) return
  try {
    await fetch(resolveApiUrl('/api/v1/auth/logout'), {
      method: 'POST',
      headers: {
        'X-HireJudge-Token': token,
      },
    })
  } catch {
    // 忽略登出网络抖动，客户端内存令牌已即时清零
  }
}

export function fetchSystemHealth(ctx: AuthContext) {
  return apiRequest<SystemHealthSnapshot>('/api/v1/health', {
    method: 'GET',
    ...ctx,
  })
}

export function resetQuotaCache(ctx: AuthContext) {
  return apiRequest<{
    status: string
    clearedModels: string[]
    availableFreeModels: string[]
  }>('/api/v1/health/reset-quota-cache', {
    method: 'POST',
    adminOnly: true,
    ...ctx,
  })
}

export async function downloadExportExcel(
  jobId: string,
  candidateIds: string[],
  includeUnmaskedPii: boolean,
  ctx: AuthContext
): Promise<Blob> {
  const bearer = getMemoryAdminToken()
  const res = await fetch(resolveApiUrl(`/api/v1/jobs/${encodeURIComponent(jobId)}/export`), {
    method: 'POST',
    signal: ctx.signal,
    headers: {
      'Content-Type': 'application/json',
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      'X-View-Epoch': String(ctx.viewEpoch),
      'X-Role-Mode': ctx.roleMode,
      ...(includeUnmaskedPii ? { 'X-Admin-Scope': 'true' } : {}),
    },
    body: JSON.stringify({ candidateIds, includeUnmaskedPii }),
  })
  if (!res.ok) {
    throw new Error(`导出失败（HTTP ${res.status}）`)
  }
  return res.blob()
}

export function generateCandidateP0Questions(jobId: string, candidateId: string, ctx: AuthContext) {
  return apiRequest<{
    candidateId: string
    generatedBy: 'llm' | 'deterministic'
    questions: InterviewQuestionItem[]
  }>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/interview-questions`,
    {
      method: 'POST',
      adminOnly: true,
      timeoutMs: 60000,
      ...ctx,
    }
  )
}

export function submitInterviewFeedback(
  jobId: string,
  candidateId: string,
  body: {
    decision: 'pass' | 'reject'
    score: number
    interviewerName: string
    summary: string
    talentTags?: string[]
  },
  ctx: AuthContext
) {
  return apiRequest<CandidateDetail>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/interview-feedback`,
    {
      method: 'POST',
      adminOnly: true,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function sendBatchInterviewInvite(
  jobId: string,
  body: {
    candidateIds: string[]
    scheduledAt: string
    durationMinutes: number
    interviewerName: string
    rawInviteText?: string
    meetingLink?: string
    meetingCode?: string
    meetingPassword?: string
    customNote?: string
    forceResend?: boolean
  },
  ctx: AuthContext
) {
  return apiRequest<BatchEmailSendResponse>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/emails/interview-invite`,
    {
      method: 'POST',
      adminOnly: true,
      timeoutMs: 60000,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function sendBatchRejectionEmail(
  jobId: string,
  body: {
    candidateIds: string[]
    stage: 'screening' | 'interview'
    summaryNote?: string
    keepInTalentPool?: boolean
    talentTags?: string[]
    forceResend?: boolean
  },
  ctx: AuthContext
) {
  return apiRequest<BatchEmailSendResponse>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/emails/reject`,
    {
      method: 'POST',
      adminOnly: true,
      timeoutMs: 60000,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function sendBatchInterviewPass(
  jobId: string,
  body: {
    candidateIds: string[]
    feedbackNote?: string
    forceResend?: boolean
  },
  ctx: AuthContext
) {
  return apiRequest<BatchEmailSendResponse>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/emails/interview-pass`,
    {
      method: 'POST',
      adminOnly: true,
      timeoutMs: 60000,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function fetchEmailOutbox(jobId: string | null, ctx: AuthContext) {
  const qs = jobId ? `?jobId=${encodeURIComponent(jobId)}&limit=50` : '?limit=50'
  return apiRequest<EmailOutboxItem[]>(`/api/v1/emails/outbox${qs}`, {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function fetchTalentPool(keyword: string, ctx: AuthContext) {
  const qs = keyword.trim() ? `?keyword=${encodeURIComponent(keyword.trim())}` : ''
  return apiRequest<TalentPoolItem[]>(`/api/v1/talent-pool${qs}`, {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function fetchTalentPoolRecommendations(targetJobId: string, ctx: AuthContext) {
  return apiRequest<TalentPoolRecommendItem[]>(
    `/api/v1/talent-pool/recommend?targetJobId=${encodeURIComponent(targetJobId)}&top_k=15`,
    {
      method: 'GET',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function reviveTalentToJob(entryId: string, targetJobId: string, ctx: AuthContext) {
  return apiRequest<{
    entryId: string
    targetJobId: string
    newCandidateId: string
    newCandidateCode: string
    aiScore: number
    tier: RecommendationTier
  }>(`/api/v1/talent-pool/${encodeURIComponent(entryId)}/revive`, {
    method: 'POST',
    adminOnly: true,
    timeoutMs: 90000,
    body: JSON.stringify({ targetJobId }),
    ...ctx,
  })
}

export function createOfferApproval(
  jobId: string,
  candidateId: string,
  body: {
    jobTitle?: string
    department?: string
    jobLevel: string
    baseSalaryMonthly: number
    bonusMonths: number
    probationMonths: number
    probationSalaryRatio: number
    expectedOnboardDate: string
    workLocation: string
    remarks?: string
    managerApproverName: string
    managerApproverEmail: string
    hrbpApproverName: string
    hrbpApproverEmail: string
  },
  ctx: AuthContext
) {
  return apiRequest<OfferRecordItem>(
    `/api/v1/jobs/${encodeURIComponent(jobId)}/candidates/${encodeURIComponent(candidateId)}/offers`,
    {
      method: 'POST',
      adminOnly: true,
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function fetchOffers(jobId: string | null, ctx: AuthContext) {
  const qs = jobId ? `?jobId=${encodeURIComponent(jobId)}` : ''
  return apiRequest<OfferRecordItem[]>(`/api/v1/offers${qs}`, {
    method: 'GET',
    adminOnly: true,
    ...ctx,
  })
}

export function approveOfferStep(offerId: string, comment: string, ctx: AuthContext) {
  return apiRequest<OfferRecordItem>(`/api/v1/offers/${encodeURIComponent(offerId)}/approve`, {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify({ comment }),
    ...ctx,
  })
}

export function rejectOfferStep(offerId: string, comment: string, ctx: AuthContext) {
  return apiRequest<OfferRecordItem>(`/api/v1/offers/${encodeURIComponent(offerId)}/reject`, {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify({ comment }),
    ...ctx,
  })
}

export function remindOfferApprover(offerId: string, ctx: AuthContext) {
  return apiRequest<OfferRecordItem>(`/api/v1/offers/${encodeURIComponent(offerId)}/remind`, {
    method: 'POST',
    adminOnly: true,
    ...ctx,
  })
}

export function sendApprovedOfferEmail(offerId: string, ctx: AuthContext) {
  return apiRequest<OfferSendEmailResponse>(
    `/api/v1/offers/${encodeURIComponent(offerId)}/send-email`,
    {
      method: 'POST',
      adminOnly: true,
      timeoutMs: 60000,
      ...ctx,
    }
  )
}

export async function downloadOfferDocxBlob(offerId: string, ctx: AuthContext): Promise<Blob> {
  const bearer = getMemoryAdminToken()
  const res = await fetch(resolveApiUrl(`/api/v1/offers/${encodeURIComponent(offerId)}/download`), {
    method: 'GET',
    signal: ctx.signal,
    headers: {
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      'X-View-Epoch': String(ctx.viewEpoch),
      'X-Role-Mode': ctx.roleMode,
      'X-Admin-Scope': 'true',
    },
  })
  if (!res.ok) {
    throw new Error(`下载电子 Offer 失败（HTTP ${res.status}）`)
  }
  return res.blob()
}

export interface CopilotStreamHandlers {
  onStatus?: (phase: string, message: string) => void
  onToolTrace?: (trace: CopilotToolTraceItem) => void
  onDelta?: (text: string) => void
  onReplaceAnswer?: (text: string) => void
  onCitations?: (items: CopilotCitationItem[]) => void
  onActionCard?: (card: CopilotActionCard) => void
  onDone?: (meta: CopilotDoneMeta) => void
}

/**
 * 流式调用招聘智能体问答接口（基于 fetch + ReadableStream 解析 SSE 事件帧）：
 * - 支持自定义 Authorization / X-Role-Mode / X-Admin-Scope / X-View-Epoch 请求头；
 * - 支持 AbortSignal 原子中止（切回盲筛或点击停止生成时瞬间掐断在途流）。
 */
export async function streamCopilotChat(
  body: {
    sessionId?: string | null
    message: string
    scope: 'candidate' | 'job' | 'global'
    jobId?: string | null
    candidateId?: string | null
    selectedCandidateIds?: string[]
  },
  ctx: AuthContext,
  handlers: CopilotStreamHandlers
): Promise<void> {
  const isAdmin = ctx.roleMode === 'hr_admin'
  const bearer = getMemoryAdminToken()

  const res = await fetch(resolveApiUrl('/api/v1/copilot/chat'), {
    method: 'POST',
    signal: ctx.signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-View-Epoch': String(ctx.viewEpoch),
      'X-Role-Mode': ctx.roleMode,
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      ...(isAdmin && bearer ? { 'X-Admin-Scope': 'true' } : {}),
    },
    body: JSON.stringify(body),
  })

  if (!res.ok) {
    let msg = `智能体请求失败（HTTP ${res.status}）`
    try {
      const errJson = (await res.json()) as { detail?: string }
      if (errJson?.detail) msg = errJson.detail
    } catch {
      // 忽略非 JSON 错误体
    }
    throw new Error(msg)
  }

  if (!res.body) {
    throw new Error('服务端未返回有效流式响应体')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split(/\r?\n/)
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }
    if (dataLines.length === 0) return
    const rawData = dataLines.join('\n')
    try {
      const parsed = JSON.parse(rawData) as Record<string, unknown>
      if (eventName === 'status') {
        handlers.onStatus?.(String(parsed.phase ?? ''), String(parsed.message ?? ''))
      } else if (eventName === 'tool_trace') {
        handlers.onToolTrace?.(parsed as unknown as CopilotToolTraceItem)
      } else if (eventName === 'delta') {
        handlers.onDelta?.(String(parsed.text ?? ''))
      } else if (eventName === 'replace_answer') {
        handlers.onReplaceAnswer?.(String(parsed.text ?? ''))
      } else if (eventName === 'citations') {
        const items = Array.isArray(parsed.items) ? (parsed.items as CopilotCitationItem[]) : []
        handlers.onCitations?.(items)
      } else if (eventName === 'action_card') {
        handlers.onActionCard?.(parsed as unknown as CopilotActionCard)
      } else if (eventName === 'done') {
        handlers.onDone?.(parsed as unknown as CopilotDoneMeta)
      }
    } catch {
      // 忽略无法解析的保活帧
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop() ?? ''
      for (const frame of frames) {
        if (frame.trim()) dispatchFrame(frame)
      }
    }
    if (buffer.trim()) {
      dispatchFrame(buffer)
    }
  } finally {
    reader.releaseLock()
  }
}

export function clearCopilotSessionApi(sessionId: string, ctx: AuthContext) {
  return apiRequest<{ sessionId: string; cleared: boolean }>(
    `/api/v1/copilot/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: 'DELETE',
      adminOnly: ctx.roleMode === 'hr_admin',
      ...ctx,
    }
  )
}

export interface AgentStreamHandlers {
  onStatus?: (phase: string, message: string) => void
  onBrief?: (text: string) => void
  onThinking?: (agent: string, text: string) => void
  onResetDelta?: () => void
  onTitle?: (threadId: string, title: string) => void
  onPlan?: (items: AgentPlanItem[]) => void
  onStage?: (item: AgentStageEvent) => void
  onAgentStep?: (step: AgentStepEvent) => void
  onToolCall?: (call: AgentToolCallEvent) => void
  onToolResult?: (res: AgentToolResultEvent) => void
  onApprovalRequired?: (req: AgentApprovalRequest) => void
  onActionExecuted?: (act: AgentActionExecuted) => void
  onWorkbenchHandoff?: (handoff: WorkbenchHandoffEvent) => void
  onActiveRules?: (summary: Record<string, unknown>) => void
  onHabitSuggestion?: (suggestion: string) => void
  onDelta?: (text: string) => void
  onReplaceAnswer?: (text: string) => void
  onCitations?: (items: CopilotCitationItem[]) => void
  onDone?: (meta: AgentDoneMeta) => void
}

async function consumeAgentSseResponse(res: Response, handlers: AgentStreamHandlers): Promise<void> {
  if (!res.ok) {
    let msg = `智能体请求失败（HTTP ${res.status}）`
    try {
      const errJson = (await res.json()) as { detail?: string }
      if (errJson?.detail) msg = errJson.detail
    } catch {
      // ignore non-json
    }
    throw new Error(msg)
  }
  if (!res.body) {
    throw new Error('服务端未返回有效流式响应体')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const dispatchFrame = (rawFrame: string) => {
    const lines = rawFrame.split(/\r?\n/)
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }
    if (dataLines.length === 0) return
    try {
      const parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
      if (eventName === 'status') {
        handlers.onStatus?.(String(parsed.phase ?? ''), String(parsed.message ?? ''))
      } else if (eventName === 'brief') {
        handlers.onBrief?.(String(parsed.text ?? ''))
      } else if (eventName === 'thinking') {
        handlers.onThinking?.(String(parsed.agent ?? 'OmniSupervisor'), String(parsed.text ?? ''))
      } else if (eventName === 'reset_delta') {
        handlers.onResetDelta?.()
      } else if (eventName === 'title') {
        handlers.onTitle?.(String(parsed.threadId ?? ''), String(parsed.title ?? ''))
      } else if (eventName === 'plan') {
        const items = Array.isArray(parsed.items) ? (parsed.items as AgentPlanItem[]) : []
        handlers.onPlan?.(items)
      } else if (eventName === 'stage') {
        handlers.onStage?.(parsed as unknown as AgentStageEvent)
      } else if (eventName === 'agent_step') {
        handlers.onAgentStep?.(parsed as unknown as AgentStepEvent)
      } else if (eventName === 'tool_call') {
        handlers.onToolCall?.(parsed as unknown as AgentToolCallEvent)
      } else if (eventName === 'tool_result') {
        handlers.onToolResult?.(parsed as unknown as AgentToolResultEvent)
      } else if (eventName === 'approval_required') {
        handlers.onApprovalRequired?.(parsed as unknown as AgentApprovalRequest)
      } else if (eventName === 'action_executed') {
        handlers.onActionExecuted?.(parsed as unknown as AgentActionExecuted)
      } else if (eventName === 'workbench_handoff') {
        handlers.onWorkbenchHandoff?.(parsed as unknown as WorkbenchHandoffEvent)
      } else if (eventName === 'active_rules') {
        handlers.onActiveRules?.(parsed)
      } else if (eventName === 'habit_suggestion') {
        const s = String(parsed.suggestion ?? '').trim()
        if (s) handlers.onHabitSuggestion?.(s)
      } else if (eventName === 'delta') {
        handlers.onDelta?.(String(parsed.text ?? ''))
      } else if (eventName === 'replace_answer') {
        handlers.onReplaceAnswer?.(String(parsed.text ?? ''))
      } else if (eventName === 'citations') {
        const items = Array.isArray(parsed.items) ? (parsed.items as CopilotCitationItem[]) : []
        handlers.onCitations?.(items)
      } else if (eventName === 'done') {
        handlers.onDone?.(parsed as unknown as AgentDoneMeta)
      }
    } catch {
      // ignore heartbeat frames
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop() ?? ''
      for (const frame of frames) {
        if (frame.trim()) dispatchFrame(frame)
      }
    }
    if (buffer.trim()) dispatchFrame(buffer)
  } finally {
    reader.releaseLock()
  }
}

export async function streamAgentChat(
  body: {
    threadId?: string | null
    workspaceId?: WorkbenchId
    message: string
    jobId?: string | null
    candidateId?: string | null
    selectedCandidateIds?: string[]
    fileIds?: string[]
    kbDocumentIds?: string[]
    manualRuleSlugs?: string[]
    commandSlug?: string | null
  },
  ctx: AuthContext,
  handlers: AgentStreamHandlers
): Promise<void> {
  const isAdmin = ctx.roleMode === 'hr_admin'
  const bearer = getMemoryAdminToken()
  const res = await fetch(resolveApiUrl('/api/v1/agent/chat'), {
    method: 'POST',
    signal: ctx.signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-View-Epoch': String(ctx.viewEpoch),
      'X-Role-Mode': ctx.roleMode,
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      ...(isAdmin && bearer ? { 'X-Admin-Scope': 'true' } : {}),
    },
    body: JSON.stringify({
      ...body,
      autoExecuteInternal: isAdmin,
    }),
  })
  await consumeAgentSseResponse(res, handlers)
}

export async function resumeAgentRunStream(
  threadId: string,
  body: {
    actionId: string
    decision: 'approve' | 'reject' | 'edit'
    editedArgs?: Record<string, unknown>
  },
  ctx: AuthContext,
  handlers: AgentStreamHandlers
): Promise<void> {
  const isAdmin = ctx.roleMode === 'hr_admin'
  const bearer = getMemoryAdminToken()
  const res = await fetch(resolveApiUrl(`/api/v1/agent/runs/${encodeURIComponent(threadId)}/resume`), {
    method: 'POST',
    signal: ctx.signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-View-Epoch': String(ctx.viewEpoch),
      'X-Role-Mode': ctx.roleMode,
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      ...(isAdmin && bearer ? { 'X-Admin-Scope': 'true' } : {}),
    },
    body: JSON.stringify(body),
  })
  await consumeAgentSseResponse(res, handlers)
}

export function undoAgentAction(ledgerId: string, ctx: AuthContext) {
  return apiRequest<{ ledgerId: string; undone: boolean; originalAction: string }>(
    `/api/v1/agent/actions/${encodeURIComponent(ledgerId)}/undo`,
    {
      method: 'POST',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function fetchExecutionMode(ctx: AuthContext) {
  return apiRequest<ExecutionModeSnapshot>('/api/v1/agent/execution-mode', {
    method: 'GET',
    adminOnly: ctx.roleMode === 'hr_admin',
    ...ctx,
  })
}

export function setExecutionMode(mode: ExecutionMode, jobId: string | null, ctx: AuthContext) {
  return apiRequest<ExecutionModeSnapshot>('/api/v1/agent/execution-mode', {
    method: 'PUT',
    adminOnly: true,
    body: JSON.stringify({ mode, jobId }),
    ...ctx,
  })
}

export function uploadAgentFile(file: File, ctx: AuthContext) {
  const form = new FormData()
  form.append('file', file, file.name)
  return apiRequest<AgentUploadedFile>('/api/v1/agent/files', {
    method: 'POST',
    adminOnly: ctx.roleMode === 'hr_admin',
    body: form,
    ...ctx,
  })
}

export function deleteAgentFile(fileId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; fileId: string }>(
    `/api/v1/agent/files/${encodeURIComponent(fileId)}`,
    {
      method: 'DELETE',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function fetchWorkbenches(ctx: AuthContext) {
  return apiRequest<WorkbenchesResponse>('/api/v1/workbenches', {
    method: 'GET',
    ...ctx,
  })
}

export function updateWorkbenchPreferences(
  body: { pinnedWorkbenches?: WorkbenchId[]; lastWorkbench?: WorkbenchId },
  ctx: AuthContext
) {
  return apiRequest<WorkbenchesResponse>('/api/v1/workbenches/preferences', {
    method: 'PUT',
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function fetchKbDocuments(ctx: AuthContext, workspaceId?: WorkspaceScopeId) {
  const qs = workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : ''
  return apiRequest<KbDocumentItem[]>(`/api/v1/kb/documents${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function createKbDocument(
  body: { title: string; contentText: string; category?: string; workspaceId?: WorkspaceScopeId },
  ctx: AuthContext
) {
  return apiRequest<KbDocumentItem>('/api/v1/kb/documents', {
    method: 'POST',
    adminOnly: true,
    body: JSON.stringify(body),
    ...ctx,
  })
}

export function uploadKbDocumentFile(
  file: File,
  opts: { title?: string; category?: string; workspaceId?: WorkspaceScopeId },
  ctx: AuthContext
) {
  const form = new FormData()
  form.append('file', file, file.name)
  if (opts.title?.trim()) form.append('title', opts.title.trim())
  if (opts.category) form.append('category', opts.category)
  if (opts.workspaceId) form.append('workspace_id', opts.workspaceId)
  return apiRequest<KbDocumentItem>('/api/v1/kb/documents/upload', {
    method: 'POST',
    adminOnly: true,
    body: form,
    ...ctx,
  })
}

export function deleteKbDocument(docId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean }>(`/api/v1/kb/documents/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
    adminOnly: true,
    ...ctx,
  })
}

export function searchKbDocuments(
  query: string,
  ctx: AuthContext,
  opts?: { workspaceId?: WorkspaceScopeId; documentTitle?: string; topK?: number }
) {
  const params = new URLSearchParams({ q: query.trim() })
  if (opts?.workspaceId) params.set('workspace_id', opts.workspaceId)
  if (opts?.documentTitle?.trim()) params.set('document_title', opts.documentTitle.trim())
  if (opts?.topK) params.set('top_k', String(opts.topK))
  return apiRequest<KbSearchResponse>(`/api/v1/kb/search?${params.toString()}`, {
    method: 'GET',
    ...ctx,
  })
}

export function fetchAgentThreads(ctx: AuthContext, limit = 30, workspaceId?: WorkbenchId) {
  const params = new URLSearchParams({ limit: String(limit) })
  if (workspaceId) params.set('workspace_id', workspaceId)
  return apiRequest<AgentThreadSummary[]>(`/api/v1/agent/threads?${params.toString()}`, {
    method: 'GET',
    adminOnly: ctx.roleMode === 'hr_admin',
    ...ctx,
  })
}

export function fetchAgentThreadDetail(threadId: string, ctx: AuthContext) {
  return apiRequest<AgentThreadDetail>(`/api/v1/agent/threads/${encodeURIComponent(threadId)}`, {
    method: 'GET',
    adminOnly: ctx.roleMode === 'hr_admin',
    ...ctx,
  })
}

export function deleteAgentThread(threadId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; threadId: string }>(
    `/api/v1/agent/threads/${encodeURIComponent(threadId)}`,
    {
      method: 'DELETE',
      adminOnly: ctx.roleMode === 'hr_admin',
      ...ctx,
    }
  )
}

export function mutateRunArtifact(
  runId: string,
  body: {
    blockIndex: number
    action: 'save' | 'switch'
    html?: string
    label?: string
    source?: 'inline_edit' | 'ai_patch' | 'self_heal' | 'switch'
    targetVersion?: number
  },
  ctx: AuthContext
) {
  return apiRequest<ArtifactMutationResponse>(
    `/api/v1/agent/runs/${encodeURIComponent(runId)}/artifact`,
    {
      method: 'PATCH',
      adminOnly: ctx.roleMode === 'hr_admin',
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function patchRunArtifact(
  runId: string,
  body: {
    blockIndex: number
    mode: 'edit' | 'heal'
    instruction: string
    currentHtml?: string
    selectedSelector?: string
    selectedSnippet?: string
    errorMessage?: string
  },
  ctx: AuthContext
) {
  return apiRequest<ArtifactMutationResponse>(
    `/api/v1/agent/runs/${encodeURIComponent(runId)}/artifact-patch`,
    {
      method: 'POST',
      adminOnly: ctx.roleMode === 'hr_admin',
      body: JSON.stringify(body),
      ...ctx,
    }
  )
}

export function togglePinAgentThread(threadId: string, pinned: boolean, ctx: AuthContext) {
  return apiRequest<{ threadId: string; pinned: boolean }>(
    `/api/v1/agent/threads/${encodeURIComponent(threadId)}/pin`,
    {
      method: 'PATCH',
      adminOnly: ctx.roleMode === 'hr_admin',
      body: JSON.stringify({ pinned }),
      ...ctx,
    }
  )
}

export function renameAgentThread(threadId: string, title: string, ctx: AuthContext) {
  return apiRequest<{ threadId: string; title: string }>(
    `/api/v1/agent/threads/${encodeURIComponent(threadId)}/title`,
    {
      method: 'PATCH',
      adminOnly: ctx.roleMode === 'hr_admin',
      body: JSON.stringify({ title }),
      ...ctx,
    }
  )
}

export function fetchAgentFiles(ctx: AuthContext, limit = 40) {
  return apiRequest<AgentFileListItem[]>(`/api/v1/agent/files?limit=${encodeURIComponent(String(limit))}`, {
    method: 'GET',
    adminOnly: ctx.roleMode === 'hr_admin',
    ...ctx,
  })
}

export async function downloadAgentFileBlob(fileId: string, ctx: AuthContext): Promise<Blob> {
  const bearer = getMemoryAdminToken()
  const res = await fetch(resolveApiUrl(`/api/v1/agent/files/${encodeURIComponent(fileId)}/download`), {
    method: 'GET',
    headers: {
      ...(bearer ? { 'X-HireJudge-Token': bearer } : {}),
      'X-Role-Mode': ctx.roleMode,
      'X-View-Epoch': String(ctx.viewEpoch),
      ...(ctx.roleMode === 'hr_admin' ? { 'X-Admin-Scope': 'true' } : {}),
    },
  })
  if (!res.ok) {
    throw new Error(`下载文件失败（HTTP ${res.status}）`)
  }
  return res.blob()
}

export function fetchAgentMemories(ctx: AuthContext, workspaceId?: WorkspaceScopeId) {
  const qs = workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : ''
  return apiRequest<AgentMemoryItem[]>(`/api/v1/agent/memories${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function upsertAgentMemory(
  body: { scope?: string; workspaceId?: WorkspaceScopeId; memKey: string; memValue: string },
  ctx: AuthContext
) {
  return apiRequest<AgentMemoryItem>('/api/v1/agent/memories', {
    method: 'PUT',
    adminOnly: true,
    body: JSON.stringify({
      scope: body.scope || 'global',
      workspaceId: body.workspaceId || 'global',
      memKey: body.memKey,
      memValue: body.memValue,
    }),
    ...ctx,
  })
}

export function deleteAgentMemory(memoryId: string, ctx: AuthContext) {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/v1/agent/memories/${encodeURIComponent(memoryId)}`,
    {
      method: 'DELETE',
      adminOnly: true,
      ...ctx,
    }
  )
}

export function fetchLarkStatus(ctx: AuthContext, sessionId = '') {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return apiRequest<DingTalkBindingStatus>(`/api/v1/agent/lark/status${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function startLarkLogin(ctx: AuthContext, domains = 'all') {
  return apiRequest<DingTalkLoginStartResponse>('/api/v1/agent/lark/login/start', {
    method: 'POST',
    body: JSON.stringify({ domains }),
    ...ctx,
  })
}

export function logoutLark(ctx: AuthContext) {
  return apiRequest<{ ok: boolean; disconnected: boolean; message: string }>('/api/v1/agent/lark/logout', {
    method: 'POST',
    ...ctx,
  })
}

export function fetchDingTalkStatus(ctx: AuthContext, sessionId = '') {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return apiRequest<DingTalkBindingStatus>(`/api/v1/agent/dingtalk/status${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function startDingTalkLogin(ctx: AuthContext, intl = false) {
  return apiRequest<DingTalkLoginStartResponse>('/api/v1/agent/dingtalk/login/start', {
    method: 'POST',
    body: JSON.stringify({ intl }),
    ...ctx,
  })
}

export function logoutDingTalk(ctx: AuthContext) {
  return apiRequest<{ ok: boolean; disconnected: boolean; message: string }>('/api/v1/agent/dingtalk/logout', {
    method: 'POST',
    ...ctx,
  })
}

export function fetchWeComStatus(ctx: AuthContext, sessionId = '') {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return apiRequest<DingTalkBindingStatus>(`/api/v1/agent/wecom/status${qs}`, {
    method: 'GET',
    ...ctx,
  })
}

export function startWeComLogin(ctx: AuthContext) {
  return apiRequest<DingTalkLoginStartResponse>('/api/v1/agent/wecom/login/start', {
    method: 'POST',
    body: JSON.stringify({}),
    ...ctx,
  })
}

export function logoutWeCom(ctx: AuthContext) {
  return apiRequest<{ ok: boolean; disconnected: boolean; message: string }>('/api/v1/agent/wecom/logout', {
    method: 'POST',
    ...ctx,
  })
}

