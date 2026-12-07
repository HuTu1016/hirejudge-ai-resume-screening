import * as React from 'react'
import {
  ArrowUp,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronRight,
  Columns2,
  Download,
  FileSpreadsheet,
  Globe,
  Paperclip,
  Plus,
  RotateCcw,
  ShieldAlert,
  Square,
  X,
} from 'lucide-react'
import {
  fetchCandidateDetail,
  resumeAgentRunStream,
  streamAgentChat,
  undoAgentAction,
  uploadAgentFile,
} from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { cn } from '@/lib/utils'
import type {
  AgentActionExecuted,
  AgentApprovalRequest,
  AgentPlanItem,
  AgentUploadedFile,
  CopilotCitationItem,
  JobProfile,
} from '@/types/hirejudge'

function renderInlineTokens(
  text: string,
  citations: CopilotCitationItem[],
  onClickCitation: (citation: CopilotCitationItem) => void
): React.ReactNode[] {
  const citationByTag = new Map(citations.map((c) => [c.tag.toUpperCase(), c]))
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[E\d+\]|\/api\/v1\/agent\/files\/[0-9a-f-]+\/download)/gi)
  return parts.map((part, idx) => {
    if (!part) return null
    if (part.startsWith('/api/v1/agent/files/') && part.endsWith('/download')) {
      return (
        <a
          key={idx}
          href={part}
          download
          className="mx-1 inline-flex items-center gap-1 rounded-md border border-border-subtle bg-elevated-muted px-2 py-0.5 text-[11px] font-medium text-accent hover:underline"
        >
          <Download size={12} aria-hidden />
          下载导出文件
        </a>
      )
    }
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

interface TraceEntry {
  kind: 'agent' | 'tool'
  agent: string
  name: string
  summary: string
  ok?: boolean
  latencyMs?: number
}

interface ApprovalStateItem extends AgentApprovalRequest {
  resolved?: 'approved' | 'rejected' | 'edited'
  resolving?: boolean
}

interface Turn {
  question: string
  attachedFiles: AgentUploadedFile[]
  content: string
  jobId: string | null
  plan: AgentPlanItem[]
  trace: TraceEntry[]
  approvals: ApprovalStateItem[]
  executed: AgentActionExecuted[]
  citations: CopilotCitationItem[]
  status?: string
  error?: string
}

interface Thread {
  id: string
  title: string
  backendThreadId: string | null
  context?: { jobId: string | null; candidateId: string | null; candidateCode: string | null }
  turns: Turn[]
}

interface CopilotProps {
  visible: boolean
  jobs: JobProfile[]
  activeCandidateCode: string | null
  newChat: number
  requestedThread: { id: string } | null
  onThreads: (threads: (Pick<Thread, 'id' | 'title'> & { streaming?: boolean })[], active: string | null) => void
  onUpload: (files: File[], jobId: string | null) => void
  onOfferAction: () => void
  onDataMutated?: () => void
}

const RISK_BADGE_MAP: Record<string, { text: string; cls: string }> = {
  write_internal: { text: '内部可补偿写操作', cls: 'bg-blue-500/10 text-blue-700 border-blue-200' },
  write_external: { text: '对外发送操作', cls: 'bg-amber-500/10 text-amber-700 border-amber-200' },
  privileged: { text: '特权合规敏感操作', cls: 'bg-rose-500/10 text-rose-700 border-rose-200' },
}

function ApprovalCardView({
  item,
  disabled,
  onDecide,
}: {
  item: ApprovalStateItem
  disabled: boolean
  onDecide: (decision: 'approve' | 'reject' | 'edit', editedArgs?: Record<string, unknown>) => void
}) {
  const [editing, setEditing] = React.useState(false)
  const [draftArgs, setDraftArgs] = React.useState<Record<string, string>>(() => {
    const init: Record<string, string> = {}
    for (const field of item.editableFields || []) {
      const v = item.args?.[field]
      init[field] = v === undefined || v === null ? '' : String(v)
    }
    return init
  })

  const riskMeta = RISK_BADGE_MAP[item.risk] ?? {
    text: item.risk,
    cls: 'bg-elevated-muted text-ink-secondary border-border-subtle',
  }

  const commitEdit = () => {
    const parsed: Record<string, unknown> = {}
    for (const [k, rawVal] of Object.entries(draftArgs)) {
      const orig = item.args?.[k]
      if (typeof orig === 'number') {
        const n = Number(rawVal)
        parsed[k] = Number.isFinite(n) ? n : orig
      } else if (typeof orig === 'boolean') {
        parsed[k] = rawVal === 'true'
      } else {
        parsed[k] = rawVal
      }
    }
    onDecide('edit', parsed)
  }

  return (
    <section
      className="my-2.5 rounded-lg border border-border-subtle bg-surface p-3.5 text-xs shadow-sm"
      aria-label={`待审批操作：${item.label}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldAlert size={15} className="text-amber-600" aria-hidden />
          <strong className="text-[13px] font-semibold text-ink-primary">{item.label}</strong>
        </div>
        <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-medium', riskMeta.cls)}>
          {riskMeta.text}
        </span>
      </div>

      {item.reasonHint && (
        <p className="mt-1.5 text-[11px] text-ink-tertiary">{item.reasonHint}</p>
      )}

      <dl className="mt-2.5 grid grid-cols-1 gap-1.5 rounded-md bg-canvas/70 p-2.5 sm:grid-cols-2">
        {Object.entries(item.preview || {}).map(([k, v]) => (
          <div key={k} className="min-w-0">
            <dt className="text-[10px] text-ink-tertiary">{k}</dt>
            <dd className="truncate font-medium text-ink-primary">{String(v ?? '-')}</dd>
          </div>
        ))}
      </dl>

      {editing && item.editableFields.length > 0 && !item.resolved && (
        <div className="mt-2.5 grid gap-2 rounded-md border border-border-subtle p-2.5">
          {item.editableFields.map((field) => (
            <label key={field} className="grid gap-1 text-[11px] text-ink-secondary">
              <span>修改 {field}</span>
              <input
                type="text"
                aria-invalid="false"
                value={draftArgs[field] ?? ''}
                onChange={(e) => setDraftArgs((prev) => ({ ...prev, [field]: e.target.value }))}
                className="apple-input rounded border border-border-subtle px-2 py-1 text-xs text-ink-primary"
              />
            </label>
          ))}
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {item.resolved ? (
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-secondary">
            <CheckCircle2 size={13} className="text-emerald-600" aria-hidden />
            {item.resolved === 'rejected'
              ? '已人工拒绝执行'
              : item.resolved === 'edited'
                ? '已修改参数并批准执行'
                : '已批准执行'}
          </span>
        ) : (
          <>
            {!editing ? (
              <button
                type="button"
                disabled={disabled || item.resolving}
                onClick={() => onDecide('approve')}
                className="rounded-md bg-[#1558a7] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                {item.resolving ? '正在恢复执行…' : '批准执行'}
              </button>
            ) : (
              <button
                type="button"
                disabled={disabled || item.resolving}
                onClick={commitEdit}
                className="rounded-md bg-[#1558a7] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                {item.resolving ? '正在提交…' : '保存修改并批准'}
              </button>
            )}

            {item.editableFields.length > 0 && (
              <button
                type="button"
                disabled={disabled || item.resolving}
                onClick={() => setEditing((v) => !v)}
                className="rounded-md border border-border-subtle px-2.5 py-1.5 text-xs text-ink-primary hover:bg-elevated-muted disabled:opacity-50"
              >
                {editing ? '取消修改' : '修改参数'}
              </button>
            )}

            <button
              type="button"
              disabled={disabled || item.resolving}
              onClick={() => onDecide('reject')}
              className="rounded-md border border-border-subtle px-2.5 py-1.5 text-xs text-danger-fg hover:bg-rose-50 disabled:opacity-50"
            >
              拒绝
            </button>
          </>
        )}
      </div>
    </section>
  )
}

const starters = [
  { icon: Columns2, label: '对比岗位的前三位候选人', text: '对比当前岗位评分前三位候选人的核心能力、简历证据和待核实事项。' },
  { icon: BookOpen, label: '查询公司试用期与职级制度', text: '查一下公司试用期薪资社保制度，以及 P6 到 P7 的定薪范围和内推奖金标准。' },
  { icon: Globe, label: '联网调研市场薪资行情', text: '联网搜一下 2026 年上海 AI 大模型应用开发工程师的市场薪资范围与核心技能要求。' },
  { icon: FileSpreadsheet, label: '诊断当前岗位招聘漏斗', text: '分析当前岗位的招聘漏斗卡在哪一步，如果放宽硬门槛预计能捞回多少人？' },
]

/** 通用多智能体工作区（OmniSupervisor + 7 子智能体），支持多步规划、内联审批恢复、一键撤销与通用附件分析。 */
export function CopilotPanel({
  visible,
  jobs,
  activeCandidateCode,
  newChat,
  requestedThread,
  onThreads,
  onUpload,
  onDataMutated,
}: CopilotProps) {
  const store = useWorkbenchStore()
  const [threads, setThreads] = React.useState<Thread[]>([])
  const [active, setActive] = React.useState<string | null>(null)
  const [input, setInput] = React.useState('')
  const [jobScope, setJobScope] = React.useState<string | null>(null)
  const [pendingFiles, setPendingFiles] = React.useState<AgentUploadedFile[]>([])
  const [uploadingAttachment, setUploadingAttachment] = React.useState(false)
  const [streamingIds, setStreamingIds] = React.useState<string[]>([])
  const [dragging, setDragging] = React.useState(false)
  const [nowMs, setNowMs] = React.useState(() => Date.now())

  const streamsRef = React.useRef<Map<string, AbortController>>(new Map())
  const inputRef = React.useRef<HTMLTextAreaElement>(null)
  const fileRef = React.useRef<HTMLInputElement>(null)
  const attachRef = React.useRef<HTMLInputElement>(null)
  const end = React.useRef<HTMLDivElement>(null)
  const depth = React.useRef(0)
  const threadSequence = React.useRef(0)

  const current = threads.find((thread) => thread.id === active)
  const activeIsStreaming = Boolean(active && streamingIds.includes(active))
  const retainedContext = jobScope === null ? current?.context : undefined
  const jobId = retainedContext
    ? retainedContext.jobId
    : jobScope === ''
      ? null
      : jobScope ?? store.activeJobId ?? jobs[0]?.id ?? null

  const addStreamingId = React.useCallback((tid: string) => {
    setStreamingIds((prev) => (prev.includes(tid) ? prev : [...prev, tid]))
  }, [])

  const removeStreamingId = React.useCallback((tid: string) => {
    setStreamingIds((prev) => prev.filter((item) => item !== tid))
  }, [])

  React.useEffect(() => {
    const map = streamsRef.current
    return () => {
      for (const ctrl of map.values()) ctrl.abort()
      map.clear()
    }
  }, [])

  React.useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 15_000)
    return () => window.clearInterval(t)
  }, [])

  // 新建会话仅切换当前视图，不中断后台并行运行中的其他会话流
  React.useEffect(() => {
    setActive(null)
    setInput('')
    setJobScope(null)
    setPendingFiles([])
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
    onThreads(
      threads.map(({ id, title }) => ({ id, title, streaming: streamingIds.includes(id) })),
      active
    )
  }, [threads, active, streamingIds, onThreads])

  React.useEffect(() => {
    if (visible && current?.turns.length && !store.activeCandidateId) {
      end.current?.scrollIntoView({ block: 'nearest' })
    }
  }, [current, visible, store.activeCandidateId])

  async function handleSelectAttachments(files: File[]) {
    if (!files.length || uploadingAttachment) return
    setUploadingAttachment(true)
    const epoch = store.viewEpoch
    try {
      const uploaded: AgentUploadedFile[] = []
      for (const f of files.slice(0, 3)) {
        const res = await uploadAgentFile(f, { roleMode: store.role, viewEpoch: epoch })
        uploaded.push(res)
      }
      if (useWorkbenchStore.getState().viewEpoch === epoch) {
        setPendingFiles((prev) => [...prev, ...uploaded])
        store.showToast(`已挂载 ${uploaded.length} 个办公附件，可直接输入分析指令`)
      }
    } catch (err) {
      store.showToast(err instanceof Error ? err.message : '上传附件失败')
    } finally {
      setUploadingAttachment(false)
    }
  }

  /** 发起多智能体任务流（支持同页面多会话独立并发执行，互不阻塞）。 */
  async function send(raw: string, useDrawerContext = false) {
    const text = raw.trim().slice(0, 2500)
    if (!text) return
    const targetThread =
      useDrawerContext && current && streamsRef.current.has(current.id) ? undefined : current
    if (targetThread && streamsRef.current.has(targetThread.id)) return

    const role = store.role
    const viewEpoch = store.viewEpoch
    const candidateId = useDrawerContext ? store.activeCandidateId : retainedContext?.candidateId ?? null
    const targetJob = useDrawerContext ? store.activeJobId : jobId
    const context = {
      jobId: targetJob,
      candidateId,
      candidateCode: useDrawerContext ? activeCandidateCode : retainedContext?.candidateCode ?? null,
    }
    const id = targetThread?.id ?? 'thread-' + ++threadSequence.current
    const index = targetThread?.turns.length ?? 0
    const attached = [...pendingFiles]
    const controller = new AbortController()
    streamsRef.current.set(id, controller)

    if (useDrawerContext) {
      setJobScope(null)
      if (candidateId) store.closeDrawer()
    }

    const initial: Turn = {
      question: text,
      attachedFiles: attached,
      content: '',
      jobId: targetJob,
      plan: [],
      trace: [],
      approvals: [],
      executed: [],
      citations: [],
      status: '总控智能体正在分析意图与调度工具…',
    }

    setActive(id)
    setInput('')
    setPendingFiles([])
    addStreamingId(id)
    setThreads((previous) =>
      targetThread
        ? previous.map((thread) =>
            thread.id === id ? { ...thread, context, turns: [...thread.turns, initial] } : thread
          )
        : [{ id, backendThreadId: null, title: text.slice(0, 30), context, turns: [initial] }, ...previous]
    )

    const inSameView = () => useWorkbenchStore.getState().viewEpoch === viewEpoch
    const updateTurn = (update: (turn: Turn) => Turn, nextBackendThreadId?: string) => {
      if (!inSameView()) return
      setThreads((previous) =>
        previous.map((thread) =>
          thread.id !== id
            ? thread
            : {
                ...thread,
                backendThreadId: nextBackendThreadId ?? thread.backendThreadId,
                turns: thread.turns.map((turn, pos) => (pos === index ? update(turn) : turn)),
              }
        )
      )
    }

    try {
      await streamAgentChat(
        {
          threadId: targetThread?.backendThreadId ?? null,
          message: text,
          jobId: targetJob,
          candidateId,
          selectedCandidateIds:
            targetJob && targetJob === store.activeJobId ? store.selectedCandidateIds.slice(0, 5) : [],
          fileIds: attached.map((f) => f.fileId),
        },
        { roleMode: role, viewEpoch, signal: controller.signal },
        {
          onStatus: (_, status) => updateTurn((turn) => ({ ...turn, status })),
          onPlan: (items) => updateTurn((turn) => ({ ...turn, plan: items })),
          onAgentStep: (step) => {
            if (step.phase === 'start') {
              updateTurn((turn) => ({
                ...turn,
                status: step.summary,
                trace: [
                  ...turn.trace,
                  { kind: 'agent', agent: step.agent, name: step.label ?? step.agent, summary: step.summary },
                ],
              }))
            }
          },
          onToolResult: (res) =>
            updateTurn((turn) => ({
              ...turn,
              trace: [
                ...turn.trace,
                {
                  kind: 'tool',
                  agent: res.agent,
                  name: res.tool,
                  summary: res.summary,
                  ok: res.ok,
                  latencyMs: res.latencyMs,
                },
              ],
            })),
          onApprovalRequired: (req) =>
            updateTurn((turn) => ({
              ...turn,
              approvals: [...turn.approvals, req],
            })),
          onActionExecuted: (act) => {
            onDataMutated?.()
            updateTurn((turn) => ({
              ...turn,
              executed: [...turn.executed, act],
            }))
          },
          onDelta: (chunk) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: turn.content + chunk })),
          onCitations: (citations) => updateTurn((turn) => ({ ...turn, citations })),
          onDone: (meta) => updateTurn((turn) => ({ ...turn, status: undefined }), meta.threadId),
        }
      )
    } catch (error) {
      updateTurn((turn) => ({
        ...turn,
        status: undefined,
        error: controller.signal.aborted
          ? '已停止生成。'
          : error instanceof Error
            ? error.message
            : '智能体请求失败。',
      }))
    } finally {
      if (streamsRef.current.get(id) === controller) {
        streamsRef.current.delete(id)
        removeStreamingId(id)
        updateTurn((turn) => ({ ...turn, status: undefined }))
      }
    }
  }

  /** 对挂起审批卡片做出人工决定并从 PostgreSQL 检查点恢复执行。 */
  async function handleApprovalDecision(
    uiThreadId: string,
    backendThreadId: string | null,
    turnIndex: number,
    actionId: string,
    decision: 'approve' | 'reject' | 'edit',
    editedArgs?: Record<string, unknown>
  ) {
    if (!backendThreadId || streamsRef.current.has(uiThreadId)) return
    const role = store.role
    const viewEpoch = store.viewEpoch
    const controller = new AbortController()
    streamsRef.current.set(uiThreadId, controller)
    addStreamingId(uiThreadId)

    const inSameView = () => useWorkbenchStore.getState().viewEpoch === viewEpoch
    const updateTurn = (update: (turn: Turn) => Turn) => {
      if (!inSameView()) return
      setThreads((previous) =>
        previous.map((thread) =>
          thread.id !== uiThreadId
            ? thread
            : {
                ...thread,
                turns: thread.turns.map((turn, pos) => (pos === turnIndex ? update(turn) : turn)),
              }
        )
      )
    }

    updateTurn((turn) => ({
      ...turn,
      content: '',
      error: undefined,
      status: '正在校验身份并从持久化检查点恢复执行…',
      approvals: turn.approvals.map((a) => (a.actionId === actionId ? { ...a, resolving: true } : a)),
    }))

    try {
      await resumeAgentRunStream(
        backendThreadId,
        { actionId, decision, editedArgs },
        { roleMode: role, viewEpoch, signal: controller.signal },
        {
          onStatus: (_, status) => updateTurn((turn) => ({ ...turn, status })),
          onToolResult: (res) =>
            updateTurn((turn) => ({
              ...turn,
              trace: [
                ...turn.trace,
                {
                  kind: 'tool',
                  agent: res.agent,
                  name: res.tool,
                  summary: res.summary,
                  ok: res.ok,
                  latencyMs: res.latencyMs,
                },
              ],
            })),
          onApprovalRequired: (req) =>
            updateTurn((turn) => ({
              ...turn,
              approvals: [...turn.approvals, req],
            })),
          onActionExecuted: (act) => {
            onDataMutated?.()
            updateTurn((turn) => ({
              ...turn,
              executed: [...turn.executed, act],
            }))
          },
          onDelta: (chunk) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: turn.content + chunk })),
          onCitations: (citations) => updateTurn((turn) => ({ ...turn, citations })),
          onDone: () =>
            updateTurn((turn) => ({
              ...turn,
              status: undefined,
              approvals: turn.approvals.map((a) =>
                a.actionId === actionId
                  ? {
                      ...a,
                      resolving: false,
                      resolved:
                        decision === 'reject' ? 'rejected' : decision === 'edit' ? 'edited' : 'approved',
                    }
                  : a
              ),
            })),
        }
      )
    } catch (err) {
      updateTurn((turn) => ({
        ...turn,
        status: undefined,
        error: err instanceof Error ? err.message : '审批恢复失败',
        approvals: turn.approvals.map((a) => (a.actionId === actionId ? { ...a, resolving: false } : a)),
      }))
    } finally {
      if (streamsRef.current.get(uiThreadId) === controller) {
        streamsRef.current.delete(uiThreadId)
        removeStreamingId(uiThreadId)
      }
    }
  }

  async function handleUndo(uiThreadId: string, turnIndex: number, ledgerId: string) {
    try {
      await undoAgentAction(ledgerId, { roleMode: store.role, viewEpoch: store.viewEpoch })
      onDataMutated?.()
      setThreads((prev) =>
        prev.map((th) =>
          th.id !== uiThreadId
            ? th
            : {
                ...th,
                turns: th.turns.map((tu, idx) =>
                  idx !== turnIndex
                    ? tu
                    : {
                        ...tu,
                        executed: tu.executed.map((ex) =>
                          ex.ledgerId === ledgerId ? { ...ex, undone: true } : ex
                        ),
                      }
                ),
              }
        )
      )
      store.showToast('已执行补偿动作，成功撤销该修改')
    } catch (err) {
      store.showToast(err instanceof Error ? err.message : '撤销失败')
    }
  }

  React.useEffect(() => {
    if (!visible || !store.copilotPendingPrompt) return
    const prompt = store.copilotPendingPrompt
    store.consumeCopilotPendingPrompt()
    void send(prompt, true)
  })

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
        } catch {
          // try next job
        }
      }
      if (!id) throw new Error('找不到引用所属岗位。')
      if (useWorkbenchStore.getState().viewEpoch !== epoch) return
      if (store.activeJobId !== id) store.setActiveJobId(id)
      store.openDrawer(citation.candidateId)
      store.setDrawerTab('left')
      store.setActiveEvidenceIndex(citation.index)
    } catch {
      if (useWorkbenchStore.getState().viewEpoch === epoch) {
        store.showToast('无法定位这条原文证据，请检查岗位数据后重试。')
      }
    }
  }

  const composer = (
    <form
      className={cn('composer', dragging && 'is-drop-target')}
      onSubmit={(event) => {
        event.preventDefault()
        void send(input)
      }}
      onDragEnter={(event) => {
        if (!event.dataTransfer.types.includes('Files')) return
        event.preventDefault()
        depth.current++
        setDragging(true)
      }}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes('Files')) {
          event.preventDefault()
          event.dataTransfer.dropEffect = 'copy'
        }
      }}
      onDragLeave={() => {
        depth.current = Math.max(0, depth.current - 1)
        if (!depth.current) setDragging(false)
      }}
      onDrop={(event) => {
        if (!event.dataTransfer.files.length) return
        event.preventDefault()
        depth.current = 0
        setDragging(false)
        onUpload(Array.from(event.dataTransfer.files), jobId)
      }}
    >
      {pendingFiles.length > 0 && (
        <div className="mb-1.5 flex flex-wrap gap-1.5 px-3 pt-2" aria-label="已挂载办公附件">
          {pendingFiles.map((f) => (
            <span
              key={f.fileId}
              className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-elevated-muted px-2.5 py-0.5 text-[11px] text-ink-primary"
            >
              <Paperclip size={11} aria-hidden />
              <span className="max-w-[180px] truncate">{f.fileName}</span>
              <button
                type="button"
                aria-label={`移除附件 ${f.fileName}`}
                onClick={() => setPendingFiles((prev) => prev.filter((x) => x.fileId !== f.fileId))}
                className="ml-0.5 text-ink-tertiary hover:text-ink-primary"
              >
                <X size={11} aria-hidden />
              </button>
            </span>
          ))}
        </div>
      )}

      <label className="sr" htmlFor="agent-prompt">
        向通用多智能体提问或下达任务
      </label>
      <textarea
        id="agent-prompt"
        ref={inputRef}
        value={input}
        rows={2}
        maxLength={2500}
        aria-invalid="false"
        placeholder="提问招聘筛选、公司规章制度、联网薪资调研，或上传 Excel/文档直接分析…"
        onChange={(event) => setInput(event.target.value)}
        onKeyDown={(event) => {
          if (
            event.key === 'Enter' &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing &&
            event.keyCode !== 229
          ) {
            event.preventDefault()
            void send(input)
          }
        }}
      />

      <div className="composer-drop">
        <button
          type="button"
          className="drop-trigger"
          onClick={() => fileRef.current?.click()}
          aria-label="选择简历进行批量筛选"
        >
          <span className="drop-plus" aria-hidden>
            <Plus size={16} />
          </span>
          <span>批量拖拽简历到此处进行筛选</span>
        </button>
        <input
          ref={fileRef}
          type="file"
          hidden
          multiple
          accept=".pdf,.docx,.txt"
          onChange={(event) => {
            const files = Array.from(event.target.files ?? [])
            event.target.value = ''
            onUpload(files, jobId)
          }}
        />
      </div>

      <div className="composer-tools">
        <div className="flex flex-wrap items-center gap-2">
          <select
            className="scope scope-select"
            value={retainedContext?.candidateId ? 'candidate' : jobId ?? ''}
            aria-label="提问范围"
            onChange={(event) => setJobScope(event.target.value === 'candidate' ? null : event.target.value)}
          >
            {retainedContext?.candidateId && (
              <option value="candidate">{retainedContext.candidateCode ?? '当前候选人'}</option>
            )}
            <option value="">全局 / 非简历通用任务</option>
            {jobs.map((job) => (
              <option value={job.id} key={job.id}>
                {job.title}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={uploadingAttachment || activeIsStreaming}
            onClick={() => attachRef.current?.click()}
            className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-1 text-xs text-ink-secondary hover:text-ink-primary disabled:opacity-50"
            title="上传 Excel / CSV / Word / PDF / Markdown 交由 DataAgent 分析"
          >
            <Paperclip size={13} aria-hidden />
            <span>{uploadingAttachment ? '上传中…' : '附件分析'}</span>
          </button>
          <input
            ref={attachRef}
            type="file"
            hidden
            multiple
            accept=".xlsx,.csv,.docx,.pdf,.md,.txt,.json"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? [])
              e.target.value = ''
              void handleSelectAttachments(files)
            }}
          />
        </div>

        {activeIsStreaming && active ? (
          <button
            className="send"
            type="button"
            aria-label="停止当前会话生成"
            onClick={() => streamsRef.current.get(active)?.abort()}
          >
            <Square className="icon" />
          </button>
        ) : (
          <button
            className="send"
            type="submit"
            aria-label="发送提问"
            disabled={activeIsStreaming || !input.trim()}
          >
            <ArrowUp className="icon" />
          </button>
        )}
      </div>
    </form>
  )

  return (
    <section className={cn('agent', !current && 'is-home')} hidden={!visible} aria-label="招聘与办公多智能体">
      {current ? (
        <>
          <div className="thread">
            <h1>{current.title}</h1>
            {current.turns.map((turn, index) => (
              <article className="turn" key={index}>
                <div className="question">
                  <p>{turn.question}</p>
                  {turn.attachedFiles.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {turn.attachedFiles.map((f) => (
                        <span
                          key={f.fileId}
                          className="inline-flex items-center gap-1 rounded bg-black/5 px-2 py-0.5 text-[10px]"
                        >
                          <Paperclip size={10} aria-hidden />
                          {f.fileName}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="answer">
                  <div className="answer-title">
                    <span className="brand-mark" aria-hidden />
                    OmniSupervisor 多智能体
                  </div>

                  {turn.plan.length > 0 && (
                    <div className="my-2 rounded-md border border-border-subtle bg-canvas/60 p-2.5 text-xs">
                      <div className="mb-1.5 font-semibold text-ink-primary">任务执行计划</div>
                      <ul className="space-y-1">
                        {turn.plan.map((p) => (
                          <li key={p.id} className="flex items-center gap-2 text-[11px] text-ink-secondary">
                            <span
                              className={cn(
                                'inline-flex h-4 w-4 items-center justify-center rounded-full border text-[10px]',
                                p.status === 'done'
                                  ? 'border-emerald-500 bg-emerald-500 text-white'
                                  : p.status === 'in_progress'
                                    ? 'border-accent text-accent'
                                    : 'border-border-subtle text-ink-tertiary'
                              )}
                              aria-hidden
                            >
                              {p.status === 'done' ? <Check size={10} /> : '·'}
                            </span>
                            <span>{p.title}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {turn.trace.length > 0 && (
                    <details className="my-2 rounded-md border border-border-subtle bg-canvas/40 px-3 py-2 text-[11px]">
                      <summary className="flex cursor-pointer items-center gap-1 font-medium text-ink-secondary select-none">
                        <ChevronRight size={13} aria-hidden />
                        <span>多智能体协同与工具轨迹（{turn.trace.length} 步）</span>
                      </summary>
                      <ul className="mt-2 space-y-1 border-t border-border-subtle pt-2">
                        {turn.trace.map((tr, ti) => (
                          <li key={ti} className="flex flex-wrap items-baseline gap-1.5 text-ink-secondary">
                            <span className="rounded bg-elevated-muted px-1.5 py-0.5 font-mono text-[10px] text-ink-primary">
                              {tr.kind === 'agent' ? tr.agent : `${tr.agent}.${tr.name}`}
                            </span>
                            <span className="flex-1">{tr.summary}</span>
                            {tr.latencyMs !== undefined && (
                              <span className="font-mono text-[10px] text-ink-tertiary">{tr.latencyMs}ms</span>
                            )}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}

                  {turn.status && (
                    <p className="thinking" role="status" aria-live="polite">
                      {turn.status}
                    </p>
                  )}

                  {turn.approvals.map((appItem) => (
                    <ApprovalCardView
                      key={appItem.actionId}
                      item={appItem}
                      disabled={streamingIds.includes(current.id)}
                      onDecide={(decision, editedArgs) =>
                        void handleApprovalDecision(
                          current.id,
                          current.backendThreadId,
                          index,
                          appItem.actionId,
                          decision,
                          editedArgs
                        )
                      }
                    />
                  ))}

                  {turn.executed.map((ex, ei) => {
                    const deadlineMs = ex.undoUntil ? Date.parse(ex.undoUntil) : 0
                    const remMin = deadlineMs > nowMs ? Math.max(1, Math.ceil((deadlineMs - nowMs) / 60000)) : 0
                    const dlUrl =
                      typeof ex.result?.downloadUrl === 'string' ? ex.result.downloadUrl : null
                    return (
                      <div
                        key={`${ex.ledgerId}-${ei}`}
                        className="my-2 flex flex-wrap items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50/60 px-3 py-2 text-xs"
                      >
                        <div className="flex items-center gap-2 text-emerald-900">
                          <CheckCircle2 size={14} className="text-emerald-600" aria-hidden />
                          <span>
                            {ex.undone ? `已撤销：${ex.label}` : `已执行：${ex.label}`}
                          </span>
                          {dlUrl && !ex.undone && (
                            <a
                              href={dlUrl}
                              download
                              className="inline-flex items-center gap-1 font-medium text-accent underline"
                            >
                              <Download size={12} aria-hidden />
                              下载文件
                            </a>
                          )}
                        </div>
                        {ex.undoable && !ex.undone && remMin > 0 && store.role === 'hr_admin' && (
                          <button
                            type="button"
                            onClick={() => void handleUndo(current.id, index, ex.ledgerId)}
                            className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-white px-2 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
                          >
                            <RotateCcw size={11} aria-hidden />
                            <span>撤销（剩余 {remMin} 分钟）</span>
                          </button>
                        )}
                      </div>
                    )
                  })}

                  {turn.content && (
                    <CopilotMarkdown
                      content={turn.content}
                      citations={turn.citations}
                      onClickCitation={(citation) => void openCitation(citation, turn.jobId)}
                    />
                  )}

                  {turn.error && <p role="alert" className="text-xs text-danger-fg">{turn.error}</p>}

                  {turn.citations.length > 0 && (
                    <div className="citations" aria-label="原文引用">
                      {turn.citations.map((citation) => (
                        <button
                          key={`${citation.tag}-${citation.candidateId}`}
                          type="button"
                          className="citation"
                          title={citation.quote}
                          onClick={() => void openCitation(citation, turn.jobId)}
                        >
                          {citation.candidateCode} · [{citation.tag}] ↗
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </article>
            ))}
            <div ref={end} />
          </div>
          <div className="chat-compose">
            {composer}
            <p className="agent-foot">
              总控智能体支持招聘域与通用办公域动态路由；写操作受审批模式 / Turbo 权限闸门与审计日志保护。
            </p>
          </div>
        </>
      ) : (
        <>
          <div className="agent-home">
            <div className="welcome">
              <span className="agent-mark" aria-hidden />
              <p className="kicker">OmniSupervisor 多智能体工作区</p>
              <h1>今天想推进哪项招聘或办公任务？</h1>
              <p>从简历深挖、岗位仿真、企业制度问答、联网薪资调研到 Excel 表格统计，按需自动调度 7 个专业智能体。</p>
            </div>
            {composer}
            <section className="suggestions" aria-label="建议提问">
              <h2>试试这些跨领域任务</h2>
              <div className="starter-grid">
                {starters.map(({ icon: Icon, label, text }) => (
                  <button
                    className="starter"
                    type="button"
                    key={label}
                    onClick={() => void send(text)}
                  >
                    <Icon className="icon p-1" aria-hidden />
                    <span>{label}</span>
                    <span className="icon" aria-hidden>
                      ↗
                    </span>
                  </button>
                ))}
              </div>
            </section>
          </div>
          <p className="agent-foot">
            总控智能体支持招聘域与通用办公域动态路由；写操作受审批模式 / Turbo 权限闸门与审计日志保护。
          </p>
        </>
      )}
    </section>
  )
}
