import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  fetchCandidateDetail,
  fetchCandidateFeed,
  fetchExecutionMode,
  fetchJobs,
  recalculateJobWeights,
  setExecutionMode,
  uploadResumeBatch,
} from '@/api/hirejudge'
import { useWorkbenchStore, type WorkspaceView } from '@/stores/workbench-store'
import {
  Archive,
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronDown,
  Clock,
  Columns2,
  FileText,
  Inbox,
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
  Users,
} from 'lucide-react'
import { useWorkbenchHotkeys } from '@/hooks/use-workbench-hotkeys'
import type { DimensionWeights, RecommendationTier } from '@/types/hirejudge'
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
import { AdminLoginPopoverBody } from '@/components/workbench/AdminLoginPopoverBody'
import { BatchEmailDialog, type BatchEmailMode } from '@/components/workbench/BatchEmailDialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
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

/**
 * 招聘工作区根组件（Codex 极简桌面工作台布局）：
 * 统一组织左侧图标条、可折叠上下文侧栏、极简顶栏、多智能体主区与右侧岗位检视分栏。
 */
export default function App() {
  const queryClient = useQueryClient()
  const {
    role,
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
    setExecutionModeState,
    switchToBlindMode,
  } = useWorkbenchStore()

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
  const [jdMenuOpen, setJdMenuOpen] = React.useState(false)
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

  // 1. 拉取岗位列表
  const jobsQuery = useQuery({
    queryKey: ['jobs', role, viewEpoch],
    queryFn: ({ signal }) => fetchJobs({ signal, roleMode: role, viewEpoch }),
  })

  const jobs = jobsQuery.data ?? []

  React.useEffect(() => {
    if (jobs.length > 0 && (!activeJobId || !jobs.some((j) => j.id === activeJobId))) {
      setActiveJobId(jobs[0].id)
    }
  }, [jobs, activeJobId, setActiveJobId])

  const selectedJobId = activeJobId ?? jobs[0]?.id ?? null

  // 2. 拉取岗位聚合看板
  const feedQuery = useQuery({
    queryKey: ['candidateFeed', selectedJobId, role, viewEpoch],
    enabled: Boolean(selectedJobId),
    queryFn: ({ signal }) =>
      fetchCandidateFeed(selectedJobId!, { signal, roleMode: role, viewEpoch }),
  })

  const activeJob =
    feedQuery.data?.job ?? jobs.find((j) => j.id === selectedJobId) ?? null
  const candidates = feedQuery.data?.candidates ?? []
  const quarantined = feedQuery.data?.quarantined ?? []
  const funnel = feedQuery.data?.funnel ?? null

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
    queryKey: ['candidateDetail', activeCandidateId, selectedJobId, role, viewEpoch],
    enabled: Boolean(selectedJobId && activeCandidateId),
    meta: { sensitivity: role === 'hr_admin' ? 'admin_only' : 'blind' },
    queryFn: ({ signal }) =>
      fetchCandidateDetail(selectedJobId!, activeCandidateId!, {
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
        showToast('Turbo 模式已满 30 分钟，自动回落至审批模式')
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
      showToast(snap.mode === 'turbo' ? '已切换为自动执行（Turbo · 30 分钟有效）' : '已切回「帮我批准」审批模式')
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
    jobsQuery.isLoading || (Boolean(selectedJobId) && feedQuery.isLoading)
  const feedIsError = jobsQuery.isError || feedQuery.isError
  const feedErrorMessage =
    (jobsQuery.error as Error | undefined)?.message ??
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

  function handleSelectSidebarJob(jobId: string) {
    if (overrideDirty) {
      showToast('请先保存或放弃当前校准草稿。')
      return
    }
    if (activeJobId !== jobId) setActiveJobId(jobId)
    if (activeWorkspaceView === 'agent' || activeWorkspaceView === 'screening' || activeWorkspaceView === 'pipeline') {
      setNavOpen(false)
      return
    }
    setActiveWorkspaceView('screening')
    setNavOpen(false)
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

  const menu = [
    { view: 'agent', title: '招聘智能体', icon: MessageSquare },
    { view: 'screening', title: '岗位与候选人', icon: FileText },
    { view: 'pipeline', title: '招聘进度', icon: Columns2 },
    { view: 'talent_pool', title: '人才库', icon: Archive },
    { view: 'offers', title: 'Offer 与发件箱', icon: Inbox },
    { view: 'knowledge', title: '知识库与记忆', icon: BookOpen },
    { view: 'governance', title: '安全与评测', icon: Shield },
  ] as const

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
  const filteredJobs = kw
    ? jobs.filter((job) => job.title.toLowerCase().includes(kw))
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
          {menu.map(({ view, title, icon: Icon }) => (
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
            {queueActiveCount > 0 && (
              <span className="icon-rail-badge" aria-label={`${queueActiveCount} 项待处理`}>
                {queueActiveCount}
              </span>
            )}
          </button>
        </nav>

        <div className="icon-rail-foot">
          <button
            type="button"
            className="icon-rail-avatar-btn"
            title={hr ? '当前视角：HR 管理员（点击切换）' : '当前视角：面试官盲筛（点击切换）'}
            aria-label="切换角色视角"
            onClick={() => setAuthOpen(true)}
          >
            <span className={hr ? 'icon-rail-avatar is-admin' : 'icon-rail-avatar'} aria-hidden>
              {hr ? 'HR' : '盲'}
            </span>
            {iconRailExpanded && (
              <span className="icon-rail-label">{hr ? 'HR 管理员' : '面试官盲筛'}</span>
            )}
          </button>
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
            {queueActiveCount > 0 && (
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

          {/* 招聘岗位JD（图4：JD图标 + 下拉框展示全部 JD，不再默认平铺占满侧边栏） */}
          <div className="rail-group">
            <div className="rail-group-head">
              <span className="rail-label">招聘岗位JD</span>
              <button
                type="button"
                className="icon-btn"
                title={hr ? '新建岗位 JD' : '新建岗位 JD（需 HR 登录）'}
                aria-label="新建岗位"
                onClick={() => {
                  if (hr) setJobCreateDialogOpen(true)
                  else {
                    setAuthOpen(true)
                    showToast('请先登录 HR 管理员视角以新建岗位')
                  }
                }}
              >
                <Plus size={14} aria-hidden />
              </button>
            </div>
            {jobs.length > 0 ? (
              <div className="jd-selector-row">
                <Popover open={jdMenuOpen} onOpenChange={setJdMenuOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      className="jd-dropdown-trigger"
                      aria-label="切换招聘岗位JD"
                      title={activeJob?.title ?? '选择招聘岗位 JD'}
                    >
                      <JdIcon className="icon jd-icon" />
                      <span className="label">{activeJob?.title ?? '选择招聘岗位 JD'}</span>
                      <span className="jd-count-pill">{filteredJobs.length}</span>
                      <ChevronDown size={13} className="jd-chevron" aria-hidden />
                    </button>
                  </PopoverTrigger>
                  <PopoverContent
                    side="bottom"
                    align="start"
                    sideOffset={6}
                    className="w-[262px] rounded-xl border border-[#e4e5e9] bg-white p-1.5 shadow-xl"
                  >
                    <div className="flex items-center justify-between px-2 py-1 text-[11px] font-medium text-[#71717a]">
                      <span>全部招聘岗位 JD（{filteredJobs.length}）</span>
                    </div>
                    <div className="max-h-[260px] space-y-0.5 overflow-y-auto">
                      {filteredJobs.length ? (
                        filteredJobs.map((job) => {
                          const isCurrent = activeJob?.id === job.id
                          return (
                            <div
                              key={job.id}
                              className={`group flex items-center gap-1 rounded-lg transition-colors ${
                                isCurrent ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                              }`}
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  handleSelectSidebarJob(job.id)
                                  setJdMenuOpen(false)
                                }}
                                className="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left text-[12.5px] text-[#18181b]"
                              >
                                <JdIcon className="h-4 w-4 shrink-0 text-[#52525b]" />
                                <span className={`truncate ${isCurrent ? 'font-semibold' : 'font-normal'}`}>
                                  {job.title}
                                </span>
                                {isCurrent && (
                                  <Check size={13} className="ml-auto shrink-0 text-[#18181b]" aria-hidden />
                                )}
                              </button>
                              <button
                                type="button"
                                title={`查看 ${job.title} 候选人列表`}
                                aria-label={`查看 ${job.title} 候选人列表`}
                                onClick={(e) => {
                                  e.stopPropagation()
                                  setJdMenuOpen(false)
                                  navigate('screening', job.id)
                                }}
                                className="mr-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#71717a] hover:bg-[#e4e4e7] hover:text-[#18181b]"
                              >
                                <ArrowUpRight size={13} aria-hidden />
                              </button>
                            </div>
                          )
                        })
                      ) : (
                        <div className="px-2 py-3 text-center text-[12px] text-[#71717a]">
                          无匹配岗位 JD
                        </div>
                      )}
                    </div>
                    <div className="mt-1 border-t border-[#f0f1f3] pt-1">
                      <button
                        type="button"
                        onClick={() => {
                          setJdMenuOpen(false)
                          if (hr) setJobCreateDialogOpen(true)
                          else {
                            setAuthOpen(true)
                            showToast('请先登录 HR 管理员视角以新建岗位')
                          }
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] font-medium text-[#3f3f46] hover:bg-[#f4f4f5] hover:text-[#18181b]"
                      >
                        <Plus size={13} aria-hidden />
                        <span>新建岗位 JD</span>
                      </button>
                    </div>
                  </PopoverContent>
                </Popover>
              </div>
            ) : (
              <p className="rail-empty">
                {jobsQuery.isLoading ? (
                  '正在加载…'
                ) : jobsQuery.isError ? (
                  <button type="button" className="link" onClick={() => void jobsQuery.refetch()}>
                    岗位加载失败 · 重试
                  </button>
                ) : (
                  '暂无岗位'
                )}
              </p>
            )}
          </div>

          {/* 最近会话（每条右侧三点下拉菜单：重命名 / 置顶 / 删除，持久化于 PostgreSQL） */}
          <div className="rail-group">
            <div className="rail-group-head">
              <span className="rail-label">最近</span>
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
                {activeJob &&
                  (activeWorkspaceView === 'screening' || activeWorkspaceView === 'pipeline') && (
                    <>
                      <span className="top-subtitle" aria-hidden>
                        /
                      </span>
                      <span className="top-subtitle">{activeJob.title}</span>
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
              <span>{hr ? 'HR 管理员' : '面试官盲筛'}</span>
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
              <div className="page-scroll">
                {(activeWorkspaceView === 'screening' || activeWorkspaceView === 'pipeline') && (
                  <CandidateWorkspace
                    key={selectedJobId + '-' + viewEpoch}
                    searchInputRef={searchInputRef}
                    pipeline={activeWorkspaceView === 'pipeline'}
                    job={activeJob}
                    people={candidates}
                    funnel={funnel}
                    quarantined={quarantined}
                    loading={feedIsLoading}
                    error={feedIsError ? feedErrorMessage ?? '候选人加载失败。' : null}
                    onRetry={() => {
                      void jobsQuery.refetch()
                      if (selectedJobId) void feedQuery.refetch()
                    }}
                    onUpload={() => fileInputRef.current?.click()}
                    onRules={() => setRulesOpen(true)}
                    onEmail={(mode, people) => {
                      if (selectedJobId) {
                        setMail({
                          epoch: viewEpoch,
                          mode,
                          jobId: selectedJobId,
                          ids: people.map((person) => person.id),
                        })
                      }
                    }}
                  />
                )}

                {activeWorkspaceView === 'talent_pool' && (
                  hr ? (
                    <section className="page">
                      <header className="page-head">
                        <h1>人才库</h1>
                      </header>
                      <div className="business-view">
                        <TalentPoolView jobs={jobs} onRevived={refreshFeedAndDetail} />
                      </div>
                    </section>
                  ) : (
                    <section className="page">
                      <div className="hr-gate-card">
                        <AdminLoginPopoverBody
                          onCancel={() => navigate('agent')}
                          onSuccess={() => {}}
                        />
                      </div>
                    </section>
                  )
                )}

                {activeWorkspaceView === 'offers' && (
                  hr ? (
                    <section className="page">
                      <header className="page-head">
                        <h1>{sectionName}</h1>
                      </header>
                      <div className="business-view">
                        <OfferAndOutboxView onOfferChanged={refreshFeedAndDetail} />
                      </div>
                    </section>
                  ) : (
                    <section className="page">
                      <div className="hr-gate-card">
                        <AdminLoginPopoverBody
                          onCancel={() => navigate('agent')}
                          onSuccess={() => {}}
                        />
                      </div>
                    </section>
                  )
                )}

                {activeWorkspaceView === 'knowledge' && (
                  <KnowledgeAndMemoryView onRequestAdminLogin={() => setAuthOpen(true)} />
                )}

                {activeWorkspaceView === 'governance' && (
                  <section className="page">
                    <header className="page-head">
                      <h1>安全与评测</h1>
                    </header>
                    <div className="business-view">
                      <GovernanceAndEvalView />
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
              <label className="grid gap-1 text-sm">
                目标岗位
                <select
                  className="apple-input p-2"
                  value={upload.jobId}
                  disabled={uploading}
                  onChange={(event) => setUpload({ ...upload, jobId: event.target.value })}
                >
                  {jobs.map((job) => (
                    <option key={job.id} value={job.id}>
                      {job.title}
                    </option>
                  ))}
                </select>
              </label>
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
        <DialogContent>
          <DialogHeader>
            <DialogTitle>切换视角</DialogTitle>
          </DialogHeader>
          {hr ? (
            <button
              type="button"
              className="rounded-lg border border-border-subtle p-3 text-left text-sm hover:bg-surface"
              onClick={() => {
                if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。')
                switchToBlindMode(queryClient)
                setAuthOpen(false)
                setThreadRequest(null)
              }}
            >
              切换至面试官盲筛
            </button>
          ) : (
            <AdminLoginPopoverBody
              onCancel={() => setAuthOpen(false)}
              onSuccess={() => setAuthOpen(false)}
            />
          )}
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
        jobId={selectedJobId}
        jobTitle={activeJob?.title ?? ''}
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

      {/* 聚焦弹窗：新建岗位与 JD 智能解析 */}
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
