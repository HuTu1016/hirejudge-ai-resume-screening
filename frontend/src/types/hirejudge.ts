export type RoleMode = 'interviewer_blind' | 'hr_admin'

export type RecommendationTier = '强烈推荐' | '建议复核' | '不予推荐'

export type StatusBadgeKind =
  | 'calibrated'
  | 'model_divergence'
  | 'rule_changed'
  | 'prompt_injection'
  | 'knockout_failed'

export interface DimensionWeights {
  skill: number
  project: number
  experience: number
  education: number
}

export interface JobProfile {
  id: string
  title: string
  capabilities: string[]
  weights: DimensionWeights
  hardGatesSummary: string
  redlineKeywords: string[]
  vectorDegraded: boolean
}

export interface CandidateSummary {
  id: string
  maskedName: string
  schoolPlaintext: string
  aiSummary: string
  matchedSkills: string[]
  aiScore: number
  overrideScore: number | null
  tier: RecommendationTier
  statusBadge: StatusBadgeKind | null
  hasPromptInjection: boolean
  knockoutFailed: boolean
  modelMode: '1M' | '3M'
}

export interface FunnelStats {
  totalCount: number
  averageScore: number | null
  recommendedCount: number
  reviewCount: number
  rejectedCount: number
  quarantinedCount: number
}

export interface EvidenceQuote {
  id: string
  index: number
  text: string
  crossPageFallback?: boolean
}

export interface CandidateDetail extends CandidateSummary {
  educationPlaintext: string
  dimensionScores: DimensionWeights
  recommendReasons: Array<{ index: number; text: string; evidenceIndex: number; clearedByVerification?: boolean }>
  riskPoints: string[]
  sanitizedResumeSections: Array<{
    period: string
    org: string
    description: string
    evidences: EvidenceQuote[]
  }>
  modelDisagreements?: Array<{ model: string; score: number }>
  payloadSanitizedDiff?: string
}

export interface UnmaskedPiiPayload {
  candidateId: string
  realName: string
  phone: string
  email: string
  wechat: string | null
  qq: string | null
  homepage: string | null
}

export type BatchMicroStage =
  | 'uploading'
  | 'ocr_parsing'
  | 'pii_masking'
  | 'scoring'
  | 'completed'
  | 'person_conflict'
  | 'prompt_injection_locked'
  | 'timeout_failed'

export interface BatchQueueItem {
  itemId: string
  displayCode: string
  originalFilename?: string
  stage: BatchMicroStage
  progress: number
  conflictTargetCandidateId?: string
  errorMessage?: string
}

export interface QuarantineDocument {
  id: string
  maskedFilename: string
  reasonCode: 'encrypted_pdf' | 'not_a_resume' | 'parse_error'
  reasonText: string
}

export interface SafetyPreviewResult {
  annotatedText: string
  matchedRedlines: string[]
  maskedTokensCount: number
}

export interface CreateJobInput {
  title: string
  department: string
  description: string
  capabilities: string[]
  weights: DimensionWeights
  hardGatesSummary: string
  redlineKeywords: string[]
}

export interface ParsedJdDraft {
  title: string
  capabilities: string[]
  weights: DimensionWeights
  hardGatesSummary: string
  redlineKeywords: string[]
}

export interface SafetyRuleItem {
  id: string
  ruleTrack: 'privacy_mask' | 'risk_redline'
  keyword: string
  enabled: boolean
  note: string
  createdAt: string
}

export interface PiiAuditLogItem {
  id: number
  jobId: string
  candidateCode: string | null
  action: string
  roleMode: string
  viewEpoch: number
  reason: string
  createdAt: string
}

export interface EvalGateMetric {
  label: string
  value: number
  threshold: string
  unit: string
  passed: boolean
}

export interface EvalRunSnapshot {
  id: string
  promptVersion: string
  datasetName: string
  providers: string[]
  gateResults: Record<string, EvalGateMetric>
  failedSamples: Array<{ sampleId: string; reason: string }>
  overallPassed: boolean
  createdAt: string
}

export interface SystemHealthSnapshot {
  status: string
  postgres: {
    connected: boolean
    pgvector?: boolean
    detail?: string
  }
  redis: {
    connected: boolean
    detail?: string
  }
  auth?: {
    mode: string
    headerSpoofingBlocked: boolean
  }
  queue?: {
    engine: string
    workersAlive: number
    pendingDepth: number
    recoveredOnStartup: number
  }
  embedding?: {
    model: string
    dimensions: number
    engine: string
    vectorDegraded: boolean
  }
  llm: {
    configured: boolean
    mode: string
    primaryModel: string
    juryModels: string[]
    freeModelPool: string[]
    availableFreeModels: string[]
    exhaustedFreeModels: string[]
    activeModel: string | null
    allFreeQuotaExhausted: boolean
  }
}
