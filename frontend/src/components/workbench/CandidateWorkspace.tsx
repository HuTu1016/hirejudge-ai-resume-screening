import * as React from 'react'
import { useQueries } from '@tanstack/react-query'
import { Archive, ChevronDown, MoreHorizontal, Pencil, Plus, RotateCcw, Search, Trash2, X } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  downloadExportExcel,
  fetchCandidateDetail,
  forceRescreenQuarantined,
  triggerMultiModelArbitration,
} from '@/api/hirejudge'
import { DIMENSION_LABELS, PIPELINE_STAGE_LABELS } from '@/constants/labels'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type {
  CandidateSummary,
  FunnelStats,
  JobProfile,
  PipelineStage,
  QuarantineDocument,
  RecommendationTier,
} from '@/types/hirejudge'
import type { BatchEmailMode } from './BatchEmailDialog'
import {
  formatCandidateLabel,
  formatDisplayText,
  resolveCandidateName,
  STATUS_BADGE_META,
} from '@/utils/formatters'

const stages: Record<PipelineStage, string> = PIPELINE_STAGE_LABELS
const tiers: Record<RecommendationTier, string> = { 强烈推荐: 'good', 建议复核: 'review', 不予推荐: 'low' }
const columns: { label: string; stages: PipelineStage[] }[] = [
  { label: '待初筛决策', stages: ['screened'] },
  { label: '已约面', stages: ['interview_invited'] },
  { label: '面试通过', stages: ['interview_passed'] },
  { label: 'Offer 流程', stages: ['offer_approval', 'offer_ready', 'offer_sent'] },
]
const dimensions = DIMENSION_LABELS
const score = (candidate: CandidateSummary) => candidate.overrideScore ?? candidate.aiScore
const stageOf = (candidate: CandidateSummary) => candidate.pipelineStage ?? 'screened'

function JdMiniBadge() {
  return (
    <svg
      viewBox="0 0 18 18"
      fill="none"
      aria-hidden="true"
      className="h-[14px] w-[14px] shrink-0 text-[#52525b]"
    >
      <rect x="1.5" y="2.2" width="15" height="13.6" rx="3.2" stroke="currentColor" strokeWidth="1.4" />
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

interface Props {
  pipeline: boolean
  jobs: JobProfile[]
  archivedJobs: JobProfile[]
  jobListTab: 'active' | 'archived'
  onJobListTabChange: (tab: 'active' | 'archived') => void
  job: JobProfile | null
  people: CandidateSummary[]
  funnel: FunnelStats | null
  quarantined: QuarantineDocument[]
  loading: boolean
  error: string | null
  archivingJobId: string | null
  searchInputRef: React.RefObject<HTMLInputElement>
  onRetry: () => void
  onUpload: () => void
  onRules: () => void
  onSelectJob: (jobId: string) => void
  onCreateJob: () => void
  onEditJob: (job: JobProfile) => void
  onArchiveJob: (job: JobProfile) => void
  onRestoreJob: (job: JobProfile) => void
  onDeleteArchivedJob: (job: JobProfile) => void
  onEmail: (mode: BatchEmailMode, candidates: CandidateSummary[]) => void
}

/** 岗位与候选人一体化工作台（左岗管理 + 右候选人看板）及招聘阶段看板。 */
export function CandidateWorkspace({
  pipeline,
  jobs,
  archivedJobs,
  jobListTab,
  onJobListTabChange,
  job,
  people,
  funnel,
  quarantined,
  loading,
  error,
  archivingJobId,
  searchInputRef,
  onRetry,
  onUpload,
  onRules,
  onSelectJob,
  onCreateJob,
  onEditJob,
  onArchiveJob,
  onRestoreJob,
  onDeleteArchivedJob,
  onEmail,
}: Props) {
  const store = useWorkbenchStore()
  const [jobQuery, setJobQuery] = React.useState('')
  const [confirmArchiveId, setConfirmArchiveId] = React.useState<string | null>(null)
  const [pendingDeleteJob, setPendingDeleteJob] = React.useState<JobProfile | null>(null)
  const [keyword, setKeyword] = React.useState('')
  const [tier, setTier] = React.useState('')
  const [stage, setStage] = React.useState('')
  const [descending, setDescending] = React.useState(true)
  const [compare, setCompare] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [piiExport, setPiiExport] = React.useState(false)
  const [moreActionsOpen, setMoreActionsOpen] = React.useState(false)
  const selectAllRef = React.useRef<HTMLInputElement>(null)
  const hr = store.role === 'hr_admin'
  const canManageJobs = store.systemRole === 'admin' || store.systemRole === 'hr'
  const canViewOffers = store.systemRole === 'admin' || store.systemRole === 'hr' || store.systemRole === 'approver'
  const chosen = people.filter((person) => store.selectedCandidateIds.includes(person.id))
  const context = { roleMode: store.role, viewEpoch: store.viewEpoch }

  React.useEffect(() => {
    setKeyword('')
    setTier('')
    setStage('')
  }, [job?.id])

  React.useEffect(() => {
    if (!confirmArchiveId) return
    const timer = window.setTimeout(() => setConfirmArchiveId(null), 4000)
    return () => window.clearTimeout(timer)
  }, [confirmArchiveId])

  const details = useQueries({
    queries: chosen.slice(0, 5).map((person) => ({
      queryKey: ['candidateDetail', person.id, job?.id, store.role, store.viewEpoch],
      enabled: compare && Boolean(job),
      meta: { sensitivity: hr ? 'admin_only' : 'blind' },
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        fetchCandidateDetail(job!.id, person.id, { ...context, signal }),
    })),
  })

  /** 调用筛选队列动作（后台异步运行，不打断当前页面停留）。 */
  async function queueAction(candidateIds: string[], docId?: string) {
    if (!job || !hr || busy) return
    setBusy(true)
    try {
      const result = docId
        ? await forceRescreenQuarantined(job.id, docId, context)
        : await triggerMultiModelArbitration(job.id, candidateIds, context)
      if (useWorkbenchStore.getState().viewEpoch !== context.viewEpoch) return
      store.addBatchId(result.batchId)
      store.showToast(
        docId
          ? '已提交后台重新筛选，完成后自动刷新列表'
          : `已为 ${candidateIds.length} 位候选人发起后台多模型交叉复核`,
        {
          durationMs: 5000,
          action: {
            label: '查看进度',
            onAction: () => store.toggleIsland(true),
          },
        }
      )
    } catch (failure) {
      if (useWorkbenchStore.getState().viewEpoch === context.viewEpoch) {
        store.showToast(failure instanceof Error ? failure.message : '筛选任务提交失败。')
      }
    } finally {
      setBusy(false)
    }
  }

  /** 从正式接口获取表格，敏感版下载由 HR 单独确认。 */
  async function exportSelected(includePii: boolean) {
    if (!job || busy || !chosen.length) return
    setPiiExport(false)
    setBusy(true)
    try {
      const blob = await downloadExportExcel(
        job.id,
        chosen.map(({ id }) => id),
        includePii,
        context
      )
      if (useWorkbenchStore.getState().viewEpoch !== context.viewEpoch) return
      const url = URL.createObjectURL(blob)
      store.registerObjectUrl(url)
      const link = document.createElement('a')
      link.href = url
      link.download = 'HireJudge-候选人.xlsx'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    } catch (failure) {
      if (useWorkbenchStore.getState().viewEpoch === context.viewEpoch) {
        store.showToast(failure instanceof Error ? failure.message : '导出失败。')
      }
    } finally {
      setBusy(false)
    }
  }

  /** 根据真实招聘阶段进入对应待办。 */
  function next(person: CandidateSummary) {
    const phase = stageOf(person)
    if (store.overrideDirty) return store.showToast('请先完成或放弃当前校准草稿。')
    if (!hr || !job) return store.openDrawer(person.id)
    if (phase === 'screened') return onEmail('invite', [person])
    if (phase === 'interview_passed') {
      return store.openOfferDraftForCandidate({
        jobId: job.id,
        candidateId: person.id,
        candidateCode: person.maskedName,
        realName: person.realName,
        jobTitle: job.title,
      })
    }
    if (phase.startsWith('offer_')) return store.setOfferCenterDialogOpen(true)
    store.openDrawer(person.id)
  }

  const isArchivedTab = jobListTab === 'archived'
  const sourceJobs = isArchivedTab ? archivedJobs : jobs
  const jobKw = jobQuery.trim().toLowerCase()
  const filteredJobs = jobKw
    ? sourceJobs.filter(
        (item) =>
          item.title.toLowerCase().includes(jobKw) ||
          (item.department ?? '').toLowerCase().includes(jobKw) ||
          item.capabilities.some((cap) => cap.toLowerCase().includes(jobKw)) ||
          item.hardGatesSummary.toLowerCase().includes(jobKw)
      )
    : sourceJobs

  const filtered = people
    .filter(
      (person) =>
        (!tier || person.tier === tier) &&
        (!stage || stageOf(person) === stage) &&
        [
          person.realName ?? '',
          person.phone ?? '',
          person.email ?? '',
          person.maskedName,
          formatCandidateLabel(person.maskedName),
          person.schoolPlaintext,
          person.aiSummary,
          ...person.matchedSkills,
        ]
          .join(' ')
          .toLowerCase()
          .includes(keyword.trim().toLowerCase())
    )
    .sort((a, b) => (descending ? score(b) - score(a) : score(a) - score(b)))

  const metrics: Array<[string, number]> = funnel
    ? [
        ['候选人', funnel.totalCount],
        ['强烈推荐', funnel.recommendedCount],
        ['建议复核', funnel.reviewCount],
        ['隔离待处理', funnel.quarantinedCount],
      ]
    : [
        ['候选人', 0],
        ['强烈推荐', 0],
        ['建议复核', 0],
        ['隔离待处理', 0],
      ]

  const rejectedCount = people.filter((person) => stageOf(person) === 'interview_rejected').length
  const filteredIds = filtered.map((p) => p.id)
  const selectedInFiltered = filteredIds.filter((id) => store.selectedCandidateIds.includes(id))
  const allFilteredSelected = filteredIds.length > 0 && selectedInFiltered.length === filteredIds.length
  const someFilteredSelected = selectedInFiltered.length > 0 && !allFilteredSelected

  React.useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someFilteredSelected
    }
  }, [someFilteredSelected])

  const handleToggleSelectAllFiltered = (checked: boolean) => {
    if (checked) {
      store.setSelectedCandidateIds([...store.selectedCandidateIds, ...filteredIds])
    } else {
      const drop = new Set(filteredIds)
      store.setSelectedCandidateIds(store.selectedCandidateIds.filter((id) => !drop.has(id)))
    }
  }

  const nextLabel: Record<string, string> = {
    screened: '准备约面',
    interview_invited: '录入面试反馈',
    interview_passed: '发起定薪',
    offer_approval: '查看审批',
    offer_ready: '前往发送',
    offer_sent: '查看结果',
  }

  const sharedDialogs = (
    <>
      <Dialog open={compare} onOpenChange={setCompare}>
        <DialogContent className="max-w-[min(92vw,900px)]">
          <DialogHeader>
            <DialogTitle>并排比较候选人</DialogTitle>
          </DialogHeader>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr>
                  <th scope="col">维度</th>
                  {chosen.map((person) => (
                    <th key={person.id} scope="col" className="p-2">
                      {resolveCandidateName(person.realName, person.maskedName)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">总分</th>
                  {chosen.map((person) => (
                    <td key={person.id} className="p-2">
                      {score(person)}
                    </td>
                  ))}
                </tr>
                {Object.entries(dimensions).map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row">{label}</th>
                    {details.map((detail, index) => (
                      <td key={chosen[index].id} className="p-2">
                        {detail.data?.dimensionScores[key as keyof typeof dimensions] ??
                          (detail.isError ? '加载失败' : '加载中')}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr>
                  <th scope="row">评估摘要</th>
                  {chosen.map((person) => (
                    <td key={person.id} className="min-w-36 p-2">
                      {formatDisplayText(person.aiSummary)}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={piiExport} onOpenChange={setPiiExport}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认导出实名候选人信息</DialogTitle>
          </DialogHeader>
          <p>表格可能包含姓名和联系方式。请确认文件用途。</p>
          <button
            type="button"
            className="rounded-md bg-[#18181b] px-4 py-2 text-white hover:bg-[#27272a]"
            onClick={() => void exportSelected(true)}
          >
            确认导出
          </button>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(pendingDeleteJob)}
        onOpenChange={(open) => {
          if (!open && !archivingJobId) setPendingDeleteJob(null)
        }}
      >
        <DialogContent className="max-w-[440px]">
          <DialogHeader>
            <DialogTitle>彻底删除已归档岗位</DialogTitle>
            <DialogDescription>
              此操作不可撤销。确认后将永久清除该岗位及其关联业务记录。
            </DialogDescription>
          </DialogHeader>
          {pendingDeleteJob && (
            <div className="rounded-xl border border-[#eceef1] bg-[#fafafa] px-3.5 py-2.5 text-[12.5px] leading-relaxed text-[#3f3f46]">
              <div>
                目标岗位：<strong className="text-[#18181b]">{pendingDeleteJob.title}</strong>
                {pendingDeleteJob.department ? `（${pendingDeleteJob.department}）` : ''}
              </div>
              <div className="mt-1 text-[#71717a]">
                关联的简历、筛选评分、发件记录与 Offer 审批将同步永久删除；系统合规审计日志保留。
              </div>
            </div>
          )}
          <DialogFooter className="gap-2 pt-1">
            <button
              type="button"
              className="button"
              disabled={Boolean(archivingJobId)}
              onClick={() => setPendingDeleteJob(null)}
            >
              取消
            </button>
            <button
              type="button"
              disabled={!pendingDeleteJob || Boolean(archivingJobId)}
              className="inline-flex min-h-[33px] items-center justify-center rounded-lg border border-[#b91c1c] bg-[#b91c1c] px-3.5 text-[13px] font-medium text-white transition-colors hover:bg-[#991b1b] disabled:opacity-50"
              onClick={() => {
                if (!pendingDeleteJob) return
                const target = pendingDeleteJob
                setPendingDeleteJob(null)
                onDeleteArchivedJob(target)
              }}
            >
              {archivingJobId ? '删除中…' : '确认彻底删除'}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )

  // 招聘进度（看板泳道）视图
  if (pipeline) {
    return (
      <div className="page">
        <header className="cw-head">
          <div className="cw-head-meta">
            <h1 className="cw-title">招聘看板{job ? ` · ${job.title}` : ''}</h1>
            <p className="cw-caps-line">
              按阶段推进候选人面试与录用流程
              {rejectedCount > 0 ? ` · 另有 ${rejectedCount} 位未录用候选人已自动归入企业人才库` : ''}
            </p>
          </div>
          {job && (
            <div className="cw-head-actions">
              {rejectedCount > 0 && canManageJobs && (
                <button
                  type="button"
                  className="button"
                  onClick={() => store.setActiveWorkspaceView('talent_pool')}
                >
                  查看人才库 ({rejectedCount})
                </button>
              )}
              {canViewOffers && (
                <button
                  type="button"
                  className="button"
                  onClick={() => store.setOfferCenterDialogOpen(true)}
                >
                  Offer 审批
                </button>
              )}
            </div>
          )}
        </header>

        {loading ? (
          <p role="status" className="empty">
            正在加载岗位与候选人…
          </p>
        ) : error ? (
          <div className="empty" role="alert">
            {error}{' '}
            <button type="button" className="button" onClick={onRetry}>
              重试
            </button>
          </div>
        ) : !job ? (
          <div className="empty">
            暂无招聘岗位。
            <button type="button" className="button" onClick={onCreateJob}>
              新建岗位
            </button>
          </div>
        ) : (
          <div className="pipeline">
            {columns.map((column) => {
              const items = people.filter((person) => column.stages.includes(stageOf(person)))
              return (
                <section className="lane" key={column.label}>
                  <h2>
                    {column.label}
                    <span>{items.length} 人</span>
                  </h2>
                  {items.length ? (
                    items.map((person) => (
                      <article className="lane-card" key={person.id}>
                        <div className="lane-title">
                          <strong>{resolveCandidateName(person.realName, person.maskedName)}</strong>
                          <span className={`tier ${tiers[person.tier]}`}>{person.tier}</span>
                        </div>
                        <p>
                          {stages[stageOf(person)]} · {score(person)} 分
                        </p>
                        <button type="button" className="link" onClick={() => next(person)}>
                          {hr ? nextLabel[stageOf(person)] : '核对简历依据'} ↗
                        </button>
                      </article>
                    ))
                  ) : (
                    <p className="empty">暂无候选人</p>
                  )}
                </section>
              )
            })}
          </div>
        )}
        {sharedDialogs}
      </div>
    )
  }

  // 岗位与候选人：左岗管理 + 右候选人工作区（Master-Detail 双栏一体化布局）
  const weightLine = job
    ? `技能 ${Math.round(job.weights.skill)}% · 项目 ${Math.round(job.weights.project)}% · 经验 ${Math.round(job.weights.experience)}% · 学历 ${Math.round(job.weights.education)}%`
    : ''
  const capsFullText = job?.capabilities.length ? job.capabilities.join(' / ') : '暂未配置核心能力标签'

  return (
    <div className="cw-shell">
      {/* 左侧：常驻岗位管理栏（0 次点击总览全量岗位，1 次点击切换/新建/编辑/归档） */}
      <aside className="cw-jobs-pane" aria-label="招聘岗位管理">
        <div className="cw-jobs-head">
          <div className="cw-jobs-title">
            <span>{canManageJobs ? '招聘岗位' : '已分配岗位'}</span>
            <span className="cw-jobs-count">{sourceJobs.length}</span>
          </div>
          {canManageJobs && (
            <button
              type="button"
              className="cw-jobs-create-btn"
              onClick={onCreateJob}
              title="新建招聘岗位 JD"
            >
              <Plus size={13} strokeWidth={2} aria-hidden />
              <span>新建</span>
            </button>
          )}
        </div>

        {canManageJobs && (
          <div className="cw-jobs-tabs-wrap">
            <div className="cw-jobs-tabs" role="tablist" aria-label="岗位状态切换">
              <button
                type="button"
                role="tab"
                aria-selected={!isArchivedTab}
                className={!isArchivedTab ? 'cw-jobs-tab is-active' : 'cw-jobs-tab'}
                onClick={() => {
                  setConfirmArchiveId(null)
                  onJobListTabChange('active')
                }}
              >
                <span>在招</span>
                <span className="cw-jobs-tab-num">{jobs.length}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={isArchivedTab}
                className={isArchivedTab ? 'cw-jobs-tab is-active' : 'cw-jobs-tab'}
                onClick={() => {
                  setConfirmArchiveId(null)
                  onJobListTabChange('archived')
                }}
              >
                <span>已归档</span>
                <span className="cw-jobs-tab-num">{archivedJobs.length}</span>
              </button>
            </div>
          </div>
        )}

        <div className="cw-jobs-search-wrap">
          <div className="cw-jobs-search">
            <Search size={13} className="shrink-0 text-[#71717a]" aria-hidden />
            <input
              type="text"
              value={jobQuery}
              onChange={(e) => setJobQuery(e.target.value)}
              placeholder={isArchivedTab ? '搜索已归档岗位或部门…' : '搜索岗位、部门或技能…'}
              aria-label="搜索招聘岗位"
              className="hj-bare-input cw-jobs-search-input"
            />
            {jobQuery && (
              <button
                type="button"
                className="cw-jobs-search-clear"
                aria-label="清空搜索"
                onClick={() => setJobQuery('')}
              >
                <X size={12} aria-hidden />
              </button>
            )}
          </div>
        </div>

        <div className="cw-jobs-list" role="listbox" aria-label={isArchivedTab ? '已归档岗位列表' : '在招岗位列表'}>
          {filteredJobs.length ? (
            filteredJobs.map((item) => {
              const isCurrent = item.id === job?.id
              const isConfirming = confirmArchiveId === item.id
              const isBusy = archivingJobId === item.id
              return (
                <div
                  key={item.id}
                  className={isCurrent ? 'cw-job-card is-active' : 'cw-job-card'}
                >
                  <button
                    type="button"
                    role="option"
                    aria-selected={isCurrent}
                    className="cw-job-select"
                    onClick={() => {
                      setConfirmArchiveId(null)
                      onSelectJob(item.id)
                    }}
                  >
                    <div className="cw-job-row1">
                      <JdMiniBadge />
                      <span className="cw-job-name" title={item.title}>
                        {item.title}
                      </span>
                    </div>
                    <div className="cw-job-row2">
                      <span className="cw-job-dept" title={item.department || '综合业务部'}>
                        {item.department || '综合业务部'}
                      </span>
                    </div>
                  </button>

                  <div className="cw-job-actions">
                    {isArchivedTab ? (
                      hr && (
                        <>
                          <button
                            type="button"
                            disabled={isBusy}
                            className="cw-job-icon-btn"
                            title={`恢复招聘：${item.title}`}
                            aria-label={`恢复岗位 ${item.title}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              onRestoreJob(item)
                            }}
                          >
                            <RotateCcw size={12} aria-hidden />
                          </button>
                          <button
                            type="button"
                            disabled={isBusy}
                            className="cw-job-icon-btn is-danger"
                            title={`彻底删除：${item.title}`}
                            aria-label={`彻底删除岗位 ${item.title}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setPendingDeleteJob(item)
                            }}
                          >
                            <Trash2 size={12} aria-hidden />
                          </button>
                        </>
                      )
                    ) : canManageJobs ? (
                      <>
                        <button
                          type="button"
                          className="cw-job-icon-btn"
                          title={`编辑岗位：${item.title}`}
                          aria-label={`编辑岗位 ${item.title}`}
                          onClick={(e) => {
                            e.stopPropagation()
                            setConfirmArchiveId(null)
                            onEditJob(item)
                          }}
                        >
                          <Pencil size={12} aria-hidden />
                        </button>
                        {hr && (
                          isConfirming ? (
                            <button
                              type="button"
                              disabled={isBusy}
                              className="cw-job-confirm-archive"
                              onClick={(e) => {
                                e.stopPropagation()
                                setConfirmArchiveId(null)
                                onArchiveJob(item)
                              }}
                            >
                              {isBusy ? '归档中…' : '确认归档'}
                            </button>
                          ) : (
                            <button
                              type="button"
                              disabled={isBusy}
                              className="cw-job-icon-btn is-danger"
                              title={`归档岗位：${item.title}`}
                              aria-label={`归档岗位 ${item.title}`}
                              onClick={(e) => {
                                e.stopPropagation()
                                setConfirmArchiveId(item.id)
                              }}
                            >
                              <Archive size={12} aria-hidden />
                            </button>
                          )
                        )}
                      </>
                    ) : null}
                  </div>
                </div>
              )
            })
          ) : (
            <div className="cw-jobs-empty">
              <p>
                {sourceJobs.length === 0
                  ? isArchivedTab
                    ? '暂无已归档岗位'
                    : '暂无在招岗位'
                  : '未找到匹配的岗位'}
              </p>
              {!isArchivedTab && sourceJobs.length === 0 && (
                <button type="button" className="button primary mt-2" onClick={onCreateJob}>
                  <Plus size={13} aria-hidden />
                  <span>新建招聘岗位</span>
                </button>
              )}
            </div>
          )}
        </div>
      </aside>

      {/* 右侧：像素锁定的当前岗位与候选人工作区（切换岗位时按钮、KPI 与表头零位移） */}
      <section className="cw-main-pane" aria-label="当前岗位候选人列表">
        <div className="cw-main-inner">
          {!job && !loading && !error ? (
            <div className="empty">
              {isArchivedTab
                ? '当前没有已归档岗位。归档后的岗位会保存在这里，支持随时恢复或彻底删除。'
                : '暂无招聘岗位，请点击左侧「新建」创建岗位 JD。'}
            </div>
          ) : (
            <>
              <header className="cw-head">
                <div className="cw-head-meta">
                  <p className="kicker">
                    {job
                      ? `${isArchivedTab ? '已归档 · ' : ''}${job.department || '综合业务部'} · 权重 ${weightLine}`
                      : '岗位与候选人'}
                  </p>
                  <h1 className="cw-title" title={job?.title ?? ''}>
                    {job?.title ?? '加载中…'}
                  </h1>
                  <p className="cw-caps-line" title={capsFullText}>
                    {capsFullText}
                  </p>
                </div>

                {job && (
                  <div className="cw-head-actions">
                    {isArchivedTab ? (
                      hr ? (
                        <>
                          <button
                            type="button"
                            className="button primary"
                            disabled={archivingJobId === job.id}
                            onClick={() => onRestoreJob(job)}
                          >
                            <RotateCcw size={13} aria-hidden />
                            <span>{archivingJobId === job.id ? '恢复中…' : '恢复招聘'}</span>
                          </button>
                          <button
                            type="button"
                            className="cw-btn-danger"
                            disabled={archivingJobId === job.id}
                            onClick={() => setPendingDeleteJob(job)}
                          >
                            <Trash2 size={13} aria-hidden />
                            <span>彻底删除</span>
                          </button>
                        </>
                      ) : (
                        <span className="cw-archived-readonly">已归档 · 只读档案</span>
                      )
                    ) : (
                      <>
                        {canManageJobs ? (
                          <button type="button" className="button" onClick={() => onEditJob(job)}>
                            编辑岗位与规则
                          </button>
                        ) : (
                          <button type="button" className="button" onClick={onRules}>
                            查看岗位标准
                          </button>
                        )}
                        {canManageJobs && (
                          <button type="button" className="button primary" onClick={onUpload}>
                            上传简历
                          </button>
                        )}
                      </>
                    )}
                  </div>
                )}
              </header>

              <div className="cw-kpi-bar" aria-label="候选人筛选漏斗统计">
                {metrics.map(([label, value]) => (
                  <div className="cw-kpi-item" key={label}>
                    <b>{loading ? '—' : value}</b>
                    <span>{label}</span>
                  </div>
                ))}
              </div>

              {error ? (
                <div className="empty" role="alert">
                  {error}{' '}
                  <button type="button" className="button" onClick={onRetry}>
                    重试
                  </button>
                </div>
              ) : (
                <section className="panel cw-table-panel" aria-label="候选人列表">
                  <div className="section-head cw-section-head">
                    <h2>候选人</h2>
                    <div className="filter cw-filter">
                      <input
                        ref={searchInputRef}
                        aria-label="搜索候选人"
                        type="search"
                        placeholder="搜索姓名、编号、技能或院校"
                        value={keyword}
                        onChange={(event) => setKeyword(event.target.value)}
                      />
                      <select
                        aria-label="推荐档位"
                        value={tier}
                        onChange={(event) => setTier(event.target.value)}
                      >
                        <option value="">全部推荐档位</option>
                        {Object.keys(tiers).map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                      <select
                        aria-label="招聘阶段"
                        value={stage}
                        onChange={(event) => setStage(event.target.value)}
                      >
                        <option value="">全部阶段</option>
                        {Object.entries(stages).map(([key, label]) => (
                          <option value={key} key={key}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div className="table-scroll cw-table-scroll" role="region" aria-label="候选人表格" tabIndex={0}>
                    <table className="cw-table">
                      <colgroup>
                        <col className="cw-col-check" />
                        <col className="cw-col-person" />
                        <col className="cw-col-score" />
                        <col className="cw-col-tier" />
                        <col className="cw-col-stage" />
                        <col className="cw-col-skills" />
                        <col className="cw-col-action" />
                      </colgroup>
                      <thead>
                        <tr>
                          <th scope="col">
                            <input
                              ref={selectAllRef}
                              type="checkbox"
                              aria-label="全选当前筛选结果中的候选人"
                              disabled={filtered.length === 0}
                              checked={allFilteredSelected}
                              onChange={(event) => handleToggleSelectAllFiltered(event.target.checked)}
                            />
                          </th>
                          <th scope="col">候选人</th>
                          <th scope="col" aria-sort={descending ? 'descending' : 'ascending'}>
                            <button
                              type="button"
                              className="cw-sort-btn"
                              onClick={() => setDescending(!descending)}
                            >
                              总分 {descending ? '↓' : '↑'}
                            </button>
                          </th>
                          <th scope="col">推荐档位</th>
                          <th scope="col">招聘阶段</th>
                          <th scope="col">匹配技能</th>
                          <th scope="col" className="cw-th-right">
                            核验
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {loading ? (
                          <tr>
                            <td className="empty" colSpan={7}>
                              正在加载当前岗位候选人…
                            </td>
                          </tr>
                        ) : filtered.length ? (
                          filtered.map((person) => {
                            const skillsText = person.matchedSkills.join(' / ') || '—'
                            const displayName = resolveCandidateName(person.realName, person.maskedName)
                            const badgeMeta = person.statusBadge ? STATUS_BADGE_META[person.statusBadge] : null
                            return (
                              <tr
                                key={person.id}
                                className="cw-row-clickable"
                                onClick={() => store.openDrawer(person.id)}
                              >
                                <td onClick={(event) => event.stopPropagation()}>
                                  <input
                                    type="checkbox"
                                    aria-label={`选择 ${displayName}`}
                                    checked={store.selectedCandidateIds.includes(person.id)}
                                    onChange={(event) =>
                                      store.toggleSelectCandidate(person.id, event.target.checked)
                                    }
                                  />
                                </td>
                                <td className="cw-cell-ellipsis">
                                  <strong className="block truncate" title={displayName}>
                                    {displayName}
                                  </strong>
                                  <small className="truncate" title={person.schoolPlaintext}>
                                    {person.schoolPlaintext}
                                  </small>
                                </td>
                                <td className="number">{score(person)}</td>
                                <td>
                                  <div className="flex flex-col items-start gap-1">
                                    <span className={`tier ${tiers[person.tier]}`}>{person.tier}</span>
                                    {badgeMeta && (
                                      <span
                                        className={`cw-status-pill is-${badgeMeta.variant}`}
                                        title={badgeMeta.label}
                                      >
                                        {badgeMeta.label}
                                      </span>
                                    )}
                                  </div>
                                </td>
                                <td className="cw-cell-ellipsis" title={stages[stageOf(person)]}>
                                  {stages[stageOf(person)]}
                                </td>
                                <td className="cw-cell-skills" title={skillsText}>
                                  {skillsText}
                                </td>
                                <td className="cw-td-right">
                                  <button
                                    type="button"
                                    className="cw-evidence-link"
                                    aria-label={`查看 ${displayName} 的原文依据`}
                                    onClick={(event) => {
                                      event.stopPropagation()
                                      store.openDrawer(person.id)
                                    }}
                                  >
                                    查看依据 ↗
                                  </button>
                                </td>
                              </tr>
                            )
                          })
                        ) : (
                          <tr>
                            <td className="empty" colSpan={7}>
                              {people.length ? '没有符合当前条件的候选人。' : '当前岗位暂无筛选结果。'}
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>

                  <div className="table-foot">
                    <span role="status">
                      共 {filtered.length} 位候选人{chosen.length ? ` · 已选 ${chosen.length} 位` : '（点击任意行即可核验简历依据）'}
                    </span>
                    {chosen.length > 0 && (
                      <div className="actions">
                        <button type="button" className="cw-evidence-link" onClick={store.clearSelection}>
                          取消选择
                        </button>
                        {hr && (
                          <>
                            <button type="button" className="button" onClick={() => onEmail('invite', chosen)}>
                              约面
                            </button>
                            <button type="button" className="button" onClick={() => onEmail('reject', chosen)}>
                              婉拒
                            </button>
                            <button type="button" className="button" onClick={() => onEmail('pass', chosen)}>
                              通知通过
                            </button>
                          </>
                        )}
                        {chosen.length >= 2 && chosen.length <= 5 && (
                          <button
                            type="button"
                            className="button"
                            onClick={() => setCompare(true)}
                          >
                            并排比较
                          </button>
                        )}
                        {chosen.length <= 5 && (
                          <button
                            type="button"
                            className="button primary"
                            onClick={() =>
                              store.openCopilotWithPrompt(
                                '比较我勾选的候选人，列出各自的优势、简历原文和待核实项。'
                              )
                            }
                          >
                            交给智能助手分析
                          </button>
                        )}
                        <Popover open={moreActionsOpen} onOpenChange={setMoreActionsOpen}>
                          <PopoverTrigger asChild>
                            <button
                              type="button"
                              className="button"
                              aria-label="更多批量操作"
                              disabled={busy}
                            >
                              <MoreHorizontal size={14} aria-hidden />
                              <span>更多</span>
                              <ChevronDown size={12} aria-hidden />
                            </button>
                          </PopoverTrigger>
                          <PopoverContent
                            side="top"
                            align="end"
                            sideOffset={6}
                            className="w-[180px] rounded-xl border border-[#e4e5e9] bg-white p-1 shadow-xl"
                          >
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setMoreActionsOpen(false)
                                void exportSelected(false)
                              }}
                              className="flex w-full items-center rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#18181b] hover:bg-[#f4f4f5]"
                            >
                              导出脱敏表格
                            </button>
                            {hr && (
                              <>
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => {
                                    setMoreActionsOpen(false)
                                    setPiiExport(true)
                                  }}
                                  className="flex w-full items-center rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#18181b] hover:bg-[#f4f4f5]"
                                >
                                  导出实名表格
                                </button>
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => {
                                    setMoreActionsOpen(false)
                                    void queueAction(chosen.map(({ id }) => id))
                                  }}
                                  className="flex w-full items-center rounded-lg px-2.5 py-1.5 text-left text-[12.5px] text-[#18181b] hover:bg-[#f4f4f5]"
                                >
                                  多模型交叉复核
                                </button>
                              </>
                            )}
                          </PopoverContent>
                        </Popover>
                      </div>
                    )}
                  </div>
                </section>
              )}

              {quarantined.length > 0 && (
                <details className="panel mt-4">
                  <summary className="section-head cursor-pointer">隔离区 · {quarantined.length} 份</summary>
                  <ul className="stack">
                    {quarantined.map((item) => (
                      <li key={item.id}>
                        <span>
                          {item.maskedFilename}
                          <small>{item.reasonText}</small>
                        </span>
                        {hr && (
                          <button
                            type="button"
                            className="button"
                            disabled={busy}
                            onClick={() => void queueAction([], item.id)}
                          >
                            重新筛选
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </div>
      </section>

      {sharedDialogs}
    </div>
  )
}
