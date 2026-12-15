import * as React from 'react'
import { useQueries } from '@tanstack/react-query'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { downloadExportExcel, fetchCandidateDetail, forceRescreenQuarantined, triggerMultiModelArbitration } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { CandidateSummary, FunnelStats, JobProfile, PipelineStage, QuarantineDocument, RecommendationTier } from '@/types/hirejudge'
import type { BatchEmailMode } from './BatchEmailDialog'
import { formatCandidateLabel, formatDisplayText } from '@/utils/formatters'

const stages: Record<PipelineStage, string> = {
  screened: '初筛待处理', interview_invited: '已约面', interview_passed: '面试通过',
  interview_rejected: '已淘汰', offer_approval: 'Offer 审批中', offer_ready: 'Offer 待发', offer_sent: 'Offer 已发',
}
const tiers: Record<RecommendationTier, string> = { 强烈推荐: 'good', 建议复核: 'review', 不予推荐: 'low' }
const columns: { label: string; stages: PipelineStage[] }[] = [
  { label: '初筛', stages: ['screened'] }, { label: '面试', stages: ['interview_invited'] },
  { label: '面试通过', stages: ['interview_passed'] }, { label: 'Offer', stages: ['offer_approval', 'offer_ready', 'offer_sent'] },
]
const dimensions = { skill: '技能', project: '项目', experience: '经历', education: '学历' } as const
const score = (candidate: CandidateSummary) => candidate.overrideScore ?? candidate.aiScore
const stageOf = (candidate: CandidateSummary) => candidate.pipelineStage ?? 'screened'

interface Props {
  pipeline: boolean
  job: JobProfile | null
  people: CandidateSummary[]
  funnel: FunnelStats | null
  quarantined: QuarantineDocument[]
  loading: boolean
  error: string | null
  searchInputRef: React.RefObject<HTMLInputElement>
  onRetry: () => void
  onUpload: () => void
  onRules: () => void
  onEditJob?: () => void
  onEmail: (mode: BatchEmailMode, candidates: CandidateSummary[]) => void
}

/** 岗位候选人表及招聘阶段看板，共用正式评估、邮件和批处理接口。 */
export function CandidateWorkspace({ pipeline, job, people, funnel, quarantined, loading, error, searchInputRef, onRetry, onUpload, onRules, onEditJob, onEmail }: Props) {
  const store = useWorkbenchStore()
  const [keyword, setKeyword] = React.useState('')
  const [tier, setTier] = React.useState('')
  const [stage, setStage] = React.useState('')
  const [descending, setDescending] = React.useState(true)
  const [compare, setCompare] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [piiExport, setPiiExport] = React.useState(false)
  const hr = store.role === 'hr_admin'
  const chosen = people.filter((person) => store.selectedCandidateIds.includes(person.id))
  const context = { roleMode: store.role, viewEpoch: store.viewEpoch }
  const details = useQueries({ queries: chosen.slice(0, 5).map((person) => ({
    queryKey: ['candidateDetail', person.id, job?.id, store.role, store.viewEpoch], enabled: compare && Boolean(job),
    meta: { sensitivity: hr ? 'admin_only' : 'blind' },
    queryFn: ({ signal }: { signal: AbortSignal }) => fetchCandidateDetail(job!.id, person.id, { ...context, signal }),
  })) })

  /** 调用筛选队列动作，并在离开授权视角后丢弃回执。 */
  async function queueAction(candidateIds: string[], docId?: string) {
    if (!job || !hr || busy) return
    setBusy(true)
    try {
      const result = docId
        ? await forceRescreenQuarantined(job.id, docId, context)
        : await triggerMultiModelArbitration(job.id, candidateIds, context)
      if (useWorkbenchStore.getState().viewEpoch !== context.viewEpoch) return
      store.addBatchId(result.batchId)
      store.setActiveWorkspaceView('queue')
    } catch (failure) {
      if (useWorkbenchStore.getState().viewEpoch === context.viewEpoch) store.showToast(failure instanceof Error ? failure.message : '筛选任务提交失败。')
    } finally { setBusy(false) }
  }

  /** 从正式接口获取表格，敏感版下载由 HR 单独确认。 */
  async function exportSelected(includePii: boolean) {
    if (!job || busy || !chosen.length) return
    setPiiExport(false)
    setBusy(true)
    try {
      const blob = await downloadExportExcel(job.id, chosen.map(({ id }) => id), includePii, context)
      if (useWorkbenchStore.getState().viewEpoch !== context.viewEpoch) return
      const url = URL.createObjectURL(blob)
      store.registerObjectUrl(url)
      const link = document.createElement('a')
      link.href = url
      link.download = 'HireJudge-候选人.xlsx'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    } catch (failure) {
      if (useWorkbenchStore.getState().viewEpoch === context.viewEpoch) store.showToast(failure instanceof Error ? failure.message : '导出失败。')
    } finally { setBusy(false) }
  }

  /** 根据真实招聘阶段进入对应待办。 */
  function next(person: CandidateSummary) {
    const phase = stageOf(person)
    if (store.overrideDirty) return store.showToast('请先完成或放弃当前校准草稿。')
    if (!hr || !job) return store.openDrawer(person.id)
    if (phase === 'screened') return onEmail('invite', [person])
    if (phase === 'interview_passed') return store.openOfferDraftForCandidate({ jobId: job.id, candidateId: person.id, candidateCode: person.maskedName, jobTitle: job.title })
    if (phase.startsWith('offer_')) return store.setOfferCenterDialogOpen(true)
    store.openDrawer(person.id)
  }

  const filtered = people.filter((person) => (!tier || person.tier === tier) && (!stage || stageOf(person) === stage) &&
    [person.maskedName, formatCandidateLabel(person.maskedName), person.schoolPlaintext, person.aiSummary, ...person.matchedSkills].join(' ').toLowerCase().includes(keyword.trim().toLowerCase()))
    .sort((a, b) => descending ? score(b) - score(a) : score(a) - score(b))
  const metrics = funnel ? [['候选人', funnel.totalCount], ['强烈推荐', funnel.recommendedCount], ['建议复核', funnel.reviewCount], ['隔离待处理', funnel.quarantinedCount]] : []
  const heading = pipeline ? '招聘进度' : job?.title ?? '岗位与候选人'
  const nextLabel: Record<string, string> = { screened: '准备约面', interview_invited: '录入面试反馈', interview_passed: '发起定薪', offer_approval: '查看审批', offer_ready: '前往发送', offer_sent: '查看结果' }

  return <div className="page"><header className="page-head"><div><p className="kicker">{pipeline ? job?.title ?? '工作区' : '岗位与候选人'}</p><h1>{heading}</h1>{job && <p>{pipeline ? '查看候选人阶段和当前可以推进的下一步。' : job.capabilities.join(' / ')}</p>}</div>
    {job && <div className="actions">{pipeline ? <button className="button" onClick={() => store.setOfferCenterDialogOpen(true)}>Offer 审批</button> : <>{onEditJob && <button className="button" onClick={onEditJob}>编辑岗位</button>}<button className="button" onClick={onRules}>岗位规则</button><button className="button primary" onClick={onUpload}>上传简历</button></>}</div>}
  </header>
    {loading ? <p role="status" className="empty">正在加载岗位与候选人…</p> : error ? <div className="empty" role="alert">{error} <button className="button" onClick={onRetry}>重试</button></div> : !job ? <div className="empty">暂无招聘岗位。{hr && <button className="button" onClick={() => store.setJobCreateDialogOpen(true)}>新建岗位</button>}</div> : pipeline ? <div className="pipeline">{columns.map((column) => {
      const items = people.filter((person) => column.stages.includes(stageOf(person)))
      return <section className="lane" key={column.label}><h2>{column.label}<span>{items.length} 人</span></h2>{items.length ? items.map((person) => <article className="lane-card" key={person.id}><div className="lane-title"><strong>{formatCandidateLabel(person.maskedName)}</strong><span className={`tier ${tiers[person.tier]}`}>{person.tier}</span></div><p>{stages[stageOf(person)]} · {score(person)} 分</p><button className="link" onClick={() => next(person)}>{hr ? nextLabel[stageOf(person)] : '核对简历依据'} ↗</button></article>) : <p className="empty">暂无候选人</p>}</section>
    })}</div> : <>
      <div className="summary-bar">{metrics.map(([label, value]) => <div className="metric" key={label}><b>{value}</b><span>{label}</span></div>)}</div>
      <section className="panel" aria-label="候选人列表"><div className="section-head"><h2>候选人</h2><div className="filter"><input ref={searchInputRef} aria-label="搜索候选人" type="search" placeholder="搜索编号、技能或院校" value={keyword} onChange={(event) => setKeyword(event.target.value)} /><select aria-label="推荐档位" value={tier} onChange={(event) => setTier(event.target.value)}><option value="">全部推荐档位</option>{Object.keys(tiers).map((value) => <option key={value}>{value}</option>)}</select><select aria-label="招聘阶段" value={stage} onChange={(event) => setStage(event.target.value)}><option value="">全部阶段</option>{Object.entries(stages).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></div></div>
      <div className="table-scroll" role="region" aria-label="候选人表格" tabIndex={0}><table><thead><tr><th scope="col">选择</th><th scope="col">候选人</th><th scope="col" aria-sort={descending ? 'descending' : 'ascending'}><button className="link" onClick={() => setDescending(!descending)}>总分 {descending ? '↓' : '↑'}</button></th><th scope="col">推荐档位</th><th scope="col">招聘阶段</th><th scope="col">匹配技能</th><th scope="col">原文</th></tr></thead><tbody>{filtered.length ? filtered.map((person) => <tr key={person.id}><td><input type="checkbox" aria-label={`选择 ${formatCandidateLabel(person.maskedName)}`} checked={store.selectedCandidateIds.includes(person.id)} onChange={(event) => store.toggleSelectCandidate(person.id, event.target.checked)} /></td><td><strong>{formatCandidateLabel(person.maskedName)}</strong><small>{person.schoolPlaintext}</small></td><td className="number">{score(person)}</td><td><span className={`tier ${tiers[person.tier]}`}>{person.tier}</span></td><td>{stages[stageOf(person)]}</td><td>{person.matchedSkills.join(' / ') || '—'}</td><td><button className="link" aria-label={`查看 ${formatCandidateLabel(person.maskedName)} 的原文依据`} onClick={() => store.openDrawer(person.id)}>查看依据 ↗</button></td></tr>) : <tr><td className="empty" colSpan={7}>{people.length ? '没有符合当前条件的候选人。' : '当前岗位暂无筛选结果。'}</td></tr>}</tbody></table></div>
      <div className="table-foot"><span role="status">显示 {filtered.length} 位候选人{chosen.length ? ` · 已选 ${chosen.length} 位` : ''}</span><div className="actions">
        {chosen.length > 0 && <><button className="link" onClick={store.clearSelection}>清除已选</button><button className="button" disabled={busy} onClick={() => void exportSelected(false)}>导出脱敏表格</button>{hr && <><button className="button" onClick={() => setPiiExport(true)} disabled={busy}>导出实名表格</button><button className="button" disabled={busy} onClick={() => void queueAction(chosen.map(({ id }) => id))}>三模型复评</button><button className="button" onClick={() => onEmail('invite', chosen)}>约面</button><button className="button" onClick={() => onEmail('reject', chosen)}>婉拒</button><button className="button" onClick={() => onEmail('pass', chosen)}>通知通过</button></>}</>}
        <button className="button" disabled={chosen.length < 2 || chosen.length > 5} title="选择 2 至 5 位候选人" onClick={() => setCompare(true)}>并排比较</button><button className="button primary" disabled={!chosen.length || chosen.length > 5} onClick={() => store.openCopilotWithPrompt('比较我勾选的候选人，列出各自的优势、简历原文和待核实项。')}>交给智能体分析</button></div></div></section>
      {quarantined.length > 0 && <details className="panel mt-4"><summary className="section-head cursor-pointer">隔离区 · {quarantined.length} 份</summary><ul className="stack">{quarantined.map((item) => <li key={item.id}><span>{item.maskedFilename}<small>{item.reasonText}</small></span>{hr && <button className="button" disabled={busy} onClick={() => void queueAction([], item.id)}>重新筛选</button>}</li>)}</ul></details>}
    </>}
    <Dialog open={compare} onOpenChange={setCompare}><DialogContent className="max-w-[min(92vw,900px)]"><DialogHeader><DialogTitle>并排比较候选人</DialogTitle></DialogHeader><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th scope="col">维度</th>{chosen.map((person) => <th key={person.id} scope="col" className="p-2">{formatCandidateLabel(person.maskedName)}</th>)}</tr></thead><tbody><tr><th scope="row">总分</th>{chosen.map((person) => <td key={person.id} className="p-2">{score(person)}</td>)}</tr>{Object.entries(dimensions).map(([key, label]) => <tr key={key}><th scope="row">{label}</th>{details.map((detail, index) => <td key={chosen[index].id} className="p-2">{detail.data?.dimensionScores[key as keyof typeof dimensions] ?? (detail.isError ? '加载失败' : '加载中')}</td>)}</tr>)}<tr><th scope="row">评估摘要</th>{chosen.map((person) => <td key={person.id} className="min-w-36 p-2">{formatDisplayText(person.aiSummary)}</td>)}</tr></tbody></table></div></DialogContent></Dialog>
    <Dialog open={piiExport} onOpenChange={setPiiExport}><DialogContent><DialogHeader><DialogTitle>确认导出实名候选人信息</DialogTitle></DialogHeader><p>表格可能包含姓名和联系方式。请确认文件用途。</p><button className="rounded-md bg-slate-800 px-4 py-2 text-white" onClick={() => void exportSelected(true)}>确认导出</button></DialogContent></Dialog>
  </div>
}
