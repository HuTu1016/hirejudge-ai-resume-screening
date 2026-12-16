import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  deleteArchivedJob,
  fetchAuthMe,
  fetchCandidateDetail,
  fetchCandidateFeed,
  fetchExecutionMode,
  fetchJobs,
  recalculateJobWeights,
  setExecutionMode,
  updateJobStatus,
  uploadResumeBatch,
} from '@/api/hirejudge'
import { getMemoryAdminToken } from '@/api/auth-token'
import { useWorkbenchStore, type WorkspaceView } from '@/stores/workbench-store'
import {
  Archive,
  BookOpen,
  Check,
  ChevronDown,
  Clock,
  Columns2,
  Eye,
  EyeOff,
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
  SquarePen,
  Trash2,
  UserCog,
  Users,
} from 'lucide-react'
import { useWorkbenchHotkeys } from '@/hooks/use-workbench-hotkeys'
import type { DimensionWeights, JobProfile, RecommendationTier, SystemRole } from '@/types/hirejudge'
import { JdWeightSidebar } from '@/components/workbench/JdWeightSidebar'
import { CandidateWorkspace } from '@/components/workbench/CandidateWorkspace'
import { QueueIsland } from '@/components/workbench/QueueIsland'
import { VerifyDrawer } from '@/components/workbench/VerifyDrawer'
import { JobCreateDialog } from '@/components/workbench/JobCreateDialog'
import { CopilotPanel } from '@/components/workbench/CopilotPanel'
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

/** 图4：招聘岗位专属 JD 图标（替代原文件夹图标）。 */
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

const SYSTEM_ROLE_LABEL: Record<SystemRole, string> = {
  admin: '系统管理员',
  hr: '招聘 HR',
  interviewer: '业务面试官',
  approver: '审批主管',
}

/**
 * 统一认证外壳（方案 B）：
 * - /workbench 与 /login 均必须持有有效 JWT 会话才可进入工作台，杜绝未登录浏览内部岗位、候选人或企业制度；
 * - 刷新页面自动校验 sessionStorage 令牌无感恢复登录态，登出或关闭标签页自动清理。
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
    void fetchAuthMe({ roleMode: 'hr_admin', viewEpoch: 1 })
      .then((me) => {
        if (cancelled) return
        if (me.authenticated && me.systemRole && me.username) {
          setAuthenticatedSession(token, {
            id: me.userId ?? '',
            username: me.username,
            displayName: me.displayName ?? me.username,
            department: me.department ?? '',
            systemRole: me.systemRole,
            blindView: Boolean(me.blindView),
          })
          if (window.location.pathname.startsWith('/login')) {
            window.history.replaceState(null, '', '/workbench')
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
            className="pointer-events-none fixed bottom-6 left-1/2 z-[60] -translate-x-1/2 px-4"
          >
            <div className="glass-dock dock-motion rounded-full px-5 py-2.5 text-xs font-medium text-ink-primary">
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
 * 招聘工作区主壳体（Codex 极简桌面工作台布局 + 四角色 RBAC 视图隔离）：
 * 统一组织左侧图标条、可折叠上下文侧栏、极简顶栏、多智能体主区与右侧岗位检视分栏。
 */
function WorkbenchShell() {
  const queryClient = useQueryClient()
  const {
    role,
    systemRole,
    currentUser,
    blindView,
    viewEpoch,
    executionMode,
    turboExpiresAt,
    activeWorkspaceView,
    offerCenterTab,
    activeJobId,
    activeCandidateId,
    activeEvidenceIndex,
    islandOpen,
    jobCreateDialogOpen,
    batchEmailDraftRequest,
    overrideDirty,
    toastMessage,
    setActiveJobId,
    openDrawer,
    setActiveEvidenceIndex,
    toggleIsland,
    showToast,
    addBatchId,
    clearBatchEmailDraftRequest,
    setActiveWorkspaceView,
    setOfferCenterTab,
    setJobCreateDialogOpen,
    openJobEditDialog,
    setExecutionModeState,
    toggleBlindView,
    logoutSession,
  } = useWorkbenchStore()

  const isSysAdmin = systemRole === 'admin'
  const canManageJobs = systemRole === 'admin' || systemRole === 'hr'
  const canViewOffers = systemRole === 'admin' || systemRole === 'hr' || systemRole === 'approver'
  const canViewTalentPool = systemRole === 'admin' || systemRole === 'hr'
  const canViewGovernance = systemRole === 'admin'
  const roleLabel = systemRole ? SYSTEM_ROLE_LABEL[systemRole] : '访客'

  const searchInputRef = React.useRef<HTMLInputElement>(null)
  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const [navOpen, setNavOpen] = React.useState(false)
  const [iconRailExpanded, setIconRailExpanded] = React.useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false)
  const [sidebarSearchOpen, setSidebarSearchOpen] = React.useState(false)
  const [sidebarKeyword, setSidebarKeyword] = React.useState('')
  const [inspectorOpen, setInspectorOpen] = React.useState(false)
  const [authOpen, setAuthOpen] = React.useState(false)
  const [switchingMode, setSwitchingMode] = React.useState(false)
  const [nowSec, setNowSec] = React.useState(() => Math.floor(Date.now() / 1000))
  const [rulesOpen, setRulesOpen] = React.useState(false)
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
  const [moreMenuOpen, setMoreMenuOpen] = React.useState(false)
  const [moreTipOpen, setMoreTipOpen] = React.useState(false)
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
  const [isRecalculating, setIsRecalculating] = React.useState(false)
  const [presetTierRequest, setPresetTierRequest] = React.useState<{
    tier: RecommendationTier
    score: number
    seq: number
  } | null>(null)
  const [externalCloseSeq, setExternalCloseSeq] = React.useState(0)

  // 工作区统一使用浅色纸面主题。
  React.useEffect(() => {
    document.documentElement.classList.remove('dark')
    document.documentElement.setAttribute('data-theme', 'light')
    document.getElementById('theme-color-meta')?.setAttribute('content', '#ffffff')
  }, [])

  // 1. 拉取在招与已归档岗位列表
  const jobsQuery = useQuery({
    queryKey: ['jobs', 'active', role, viewEpoch],
    queryFn: ({ signal }) => fetchJobs({ signal, roleMode: role, viewEpoch }, 'active'),
  })

  const archivedJobsQuery = useQuery({
    queryKey: ['jobs', 'archived', role, viewEpoch],
    enabled: activeWorkspaceView === 'screening' && canManageJobs,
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

  // 2. 拉取当前展示岗位的聚合看板
  const feedQuery = useQuery({
    queryKey: ['candidateFeed', viewingJobId, role, viewEpoch],
    enabled: Boolean(viewingJobId),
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

  // 离开页面前的未提交校准草稿护栏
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
    enabled: Boolean(viewingJobId && activeCandidateId),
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

  // 注册全局快捷键
  useWorkbenchHotkeys({
    role,
    drawerOpen: Boolean(activeCandidateId),
    islandOpen,
    dialogOpen: jobCreateDialogOpen || Boolean(upload || authOpen || rulesOpen || mail),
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

  const handleRecalculateWeights = async (
    weights: DimensionWeights,
    preserveOverrides: boolean
  ) => {
    if (!selectedJobId || role !== 'hr_admin') return
    setIsRecalculating(true)
    try {
      await recalculateJobWeights(
        selectedJobId,
        { weights, preserveOverrides },
        { roleMode: role, viewEpoch }
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['jobs'] }),
        queryClient.invalidateQueries({
          queryKey: ['candidateFeed', selectedJobId],
        }),
      ])
      showToast('四维评估权重已生效，候选人排名已按新规则重算')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '权重重算请求失败')
    } finally {
      setIsRecalculating(false)
    }
  }

  const refreshFeedAndDetail = React.useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    void queryClient.invalidateQueries({ queryKey: ['candidateFeed'] })
    void queryClient.invalidateQueries({ queryKey: ['candidateDetail'] })
  }, [queryClient])

  React.useEffect(() => {
    if (!hr) return
    let cancelled = false
    void fetchExecutionMode({ roleMode: role, viewEpoch })
      .then((snap) => {
        if (!cancelled) setExecutionModeState(snap.mode, snap.expiresAt)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [hr, role, viewEpoch, setExecutionModeState])

  React.useEffect(() => {
    if (!hr || executionMode !== 'turbo') return
    const timer = window.setInterval(() => {
      const cur = Math.floor(Date.now() / 1000)
      setNowSec(cur)
      if (turboExpiresAt && cur >= turboExpiresAt) {
        setExecutionModeState('review', null)
        showToast('自动执行模式已满 30 分钟，已自动切回审批模式')
      }
    }, 10_000)
    return () => window.clearInterval(timer)
  }, [hr, executionMode, turboExpiresAt, setExecutionModeState, showToast])

  async function applyExecutionMode(nextMode: 'review' | 'turbo') {
    if (!hr || switchingMode) return
    setSwitchingMode(true)
    try {
      const snap = await setExecutionMode(nextMode, selectedJobId, { roleMode: role, viewEpoch })
      setNowSec(Math.floor(Date.now() / 1000))
      setExecutionModeState(snap.mode, snap.expiresAt)
      showToast(snap.mode === 'turbo' ? '已切换为自动执行模式（30 分钟有效）' : '已切回「帮我批准」审批模式')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换执行模式失败')
    } finally {
      setSwitchingMode(false)
    }
  }

  const turboRemainingMin =
    executionMode === 'turbo' && turboExpiresAt
      ? Math.max(1, Math.ceil((turboExpiresAt - nowSec) / 60))
      : null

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
    })
    clearBatchEmailDraftRequest()
  }, [batchEmailDraftRequest, hr, selectedJobId, viewEpoch, clearBatchEmailDraftRequest])

  React.useLayoutEffect(() => {
    if (!hr) {
      uploadSelection.current++
      setUpload(null)
      setMail(null)
      setRulesOpen(false)
    }
  }, [viewEpoch, hr])

  /** 离开当前区域前保护候选人校准草稿。 */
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
    if (hr) {
      setJobCreateDialogOpen(true)
    } else if (canManageJobs && blindView) {
      setAuthOpen(true)
      showToast('当前处于投屏盲筛视图，请先关闭盲筛开关后再新建岗位')
    } else {
      showToast('当前角色无权新建岗位（仅招聘 HR 或系统管理员可操作）')
    }
  }

  function openEditJobFlow(job: JobProfile) {
    if (hr) {
      openJobEditDialog(job)
    } else if (canManageJobs && blindView) {
      setAuthOpen(true)
      showToast('当前处于投屏盲筛视图，请先关闭盲筛开关后再编辑岗位')
    } else {
      showToast('当前角色无权编辑岗位（仅招聘 HR 或系统管理员可操作）')
    }
  }

  async function handleArchiveJob(jobId: string, title: string) {
    if (!hr || archivingJobId) return
    setArchivingJobId(jobId)
    try {
      await updateJobStatus(jobId, 'archived', { roleMode: role, viewEpoch })
      showToast(`已归档岗位「${title}」，可在左侧「已归档」中恢复或彻底删除`)
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
      if (activeJobId === jobId) {
        const nextJob = jobs.find((j) => j.id !== jobId) ?? null
        setActiveJobId(nextJob?.id ?? null)
      }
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

  /** 校验批量文件并展示目标岗位，确认前保持文件本地。 */
  async function stageFiles(files: File[], jobId: string | null) {
    if (!files.length || uploadLock.current) return
    if (!jobs.length) return showToast('请先选择或新建一个招聘岗位。')
    if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。')
    const selection = ++uploadSelection.current
    setUpload({ count: files.length, jobId: jobId ?? selectedJobId ?? jobs[0].id })
    try {
      const check = await precheckResumeBatch(files)
      if (uploadSelection.current === selection) {
        setUpload((current) => current && { ...current, check })
      }
    } catch (error) {
      if (uploadSelection.current === selection) {
        setUpload(
          (current) =>
            current && {
              ...current,
              error: error instanceof Error ? error.message : '无法读取所选文件。',
            }
        )
      }
    }
  }

  /** 经 HR 认证后把已校验文件提交到正式批次。 */
  async function submitUpload() {
    if (!hr) {
      setAuthOpen(true)
      return
    }
    if (!upload?.check?.validFiles.length || uploadLock.current) return
    const body = new FormData()
    for (const { file } of upload.check.validFiles) body.append('files', file, file.name)
    uploadLock.current = true
    setUploading(true)
    try {
      const result = await uploadResumeBatch(upload.jobId, body, { roleMode: role, viewEpoch })
      addBatchId(result.batchId)
      if (useWorkbenchStore.getState().viewEpoch !== viewEpoch) return
      setUpload(null)
      setActiveJobId(upload.jobId)
      navigate('queue')
      showToast('已提交 ' + upload.check.validFiles.length + ' 份简历。')
    } catch (error) {
      if (useWorkbenchStore.getState().viewEpoch === viewEpoch) {
        setUpload(
          (current) =>
            current && {
              ...current,
              error: error instanceof Error ? error.message : '简历提交失败。',
            }
        )
      }
    } finally {
      uploadLock.current = false
      setUploading(false)
    }
  }

  const primaryMenu = [
    { view: 'agent' as const, title: '招聘智能体', icon: MessageSquare, visible: true },
    { view: 'screening' as const, title: '岗位与候选人', icon: FileText, visible: true },
    { view: 'pipeline' as const, title: '招聘进度', icon: Columns2, visible: true },
    {
      view: 'offers' as const,
      title: systemRole === 'approver' ? 'Offer 审批' : 'Offer 与发件箱',
      icon: Inbox,
      visible: canViewOffers,
    },
    { view: 'knowledge' as const, title: '知识库与记忆', icon: BookOpen, visible: true },
  ].filter((item) => item.visible)

  const moreMenu = [
    {
      view: 'users' as const,
      title: '账号与权限',
      desc: '四角色账号增删、启停与密码重置',
      icon: UserCog,
      visible: isSysAdmin,
    },
    {
      view: 'talent_pool' as const,
      title: '人才库',
      desc: '候选人沉淀与跨岗向量复捞',
      icon: Archive,
      visible: canViewTalentPool,
    },
    {
      view: 'governance' as const,
      title: '安全与评测',
      desc: '隐私脱敏规则、审计与门控评测',
      icon: Shield,
      visible: canViewGovernance,
    },
  ].filter((item) => item.visible)

  const menu = [...primaryMenu, ...moreMenu]
  const isMoreActive = moreMenu.some((item) => item.view === activeWorkspaceView)

  const sectionName =
    activeWorkspaceView === 'queue'
      ? '上传队列'
      : activeWorkspaceView === 'offers' && offerCenterTab === 'offers'
        ? 'Offer 审批'
        : activeWorkspaceView === 'offers' && offerCenterTab === 'outbox'
          ? '发件箱'
          : menu.find((item) => item.view === activeWorkspaceView)?.title ?? '招聘智能体'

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

      {/* Region 1: 可展开最左导航条（图7：默认收起，展开/收起按钮位于 Logo 上方，移除左下角收起导航） */}
      <aside
        className={iconRailExpanded ? 'icon-rail is-expanded' : 'icon-rail'}
        aria-label="快捷功能导航"
      >
        <div className="icon-rail-top-toggle-wrap">
          <button
            type="button"
            className="icon-rail-toggle-btn"
            title={iconRailExpanded ? '收起左侧导航栏' : '展开左侧导航栏'}
            aria-label={iconRailExpanded ? '收起左侧导航栏' : '展开左侧导航栏'}
            aria-expanded={iconRailExpanded}
            onClick={() => setIconRailExpanded((v) => !v)}
          >
            {iconRailExpanded ? (
              <PanelLeftClose size={16} strokeWidth={1.75} aria-hidden />
            ) : (
              <PanelLeft size={16} strokeWidth={1.75} aria-hidden />
            )}
          </button>
        </div>

        <button
          type="button"
          className="icon-rail-home"
          title="HireJudge 首页 / 新聊天"
          aria-label="HireJudge 首页 / 新聊天"
          onClick={handleStartNewChat}
        >
          <span className="brand-mark" aria-hidden />
          {iconRailExpanded && <span className="icon-rail-brand-text">HireJudge</span>}
        </button>

        <nav className="icon-rail-nav" aria-label="工作区模块">
          {primaryMenu.map(({ view, title, icon: Icon }) => (
            <button
              key={view}
              type="button"
              className="icon-rail-btn"
              title={iconRailExpanded ? undefined : title}
              aria-label={title}
              aria-current={activeWorkspaceView === view ? 'page' : undefined}
              onClick={() => {
                navigate(view)
              }}
            >
              <Icon size={17} strokeWidth={1.75} className="shrink-0" aria-hidden />
              {iconRailExpanded && <span className="icon-rail-label">{title}</span>}
            </button>
          ))}

          {canManageJobs && (
            <button
              type="button"
              className="icon-rail-btn"
              title={iconRailExpanded ? undefined : '上传队列'}
              aria-label="上传队列"
              aria-current={activeWorkspaceView === 'queue' ? 'page' : undefined}
              onClick={() => navigate('queue')}
            >
              <Clock size={17} strokeWidth={1.75} className="shrink-0" aria-hidden />
              {iconRailExpanded && <span className="icon-rail-label">上传队列</span>}
              {canManageJobs && queueActiveCount > 0 && (
                <span className="icon-rail-badge" aria-label={`${queueActiveCount} 项待处理`}>
                  {queueActiveCount}
                </span>
              )}
            </button>
          )}
        </nav>

        <div className="icon-rail-foot">
          <Popover
            open={moreMenuOpen}
            onOpenChange={(open) => {
              setMoreMenuOpen(open)
              if (open) setMoreTipOpen(false)
            }}
          >
            <Tooltip
              open={!iconRailExpanded && !moreMenuOpen && moreTipOpen}
              onOpenChange={setMoreTipOpen}
            >
              <TooltipTrigger asChild>
                <PopoverTrigger asChild>
                  <button
                    type="button"
                    className={
                      moreMenuOpen || isMoreActive
                        ? 'icon-rail-btn is-more-active'
                        : 'icon-rail-btn'
                    }
                    aria-label="更多"
                    aria-haspopup="menu"
                    aria-expanded={moreMenuOpen}
                    aria-current={isMoreActive ? 'page' : undefined}
                  >
                    <MoreHorizontal size={17} strokeWidth={1.75} className="shrink-0" aria-hidden />
                    {iconRailExpanded && <span className="icon-rail-label">更多</span>}
                  </button>
                </PopoverTrigger>
              </TooltipTrigger>
              <TooltipContent
                side="right"
                sideOffset={8}
                className="rounded-full border-0 bg-[#18181b] px-2.5 py-1 text-[11.5px] font-medium text-white shadow-[0_4px_12px_rgba(0,0,0,0.16)]"
              >
                更多
              </TooltipContent>
            </Tooltip>
            <PopoverContent
              side="right"
              align="end"
              sideOffset={10}
              className="hj-floating-menu w-[244px] rounded-2xl border border-[#e4e5e9] bg-white p-1.5 shadow-[0_12px_36px_-8px_rgba(15,23,42,0.14),0_2px_6px_rgba(15,23,42,0.05)]"
            >
              <div className="px-2.5 pb-1 pt-1 text-[11px] font-medium text-[#71717a]">
                更多功能
              </div>
              <div
                role="menu"
                aria-label="更多功能"
                className="space-y-0.5"
                onKeyDown={(e) => {
                  const items = Array.from(
                    e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')
                  )
                  const idx = items.indexOf(document.activeElement as HTMLButtonElement)
                  if (!items.length) return
                  if (e.key === 'ArrowDown') {
                    e.preventDefault()
                    items[(idx + 1) % items.length]?.focus()
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault()
                    items[(idx - 1 + items.length) % items.length]?.focus()
                  } else if (e.key === 'Home') {
                    e.preventDefault()
                    items[0]?.focus()
                  } else if (e.key === 'End') {
                    e.preventDefault()
                    items[items.length - 1]?.focus()
                  }
                }}
              >
                {moreMenu.map(({ view, title, desc, icon: Icon }) => {
                  const activeItem = activeWorkspaceView === view
                  return (
                    <button
                      key={view}
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setMoreMenuOpen(false)
                        navigate(view)
                      }}
                      className={`flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors ${
                        activeItem ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                      }`}
                    >
                      <span
                        className={`mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border ${
                          activeItem
                            ? 'border-[#d4d4d8] bg-white text-[#18181b]'
                            : 'border-[#eceef1] bg-[#fafafa] text-[#52525b]'
                        }`}
                        aria-hidden
                      >
                        <Icon size={15} strokeWidth={1.75} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13px] font-medium leading-tight text-[#18181b]">
                          {title}
                        </span>
                        <span className="mt-0.5 block text-[11.5px] leading-snug text-[#71717a]">
                          {desc}
                        </span>
                      </span>
                      {activeItem && (
                        <Check size={14} className="mt-1 shrink-0 text-[#18181b]" aria-hidden />
                      )}
                    </button>
                  )
                })}
                {moreMenu.length > 0 && <hr aria-hidden="true" className="my-1 border-[#f0f1f3]" />}
                <div className="px-2.5 py-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-[12.5px] font-medium text-[#18181b]">
                      {currentUser?.displayName || currentUser?.username}
                    </span>
                    <span className="shrink-0 rounded bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] font-medium text-[#52525b]">
                      {roleLabel}
                    </span>
                  </div>
                  {currentUser?.department && (
                    <div className="mt-0.5 truncate text-[11px] text-[#71717a]">
                      {currentUser.department}
                    </div>
                  )}
                </div>
                {canManageJobs && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMoreMenuOpen(false)
                      if (overrideDirty) {
                        showToast('请先保存或放弃当前校准草稿。')
                        return
                      }
                      toggleBlindView(queryClient)
                    }}
                    className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-[12px] text-[#3f3f46] transition-colors hover:bg-[#f4f4f5]"
                  >
                    {blindView ? (
                      <Eye size={14} className="shrink-0 text-[#52525b]" aria-hidden />
                    ) : (
                      <EyeOff size={14} className="shrink-0 text-[#52525b]" aria-hidden />
                    )}
                    <span className="min-w-0 flex-1 truncate">
                      {blindView ? '关闭投屏盲筛视图' : '开启投屏盲筛视图'}
                    </span>
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMoreMenuOpen(false)
                    if (overrideDirty) {
                      showToast('请先保存或放弃当前校准草稿。')
                      return
                    }
                    logoutSession(queryClient)
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-left text-[12px] text-[#b91c1c] transition-colors hover:bg-[#fef2f2]"
                >
                  <LogOut size={14} className="shrink-0" aria-hidden />
                  <span>退出登录</span>
                </button>
              </div>
            </PopoverContent>
          </Popover>
        </div>
      </aside>

      {/* Region 2: Codex 风格可折叠上下文侧栏 (246px) */}
      <aside
        id="hj-rail"
        className={`sidebar${sidebarCollapsed ? ' is-collapsed' : ''}${navOpen ? ' open' : ''}`}
        aria-label="岗位与会话导航"
      >
        <div className="sidebar-head">
          <button
            type="button"
            className="brand-trigger"
            onClick={handleStartNewChat}
            title="返回智能体首页"
          >
            <span>HireJudge</span>
          </button>
          <div className="sidebar-head-actions">
            <button
              type="button"
              className="icon-btn"
              title="收起侧边栏"
              aria-label="收起侧边栏"
              onClick={() => {
                setSidebarCollapsed(true)
                setNavOpen(false)
              }}
            >
              <PanelLeftClose size={15} aria-hidden />
            </button>
            <button
              type="button"
              className={sidebarSearchOpen ? 'icon-btn is-active' : 'icon-btn'}
              title="搜索岗位与会话"
              aria-label="搜索岗位与会话"
              aria-pressed={sidebarSearchOpen}
              onClick={() => {
                setSidebarSearchOpen((v) => !v)
                if (sidebarSearchOpen) setSidebarKeyword('')
              }}
            >
              <Search size={15} aria-hidden />
            </button>
          </div>
        </div>

        {sidebarSearchOpen && (
          <div className="sidebar-search">
            <input
              type="search"
              value={sidebarKeyword}
              onChange={(e) => setSidebarKeyword(e.target.value)}
              placeholder="过滤岗位或历史会话…"
              aria-label="过滤岗位或历史会话"
              autoFocus
            />
          </div>
        )}

        <div className="rail-scroll">
          <div className="rail-quick">
            <button type="button" className="nav-button" onClick={handleStartNewChat}>
              <SquarePen className="icon" aria-hidden />
              <span className="label">新聊天</span>
            </button>
            <button
              type="button"
              className="nav-button"
              aria-current={activeWorkspaceView === 'screening' ? 'page' : undefined}
              onClick={() => navigate('screening')}
            >
              <Users className="icon" aria-hidden />
              <span className="label">候选人看板</span>
              {funnel && funnel.totalCount > 0 && (
                <span className="nav-pill-count" aria-label={`当前岗位 ${funnel.totalCount} 位候选人`}>
                  {funnel.totalCount}
                </span>
              )}
            </button>
            <button
              type="button"
              className="nav-button"
              aria-current={activeWorkspaceView === 'knowledge' ? 'page' : undefined}
              onClick={() => navigate('knowledge')}
            >
              <BookOpen className="icon" aria-hidden />
              <span className="label">企业知识库</span>
            </button>
            {canManageJobs && queueActiveCount > 0 && (
              <button
                type="button"
                className="nav-button"
                aria-current={activeWorkspaceView === 'queue' ? 'page' : undefined}
                onClick={() => navigate('queue')}
              >
                <Clock className="icon" aria-hidden />
                <span className="label">上传队列</span>
                <span className="nav-pill-count">{queueActiveCount}</span>
              </button>
            )}
          </div>

          {/* 移动端菜单（桌面端由最左图标条承载） */}
          <nav className="rail-group mobile-nav-group" aria-label="工作区模块">
            <div className="rail-group-head">
              <span className="rail-label">工作区</span>
            </div>
            {menu.map(({ view, title, icon: Icon }) => (
              <button
                type="button"
                className="nav-button"
                key={view}
                aria-current={activeWorkspaceView === view ? 'page' : undefined}
                onClick={() => {
                  navigate(view)
                }}
              >
                <Icon className="icon" aria-hidden />
                <span className="label">{title}</span>
              </button>
            ))}
            <button
              type="button"
              className="nav-button"
              aria-current={activeWorkspaceView === 'queue' ? 'page' : undefined}
              onClick={() => navigate('queue')}
            >
              <Clock className="icon" aria-hidden />
              <span className="label">上传队列</span>
            </button>
          </nav>

          {/* 最近会话（每条右侧三点下拉菜单：重命名 / 置顶 / 删除，持久化于 PostgreSQL） */}
          <div className="rail-group">
            <div className="rail-group-head">
              <span className="rail-label">最近</span>
              <button
                type="button"
                className="icon-btn"
                title="新建会话"
                aria-label="新建会话"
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
                        aria-label="重命名会话标题"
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
                                  aria-label={`更多会话操作 ${thread.title}`}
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
              <p className="rail-empty">{kw ? '无匹配会话' : '开始对话后显示'}</p>
            )}
          </div>
        </div>
      </aside>

      {/* Region 3 & 4: 主工作区 + 可折叠右侧上下文检视分栏 */}
      <div className="workspace">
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

            {sidebarCollapsed && (
              <button
                type="button"
                className="icon-btn"
                title="展开侧边栏"
                aria-label="展开侧边栏"
                onClick={() => setSidebarCollapsed(false)}
              >
                <PanelLeft size={16} aria-hidden />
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
                    aria-label="编辑当前会话名称"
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
                    title="点击重命名当前会话"
                    aria-label={`点击重命名会话：${activeThreadObj.title}`}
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
                          aria-label="查看、切换或新建招聘岗位"
                          aria-haspopup="listbox"
                          aria-expanded={topJobMenuOpen}
                        >
                          <JdIcon className="h-[14px] w-[14px] shrink-0 text-[#52525b]" />
                          <span className="top-job-switcher-label">
                            {activeJob ? activeJob.title : '暂无岗位 · 新建'}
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
                          <span>全部招聘岗位 JD（{jobs.length}）</span>
                          <button
                            type="button"
                            onClick={() => {
                              setTopJobMenuOpen(false)
                              navigate('screening')
                            }}
                            className="text-[11px] font-medium text-[#52525b] hover:text-[#18181b] hover:underline"
                          >
                            管理全部岗位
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
                                </div>
                              )
                            })
                          ) : (
                            <div className="px-2 py-4 text-center text-[12px] text-[#71717a]">
                              {jobs.length === 0 ? '暂无在招岗位，点击下方立即新建' : '未找到匹配的岗位'}
                            </div>
                          )}
                        </div>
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
                      </PopoverContent>
                    </Popover>
                  </>
                )}
              </div>
            ) : null}
          </div>

          <div className="top-right">
            <button
              type="button"
              className="role-button hide-when-rail-open"
              onClick={() => setAuthOpen(true)}
            >
              <span className={hr ? 'role-dot admin' : 'role-dot'} aria-hidden />
              <span>
                {currentUser?.displayName || roleLabel}
                {canManageJobs && blindView ? ' · 盲筛中' : ''}
              </span>
              <ChevronDown size={13} aria-hidden />
            </button>

            {activeWorkspaceView === 'agent' && (
              <button
                type="button"
                className={inspectorOpen ? 'icon-btn is-active' : 'icon-btn'}
                title={inspectorOpen ? '收起右侧岗位上下文栏' : '展开右侧岗位上下文栏'}
                aria-label={inspectorOpen ? '收起右侧岗位上下文栏' : '展开右侧岗位上下文栏'}
                aria-pressed={inspectorOpen}
                onClick={() => setInspectorOpen((v) => !v)}
              >
                <PanelRight size={16} aria-hidden />
              </button>
            )}
          </div>
        </header>

        <div className="workspace-split">
          <main id="hj-main" tabIndex={-1}>
            <CopilotPanel
              key={viewEpoch}
              visible={activeWorkspaceView === 'agent'}
              jobs={jobs}
              activeCandidateCode={detailQuery.data?.maskedName ?? null}
              newChat={newChat}
              requestedThread={threadRequest}
              deleteThreadRequest={deleteThreadRequest}
              pinThreadRequest={pinThreadRequest}
              renameThreadRequest={renameThreadRequest}
              onThreads={updateRecent}
              onUpload={(files, id) => void stageFiles(files, id)}
              onOfferAction={() => {
                if (navigate('offers')) setOfferCenterTab('offers')
              }}
              onDataMutated={refreshFeedAndDetail}
              executionMode={executionMode}
              turboRemainingMin={turboRemainingMin}
              switchingMode={switchingMode}
              onSelectExecutionMode={(mode) => void applyExecutionMode(mode)}
              onRequestAdminLogin={() => setAuthOpen(true)}
              onSelectJob={(id) => setActiveJobId(id)}
            />

            {activeWorkspaceView !== 'agent' && activeWorkspaceView !== 'queue' && (
              <div className={activeWorkspaceView === 'screening' ? 'page-scroll is-jobs-split' : 'page-scroll'}>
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
                    onRules={() => setRulesOpen(true)}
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
                    <header className="page-head">
                      <h1>人才库</h1>
                    </header>
                    <div className="business-view">
                      <TalentPoolView jobs={jobs} onRevived={refreshFeedAndDetail} />
                    </div>
                  </section>
                )}

                {activeWorkspaceView === 'offers' && canViewOffers && (
                  <section className="page">
                    <header className="page-head">
                      <h1>{sectionName}</h1>
                    </header>
                    <div className="business-view">
                      <OfferAndOutboxView onOfferChanged={refreshFeedAndDetail} />
                    </div>
                  </section>
                )}

                {activeWorkspaceView === 'knowledge' && (
                  <KnowledgeAndMemoryView onRequestAdminLogin={() => setAuthOpen(true)} />
                )}

                {activeWorkspaceView === 'governance' && canViewGovernance && (
                  <section className="page">
                    <header className="page-head">
                      <h1>安全与评测</h1>
                    </header>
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

            {/* QueueIsland 保持常驻挂载以实时同步上传队列计数，非队列视图下隐藏 */}
            <div className="page-scroll" hidden={activeWorkspaceView !== 'queue'}>
              <section className="page queue-page">
                <header className="page-head">
                  <div>
                    <p className="kicker">工作台</p>
                    <h1>上传队列</h1>
                    <p>查看每份简历的解析、脱敏和评分进度。</p>
                  </div>
                  {hr && (
                    <button
                      type="button"
                      className="button primary"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      上传简历
                    </button>
                  )}
                </header>
                <QueueIsland
                  embedded
                  onBatchUpdated={refreshFeedAndDetail}
                  onActiveCountChange={setQueueActiveCount}
                />
              </section>
            </div>
          </main>

          {activeWorkspaceView === 'agent' && (
            <ContextInspectorPane
              open={inspectorOpen}
              hr={hr}
              activeJob={activeJob}
              candidates={candidates}
              funnel={funnel}
              loading={feedIsLoading}
              onClose={() => setInspectorOpen(false)}
              onOpenFullView={() => navigate('screening')}
              onOpenRules={() => setRulesOpen(true)}
              onUpload={() => fileInputRef.current?.click()}
            />
          )}
        </div>
      </div>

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
            <DialogTitle>批量筛选简历</DialogTitle>
            <DialogDescription>确认目标岗位后提交简历。</DialogDescription>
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
                <span className="text-[12.5px] font-medium text-[#3f3f46]">目标岗位 JD</span>
                <Popover open={uploadJobPickerOpen} onOpenChange={setUploadJobPickerOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      disabled={uploading}
                      aria-label="选择目标岗位 JD"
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
                              {job.capabilities.length > 0 && (
                                <span className="mt-0.5 block truncate text-[11px] text-[#71717a]">
                                  {job.capabilities.slice(0, 3).join(' · ')}
                                </span>
                              )}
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
              <p role="status">
                {upload.check
                  ? '已选 ' + upload.check.validFiles.length + ' 份有效简历。'
                  : upload.error
                    ? ''
                    : '正在预检 ' + upload.count + ' 份简历…'}
              </p>
              {upload.check && (
                <ul className="max-h-52 overflow-auto rounded-md border border-border-subtle text-sm">
                  {upload.check.validFiles.map(({ file, sha256 }, index) => (
                    <li
                      className="break-all border-b border-border-subtle px-3 py-2 last:border-b-0"
                      key={sha256 || index}
                    >
                      {hr ? file.name : '简历 ' + (index + 1)}
                    </li>
                  ))}
                </ul>
              )}
              {upload.check && upload.check.rejectedReasons.length > 0 && (
                <div role="status" className="text-xs text-warning-fg">
                  {hr ? (
                    <ul className="max-h-24 overflow-auto">
                      {upload.check.rejectedReasons.map((reason, index) => (
                        <li key={index}>{reason}</li>
                      ))}
                    </ul>
                  ) : (
                    '部分文件未通过格式、大小或重复检查。'
                  )}
                </div>
              )}
              {upload.error && (
                <p role="alert" className="text-danger-fg">
                  {upload.error}
                </p>
              )}
              <button
                type="submit"
                className="rounded-lg bg-[#18181b] px-4 py-2 text-sm font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                disabled={!upload.check?.validFiles.length || uploading}
              >
                {uploading ? '正在提交…' : hr ? '开始筛选' : '登录 HR 后继续'}
              </button>
            </form>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={authOpen} onOpenChange={setAuthOpen}>
        <DialogContent className="max-w-[400px]">
          <DialogHeader>
            <DialogTitle>当前账号与视图控制</DialogTitle>
            <DialogDescription>
              {currentUser?.displayName || currentUser?.username} · {roleLabel}
              {currentUser?.department ? `（${currentUser.department}）` : ''}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2.5">
            {canManageJobs ? (
              <button
                type="button"
                className="flex w-full items-center justify-between rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-3.5 py-2.5 text-left text-xs text-[#18181b] hover:bg-[#f4f4f5]"
                onClick={() => {
                  if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。')
                  toggleBlindView(queryClient)
                  setAuthOpen(false)
                }}
              >
                <span className="flex items-center gap-2 font-medium">
                  {blindView ? <Eye size={14} aria-hidden /> : <EyeOff size={14} aria-hidden />}
                  <span>{blindView ? '关闭投屏盲筛视图（恢复解敏与编辑）' : '开启投屏盲筛视图（隐藏候选人实名）'}</span>
                </span>
              </button>
            ) : (
              <div className="rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-3.5 py-2.5 text-xs text-[#52525b]">
                当前角色（{roleLabel}）底层强制开启盲筛脱敏，仅可访问已分配岗位。
              </div>
            )}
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

      <Dialog open={rulesOpen} onOpenChange={setRulesOpen}>
        <DialogContent className="max-w-[min(94vw,600px)]">
          <DialogHeader>
            <DialogTitle>岗位筛选规则</DialogTitle>
          </DialogHeader>
          <div className="max-h-[72dvh] overflow-auto">
            <JdWeightSidebar
              embedded
              jobs={jobs}
              activeJob={activeJob}
              hasAnyOverrides={hasAnyOverrides}
              isRecalculating={isRecalculating}
              onSelectJob={setActiveJobId}
              onRecalculate={handleRecalculateWeights}
            />
          </div>
        </DialogContent>
      </Dialog>

      {mail?.epoch === viewEpoch && hr && (
        <BatchEmailDialog
          open
          mode={mail.mode}
          jobId={mail.jobId}
          jobTitle={activeJob?.title ?? ''}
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

      {/* 双栏证据核验抽屉 */}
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

      {/* 聚焦弹窗：新建/编辑招聘岗位与智能生成 JD */}
      <JobCreateDialog />

      {/* 极简悬浮 Toast 胶囊 */}
      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed bottom-6 left-1/2 z-[60] -translate-x-1/2 px-4"
        >
          <div className="glass-dock dock-motion rounded-full px-5 py-2.5 text-xs font-medium text-ink-primary">
            {toastMessage}
          </div>
        </div>
      )}
    </div>
  )
}
