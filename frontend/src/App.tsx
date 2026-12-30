import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Archive,
  ArrowLeft,
  Bell,
  BookOpen,
  Check,
  CheckSquare,
  ChevronDown,
  Clock,
  Columns2,
  ExternalLink,
  FileText,
  Inbox,
  LogOut,
  Menu,
  MessageSquare,
  MoreHorizontal,
  PanelLeft,
  PanelLeftClose,
  PanelRight,
  PanelTop,
  Pencil,
  Pin,
  Plus,
  Search,
  Shield,
  SlidersHorizontal,
  SquarePen,
  Sun,
  Trash2,
  UserCog,
  X,
} from 'lucide-react'
import {
  deleteArchivedJob,
  fetchAuthMe,
  fetchCandidateDetail,
  fetchCandidateFeed,
  fetchJobs,
  fetchWorkbenches,
  updateJobStatus,
  updateWorkbenchPreferences,
  uploadResumeBatch,
} from '@/api/hirejudge'
import { getMemoryAdminToken } from '@/api/auth-token'
import { DIMENSION_LABELS, SYSTEM_ROLE_LABELS } from '@/constants/labels'
import { useWorkbenchStore, type WorkspaceView } from '@/stores/workbench-store'
import { useWorkbenchHotkeys } from '@/hooks/use-workbench-hotkeys'
import { usePersonalReminders } from '@/hooks/use-personal-reminders'
import type { JobProfile, RecommendationTier, WorkbenchId } from '@/types/hirejudge'
import type { PersonalActiveRulesSummary } from '@/types/personal'
import {
  WORKBENCH_REGISTRY,
  canRoleAccessWorkbench,
  parseWorkbenchFromPath,
} from '@/workbenches/registry'
import { WorkbenchSwitcher } from '@/components/workbench/WorkbenchSwitcher'
import { WorkbenchCatalogDialog } from '@/components/workbench/WorkbenchCatalogDialog'
import { ExclusiveWorkbenchAuthDialog } from '@/components/personal/ExclusiveWorkbenchAuthDialog'
import { ActiveRulesPill } from '@/components/personal/ActiveRulesPill'
import { PersonalTodayView } from '@/components/personal/PersonalTodayView'
import { PersonalStudyView } from '@/components/personal/PersonalStudyView'
import { PersonalTodoView } from '@/components/personal/PersonalTodoView'
import { PersonalRulesView } from '@/components/personal/PersonalRulesView'
import { CandidateWorkspace } from '@/components/workbench/CandidateWorkspace'
import { QueueIsland } from '@/components/workbench/QueueIsland'
import { VerifyDrawer } from '@/components/workbench/VerifyDrawer'
import { JobCreateDialog } from '@/components/workbench/JobCreateDialog'
import { CopilotPanel } from '@/components/workbench/CopilotPanel'
import { DingTalkAccountCard } from '@/components/workbench/DingTalkAccountCard'
import { ContextInspectorPane } from '@/components/workbench/ContextInspectorPane'
import { KnowledgeAndMemoryView } from '@/components/workbench/KnowledgeAndMemoryView'
import { TalentPoolView } from '@/components/workbench/TalentPoolView'
import { OfferAndOutboxView } from '@/components/workbench/OfferAndOutboxView'
import { GovernanceAndEvalView } from '@/components/workbench/GovernanceAndEvalView'
import { UserManagementView } from '@/components/workbench/UserManagementView'
import { LoginPage } from '@/components/auth/LoginPage'
import { BatchEmailDialog, type BatchEmailMode } from '@/components/workbench/BatchEmailDialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { precheckResumeBatch, type PrecheckResult } from '@/utils/file-precheck'
import '@/styles/workspace.css'

/** 招聘岗位专属 JD 图标 */
function JdIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 18 18"
      fill="none"
      aria-hidden="true"
      className={className}
      width="16"
      height="16"
    >
      <rect
        x="1.5"
        y="2"
        width="15"
        height="14"
        rx="3.5"
        stroke="currentColor"
        strokeWidth="1.4"
      />
      <text
        x="9"
        y="11.6"
        textAnchor="middle"
        fill="currentColor"
        fontSize="6.8"
        fontWeight="700"
        fontFamily="system-ui, -apple-system, sans-serif"
        letterSpacing="-0.2"
      >
        JD
      </text>
    </svg>
  )
}

/**
 * 统一认证外壳：
 * - /workbench 与 /login 必须持有有效 JWT 会话才可进入工作台；
 * - 刷新页面自动校验 sessionStorage 令牌无感恢复登录态与同会话 viewEpoch。
 */
export default function App() {
  const {
    authInitialized,
    isAuthenticated,
    setAuthenticatedSession,
    markAuthAnonymous,
    toastMessage,
  } = useWorkbenchStore()

  React.useEffect(() => {
    let cancelled = false
    const token = getMemoryAdminToken()
    if (!token) {
      markAuthAnonymous()
      return
    }
    const savedEpoch = useWorkbenchStore.getState().viewEpoch
    void fetchAuthMe({ roleMode: 'hr_admin', viewEpoch: savedEpoch })
      .then((me) => {
        if (cancelled) return
        if (me.authenticated && me.systemRole && me.username) {
          setAuthenticatedSession(
            token,
            {
              id: me.userId ?? '',
              username: me.username,
              displayName: me.displayName ?? me.username,
              department: me.department ?? '',
              systemRole: me.systemRole,
              blindView: false,
            },
            { preserveEpoch: true }
          )
          if (window.location.pathname.startsWith('/login')) {
            window.history.replaceState(null, '', '/')
          }
        } else {
          markAuthAnonymous()
        }
      })
      .catch(() => {
        if (!cancelled) markAuthAnonymous()
      })
    return () => {
      cancelled = true
    }
  }, [setAuthenticatedSession, markAuthAnonymous])

  if (!authInitialized) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#fafafa] text-xs text-[#71717a]">
        正在核验登录会话…
      </div>
    )
  }

  if (!isAuthenticated) {
    return (
      <>
        <LoginPage />
        {toastMessage && (
          <div
            role="status"
            aria-live="polite"
            className="pointer-events-none fixed left-1/2 top-4 z-[60] -translate-x-1/2 px-4"
          >
            <div className="hj-toast-card toast-drop-motion rounded-full px-4 py-2 text-xs font-medium text-[#18181b]">
              {toastMessage}
            </div>
          </div>
        )}
      </>
    )
  }

  return <WorkbenchShell />
}

/**
 * 招聘工作区主壳体（单一可折叠主侧栏 + 按四角色裁剪 + 非打断后台任务浮层）
 */
function WorkbenchShell() {
  const queryClient = useQueryClient()
  const {
    role,
    systemRole,
    currentUser,
    viewEpoch,
    activeWorkbench,
    pinnedWorkbenches,
    activeWorkspaceView,
    offerCenterTab,
    activeJobId,
    activeBatchIds,
    activeCandidateId,
    activeEvidenceIndex,
    islandOpen,
    jobCreateDialogOpen,
    batchEmailDraftRequest,
    overrideDirty,
    toastMessage,
    toastAction,
    returnToCandidate,
    setActiveWorkbench,
    setWorkbenchPrefs,
    setActiveJobId,
    openDrawer,
    setActiveEvidenceIndex,
    toggleIsland,
    showToast,
    pauseToast,
    resumeToast,
    dismissToast,
    setReturnToCandidate,
    openPersonalStudyTarget,
    addBatchId,
    clearBatchEmailDraftRequest,
    setActiveWorkspaceView,
    setOfferCenterTab,
    setJobCreateDialogOpen,
    openJobEditDialog,
    openCopilotWithPrompt,
    logoutSession,
  } = useWorkbenchStore()

  const isSysAdmin = systemRole === 'admin'
  const canAccessHiring = canRoleAccessWorkbench(systemRole, 'hiring')
  const isHiringWorkbench = activeWorkbench === 'hiring' && canAccessHiring
  const isPersonalWorkbench =
    activeWorkbench === 'grj' && canRoleAccessWorkbench(systemRole, 'grj')
  const canManageJobs = systemRole === 'admin' || systemRole === 'hr'
  const canViewOffers = systemRole === 'admin' || systemRole === 'hr' || systemRole === 'approver'
  const canViewTalentPool = systemRole === 'admin' || systemRole === 'hr'
  const canViewGovernance = systemRole === 'admin'
  const canViewKnowledge = Boolean(systemRole)
  const roleLabel = systemRole ? SYSTEM_ROLE_LABELS[systemRole] : '访客'
  const dingtalkAuthCtx = React.useMemo(() => ({ roleMode: role, viewEpoch }), [role, viewEpoch])

  const searchInputRef = React.useRef<HTMLInputElement>(null)
  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const [navOpen, setNavOpen] = React.useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false)
  const [sidebarSearchOpen, setSidebarSearchOpen] = React.useState(false)
  const [sidebarKeyword, setSidebarKeyword] = React.useState('')
  const [inspectorOpen, setInspectorOpen] = React.useState(false)
  const [authOpen, setAuthOpen] = React.useState(false)
  const [exclusiveAuthTarget, setExclusiveAuthTarget] = React.useState<WorkbenchId | null>(null)
  const [livePersonalRules, setLivePersonalRules] = React.useState<PersonalActiveRulesSummary | null>(null)
  const [catalogOpen, setCatalogOpen] = React.useState(false)
  const [workbenchBusy, setWorkbenchBusy] = React.useState(false)
  const [rulesViewOpen, setRulesViewOpen] = React.useState(false)
  const [newChat, setNewChat] = React.useState(0)
  const [threadRequest, setThreadRequest] = React.useState<{ id: string; seq: number } | null>(null)
  const [deleteThreadRequest, setDeleteThreadRequest] = React.useState<{ id: string; seq: number } | null>(null)
  const [pinThreadRequest, setPinThreadRequest] = React.useState<{ id: string; pinned: boolean; seq: number } | null>(null)
  const [renameThreadRequest, setRenameThreadRequest] = React.useState<{ id: string; title: string; seq: number } | null>(null)
  const [topJobMenuOpen, setTopJobMenuOpen] = React.useState(false)
  const [topJobQuery, setTopJobQuery] = React.useState('')
  const [jobListTab, setJobListTab] = React.useState<'active' | 'archived'>('active')
  const [selectedArchivedJobId, setSelectedArchivedJobId] = React.useState<string | null>(null)
  const [archivingJobId, setArchivingJobId] = React.useState<string | null>(null)
  const [uploadJobPickerOpen, setUploadJobPickerOpen] = React.useState(false)
  const [threadMenuOpenId, setThreadMenuOpenId] = React.useState<string | null>(null)
  const [renamingSidebarId, setRenamingSidebarId] = React.useState<string | null>(null)
  const [sidebarRenameDraft, setSidebarRenameDraft] = React.useState('')
  const [editingHeaderTitle, setEditingHeaderTitle] = React.useState(false)
  const [headerRenameDraft, setHeaderRenameDraft] = React.useState('')
  const [recent, setRecent] = React.useState<{
    epoch: number
    threads: { id: string; title: string; streaming?: boolean; pinned?: boolean }[]
    active: string | null
  } | null>(null)
  const [mail, setMail] = React.useState<{
    epoch: number
    mode: BatchEmailMode
    jobId: string
    ids: string[]
    defaultNote?: string
    defaultRejectStage?: 'screening' | 'interview'
  } | null>(null)
  const [upload, setUpload] = React.useState<{
    jobId: string
    count: number
    check?: PrecheckResult
    error?: string
  } | null>(null)
  const [uploading, setUploading] = React.useState(false)
  const uploadLock = React.useRef(false)
  const uploadSelection = React.useRef(0)
  const hr = role === 'hr_admin'

  const [queueActiveCount, setQueueActiveCount] = React.useState(0)
  const [presetTierRequest, setPresetTierRequest] = React.useState<{
    tier: RecommendationTier
    score: number
    seq: number
  } | null>(null)
  const [externalCloseSeq, setExternalCloseSeq] = React.useState(0)

  // 工作区统一使用浅色纸面主题
  React.useEffect(() => {
    document.documentElement.classList.remove('dark')
    document.documentElement.setAttribute('data-theme', 'light')
    document.getElementById('theme-color-meta')?.setAttribute('content', '#ffffff')
  }, [])

  // 0. 拉取当前账号的工作台目录与个人钉选偏好
  const workbenchesQuery = useQuery({
    queryKey: ['workbenches', currentUser?.id, viewEpoch],
    queryFn: ({ signal }) => fetchWorkbenches({ signal, roleMode: role, viewEpoch }),
  })

  const personalReminders = usePersonalReminders(isPersonalWorkbench)

  // 若非专属账号直接打开 /w/grj，就地弹出专属身份验证切号弹窗
  React.useEffect(() => {
    const urlWb = parseWorkbenchFromPath(window.location.pathname)
    if (urlWb && WORKBENCH_REGISTRY[urlWb].publicEntry && !canRoleAccessWorkbench(systemRole, urlWb)) {
      setExclusiveAuthTarget(urlWb)
    }
  }, [systemRole])

  React.useEffect(() => {
    const data = workbenchesQuery.data
    if (!data) return
    setWorkbenchPrefs(data.pinned, data.lastWorkbench)
  }, [workbenchesQuery.data, setWorkbenchPrefs])

  // 动态同步浏览器标签标题与前进/后退路由
  React.useEffect(() => {
    const meta = WORKBENCH_REGISTRY[activeWorkbench]
    document.title =
      activeWorkbench === 'hiring'
        ? `${meta.name} — OmniWork`
        : `${meta.name} (${meta.subtitle})`
  }, [activeWorkbench])

  React.useEffect(() => {
    const onPopState = () => {
      const target = parseWorkbenchFromPath(window.location.pathname)
      if (!target) return
      if (!canRoleAccessWorkbench(useWorkbenchStore.getState().systemRole, target)) {
        if (WORKBENCH_REGISTRY[target].publicEntry) {
          setExclusiveAuthTarget(target)
        }
        return
      }
      if (target !== useWorkbenchStore.getState().activeWorkbench) {
        setActiveWorkbench(target, { syncUrl: false })
      }
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [setActiveWorkbench])

  // 1. 拉取在招与已归档岗位列表（仅在招聘工作台激活时请求，默认通用工作台零招聘请求）
  const jobsQuery = useQuery({
    queryKey: ['jobs', 'active', role, viewEpoch],
    enabled: isHiringWorkbench,
    queryFn: ({ signal }) => fetchJobs({ signal, roleMode: role, viewEpoch }, 'active'),
  })

  const archivedJobsQuery = useQuery({
    queryKey: ['jobs', 'archived', role, viewEpoch],
    enabled: isHiringWorkbench && activeWorkspaceView === 'screening' && canManageJobs,
    queryFn: ({ signal }) => fetchJobs({ signal, roleMode: role, viewEpoch }, 'archived'),
  })

  const jobs = jobsQuery.data ?? []
  const archivedJobs = archivedJobsQuery.data ?? []

  React.useEffect(() => {
    if (activeWorkspaceView !== 'screening' && jobListTab !== 'active') {
      setJobListTab('active')
    }
  }, [activeWorkspaceView, jobListTab])

  React.useEffect(() => {
    if (jobs.length > 0 && (!activeJobId || !jobs.some((j) => j.id === activeJobId))) {
      setActiveJobId(jobs[0].id)
    }
  }, [jobs, activeJobId, setActiveJobId])

  React.useEffect(() => {
    if (
      archivedJobs.length > 0 &&
      (!selectedArchivedJobId || !archivedJobs.some((j) => j.id === selectedArchivedJobId))
    ) {
      setSelectedArchivedJobId(archivedJobs[0].id)
    } else if (archivedJobs.length === 0 && selectedArchivedJobId !== null) {
      setSelectedArchivedJobId(null)
    }
  }, [archivedJobs, selectedArchivedJobId])

  const selectedJobId = activeJobId ?? jobs[0]?.id ?? null
  const isViewingArchived = activeWorkspaceView === 'screening' && jobListTab === 'archived'
  const viewingJobId = isViewingArchived
    ? (selectedArchivedJobId ?? archivedJobs[0]?.id ?? null)
    : selectedJobId

  // 2. 拉取当前展示岗位的聚合看板（仅招聘工作台激活时请求）
  const feedQuery = useQuery({
    queryKey: ['candidateFeed', viewingJobId, role, viewEpoch],
    enabled: isHiringWorkbench && Boolean(viewingJobId),
    queryFn: ({ signal }) =>
      fetchCandidateFeed(viewingJobId!, { signal, roleMode: role, viewEpoch }),
  })

  const activeJob =
    (!isViewingArchived ? feedQuery.data?.job : null) ??
    jobs.find((j) => j.id === selectedJobId) ??
    null
  const viewingJob = isViewingArchived
    ? (feedQuery.data?.job ?? archivedJobs.find((j) => j.id === viewingJobId) ?? null)
    : activeJob
  const candidates = viewingJobId ? (feedQuery.data?.candidates ?? []) : []
  const quarantined = viewingJobId ? (feedQuery.data?.quarantined ?? []) : []
  const funnel = viewingJobId ? (feedQuery.data?.funnel ?? null) : null

  const hasAnyOverrides = React.useMemo(
    () =>
      candidates.some(
        (c) => c.overrideScore !== null && c.overrideScore !== undefined
      ),
    [candidates]
  )

  const candidateOrder = React.useMemo(
    () => candidates.map((c) => c.id),
    [candidates]
  )

  React.useEffect(() => {
    if (!overrideDirty) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [overrideDirty])

  // 3. 拉取当前选中候选人双栏核验详情
  const detailQuery = useQuery({
    queryKey: ['candidateDetail', activeCandidateId, viewingJobId, role, viewEpoch],
    enabled: isHiringWorkbench && Boolean(viewingJobId && activeCandidateId),
    meta: { sensitivity: role === 'hr_admin' ? 'admin_only' : 'blind' },
    queryFn: ({ signal }) =>
      fetchCandidateDetail(viewingJobId!, activeCandidateId!, {
        signal,
        roleMode: role,
        viewEpoch,
      }),
  })

  const evidenceIndices = React.useMemo(() => {
    const detail = detailQuery.data
    if (!detail) return []
    const set = new Set<number>()
    for (const sec of detail.sanitizedResumeSections) {
      for (const ev of sec.evidences) {
        set.add(ev.index)
      }
    }
    return Array.from(set).sort((a, b) => a - b)
  }, [detailQuery.data])

  useWorkbenchHotkeys({
    role,
    drawerOpen: Boolean(activeCandidateId),
    islandOpen,
    dialogOpen: jobCreateDialogOpen || Boolean(upload || authOpen || rulesViewOpen || mail),
    evidenceIndices,
    activeEvidenceIndex: activeEvidenceIndex ?? 0,
    onFocusSearch: () => {
      searchInputRef.current?.focus()
      searchInputRef.current?.select()
    },
    onRequestCloseDrawer: () => {
      setExternalCloseSeq((s) => s + 1)
    },
    onCloseIsland: () => {
      toggleIsland(false)
    },
    onStepCandidate: (delta) => {
      if (!activeCandidateId || candidateOrder.length === 0) return
      if (overrideDirty) {
        showToast('当前校准草稿尚未提交，请先保存或放弃后再切换候选人')
        return
      }
      const idx = candidateOrder.indexOf(activeCandidateId)
      const nextIdx = idx + delta
      if (nextIdx >= 0 && nextIdx < candidateOrder.length) {
        openDrawer(candidateOrder[nextIdx])
      }
    },
    onJumpEvidence: (index) => {
      setActiveEvidenceIndex(index)
    },
    onPresetOverride: (tier, score) => {
      setPresetTierRequest((prev) => ({
        tier,
        score,
        seq: (prev?.seq ?? 0) + 1,
      }))
    },
  })

  const refreshFeedAndDetail = React.useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    void queryClient.invalidateQueries({ queryKey: ['candidateFeed'] })
    void queryClient.invalidateQueries({ queryKey: ['candidateDetail'] })
  }, [queryClient])

  const feedIsLoading =
    (isViewingArchived ? archivedJobsQuery.isLoading : jobsQuery.isLoading) ||
    (Boolean(viewingJobId) && feedQuery.isLoading)
  const feedIsError =
    (isViewingArchived ? archivedJobsQuery.isError : jobsQuery.isError) ||
    (Boolean(viewingJobId) && feedQuery.isError)
  const feedErrorMessage =
    ((isViewingArchived ? archivedJobsQuery.error : jobsQuery.error) as Error | undefined)?.message ??
    (feedQuery.error as Error | undefined)?.message ??
    null

  const updateRecent = React.useCallback(
    (threads: { id: string; title: string; streaming?: boolean; pinned?: boolean }[], active: string | null) => {
      setRecent({ epoch: viewEpoch, threads, active })
    },
    [viewEpoch]
  )

  React.useEffect(() => {
    if (!batchEmailDraftRequest || !hr || !selectedJobId) return
    setMail({
      epoch: viewEpoch,
      mode: batchEmailDraftRequest.mode,
      jobId: selectedJobId,
      ids: batchEmailDraftRequest.candidateIds,
      defaultNote: batchEmailDraftRequest.defaultNote,
      defaultRejectStage: batchEmailDraftRequest.defaultRejectStage,
    })
    clearBatchEmailDraftRequest()
  }, [batchEmailDraftRequest, hr, selectedJobId, viewEpoch, clearBatchEmailDraftRequest])

  React.useLayoutEffect(() => {
    if (!hr) {
      uploadSelection.current++
      setUpload(null)
      setMail(null)
    }
  }, [viewEpoch, hr])

  async function persistWorkbenchPrefs(
    nextPinned: WorkbenchId[],
    nextLast?: WorkbenchId
  ) {
    setWorkbenchBusy(true)
    try {
      const updated = await updateWorkbenchPreferences(
        {
          pinnedWorkbenches: nextPinned,
          ...(nextLast ? { lastWorkbench: nextLast } : {}),
        },
        { roleMode: role, viewEpoch }
      )
      queryClient.setQueryData(['workbenches', currentUser?.id, viewEpoch], updated)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存工作台偏好失败，请稍后重试')
    } finally {
      setWorkbenchBusy(false)
    }
  }

  function handleSwitchWorkbench(
    targetId: WorkbenchId,
    options?: { targetView?: WorkspaceView; handoffPrompt?: string }
  ) {
    if (overrideDirty) {
      showToast('请先保存或放弃当前校准草稿。')
      return
    }
    if (!canRoleAccessWorkbench(systemRole, targetId)) {
      if (WORKBENCH_REGISTRY[targetId].publicEntry) {
        setExclusiveAuthTarget(targetId)
      } else {
        showToast(`当前账号暂未开通「${WORKBENCH_REGISTRY[targetId].name}」访问权限`)
      }
      return
    }
    const nextPinned: WorkbenchId[] = pinnedWorkbenches.includes(targetId)
      ? pinnedWorkbenches
      : [...pinnedWorkbenches, targetId]
    setActiveWorkbench(targetId, { targetView: options?.targetView })
    if (targetId !== activeWorkbench) {
      setRecent(null)
      setThreadRequest(null)
      setInspectorOpen(false)
      setNavOpen(false)
    }
    if (options?.handoffPrompt) {
      openCopilotWithPrompt(options.handoffPrompt)
    }
    void persistWorkbenchPrefs(nextPinned, targetId)
  }

  function handleUnpinWorkbench(targetId: WorkbenchId) {
    if (targetId === 'general') return
    if (overrideDirty) {
      showToast('请先保存或放弃当前校准草稿。')
      return
    }
    const prevPinned = [...pinnedWorkbenches]
    const prevActive = activeWorkbench
    const nextPinned = pinnedWorkbenches.filter((id) => id !== targetId)
    const nextActive: WorkbenchId = activeWorkbench === targetId ? 'general' : activeWorkbench
    setWorkbenchPrefs(nextPinned, nextActive)
    if (activeWorkbench === targetId) {
      setActiveWorkbench('general')
      setRecent(null)
      setThreadRequest(null)
      setInspectorOpen(false)
    }
    void persistWorkbenchPrefs(nextPinned, nextActive)
    showToast(`已从切换列表移除「${WORKBENCH_REGISTRY[targetId].shortName}」`, {
      durationMs: 6000,
      action: {
        label: '撤销',
        onAction: () => {
          setWorkbenchPrefs(prevPinned, prevActive)
          if (prevActive !== useWorkbenchStore.getState().activeWorkbench) {
            setActiveWorkbench(prevActive)
          }
          void persistWorkbenchPrefs(prevPinned, prevActive)
        },
      },
    })
  }

  function navigate(view: WorkspaceView, jobId?: string) {
    if (overrideDirty) {
      showToast('请先保存或放弃当前校准草稿。')
      return false
    }
    if (jobId && activeJobId !== jobId) setActiveJobId(jobId)
    setActiveWorkspaceView(view)
    setNavOpen(false)
    return true
  }

  function handleStartNewChat() {
    if (navigate('agent')) {
      setThreadRequest(null)
      setNewChat((count) => count + 1)
    }
  }

  function openCreateJobFlow() {
    if (!canManageJobs) return
    setJobCreateDialogOpen(true)
  }

  function openEditJobFlow(job: JobProfile) {
    if (!canManageJobs) return
    openJobEditDialog(job)
  }

  async function handleArchiveJob(jobId: string, title: string) {
    if (!hr || archivingJobId) return
    setArchivingJobId(jobId)
    try {
      await updateJobStatus(jobId, 'archived', { roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
      if (activeJobId === jobId) {
        const nextJob = jobs.find((j) => j.id !== jobId) ?? null
        setActiveJobId(nextJob?.id ?? null)
      }
      showToast(`已归档岗位「${title}」`, {
        durationMs: 6000,
        action: {
          label: '撤销',
          onAction: () => {
            void handleRestoreJob(jobId, title)
          },
        },
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '归档岗位失败')
    } finally {
      setArchivingJobId(null)
    }
  }

  async function handleRestoreJob(jobId: string, title: string) {
    if (!hr || archivingJobId) return
    setArchivingJobId(jobId)
    try {
      await updateJobStatus(jobId, 'active', { roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
      setJobListTab('active')
      setActiveJobId(jobId)
      showToast(`已恢复岗位「${title}」为在招状态`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '恢复岗位失败')
    } finally {
      setArchivingJobId(null)
    }
  }

  async function handleDeleteArchivedJob(jobId: string, title: string) {
    if (!hr || archivingJobId) return
    setArchivingJobId(jobId)
    try {
      const res = await deleteArchivedJob(jobId, { roleMode: role, viewEpoch })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['jobs'] }),
        queryClient.invalidateQueries({ queryKey: ['candidateFeed'] }),
      ])
      if (selectedArchivedJobId === jobId) {
        const nextArchived = archivedJobs.find((j) => j.id !== jobId) ?? null
        setSelectedArchivedJobId(nextArchived?.id ?? null)
      }
      showToast(
        `已彻底删除岗位「${res.title || title}」${res.deletedResumes > 0 ? `及 ${res.deletedResumes} 份关联简历` : ''}`
      )
    } catch (err) {
      showToast(err instanceof Error ? err.message : '彻底删除岗位失败')
    } finally {
      setArchivingJobId(null)
    }
  }

  /** 将已预检通过的简历送入后台脱敏筛选队列，不打断用户当前页面停留。 */
  async function dispatchUploadBatch(targetJobId: string, validFiles: PrecheckResult['validFiles']) {
    if (!validFiles.length || uploadLock.current) return
    const targetJobTitle = jobs.find((j) => j.id === targetJobId)?.title ?? '目标岗位'
    const body = new FormData()
    for (const { file } of validFiles) body.append('files', file, file.name)
    uploadLock.current = true
    setUploading(true)
    try {
      const result = await uploadResumeBatch(targetJobId, body, { roleMode: role, viewEpoch })
      addBatchId(result.batchId)
      if (useWorkbenchStore.getState().viewEpoch !== viewEpoch) return
      setUpload(null)
      setActiveJobId(targetJobId)
      showToast(`已提交 ${validFiles.length} 份简历至「${targetJobTitle}」后台筛选`, {
        durationMs: 6000,
        action: {
          label: '查看进度',
          onAction: () => toggleIsland(true),
        },
      })
    } catch (error) {
      if (useWorkbenchStore.getState().viewEpoch === viewEpoch) {
        const msg = error instanceof Error ? error.message : '简历提交失败，请稍后重试。'
        setUpload((current) => (current ? { ...current, error: msg } : null))
        showToast(msg)
      }
    } finally {
      uploadLock.current = false
      setUploading(false)
    }
  }

  /**
   * 校验批量简历文件：
   * - 若已明确目标岗位且全部文件无异常，免弹窗直接进入后台脱敏筛选，不打断心流；
   * - 若存在格式/大小/重复拦截项或未选定岗位，则弹出确认框清晰说明原因。
   */
  async function stageFiles(files: File[], jobId: string | null) {
    if (!files.length || uploadLock.current) return
    if (!hr) return
    if (!jobs.length) return showToast('请先新建一个招聘岗位后再上传简历。')
    if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。')

    const resolvedJobId = jobId ?? selectedJobId ?? jobs[0].id
    const selection = ++uploadSelection.current

    try {
      const check = await precheckResumeBatch(files)
      if (uploadSelection.current !== selection) return
      if (check.validFiles.length > 0 && check.rejectedReasons.length === 0 && resolvedJobId) {
        await dispatchUploadBatch(resolvedJobId, check.validFiles)
        return
      }
      setUpload({ count: files.length, jobId: resolvedJobId, check })
    } catch (error) {
      if (uploadSelection.current === selection) {
        setUpload({
          count: files.length,
          jobId: resolvedJobId,
          error: error instanceof Error ? error.message : '无法读取所选文件。',
        })
      }
    }
  }

  async function submitUpload() {
    if (!hr || !upload?.check?.validFiles.length || uploadLock.current) return
    await dispatchUploadBatch(upload.jobId, upload.check.validFiles)
  }

  // 按当前工作台动态渲染单一清晰主导航（默认台=通用办公+平台管理；招聘台=纯粹招聘流程；高瑞杰工作台=5项成长与行动空间）
  const primaryNav =
    activeWorkbench === 'grj'
      ? [
          { view: 'personal_today' as const, title: '今日聚焦', icon: Sun, visible: true },
          { view: 'agent' as const, title: 'AI 搭档', icon: MessageSquare, visible: true },
          { view: 'personal_study' as const, title: '学习工坊', icon: BookOpen, visible: true },
          { view: 'personal_todo' as const, title: '待办与目标', icon: CheckSquare, visible: true },
          { view: 'personal_rules' as const, title: '我的规则', icon: SlidersHorizontal, visible: true },
        ]
      : activeWorkbench === 'general'
        ? [
            { view: 'agent' as const, title: '智能助手', icon: MessageSquare, visible: true },
            { view: 'knowledge' as const, title: '知识库与习惯', icon: BookOpen, visible: canViewKnowledge },
          ].filter((item) => item.visible)
        : [
            { view: 'agent' as const, title: '智能助手', icon: MessageSquare, visible: true },
            { view: 'screening' as const, title: '岗位与候选人', icon: FileText, visible: true },
            { view: 'pipeline' as const, title: '招聘看板', icon: Columns2, visible: true },
            { view: 'talent_pool' as const, title: '人才库', icon: Archive, visible: canViewTalentPool },
            {
              view: 'offers' as const,
              title: systemRole === 'approver' ? 'Offer 审批' : 'Offer 与发件',
              icon: Inbox,
              visible: canViewOffers,
            },
          ].filter((item) => item.visible)

  const secondaryNav =
    activeWorkbench === 'general'
      ? [
          { view: 'users' as const, title: '账号与权限', icon: UserCog, visible: isSysAdmin },
          { view: 'governance' as const, title: '安全与合规', icon: Shield, visible: canViewGovernance },
        ].filter((item) => item.visible)
      : []

  const allNav = [...primaryNav, ...secondaryNav]

  const sectionName =
    activeWorkspaceView === 'queue'
      ? '上传进度'
      : activeWorkspaceView === 'offers' && offerCenterTab === 'offers'
        ? 'Offer 审批'
        : activeWorkspaceView === 'offers' && offerCenterTab === 'outbox'
          ? '发件箱'
          : allNav.find((item) => item.view === activeWorkspaceView)?.title ?? '智能助手'

  const allRecentThreads = recent?.epoch === viewEpoch ? recent.threads : []
  const activeThreadObj =
    activeWorkspaceView === 'agent' && recent?.epoch === viewEpoch && recent.active
      ? allRecentThreads.find((t) => t.id === recent.active) ?? null
      : null
  const isAgentHome = activeWorkspaceView === 'agent' && !activeThreadObj

  const kw = sidebarKeyword.trim().toLowerCase()
  const topJobKw = topJobQuery.trim().toLowerCase()
  const filteredTopJobs = topJobKw
    ? jobs.filter(
        (job) =>
          job.title.toLowerCase().includes(topJobKw) ||
          job.capabilities.some((c) => c.toLowerCase().includes(topJobKw))
      )
    : jobs
  const recentThreads = (
    kw
      ? allRecentThreads.filter((thread) => thread.title.toLowerCase().includes(kw))
      : allRecentThreads
  ).slice(0, 12)

  return (
    <div className="hj">
      <a className="skip" href="#hj-main">
        跳至工作区
      </a>
      <button
        type="button"
        className="border-0"
        id="nav-shade"
        aria-label="关闭导航"
        hidden={!navOpen}
        onClick={() => setNavOpen(false)}
      />

      {/* 单一可折叠主侧栏（展开 240px 带中文标签 ↔ 收起 56px 带右侧 Tooltip） */}
      <aside
        id="hj-rail"
        className={`sidebar primary-sidebar${sidebarCollapsed ? ' is-rail-mini' : ''}${navOpen ? ' open' : ''}`}
        aria-label="主工作区导航"
      >
        <div className="sidebar-head">
          <WorkbenchSwitcher
            activeWorkbench={activeWorkbench}
            pinnedWorkbenches={pinnedWorkbenches}
            catalog={
              workbenchesQuery.data?.catalog ??
              (['general', 'hiring', 'grj'] as WorkbenchId[]).map((id) => ({
                ...WORKBENCH_REGISTRY[id],
                icon: id === 'general' ? 'sparkles' : id === 'grj' ? 'compass' : 'briefcase',
                accessible: canRoleAccessWorkbench(systemRole, id),
                pinned: pinnedWorkbenches.includes(id),
              }))
            }
            collapsed={sidebarCollapsed}
            onSelectWorkbench={(id) => handleSwitchWorkbench(id)}
            onRequestExclusiveAccess={(id) => setExclusiveAuthTarget(id)}
            onUnpinWorkbench={handleUnpinWorkbench}
            onOpenCatalog={() => setCatalogOpen(true)}
          />
          <div className="sidebar-head-actions">
            {!sidebarCollapsed && (
              <button
                type="button"
                className={sidebarSearchOpen ? 'icon-btn is-active' : 'icon-btn'}
                title="搜索当前工作台历史对话"
                aria-label="搜索历史对话"
                aria-pressed={sidebarSearchOpen}
                onClick={() => {
                  setSidebarSearchOpen((v) => !v)
                  if (sidebarSearchOpen) setSidebarKeyword('')
                }}
              >
                <Search size={15} aria-hidden />
              </button>
            )}
            <button
              type="button"
              className="icon-btn"
              title={sidebarCollapsed ? '展开导航栏' : '收起导航栏'}
              aria-label={sidebarCollapsed ? '展开导航栏' : '收起导航栏'}
              aria-expanded={!sidebarCollapsed}
              onClick={() => {
                setSidebarCollapsed((v) => !v)
                setNavOpen(false)
              }}
            >
              {sidebarCollapsed ? <PanelLeft size={15} aria-hidden /> : <PanelLeftClose size={15} aria-hidden />}
            </button>
          </div>
        </div>

        {!sidebarCollapsed && sidebarSearchOpen && (
          <div className="sidebar-search">
            <input
              type="search"
              value={sidebarKeyword}
              onChange={(e) => setSidebarKeyword(e.target.value)}
              placeholder="搜索历史对话…"
              aria-label="搜索历史对话"
              autoFocus
            />
          </div>
        )}

        <div className="rail-scroll">
          {/* 主工作区模块导航 */}
          <nav className="rail-quick" aria-label="核心工作区">
            {primaryNav.map(({ view, title, icon: Icon }) => {
              const isCurrent = activeWorkspaceView === view
              const btn = (
                <button
                  key={view}
                  type="button"
                  className="nav-button"
                  aria-label={title}
                  aria-current={isCurrent ? 'page' : undefined}
                  onClick={() => navigate(view)}
                >
                  <Icon className="icon" aria-hidden />
                  {!sidebarCollapsed && <span className="label">{title}</span>}
                  {!sidebarCollapsed && view === 'screening' && funnel && funnel.totalCount > 0 && (
                    <span className="nav-pill-count" aria-label={`当前岗位 ${funnel.totalCount} 位候选人`}>
                      {funnel.totalCount}
                    </span>
                  )}
                </button>
              )
              if (sidebarCollapsed) {
                return (
                  <Tooltip key={view}>
                    <TooltipTrigger asChild>{btn}</TooltipTrigger>
                    <TooltipContent
                      side="right"
                      sideOffset={8}
                      className="rounded-full border-0 bg-[#18181b] px-2.5 py-1 text-[11.5px] font-medium text-white shadow-md"
                    >
                      {title}
                    </TooltipContent>
                  </Tooltip>
                )
              }
              return btn
            })}

            {!sidebarCollapsed && (
              <button type="button" className="nav-button" onClick={handleStartNewChat}>
                <SquarePen className="icon" aria-hidden />
                <span className="label">新建对话</span>
              </button>
            )}
          </nav>

          {/* 平台管理次级导航（仅默认工作台对有权限角色展示） */}
          {secondaryNav.length > 0 && (
            <nav className="rail-group" aria-label="平台管理">
              {!sidebarCollapsed && (
                <div className="rail-group-head">
                  <span className="rail-label">平台管理</span>
                </div>
              )}
              {secondaryNav.map(({ view, title, icon: Icon }) => {
                const isCurrent = activeWorkspaceView === view
                const btn = (
                  <button
                    key={view}
                    type="button"
                    className="nav-button"
                    aria-label={title}
                    aria-current={isCurrent ? 'page' : undefined}
                    onClick={() => navigate(view)}
                  >
                    <Icon className="icon" aria-hidden />
                    {!sidebarCollapsed && <span className="label">{title}</span>}
                  </button>
                )
                if (sidebarCollapsed) {
                  return (
                    <Tooltip key={view}>
                      <TooltipTrigger asChild>{btn}</TooltipTrigger>
                      <TooltipContent
                        side="right"
                        sideOffset={8}
                        className="rounded-full border-0 bg-[#18181b] px-2.5 py-1 text-[11.5px] font-medium text-white shadow-md"
                      >
                        {title}
                      </TooltipContent>
                    </Tooltip>
                  )
                }
                return btn
              })}
            </nav>
          )}

          {/* 最近对话（收起态隐藏，展开态清晰列表） */}
          {!sidebarCollapsed && (
            <div className="rail-group">
              <div className="rail-group-head">
                <span className="rail-label">最近对话</span>
                <button
                  type="button"
                  className="icon-btn"
                  title="新建对话"
                  aria-label="新建对话"
                  onClick={handleStartNewChat}
                >
                  <Plus size={14} aria-hidden />
                </button>
              </div>
              {recentThreads.length ? (
                recentThreads.map((thread) => {
                  const isRenaming = renamingSidebarId === thread.id
                  const isMenuOpen = threadMenuOpenId === thread.id
                  const commitSidebarRename = () => {
                    const next = sidebarRenameDraft.trim()
                    setRenamingSidebarId(null)
                    if (next && next !== thread.title) {
                      setRenameThreadRequest((prev) => ({
                        id: thread.id,
                        title: next,
                        seq: (prev?.seq ?? 0) + 1,
                      }))
                    }
                  }
                  return (
                    <div
                      className={`nav-row has-more-menu${thread.pinned ? ' is-pinned' : ''}${
                        isMenuOpen ? ' is-menu-open' : ''
                      }`}
                      key={thread.id}
                    >
                      {isRenaming ? (
                        <input
                          type="text"
                          className="nav-rename-input"
                          value={sidebarRenameDraft}
                          maxLength={60}
                          autoFocus
                          aria-label="重命名对话标题"
                          onFocus={(e) => e.currentTarget.select()}
                          onChange={(e) => setSidebarRenameDraft(e.target.value)}
                          onBlur={commitSidebarRename}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              commitSidebarRename()
                            } else if (e.key === 'Escape') {
                              e.preventDefault()
                              setRenamingSidebarId(null)
                            }
                          }}
                        />
                      ) : (
                        <>
                          <button
                            type="button"
                            className="nav-button recent"
                            aria-current={
                              activeWorkspaceView === 'agent' && recent?.active === thread.id
                                ? 'true'
                                : undefined
                            }
                            onClick={() => {
                              if (navigate('agent')) {
                                setThreadRequest((prev) => ({ id: thread.id, seq: (prev?.seq ?? 0) + 1 }))
                              }
                            }}
                            title={thread.title}
                          >
                            <span className="label">{thread.title}</span>
                            {thread.streaming && (
                              <span
                                className="ml-auto inline-flex h-2 w-2 shrink-0 rounded-full bg-emerald-500 animate-pulse"
                                aria-label="后台运行中"
                                title="后台并行执行中"
                              />
                            )}
                          </button>
                          {!thread.streaming && (
                            <div className="nav-row-more-wrap">
                              {thread.pinned && (
                                <span
                                  className="nav-pin-indicator"
                                  title="已置顶"
                                  aria-label="已置顶"
                                >
                                  <Pin size={11.5} aria-hidden />
                                </span>
                              )}
                              <Popover
                                open={isMenuOpen}
                                onOpenChange={(open) => setThreadMenuOpenId(open ? thread.id : null)}
                              >
                                <PopoverTrigger asChild>
                                  <button
                                    type="button"
                                    className="nav-row-more-btn"
                                    aria-label={`更多对话操作 ${thread.title}`}
                                    title="更多操作"
                                    onClick={(event) => event.stopPropagation()}
                                  >
                                    <MoreHorizontal size={14} aria-hidden />
                                  </button>
                                </PopoverTrigger>
                                <PopoverContent
                                  side="right"
                                  align="start"
                                  sideOffset={6}
                                  className="w-[144px] rounded-xl border border-[#e4e5e9] bg-white p-1 shadow-xl"
                                >
                                  <button
                                    type="button"
                                    onClick={(event) => {
                                      event.stopPropagation()
                                      setThreadMenuOpenId(null)
                                      setSidebarRenameDraft(thread.title)
                                      setRenamingSidebarId(thread.id)
                                    }}
                                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#18181b] hover:bg-[#f4f4f5]"
                                  >
                                    <Pencil size={13} className="text-[#52525b]" aria-hidden />
                                    <span>重命名</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={(event) => {
                                      event.stopPropagation()
                                      setThreadMenuOpenId(null)
                                      setPinThreadRequest((prev) => ({
                                        id: thread.id,
                                        pinned: !thread.pinned,
                                        seq: (prev?.seq ?? 0) + 1,
                                      }))
                                    }}
                                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#18181b] hover:bg-[#f4f4f5]"
                                  >
                                    <Pin size={13} className="text-[#52525b]" aria-hidden />
                                    <span>{thread.pinned ? '取消置顶' : '置顶'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={(event) => {
                                      event.stopPropagation()
                                      setThreadMenuOpenId(null)
                                      setDeleteThreadRequest((prev) => ({
                                        id: thread.id,
                                        seq: (prev?.seq ?? 0) + 1,
                                      }))
                                    }}
                                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#dc2626] hover:bg-[#fef2f2]"
                                  >
                                    <Trash2 size={13} aria-hidden />
                                    <span>删除</span>
                                  </button>
                                </PopoverContent>
                              </Popover>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )
                })
              ) : (
                <p className="rail-empty">{kw ? '无匹配对话' : '开始提问后自动记录'}</p>
              )}
            </div>
          )}
        </div>

        {/* 侧栏底部：非打断任务进度胶囊（仅招聘工作台管理权限展示） + 当前账号名片 */}
        <div className="sidebar-foot">
          {canAccessHiring && canManageJobs && (queueActiveCount > 0 || activeBatchIds.length > 0) && (
            <button
              type="button"
              className={`sidebar-queue-pill${queueActiveCount > 0 ? ' is-running' : ''}`}
              title="查看简历筛选进度（不离开当前页面）"
              onClick={() => toggleIsland()}
            >
              <Clock size={14} className="shrink-0" aria-hidden />
              {!sidebarCollapsed && (
                <span className="truncate">
                  {queueActiveCount > 0 ? `正在筛选 ${queueActiveCount} 份简历…` : '查看近期上传进度'}
                </span>
              )}
              {queueActiveCount > 0 && (
                <span className="nav-pill-count">{queueActiveCount}</span>
              )}
            </button>
          )}

          <button
            type="button"
            className="sidebar-user-btn"
            onClick={() => setAuthOpen(true)}
            title={`${currentUser?.displayName || currentUser?.username} · ${roleLabel}`}
          >
            <span className={hr ? 'role-dot admin' : 'role-dot'} aria-hidden />
            {!sidebarCollapsed && (
              <span className="min-w-0 flex-1 text-left">
                <span className="block truncate text-[12.5px] font-medium leading-tight text-[#18181b]">
                  {currentUser?.displayName || currentUser?.username}
                </span>
                <span className="block truncate text-[11px] leading-tight text-[#71717a]">
                  {roleLabel}
                </span>
              </span>
            )}
          </button>
        </div>
      </aside>

      {/* 主工作区 + 可折叠右侧上下文检视分栏 */}
      <div className="workspace">
        {/* 主工作区顶部居中悬浮通知（不遮挡底部输入框、不遮挡表格底栏，悬停或聚焦自动暂停倒计时） */}
        {toastMessage && (
          <div
            role="region"
            aria-label="系统通知"
            className="pointer-events-none absolute left-1/2 top-2.5 z-[60] max-w-[min(92%,560px)] -translate-x-1/2 px-2"
          >
            <div
              role="status"
              aria-live="polite"
              onMouseEnter={pauseToast}
              onMouseLeave={resumeToast}
              onFocus={pauseToast}
              onBlur={resumeToast}
              className="hj-toast-card toast-drop-motion pointer-events-auto flex items-center gap-2.5 rounded-full px-4 py-2 text-[12.5px] font-medium text-[#18181b]"
            >
              <span className="truncate">{toastMessage}</span>
              {toastAction && (
                <button
                  type="button"
                  onClick={() => {
                    const fn = toastAction.onAction
                    dismissToast({ commitPending: false })
                    fn()
                  }}
                  className="shrink-0 rounded-full bg-[#18181b] px-2.5 py-0.5 text-[11.5px] font-semibold text-white transition-colors hover:bg-[#27272a]"
                >
                  {toastAction.label}
                </button>
              )}
              <button
                type="button"
                aria-label="关闭通知"
                onClick={() => dismissToast({ commitPending: true })}
                className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[#71717a] transition-colors hover:bg-[#f4f4f5] hover:text-[#18181b]"
              >
                <X size={12} aria-hidden />
              </button>
            </div>
          </div>
        )}

        <header className={isAgentHome ? 'top is-home' : 'top'}>
          <div className="top-left">
            <button
              type="button"
              className="icon-btn nav-toggle"
              aria-label="打开导航"
              aria-controls="hj-rail"
              aria-expanded={navOpen}
              onClick={() => setNavOpen(!navOpen)}
            >
              <Menu size={16} aria-hidden />
            </button>

            {activeWorkspaceView === 'agent' && returnToCandidate && (
              <button
                type="button"
                className="return-candidate-pill"
                onClick={() => {
                  const target = returnToCandidate
                  setReturnToCandidate(null)
                  if (navigate('screening', target.jobId)) {
                    openDrawer(target.candidateId)
                  }
                }}
              >
                <ArrowLeft size={13} aria-hidden />
                <span>返回「{returnToCandidate.name}」简历核验</span>
              </button>
            )}

            {activeThreadObj ? (
              <div className="top-title-wrap">
                <PanelTop size={15} className="top-title-icon" aria-hidden />
                {editingHeaderTitle ? (
                  <input
                    type="text"
                    className="top-title-input"
                    value={headerRenameDraft}
                    maxLength={60}
                    autoFocus
                    aria-label="编辑当前对话名称"
                    onFocus={(e) => e.currentTarget.select()}
                    onChange={(e) => setHeaderRenameDraft(e.target.value)}
                    onBlur={() => {
                      const next = headerRenameDraft.trim()
                      setEditingHeaderTitle(false)
                      if (next && next !== activeThreadObj.title) {
                        setRenameThreadRequest((prev) => ({
                          id: activeThreadObj.id,
                          title: next,
                          seq: (prev?.seq ?? 0) + 1,
                        }))
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        e.currentTarget.blur()
                      } else if (e.key === 'Escape') {
                        e.preventDefault()
                        setEditingHeaderTitle(false)
                      }
                    }}
                  />
                ) : (
                  <button
                    type="button"
                    className="top-title-editable"
                    title="点击重命名当前对话"
                    aria-label={`点击重命名对话：${activeThreadObj.title}`}
                    onClick={() => {
                      setHeaderRenameDraft(activeThreadObj.title)
                      setEditingHeaderTitle(true)
                    }}
                  >
                    <span className="top-title">{activeThreadObj.title}</span>
                    <Pencil size={12} className="top-title-pencil" aria-hidden />
                  </button>
                )}
              </div>
            ) : !isAgentHome ? (
              <div className="top-title-wrap">
                <span className="top-title">{sectionName}</span>
                {activeWorkspaceView === 'screening' && viewingJob && (
                  <>
                    <span className="top-subtitle" aria-hidden>
                      /
                    </span>
                    <span className="top-subtitle truncate max-w-[320px]" title={viewingJob.title}>
                      {isViewingArchived ? `已归档 · ${viewingJob.title}` : viewingJob.title}
                    </span>
                  </>
                )}
                {activeWorkspaceView === 'pipeline' && (
                  <>
                    <span className="top-subtitle" aria-hidden>
                      /
                    </span>
                    <Popover
                      open={topJobMenuOpen}
                      onOpenChange={(open) => {
                        setTopJobMenuOpen(open)
                        if (!open) setTopJobQuery('')
                      }}
                    >
                      <PopoverTrigger asChild>
                        <button
                          type="button"
                          className={`top-job-switcher${topJobMenuOpen ? ' is-open' : ''}`}
                          aria-label="切换招聘岗位"
                          aria-haspopup="listbox"
                          aria-expanded={topJobMenuOpen}
                        >
                          <JdIcon className="h-[14px] w-[14px] shrink-0 text-[#52525b]" />
                          <span className="top-job-switcher-label">
                            {activeJob ? activeJob.title : '暂无岗位'}
                          </span>
                          <span className="top-job-switcher-count">{jobs.length}</span>
                          <ChevronDown size={13} className="top-job-switcher-chevron shrink-0" aria-hidden />
                        </button>
                      </PopoverTrigger>
                      <PopoverContent
                        side="bottom"
                        align="start"
                        sideOffset={6}
                        className="hj-floating-menu w-[308px] rounded-2xl border border-[#e4e5e9] bg-white p-2 shadow-[0_12px_36px_-8px_rgba(15,23,42,0.14),0_2px_6px_rgba(15,23,42,0.05)]"
                      >
                        <div className="flex items-center justify-between px-2 pb-1.5 pt-0.5 text-[11.5px] font-medium text-[#71717a]">
                          <span>{canManageJobs ? `全部招聘岗位（${jobs.length}）` : `已分配岗位（${jobs.length}）`}</span>
                          <button
                            type="button"
                            onClick={() => {
                              setTopJobMenuOpen(false)
                              navigate('screening')
                            }}
                            className="text-[11px] font-medium text-[#52525b] hover:text-[#18181b] hover:underline"
                          >
                            岗位与候选人
                          </button>
                        </div>
                        {jobs.length > 3 && (
                          <div className="mb-1.5 flex items-center gap-1.5 rounded-lg border border-[#e4e5e9] bg-[#f8f9fa] px-2.5 py-1.5 transition-colors focus-within:border-[#a1a1aa] focus-within:bg-white focus-within:ring-2 focus-within:ring-[#18181b]/[0.07]">
                            <Search size={13} className="shrink-0 text-[#71717a]" aria-hidden />
                            <input
                              type="text"
                              value={topJobQuery}
                              onChange={(e) => setTopJobQuery(e.target.value)}
                              placeholder="搜索岗位名称或技能…"
                              aria-label="搜索岗位名称或技能"
                              className="hj-bare-input w-full border-0 bg-transparent text-[12px] text-[#18181b] outline-none placeholder:text-[#71717a]"
                            />
                          </div>
                        )}
                        <div
                          role="listbox"
                          aria-label="招聘岗位列表"
                          className="hj-floating-scroll max-h-[260px] space-y-0.5 overflow-y-auto"
                        >
                          {filteredTopJobs.length ? (
                            filteredTopJobs.map((job) => {
                              const isCurrent = activeJob?.id === job.id
                              return (
                                <div
                                  key={job.id}
                                  className={`group flex items-start gap-1 rounded-xl px-1.5 py-1 transition-colors ${
                                    isCurrent ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                                  }`}
                                >
                                  <button
                                    type="button"
                                    role="option"
                                    aria-selected={isCurrent}
                                    onClick={() => {
                                      setTopJobMenuOpen(false)
                                      navigate(activeWorkspaceView, job.id)
                                    }}
                                    className="flex min-w-0 flex-1 items-start gap-2.5 px-1 py-1 text-left"
                                  >
                                    <span
                                      className={`mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md border ${
                                        isCurrent
                                          ? 'border-[#d4d4d8] bg-white text-[#18181b]'
                                          : 'border-[#eceef1] bg-[#fafafa] text-[#52525b]'
                                      }`}
                                      aria-hidden
                                    >
                                      <JdIcon className="h-[13px] w-[13px]" />
                                    </span>
                                    <span className="min-w-0 flex-1">
                                      <span
                                        className={`block truncate text-[12.5px] leading-tight text-[#18181b] ${
                                          isCurrent ? 'font-semibold' : 'font-medium'
                                        }`}
                                      >
                                        {job.title}
                                      </span>
                                      <span className="mt-0.5 block truncate text-[11px] text-[#71717a]">
                                        {job.capabilities.slice(0, 3).join(' · ') || job.hardGatesSummary || '点击查看该岗位候选人'}
                                      </span>
                                    </span>
                                    {isCurrent && (
                                      <Check size={14} className="mt-0.5 shrink-0 text-[#18181b]" aria-hidden />
                                    )}
                                  </button>
                                  {canManageJobs && (
                                    <button
                                      type="button"
                                      title={`编辑岗位：${job.title}`}
                                      aria-label={`编辑岗位 ${job.title}`}
                                      onClick={(e) => {
                                        e.stopPropagation()
                                        setTopJobMenuOpen(false)
                                        openEditJobFlow(job)
                                      }}
                                      className="mt-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#71717a] opacity-70 transition-colors hover:bg-white hover:text-[#18181b] hover:opacity-100"
                                    >
                                      <Pencil size={12} aria-hidden />
                                    </button>
                                  )}
                                </div>
                              )
                            })
                          ) : (
                            <div className="px-2 py-4 text-center text-[12px] text-[#71717a]">
                              {jobs.length === 0 ? '暂无在招岗位' : '未找到匹配的岗位'}
                            </div>
                          )}
                        </div>
                        {canManageJobs && (
                          <div className="mt-1.5 border-t border-[#f0f1f3] pt-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setTopJobMenuOpen(false)
                                openCreateJobFlow()
                              }}
                              className="flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-[12.5px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
                            >
                              <Plus size={14} aria-hidden />
                              <span>新建岗位 JD</span>
                            </button>
                          </div>
                        )}
                      </PopoverContent>
                    </Popover>
                  </>
                )}
              </div>
            ) : null}
          </div>

          <div className="top-right">
            {isPersonalWorkbench && activeWorkspaceView === 'agent' && (
              <ActiveRulesPill
                scene="chat"
                liveOverride={livePersonalRules}
                onManageRules={() => navigate('personal_rules')}
              />
            )}
            {isHiringWorkbench && activeWorkspaceView === 'agent' && (
              <button
                type="button"
                className={inspectorOpen ? 'icon-btn is-active' : 'icon-btn'}
                title={inspectorOpen ? '收起右侧岗位参考栏' : '展开右侧岗位参考栏'}
                aria-label={inspectorOpen ? '收起右侧岗位参考栏' : '展开右侧岗位参考栏'}
                aria-pressed={inspectorOpen}
                onClick={() => setInspectorOpen((v) => !v)}
              >
                <PanelRight size={16} aria-hidden />
              </button>
            )}
          </div>
        </header>

        {/* 高瑞杰的工作台 · 站内到期温和提醒横幅（仅在存在未确认的特定时间提醒时出现） */}
        {isPersonalWorkbench && personalReminders.dueReminders.length > 0 && (
          <div
            role="region"
            aria-label="到期提醒"
            className="border-b border-[#fde68a] bg-[#fffbeb] px-4 py-2"
          >
            <div className="mx-auto flex max-w-[1140px] flex-wrap items-center justify-between gap-2 text-[12px]">
              <div className="flex min-w-0 items-center gap-2 text-[#92400e]">
                <Bell size={14} className="shrink-0" aria-hidden />
                <span className="truncate font-medium">
                  特定时间提醒到期：{personalReminders.dueReminders[0].title}
                  {personalReminders.dueReminders.length > 1
                    ? `（另有 ${personalReminders.dueReminders.length - 1} 项到期）`
                    : ''}
                </span>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() =>
                    void personalReminders.handleAckReminder(personalReminders.dueReminders[0].id, 'done')
                  }
                  className="rounded-full bg-[#18181b] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#27272a]"
                >
                  已完成
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void personalReminders.handleAckReminder(personalReminders.dueReminders[0].id, 'snooze_15m')
                  }
                  className="rounded-full border border-[#fcd34d] bg-white px-2.5 py-1 text-[11px] font-medium text-[#92400e] hover:bg-[#fef3c7]"
                >
                  推迟 15 分钟
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void personalReminders.handleAckReminder(personalReminders.dueReminders[0].id, 'ack')
                  }
                  className="rounded-full px-2 py-1 text-[11px] text-[#78350f] hover:bg-white/60"
                >
                  知道了
                </button>
              </div>
            </div>
          </div>
        )}

        <div className="workspace-split">
          <main id="hj-main" tabIndex={-1}>
            <CopilotPanel
              key={`${activeWorkbench}-${viewEpoch}`}
              workspaceId={activeWorkbench}
              visible={activeWorkspaceView === 'agent'}
              jobs={isHiringWorkbench ? jobs : []}
              activeCandidateCode={isHiringWorkbench ? detailQuery.data?.maskedName ?? null : null}
              newChat={newChat}
              requestedThread={threadRequest}
              deleteThreadRequest={deleteThreadRequest}
              pinThreadRequest={pinThreadRequest}
              renameThreadRequest={renameThreadRequest}
              onThreads={updateRecent}
              onUpload={(files, id) => void stageFiles(files, id)}
              onOfferAction={() => {
                handleSwitchWorkbench('hiring', { targetView: 'offers' })
                setOfferCenterTab('offers')
              }}
              onSwitchWorkbench={(id, prompt) =>
                handleSwitchWorkbench(id, { targetView: 'agent', handoffPrompt: prompt })
              }
              onDataMutated={() => {
                refreshFeedAndDetail()
                if (isPersonalWorkbench) {
                  void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
                  void queryClient.invalidateQueries({ queryKey: ['personalTodos'] })
                  void queryClient.invalidateQueries({ queryKey: ['personalRulesList'] })
                  void queryClient.invalidateQueries({ queryKey: ['personalActiveRules'] })
                }
              }}
              onSelectJob={(id) => setActiveJobId(id)}
              onPersonalActiveRules={(summary) => setLivePersonalRules(summary)}
            />

            {activeWorkspaceView !== 'agent' && activeWorkspaceView !== 'queue' && (
              <div
                className={
                  activeWorkspaceView === 'screening' || activeWorkspaceView === 'personal_study'
                    ? 'page-scroll is-jobs-split'
                    : 'page-scroll'
                }
              >
                {isPersonalWorkbench && activeWorkspaceView === 'personal_today' && (
                  <PersonalTodayView
                    overview={personalReminders.overview}
                    loading={personalReminders.loading}
                    desktopPermission={personalReminders.permission}
                    onRequestDesktopPermission={() => void personalReminders.requestDesktopPermission()}
                    onNavigateView={(v) => navigate(v)}
                    onAskAgent={(prompt) => {
                      openCopilotWithPrompt(prompt)
                      navigate('agent')
                    }}
                    onOpenStudyDoc={(docId, nodeId) => openPersonalStudyTarget(docId, nodeId)}
                  />
                )}

                {isPersonalWorkbench && activeWorkspaceView === 'personal_study' && (
                  <PersonalStudyView
                    onManageRules={() => navigate('personal_rules')}
                    onNavigateTodo={() => navigate('personal_todo')}
                  />
                )}

                {isPersonalWorkbench && activeWorkspaceView === 'personal_todo' && (
                  <PersonalTodoView
                    desktopPermission={personalReminders.permission}
                    onRequestDesktopPermission={() => void personalReminders.requestDesktopPermission()}
                    onManageRules={() => navigate('personal_rules')}
                    onOpenStudyDoc={(docId, nodeId) => openPersonalStudyTarget(docId, nodeId)}
                  />
                )}

                {isPersonalWorkbench && activeWorkspaceView === 'personal_rules' && (
                  <PersonalRulesView />
                )}
                {(activeWorkspaceView === 'screening' || activeWorkspaceView === 'pipeline') && (
                  <CandidateWorkspace
                    key={activeWorkspaceView + '-' + viewEpoch}
                    searchInputRef={searchInputRef}
                    pipeline={activeWorkspaceView === 'pipeline'}
                    jobs={jobs}
                    archivedJobs={archivedJobs}
                    jobListTab={jobListTab}
                    onJobListTabChange={(nextTab) => {
                      if (overrideDirty) {
                        showToast('请先保存或放弃当前校准草稿。')
                        return
                      }
                      setJobListTab(nextTab)
                    }}
                    job={viewingJob}
                    people={candidates}
                    funnel={funnel}
                    quarantined={quarantined}
                    loading={feedIsLoading}
                    error={feedIsError ? feedErrorMessage ?? '候选人加载失败。' : null}
                    archivingJobId={archivingJobId}
                    onRetry={() => {
                      void jobsQuery.refetch()
                      if (isViewingArchived) void archivedJobsQuery.refetch()
                      if (viewingJobId) void feedQuery.refetch()
                    }}
                    onUpload={() => fileInputRef.current?.click()}
                    onRules={() => setRulesViewOpen(true)}
                    onSelectJob={(jobId) => {
                      if (isViewingArchived) {
                        if (overrideDirty) {
                          showToast('请先保存或放弃当前校准草稿。')
                          return
                        }
                        setSelectedArchivedJobId(jobId)
                      } else {
                        navigate(activeWorkspaceView, jobId)
                      }
                    }}
                    onCreateJob={openCreateJobFlow}
                    onEditJob={(targetJob) => openEditJobFlow(targetJob)}
                    onArchiveJob={(targetJob) => void handleArchiveJob(targetJob.id, targetJob.title)}
                    onRestoreJob={(targetJob) => void handleRestoreJob(targetJob.id, targetJob.title)}
                    onDeleteArchivedJob={(targetJob) => void handleDeleteArchivedJob(targetJob.id, targetJob.title)}
                    onEmail={(mode, people) => {
                      if (viewingJobId) {
                        setMail({
                          epoch: viewEpoch,
                          mode,
                          jobId: viewingJobId,
                          ids: people.map((person) => person.id),
                        })
                      }
                    }}
                  />
                )}

                {activeWorkspaceView === 'talent_pool' && canViewTalentPool && (
                  <section className="page">
                    <div className="business-view">
                      <TalentPoolView jobs={jobs} onRevived={refreshFeedAndDetail} />
                    </div>
                  </section>
                )}

                {activeWorkspaceView === 'offers' && canViewOffers && (
                  <section className="page">
                    <div className="business-view">
                      <OfferAndOutboxView jobs={jobs} onOfferChanged={refreshFeedAndDetail} />
                    </div>
                  </section>
                )}

                {activeWorkspaceView === 'knowledge' && canViewKnowledge && (
                  <KnowledgeAndMemoryView onRequestAdminLogin={() => setAuthOpen(true)} />
                )}

                {activeWorkspaceView === 'governance' && canViewGovernance && (
                  <section className="page">
                    <div className="business-view">
                      <GovernanceAndEvalView />
                    </div>
                  </section>
                )}

                {activeWorkspaceView === 'users' && isSysAdmin && (
                  <section className="page">
                    <header className="page-head">
                      <h1>账号与权限管理</h1>
                    </header>
                    <div className="business-view">
                      <UserManagementView />
                    </div>
                  </section>
                )}
              </div>
            )}
          </main>

          {isHiringWorkbench && activeWorkspaceView === 'agent' && (
            <ContextInspectorPane
              open={inspectorOpen}
              hr={hr}
              activeJob={activeJob}
              candidates={candidates}
              funnel={funnel}
              loading={feedIsLoading}
              onClose={() => setInspectorOpen(false)}
              onOpenFullView={() => navigate('screening')}
              onOpenRules={() => {
                if (activeJob && canManageJobs) openEditJobFlow(activeJob)
                else setRulesViewOpen(true)
              }}
              onUpload={() => fileInputRef.current?.click()}
            />
          )}
        </div>
      </div>

      {/* 非模态筛选进度浮层（仅拥有招聘权限的角色挂载） */}
      {canAccessHiring && (
        <QueueIsland
          onBatchUpdated={refreshFeedAndDetail}
          onActiveCountChange={setQueueActiveCount}
        />
      )}

      <input
        type="file"
        ref={fileInputRef}
        hidden
        multiple
        accept=".pdf,.docx,.txt"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? [])
          event.target.value = ''
          void stageFiles(files, selectedJobId)
        }}
      />

      {/* 存在异常拦截文件时才展示上传确认框 */}
      <Dialog
        open={Boolean(upload && !authOpen)}
        onOpenChange={(open) => {
          if (!open && !uploading) {
            uploadSelection.current++
            setUpload(null)
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>核对待筛选简历</DialogTitle>
            <DialogDescription>部分文件未通过格式、大小或去重检查，其余有效文件可直接提交筛选。</DialogDescription>
          </DialogHeader>
          {upload && (
            <form
              className="grid gap-3"
              onSubmit={(event) => {
                event.preventDefault()
                void submitUpload()
              }}
            >
              <div className="grid gap-1.5 text-sm">
                <span className="text-[12.5px] font-medium text-[#3f3f46]">目标岗位</span>
                <Popover open={uploadJobPickerOpen} onOpenChange={setUploadJobPickerOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      disabled={uploading}
                      aria-label="选择目标岗位"
                      aria-expanded={uploadJobPickerOpen}
                      className="flex h-10 w-full items-center gap-2 rounded-xl border border-[#dcdde2] bg-white px-3 text-left text-[13px] font-medium text-[#18181b] transition-colors hover:border-[#c4c7cf] hover:bg-[#fafafa] disabled:opacity-50"
                    >
                      <JdIcon className="h-4 w-4 shrink-0 text-[#52525b]" />
                      <span className="min-w-0 flex-1 truncate">
                        {jobs.find((j) => j.id === upload.jobId)?.title ?? '选择目标岗位'}
                      </span>
                      <ChevronDown
                        size={14}
                        className={`shrink-0 text-[#71717a] transition-transform ${
                          uploadJobPickerOpen ? 'rotate-180' : ''
                        }`}
                        aria-hidden
                      />
                    </button>
                  </PopoverTrigger>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    sideOffset={6}
                    className="hj-floating-menu w-[var(--radix-popover-trigger-width)] rounded-2xl border border-[#e4e5e9] bg-white p-1.5 shadow-[0_12px_36px_-8px_rgba(15,23,42,0.14),0_2px_6px_rgba(15,23,42,0.05)]"
                  >
                    <div className="max-h-[220px] space-y-0.5 overflow-y-auto">
                      {jobs.map((job) => {
                        const isSel = job.id === upload.jobId
                        return (
                          <button
                            key={job.id}
                            type="button"
                            onClick={() => {
                              setUpload({ ...upload, jobId: job.id })
                              setUploadJobPickerOpen(false)
                            }}
                            className={`flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors ${
                              isSel ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                            }`}
                          >
                            <JdIcon className="mt-0.5 h-4 w-4 shrink-0 text-[#52525b]" />
                            <span className="min-w-0 flex-1">
                              <span
                                className={`block truncate text-[13px] leading-tight text-[#18181b] ${
                                  isSel ? 'font-semibold' : 'font-medium'
                                }`}
                              >
                                {job.title}
                              </span>
                            </span>
                            {isSel && (
                              <Check size={14} className="mt-0.5 shrink-0 text-[#18181b]" aria-hidden />
                            )}
                          </button>
                        )
                      })}
                    </div>
                  </PopoverContent>
                </Popover>
              </div>
              <p role="status" className="text-xs text-[#3f3f46]">
                {upload.check
                  ? `有效简历 ${upload.check.validFiles.length} 份`
                  : upload.error
                    ? ''
                    : `正在预检 ${upload.count} 份文件…`}
              </p>
              {upload.check && upload.check.validFiles.length > 0 && (
                <ul className="max-h-44 overflow-auto rounded-md border border-border-subtle text-xs">
                  {upload.check.validFiles.map(({ file, sha256 }, index) => (
                    <li
                      className="break-all border-b border-border-subtle px-3 py-2 last:border-b-0"
                      key={sha256 || index}
                    >
                      {file.name}
                    </li>
                  ))}
                </ul>
              )}
              {upload.check && upload.check.rejectedReasons.length > 0 && (
                <div role="status" className="rounded-lg border border-[#fde68a] bg-[#fffbeb] p-2.5 text-xs text-[#92400e]">
                  <ul className="max-h-28 space-y-1 overflow-auto">
                    {upload.check.rejectedReasons.map((reason, index) => (
                      <li key={index}>{reason}</li>
                    ))}
                  </ul>
                </div>
              )}
              {upload.error && (
                <p role="alert" className="text-xs text-danger-fg">
                  {upload.error}
                </p>
              )}
              <button
                type="submit"
                className="rounded-lg bg-[#18181b] px-4 py-2 text-sm font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                disabled={!upload.check?.validFiles.length || uploading}
              >
                {uploading ? '正在提交…' : `继续筛选 ${upload.check?.validFiles.length ?? 0} 份有效简历`}
              </button>
            </form>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={authOpen} onOpenChange={setAuthOpen}>
        <DialogContent className="max-h-[85vh] max-w-[440px] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>当前账号信息</DialogTitle>
            <DialogDescription>
              {currentUser?.displayName || currentUser?.username} · {roleLabel}
              {currentUser?.department ? `（${currentUser.department}）` : ''}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2.5">
            <div className="rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-3.5 py-2.5 text-xs leading-relaxed text-[#52525b]">
              {!canAccessHiring
                ? '当前角色（普通成员）可使用「智能工作」默认工作台、文档表格分析与企业知识库；如需开通「智筛 · 简历筛选工作台」，请联系系统管理员调整角色。'
                : canManageJobs
                  ? '当前账号已开通「智能工作」与「智筛 · 简历筛选工作台」，拥有岗位配置、简历筛选与通知发信权限；简历送入外部大模型前均已自动脱敏。'
                  : `当前角色（${roleLabel}）已开通「智能工作」与「智筛 · 简历筛选工作台」，可查看已分配岗位与候选人实名简历；简历送入外部大模型前均已自动脱敏。`}
            </div>

            <DingTalkAccountCard
              authCtx={dingtalkAuthCtx}
              active={authOpen}
              onNotify={showToast}
            />

            {activeWorkbench !== 'general' && (
              <div className="grid gap-1.5">
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-xl border border-[#e4e5e9] bg-white px-3.5 py-2 text-left text-xs font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                  onClick={() => {
                    setAuthOpen(false)
                    handleSwitchWorkbench('general', { targetView: 'knowledge' })
                  }}
                >
                  <BookOpen size={14} className="text-[#52525b]" aria-hidden />
                  <span>前往平台知识库与办公习惯</span>
                </button>
                {isSysAdmin && (
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 rounded-xl border border-[#e4e5e9] bg-white px-3.5 py-2 text-left text-xs font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                    onClick={() => {
                      setAuthOpen(false)
                      handleSwitchWorkbench('general', { targetView: 'users' })
                    }}
                  >
                    <UserCog size={14} className="text-[#52525b]" aria-hidden />
                    <span>前往平台账号与权限管理</span>
                  </button>
                )}
                {canViewGovernance && (
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 rounded-xl border border-[#e4e5e9] bg-white px-3.5 py-2 text-left text-xs font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                    onClick={() => {
                      setAuthOpen(false)
                      handleSwitchWorkbench('general', { targetView: 'governance' })
                    }}
                  >
                    <Shield size={14} className="text-[#52525b]" aria-hidden />
                    <span>前往平台安全与合规中心</span>
                  </button>
                )}
              </div>
            )}

            <a
              href="/landing"
              className="flex w-full items-center justify-between rounded-xl border border-[#e4e5e9] bg-white px-3.5 py-2 text-xs font-medium text-[#3f3f46] hover:bg-[#f4f4f5] hover:text-[#18181b]"
            >
              <span>查看智筛 HireJudge 产品介绍页</span>
              <ExternalLink size={13} className="text-[#71717a]" aria-hidden />
            </a>

            <button
              type="button"
              className="flex w-full items-center gap-2 rounded-xl border border-[#fecaca] bg-[#fef2f2] px-3.5 py-2.5 text-left text-xs font-medium text-[#b91c1c] hover:bg-[#fee2e2]"
              onClick={() => {
                if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。')
                setAuthOpen(false)
                logoutSession(queryClient)
              }}
            >
              <LogOut size={14} aria-hidden />
              <span>退出当前账号登录</span>
            </button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 「+ 更多工作台」目录弹窗 */}
      <WorkbenchCatalogDialog
        open={catalogOpen}
        onOpenChange={setCatalogOpen}
        catalog={
          workbenchesQuery.data?.catalog ??
          (['general', 'hiring', 'grj'] as WorkbenchId[]).map((id) => ({
            ...WORKBENCH_REGISTRY[id],
            icon: id === 'general' ? 'sparkles' : id === 'grj' ? 'compass' : 'briefcase',
            accessible: canRoleAccessWorkbench(systemRole, id),
            pinned: pinnedWorkbenches.includes(id),
          }))
        }
        upcoming={workbenchesQuery.data?.upcoming ?? []}
        activeWorkbench={activeWorkbench}
        pinnedWorkbenches={pinnedWorkbenches}
        busy={workbenchBusy}
        onOpenWorkbench={(id) => handleSwitchWorkbench(id)}
        onPinAndOpen={(id) => handleSwitchWorkbench(id)}
        onUnpinWorkbench={handleUnpinWorkbench}
        onRequestExclusiveAccess={(id) => setExclusiveAuthTarget(id)}
      />

      {/* 专属工作台（高瑞杰的工作台）非授权账号就地身份验证与切号弹窗 */}
      <ExclusiveWorkbenchAuthDialog
        open={Boolean(exclusiveAuthTarget)}
        targetWorkbench={exclusiveAuthTarget}
        onOpenChange={(open) => {
          if (!open) setExclusiveAuthTarget(null)
        }}
        onAuthenticatedEnter={(wbId) => {
          setActiveWorkbench(wbId)
          setRecent(null)
          setThreadRequest(null)
          setInspectorOpen(false)
          setNavOpen(false)
        }}
      />

      {/* 面试官/审批主管只读查看岗位标准弹窗（替代冗余 JdWeightSidebar） */}
      <Dialog open={rulesViewOpen} onOpenChange={setRulesViewOpen}>
        <DialogContent className="max-w-[min(92vw,540px)]">
          <DialogHeader>
            <DialogTitle>{viewingJob?.title ?? '岗位评估标准'}</DialogTitle>
            <DialogDescription>
              {viewingJob?.department || '综合业务部'} · 当前岗位的筛选权重与任职门槛
            </DialogDescription>
          </DialogHeader>
          {viewingJob && (
            <div className="space-y-3.5 text-xs text-[#3f3f46]">
              <div className="grid grid-cols-4 gap-2">
                {(['skill', 'project', 'experience', 'education'] as const).map((k) => (
                  <div key={k} className="rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-2.5 py-2 text-center">
                    <div className="text-[11px] text-[#71717a]">{DIMENSION_LABELS[k]}</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-[#18181b]">
                      {Math.round(viewingJob.weights[k])}%
                    </div>
                  </div>
                ))}
              </div>
              {viewingJob.capabilities.length > 0 && (
                <div>
                  <div className="mb-1.5 font-medium text-[#18181b]">核心考察能力</div>
                  <div className="flex flex-wrap gap-1.5">
                    {viewingJob.capabilities.map((cap) => (
                      <span key={cap} className="rounded-md border border-[#e4e5e9] bg-[#fafafa] px-2 py-0.5">
                        {cap}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {viewingJob.hardGatesSummary && (
                <div>
                  <div className="mb-1 font-medium text-[#18181b]">硬门槛条件</div>
                  <p className="leading-relaxed text-[#52525b]">{viewingJob.hardGatesSummary}</p>
                </div>
              )}
              {viewingJob.description && (
                <div>
                  <div className="mb-1 font-medium text-[#18181b]">岗位职责与要求</div>
                  <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-3 font-sans leading-relaxed text-[#3f3f46]">
                    {viewingJob.description}
                  </pre>
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      {mail?.epoch === viewEpoch && hr && (
        <BatchEmailDialog
          open
          mode={mail.mode}
          jobId={mail.jobId}
          jobTitle={activeJob?.title ?? ''}
          defaultNote={mail.defaultNote}
          defaultRejectStage={mail.defaultRejectStage}
          selectedCandidates={
            mail.jobId === selectedJobId
              ? candidates.filter((person) => mail.ids.includes(person.id))
              : []
          }
          onOpenChange={(open) => {
            if (!open) setMail(null)
          }}
          onCompleted={refreshFeedAndDetail}
        />
      )}

      {/* 双栏证据核验抽屉（仅招聘工作台） */}
      {isHiringWorkbench && (
        <VerifyDrawer
          jobId={viewingJobId}
          jobTitle={viewingJob?.title ?? ''}
          candidateDetail={detailQuery.data}
          isLoading={detailQuery.isLoading}
          isError={detailQuery.isError}
          errorMessage={(detailQuery.error as Error | undefined)?.message ?? null}
          candidateOrder={candidateOrder}
          presetTierRequest={presetTierRequest}
          externalCloseSeq={externalCloseSeq}
          onRetryDetail={() => void detailQuery.refetch()}
          onOverrideSuccess={refreshFeedAndDetail}
        />
      )}

      {/* 新建/编辑招聘岗位与评估规则（仅招聘管理角色挂载） */}
      {canAccessHiring && <JobCreateDialog hasAnyOverrides={hasAnyOverrides} />}
    </div>
  )
}
