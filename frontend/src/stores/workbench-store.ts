import { create } from 'zustand'
import type { QueryClient } from '@tanstack/react-query'
import { getMemoryAdminToken, setMemoryAdminToken } from '@/api/auth-token'
import { logoutHrAdmin } from '@/api/hirejudge'
import type { ExecutionMode, JobProfile, RecommendationTier, RoleMode } from '@/types/hirejudge'

export type WorkspaceView =
  | 'agent'
  | 'screening'
  | 'pipeline'
  | 'queue'
  | 'talent_pool'
  | 'offers'
  | 'knowledge'
  | 'governance'
export type OfferCenterTab = 'offers' | 'outbox'
export type GovernanceTab = 'sandbox' | 'lexicon' | 'audit' | 'eval'

const SESSION_JOB_KEY = 'hirejudge:active_job_id'
const SESSION_BATCHES_KEY = 'hirejudge:active_batch_ids'
const SESSION_THREAD_KEY = 'hirejudge:active_thread_id'
const THEME_STORAGE_KEY = 'hirejudge_theme'
const WHITELIST_KEYS = new Set([SESSION_JOB_KEY, SESSION_BATCHES_KEY, SESSION_THREAD_KEY])

function readInitialDarkMode(): boolean {
  try {
    return window.localStorage.getItem(THEME_STORAGE_KEY) === 'dark'
  } catch {
    return false
  }
}

function readSessionJobId(): string | null {
  try {
    return window.sessionStorage.getItem(SESSION_JOB_KEY)
  } catch {
    return null
  }
}

function readSessionBatchIds(): string[] {
  try {
    const raw = window.sessionStorage.getItem(SESSION_BATCHES_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

function purgeNonWhitelistStorage() {
  try {
    for (let i = window.localStorage.length - 1; i >= 0; i -= 1) {
      const key = window.localStorage.key(i)
      if (key && key.startsWith('hirejudge:')) {
        window.localStorage.removeItem(key)
      }
    }
    for (let i = window.sessionStorage.length - 1; i >= 0; i -= 1) {
      const key = window.sessionStorage.key(i)
      if (key && key.startsWith('hirejudge:') && !WHITELIST_KEYS.has(key)) {
        window.sessionStorage.removeItem(key)
      }
    }
  } catch {
    // 隐私无痕模式下忽略 Storage 访问受限
  }
}

export interface WorkbenchState {
  role: RoleMode
  viewEpoch: number
  hasConfirmedAdminInSession: boolean
  adminUsername: string | null
  executionMode: ExecutionMode
  turboExpiresAt: number | null
  darkMode: boolean
  activeWorkspaceView: WorkspaceView
  offerCenterTab: OfferCenterTab
  governanceTab: GovernanceTab
  sidebarCollapsed: boolean
  activeJobId: string | null
  activeBatchIds: string[]
  tierFilter: 'all' | RecommendationTier
  feedViewMode: 'card' | 'list'
  searchKeyword: string
  selectedCandidateIds: string[]
  activeCandidateId: string | null
  activeEvidenceIndex: number
  drawerTab: 'right' | 'left'
  islandOpen: boolean
  safetyDialogOpen: boolean
  jobCreateDialogOpen: boolean
  editingJob: JobProfile | null
  evalLabDialogOpen: boolean
  emailOutboxDialogOpen: boolean
  talentPoolDialogOpen: boolean
  offerCenterDialogOpen: boolean
  offerDraftTarget: { jobId: string; candidateId: string; candidateCode: string; jobTitle: string } | null
  copilotOpen: boolean
  copilotPendingPrompt: string | null
  batchEmailDraftRequest: { mode: 'invite' | 'reject' | 'pass'; candidateIds: string[]; seq: number } | null
  jdDrawerMobileOpen: boolean
  overrideDirty: boolean
  toastMessage: string | null
  adminAbortController: AbortController
  activeObjectUrls: string[]

  setDarkMode: (dark: boolean) => void
  setActiveWorkspaceView: (view: WorkspaceView) => void
  setOfferCenterTab: (tab: OfferCenterTab) => void
  setGovernanceTab: (tab: GovernanceTab) => void
  setSidebarCollapsed: (collapsed: boolean) => void
  setActiveJobId: (jobId: string | null) => void
  addBatchId: (batchId: string) => void
  removeBatchId: (batchId: string) => void
  setTierFilter: (tier: 'all' | RecommendationTier) => void
  setFeedViewMode: (mode: 'card' | 'list') => void
  setSearchKeyword: (kw: string) => void
  toggleSelectCandidate: (id: string, checked?: boolean) => void
  setSelectedCandidateIds: (ids: string[]) => void
  clearSelection: () => void
  openDrawer: (candidateId: string) => void
  closeDrawer: () => void
  setActiveEvidenceIndex: (idx: number) => void
  setDrawerTab: (tab: 'right' | 'left') => void
  toggleIsland: (force?: boolean) => void
  setSafetyDialogOpen: (open: boolean) => void
  setJobCreateDialogOpen: (open: boolean) => void
  openJobEditDialog: (job: JobProfile) => void
  setEvalLabDialogOpen: (open: boolean) => void
  setEmailOutboxDialogOpen: (open: boolean) => void
  setTalentPoolDialogOpen: (open: boolean) => void
  setOfferCenterDialogOpen: (open: boolean) => void
  openOfferDraftForCandidate: (target: { jobId: string; candidateId: string; candidateCode: string; jobTitle: string } | null) => void
  setCopilotOpen: (open: boolean) => void
  openCopilotWithPrompt: (prompt: string) => void
  consumeCopilotPendingPrompt: () => void
  requestOpenBatchEmailFromCopilot: (mode: 'invite' | 'reject' | 'pass', candidateIds: string[]) => void
  clearBatchEmailDraftRequest: () => void
  setJdDrawerMobileOpen: (open: boolean) => void
  setOverrideDirty: (dirty: boolean) => void
  showToast: (msg: string) => void
  registerObjectUrl: (url: string) => void
  setExecutionModeState: (mode: ExecutionMode, expiresAt: number | null) => void
  confirmEnterAdmin: (accessToken: string, username: string) => void
  switchToBlindMode: (queryClient: QueryClient) => void
}

let toastTimer: number | null = null

/**
 * 全局工作台状态树：
 * 严禁挂载 persist 中间件；角色/JWT/PII/草稿仅保留在纯内存，切回盲筛时执行 <200ms 四层销毁并吊销服务端 Token
 */
export const useWorkbenchStore = create<WorkbenchState>((set, get) => ({
  role: 'interviewer_blind',
  viewEpoch: 1,
  hasConfirmedAdminInSession: false,
  adminUsername: null,
  executionMode: 'review',
  turboExpiresAt: null,
  darkMode: readInitialDarkMode(),
  activeWorkspaceView: 'agent',
  offerCenterTab: 'offers',
  governanceTab: 'sandbox',
  sidebarCollapsed: false,
  activeJobId: readSessionJobId(),
  activeBatchIds: readSessionBatchIds(),
  tierFilter: 'all',
  feedViewMode: 'card',
  searchKeyword: '',
  selectedCandidateIds: [],
  activeCandidateId: null,
  activeEvidenceIndex: 0,
  drawerTab: 'right',
  islandOpen: false,
  safetyDialogOpen: false,
  jobCreateDialogOpen: false,
  editingJob: null,
  evalLabDialogOpen: false,
  emailOutboxDialogOpen: false,
  talentPoolDialogOpen: false,
  offerCenterDialogOpen: false,
  offerDraftTarget: null,
  copilotOpen: false,
  copilotPendingPrompt: null,
  batchEmailDraftRequest: null,
  jdDrawerMobileOpen: false,
  overrideDirty: false,
  toastMessage: null,
  adminAbortController: new AbortController(),
  activeObjectUrls: [],

  setDarkMode: (dark) => {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, dark ? 'dark' : 'light')
    } catch {
      // 忽略存储不可用异常
    }
    set({ darkMode: dark })
  },

  setActiveWorkspaceView: (view) =>
    set((s) => ({
      activeWorkspaceView: view,
      // 离开筛选视图时收拢孤立抽屉态，防止遮挡新视图
      activeCandidateId: view === 'screening' ? s.activeCandidateId : null,
      overrideDirty: view === 'screening' ? s.overrideDirty : false,
      islandOpen: false,
      offerDraftTarget: view === 'offers' ? s.offerDraftTarget : null,
    })),

  setOfferCenterTab: (offerCenterTab) => set({ offerCenterTab }),
  setGovernanceTab: (governanceTab) => set({ governanceTab }),
  setSidebarCollapsed: (sidebarCollapsed) => set({ sidebarCollapsed }),

  setActiveJobId: (jobId) => {
    try {
      if (jobId) window.sessionStorage.setItem(SESSION_JOB_KEY, jobId)
      else window.sessionStorage.removeItem(SESSION_JOB_KEY)
    } catch {
      // 忽略
    }
    set({
      activeJobId: jobId,
      selectedCandidateIds: [],
      activeCandidateId: null,
      overrideDirty: false,
    })
  },

  addBatchId: (batchId) => {
    const next = Array.from(new Set([batchId, ...get().activeBatchIds]))
    try {
      window.sessionStorage.setItem(SESSION_BATCHES_KEY, JSON.stringify(next))
    } catch {
      // 忽略
    }
    set({ activeBatchIds: next })
  },

  removeBatchId: (batchId) => {
    const next = get().activeBatchIds.filter((id) => id !== batchId)
    try {
      window.sessionStorage.setItem(SESSION_BATCHES_KEY, JSON.stringify(next))
    } catch {
      // 忽略
    }
    set({ activeBatchIds: next })
  },

  setTierFilter: (tierFilter) => set({ tierFilter, selectedCandidateIds: [] }),
  setFeedViewMode: (feedViewMode) => set({ feedViewMode }),
  setSearchKeyword: (searchKeyword) => set({ searchKeyword }),

  toggleSelectCandidate: (id, checked) =>
    set((s) => {
      const exists = s.selectedCandidateIds.includes(id)
      const shouldAdd = checked !== undefined ? checked : !exists
      if (shouldAdd && !exists) return { selectedCandidateIds: [...s.selectedCandidateIds, id] }
      if (!shouldAdd && exists) return { selectedCandidateIds: s.selectedCandidateIds.filter((x) => x !== id) }
      return s
    }),

  setSelectedCandidateIds: (ids) => set({ selectedCandidateIds: Array.from(new Set(ids)) }),

  clearSelection: () => set({ selectedCandidateIds: [] }),

  openDrawer: (candidateId) =>
    set({
      activeCandidateId: candidateId,
      activeEvidenceIndex: 0,
      drawerTab: 'right',
      islandOpen: false,
      overrideDirty: false,
    }),

  closeDrawer: () =>
    set({
      activeCandidateId: null,
      activeEvidenceIndex: 0,
      overrideDirty: false,
    }),

  setActiveEvidenceIndex: (idx) => set({ activeEvidenceIndex: idx }),
  setDrawerTab: (drawerTab) => set({ drawerTab }),
  toggleIsland: (force) =>
    set((s) => {
      const next = force !== undefined ? force : !s.islandOpen
      return {
        islandOpen: next,
        ...(next ? { activeCandidateId: null, overrideDirty: false } : {}),
      }
    }),

  // 兼容旧调用入口（含 Copilot Action Card）：无缝路由至新一级全屏工作视图
  setSafetyDialogOpen: (open) =>
    set({
      safetyDialogOpen: false,
      ...(open ? { activeWorkspaceView: 'governance', governanceTab: 'sandbox', activeCandidateId: null } : {}),
    }),
  setJobCreateDialogOpen: (open) =>
    set(open ? { jobCreateDialogOpen: true, editingJob: null } : { jobCreateDialogOpen: false, editingJob: null }),
  openJobEditDialog: (job) => set({ jobCreateDialogOpen: true, editingJob: job }),
  setEvalLabDialogOpen: (open) =>
    set({
      evalLabDialogOpen: false,
      ...(open ? { activeWorkspaceView: 'governance', governanceTab: 'eval', activeCandidateId: null } : {}),
    }),
  setEmailOutboxDialogOpen: (open) =>
    set({
      emailOutboxDialogOpen: false,
      ...(open ? { activeWorkspaceView: 'offers', offerCenterTab: 'outbox', activeCandidateId: null } : {}),
    }),
  setTalentPoolDialogOpen: (open) =>
    set({
      talentPoolDialogOpen: false,
      ...(open ? { activeWorkspaceView: 'talent_pool', activeCandidateId: null } : {}),
    }),
  setOfferCenterDialogOpen: (open) =>
    set((s) => ({
      offerCenterDialogOpen: false,
      ...(open
        ? { activeWorkspaceView: 'offers', offerCenterTab: 'offers', activeCandidateId: null }
        : { offerDraftTarget: null }),
      ...(open ? {} : { offerDraftTarget: s.activeWorkspaceView === 'offers' ? s.offerDraftTarget : null }),
    })),
  openOfferDraftForCandidate: (target) =>
    set({
      offerDraftTarget: target,
      activeWorkspaceView: 'offers',
      offerCenterTab: 'offers',
      activeCandidateId: null,
      overrideDirty: false,
    }),
  setCopilotOpen: (copilotOpen) => set({ copilotOpen }),
  openCopilotWithPrompt: (prompt) =>
    set({
      activeWorkspaceView: 'agent',
      copilotOpen: true,
      copilotPendingPrompt: prompt,
    }),
  consumeCopilotPendingPrompt: () => set({ copilotPendingPrompt: null }),
  requestOpenBatchEmailFromCopilot: (mode, candidateIds) =>
    set((s) => ({
      selectedCandidateIds: Array.from(new Set(candidateIds)),
      batchEmailDraftRequest: {
        mode,
        candidateIds: Array.from(new Set(candidateIds)),
        seq: (s.batchEmailDraftRequest?.seq ?? 0) + 1,
      },
    })),
  clearBatchEmailDraftRequest: () => set({ batchEmailDraftRequest: null }),
  setJdDrawerMobileOpen: (jdDrawerMobileOpen) => set({ jdDrawerMobileOpen }),
  setOverrideDirty: (overrideDirty) => set({ overrideDirty }),

  showToast: (msg) => {
    if (toastTimer) window.clearTimeout(toastTimer)
    set({ toastMessage: msg })
    toastTimer = window.setTimeout(() => {
      set({ toastMessage: null })
    }, 3000)
  },

  registerObjectUrl: (url) =>
    set((s) => ({ activeObjectUrls: [...s.activeObjectUrls, url] })),

  setExecutionModeState: (mode, expiresAt) =>
    set({ executionMode: mode, turboExpiresAt: mode === 'turbo' ? expiresAt : null }),

  confirmEnterAdmin: (accessToken, username) => {
    setMemoryAdminToken(accessToken)
    try {
      window.sessionStorage.removeItem(SESSION_THREAD_KEY)
    } catch {
      // 忽略
    }
    set((s) => ({
      role: 'hr_admin',
      hasConfirmedAdminInSession: true,
      adminUsername: username,
      executionMode: 'review',
      turboExpiresAt: null,
      viewEpoch: s.viewEpoch + 1,
    }))
    get().showToast(`已通过 JWT 认证进入 HR 管理员视角（${username}）`)
  },

  switchToBlindMode: (queryClient) => {
    const prev = get()
    // 0. 立即清除纯内存 JWT 并异步通知服务端吊销黑名单（防注销后复用）
    const prevToken = getMemoryAdminToken()
    setMemoryAdminToken(null)
    if (prevToken) {
      void logoutHrAdmin(prevToken)
    }

    // 1. 原子中止所有管理员在途请求 & 递增 viewEpoch
    prev.adminAbortController.abort('SWITCH_TO_BLIND')
    const nextAbort = new AbortController()
    const nextEpoch = prev.viewEpoch + 1

    // 2. 释放 Blob URL 与敏感查询缓存
    prev.activeObjectUrls.forEach((url) => URL.revokeObjectURL(url))
    queryClient.removeQueries({
      predicate: (query) =>
        query.meta?.sensitivity === 'admin_only' || query.meta?.hasPlaintextPii === true,
    })

    // 3. 扫描清理本地存储（仅留白名单 active_job_id 与 active_batch_ids，同步清空会话指针防跨视角引用）
    try {
      window.sessionStorage.removeItem(SESSION_THREAD_KEY)
    } catch {
      // 忽略
    }
    purgeNonWhitelistStorage()

    // 4. 瞬间回归盲筛状态树并重水合当前壳体
    set({
      role: 'interviewer_blind',
      hasConfirmedAdminInSession: false,
      adminUsername: null,
      executionMode: 'review',
      turboExpiresAt: null,
      viewEpoch: nextEpoch,
      adminAbortController: nextAbort,
      activeWorkspaceView: 'agent',
      offerCenterTab: 'offers',
      governanceTab: 'sandbox',
      selectedCandidateIds: [],
      overrideDirty: false,
      safetyDialogOpen: false,
      jobCreateDialogOpen: false,
      editingJob: null,
      evalLabDialogOpen: false,
      emailOutboxDialogOpen: false,
      talentPoolDialogOpen: false,
      offerCenterDialogOpen: false,
      offerDraftTarget: null,
      copilotOpen: false,
      copilotPendingPrompt: null,
      batchEmailDraftRequest: null,
      islandOpen: false,
      activeObjectUrls: [],
    })

    queryClient.invalidateQueries({ queryKey: ['candidateFeed'] })
    if (prev.activeCandidateId) {
      queryClient.invalidateQueries({ queryKey: ['candidateDetail', prev.activeCandidateId] })
    }
    get().showToast('已退出管理员登录态并切换回盲筛视角，明文与令牌已即刻销毁')
  },
}))
