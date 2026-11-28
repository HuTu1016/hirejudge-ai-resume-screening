import { apiRequest } from '@/api/client'
import { getMemoryAdminToken } from '@/api/auth-token'
import type {
  BatchQueueItem,
  CandidateDetail,
  CandidateSummary,
  CreateJobInput,
  DimensionWeights,
  EvalRunSnapshot,
  FunnelStats,
  JobProfile,
  ParsedJdDraft,
  PiiAuditLogItem,
  QuarantineDocument,
  RecommendationTier,
  RoleMode,
  SafetyPreviewResult,
  SafetyRuleItem,
  SystemHealthSnapshot,
  UnmaskedPiiPayload,
} from '@/types/hirejudge'

interface AuthContext {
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

export function fetchJobs(ctx: AuthContext) {
  return apiRequest<JobProfile[]>('/api/v1/jobs', {
    method: 'GET',
    ...ctx,
  })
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
  body: { score: number; tier: RecommendationTier; reason: string; highRiskAcknowledged: boolean },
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

export function parseJobDescription(
  body: { title: string; description: string },
  ctx: AuthContext
) {
  return apiRequest<ParsedJdDraft>('/api/v1/jobs/parse-jd', {
    method: 'POST',
    adminOnly: true,
    timeoutMs: 60000,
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
  username: string
  role: 'hr_admin'
}

export function loginHrAdmin(body: { username: string; password: string }) {
  return apiRequest<AdminLoginResult>('/api/v1/auth/login', {
    method: 'POST',
    roleMode: 'interviewer_blind',
    viewEpoch: 1,
    body: JSON.stringify(body),
  })
}

export async function logoutHrAdmin(token: string | null): Promise<void> {
  if (!token) return
  try {
    await fetch('/api/v1/auth/logout', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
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
  const res = await fetch(`/api/v1/jobs/${encodeURIComponent(jobId)}/export`, {
    method: 'POST',
    signal: ctx.signal,
    headers: {
      'Content-Type': 'application/json',
      ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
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
