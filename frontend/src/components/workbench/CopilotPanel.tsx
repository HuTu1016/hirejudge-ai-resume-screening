import * as React from 'react'
import { ArrowUp, Columns2, FileText, Plus, Search, Square } from 'lucide-react'
import { fetchCandidateDetail, streamCopilotChat } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { cn } from '@/lib/utils'
import type { CopilotActionCard, CopilotCitationItem, JobProfile } from '@/types/hirejudge'

function renderInlineTokens(
  text: string,
  citations: CopilotCitationItem[],
  onClickCitation: (citation: CopilotCitationItem) => void
): React.ReactNode[] {
  const citationByTag = new Map(citations.map((c) => [c.tag.toUpperCase(), c]))
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[E\d+\])/g)
  return parts.map((part, idx) => {
    if (!part) return null
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-ink-primary">
          {part.slice(2, -2)}
        </strong>
      )
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded-md bg-elevated-muted px-1.5 py-0.5 font-mono text-[11px] text-ink-primary"
        >
          {part.slice(1, -1)}
        </code>
      )
    }
    const evMatch = /^\[(E\d+)\]$/.exec(part)
    if (evMatch) {
      const tag = evMatch[1].toUpperCase()
      const hit = citationByTag.get(tag)
      if (hit) {
        return (
          <button
            key={idx}
            type="button"
            onClick={() => onClickCitation(hit)}
            title={`${hit.candidateCode} · ${hit.section}：${hit.quote}`}
            className="mx-0.5 inline-flex items-center rounded-full border border-calibrated-border bg-accent-soft px-1.5 py-0 font-mono text-[10px] font-semibold text-accent transition-colors hover:bg-accent hover:text-ink-on-accent"
          >
            {tag}
          </button>
        )
      }
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>
  })
}

function CopilotMarkdown({
  content,
  citations,
  onClickCitation,
}: {
  content: string
  citations: CopilotCitationItem[]
  onClickCitation: (citation: CopilotCitationItem) => void
}) {
  const lines = content.split(/\r?\n/)
  const blocks: React.ReactNode[] = []
  let i = 0

  while (i < lines.length) {
    const rawLine = lines[i]
    const trimmed = rawLine.trim()

    if (!trimmed) {
      i += 1
      continue
    }

    if (trimmed.startsWith('|') && i + 1 < lines.length && lines[i + 1].trim().includes('---')) {
      const headerCells = trimmed
        .split('|')
        .map((c) => c.trim())
        .filter((c, idx, arr) => !(idx === 0 && c === '') && !(idx === arr.length - 1 && c === ''))
      i += 2
      const bodyRows: string[][] = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        const rowCells = lines[i]
          .trim()
          .split('|')
          .map((c) => c.trim())
          .filter((c, idx, arr) => !(idx === 0 && c === '') && !(idx === arr.length - 1 && c === ''))
        bodyRows.push(rowCells)
        i += 1
      }
      blocks.push(
        <div
          key={`tbl-${i}`}
          className="my-2.5 overflow-x-auto rounded-control border border-border-subtle bg-surface"
        >
          <table className="w-full border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-border-subtle bg-canvas/80">
                {headerCells.map((h, ci) => (
                  <th key={ci} className="whitespace-nowrap px-2.5 py-2 font-semibold text-ink-primary">
                    {renderInlineTokens(h, citations, onClickCitation)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bodyRows.map((row, ri) => (
                <tr key={ri} className="border-b border-border-subtle last:border-b-0">
                  {row.map((cell, ci) => (
                    <td key={ci} className="px-2.5 py-2 align-top text-ink-secondary">
                      {renderInlineTokens(cell, citations, onClickCitation)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
      continue
    }

    const hMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed)
    if (hMatch) {
      blocks.push(
        <h4 key={`h-${i}`} className="mb-1 mt-3 text-[13px] font-semibold text-ink-primary first:mt-0">
          {renderInlineTokens(hMatch[2], citations, onClickCitation)}
        </h4>
      )
      i += 1
      continue
    }

    if (trimmed.startsWith('>')) {
      blocks.push(
        <blockquote
          key={`bq-${i}`}
          className="my-2 border-l-2 border-accent pl-3 text-[11px] text-ink-secondary"
        >
          {renderInlineTokens(trimmed.replace(/^>\s*/, ''), citations, onClickCitation)}
        </blockquote>
      )
      i += 1
      continue
    }

    if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      const items: string[] = []
      const ordered = /^\d+\.\s+/.test(trimmed)
      while (
        i < lines.length &&
        ((ordered && /^\d+\.\s+/.test(lines[i].trim())) || (!ordered && /^[-*]\s+/.test(lines[i].trim())))
      ) {
        items.push(lines[i].trim().replace(ordered ? /^\d+\.\s+/ : /^[-*]\s+/, ''))
        i += 1
      }
      const ListTag = ordered ? 'ol' : 'ul'
      blocks.push(
        <ListTag
          key={`list-${i}`}
          className={cn(
            'my-2 space-y-1 pl-4 text-xs leading-relaxed text-ink-secondary',
            ordered ? 'list-decimal' : 'list-disc'
          )}
        >
          {items.map((it, li) => (
            <li key={li}>{renderInlineTokens(it, citations, onClickCitation)}</li>
          ))}
        </ListTag>
      )
      continue
    }

    blocks.push(
      <p key={`p-${i}`} className="my-1.5 text-xs leading-relaxed text-ink-secondary first:mt-0">
        {renderInlineTokens(trimmed, citations, onClickCitation)}
      </p>
    )
    i += 1
  }

  return <div className="space-y-0.5">{blocks}</div>
}

interface Turn {
  question: string
  content: string
  jobId: string | null
  citations: CopilotCitationItem[]
  actions: CopilotActionCard[]
  status?: string
  error?: string
}

interface Thread {
  id: string
  title: string
  sessionId: string | null
  context?: { jobId: string | null; candidateId: string | null; candidateCode: string | null }
  turns: Turn[]
}

interface CopilotProps {
  visible: boolean
  jobs: JobProfile[]
  activeCandidateCode: string | null
  newChat: number
  requestedThread: { id: string } | null
  onThreads: (threads: Pick<Thread, 'id' | 'title'>[], active: string | null) => void
  onUpload: (files: File[], jobId: string | null) => void
  onOfferAction: () => void
}

const starters = [
  { icon: Columns2, label: '对比岗位的前三位候选人', text: '对比当前岗位评分前三位候选人的核心能力、简历证据和待核实事项。' },
  { icon: Search, label: '找出需要人工复核的简历', text: '找出当前岗位建议人工复核的简历，结合证据说明原因。' },
  { icon: Columns2, label: '看看招聘卡在哪一步', text: '分析当前岗位的招聘漏斗，说明可能的瓶颈。' },
  { icon: FileText, label: '核查一条评分的原文依据', text: '核查当前岗位首位候选人的评分依据，列出简历原文引用。' },
]

/** 招聘智能体工作区，按当前视角保留短期会话并消费后端 SSE。 */
export function CopilotPanel({ visible, jobs, activeCandidateCode, newChat, requestedThread, onThreads, onUpload, onOfferAction }: CopilotProps) {
  const store = useWorkbenchStore()
  const [threads, setThreads] = React.useState<Thread[]>([])
  const [active, setActive] = React.useState<string | null>(null)
  const [input, setInput] = React.useState('')
  const [jobScope, setJobScope] = React.useState<string | null>(null)
  const [streaming, setStreaming] = React.useState<string | null>(null)
  const [dragging, setDragging] = React.useState(false)
  const stream = React.useRef<AbortController | null>(null)
  const inputRef = React.useRef<HTMLTextAreaElement>(null)
  const fileRef = React.useRef<HTMLInputElement>(null)
  const end = React.useRef<HTMLDivElement>(null)
  const depth = React.useRef(0)
  const threadSequence = React.useRef(0)
  const current = threads.find((thread) => thread.id === active)
  const retainedContext = jobScope === null ? current?.context : undefined
  const jobId = retainedContext ? retainedContext.jobId : jobScope === '' ? null : jobScope ?? store.activeJobId ?? jobs[0]?.id ?? null

  React.useEffect(() => () => stream.current?.abort(), [])

  React.useEffect(() => {
    stream.current?.abort()
    setStreaming(null)
    setActive(null)
    setInput('')
    setJobScope(null)
    if (newChat) inputRef.current?.focus()
  }, [newChat])

  React.useEffect(() => {
    if (requestedThread) {
      setActive(requestedThread.id)
      setInput('')
      setJobScope(null)
    }
  }, [requestedThread])

  React.useEffect(() => {
    onThreads(threads.map(({ id, title }) => ({ id, title })), active)
  }, [threads, active, onThreads])

  React.useEffect(() => {
    if (visible && current?.turns.length && !store.activeCandidateId) end.current?.scrollIntoView({ block: 'nearest' })
  }, [current, visible, store.activeCandidateId])

  /** 发起当前岗位、选中候选人或全局范围的问答。 */
  async function send(raw: string, useDrawerContext = false) {
    const text = raw.trim().slice(0, 2000)
    if (!text || stream.current) return
    const role = store.role
    const viewEpoch = store.viewEpoch
    const candidateId = useDrawerContext ? store.activeCandidateId : retainedContext?.candidateId ?? null
    const targetJob = useDrawerContext ? store.activeJobId : jobId
    const context = { jobId: targetJob, candidateId, candidateCode: useDrawerContext ? activeCandidateCode : retainedContext?.candidateCode ?? null }
    const id = current?.id ?? 'thread-' + ++threadSequence.current
    const index = current?.turns.length ?? 0
    const controller = new AbortController()
    stream.current = controller
    if (useDrawerContext) {
      setJobScope(null)
      if (candidateId) store.closeDrawer()
    }
    const initial: Turn = { question: text, content: '', jobId: targetJob, citations: [], actions: [], status: '正在查询招聘数据…' }
    setActive(id)
    setInput('')
    setStreaming(id)
    setThreads((previous) => current
      ? previous.map((thread) => thread.id === id ? { ...thread, context, turns: [...thread.turns, initial] } : thread)
      : [{ id, sessionId: null, title: text.slice(0, 30), context, turns: [initial] }, ...previous])

    const inSameView = () => useWorkbenchStore.getState().viewEpoch === viewEpoch
    const updateTurn = (update: (turn: Turn) => Turn, sessionId?: string) => {
      if (!inSameView()) return
      setThreads((previous) => previous.map((thread) => thread.id !== id ? thread : {
        ...thread, sessionId: sessionId ?? thread.sessionId,
        turns: thread.turns.map((turn, position) => position === index ? update(turn) : turn),
      }))
    }
    try {
      await streamCopilotChat({
        sessionId: current?.sessionId ?? null,
        message: text,
        scope: candidateId ? 'candidate' : targetJob ? 'job' : 'global',
        jobId: targetJob,
        candidateId,
        selectedCandidateIds: targetJob && targetJob === store.activeJobId ? store.selectedCandidateIds.slice(0, 5) : [],
      }, { roleMode: role, viewEpoch, signal: controller.signal }, {
        onStatus: (_, status) => updateTurn((turn) => ({ ...turn, status })),
        onDelta: (chunk) => updateTurn((turn) => ({ ...turn, status: undefined, content: turn.content + chunk })),
        onCitations: (citations) => updateTurn((turn) => ({ ...turn, citations })),
        onActionCard: (action) => updateTurn((turn) => ({ ...turn, actions: [...turn.actions, action] })),
        onDone: (meta) => updateTurn((turn) => ({ ...turn, status: undefined }), meta.sessionId),
      })
    } catch (error) {
      updateTurn((turn) => ({ ...turn, status: undefined, error: controller.signal.aborted ? '已停止生成。' : error instanceof Error ? error.message : '问答请求失败。' }))
    } finally {
      if (stream.current === controller) {
        stream.current = null
        setStreaming(null)
        updateTurn((turn) => ({ ...turn, status: undefined }))
      }
    }
  }

  React.useEffect(() => {
    if (!visible || !store.copilotPendingPrompt || streaming) return
    const prompt = store.copilotPendingPrompt
    store.consumeCopilotPendingPrompt()
    void send(prompt, true)
  })

  /** 全局会话的引用先定位所属岗位，再打开后端证据详情。 */
  async function openCitation(citation: CopilotCitationItem, sourceJob: string | null) {
    if (store.overrideDirty) return store.showToast('请先完成或放弃当前校准草稿。')
    const epoch = store.viewEpoch
    try {
      let id = sourceJob
      for (const job of id ? [] : jobs) {
        if (useWorkbenchStore.getState().viewEpoch !== epoch) return
        try {
          await fetchCandidateDetail(job.id, citation.candidateId, { roleMode: store.role, viewEpoch: epoch })
          id = job.id
          break
        } catch { /* 全局引用可能属于下一个岗位。 */ }
      }
      if (!id) throw new Error('找不到引用所属岗位。')
      if (useWorkbenchStore.getState().viewEpoch !== epoch) return
      if (store.activeJobId !== id) store.setActiveJobId(id)
      store.openDrawer(citation.candidateId)
      store.setDrawerTab('left')
      store.setActiveEvidenceIndex(citation.index)
    } catch {
      if (useWorkbenchStore.getState().viewEpoch === epoch) store.showToast('无法定位这条原文证据，请检查岗位数据后重试。')
    }
  }

  /** 后端动作卡进入既有人工确认流程。 */
  function openAction(card: CopilotActionCard, sourceJob: string | null) {
    if (store.role !== 'hr_admin') return
    if (store.overrideDirty) return store.showToast('请先完成或放弃当前校准草稿。')
    if (card.cardType === 'open_talent_pool') return store.setActiveWorkspaceView('talent_pool')
    if (card.cardType === 'open_offer_center') return onOfferAction()
    const target = typeof card.payload.jobId === 'string' ? card.payload.jobId : sourceJob
    const ids = Array.isArray(card.payload.candidateIds) ? card.payload.candidateIds.filter((id): id is string => typeof id === 'string') : []
    if (!target || !ids.length) return store.showToast('草稿缺少可确认的岗位或候选人。')
    if (store.activeJobId !== target) store.setActiveJobId(target)
    const mode = card.payload.mode
    store.requestOpenBatchEmailFromCopilot(mode === 'reject' || mode === 'pass' ? mode : 'invite', ids)
  }

  const composer = <form className={cn('composer', dragging && 'is-drop-target')} onSubmit={(event) => { event.preventDefault(); void send(input) }}
    onDragEnter={(event) => { if (!event.dataTransfer.types.includes('Files')) return; event.preventDefault(); depth.current++; setDragging(true) }}
    onDragOver={(event) => { if (event.dataTransfer.types.includes('Files')) { event.preventDefault(); event.dataTransfer.dropEffect = 'copy' } }}
    onDragLeave={() => { depth.current = Math.max(0, depth.current - 1); if (!depth.current) setDragging(false) }}
    onDrop={(event) => { if (!event.dataTransfer.files.length) return; event.preventDefault(); depth.current = 0; setDragging(false); onUpload(Array.from(event.dataTransfer.files), jobId) }}>
    <label className="sr" htmlFor="agent-prompt">向招聘智能体提问</label>
    <textarea id="agent-prompt" ref={inputRef} value={input} rows={2} maxLength={2000} placeholder="例如：这批简历中，哪些需要优先复核？" onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => {
      if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) { event.preventDefault(); void send(input) }
    }} />
    <div className="composer-drop"><button type="button" className="drop-trigger" onClick={() => fileRef.current?.click()} aria-label="选择简历进行批量筛选"><span className="drop-plus" aria-hidden><Plus size={16} /></span><span>批量拖拽简历到此处进行筛选</span></button>
      <input ref={fileRef} type="file" hidden multiple accept=".pdf,.docx,.txt" onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ''; onUpload(files, jobId) }} /></div>
    <div className="composer-tools"><select className="scope scope-select" value={retainedContext?.candidateId ? 'candidate' : jobId ?? ''} aria-label="提问范围" onChange={(event) => setJobScope(event.target.value === 'candidate' ? null : event.target.value)}>{retainedContext?.candidateId && <option value="candidate">{retainedContext.candidateCode ?? '当前候选人'}</option>}<option value="">全部岗位</option>{jobs.map((job) => <option value={job.id} key={job.id}>{job.title}</option>)}</select>
      {streaming === active && streaming ? <button className="send" type="button" aria-label="停止生成" onClick={() => stream.current?.abort()}><Square className="icon" /></button> : <button className="send" type="submit" aria-label="发送提问" disabled={Boolean(streaming) || !input.trim()}><ArrowUp className="icon" /></button>}</div>
  </form>

  return <section className={cn('agent', !current && 'is-home')} hidden={!visible} aria-label="招聘智能体">
    {current ? <><div className="thread"><h1>{current.title}</h1>{current.turns.map((turn, index) => <article className="turn" key={index}>
      <p className="question">{turn.question}</p><div className="answer"><div className="answer-title"><span className="brand-mark" aria-hidden />招聘智能体</div>
        {turn.status && <p className="thinking" role="status">{turn.status}</p>}
        {turn.content && <CopilotMarkdown content={turn.content} citations={turn.citations} onClickCitation={(citation) => void openCitation(citation, turn.jobId)} />}
        {turn.error && <p role="alert">{turn.error}</p>}
        {turn.citations.length > 0 && <div className="citations" aria-label="原文引用">{turn.citations.map((citation) => <button key={`${citation.tag}-${citation.candidateId}`} type="button" className="citation" title={citation.quote} onClick={() => void openCitation(citation, turn.jobId)}>{citation.candidateCode} · [{citation.tag}] ↗</button>)}</div>}
        {turn.actions.map((card, position) => <section className="action-card" key={position}><strong>{card.title}</strong><p>{card.description}</p><button className="button" onClick={() => openAction(card, turn.jobId)}>{card.buttonLabel}</button></section>)}
      </div></article>)}<div ref={end} /></div><div className="chat-compose">{composer}<p className="agent-foot">AI 答复用于辅助复核，招聘决定由人工确认。</p></div></> : <><div className="agent-home"><div className="welcome"><span className="agent-mark" aria-hidden /><p className="kicker">招聘智能体</p><h1>今天想推进哪项招聘？</h1><p>从筛选结果到简历原文，直接问，逐条核实。</p></div>{composer}
      <section className="suggestions" aria-label="建议提问"><h2>试试这些任务</h2><div className="starter-grid">{starters.map(({ icon: Icon, label, text }) => <button className="starter" type="button" key={label} disabled={Boolean(streaming)} onClick={() => void send(text)}><Icon className="icon p-1" aria-hidden /><span>{label}</span><span className="icon" aria-hidden>↗</span></button>)}</div></section></div><p className="agent-foot">AI 答复用于辅助复核，招聘决定由人工确认。</p></>}
  </section>
}
