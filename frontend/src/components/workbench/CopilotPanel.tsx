import * as React from 'react'
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  Database,
  FileCheck2,
  Loader2,
  Lock,
  Mail,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  Wrench,
  X,
} from 'lucide-react'
import { clearCopilotSessionApi, streamCopilotChat } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type {
  CopilotActionCard,
  CopilotCitationItem,
  CopilotDoneMeta,
  CopilotToolTraceItem,
  JobProfile,
} from '@/types/hirejudge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface CopilotPanelProps {
  activeJob: JobProfile | null
  activeCandidateCode: string | null
}

interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  statusText?: string
  toolTraces?: CopilotToolTraceItem[]
  citations?: CopilotCitationItem[]
  actionCards?: CopilotActionCard[]
  meta?: CopilotDoneMeta
  streaming?: boolean
  error?: string
}

interface QuickPromptItem {
  label: string
  prompt: string
  adminOnly?: boolean
}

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

/** Apple Liquid Glass 悬浮侧栏：AI 招聘智能体问答副驾驶（支持 IME 安全回车、SSE 实时流与 HITL 动作确认卡） */
export function CopilotPanel({ activeJob, activeCandidateCode }: CopilotPanelProps) {
  const {
    role,
    viewEpoch,
    activeJobId,
    activeCandidateId,
    selectedCandidateIds,
    copilotOpen,
    copilotPendingPrompt,
    setCopilotOpen,
    consumeCopilotPendingPrompt,
    openDrawer,
    setActiveEvidenceIndex,
    setDrawerTab,
    setTalentPoolDialogOpen,
    setOfferCenterDialogOpen,
    requestOpenBatchEmailFromCopilot,
    showToast,
  } = useWorkbenchStore()

  const [sessionId, setSessionId] = React.useState<string | null>(null)
  const [messages, setMessages] = React.useState<ChatMessage[]>([])
  const [inputValue, setInputValue] = React.useState('')
  const [isStreaming, setIsStreaming] = React.useState(false)

  const abortRef = React.useRef<AbortController | null>(null)
  const scrollEndRef = React.useRef<HTMLDivElement>(null)
  const isAdmin = role === 'hr_admin'

  // Layer 3 前端防串台：切换角色或 viewEpoch 变化立刻中止在途 SSE 并销毁全部内存对话
  React.useEffect(() => {
    if (abortRef.current) {
      abortRef.current.abort('ROLE_OR_EPOCH_CHANGED')
      abortRef.current = null
    }
    setIsStreaming(false)
    setSessionId(null)
    setMessages([])
  }, [role, viewEpoch])

  React.useEffect(() => {
    if (copilotOpen) {
      scrollEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [messages, copilotOpen])

  const currentScope: 'candidate' | 'job' | 'global' = activeCandidateId
    ? 'candidate'
    : activeJobId
      ? 'job'
      : 'global'

  const quickPrompts: QuickPromptItem[] = React.useMemo(() => {
    if (activeCandidateId) {
      return [
        {
          label: '二面架构深挖追问',
          prompt: `结合 ${activeCandidateCode ?? '该候选人'} 简历里的核心项目与技术栈，站在二面架构师视角给我 3 道能拆穿包装的压测/故障追问，并附带简历证据编号。`,
        },
        {
          label: '核验业绩水分与疑点',
          prompt: `分析 ${activeCandidateCode ?? '该候选人'} 的量化业绩真实性风险与岗位 Gap，给出面中重点核查点。`,
        },
        {
          label: '生成面评参考草稿',
          prompt: `基于 ${activeCandidateCode ?? '该候选人'} 的四维评分和履历亮点，帮我拟一份客观的面试评估重点与评语框架。`,
        },
      ]
    }
    const base: QuickPromptItem[] = [
      {
        label: selectedCandidateIds.length >= 2 ? `横向 PK 已选 ${selectedCandidateIds.length} 人` : '高分前 3 人横向 PK',
        prompt:
          selectedCandidateIds.length >= 2
            ? '对比我当前勾选的候选人，从核心技能深度、量化业绩、岗位 Gap 与风险四个维度输出横向 PK 表格并给出约面优先级建议。'
            : '对比当前岗位前 3 名候选人的核心技能、量化业绩、岗位 Gap 与风险，输出横向对比表并给出约面优先级建议。',
      },
      {
        label: '自然语言语义找人',
        prompt: '帮我找出当前岗位里具备高并发异步或向量检索经验、学历本科以上且未淘汰的候选人。',
      },
      {
        label: '漏斗淘汰诊断 & 模拟',
        prompt: '分析当前岗位为什么淘汰率高？硬门槛主要卡在哪些点？如果放宽硬门槛预计能从淘汰池捞回几个人？',
      },
    ]
    if (isAdmin) {
      base.push(
        {
          label: '人才库语义捞人',
          prompt: '在企业人才库历史淘汰人选中，语义召回最适合当前岗位的遗珠候选人并给出复捞建议。',
          adminOnly: true,
        },
        {
          label: '高分未约面准备发信',
          prompt: '把当前岗位 75 分以上、还没发过约面邮件的候选人整理出来，准备发腾讯会议约面邀请。',
          adminOnly: true,
        },
        {
          label: '待审批 Offer 催办巡检',
          prompt: '巡检当前审批中的 Offer 及待办审批人，准备催办。',
          adminOnly: true,
        }
      )
    }
    return base
  }, [activeCandidateId, activeCandidateCode, selectedCandidateIds.length, isAdmin])

  const sendPrompt = React.useCallback(
    async (rawText: string) => {
      const text = rawText.trim()
      if (!text || isStreaming) return

      const userMsgId = `u_${Date.now()}`
      const assistantMsgId = `a_${Date.now() + 1}`

      setMessages((prev) => [
        ...prev,
        { id: userMsgId, role: 'user', content: text },
        {
          id: assistantMsgId,
          role: 'assistant',
          content: '',
          statusText: '正在建立流式通道并校验权限…',
          toolTraces: [],
          citations: [],
          actionCards: [],
          streaming: true,
        },
      ])
      setInputValue('')
      setIsStreaming(true)

      const controller = new AbortController()
      abortRef.current = controller
      const capturedEpoch = viewEpoch
      const capturedRole = role

      try {
        await streamCopilotChat(
          {
            sessionId,
            message: text,
            scope: currentScope,
            jobId: activeJobId,
            candidateId: activeCandidateId,
            selectedCandidateIds: selectedCandidateIds.slice(0, 5),
          },
          {
            roleMode: capturedRole,
            viewEpoch: capturedEpoch,
            signal: controller.signal,
          },
          {
            onStatus: (_phase, msg) => {
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantMsgId ? { ...m, statusText: msg } : m))
              )
            },
            onToolTrace: (trace) => {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? { ...m, toolTraces: [...(m.toolTraces ?? []), trace] }
                    : m
                )
              )
            },
            onDelta: (chunk) => {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? { ...m, statusText: undefined, content: `${m.content}${chunk}` }
                    : m
                )
              )
            },
            onCitations: (items) => {
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantMsgId ? { ...m, citations: items } : m))
              )
            },
            onActionCard: (card) => {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? { ...m, actionCards: [...(m.actionCards ?? []), card] }
                    : m
                )
              )
            },
            onDone: (meta) => {
              if (meta.sessionId) setSessionId(meta.sessionId)
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantMsgId
                    ? { ...m, streaming: false, statusText: undefined, meta }
                    : m
                )
              )
            },
          }
        )
      } catch (err) {
        const isAbort = err instanceof DOMException && err.name === 'AbortError'
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId
              ? {
                  ...m,
                  streaming: false,
                  statusText: undefined,
                  error: isAbort ? '已手动停止生成' : err instanceof Error ? err.message : '问答请求失败',
                }
              : m
          )
        )
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null
        }
        setIsStreaming(false)
      }
    },
    [
      isStreaming,
      viewEpoch,
      role,
      sessionId,
      currentScope,
      activeJobId,
      activeCandidateId,
      selectedCandidateIds,
    ]
  )

  React.useEffect(() => {
    if (copilotOpen && copilotPendingPrompt && !isStreaming) {
      const promptToRun = copilotPendingPrompt
      consumeCopilotPendingPrompt()
      void sendPrompt(promptToRun)
    }
  }, [copilotOpen, copilotPendingPrompt, isStreaming, consumeCopilotPendingPrompt, sendPrompt])

  const handleStopStream = () => {
    if (abortRef.current) {
      abortRef.current.abort('USER_STOP')
    }
  }

  const handleClearSession = async () => {
    if (abortRef.current) {
      abortRef.current.abort('CLEAR_SESSION')
    }
    const sid = sessionId
    setSessionId(null)
    setMessages([])
    setIsStreaming(false)
    if (sid) {
      try {
        await clearCopilotSessionApi(sid, { roleMode: role, viewEpoch })
      } catch {
        // 忽略清理异常
      }
    }
    showToast('已清空当前招聘智能体会话记忆')
  }

  const handleClickCitation = (citation: CopilotCitationItem) => {
    if (!citation.candidateId) return
    if (activeCandidateId !== citation.candidateId) {
      openDrawer(citation.candidateId)
    }
    setDrawerTab('left')
    window.setTimeout(() => {
      setActiveEvidenceIndex(citation.index)
    }, 60)
    showToast(`已定位至 ${citation.candidateCode} 原文证据 [${citation.tag}]`)
  }

  const handleActionCardClick = (card: CopilotActionCard) => {
    if (!isAdmin) {
      showToast('该操作需要 HR 管理员视角，请先登录管理员模式')
      return
    }
    if (card.cardType === 'open_batch_email_dialog') {
      const modeRaw = String(card.payload.mode ?? 'invite')
      const mode: 'invite' | 'reject' | 'pass' =
        modeRaw === 'reject' || modeRaw === 'pass' ? modeRaw : 'invite'
      const ids = Array.isArray(card.payload.candidateIds)
        ? card.payload.candidateIds.map((x) => String(x))
        : []
      if (ids.length === 0) {
        showToast('草案中无可发送的候选人')
        return
      }
      requestOpenBatchEmailFromCopilot(mode, ids)
      setCopilotOpen(false)
      showToast(`已预选 ${ids.length} 位候选人并打开人工确认发信弹窗`)
    } else if (card.cardType === 'open_talent_pool') {
      setTalentPoolDialogOpen(true)
      setCopilotOpen(false)
    } else if (card.cardType === 'open_offer_center') {
      setOfferCenterDialogOpen(true)
      setCopilotOpen(false)
    }
  }

  if (!copilotOpen) return null

  return (
    <aside
      role="dialog"
      aria-label="AI 招聘智能体问答副驾驶"
      className="glass-panel drawer-motion fixed bottom-3 right-3 top-[64px] z-[55] flex w-[440px] max-w-[94vw] flex-col overflow-hidden rounded-[22px] shadow-dialog"
    >
      {/* 顶栏 */}
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border-subtle px-5 py-3.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent-soft text-accent">
              <Bot className="h-3.5 w-3.5" strokeWidth={1.9} aria-hidden="true" />
            </span>
            <h2 className="truncate text-[14px] font-semibold text-ink-primary">AI 招聘副驾驶</h2>
            <Badge variant={isAdmin ? 'calibrated' : 'blind'}>
              {isAdmin ? (
                <>
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  <span>HR 模式</span>
                </>
              ) : (
                <>
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  <span>盲筛只读</span>
                </>
              )}
            </Badge>
          </div>
          <p className="mt-1 truncate text-[11px] text-ink-muted">
            {activeCandidateId
              ? `单人深挖 · ${activeCandidateCode ?? '当前候选人'}（支持 [E#] 联动）`
              : activeJob
                ? `岗位上下文 · ${activeJob.title}`
                : '全局模式 · 请先选择招聘岗位'}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => void handleClearSession()}
            title="清空当前多轮会话"
            aria-label="清空智能体会话"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setCopilotOpen(false)}
            aria-label="关闭智能体副驾驶"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        </div>
      </header>

      {/* 安全边界微条 */}
      <div className="shrink-0 border-b border-border-subtle bg-canvas/60 px-5 py-1.5 text-[11px] text-ink-muted">
        {isAdmin
          ? '7 项受控工具就绪 · 写操作仅产出人工确认卡，严禁静默外发'
          : '物理隔离 PII 金库 · 仅限脱敏履历深挖、横向 PK 与漏斗诊断'}
      </div>

      {/* 消息滚动区 */}
      <div className="flex-1 space-y-3.5 overflow-y-auto overscroll-contain px-4 py-4">
        {messages.length === 0 ? (
          <div className="rounded-card border border-border-subtle bg-surface/85 p-4 shadow-card">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-ink-primary">
              <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              <span>试试这些高频招聘指令</span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-ink-muted">
              基于本岗真实脱敏数据与 <code className="font-mono">pgvector</code> 向量切片，点击 <code className="font-mono">[E#]</code> 可直达原文证据。
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {quickPrompts.map((qp) => (
                <button
                  key={qp.label}
                  type="button"
                  onClick={() => void sendPrompt(qp.prompt)}
                  className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-canvas px-3 py-1.5 text-left text-[11px] font-medium text-ink-primary transition-colors hover:border-accent hover:bg-accent-soft hover:text-accent"
                >
                  <span>{qp.label}</span>
                  {qp.adminOnly && (
                    <span className="rounded-full bg-admin-bg px-1.5 py-0 text-[9px] text-admin-fg">HR</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={cn(
                'flex flex-col gap-1.5',
                msg.role === 'user' ? 'items-end' : 'items-start'
              )}
            >
              {msg.role === 'user' ? (
                <div className="max-w-[86%] rounded-[18px] rounded-br-[6px] bg-accent px-3.5 py-2.5 text-xs leading-relaxed text-ink-on-accent shadow-card">
                  {msg.content}
                </div>
              ) : (
                <div className="w-full space-y-2.5 rounded-card border border-border-subtle bg-surface/95 p-3.5 shadow-card">
                  {msg.toolTraces && msg.toolTraces.length > 0 && (
                    <details className="rounded-control border border-border-subtle bg-canvas/75 px-2.5 py-1.5 text-[11px]">
                      <summary className="flex cursor-pointer items-center gap-1.5 font-medium text-ink-secondary">
                        <Wrench className="h-3 w-3 text-accent" aria-hidden="true" />
                        <span>已调用 {msg.toolTraces.length} 个受控数据工具</span>
                      </summary>
                      <div className="mt-1.5 space-y-1 border-t border-border-subtle pt-1.5">
                        {msg.toolTraces.map((tr, idx) => (
                          <div key={`${tr.tool}-${idx}`} className="text-[11px]">
                            <span className="font-semibold text-ink-primary">{tr.label}</span>
                            <span className="ml-1.5 text-ink-muted">{tr.summary}</span>
                          </div>
                        ))}
                      </div>
                    </details>
                  )}

                  {msg.statusText && (
                    <div className="flex items-center gap-1.5 text-[11px] text-ink-muted">
                      <Loader2 className="h-3 w-3 animate-spin text-accent" aria-hidden="true" />
                      <span>{msg.statusText}</span>
                    </div>
                  )}

                  {msg.content && (
                    <CopilotMarkdown
                      content={msg.content}
                      citations={msg.citations ?? []}
                      onClickCitation={handleClickCitation}
                    />
                  )}

                  {msg.error && (
                    <p className="text-[11px] font-medium text-warning-fg">{msg.error}</p>
                  )}

                  {msg.citations && msg.citations.length > 0 && !msg.streaming && (
                    <div className="border-t border-border-subtle pt-2.5">
                      <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                        点击跳转简历原文证据
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {msg.citations.map((cit) => (
                          <button
                            key={`${cit.candidateId}-${cit.tag}`}
                            type="button"
                            onClick={() => handleClickCitation(cit)}
                            title={cit.quote}
                            className="inline-flex max-w-full items-center gap-1 rounded-full border border-calibrated-border bg-accent-soft px-2 py-0.5 text-[10px] font-medium text-accent transition-colors hover:bg-accent hover:text-ink-on-accent"
                          >
                            <span className="font-mono font-bold">[{cit.tag}]</span>
                            <span className="max-w-[160px] truncate">
                              {cit.candidateCode} · {cit.section}
                            </span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {msg.actionCards && msg.actionCards.length > 0 && !msg.streaming && (
                    <div className="space-y-2 pt-1">
                      {msg.actionCards.map((card, cIdx) => {
                        const CardIcon =
                          card.cardType === 'open_batch_email_dialog'
                            ? Mail
                            : card.cardType === 'open_offer_center'
                              ? FileCheck2
                              : Database
                        return (
                          <div
                            key={`${card.cardType}-${cIdx}`}
                            className="rounded-control border border-calibrated-border bg-accent-soft/55 p-3"
                          >
                            <div className="flex items-start gap-2.5">
                              <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-surface text-accent shadow-card">
                                <CardIcon className="h-3.5 w-3.5" aria-hidden="true" />
                              </span>
                              <div className="min-w-0 flex-1">
                                <div className="text-xs font-semibold text-ink-primary">{card.title}</div>
                                <p className="mt-0.5 text-[11px] leading-relaxed text-ink-secondary">
                                  {card.description}
                                </p>
                                <Button
                                  variant="primary"
                                  size="sm"
                                  className="mt-2.5 rounded-full"
                                  onClick={() => handleActionCardClick(card)}
                                >
                                  <span>{card.buttonLabel}</span>
                                  <ArrowRight className="h-3 w-3" aria-hidden="true" />
                                </Button>
                              </div>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {msg.meta && !msg.streaming && (
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[10px] text-ink-muted">
                      <span className="inline-flex items-center gap-1">
                        <CheckCircle2 className="h-3 w-3 text-success-solid" aria-hidden="true" />
                        <span>
                          {msg.meta.degraded
                            ? '规则引擎降级输出'
                            : msg.meta.modelSlot ?? '规则守卫拦截'}
                        </span>
                      </span>
                      <span className="tabular-nums-strict">
                        耗时 {(msg.meta.latencyMs / 1000).toFixed(2)}s
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>
          ))
        )}
        <div ref={scrollEndRef} />
      </div>

      {/* 底部输入框（支持中文输入法 IME 安全回车） */}
      <footer className="shrink-0 border-t border-border-subtle bg-surface/75 p-3.5">
        {messages.length > 0 && (
          <div className="mb-2 flex gap-1.5 overflow-x-auto pb-0.5">
            {quickPrompts.slice(0, 4).map((qp) => (
              <button
                key={qp.label}
                type="button"
                disabled={isStreaming}
                onClick={() => void sendPrompt(qp.prompt)}
                className="shrink-0 rounded-full border border-border-subtle bg-surface px-2.5 py-0.5 text-[10px] font-medium text-ink-secondary transition-colors hover:border-accent hover:text-accent disabled:opacity-50"
              >
                {qp.label}
              </button>
            ))}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault()
            void sendPrompt(inputValue)
          }}
          className="flex items-end gap-2"
        >
          <textarea
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={(e) => {
              // 遵守 Modern Web Guidance IME 安全回车提交规范，防止中文选词误提交
              if (e.nativeEvent.isComposing || e.keyCode === 229) return
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                void sendPrompt(inputValue)
              }
            }}
            rows={2}
            disabled={isStreaming}
            placeholder={
              activeCandidateId
                ? `围绕 ${activeCandidateCode ?? '当前候选人'} 追问项目真伪或面评建议…`
                : '输入招聘问题，如「对比前3名」「分析淘汰率」…'
            }
            aria-label="输入招聘智能体问题"
            className="apple-input flex-1 resize-none px-3 py-2 text-xs placeholder:text-ink-muted disabled:opacity-60"
          />

          {isStreaming ? (
            <Button
              type="button"
              variant="danger"
              size="default"
              className="rounded-full"
              onClick={handleStopStream}
              aria-label="停止生成"
            >
              <Square className="h-3.5 w-3.5" aria-hidden="true" />
              <span>停止</span>
            </Button>
          ) : (
            <Button
              type="submit"
              variant="primary"
              size="default"
              className="rounded-full"
              disabled={!inputValue.trim()}
              aria-label="发送智能体问题"
            >
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              <span>发送</span>
            </Button>
          )}
        </form>
      </footer>
    </aside>
  )
}
