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
import { Archive, Columns2, FileText, Inbox, Menu, MessageSquare, Plus, Shield, Clock, Zap } from 'lucide-react'
import { useWorkbenchHotkeys } from '@/hooks/use-workbench-hotkeys'
import type { DimensionWeights, RecommendationTier } from '@/types/hirejudge'
import { JdWeightSidebar } from '@/components/workbench/JdWeightSidebar'
import { CandidateWorkspace } from '@/components/workbench/CandidateWorkspace'
import { QueueIsland } from '@/components/workbench/QueueIsland'
import { VerifyDrawer } from '@/components/workbench/VerifyDrawer'
import { JobCreateDialog } from '@/components/workbench/JobCreateDialog'
import { CopilotPanel } from '@/components/workbench/CopilotPanel'
import { TalentPoolView } from '@/components/workbench/TalentPoolView'
import { OfferAndOutboxView } from '@/components/workbench/OfferAndOutboxView'
import { GovernanceAndEvalView } from '@/components/workbench/GovernanceAndEvalView'
import { AdminLoginPopoverBody } from '@/components/workbench/AdminLoginPopoverBody'
import { BatchEmailDialog, type BatchEmailMode } from '@/components/workbench/BatchEmailDialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { precheckResumeBatch, type PrecheckResult } from '@/utils/file-precheck'
import '@/styles/workspace.css'

/**
 * 招聘工作区根组件，统一组织导航、岗位查询、权限切换与跨页面操作。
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
  const [authOpen, setAuthOpen] = React.useState(false)
  const [turboConfirmOpen, setTurboConfirmOpen] = React.useState(false)
  const [switchingMode, setSwitchingMode] = React.useState(false)
  const [nowSec, setNowSec] = React.useState(() => Math.floor(Date.now() / 1000))
  const [rulesOpen, setRulesOpen] = React.useState(false)
  const [newChat, setNewChat] = React.useState(0)
  const [threadRequest, setThreadRequest] = React.useState<{ id: string } | null>(null)
  const [recent, setRecent] = React.useState<{ epoch: number; threads: { id: string; title: string; streaming?: boolean }[]; active: string | null } | null>(null)
  const [mail, setMail] = React.useState<{ epoch: number; mode: BatchEmailMode; jobId: string; ids: string[] } | null>(null)
  const [upload, setUpload] = React.useState<{ jobId: string; count: number; check?: PrecheckResult; error?: string } | null>(null)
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

  // 工作区统一使用确认过的浅色主题。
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
      setTurboConfirmOpen(false)
      showToast(snap.mode === 'turbo' ? '已开启 Turbo 自动执行模式（30 分钟有效）' : '已切回人工审批模式（Request Review）')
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

  const updateRecent = React.useCallback((threads: { id: string; title: string; streaming?: boolean }[], active: string | null) => {
    setRecent({ epoch: viewEpoch, threads, active })
  }, [viewEpoch])

  React.useEffect(() => {
    if (!batchEmailDraftRequest || !hr || !selectedJobId) return
    setMail({ epoch: viewEpoch, mode: batchEmailDraftRequest.mode, jobId: selectedJobId, ids: batchEmailDraftRequest.candidateIds })
    clearBatchEmailDraftRequest()
  }, [batchEmailDraftRequest, hr, selectedJobId, viewEpoch, clearBatchEmailDraftRequest])

  React.useLayoutEffect(() => {
    if (!hr) { uploadSelection.current++; setUpload(null); setMail(null); setRulesOpen(false) }
  }, [viewEpoch, hr])

  /** 离开当前区域前保护候选人校准草稿。 */
  function navigate(view: WorkspaceView, jobId?: string) {
    if (overrideDirty) { showToast('请先保存或放弃当前校准草稿。'); return false }
    if (jobId && activeJobId !== jobId) setActiveJobId(jobId)
    setActiveWorkspaceView(view)
    setNavOpen(false)
    window.scrollTo(0, 0)
    return true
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
      if (uploadSelection.current === selection) setUpload((current) => current && { ...current, check })
    } catch (error) {
      if (uploadSelection.current === selection) setUpload((current) => current && { ...current, error: error instanceof Error ? error.message : '无法读取所选文件。' })
    }
  }

  /** 经 HR 认证后把已校验文件提交到正式批次。 */
  async function submitUpload() {
    if (!hr) { setAuthOpen(true); return }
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
      if (useWorkbenchStore.getState().viewEpoch === viewEpoch) setUpload((current) => current && { ...current, error: error instanceof Error ? error.message : '简历提交失败。' })
    } finally { uploadLock.current = false; setUploading(false) }
  }

  const menu = [
    { view: 'agent', title: '招聘智能体', icon: MessageSquare },
    { view: 'screening', title: '岗位与候选人', icon: FileText },
    { view: 'pipeline', title: '招聘进度', icon: Columns2 },
    ...(hr ? [{ view: 'talent_pool', title: '人才库', icon: Archive }, { view: 'offers', title: '发件箱', icon: Inbox }] as const : []),
    { view: 'governance', title: '安全与评测', icon: Shield },
  ] as const
  const sectionName = activeWorkspaceView === 'queue' ? '上传队列' : activeWorkspaceView === 'offers' && offerCenterTab === 'offers' ? 'Offer 审批' : menu.find((item) => item.view === activeWorkspaceView)?.title ?? '招聘智能体'
  const recentThreads = recent?.epoch === viewEpoch ? recent.threads.slice(0, 8) : []

  return (
    <div className="hj">
      <a className="skip" href="#hj-main">跳至工作区</a>
      <button type="button" className="border-0" id="nav-shade" aria-label="关闭导航" hidden={!navOpen} onClick={() => setNavOpen(false)} />
      <aside id="hj-rail" className={navOpen ? 'rail open' : 'rail'} aria-label="工作区导航">
        <div className="brand"><span className="brand-mark" aria-hidden />HireJudge</div>
        <div className="rail-scroll">
          <button className="nav-button new" onClick={() => { if (navigate('agent')) { setThreadRequest(null); setNewChat((count) => count + 1) } }}>新建会话 <Plus className="icon" aria-hidden /></button>
          <nav className="rail-group" aria-label="招聘菜单"><span className="rail-label">工作区</span>{menu.map(({ view, title, icon: Icon }) => <button className="nav-button" key={view} aria-current={activeWorkspaceView === view ? 'page' : undefined} onClick={() => { if (navigate(view) && view === 'offers') setOfferCenterTab('outbox') }}><Icon className="icon" aria-hidden /><span className="label">{title}</span></button>)}</nav>
          <div className="rail-group"><div className="rail-job-heading"><span className="rail-label">岗位</span>{hr && <button className="link" aria-label="新建岗位" onClick={() => setJobCreateDialogOpen(true)}><Plus size={16} aria-hidden /></button>}</div>
            {jobs.length ? jobs.map((job, index) => <button className="nav-button" key={job.id} aria-current={activeWorkspaceView === 'screening' && activeJob?.id === job.id ? 'true' : undefined} onClick={() => navigate(activeWorkspaceView === 'pipeline' ? 'pipeline' : 'screening', job.id)}><span className={'job-dot ' + (index % 3 === 1 ? 'design' : index % 3 === 2 ? 'product' : '')} aria-hidden /><span className="label">{job.title}</span></button>) : <p className="rail-label">{jobsQuery.isLoading ? '正在加载…' : jobsQuery.isError ? <button className="link" onClick={() => void jobsQuery.refetch()}>岗位加载失败 · 重试</button> : '暂无岗位'}</p>}
          </div>
          <div className="rail-group"><span className="rail-label">近期会话</span>{recentThreads.length ? recentThreads.map((thread) => <button className="nav-button recent" key={thread.id} aria-current={activeWorkspaceView === 'agent' && recent?.active === thread.id ? 'true' : undefined} onClick={() => { if (navigate('agent')) setThreadRequest({ id: thread.id }) }}><MessageSquare className="icon" aria-hidden /><span className="label">{thread.title}</span>{thread.streaming && <span className="ml-auto inline-flex h-2 w-2 shrink-0 rounded-full bg-emerald-500 animate-pulse" aria-label="后台运行中" title="后台并行执行中" />}</button>) : <p className="rail-label">会话开始后显示</p>}</div>
        </div>
        <div className="rail-foot"><button className="nav-button" aria-current={activeWorkspaceView === 'queue' ? 'page' : undefined} onClick={() => navigate('queue')}><Clock className="icon" aria-hidden /><span className="label">上传队列</span>{queueActiveCount > 0 && <span className="end">{queueActiveCount} 项待处理</span>}</button></div>
      </aside>
      <div className="workspace">
        <header className="top">
          <div className="breadcrumb">
            <button className="square nav-toggle" aria-label="切换导航" aria-controls="hj-rail" aria-expanded={navOpen} onClick={() => setNavOpen(!navOpen)}><Menu className="icon" aria-hidden /></button>
            <span className="prefix">工作台</span><span className="slash" aria-hidden>/</span><span className="current">{sectionName}</span>
          </div>
          <div className="flex items-center gap-2">
            {hr && (
              <div className="inline-flex items-center rounded-full border border-border-subtle bg-surface p-0.5 text-xs" role="group" aria-label="智能体写操作执行模式">
                <button
                  type="button"
                  aria-pressed={executionMode === 'review'}
                  disabled={switchingMode}
                  onClick={() => { if (executionMode !== 'review') void applyExecutionMode('review') }}
                  className={executionMode === 'review' ? 'rounded-full bg-elevated-muted px-2.5 py-1 font-medium text-ink-primary' : 'rounded-full px-2.5 py-1 text-ink-secondary hover:text-ink-primary'}
                >
                  审批模式
                </button>
                <button
                  type="button"
                  aria-pressed={executionMode === 'turbo'}
                  disabled={switchingMode}
                  onClick={() => { if (executionMode !== 'turbo') setTurboConfirmOpen(true) }}
                  className={executionMode === 'turbo' ? 'inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-1 font-semibold text-amber-700' : 'inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-ink-secondary hover:text-ink-primary'}
                >
                  <Zap size={12} aria-hidden />
                  <span>{turboRemainingMin ? `Turbo · ${turboRemainingMin}m` : 'Turbo'}</span>
                </button>
              </div>
            )}
            <button className="role-button" onClick={() => setAuthOpen(true)}>
              <span className={hr ? 'role-dot admin' : 'role-dot'} aria-hidden />
              {hr ? 'HR 管理员' : '面试官盲筛'}
              <span aria-hidden>⌄</span>
            </button>
          </div>
        </header>
        <main id="hj-main" tabIndex={-1}>
          <CopilotPanel key={viewEpoch} visible={activeWorkspaceView === 'agent'} jobs={jobs} activeCandidateCode={detailQuery.data?.maskedName ?? null} newChat={newChat} requestedThread={threadRequest} onThreads={updateRecent} onUpload={(files, id) => void stageFiles(files, id)} onOfferAction={() => { if (navigate('offers')) setOfferCenterTab('offers') }} onDataMutated={refreshFeedAndDetail} />
          {(activeWorkspaceView === 'screening' || activeWorkspaceView === 'pipeline') && <CandidateWorkspace key={selectedJobId + '-' + viewEpoch} searchInputRef={searchInputRef} pipeline={activeWorkspaceView === 'pipeline'} job={activeJob} people={candidates} funnel={funnel} quarantined={quarantined} loading={feedIsLoading} error={feedIsError ? feedErrorMessage ?? '候选人加载失败。' : null} onRetry={() => { void jobsQuery.refetch(); if (selectedJobId) void feedQuery.refetch() }} onUpload={() => fileInputRef.current?.click()} onRules={() => setRulesOpen(true)} onEmail={(mode, people) => { if (selectedJobId) setMail({ epoch: viewEpoch, mode, jobId: selectedJobId, ids: people.map((person) => person.id) }) }} />}
          <section className="page queue-page" hidden={activeWorkspaceView !== 'queue'}>
            <header className="page-head"><div><p className="kicker">工作台</p><h1>上传队列</h1><p>查看每份简历的解析、脱敏和评分进度。</p></div>{hr && <button className="button primary" onClick={() => fileInputRef.current?.click()}>上传简历</button>}</header>
            <QueueIsland embedded onBatchUpdated={refreshFeedAndDetail} onActiveCountChange={setQueueActiveCount} />
          </section>
          {activeWorkspaceView === 'talent_pool' && hr && <section className="page"><header className="page-head"><h1>人才库</h1></header><div className="business-view"><TalentPoolView jobs={jobs} onRevived={refreshFeedAndDetail} /></div></section>}
          {activeWorkspaceView === 'offers' && hr && <section className="page"><header className="page-head"><h1>{sectionName}</h1></header><div className="business-view"><OfferAndOutboxView onOfferChanged={refreshFeedAndDetail} /></div></section>}
          {activeWorkspaceView === 'governance' && <section className="page"><header className="page-head"><h1>安全与评测</h1></header><div className="business-view"><GovernanceAndEvalView /></div></section>}
        </main>
      </div>

      <input type="file" ref={fileInputRef} hidden multiple accept=".pdf,.docx,.txt" onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ''; void stageFiles(files, selectedJobId) }} />
      <Dialog open={Boolean(upload && !authOpen)} onOpenChange={(open) => { if (!open && !uploading) { uploadSelection.current++; setUpload(null) } }}>
        <DialogContent><DialogHeader><DialogTitle>批量筛选简历</DialogTitle><DialogDescription>确认目标岗位后提交简历。</DialogDescription></DialogHeader>
          {upload && <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); void submitUpload() }}>
            <label className="grid gap-1 text-sm">目标岗位<select className="apple-input p-2" value={upload.jobId} disabled={uploading} onChange={(event) => setUpload({ ...upload, jobId: event.target.value })}>{jobs.map((job) => <option key={job.id} value={job.id}>{job.title}</option>)}</select></label>
            <p role="status">{upload.check ? '已选 ' + upload.check.validFiles.length + ' 份有效简历。' : upload.error ? '' : '正在预检 ' + upload.count + ' 份简历…'}</p>
            {upload.check && <ul className="max-h-52 overflow-auto rounded-md border border-border-subtle text-sm">{upload.check.validFiles.map(({ file, sha256 }, index) => <li className="break-all border-b border-border-subtle px-3 py-2 last:border-b-0" key={sha256 || index}>{hr ? file.name : '简历 ' + (index + 1)}</li>)}</ul>}
            {upload.check && upload.check.rejectedReasons.length > 0 && <div role="status" className="text-xs text-warning-fg">{hr ? <ul className="max-h-24 overflow-auto">{upload.check.rejectedReasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul> : '部分文件未通过格式、大小或重复检查。'}</div>}
            {upload.error && <p role="alert" className="text-danger-fg">{upload.error}</p>}
            <button type="submit" className="rounded-md bg-[#1558a7] px-4 py-2 text-white disabled:opacity-50" disabled={!upload.check?.validFiles.length || uploading}>{uploading ? '正在提交…' : hr ? '开始筛选' : '登录 HR 后继续'}</button>
          </form>}
        </DialogContent>
      </Dialog>
      <Dialog open={authOpen} onOpenChange={setAuthOpen}><DialogContent><DialogHeader><DialogTitle>切换视角</DialogTitle></DialogHeader>
        {hr ? <button className="rounded-md border border-border-subtle p-3 text-left" onClick={() => { if (overrideDirty) return showToast('请先保存或放弃当前校准草稿。'); switchToBlindMode(queryClient); setAuthOpen(false); setThreadRequest(null) }}>切换至面试官盲筛</button> : <AdminLoginPopoverBody onCancel={() => setAuthOpen(false)} onSuccess={() => setAuthOpen(false)} />}
      </DialogContent></Dialog>
      <Dialog open={turboConfirmOpen} onOpenChange={setTurboConfirmOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>开启 Turbo 自动执行模式？</DialogTitle>
            <DialogDescription>
              开启后，智能体执行内部写操作（建岗、调权重、录面评）及常规邮件/Offer 发送将不再逐次弹窗，直接落地执行。
            </DialogDescription>
          </DialogHeader>
          <ul className="list-disc space-y-1.5 pl-5 text-xs text-ink-secondary">
            <li>内部可逆写操作支持在对话卡片内 <strong>10 分钟一键撤销</strong>；</li>
            <li><strong>安全红线保留</strong>：解锁实名、导出含实名 Excel、人工改分等特权动作，以及读取外部网页或疑似越狱后的外发动作，仍强制弹出人工确认；</li>
            <li>默认 30 分钟后或切回盲筛视角时自动关闭，操作全程记入不可篡改审计表。</li>
          </ul>
          <div className="mt-3 flex justify-end gap-2">
            <button type="button" className="rounded-md border border-border-subtle px-3 py-1.5 text-xs" onClick={() => setTurboConfirmOpen(false)}>保持审批模式</button>
            <button type="button" disabled={switchingMode} className="rounded-md bg-amber-600 px-3.5 py-1.5 text-xs font-medium text-white disabled:opacity-50" onClick={() => void applyExecutionMode('turbo')}>
              {switchingMode ? '正在开启…' : '确认开启 Turbo'}
            </button>
          </div>
        </DialogContent>
      </Dialog>
      <Dialog open={rulesOpen} onOpenChange={setRulesOpen}><DialogContent className="max-w-[min(94vw,600px)]"><DialogHeader><DialogTitle>岗位筛选规则</DialogTitle></DialogHeader><div className="max-h-[72dvh] overflow-auto"><JdWeightSidebar embedded jobs={jobs} activeJob={activeJob} hasAnyOverrides={hasAnyOverrides} isRecalculating={isRecalculating} onSelectJob={setActiveJobId} onRecalculate={handleRecalculateWeights} /></div></DialogContent></Dialog>
      {mail?.epoch === viewEpoch && hr && <BatchEmailDialog open mode={mail.mode} jobId={mail.jobId} jobTitle={activeJob?.title ?? ''} selectedCandidates={mail.jobId === selectedJobId ? candidates.filter((person) => mail.ids.includes(person.id)) : []} onOpenChange={(open) => { if (!open) setMail(null) }} onCompleted={refreshFeedAndDetail} />}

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

      {/* Apple 极简悬浮 Toast 胶囊 */}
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
