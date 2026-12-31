export type RoleMode = 'interviewer_blind' | 'hr_admin'

export type SystemRole = 'admin' | 'hr' | 'interviewer' | 'approver' | 'member'

export type WorkbenchId = 'general' | 'hiring' | 'grj'
export type WorkspaceScopeId = 'global' | 'general' | 'hiring' | 'grj'

export interface WorkbenchCatalogItem {
  id: WorkbenchId
  name: string
  shortName: string
  subtitle: string
  description: string
  icon: string
  badge: string
  isDefault: boolean
  removable: boolean
  publicEntry?: boolean
  accessible: boolean
  pinned: boolean
}

export interface UpcomingWorkbenchItem {
  id: string
  name: string
  description: string
  category: string
  icon: string
}

export interface WorkbenchesResponse {
  available: WorkbenchCatalogItem[]
  catalog: WorkbenchCatalogItem[]
  pinned: WorkbenchId[]
  lastWorkbench: WorkbenchId
  recommendedWorkbench: WorkbenchId
  upcoming: UpcomingWorkbenchItem[]
}

export interface WorkbenchHandoffEvent {
  targetWorkbench: WorkbenchId
  targetName: string
  canAccess: boolean
  prompt: string
  reason: string
}

export interface AuthUser {
  id: string
  username: string
  displayName: string
  department: string
  systemRole: SystemRole
  blindView: boolean
}

export interface UserItem {
  id: string
  username: string
  displayName: string
  department: string
  role: SystemRole
  isActive: boolean
  lastLoginAt: string | null
  createdAt: string
}

export interface CreateUserInput {
  username: string
  password: string
  displayName: string
  department: string
  role: SystemRole
}

export interface UpdateUserInput {
  displayName?: string
  department?: string
  role?: SystemRole
  isActive?: boolean
  password?: string
}

export interface JobMemberItem {
  userId: string
  username: string
  displayName: string
  department: string
  role: SystemRole
  memberRole: 'owner' | 'interviewer' | 'approver'
}

export type RecommendationTier = '强烈推荐' | '建议复核' | '不予推荐'

export type StatusBadgeKind =
  | 'calibrated'
  | 'model_divergence'
  | 'rule_changed'
  | 'prompt_injection'
  | 'knockout_failed'

export type PipelineStage =
  | 'screened'
  | 'interview_invited'
  | 'interview_passed'
  | 'interview_rejected'
  | 'offer_approval'
  | 'offer_ready'
  | 'offer_sent'

export type InterviewQuestionDimension =
  | 'core_skill'
  | 'project_deep_dive'
  | 'architecture_boundary'
  | 'quantified_impact'
  | 'gap_and_risk'

export interface DimensionWeights {
  skill: number
  project: number
  experience: number
  education: number
}

export interface JobProfile {
  id: string
  title: string
  status?: 'active' | 'draft' | 'archived'
  department?: string
  description?: string
  capabilities: string[]
  weights: DimensionWeights
  hardGatesSummary: string
  redlineKeywords: string[]
  vectorDegraded: boolean
}

export interface CandidateSummary {
  id: string
  maskedName: string
  realName?: string | null
  phone?: string | null
  email?: string | null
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
  pipelineStage?: PipelineStage
  hasInterviewQuestions?: boolean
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

export interface InterviewQuestionItem {
  id: string
  priority: 'P0' | 'P1'
  dimension: InterviewQuestionDimension
  dimensionLabel: string
  question: string
  targetEvidence: string
  followUps: string[]
  evaluationRubric: string
}

export interface InterviewFeedbackRecord {
  decision: 'pass' | 'reject'
  score: number
  interviewerName: string
  summary: string
  recordedAt: string
}

export interface InterviewScheduleInfo {
  provider: string
  meetingCode: string
  joinUrl: string
  passcode: string
  scheduledAt: string
  durationMinutes: number
  interviewerName: string
}

export interface CandidateDetail extends CandidateSummary {
  version: number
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
  contactInfo?: UnmaskedPiiPayload | null
  interviewQuestions?: InterviewQuestionItem[]
  interviewFeedback?: InterviewFeedbackRecord | null
  interviewSchedule?: InterviewScheduleInfo | null
  sentEmailTypes?: string[]
  reviewTrace?: ReviewTraceInfo | null
}

export interface ReviewTraceInfo {
  triggered: boolean
  rulesHit: string[]
  scoreBefore?: number | null
  scoreAfter?: number | null
  tierBefore?: string | null
  tierAfter?: string | null
  finalModelMode?: string | null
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
  department?: string
  description?: string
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
  operatorName?: string | null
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

export interface BatchEmailItemResult {
  candidateId: string
  candidateCode: string
  realName?: string | null
  recipientMasked: string
  status: 'sent' | 'simulated_sent' | 'skipped_duplicate' | 'skipped_no_email' | 'failed'
  outboxId: string | null
  message: string
}

export interface BatchEmailSendResponse {
  deliveryMode: 'smtp_qq' | 'simulated'
  totalRequested: number
  sentCount: number
  skippedCount: number
  failedCount: number
  results: BatchEmailItemResult[]
}

export interface EmailOutboxItem {
  id: string
  jobId: string
  resumeId: string | null
  candidateCode: string | null
  realName?: string | null
  emailType:
    | 'interview_invite'
    | 'screening_reject'
    | 'interview_pass'
    | 'interview_reject'
    | 'offer_letter'
    | 'approval_remind'
  recipientMasked: string
  subject: string
  bodyHtml: string
  meetingInfo?: Record<string, unknown> | null
  attachmentName: string | null
  deliveryMode: 'smtp_qq' | 'simulated'
  status: 'sent' | 'simulated_sent' | 'failed'
  errorMessage: string | null
  operatorUsername: string
  createdAt: string
}

export interface TalentPoolItem {
  id: string
  resumeId: string
  sourceJobId: string
  sourceJobTitle: string
  candidateCode: string
  realName?: string | null
  schoolPlaintext: string
  matchedSkills: string[]
  aiSummary: string
  lastScore: number
  eliminatedStage: 'screening' | 'interview' | 'manual'
  eliminationReason: string
  tags: string[]
  status: 'active' | 'revived'
  revivedToJobId: string | null
  createdAt: string
}

export interface TalentPoolRecommendItem extends TalentPoolItem {
  similarityScore: number
  recommendReason: string
}

export interface OfferApprovalStepItem {
  id: string
  stepOrder: number
  approverRole: string
  approverName: string
  approverEmailMasked: string
  status: 'waiting' | 'pending' | 'approved' | 'rejected'
  comment: string
  actedAt: string | null
}

export interface OfferRecordItem {
  id: string
  offerNumber: string
  jobId: string
  resumeId: string
  candidateCode: string
  realName?: string | null
  jobTitle: string
  department: string
  jobLevel: string
  baseSalaryMonthly: number
  bonusMonths: number
  annualPackageEstimate: number
  probationMonths: number
  probationSalaryRatio: number
  expectedOnboardDate: string
  workLocation: string
  remarks: string
  status: 'pending_approval' | 'approved' | 'rejected' | 'sent'
  hasDocx: boolean
  renderedHtml: string
  remindCount: number
  lastRemindedAt: string | null
  approvalSteps: OfferApprovalStepItem[]
  createdAt: string
}

export interface OfferSendEmailResponse {
  offerId: string
  offerNumber: string
  recipientMasked: string
  deliveryMode: 'smtp_qq' | 'simulated'
  status: 'sent' | 'simulated_sent' | 'failed'
  attachmentName: string
  outboxId: string | null
  message: string
}

export interface CopilotToolTraceItem {
  tool: string
  label: string
  status: string
  summary: string
}

export interface CopilotCitationItem {
  tag: string
  index: number
  candidateId: string
  candidateCode: string
  section: string
  quote: string
}

export interface CopilotActionCard {
  cardType: 'open_batch_email_dialog' | 'open_offer_center' | 'open_talent_pool'
  title: string
  description: string
  buttonLabel: string
  payload: Record<string, unknown>
}

export interface CopilotDoneMeta {
  sessionId: string
  modelSlot: string | null
  degraded: boolean
  latencyMs: number
  intent: string
}

export type ExecutionMode = 'review' | 'turbo'

export interface ExecutionModeSnapshot {
  mode: ExecutionMode
  expiresAt: number | null
  remainingSeconds: number
}

export type AgentTraceStage =
  | 'thinking'
  | 'planning'
  | 'orchestration'
  | 'sub_agent'
  | 'tool_call'
  | 'reflection'
  | 'synthesis'

export interface AgentPlanItem {
  id: string
  title: string
  status: 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped'
}

export interface AgentStageEvent {
  kind?: 'stage' | 'agent' | 'tool'
  stage: AgentTraceStage
  agent: string
  name: string
  summary: string
  ok?: boolean
  latencyMs?: number
  argsPreview?: string
  detail?: string
  planItems?: AgentPlanItem[]
  parentAgent?: string
  spanId?: string
}

export interface AgentStepEvent {
  agent: string
  label?: string
  phase: 'start' | 'end'
  stage?: AgentTraceStage
  spanId?: string
  ok?: boolean
  latencyMs?: number
  summary: string
}

export interface AgentToolCallEvent {
  agent: string
  tool: string
  argsPreview: string
  parentAgent?: string
  spanId?: string
}

export interface AgentToolResultEvent {
  kind?: 'stage' | 'agent' | 'tool'
  stage?: AgentTraceStage
  agent: string
  tool: string
  argsPreview?: string
  ok: boolean
  summary: string
  latencyMs: number
  parentAgent?: string
  spanId?: string
}

export interface AgentApprovalRequest {
  actionId: string
  toolCallId?: string
  action: string
  label: string
  risk: string
  args: Record<string, unknown>
  preview: Record<string, unknown>
  editableFields: string[]
  reasonHint?: string
}

export interface AgentActionExecuted {
  action: string
  label: string
  result: Record<string, unknown>
  ledgerId: string
  undoable: boolean
  undoUntil: string | null
  undone?: boolean
}

export interface AgentDoneMeta {
  threadId: string
  runId?: string
  status: 'completed' | 'awaiting_approval' | 'failed'
  executionMode: ExecutionMode
  modelSlot?: string | null
  degraded?: boolean
  steps: number
  tokens: number
  latencyMs: number
}

export interface AgentUploadedFile {
  fileId: string
  fileName: string
  fileExt: string
  sizeBytes: number
}

export interface AgentFileListItem {
  fileId: string
  fileName: string
  fileExt: string
  sizeBytes: number
  roleMode: string
  downloadUrl: string
  createdAt: string
}

export interface AgentThreadSummary {
  threadId: string
  workspaceId?: WorkbenchId
  title: string
  lastMessagePreview: string
  turnCount: number
  status: string
  hasPendingApproval: boolean
  pinned?: boolean
  createdAt: string
  updatedAt: string
}

export interface AgentThreadTraceItem {
  kind: 'stage' | 'agent' | 'tool'
  stage?: AgentTraceStage
  agent: string
  name: string
  summary: string
  argsPreview?: string | null
  detail?: string | null
  planItems?: AgentPlanItem[] | null
  parentAgent?: string | null
  spanId?: string | null
  ok?: boolean | null
  latencyMs?: number | null
}

export interface AgentThreadApprovalItem {
  actionId: string
  action: string
  label: string
  risk: string
  args: Record<string, unknown>
  preview: Record<string, unknown>
  editableFields: string[]
  reasonHint?: string
  status: string
  actionable: boolean
}

export interface AgentThreadExecutedItem {
  ledgerId: string
  action: string
  label: string
  undoable: boolean
  undoUntil: string | null
  undone: boolean
  result: Record<string, unknown>
}

export type ArtifactKind = 'slides' | 'dashboard' | 'sop' | 'assessment' | 'general'

export interface ArtifactVersionEntry {
  version: number
  label: string
  source: 'initial' | 'inline_edit' | 'ai_patch' | 'self_heal' | 'switch' | string
  title?: string
  kind?: ArtifactKind
  html: string
  createdAt?: string
}

export interface ArtifactBlockVersionState {
  activeVersion: number
  versions: ArtifactVersionEntry[]
}

export interface ArtifactValidationSummary {
  ok: boolean
  kind: ArtifactKind
  kindLabel: string
  title: string
  strippedExternalCount: number
  warnings: string[]
  issues: string[]
  slideCount: number
}

export interface ArtifactMutationResponse {
  runId: string
  blockIndex: number
  html: string
  summary: string
  activeVersion: number
  versions: ArtifactVersionEntry[]
  validation?: ArtifactValidationSummary
}

export interface AgentThreadTurn {
  runId: string
  question: string
  brief?: string
  thinking?: string
  content: string
  status: string
  trace: AgentThreadTraceItem[]
  approvals: AgentThreadApprovalItem[]
  executed: AgentThreadExecutedItem[]
  artifactVersions?: Record<string, ArtifactBlockVersionState>
  durationMs?: number | null
  createdAt: string
  updatedAt: string
}

export interface AgentThreadDetail {
  threadId: string
  title: string
  roleMode: string
  createdAt: string
  updatedAt: string
  turns: AgentThreadTurn[]
}

export interface AgentMemoryItem {
  id: string
  scope: string
  workspaceId?: WorkspaceScopeId
  memKey: string
  memValue: string
  updatedBy: string
  updatedAt: string
}

export interface KbDocumentItem {
  id: string
  title: string
  category: string
  workspaceId?: WorkspaceScopeId
  sourceName: string
  chunkCount: number
  uploadedBy: string
  contentPreview?: string
  contentText?: string
  createdAt: string
}

export interface KbSearchMatchItem {
  documentId: string
  title: string
  category: string
  workspaceId: WorkspaceScopeId | string
  chunkIndex: number
  similarity: number
  matchMode: 'hybrid' | 'vector' | 'keyword' | string
  excerpt: string
}

export interface KbSearchResponse {
  query: string
  keywords: string[]
  totalDocuments: number
  empty: boolean
  matches: KbSearchMatchItem[]
}

export interface DingTalkPendingLogin {
  sessionId: string
  mode?: string | null
  status: string
  stepHint?: string | null
  verificationUrl?: string | null
  userCode?: string | null
  expiresIn?: number
  qrImageUrl?: string | null
  markdownQr?: string | null
  startedAt?: number
  error?: string | null
}

export interface DingTalkBindingStatus {
  ok: boolean
  installed: boolean
  connected: boolean
  status: 'connected' | 'pending' | 'disconnected' | 'cli_not_installed' | string
  accountLabel: string
  orgName: string
  corpId: string
  externalUserId: string
  lastVerifiedAt?: string | null
  pendingLogin?: DingTalkPendingLogin | null
}

export interface DingTalkLoginStartResponse {
  ok: boolean
  mode: string
  sessionId: string
  stepHint?: string | null
  verificationUrl: string
  userCode?: string | null
  expiresIn: number
  qrId?: string
  qrImageUrl?: string
  markdownQr?: string
  instructions?: string
}


