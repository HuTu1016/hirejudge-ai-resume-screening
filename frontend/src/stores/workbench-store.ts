import { create } from 'zustand'
import type { QueryClient } from '@tanstack/react-query'
import { getMemoryAdminToken, setMemoryAdminToken } from '@/api/auth-token'
import { logoutHrAdmin } from '@/api/hirejudge'
import type {
  AuthUser,
  ExecutionMode,
  JobProfile,
  RecommendationTier,
  RoleMode,
  SystemRole,
  WorkbenchId,
} from '@/types/hirejudge'
import {
  canRoleAccessWorkbench,
  getDefaultPinnedForRole,
  getDefaultViewForWorkbench,
  getDefaultWorkbenchForRole,
  getWorkbenchPath,
  isViewValidForWorkbench,
  parseWorkbenchFromPath,
} from '@/workbenches/registry'

export type WorkspaceView =
  | 'agent'
  | 'screening'
  | 'pipeline'
  | 'queue'
  | 'talent_pool'
  | 'offers'
  | 'knowledge'
  | 'governance'
  | 'users'
  | 'personal_today'
  | 'personal_study'
  | 'personal_todo'
  | 'personal_rules'
export type OfferCenterTab = 'offers' | 'outbox'
export type GovernanceTab = 'audit' | 'lexicon' | 'sandbox'

const SESSION_JOB_KEY = 'hirejudge:active_job_id'
const SESSION_BATCHES_KEY = 'hirejudge:active_batch_ids'
const SESSION_THREAD_KEY = 'hirejudge:active_thread_id'
const SESSION_TOKEN_KEY = 'hirejudge:auth_token'
const SESSION_EPOCH_KEY = 'hirejudge:view_epoch'
const THEME_STORAGE_KEY = 'hirejudge_theme'
const WHITELIST_KEYS = new Set([
  SESSION_JOB_KEY,
  SESSION_BATCHES_KEY,
  SESSION_THREAD_KEY,
  SESSION_TOKEN_KEY,
  SESSION_EPOCH_KEY,
])

function readSessionEpoch(): number {
  try {
    const raw = window.sessionStorage.getItem(SESSION_EPOCH_KEY)
    const parsed = raw ? Number.parseInt(raw, 10) : NaN
    return Number.isFinite(parsed) && parsed >= 1 ? parsed : 1
  } catch {
    return 1
  }
}

function writeSessionEpoch(epoch: number) {
  try {
    window.sessionStorage.setItem(SESSION_EPOCH_KEY, String(Math.max(1, epoch)))
  } catch {
    // 忽略无痕模式限制
  }
}

export interface ToastAction {
  label: string
  onAction: () => void
}

export interface ShowToastOptions {
  action?: ToastAction
  durationMs?: number
  /** Toast 自然超时结束（未被点击 action 撤回）时触发，用于延迟删除与悬停暂停同步 */
  onExpire?: () => void
}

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
  authInitialized: boolean
  isAuthenticated: boolean
  currentUser: AuthUser | null
  systemRole: SystemRole | null
  blindView: boolean
  role: RoleMode
  viewEpoch: number
  hasConfirmedAdminInSession: boolean
  adminUsername: string | null
  executionMode: ExecutionMode
  turboExpiresAt: number | null
  darkMode: boolean
  activeWorkbench: WorkbenchId
  pinnedWorkbenches: WorkbenchId[]
  workbenchReady: boolean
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
  offerDraftTarget: {
    jobId: string
    candidateId: string
    candidateCode: string
    realName?: string | null
    jobTitle: string
  } | null
  copilotOpen: boolean
  copilotPendingPrompt: string | null
  batchEmailDraftRequest: {
    mode: 'invite' | 'reject' | 'pass'
    candidateIds: string[]
    defaultNote?: string
    defaultRejectStage?: 'screening' | 'interview'
    seq: number
  } | null
  jdDrawerMobileOpen: boolean
  overrideDirty: boolean
  toastMessage: string | null
  toastAction: ToastAction | null
  returnToCandidate: { jobId: string; candidateId: string; name: string } | null
  personalStudyTarget: { docId: string; nodeId?: string } | null
  adminAbortController: AbortController
  activeObjectUrls: string[]

  setDarkMode: (dark: boolean) => void
  setActiveWorkbench: (
    workbench: WorkbenchId,
    options?: { targetView?: WorkspaceView; syncUrl?: boolean }
  ) => void
  setWorkbenchPrefs: (pinned: WorkbenchId[], preferred?: WorkbenchId) => void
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
  openOfferDraftForCandidate: (
    target: {
      jobId: string
      candidateId: string
      candidateCode: string
      realName?: string | null
      jobTitle: string
    } | null
  ) => void
  setCopilotOpen: (open: boolean) => void
  openCopilotWithPrompt: (prompt: string) => void
  consumeCopilotPendingPrompt: () => void
  requestOpenBatchEmailFromCopilot: (
    mode: 'invite' | 'reject' | 'pass',
    candidateIds: string[],
    options?: { defaultNote?: string; defaultRejectStage?: 'screening' | 'interview' }
  ) => void
  clearBatchEmailDraftRequest: () => void
  setJdDrawerMobileOpen: (open: boolean) => void
  setOverrideDirty: (dirty: boolean) => void
  showToast: (msg: string, options?: ShowToastOptions) => void
  pauseToast: () => void
  resumeToast: () => void
  dismissToast: (options?: { commitPending?: boolean }) => void
  setReturnToCandidate: (target: { jobId: string; candidateId: string; name: string } | null) => void
  openPersonalStudyTarget: (docId: string, nodeId?: string) => void
  clearPersonalStudyTarget: () => void
  registerObjectUrl: (url: string) => void
  setExecutionModeState: (mode: ExecutionMode, expiresAt: number | null) => void
  setAuthenticatedSession: (token: string, user: AuthUser, options?: { preserveEpoch?: boolean }) => void
  markAuthAnonymous: () => void
  logoutSession: (queryClient: QueryClient) => void
  confirmEnterAdmin: (accessToken: string, username: string) => void
  switchToBlindMode: (queryClient: QueryClient) => void
}

let toastTimer: number | null = null
let toastExpireCallback: (() => void) | null = null
let toastDeadlineMs = 0
let toastRemainingMs = 0
let toastPaused = false

function clearToastTimerOnly() {
  if (toastTimer) {
    window.clearTimeout(toastTimer)
    toastTimer = null
  }
}

/**
 * 全局工作台状态树：
 * 严禁挂载 persist 中间件；角色/JWT/草稿仅保留在纯内存，退出登录时执行清理并吊销服务端 Token
 */
export const useWorkbenchStore = create<WorkbenchState>((set, get) => ({
  authInitialized: false,
  isAuthenticated: false,
  currentUser: null,
  systemRole: null,
  blindView: false,
  role: 'interviewer_blind',
  viewEpoch: readSessionEpoch(),
  hasConfirmedAdminInSession: false,
  adminUsername: null,
  executionMode: 'review',
  turboExpiresAt: null,
  darkMode: readInitialDarkMode(),
  activeWorkbench: 'general',
  pinnedWorkbenches: ['general'],
  workbenchReady: false,
  activeWorkspaceView: 'agent',
  offerCenterTab: 'offers',
  governanceTab: 'audit',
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
  toastAction: null,
  returnToCandidate: null,
  personalStudyTarget: null,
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

  setActiveWorkbench: (workbench, options) =>
    set((s) => {
      const targetWb: WorkbenchId = canRoleAccessWorkbench(s.systemRole, workbench)
        ? workbench
        : 'general'
      const nextPinned = s.pinnedWorkbenches.includes(targetWb)
        ? s.pinnedWorkbenches
        : [...s.pinnedWorkbenches, targetWb]
      const desiredView =
        options?.targetView && isViewValidForWorkbench(targetWb, options.targetView)
          ? options.targetView
          : getDefaultViewForWorkbench(targetWb, s.systemRole)
      if (options?.syncUrl !== false && typeof window !== 'undefined') {
        const nextPath = getWorkbenchPath(targetWb)
        if (window.location.pathname !== nextPath) {
          window.history.pushState(null, '', nextPath)
        }
      }
      return {
        activeWorkbench: targetWb,
        pinnedWorkbenches: nextPinned,
        activeWorkspaceView: desiredView,
        activeCandidateId: null,
        overrideDirty: false,
        islandOpen: false,
        offerDraftTarget: null,
        returnToCandidate: null,
      }
    }),

  setWorkbenchPrefs: (pinned, preferred) =>
    set((s) => {
      const safePinned: WorkbenchId[] = pinned.includes('general')
        ? pinned
        : ['general', ...pinned]
      const urlWb =
        typeof window !== 'undefined' ? parseWorkbenchFromPath(window.location.pathname) : null
      let nextActive = s.activeWorkbench
      if (!s.workbenchReady) {
        if (urlWb && canRoleAccessWorkbench(s.systemRole, urlWb)) {
          nextActive = urlWb
        } else if (preferred && canRoleAccessWorkbench(s.systemRole, preferred)) {
          nextActive = preferred
        } else {
          nextActive = getDefaultWorkbenchForRole(s.systemRole)
        }
      } else if (!safePinned.includes(nextActive)) {
        nextActive = 'general'
      }
      const finalPinned = safePinned.includes(nextActive) ? safePinned : [...safePinned, nextActive]
      const nextView = isViewValidForWorkbench(nextActive, s.activeWorkspaceView)
        ? s.activeWorkspaceView
        : getDefaultViewForWorkbench(nextActive, s.systemRole)
      if (typeof window !== 'undefined') {
        const nextPath = getWorkbenchPath(nextActive)
        if (window.location.pathname !== nextPath) {
          window.history.replaceState(null, '', nextPath)
        }
      }
      return {
        pinnedWorkbenches: finalPinned,
        activeWorkbench: nextActive,
        activeWorkspaceView: nextView,
        workbenchReady: true,
      }
    }),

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

  // 兼容旧调用入口（含 Copilot Action Card）：无缝路由至所属工作台目标视图
  setSafetyDialogOpen: (open) =>
    set({
      safetyDialogOpen: false,
      ...(open
        ? {
            activeWorkbench: 'general' as WorkbenchId,
            activeWorkspaceView: 'governance',
            governanceTab: 'sandbox',
            activeCandidateId: null,
          }
        : {}),
    }),
  setJobCreateDialogOpen: (open) =>
    set(open ? { jobCreateDialogOpen: true, editingJob: null } : { jobCreateDialogOpen: false, editingJob: null }),
  openJobEditDialog: (job) => set({ jobCreateDialogOpen: true, editingJob: job }),
  setEvalLabDialogOpen: (open) =>
    set({
      evalLabDialogOpen: false,
      ...(open
        ? {
            activeWorkbench: 'general' as WorkbenchId,
            activeWorkspaceView: 'governance',
            governanceTab: 'audit',
            activeCandidateId: null,
          }
        : {}),
    }),
  setEmailOutboxDialogOpen: (open) =>
    set({
      emailOutboxDialogOpen: false,
      ...(open
        ? {
            activeWorkbench: 'hiring' as WorkbenchId,
            activeWorkspaceView: 'offers',
            offerCenterTab: 'outbox',
            activeCandidateId: null,
          }
        : {}),
    }),
  setTalentPoolDialogOpen: (open) =>
    set({
      talentPoolDialogOpen: false,
      ...(open
        ? {
            activeWorkbench: 'hiring' as WorkbenchId,
            activeWorkspaceView: 'talent_pool',
            activeCandidateId: null,
          }
        : {}),
    }),
  setOfferCenterDialogOpen: (open) =>
    set((s) => ({
      offerCenterDialogOpen: false,
      ...(open
        ? {
            activeWorkbench: 'hiring' as WorkbenchId,
            activeWorkspaceView: 'offers',
            offerCenterTab: 'offers',
            activeCandidateId: null,
          }
        : { offerDraftTarget: null }),
      ...(open ? {} : { offerDraftTarget: s.activeWorkspaceView === 'offers' ? s.offerDraftTarget : null }),
    })),
  openOfferDraftForCandidate: (target) =>
    set({
      offerDraftTarget: target,
      activeWorkbench: 'hiring',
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
  requestOpenBatchEmailFromCopilot: (mode, candidateIds, options) =>
    set((s) => ({
      batchEmailDraftRequest: {
        mode,
        candidateIds: Array.from(new Set(candidateIds)),
        defaultNote: options?.defaultNote,
        defaultRejectStage: options?.defaultRejectStage,
        seq: (s.batchEmailDraftRequest?.seq ?? 0) + 1,
      },
    })),
  clearBatchEmailDraftRequest: () => set({ batchEmailDraftRequest: null }),
  setJdDrawerMobileOpen: (jdDrawerMobileOpen) => set({ jdDrawerMobileOpen }),
  setOverrideDirty: (overrideDirty) => set({ overrideDirty }),

  showToast: (msg, options) => {
    clearToastTimerOnly()
    // 若上一条带延迟提交的撤销提示尚未到期就被新提示替换，立即提交上一条待办避免孤儿悬挂
    const prevExpire = toastExpireCallback
    toastExpireCallback = null
    if (prevExpire) prevExpire()

    const action = options?.action ?? null
    const duration = options?.durationMs ?? (action ? 6000 : 3200)
    const onExpire = options?.onExpire ?? null
    toastExpireCallback = onExpire
    toastRemainingMs = duration
    toastDeadlineMs = Date.now() + duration
    toastPaused = false

    set({ toastMessage: msg, toastAction: action })
    toastTimer = window.setTimeout(() => {
      const cb = toastExpireCallback
      toastExpireCallback = null
      toastTimer = null
      set({ toastMessage: null, toastAction: null })
      if (cb) cb()
    }, duration)
  },

  pauseToast: () => {
    if (toastPaused || !toastTimer) return
    toastPaused = true
    toastRemainingMs = Math.max(800, toastDeadlineMs - Date.now())
    clearToastTimerOnly()
  },

  resumeToast: () => {
    if (!toastPaused || !get().toastMessage) return
    toastPaused = false
    const delay = Math.max(800, toastRemainingMs)
    toastDeadlineMs = Date.now() + delay
    toastTimer = window.setTimeout(() => {
      const cb = toastExpireCallback
      toastExpireCallback = null
      toastTimer = null
      set({ toastMessage: null, toastAction: null })
      if (cb) cb()
    }, delay)
  },

  dismissToast: (options) => {
    clearToastTimerOnly()
    toastPaused = false
    const cb = toastExpireCallback
    toastExpireCallback = null
    set({ toastMessage: null, toastAction: null })
    if (options?.commitPending && cb) cb()
  },

  setReturnToCandidate: (returnToCandidate) => set({ returnToCandidate }),
  openPersonalStudyTarget: (docId, nodeId) =>
    set({
      personalStudyTarget: { docId, nodeId },
      activeWorkspaceView: 'personal_study',
    }),
  clearPersonalStudyTarget: () => set({ personalStudyTarget: null }),

  registerObjectUrl: (url) =>
    set((s) => ({ activeObjectUrls: [...s.activeObjectUrls, url] })),

  setExecutionModeState: (mode, expiresAt) =>
    set({ executionMode: mode, turboExpiresAt: mode === 'turbo' ? expiresAt : null }),

  setAuthenticatedSession: (token, user, options) => {
    setMemoryAdminToken(token)
    const canManage = user.systemRole === 'admin' || user.systemRole === 'hr'
    const effectiveRole: RoleMode = canManage ? 'hr_admin' : 'interviewer_blind'
    const urlWb =
      typeof window !== 'undefined' ? parseWorkbenchFromPath(window.location.pathname) : null
    const initialWb: WorkbenchId =
      urlWb && canRoleAccessWorkbench(user.systemRole, urlWb)
        ? urlWb
        : getDefaultWorkbenchForRole(user.systemRole)
    const initialPinned = getDefaultPinnedForRole(user.systemRole)
    const defaultView = getDefaultViewForWorkbench(initialWb, user.systemRole)
    set((s) => {
      const nextEpoch = options?.preserveEpoch ? Math.max(1, s.viewEpoch) : s.viewEpoch + 1
      writeSessionEpoch(nextEpoch)
      const keepWb = options?.preserveEpoch && canRoleAccessWorkbench(user.systemRole, s.activeWorkbench)
      const activeWb = keepWb ? s.activeWorkbench : initialWb
      return {
        authInitialized: true,
        isAuthenticated: true,
        currentUser: { ...user, blindView: false },
        systemRole: user.systemRole,
        blindView: false,
        role: effectiveRole,
        hasConfirmedAdminInSession: canManage,
        adminUsername: user.username,
        executionMode: canManage ? 'turbo' : 'review',
        turboExpiresAt: null,
        viewEpoch: nextEpoch,
        activeWorkbench: activeWb,
        pinnedWorkbenches: initialPinned.includes(activeWb)
          ? initialPinned
          : [...initialPinned, activeWb],
        workbenchReady: false,
        activeWorkspaceView:
          keepWb && isViewValidForWorkbench(activeWb, s.activeWorkspaceView)
            ? s.activeWorkspaceView
            : defaultView,
      }
    })
  },

  markAuthAnonymous: () => {
    setMemoryAdminToken(null)
    set({
      authInitialized: true,
      isAuthenticated: false,
      currentUser: null,
      systemRole: null,
      blindView: false,
      role: 'interviewer_blind',
      hasConfirmedAdminInSession: false,
      adminUsername: null,
    })
  },

  logoutSession: (queryClient) => {
    const prev = get()
    const prevToken = getMemoryAdminToken()
    setMemoryAdminToken(null)
    if (prevToken) {
      void logoutHrAdmin(prevToken)
    }
    prev.adminAbortController.abort('LOGOUT')
    const nextAbort = new AbortController()
    const nextEpoch = prev.viewEpoch + 1
    prev.activeObjectUrls.forEach((url) => URL.revokeObjectURL(url))
    queryClient.clear()
    try {
      window.sessionStorage.removeItem(SESSION_THREAD_KEY)
      window.sessionStorage.removeItem(SESSION_JOB_KEY)
      window.sessionStorage.removeItem(SESSION_TOKEN_KEY)
      window.sessionStorage.removeItem(SESSION_EPOCH_KEY)
    } catch {
      // 忽略
    }
    purgeNonWhitelistStorage()
    writeSessionEpoch(nextEpoch)
    set({
      authInitialized: true,
      isAuthenticated: false,
      currentUser: null,
      systemRole: null,
      blindView: false,
      role: 'interviewer_blind',
      hasConfirmedAdminInSession: false,
      adminUsername: null,
      executionMode: 'review',
      turboExpiresAt: null,
      viewEpoch: nextEpoch,
      adminAbortController: nextAbort,
      activeWorkbench: 'general',
      pinnedWorkbenches: ['general'],
      workbenchReady: false,
      activeWorkspaceView: 'agent',
      activeJobId: null,
      offerCenterTab: 'offers',
      governanceTab: 'audit',
      selectedCandidateIds: [],
      activeCandidateId: null,
      overrideDirty: false,
      returnToCandidate: null,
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
    get().showToast('已安全退出登录，令牌已即刻吊销')
  },

  confirmEnterAdmin: (accessToken, username) => {
    get().setAuthenticatedSession(accessToken, {
      id: '',
      username,
      displayName: username,
      department: '',
      systemRole: 'admin',
      blindView: false,
    })
    get().showToast(`已登录企业账号（${username}）`)
  },

  switchToBlindMode: (queryClient) => {
    get().logoutSession(queryClient)
  },
}))
