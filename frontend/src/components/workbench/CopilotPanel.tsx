import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpRight,
  AtSign,
  BookOpen,
  Bot,
  Brain,
  Check,
  CheckCircle2,
  ChevronRight,
  Circle,
  Code2,
  Columns2,
  Copy,
  Download,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  FileText,
  FileUp,
  Globe,
  Image as ImageIcon,
  Maximize2,
  Paperclip,
  Plus,
  RotateCcw,
  ShieldAlert,
  Square,
  Terminal,
  UserCheck,
  X,
  Zap,
} from 'lucide-react'
import { resolveApiUrl } from '@/api/client'
import {
  deleteAgentThread,
  fetchAgentThreadDetail,
  fetchAgentThreads,
  fetchCandidateDetail,
  fetchCandidateFeed,
  fetchKbDocuments,
  renameAgentThread,
  resumeAgentRunStream,
  streamAgentChat,
  togglePinAgentThread,
  undoAgentAction,
  uploadAgentFile,
} from '@/api/hirejudge'
import {
  createPersonalRule,
  fetchPersonalRules,
  fetchStudyDocuments,
} from '@/api/personal'
import type { PersonalActiveRulesSummary, PersonalRuleItem, StudyDocumentSummary } from '@/types/personal'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { InteractiveArtifactCard } from '@/components/workbench/InteractiveArtifactCard'
import { useWorkbenchStore } from '@/stores/workbench-store'
import {
  formatPreviewKey,
  formatPreviewValue,
  getActionRiskMeta,
  getApprovalFieldMeta,
  TRACE_STAGE_LABELS,
} from '@/constants/labels'
import { classifyDroppedFiles } from '@/utils/file-precheck'
import {
  formatAgentTraceBadge,
  formatCandidateLabel,
  formatDisplayText,
  formatEvidenceTag,
  resolveCandidateName,
} from '@/utils/formatters'
import { cn } from '@/lib/utils'
import type {
  AgentActionExecuted,
  AgentApprovalRequest,
  AgentPlanItem,
  AgentStageEvent,
  AgentStepEvent,
  AgentTraceStage,
  AgentUploadedFile,
  ArtifactBlockVersionState,
  CandidateSummary,
  CopilotCitationItem,
  JobProfile,
  WorkbenchHandoffEvent,
  WorkbenchId,
} from '@/types/hirejudge'

/** 与左侧导航栏一致的岗位 JD 专属几何图标。 */
function JdBadgeIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 18 18"
      fill="none"
      aria-hidden="true"
      className={className}
      width="14"
      height="14"
    >
      <rect
        x="1.5"
        y="2"
        width="15"
        height="14"
        rx="3.5"
        stroke="currentColor"
        strokeWidth="1.45"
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

/** 将总耗时换算为易读中文时长（ms / 秒 / 分秒 / 小时分）。 */
function formatDuration(ms?: number): string | null {
  if (ms === undefined || ms === null || !Number.isFinite(ms) || ms <= 0) return null
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} 秒`
  if (ms < 3_600_000) {
    const mins = Math.floor(ms / 60_000)
    const secs = Math.round((ms % 60_000) / 1000)
    return secs > 0 ? `${mins} 分 ${secs} 秒` : `${mins} 分`
  }
  const hours = Math.floor(ms / 3_600_000)
  const mins = Math.round((ms % 3_600_000) / 60_000)
  return mins > 0 ? `${hours} 小时 ${mins} 分` : `${hours} 小时`
}

/** 图3：将单步思考/工具耗时换算为紧凑易读单位（ms / s / m / h）。 */
function formatStepLatency(ms?: number): string | null {
  if (ms === undefined || ms === null || !Number.isFinite(ms) || ms <= 0) return null
  if (ms < 1000) return `${Math.round(ms)}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`
  if (ms < 3_600_000) {
    const mins = Math.floor(ms / 60_000)
    const secs = Math.round((ms % 60_000) / 1000)
    return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`
  }
  const hours = Math.floor(ms / 3_600_000)
  const mins = Math.round((ms % 3_600_000) / 60_000)
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`
}

/** 严格校验外链协议，仅放行 http/https/mailto，阻断 javascript:/data: 等不安全协议。 */
function sanitizeExternalHref(rawUrl: string): string | null {
  const trimmed = rawUrl.trim()
  if (!trimmed) return null
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:' || parsed.protocol === 'mailto:') {
      return parsed.href
    }
  } catch {
    return null
  }
  return null
}

/** 剥离裸 URL 末尾误粘连的中英文标点与不成对右括号，避免破坏跳转地址。 */
function splitTrailingUrlPunctuation(rawUrl: string): { url: string; trailing: string } {
  let url = rawUrl
  let trailing = ''
  const trailingPunctRe = /[.,;:!?'"，。；：！？、》」』】）>\]]$/
  while (url.length > 0) {
    const last = url[url.length - 1]
    if (last === ')') {
      const openCount = (url.match(/\(/g) ?? []).length
      const closeCount = (url.match(/\)/g) ?? []).length
      if (closeCount > openCount) {
        trailing = last + trailing
        url = url.slice(0, -1)
        continue
      }
      break
    }
    if (trailingPunctRe.test(last)) {
      trailing = last + trailing
      url = url.slice(0, -1)
      continue
    }
    break
  }
  return { url, trailing }
}

const INLINE_LINK_CLASS =
  'font-medium text-[#2563eb] underline decoration-[#2563eb]/45 underline-offset-[3px] transition-colors hover:text-[#1d4ed8] hover:decoration-[#1d4ed8] focus-visible:rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#2563eb]'

function renderInlineTokens(
  text: string,
  citations: CopilotCitationItem[],
  onClickCitation: (citation: CopilotCitationItem) => void,
  depth = 0
): React.ReactNode[] {
  const citationByTag = new Map(citations.map((c) => [c.tag.toUpperCase(), c]))
  const parts = text.split(
    /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]\n]+\]\((?:https?:\/\/|mailto:)[^\s)\n]+\)|https?:\/\/[^\s<>「」『』【】（）\u4e00-\u9fff]+|\[(?:E|依据\s*)\d+\]|\/api\/v1\/agent\/files\/[0-9a-f-]+\/download)/gi
  )
  return parts.map((part, idx) => {
    if (!part) return null
    if (part.startsWith('/api/v1/agent/files/') && part.endsWith('/download')) {
      return (
        <a
          key={idx}
          href={part}
          download
          className="mx-1 inline-flex items-center gap-1 rounded-md border border-[#e2e4e8] bg-[#f7f8fa] px-2 py-0.5 text-[12px] font-medium text-[#1d4ed8] hover:bg-[#ebf3fe] hover:underline"
        >
          <Download size={12} aria-hidden />
          下载导出文件
        </a>
      )
    }
    const mdLinkMatch = /^\[([^\]\n]+)\]\(((?:https?:\/\/|mailto:)[^\s)\n]+)\)$/i.exec(part)
    if (mdLinkMatch) {
      const label = mdLinkMatch[1]
      const safeHref = sanitizeExternalHref(mdLinkMatch[2])
      if (safeHref) {
        return (
          <a
            key={idx}
            href={safeHref}
            target="_blank"
            rel="noopener noreferrer"
            className={`${INLINE_LINK_CLASS} break-words`}
          >
            {formatDisplayText(label)}
            <ExternalLink size={12} aria-hidden className="ml-0.5 inline-block align-[-1px] opacity-80" />
          </a>
        )
      }
      return <React.Fragment key={idx}>{formatDisplayText(label)}</React.Fragment>
    }
    if (/^https?:\/\//i.test(part)) {
      const { url, trailing } = splitTrailingUrlPunctuation(part)
      const safeHref = sanitizeExternalHref(url)
      if (safeHref) {
        return (
          <React.Fragment key={idx}>
            <a
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              className={`${INLINE_LINK_CLASS} break-all`}
            >
              {url}
              <ExternalLink size={12} aria-hidden className="ml-0.5 inline-block align-[-1px] opacity-80" />
            </a>
            {trailing ? formatDisplayText(trailing) : null}
          </React.Fragment>
        )
      }
    }
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      const inner = part.slice(2, -2)
      return (
        <strong key={idx} className="font-semibold text-[#18181b]">
          {depth < 2 ? renderInlineTokens(inner, citations, onClickCitation, depth + 1) : formatDisplayText(inner)}
        </strong>
      )
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      const inner = part.slice(1, -1).trim()
      if (/^https?:\/\/\S+$/i.test(inner)) {
        const safeHref = sanitizeExternalHref(inner)
        if (safeHref) {
          return (
            <a
              key={idx}
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              className={`${INLINE_LINK_CLASS} break-all`}
            >
              {inner}
              <ExternalLink size={12} aria-hidden className="ml-0.5 inline-block align-[-1px] opacity-80" />
            </a>
          )
        }
      }
      return (
        <code
          key={idx}
          className="rounded-[5px] bg-[#f1f3f5] px-1.5 py-0.5 font-mono text-[12.5px] text-[#18181b]"
        >
          {formatDisplayText(part.slice(1, -1))}
        </code>
      )
    }
    const evMatch = /^\[(?:E|依据\s*)(\d+)\]$/i.exec(part)
    if (evMatch) {
      const num = evMatch[1]
      const tag = `E${num}`
      const hit = citationByTag.get(tag)
      if (hit) {
        return (
          <button
            key={idx}
            type="button"
            onClick={() => onClickCitation(hit)}
            title={`${formatCandidateLabel(hit.candidateCode)} · ${hit.section}：${formatDisplayText(hit.quote)}`}
            className="mx-0.5 inline-flex items-center rounded-md border border-[#dbeafe] bg-[#eff6ff] px-1.5 py-0 text-[11px] font-medium text-[#1d4ed8] transition-colors hover:bg-[#1d4ed8] hover:text-white"
          >
            依据 {num}
          </button>
        )
      }
      return (
        <span
          key={idx}
          className="mx-0.5 inline-flex items-center rounded-md border border-[#e4e5e9] bg-[#f4f4f5] px-1.5 py-0 text-[11px] font-medium text-[#52525b]"
        >
          依据 {num}
        </span>
      )
    }
    return <React.Fragment key={idx}>{formatDisplayText(part)}</React.Fragment>
  })
}

function CodeArtifactBlock({
  lang,
  code,
  closed,
  citations,
  onClickCitation,
}: {
  lang: string
  code: string
  closed: boolean
  citations: CopilotCitationItem[]
  onClickCitation: (citation: CopilotCitationItem) => void
}) {
  const normLang = lang.toLowerCase().trim()
  const isHtmlPreviewable =
    normLang === 'html' ||
    normLang === 'htm' ||
    normLang === 'svg' ||
    (!normLang && /<!doctype\s+html|<html[\s>]/i.test(code))
  const isDocPreviewable = normLang === 'markdown' || normLang === 'md'
  const canPreview = isHtmlPreviewable || isDocPreviewable

  const [mode, setMode] = React.useState<'preview' | 'code'>(() =>
    canPreview && closed ? 'preview' : 'code'
  )
  const [copied, setCopied] = React.useState(false)
  const prevClosedRef = React.useRef(closed)

  React.useEffect(() => {
    if (!prevClosedRef.current && closed && canPreview) {
      setMode('preview')
    }
    prevClosedRef.current = closed
  }, [closed, canPreview])

  const previewHtmlDoc = React.useMemo(() => {
    if (!isHtmlPreviewable) return ''
    if (normLang === 'svg') {
      return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>body{margin:0;padding:16px;display:grid;place-items:center;background:#fff;font-family:system-ui,sans-serif;}</style></head><body>${code}</body></html>`
    }
    return code
  }, [code, isHtmlPreviewable, normLang])

  const handleCopy = () => {
    void navigator.clipboard?.writeText(code).then(() => {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    })
  }

  const handleDownload = () => {
    const ext = isHtmlPreviewable ? (normLang === 'svg' ? 'svg' : 'html') : isDocPreviewable ? 'md' : normLang || 'txt'
    const mime = isHtmlPreviewable
      ? normLang === 'svg'
        ? 'image/svg+xml;charset=utf-8'
        : 'text/html;charset=utf-8'
      : 'text/plain;charset=utf-8'
    const blob = new Blob([code], { type: mime })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `hirejudge-preview.${ext}`
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  const handleOpenNewTab = () => {
    if (!isHtmlPreviewable) return
    const blob = new Blob([previewHtmlDoc], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    window.open(url, '_blank', 'noopener,noreferrer')
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  }

  const label = isHtmlPreviewable
    ? normLang === 'svg'
      ? 'SVG 图形'
      : 'HTML 页面'
    : isDocPreviewable
      ? 'Markdown 文档'
      : normLang || '代码'

  return (
    <div className="code-artifact-card my-3">
      <div className="code-artifact-head">
        <div className="code-artifact-lang">
          {isHtmlPreviewable ? (
            <Eye size={13} aria-hidden />
          ) : isDocPreviewable ? (
            <FileText size={13} aria-hidden />
          ) : (
            <Code2 size={13} aria-hidden />
          )}
          <span>{label}</span>
          {!closed && <span className="text-[11px] text-[#71717a]">生成中…</span>}
        </div>
        <div className="code-artifact-actions">
          {canPreview && (
            <div className="code-artifact-tabs" role="tablist" aria-label="视图切换">
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'preview'}
                className={mode === 'preview' ? 'code-tab is-active' : 'code-tab'}
                onClick={() => setMode('preview')}
              >
                <Eye size={12} aria-hidden />
                <span>{isHtmlPreviewable ? '实时预览' : '排版预览'}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'code'}
                className={mode === 'code' ? 'code-tab is-active' : 'code-tab'}
                onClick={() => setMode('code')}
              >
                <Code2 size={12} aria-hidden />
                <span>源码</span>
              </button>
            </div>
          )}
          {isHtmlPreviewable && (
            <button
              type="button"
              className="code-action-btn"
              title="在新标签页全屏预览"
              onClick={handleOpenNewTab}
            >
              <ExternalLink size={12} aria-hidden />
              <span>全屏</span>
            </button>
          )}
          {canPreview && (
            <button type="button" className="code-action-btn" title="下载到本地" onClick={handleDownload}>
              <Download size={12} aria-hidden />
              <span>下载</span>
            </button>
          )}
          <button type="button" className="code-action-btn" onClick={handleCopy}>
            {copied ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
            <span>{copied ? '已复制' : '复制'}</span>
          </button>
        </div>
      </div>

      {mode === 'preview' && isHtmlPreviewable ? (
        <div className="code-preview-frame-wrap">
          <iframe
            title="HTML 安全沙盒预览"
            sandbox="allow-scripts"
            srcDoc={previewHtmlDoc}
            className="code-preview-iframe"
          />
        </div>
      ) : mode === 'preview' && isDocPreviewable ? (
        <div className="code-preview-doc">
          <CopilotMarkdown content={code} citations={citations} onClickCitation={onClickCitation} />
        </div>
      ) : (
        <pre className="code-artifact-pre">
          <code>{code}</code>
        </pre>
      )}
    </div>
  )
}

/** 精准替换 Markdown 中第 blockIndex 个 HTML/SVG 围栏代码块，保持与后端索引严格一致。 */
function replaceMarkdownHtmlBlock(markdown: string, blockIndex: number, nextHtml: string): string {
  const lines = markdown.split(/\r?\n/)
  let i = 0
  let htmlIdx = 0
  const fenceRe = /^(`{3,}|~{3,})\s*([a-zA-Z0-9_+-]*)\s*$/
  while (i < lines.length) {
    const trimmed = lines[i].trim()
    const m = fenceRe.exec(trimmed)
    if (!m) {
      i += 1
      continue
    }
    const fenceMark = m[1]
    const lang = (m[2] || '').toLowerCase().trim()
    const startLine = i
    i += 1
    const codeLines: string[] = []
    let endLine = lines.length - 1
    while (i < lines.length) {
      if (lines[i].trim().startsWith(fenceMark) && lines[i].trim().length >= fenceMark.length) {
        endLine = i
        i += 1
        break
      }
      codeLines.push(lines[i])
      i += 1
    }
    const rawCode = codeLines.join('\n')
    const isHtml =
      lang === 'html' ||
      lang === 'htm' ||
      lang === 'svg' ||
      (!lang && /<!doctype\s+html|<html[\s>]/i.test(rawCode))
    if (isHtml) {
      if (htmlIdx === blockIndex) {
        const replacement = [`${fenceMark}${lang || 'html'}`, ...nextHtml.split(/\r?\n/), fenceMark]
        lines.splice(startLine, endLine - startLine + 1, ...replacement)
        return lines.join('\n')
      }
      htmlIdx += 1
    }
  }
  return markdown
}

/** 根据本轮上传的办公附件类型，生成贴合场景的「一键升维为交互办公作品」建议胶囊。 */
function buildFileUpgradePrompts(
  files: AgentUploadedFile[],
  content: string
): Array<{ label: string; prompt: string }> {
  if (!files.length) return []
  // 已经生成了交互 HTML 作品则不再重复推荐，减少界面噪音
  if (/```(?:html|htm)\b/i.test(content) || /<!doctype\s+html/i.test(content)) return []
  const exts = files.map((f) => f.fileExt.toLowerCase().replace(/^\./, ''))
  const names = files.map((f) => f.fileName).join('、')
  const hasTable = exts.some((e) => e === 'xlsx' || e === 'xls' || e === 'csv')
  const hasDoc = exts.some((e) =>
    ['docx', 'doc', 'pptx', 'ppt', 'wps', 'dps', 'rtf', 'pdf', 'epub', 'html', 'htm', 'odt', 'md', 'txt'].includes(e)
  )

  if (hasTable) {
    return [
      {
        label: '转为交互筛选看板',
        prompt: `基于刚才已精确统计好的附件「${names}」数据，直接制作一份可交互的数据看板页面（含筛选切换、核心 KPI 卡片与原生 SVG 可视化图表，零外链离线可用）。`,
      },
      {
        label: '生成滑块测算器',
        prompt: `基于刚才附件「${names}」的关键指标，制作一个可拖动滑块实时重算核心结果的动态测算器页面（支持一键重置初始参数，零外链离线可用）。`,
      },
    ]
  }
  if (hasDoc) {
    return [
      {
        label: '转为可勾选交互 SOP',
        prompt: `将刚才分析的文档「${names}」转化为一份支持关键词搜索、点击展开详情与步骤勾选进度的交互式流程指引（SOP）页面。`,
      },
      {
        label: '生成 16:9 汇报幻灯片',
        prompt: `将刚才文档「${names}」的核心结论提炼为一版 6 页 16:9 演示幻灯片页面，并为每页编写口语化演讲提词备注。`,
      },
    ]
  }
  return []
}

function MarkdownTableBlock({
  headerCells,
  bodyRows,
  citations,
  onClickCitation,
}: {
  headerCells: string[]
  bodyRows: string[][]
  citations: CopilotCitationItem[]
  onClickCitation: (citation: CopilotCitationItem) => void
}) {
  const [expanded, setExpanded] = React.useState(false)
  const [copied, setCopied] = React.useState(false)
  const dialogRef = React.useRef<HTMLDialogElement>(null)
  const pressedOutsideRef = React.useRef(false)
  const titleId = React.useId()

  const colCount = Math.max(headerCells.length, ...bodyRows.map((r) => r.length), 1)
  const rowCount = bodyRows.length
  const tableSizeClass = colCount <= 2 ? 'is-compact-cols' : colCount >= 5 ? 'is-wide-cols' : ''

  React.useEffect(() => {
    const dlg = dialogRef.current
    if (!dlg) return
    if (expanded) {
      if (!dlg.open) dlg.showModal()
    } else if (dlg.open) {
      dlg.close()
    }
  }, [expanded])

  const handleCopyTable = async () => {
    const sep = headerCells.map(() => '---')
    const mdLines = [
      `| ${headerCells.join(' | ')} |`,
      `| ${sep.join(' | ')} |`,
      ...bodyRows.map((row) => `| ${row.join(' | ')} |`),
    ].join('\n')
    try {
      await navigator.clipboard.writeText(mdLines)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      // ignore clipboard permission error
    }
  }

  const isPointerOutsideDialog = (e: React.PointerEvent<HTMLDialogElement>) => {
    const dlg = dialogRef.current
    if (!dlg) return false
    const r = dlg.getBoundingClientRect()
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
  }

  const renderTable = (inModal: boolean) => (
    <table className={cn('hj-md-table text-[13px]', tableSizeClass)}>
      <thead>
        <tr>
          {headerCells.map((h, ci) => (
            <th key={ci} scope="col">
              {renderInlineTokens(h, citations, onClickCitation)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {bodyRows.map((row, ri) => (
          <tr key={ri} className="transition-colors hover:bg-[#f8fafc]">
            {headerCells.map((_, ci) => (
              <td key={ci} className={cn('text-[#3f3f46]', inModal && 'text-[#27272a]')}>
                {renderInlineTokens(row[ci] ?? '', citations, onClickCitation)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-[#e5e7eb] bg-white">
      <div className="flex items-center justify-between gap-2 border-b border-[#f0f1f3] bg-[#fafafa] px-3 py-1.5 text-[11.5px] text-[#71717a]">
        <span>
          表格 · {rowCount} 行 × {colCount} 列
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => void handleCopyTable()}
            aria-label="复制表格内容"
            title="复制 Markdown 表格"
            className="inline-flex min-h-[26px] items-center gap-1 rounded-md px-2 py-0.5 text-[11.5px] text-[#52525b] transition-colors hover:bg-[#eceef2] hover:text-[#18181b] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[#2563eb]"
          >
            {copied ? <Check size={12} className="text-[#15803d]" aria-hidden /> : <Copy size={12} aria-hidden />}
            <span>{copied ? '已复制' : '复制'}</span>
          </button>
          <button
            type="button"
            onClick={() => setExpanded(true)}
            aria-label="放大查看表格"
            title="放大全屏查看表格"
            className="inline-flex min-h-[26px] items-center gap-1 rounded-md px-2 py-0.5 text-[11.5px] font-medium text-[#3f3f46] transition-colors hover:bg-[#eceef2] hover:text-[#18181b] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[#2563eb]"
          >
            <Maximize2 size={12} aria-hidden />
            <span>放大</span>
          </button>
        </div>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-label={`数据表格，共 ${rowCount} 行 ${colCount} 列`}
        className="hj-md-table-scroll max-h-[520px]"
      >
        {renderTable(false)}
      </div>

      <dialog
        ref={dialogRef}
        aria-labelledby={titleId}
        {...({ closedby: 'any' } as Record<string, unknown>)}
        className="hj-md-table-dialog"
        onClose={() => {
          if (dialogRef.current) dialogRef.current.returnValue = ''
          setExpanded(false)
        }}
        onPointerDown={(e) => {
          pressedOutsideRef.current = isPointerOutsideDialog(e)
        }}
        onPointerUp={(e) => {
          if (pressedOutsideRef.current && isPointerOutsideDialog(e)) {
            setExpanded(false)
          }
          pressedOutsideRef.current = false
        }}
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-[#e5e7eb] bg-[#fafafa] px-5 py-3.5">
          <div className="flex items-baseline gap-2.5">
            <h1 id={titleId} className="text-[15px] font-semibold text-[#18181b]">
              表格放大查看
            </h1>
            <span className="text-[12px] text-[#71717a]">
              共 {rowCount} 行 × {colCount} 列
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void handleCopyTable()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#dcdde2] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#3f3f46] hover:bg-[#f4f4f5]"
            >
              {copied ? <Check size={13} className="text-[#15803d]" aria-hidden /> : <Copy size={13} aria-hidden />}
              <span>{copied ? '已复制表格' : '复制表格'}</span>
            </button>
            <button
              type="button"
              autoFocus
              aria-label="关闭表格放大视图"
              onClick={() => setExpanded(false)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#dcdde2] bg-white text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]"
            >
              <X size={15} aria-hidden />
            </button>
          </div>
        </div>
        <div
          tabIndex={0}
          role="region"
          aria-label="放大查看的完整表格内容"
          className="hj-md-table-scroll min-h-0 flex-1 bg-white"
        >
          {expanded ? renderTable(true) : null}
        </div>
      </dialog>
    </div>
  )
}

function CopilotMarkdown({
  content,
  citations,
  onClickCitation,
  runId,
  artifactVersions,
  onArtifactPersisted,
}: {
  content: string
  citations: CopilotCitationItem[]
  onClickCitation: (citation: CopilotCitationItem) => void
  runId?: string
  artifactVersions?: Record<string, ArtifactBlockVersionState>
  onArtifactPersisted?: (
    blockIndex: number,
    nextHtml: string,
    versionState: ArtifactBlockVersionState
  ) => void
}) {
  const lines = content.split(/\r?\n/)
  const blocks: React.ReactNode[] = []
  let i = 0
  let htmlBlockIdx = 0

  while (i < lines.length) {
    const rawLine = lines[i]
    const trimmed = rawLine.trim()

    if (!trimmed) {
      i += 1
      continue
    }

    // 围栏代码块（HTML/SVG 走升级版交互办公作品卡，Markdown/普通代码保留轻量卡片）
    const fenceMatch = /^(`{3,}|~{3,})\s*([a-zA-Z0-9_+-]*)\s*$/.exec(trimmed)
    if (fenceMatch) {
      const fenceMark = fenceMatch[1]
      const lang = fenceMatch[2] || ''
      const startIdx = i
      i += 1
      const codeLines: string[] = []
      let closed = false
      while (i < lines.length) {
        if (lines[i].trim().startsWith(fenceMark) && lines[i].trim().length >= fenceMark.length) {
          closed = true
          i += 1
          break
        }
        codeLines.push(lines[i])
        i += 1
      }
      const codeStr = codeLines.join('\n')
      const normLang = lang.toLowerCase().trim()
      const isHtmlArtifact =
        normLang === 'html' ||
        normLang === 'htm' ||
        normLang === 'svg' ||
        (!normLang && /<!doctype\s+html|<html[\s>]/i.test(codeStr))
      if (isHtmlArtifact) {
        const curHtmlIdx = htmlBlockIdx
        htmlBlockIdx += 1
        blocks.push(
          <InteractiveArtifactCard
            key={`artifact-${runId || 'live'}-${curHtmlIdx}`}
            lang={normLang || 'html'}
            code={codeStr}
            closed={closed}
            blockIndex={curHtmlIdx}
            runId={runId}
            initialVersionState={artifactVersions?.[String(curHtmlIdx)]}
            onArtifactPersisted={onArtifactPersisted}
          />
        )
      } else {
        blocks.push(
          <CodeArtifactBlock
            key={`code-${startIdx}`}
            lang={lang}
            code={codeStr}
            closed={closed}
            citations={citations}
            onClickCitation={onClickCitation}
          />
        )
      }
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
        <MarkdownTableBlock
          key={`tbl-${i}`}
          headerCells={headerCells}
          bodyRows={bodyRows}
          citations={citations}
          onClickCitation={onClickCitation}
        />
      )
      continue
    }

    const imgMatch = /^!\[([^\]]*)\]\(([^)\s]+)\)$/.exec(trimmed)
    if (imgMatch && /^\/api\/v1\/agent\/(lark|dingtalk|wecom)-qr\/[a-zA-Z0-9_-]+\.png$/i.test(imgMatch[2])) {
      const defaultAlt = imgMatch[2].includes('/dingtalk-qr/')
        ? '钉钉扫码授权二维码'
        : imgMatch[2].includes('/wecom-qr/')
          ? '企业微信扫码授权二维码'
          : '飞书扫码授权二维码'
      blocks.push(
        <div
          key={`qr-${i}`}
          className="my-3 inline-flex flex-col items-center rounded-xl border border-[#e5e7eb] bg-white p-3.5 shadow-sm"
        >
          <img
            src={resolveApiUrl(imgMatch[2])}
            alt={imgMatch[1] || defaultAlt}
            className="h-56 w-56 rounded-lg object-contain"
          />
          {imgMatch[1] ? (
            <span className="mt-2 text-[12px] text-[#71717a]">{imgMatch[1]}</span>
          ) : null}
        </div>
      )
      i += 1
      continue
    }

    const hMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed)
    if (hMatch) {
      blocks.push(
        <h4 key={`h-${i}`} className="mb-1.5 mt-4 text-[15px] font-semibold text-[#18181b] first:mt-0">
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
          className="my-2.5 border-l-2 border-[#d4d4d8] pl-3.5 text-[13.5px] leading-relaxed text-[#52525b]"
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
            'my-2.5 space-y-1.5 pl-5 text-[14.5px] leading-[1.72] text-[#1f2328]',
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
      <p key={`p-${i}`} className="my-2 text-[14.5px] leading-[1.72] text-[#1f2328] first:mt-0">
        {renderInlineTokens(trimmed, citations, onClickCitation)}
      </p>
    )
    i += 1
  }

  return <div className="space-y-0.5">{blocks}</div>
}

const TRACE_STAGE_META: Record<AgentTraceStage, { badge: string; tone: string }> = {
  thinking: { badge: TRACE_STAGE_LABELS.thinking, tone: 'is-thinking' },
  planning: { badge: TRACE_STAGE_LABELS.planning, tone: 'is-planning' },
  orchestration: { badge: TRACE_STAGE_LABELS.orchestration, tone: 'is-orchestration' },
  sub_agent: { badge: TRACE_STAGE_LABELS.sub_agent, tone: 'is-sub-agent' },
  tool_call: { badge: TRACE_STAGE_LABELS.tool_call, tone: 'is-tool-call' },
  reflection: { badge: TRACE_STAGE_LABELS.reflection, tone: 'is-reflection' },
  synthesis: { badge: TRACE_STAGE_LABELS.synthesis, tone: 'is-synthesis' },
}

function inferTraceStage(entry: {
  stage?: AgentTraceStage
  kind?: 'stage' | 'agent' | 'tool'
  name?: string
  ok?: boolean
}): AgentTraceStage {
  if (entry.stage && entry.stage in TRACE_STAGE_META) return entry.stage
  if (entry.name === 'plan_tasks') return 'planning'
  if (entry.name === 'delegate' || entry.name === 'delegate_parallel') return 'orchestration'
  if (entry.kind === 'agent') return 'sub_agent'
  if (entry.ok === false) return 'reflection'
  return 'tool_call'
}

/** 将同一 spanId 下的子工具/反思步骤归拢到其所属 Sub-Agent 节点下方，保证并发执行时仍呈清晰层级。 */
const PLAN_STATUS_SR_LABEL: Record<AgentPlanItem['status'], string> = {
  done: '已完成',
  in_progress: '进行中',
  pending: '待执行',
  failed: '执行失败',
  skipped: '已跳过',
}

/** 极简浅灰圆角任务规划进度清单（独立展示于思考链路折叠区上方，始终清晰可见）。 */
function TaskPlanChecklist({
  items,
  settled,
}: {
  items: AgentPlanItem[]
  settled: boolean
}) {
  if (!items.length) return null
  return (
    <div className="task-plan-card">
      <ol role="list" className="task-plan-list" aria-label="任务执行计划">
        {items.map((item, idx) => {
          const effectiveStatus: AgentPlanItem['status'] =
            settled && (item.status === 'pending' || item.status === 'in_progress')
              ? 'done'
              : item.status
          const cleanTitle = formatDisplayText(item.title).replace(/^\s*\d+[.、)\s]+/, '')
          return (
            <li
              key={item.id || `${idx}-${item.title}`}
              className={cn(
                'task-plan-row',
                effectiveStatus === 'done' && 'is-done',
                effectiveStatus === 'in_progress' && 'is-active',
                effectiveStatus === 'pending' && 'is-pending',
                effectiveStatus === 'failed' && 'is-failed',
                effectiveStatus === 'skipped' && 'is-skipped'
              )}
            >
              <span className="task-plan-icon">
                {effectiveStatus === 'done' ? (
                  <CheckCircle2 size={15.5} strokeWidth={1.7} aria-hidden="true" />
                ) : effectiveStatus === 'in_progress' ? (
                  <span role="progressbar" aria-label="进行中" className="task-plan-spinner" />
                ) : effectiveStatus === 'failed' ? (
                  <AlertCircle size={15.5} strokeWidth={1.7} aria-hidden="true" />
                ) : (
                  <Circle size={15} strokeWidth={1.6} aria-hidden="true" />
                )}
              </span>
              {effectiveStatus !== 'in_progress' && (
                <span className="sr-only">{PLAN_STATUS_SR_LABEL[effectiveStatus]}：</span>
              )}
              <span className="task-plan-text">{cleanTitle}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function organizeTraceTimeline(entries: TraceEntry[]): Array<{ entry: TraceEntry; nested: boolean }> {
  const parentSpanIds = new Set(
    entries.filter((e) => e.stage === 'sub_agent' && e.spanId).map((e) => e.spanId as string)
  )
  const childrenBySpan = new Map<string, TraceEntry[]>()
  for (const e of entries) {
    if (e.stage !== 'sub_agent' && e.spanId && parentSpanIds.has(e.spanId)) {
      const list = childrenBySpan.get(e.spanId) ?? []
      list.push(e)
      childrenBySpan.set(e.spanId, list)
    }
  }
  const ordered: Array<{ entry: TraceEntry; nested: boolean }> = []
  for (const e of entries) {
    if (e.stage !== 'sub_agent' && e.spanId && parentSpanIds.has(e.spanId)) {
      continue
    }
    ordered.push({ entry: e, nested: Boolean(e.parentAgent && e.stage !== 'sub_agent') })
    if (e.stage === 'sub_agent' && e.spanId) {
      const kids = childrenBySpan.get(e.spanId)
      if (kids?.length) {
        for (const kid of kids) {
          ordered.push({ entry: kid, nested: true })
        }
      }
    }
  }
  return ordered
}

interface TraceEntry {
  kind: 'stage' | 'agent' | 'tool'
  stage: AgentTraceStage
  agent: string
  name: string
  summary: string
  argsPreview?: string
  detail?: string
  planItems?: AgentPlanItem[]
  parentAgent?: string
  spanId?: string
  ok?: boolean
  latencyMs?: number
  live?: boolean
}

interface ApprovalStateItem extends AgentApprovalRequest {
  resolved?: 'approved' | 'rejected' | 'edited'
  resolving?: boolean
  expiredHint?: string
}

interface Turn {
  runId?: string
  question: string
  attachedFiles: AgentUploadedFile[]
  brief?: string
  thinking?: string
  streamingThinking?: string
  content: string
  artifactVersions?: Record<string, ArtifactBlockVersionState>
  jobId: string | null
  plan: AgentPlanItem[]
  trace: TraceEntry[]
  approvals: ApprovalStateItem[]
  executed: AgentActionExecuted[]
  handoff?: WorkbenchHandoffEvent
  habitSuggestion?: string
  habitSuggestionState?: 'pending' | 'accepted' | 'dismissed'
  citations: CopilotCitationItem[]
  startedAt: number
  durationMs?: number
  status?: string
  error?: string
}

interface Thread {
  id: string
  title: string
  backendThreadId: string | null
  loaded?: boolean
  pinned?: boolean
  context?: { jobId: string | null; candidateId: string | null; candidateCode: string | null }
  turns: Turn[]
}

const SESSION_THREAD_KEY = 'hirejudge:active_thread_id'

function saveActiveThreadPointer(threadId: string | null, workspaceId: WorkbenchId = 'hiring') {
  try {
    const key = `${SESSION_THREAD_KEY}:${workspaceId}`
    if (threadId) window.sessionStorage.setItem(key, threadId)
    else window.sessionStorage.removeItem(key)
  } catch {
    // 忽略无痕模式存储限制
  }
}

function readActiveThreadPointer(workspaceId: WorkbenchId = 'hiring'): string | null {
  try {
    return window.sessionStorage.getItem(`${SESSION_THREAD_KEY}:${workspaceId}`)
  } catch {
    return null
  }
}

interface CopilotProps {
  workspaceId: WorkbenchId
  visible: boolean
  jobs: JobProfile[]
  activeCandidateCode: string | null
  newChat: number
  requestedThread: { id: string; seq?: number } | null
  deleteThreadRequest?: { id: string; seq: number } | null
  pinThreadRequest?: { id: string; pinned: boolean; seq: number } | null
  renameThreadRequest?: { id: string; title: string; seq: number } | null
  onThreads: (
    threads: (Pick<Thread, 'id' | 'title'> & { streaming?: boolean; pinned?: boolean })[],
    active: string | null
  ) => void
  onUpload: (files: File[], jobId: string | null) => void
  onOfferAction: () => void
  onSwitchWorkbench?: (id: WorkbenchId, handoffPrompt?: string) => void
  onDataMutated?: () => void
  onSelectJob?: (jobId: string) => void
  onPersonalActiveRules?: (summary: PersonalActiveRulesSummary) => void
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
  const [draftArgs, setDraftArgs] = React.useState<Record<string, string | boolean>>(() => {
    const init: Record<string, string | boolean> = {}
    for (const field of item.editableFields || []) {
      const meta = getApprovalFieldMeta(field)
      const v = item.args?.[field]
      if (meta.kind === 'boolean' || typeof v === 'boolean') {
        init[field] = Boolean(v)
      } else {
        init[field] = v === undefined || v === null ? '' : String(v)
      }
    }
    return init
  })

  const riskMeta = getActionRiskMeta(item.risk, item.action, item.label)

  const commitEdit = () => {
    const parsed: Record<string, unknown> = {}
    for (const [k, rawVal] of Object.entries(draftArgs)) {
      const meta = getApprovalFieldMeta(k)
      const orig = item.args?.[k]
      if (meta.kind === 'boolean' || typeof orig === 'boolean') {
        parsed[k] = typeof rawVal === 'boolean' ? rawVal : rawVal === 'true' || rawVal === '是'
      } else if (meta.kind === 'number' || typeof orig === 'number') {
        const n = Number(rawVal)
        parsed[k] = Number.isFinite(n) ? n : orig
      } else {
        parsed[k] = String(rawVal)
      }
    }
    onDecide('edit', parsed)
  }

  return (
    <section
      className="my-3 overflow-hidden rounded-xl border border-[#dcdde2] bg-white text-[13px]"
      aria-label={`待审批操作：${item.label}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#ebebee] bg-[#fafafa] px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <ShieldAlert size={15} className="text-[#b45309]" aria-hidden />
          <strong className="font-semibold text-[#18181b]">{item.label}</strong>
        </div>
        <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', riskMeta.cls)}>
          {riskMeta.text}
        </span>
      </div>

      <div className="p-3.5">
        {!item.resolved && !item.expiredHint && item.reasonHint && (
          <p className="mb-2.5 text-[12px] text-[#5c616b]">{item.reasonHint}</p>
        )}

        <dl className="grid grid-cols-1 gap-x-4 gap-y-2.5 rounded-lg border border-[#ebebee] bg-[#f8f9fa] p-3 sm:grid-cols-2">
          {Object.entries(item.preview || {}).map(([k, v]) => {
            const valText = formatPreviewValue(v)
            const isWide = valText.length > 26 || valText.includes('\n')
            return (
              <div key={k} className={cn('min-w-0', isWide && 'sm:col-span-2')}>
                <dt className="text-[11px] text-[#5c616b]">{formatPreviewKey(k)}</dt>
                <dd className="mt-0.5 whitespace-pre-wrap break-words font-medium leading-relaxed text-[#18181b]">
                  {valText}
                </dd>
              </div>
            )
          })}
        </dl>

        {editing && item.editableFields.length > 0 && !item.resolved && (
          <div className="mt-2.5 grid gap-2.5 rounded-lg border border-[#e4e4e7] p-3">
            {item.editableFields.map((field) => {
              const meta = getApprovalFieldMeta(field)
              const val = draftArgs[field]
              const fieldId = `approval-${item.actionId}-${field}`
              if (meta.kind === 'boolean') {
                return (
                  <label key={field} htmlFor={fieldId} className="flex cursor-pointer items-center gap-2 text-[12.5px] text-[#18181b]">
                    <input
                      id={fieldId}
                      type="checkbox"
                      checked={Boolean(val)}
                      onChange={(e) => setDraftArgs((prev) => ({ ...prev, [field]: e.target.checked }))}
                      className="h-4 w-4 accent-[#18181b]"
                    />
                    <span>{meta.label}</span>
                  </label>
                )
              }
              return (
                <div key={field} className="grid gap-1 text-[12px] text-[#3f3f46]">
                  <label htmlFor={fieldId} className="font-medium">
                    {meta.label}
                  </label>
                  {meta.kind === 'select' && meta.options ? (
                    <select
                      id={fieldId}
                      value={String(val ?? '')}
                      onChange={(e) => setDraftArgs((prev) => ({ ...prev, [field]: e.target.value }))}
                      className="rounded-md border border-[#d4d4d8] bg-white px-2.5 py-1.5 text-[12.5px] text-[#18181b]"
                    >
                      {meta.options.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  ) : meta.kind === 'textarea' ? (
                    <textarea
                      id={fieldId}
                      rows={2}
                      value={String(val ?? '')}
                      placeholder={meta.placeholder}
                      onChange={(e) => setDraftArgs((prev) => ({ ...prev, [field]: e.target.value }))}
                      className="rounded-md border border-[#d4d4d8] bg-white px-2.5 py-1.5 text-[12.5px] text-[#18181b]"
                    />
                  ) : (
                    <input
                      id={fieldId}
                      type={meta.kind === 'number' ? 'number' : meta.kind === 'date' ? 'date' : 'text'}
                      min={meta.min}
                      max={meta.max}
                      step={meta.step}
                      placeholder={meta.placeholder}
                      aria-invalid="false"
                      value={String(val ?? '')}
                      onChange={(e) => setDraftArgs((prev) => ({ ...prev, [field]: e.target.value }))}
                      className="rounded-md border border-[#d4d4d8] bg-white px-2.5 py-1.5 text-[12.5px] text-[#18181b]"
                    />
                  )}
                </div>
              )
            })}
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          {item.resolved ? (
            <span className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[#3f3f46]">
              <CheckCircle2 size={14} className="text-[#15803d]" aria-hidden />
              {item.resolved === 'rejected'
                ? '已拒绝执行'
                : item.resolved === 'edited'
                  ? '已修改参数并批准执行'
                  : '已批准执行'}
            </span>
          ) : item.expiredHint ? (
            <span className="inline-flex items-center gap-1.5 text-[12px] text-[#71717a]">
              {item.expiredHint}
            </span>
          ) : (
            <>
              {!editing ? (
                <button
                  type="button"
                  disabled={disabled || item.resolving}
                  onClick={() => onDecide('approve')}
                  className="rounded-lg bg-[#18181b] px-3 py-1.5 text-[12.5px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                >
                  {item.resolving ? '正在恢复执行…' : '批准执行'}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={disabled || item.resolving}
                  onClick={commitEdit}
                  className="rounded-lg bg-[#18181b] px-3 py-1.5 text-[12.5px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                >
                  {item.resolving ? '正在提交…' : '保存修改并批准'}
                </button>
              )}

              {item.editableFields.length > 0 && (
                <button
                  type="button"
                  disabled={disabled || item.resolving}
                  onClick={() => setEditing((v) => !v)}
                  className="rounded-lg border border-[#dcdde2] bg-white px-2.5 py-1.5 text-[12.5px] text-[#18181b] hover:bg-[#f7f7f8] disabled:opacity-50"
                >
                  {editing ? '取消修改' : '修改参数'}
                </button>
              )}

              <button
                type="button"
                disabled={disabled || item.resolving}
                onClick={() => onDecide('reject')}
                className="rounded-lg border border-[#dcdde2] bg-white px-2.5 py-1.5 text-[12.5px] text-[#b91c1c] hover:bg-[#fef2f2] disabled:opacity-50"
              >
                拒绝
              </button>
            </>
          )}
        </div>
      </div>
    </section>
  )
}

const PERSONAL_STARTERS = [
  {
    icon: Brain,
    label: '围绕资料做举一反三演练',
    desc: '结合你上传的 Markdown / PDF 学习资料，出换场景迁移题与反例',
    text: '请检索我学习工坊里的最新资料，挑一个核心概念用大白话讲透，并给我出一道换场景迁移思考题（先别剧透答案）。',
    roles: ['admin'] as const,
  },
  {
    icon: Zap,
    label: '一句话速记并规划今日待办',
    desc: '自动把你的想法、立马要做的事与计划分类入桶并关联目标',
    text: '帮我查一下我目前的待办清单和短长期目标进度，挑出今天最应该先拿下的 3 件事。',
    roles: ['admin'] as const,
  },
  {
    icon: Terminal,
    label: '记住一条我的个人习惯',
    desc: '直接沉淀进个人习惯记忆，以后在本工作台自动遵守（支持撤回）',
    text: '记住：以后给我讲复杂技术原理时，必须先给一句大白话总结 + 一个生活类比 + 一个容易踩坑的反例。',
    roles: ['admin'] as const,
  },
  {
    icon: BookOpen,
    label: '按我的 ME.md 约束审视方案',
    desc: '自动套用个人宪章与规则包，帮你挑出思路盲区和落地风险',
    text: '请严格按照我的个人宪章 ME.md 来帮我挑刺当前正在做的一个想法：',
    roles: ['admin'] as const,
  },
] as const

const GENERAL_STARTERS = [
  {
    icon: FileSpreadsheet,
    label: '表格与文档转为交互看板 / SOP',
    desc: '拖入 Excel、Word 或 PDF，先精准统计再一键生成测算器或流程图',
    text: '请帮我制作一个「渠道阶梯报价与毛利滑块测算器」：包含采购量、折扣率、返点比例三个可拖动滑块，实时计算成交总额、预计净利与毛利率，并附带柱状对比图与一键重置按钮。',
    roles: ['admin', 'hr', 'interviewer', 'approver', 'member'] as const,
  },
  {
    icon: FileText,
    label: '生成 16:9 演示幻灯片与提词',
    desc: '自动排好不跑版的网页幻灯片，支持全屏放映、键盘翻页与演讲提词',
    text: '请为我制作一份 5 页 16:9 的「2027 Q1 团队效率提升复盘汇报」演示幻灯片，包含核心成果指标卡、关键瓶颈拆解、下季度行动路线图，并为每一页写好口语化演讲提词备注。',
    roles: ['admin', 'hr', 'interviewer', 'approver', 'member'] as const,
  },
  {
    icon: BookOpen,
    label: '查询企业制度或转成交互指引',
    desc: '核对试用期、五险一金与年假规范，或将手册转为可勾选流程清单',
    text: '帮我查一下公司的试用期期限、社保公积金政策和年假福利制度，并整理成新员工可勾选进度的交互式入职指引清单。',
    roles: ['admin', 'hr', 'interviewer', 'approver', 'member'] as const,
  },
  {
    icon: Globe,
    label: '条件分支测评表与联网调研',
    desc: '生成填完当场出雷达图结论的诊断表单，或检索最新市场动态简报',
    text: '请帮我制作一份「团队 AI 办公成熟度快速诊断测评」：包含 6 道支持条件分支的互动题目，填完立即生成五维能力雷达图、总分档位与三条优先改进建议。',
    roles: ['admin', 'hr', 'interviewer', 'approver', 'member'] as const,
  },
]

const starters = [
  {
    icon: Columns2,
    label: '对比前三候选人',
    desc: '横向对比核心能力、简历原文证据与待核实事项',
    text: '对比当前岗位评分前三位候选人的核心能力、简历证据和待核实事项。',
    roles: ['admin', 'hr', 'interviewer'] as const,
  },
  {
    icon: BookOpen,
    label: '查询制度与定薪标准',
    desc: '查阅试用期社保、P6-P7 定薪范围与内推奖金规范',
    text: '查一下公司试用期薪资社保制度，以及 P6 到 P7 的定薪范围和内推奖金标准。',
    roles: ['admin', 'hr', 'approver'] as const,
  },
  {
    icon: Globe,
    label: '调研市场薪资行情',
    desc: '联网检索同类核心岗位的薪酬带与能力要求',
    text: '联网搜一下 2026 年上海 AI 大模型应用开发工程师的市场薪资范围与核心技能要求。',
    roles: ['admin', 'hr', 'approver'] as const,
  },
  {
    icon: FileSpreadsheet,
    label: '诊断岗位招聘漏斗',
    desc: '定位转化瓶颈并推演放宽硬门槛后的可捞回人数',
    text: '分析当前岗位的招聘漏斗卡在哪一步，如果放宽硬门槛预计能捞回多少人？',
    roles: ['admin', 'hr', 'approver'] as const,
  },
  {
    icon: UserCheck,
    label: '准备面试追问清单',
    desc: '基于候选人履历亮点与差距生成针对性面试题',
    text: '结合当前岗位评分最高候选人的简历原文与岗位差距，整理 5 道重点面试追问题及考察要点。',
    roles: ['interviewer'] as const,
  },
]

/** 通用多智能体工作区（Codex 极简工作台布局），支持多步规划、内联审批恢复、一键撤销与通用附件分析。 */
type PendingAttachment = AgentUploadedFile & {
  previewUrl?: string
  isImage?: boolean
}

type PinnedMention = {
  kind: 'candidate' | 'kb' | 'rule' | 'study'
  id: string
  label: string
  code?: string
}

type SlashCommandItem = {
  readonly cmd: string
  readonly aliases: readonly string[]
  readonly label: string
  readonly template: string
  readonly commandSlug?: string
}

const PERSONAL_DEFAULT_SLASH_COMMANDS: readonly SlashCommandItem[] = [
  {
    cmd: '/举一反三',
    aliases: ['juyifansan', 'transfer', '举一反三'],
    label: '针对知识点生成换场景迁移、边界反例与跨领域类比',
    template: '/举一反三 ',
    commandSlug: '举一反三',
  },
  {
    cmd: '/费曼检验',
    aliases: ['feiman', 'feynman', '费曼'],
    label: '用大白话复述检验真实理解度并揪出黑话盲区',
    template: '/费曼检验 ',
    commandSlug: '费曼检验',
  },
  {
    cmd: '/拆解大任务',
    aliases: ['chaijie', 'breakdown', '拆解'],
    label: '把模糊大计划拆成可立即动手的 15 分钟第一步',
    template: '/拆解大任务 ',
    commandSlug: '拆解大任务',
  },
  {
    cmd: '/记习惯',
    aliases: ['xiguan', 'habit', '记住'],
    label: '直接保存一条个人偏好习惯（可 10 分钟内撤销）',
    template: '记住：',
  },
  {
    cmd: '/周复盘',
    aliases: ['fupan', 'weekly', '复盘'],
    label: '结合近期行动与目标进度生成克制务实的周复盘',
    template: '/周复盘 帮我结合最近一周的待办和目标进度做一次复盘。',
    commandSlug: '周复盘',
  },
]

const GENERAL_SLASH_COMMANDS: readonly SlashCommandItem[] = [
  {
    cmd: '/总结',
    aliases: ['zongjie', 'summary', '总结'],
    label: '提炼文档、会议记录或长文本核心结论',
    template: '请帮我提炼以下内容的核心结论、关键数据与待办行动项：',
  },
  {
    cmd: '/表格',
    aliases: ['biaoge', 'excel', 'csv', '表格'],
    label: '分析已上传的 Excel / CSV 数据并统计汇总',
    template: '请读取我上传的表格附件，按核心维度做统计汇总并输出异常分析与图表建议。',
  },
  {
    cmd: '/制度',
    aliases: ['zhidu', 'kb', 'policy', '制度'],
    label: '检索企业内部知识库与规章制度',
    template: '请检索企业知识库中的相关规章制度，解答以下问题：',
  },
  {
    cmd: '/调研',
    aliases: ['diaoyan', 'search', 'research', '调研'],
    label: '联网检索最新行业动态与公开资料',
    template: '请联网调研以下主题的最新公开信息与趋势，并整理成结构化简报：',
  },
  {
    cmd: '/周报',
    aliases: ['zhoubao', 'report', '周报'],
    label: '起草结构化工作周报或项目汇报',
    template: '请根据以下要点帮我起草一份结构清晰、重点突出的正式工作周报：',
  },
  {
    cmd: '/网页',
    aliases: ['wangye', 'html', 'page', '网页'],
    label: '生成可实时预览与下载的单页 HTML 原型',
    template: '请生成一个排版精致、支持实时预览的单页 HTML 页面，主题是：',
  },
]

const SLASH_COMMANDS: readonly SlashCommandItem[] = [
  {
    cmd: '/对比',
    aliases: ['duibi', 'pk', 'compare', '对比'],
    label: '横向对比高分候选人',
    template: '请横向对比当前岗位排名前三的候选人，列出各自核心优势、岗位差距与录用建议。',
  },
  {
    cmd: '/面试题',
    aliases: ['mianshi', 'interview', '面试'],
    label: '为指定候选人定制核心必问题',
    template: '请结合候选人简历原文与岗位差距，定制 5 道核心面试追问题及考察要点。',
  },
  {
    cmd: '/漏斗',
    aliases: ['loudou', 'funnel', '漏斗'],
    label: '诊断当前岗位淘汰瓶颈与模拟放宽规则',
    template: '请诊断当前岗位的筛选漏斗与淘汰瓶颈，并模拟放宽某条核心门槛后的通过率变化。',
  },
  {
    cmd: '/周报',
    aliases: ['zhoubao', 'report', '周报'],
    label: '生成当前或全公司招聘进度周报',
    template: '请汇总当前招聘进度、各岗位候选人分布与待推进事项，生成一份正式的招聘进度周报。',
  },
  {
    cmd: '/约面',
    aliases: ['yuemian', 'schedule', '约面'],
    label: '粘贴腾讯会议信息并起草约面邮件',
    template: '请根据以下面试时间与腾讯会议信息，为候选人起草一封正式的面试邀请邮件：',
  },
  {
    cmd: '/制度',
    aliases: ['zhidu', 'kb', 'policy', '制度'],
    label: '检索试用期、社保、定薪等公司规章',
    template: '请检索企业知识库中的相关规章制度，解答以下问题：',
  },
] as const

function extractInlineSlash(text: string, caret: number): { start: number; end: number; query: string } | null {
  const before = text.slice(0, caret)
  const match = before.match(/(?:^|\s)\/([^\s/]{0,16})$/)
  if (!match) return null
  const slashPos = before.lastIndexOf('/')
  if (slashPos < 0) return null
  return { start: slashPos, end: caret, query: match[1] }
}

const MAX_PROMPT_LENGTH = 6000
const IMAGE_FILE_EXTS = new Set(['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif'])

function getFileExt(fileName: string): string {
  const parts = fileName.toLowerCase().split('.')
  return parts.length > 1 ? parts[parts.length - 1] : ''
}

function isImageFile(file: File): boolean {
  return file.type.startsWith('image/') || IMAGE_FILE_EXTS.has(getFileExt(file.name))
}

function extractInlineMention(text: string, caret: number): { start: number; end: number; query: string } | null {
  const before = text.slice(0, caret)
  const match = before.match(/(?:^|[\s，。、；：！？(（[【])@([^\s@]{0,24})$/)
  if (!match) return null
  const atPos = before.lastIndexOf('@')
  if (atPos < 0) return null
  return { start: atPos, end: caret, query: match[1] }
}

function formatPastedImageName(file: File): File {
  const rawName = (file.name || '').trim()
  if (rawName && rawName.toLowerCase() !== 'image.png' && rawName.toLowerCase() !== 'blob') {
    return file
  }
  const now = new Date()
  const hh = String(now.getHours()).padStart(2, '0')
  const mm = String(now.getMinutes()).padStart(2, '0')
  const ss = String(now.getSeconds()).padStart(2, '0')
  const extFromMime = (file.type.split('/')[1] || 'png').replace('jpeg', 'jpg')
  const safeExt = IMAGE_FILE_EXTS.has(extFromMime) ? extFromMime : 'png'
  return new File([file], `截图-${hh}${mm}${ss}.${safeExt}`, {
    type: file.type || 'image/png',
    lastModified: Date.now(),
  })
}

function formatFileSizeShort(bytes?: number): string {
  if (!bytes || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function getFileExtTone(ext: string): 'pdf' | 'doc' | 'sheet' | 'text' {
  if (ext === 'pdf') return 'pdf'
  if (['docx', 'doc', 'pptx', 'ppt', 'wps', 'dps', 'rtf', 'odt', 'odp', 'epub', 'html', 'htm'].includes(ext)) return 'doc'
  if (['xlsx', 'xls', 'et', 'ods', 'csv'].includes(ext)) return 'sheet'
  return 'text'
}

export function CopilotPanel({
  workspaceId,
  visible,
  jobs,
  activeCandidateCode,
  newChat,
  requestedThread,
  deleteThreadRequest,
  pinThreadRequest,
  renameThreadRequest,
  onThreads,
  onUpload,
  onSwitchWorkbench,
  onDataMutated,
  onSelectJob,
  onPersonalActiveRules,
}: CopilotProps) {
  const isGeneral = workspaceId === 'general'
  const isPersonal = workspaceId === 'grj'
  const isNonHiring = isGeneral || isPersonal
  const storeRole = useWorkbenchStore((s) => s.role)
  const storeSystemRole = useWorkbenchStore((s) => s.systemRole)
  const storeViewEpoch = useWorkbenchStore((s) => s.viewEpoch)
  const storeActiveJobId = useWorkbenchStore((s) => s.activeJobId)
  const storeActiveCandidateId = useWorkbenchStore((s) => s.activeCandidateId)
  const storeSelectedCandidateIds = useWorkbenchStore((s) => s.selectedCandidateIds)
  const storeOverrideDirty = useWorkbenchStore((s) => s.overrideDirty)
  const storeCopilotPendingPrompt = useWorkbenchStore((s) => s.copilotPendingPrompt)
  const showToast = useWorkbenchStore((s) => s.showToast)
  const closeDrawer = useWorkbenchStore((s) => s.closeDrawer)
  const consumeCopilotPendingPrompt = useWorkbenchStore((s) => s.consumeCopilotPendingPrompt)
  const openDrawer = useWorkbenchStore((s) => s.openDrawer)
  const setActiveJobId = useWorkbenchStore((s) => s.setActiveJobId)
  const setDrawerTab = useWorkbenchStore((s) => s.setDrawerTab)
  const setActiveEvidenceIndex = useWorkbenchStore((s) => s.setActiveEvidenceIndex)
  const hr = storeRole === 'hr_admin'
  const [threads, setThreads] = React.useState<Thread[]>([])
  const [active, setActive] = React.useState<string | null>(null)
  const [loadingThreadId, setLoadingThreadId] = React.useState<string | null>(null)
  const [input, setInput] = React.useState('')
  const [jobScope, setJobScope] = React.useState<string | null>(null)
  const [pendingFiles, setPendingFiles] = React.useState<PendingAttachment[]>([])
  const [pendingResumes, setPendingResumes] = React.useState<File[]>([])
  const [resumeTargetJobId, setResumeTargetJobId] = React.useState<string | null>(null)
  const [previewImage, setPreviewImage] = React.useState<{ url: string; name: string } | null>(null)
  const [uploadingAttachment, setUploadingAttachment] = React.useState(false)
  const [streamingIds, setStreamingIds] = React.useState<string[]>([])
  const [dragging, setDragging] = React.useState(false)
  const [nowMs, setNowMs] = React.useState(() => Date.now())
  const [copiedKey, setCopiedKey] = React.useState<string | null>(null)
  const [inlineMentionRange, setInlineMentionRange] = React.useState<{ start: number; end: number } | null>(null)
  const draftsByThreadRef = React.useRef<Map<string, { text: string; files: PendingAttachment[] }>>(new Map())
  const activeKeyRef = React.useRef<string>('__new__')
  const [scopeQuery, setScopeQuery] = React.useState('')
  const [scopeHighlightIdx, setScopeHighlightIdx] = React.useState(0)
  const [mentionCandidates, setMentionCandidates] = React.useState<CandidateSummary[]>([])
  const [personalRules, setPersonalRules] = React.useState<PersonalRuleItem[]>([])
  const [personalStudyDocs, setPersonalStudyDocs] = React.useState<StudyDocumentSummary[]>([])
  const [pinnedMentions, setPinnedMentions] = React.useState<PinnedMention[]>([])
  const [slashRange, setSlashRange] = React.useState<{ start: number; end: number } | null>(null)
  const [slashQuery, setSlashQuery] = React.useState('')
  const [slashHighlightIdx, setSlashHighlightIdx] = React.useState(0)

  const streamsRef = React.useRef<Map<string, AbortController>>(new Map())
  const inputRef = React.useRef<HTMLTextAreaElement>(null)
  const inlineMentionRef = React.useRef<HTMLDivElement>(null)
  const slashMenuRef = React.useRef<HTMLDivElement>(null)
  const pendingFilesRef = React.useRef<PendingAttachment[]>([])
  const attachRef = React.useRef<HTMLInputElement>(null)
  const threadScrollRef = React.useRef<HTMLDivElement>(null)
  const scrollToBottomBtnRef = React.useRef<HTMLButtonElement>(null)
  const shouldAutoFollowRef = React.useRef(true)
  const programmaticScrollRef = React.useRef(false)
  const programmaticTimerRef = React.useRef<number | null>(null)
  const touchStartYRef = React.useRef<number | null>(null)
  const [showScrollToBottom, setShowScrollToBottom] = React.useState(false)
  const end = React.useRef<HTMLDivElement>(null)
  const depth = React.useRef(0)
  const threadSequence = React.useRef(0)
  const prevNewChatRef = React.useRef(newChat)
  const lastDeleteSeq = React.useRef(0)
  const lastPinSeq = React.useRef(0)
  const lastRenameSeq = React.useRef(0)

  const current = threads.find((thread) => thread.id === active)
  const activeIsStreaming = Boolean(active && streamingIds.includes(active))
  const retainedContext = isNonHiring ? undefined : jobScope === null ? current?.context : undefined
  const jobId = isNonHiring
    ? null
    : retainedContext
      ? retainedContext.jobId
      : jobScope === ''
        ? null
        : jobScope ?? storeActiveJobId ?? jobs[0]?.id ?? null
  const activeJobObj = isNonHiring ? null : jobs.find((j) => j.id === jobId) ?? null

  const loadPersistedThreadDetail = React.useCallback(
    async (uiId: string, backendId: string) => {
      const epoch = storeViewEpoch
      const role = storeRole
      setLoadingThreadId(uiId)
      try {
        const detail = await fetchAgentThreadDetail(backendId, { roleMode: role, viewEpoch: epoch })
        if (useWorkbenchStore.getState().viewEpoch !== epoch) return
        const hydratedTurns: Turn[] = detail.turns.map((t) => {
          const hydratedTrace: TraceEntry[] = t.trace.map((tr) => ({
            kind: tr.kind,
            stage: inferTraceStage({
              stage: tr.stage,
              kind: tr.kind,
              name: tr.name,
              ok: tr.ok ?? undefined,
            }),
            agent: tr.agent,
            name: tr.name,
            summary: tr.summary,
            argsPreview: tr.argsPreview ?? undefined,
            detail: tr.detail ?? undefined,
            planItems: tr.planItems ?? undefined,
            parentAgent: tr.parentAgent ?? undefined,
            spanId: tr.spanId ?? undefined,
            ok: tr.ok ?? undefined,
            latencyMs: tr.latencyMs ?? undefined,
          }))
          if (t.thinking && !hydratedTrace.some((tr) => tr.stage === 'thinking')) {
            const preview = t.thinking.replace(/\s+/g, ' ').trim()
            hydratedTrace.unshift({
              kind: 'stage',
              stage: 'thinking',
              agent: 'OmniSupervisor',
              name: 'thinking',
              summary: `推理分析：${preview.slice(0, 64)}${preview.length > 64 ? '…' : ''}`,
              detail: t.thinking,
              ok: true,
            })
          }
          const planStep = [...hydratedTrace].reverse().find((tr) => tr.stage === 'planning' && tr.planItems?.length)
          return {
            runId: t.runId,
            question: t.question,
            attachedFiles: [],
            brief: t.brief || undefined,
            thinking: t.thinking || undefined,
            content: t.content,
            artifactVersions: t.artifactVersions,
            jobId: null,
            plan: planStep?.planItems ?? [],
            trace: hydratedTrace,
            approvals: t.approvals.map((a) => ({
              actionId: a.actionId,
              action: a.action,
              label: a.label,
              risk: a.risk,
              args: a.args,
              preview: a.preview,
              editableFields: a.editableFields,
              reasonHint: a.reasonHint,
              resolved:
                a.status === 'approved'
                  ? 'approved'
                  : a.status === 'rejected'
                    ? 'rejected'
                    : undefined,
              expiredHint:
                a.status === 'voided' || a.status === 'expired'
                  ? '本次确认已失效，请重新发送指令后再试。'
                  : a.status === 'pending' && !a.actionable
                    ? '本次确认已失效，请重新发送指令后再试。'
                    : undefined,
            })),
            executed: t.executed.map((ex) => ({
              ledgerId: ex.ledgerId,
              action: ex.action,
              label: ex.label,
              undoable: ex.undoable,
              undoUntil: ex.undoUntil,
              undone: ex.undone,
              result: ex.result,
            })),
            citations: [],
            startedAt: Date.parse(t.createdAt) || Date.now(),
            durationMs: t.durationMs ?? undefined,
          }
        })
        setThreads((prev) =>
          prev.map((th) =>
            th.id === uiId || th.backendThreadId === backendId
              ? { ...th, title: detail.title || th.title, loaded: true, turns: hydratedTurns }
              : th
          )
        )
      } catch (err) {
        if (useWorkbenchStore.getState().viewEpoch === epoch) {
          showToast(err instanceof Error ? err.message : '加载历史会话详情失败')
        }
      } finally {
        setLoadingThreadId((cur) => (cur === uiId ? null : cur))
      }
    },
    [storeRole, storeViewEpoch, showToast]
  )

  // 初始化或切换工作台/视角时，从 PostgreSQL 按 workspaceId 拉取历史会话并恢复上次打开的会话
  React.useEffect(() => {
    const controller = new AbortController()
    const epoch = storeViewEpoch
    const role = storeRole
    void fetchAgentThreads({ roleMode: role, viewEpoch: epoch, signal: controller.signal }, 30, workspaceId)
      .then((summaries) => {
        if (controller.signal.aborted || useWorkbenchStore.getState().viewEpoch !== epoch) return
        const remoteThreads: Thread[] = summaries.map((s) => ({
          id: s.threadId,
          backendThreadId: s.threadId,
          title: s.title,
          loaded: false,
          pinned: Boolean(s.pinned),
          turns: [],
        }))
        setThreads((prev) => {
          const existingByBackend = new Map(
            prev.filter((t) => t.backendThreadId).map((t) => [t.backendThreadId!, t])
          )
          const mergedRemote = remoteThreads.map((rt) => {
            const ex = existingByBackend.get(rt.id)
            return ex ? { ...ex, pinned: rt.pinned } : rt
          })
          const remoteIds = new Set(remoteThreads.map((rt) => rt.id))
          const localOnly = prev.filter((t) => !t.backendThreadId || !remoteIds.has(t.backendThreadId))
          return [...localOnly, ...mergedRemote]
        })

        const savedThreadId = readActiveThreadPointer(workspaceId)
        if (savedThreadId && summaries.some((s) => s.threadId === savedThreadId)) {
          setActive((prevActive) => {
            if (prevActive) return prevActive
            void loadPersistedThreadDetail(savedThreadId, savedThreadId)
            return savedThreadId
          })
        } else if (savedThreadId) {
          saveActiveThreadPointer(null, workspaceId)
        }
      })
      .catch(() => {
        // 网络暂时不可达或请求被取消时静默降级
      })
    return () => controller.abort()
  }, [storeRole, storeViewEpoch, workspaceId, loadPersistedThreadDetail])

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

  // 自动适配输入框高度（图6：默认对话框高度加高至 74px，更舒展易输入）
  React.useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(220, Math.max(74, el.scrollHeight))}px`
  }, [input, active])

  // 新建会话仅切换当前视图，保留旧会话未发送草稿，不中断后台并行运行中的其他会话流
  React.useEffect(() => {
    if (newChat === prevNewChatRef.current) return
    prevNewChatRef.current = newChat
    const prevKey = activeKeyRef.current
    draftsByThreadRef.current.set(prevKey, { text: input, files: pendingFiles })
    activeKeyRef.current = '__new__'
    const restored = draftsByThreadRef.current.get('__new__')
    setActive(null)
    saveActiveThreadPointer(null, workspaceId)
    setInput(restored?.text ?? '')
    setPendingFiles(restored?.files ?? [])
    setJobScope(null)
    if (newChat) inputRef.current?.focus()
  }, [newChat])

  React.useEffect(() => {
    if (!requestedThread) return
    const nextKey = requestedThread.id
    if (activeKeyRef.current !== nextKey) {
      draftsByThreadRef.current.set(activeKeyRef.current, { text: input, files: pendingFiles })
      activeKeyRef.current = nextKey
      const restored = draftsByThreadRef.current.get(nextKey)
      setInput(restored?.text ?? '')
      setPendingFiles(restored?.files ?? [])
    }
    setActive(requestedThread.id)
    setJobScope(null)
    const found = threads.find((t) => t.id === requestedThread.id)
    const targetBackendId = found?.backendThreadId ?? requestedThread.id
    if (found?.backendThreadId) {
      saveActiveThreadPointer(found.backendThreadId, workspaceId)
    }
    if (found && found.loaded === false && targetBackendId) {
      void loadPersistedThreadDetail(found.id, targetBackendId)
    }
  }, [requestedThread, threads, loadPersistedThreadDetail])

  // 响应侧栏删除历史会话请求（6 秒可撤销软删；悬停或聚焦顶部提示条时同步暂停倒计时与真实删除）
  React.useEffect(() => {
    if (!deleteThreadRequest || deleteThreadRequest.seq === lastDeleteSeq.current) return
    lastDeleteSeq.current = deleteThreadRequest.seq
    const targetId = deleteThreadRequest.id
    const target = threads.find((t) => t.id === targetId)
    if (!target) return
    const targetIdx = threads.findIndex((t) => t.id === targetId)
    const wasActive = active === targetId

    streamsRef.current.get(targetId)?.abort()
    streamsRef.current.delete(targetId)
    removeStreamingId(targetId)
    setThreads((prev) => prev.filter((t) => t.id !== targetId))
    if (wasActive) {
      setActive(null)
      saveActiveThreadPointer(null, workspaceId)
    }

    let cancelled = false
    showToast(`已删除对话「${target.title}」`, {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        if (target.backendThreadId) {
          void deleteAgentThread(target.backendThreadId, { roleMode: storeRole, viewEpoch: storeViewEpoch }).catch(
            (err) => showToast(err instanceof Error ? err.message : '删除历史会话失败')
          )
        }
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setThreads((prev) => {
            if (prev.some((x) => x.id === target.id)) return prev
            const next = [...prev]
            const insertAt = Math.min(Math.max(0, targetIdx), next.length)
            next.splice(insertAt, 0, target)
            return next
          })
          if (wasActive) {
            setActive(target.id)
            if (target.backendThreadId) saveActiveThreadPointer(target.backendThreadId, workspaceId)
          }
          showToast(`已恢复对话「${target.title}」`)
        },
      },
    })
  }, [deleteThreadRequest, threads, active, removeStreamingId, storeRole, storeViewEpoch, showToast])

  // 响应侧栏置顶 / 取消置顶历史会话请求
  React.useEffect(() => {
    if (!pinThreadRequest || pinThreadRequest.seq === lastPinSeq.current) return
    lastPinSeq.current = pinThreadRequest.seq
    const { id: targetId, pinned: nextPinned } = pinThreadRequest
    const target = threads.find((t) => t.id === targetId)
    if (!target) return

    setThreads((prev) => {
      const updated = prev.map((t) => (t.id === targetId ? { ...t, pinned: nextPinned } : t))
      const pinnedList = updated.filter((t) => t.pinned)
      const normalList = updated.filter((t) => !t.pinned)
      if (nextPinned) {
        const hit = pinnedList.find((t) => t.id === targetId)
        const others = pinnedList.filter((t) => t.id !== targetId)
        return [...(hit ? [hit] : []), ...others, ...normalList]
      }
      return [...pinnedList, ...normalList]
    })

    if (target.backendThreadId) {
      void togglePinAgentThread(target.backendThreadId, nextPinned, {
        roleMode: storeRole,
        viewEpoch: storeViewEpoch,
      })
        .then(() => showToast(nextPinned ? '已置顶该聊天' : '已取消置顶'))
        .catch((err) => {
          setThreads((prev) =>
            prev.map((t) => (t.id === targetId ? { ...t, pinned: !nextPinned } : t))
          )
          showToast(err instanceof Error ? err.message : '更新置顶状态失败')
        })
    }
  }, [pinThreadRequest, threads, storeRole, storeViewEpoch, showToast])

  // 响应侧栏三点菜单或顶栏重命名请求（乐观更新 + PostgreSQL 持久化）
  React.useEffect(() => {
    if (!renameThreadRequest || renameThreadRequest.seq === lastRenameSeq.current) return
    lastRenameSeq.current = renameThreadRequest.seq
    const { id: targetId, title: rawNext } = renameThreadRequest
    const nextTitle = rawNext.trim().slice(0, 60)
    if (!nextTitle) return
    const target = threads.find((t) => t.id === targetId)
    if (!target || target.title === nextTitle) return
    const prevTitle = target.title

    setThreads((prev) => prev.map((t) => (t.id === targetId ? { ...t, title: nextTitle } : t)))

    if (target.backendThreadId) {
      void renameAgentThread(target.backendThreadId, nextTitle, {
        roleMode: storeRole,
        viewEpoch: storeViewEpoch,
      })
        .then((res) => {
          setThreads((prev) =>
            prev.map((t) => (t.id === targetId ? { ...t, title: res.title || nextTitle } : t))
          )
          showToast('会话名称已更新')
        })
        .catch((err) => {
          setThreads((prev) => prev.map((t) => (t.id === targetId ? { ...t, title: prevTitle } : t)))
          showToast(err instanceof Error ? err.message : '重命名会话失败')
        })
    }
  }, [renameThreadRequest, threads, storeRole, storeViewEpoch, showToast])

  React.useEffect(() => {
    onThreads(
      threads.map(({ id, title, pinned }) => ({
        id,
        title,
        pinned: Boolean(pinned),
        streaming: streamingIds.includes(id),
      })),
      active
    )
  }, [threads, active, streamingIds, onThreads])

  const scrollThreadToBottom = React.useCallback((behavior: ScrollBehavior = 'auto') => {
    const el = threadScrollRef.current
    if (!el) return
    if (behavior === 'auto' && el.scrollHeight - el.scrollTop - el.clientHeight <= 1) {
      return
    }
    if (programmaticTimerRef.current !== null) {
      window.clearTimeout(programmaticTimerRef.current)
      programmaticTimerRef.current = null
    }
    programmaticScrollRef.current = true
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const effectiveBehavior: ScrollBehavior = behavior === 'smooth' && !prefersReduced ? 'smooth' : 'auto'
    if (effectiveBehavior === 'smooth') {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
      programmaticTimerRef.current = window.setTimeout(() => {
        programmaticScrollRef.current = false
        programmaticTimerRef.current = null
      }, 360)
    } else {
      el.scrollTop = el.scrollHeight
      window.requestAnimationFrame(() => {
        programmaticScrollRef.current = false
      })
    }
  }, [])

  const detachAutoFollow = React.useCallback(() => {
    shouldAutoFollowRef.current = false
    programmaticScrollRef.current = false
    if (programmaticTimerRef.current !== null) {
      window.clearTimeout(programmaticTimerRef.current)
      programmaticTimerRef.current = null
    }
    const el = threadScrollRef.current
    if (el && el.scrollHeight - el.clientHeight > 24) {
      setShowScrollToBottom(true)
    }
  }, [])

  const handleThreadWheel = React.useCallback(
    (e: React.WheelEvent<HTMLDivElement>) => {
      if (e.deltaY < 0) {
        detachAutoFollow()
      }
    },
    [detachAutoFollow]
  )

  const handleThreadPointerDown = React.useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      const el = threadScrollRef.current
      if (!el) return
      const rect = el.getBoundingClientRect()
      // 点击或拖拽右侧滚动条轨道时立即让出自动滚动控制权
      if (e.clientX >= rect.right - 20) {
        detachAutoFollow()
      }
    },
    [detachAutoFollow]
  )

  const handleThreadKeyDown = React.useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      if (e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === 'Home') {
        detachAutoFollow()
      }
    },
    [detachAutoFollow]
  )

  const handleThreadTouchStart = React.useCallback((e: React.TouchEvent<HTMLDivElement>) => {
    touchStartYRef.current = e.touches[0]?.clientY ?? null
  }, [])

  const handleThreadTouchMove = React.useCallback(
    (e: React.TouchEvent<HTMLDivElement>) => {
      const startY = touchStartYRef.current
      const curY = e.touches[0]?.clientY
      if (startY !== null && curY !== undefined && curY - startY > 6) {
        detachAutoFollow()
      }
    },
    [detachAutoFollow]
  )

  const handleThreadScroll = React.useCallback(() => {
    const el = threadScrollRef.current
    if (!el) return
    if (programmaticScrollRef.current) return
    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    if (distFromBottom > 48) {
      shouldAutoFollowRef.current = false
      setShowScrollToBottom(true)
    } else if (distFromBottom <= 20) {
      shouldAutoFollowRef.current = true
      if (document.activeElement === scrollToBottomBtnRef.current) {
        el.focus({ preventScroll: true })
      }
      setShowScrollToBottom(false)
    }
  }, [])

  React.useEffect(() => {
    return () => {
      if (programmaticTimerRef.current !== null) {
        window.clearTimeout(programmaticTimerRef.current)
      }
    }
  }, [])

  React.useEffect(() => {
    shouldAutoFollowRef.current = true
    setShowScrollToBottom(false)
    if (visible && active && !storeActiveCandidateId) {
      window.requestAnimationFrame(() => scrollThreadToBottom('auto'))
    }
  }, [active, visible, storeActiveCandidateId, scrollThreadToBottom])

  React.useEffect(() => {
    if (visible && current?.turns.length && !storeActiveCandidateId && shouldAutoFollowRef.current) {
      scrollThreadToBottom('auto')
    }
  }, [current, visible, storeActiveCandidateId, scrollThreadToBottom])

  React.useEffect(() => {
    pendingFilesRef.current = pendingFiles
  }, [pendingFiles])

  React.useEffect(() => {
    return () => {
      for (const item of pendingFilesRef.current) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
      }
    }
  }, [])

  React.useEffect(() => {
    const el = inputRef.current
    if (!el) return
    if (typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && CSS.supports('field-sizing', 'content')) {
      return
    }
    el.style.height = 'auto'
    el.style.height = `${Math.min(Math.max(el.scrollHeight, 68), 220)}px`
  }, [input])

  const mentionKbQuery = useQuery({
    queryKey: ['kbDocuments', 'mention', workspaceId, storeRole, storeViewEpoch],
    enabled: visible,
    queryFn: ({ signal }) => fetchKbDocuments({ signal, roleMode: storeRole, viewEpoch: storeViewEpoch }),
  })

  const mentionDocs = React.useMemo(() => {
    const all = mentionKbQuery.data ?? []
    if (workspaceId === 'general') {
      return all.filter((d) => !d.workspaceId || d.workspaceId === 'global' || d.workspaceId === 'general')
    }
    if (workspaceId === 'hiring') {
      return all.filter((d) => !d.workspaceId || d.workspaceId === 'global' || d.workspaceId === 'hiring')
    }
    return all
  }, [mentionKbQuery.data, workspaceId])

  React.useEffect(() => {
    if (!isPersonal || !visible) {
      setPersonalRules([])
      setPersonalStudyDocs([])
      return
    }
    let cancelled = false
    const ctx = { roleMode: storeRole, viewEpoch: storeViewEpoch }
    void Promise.all([
      fetchPersonalRules(ctx).catch(() => []),
      fetchStudyDocuments(ctx).catch(() => []),
    ]).then(([rules, docs]) => {
      if (cancelled) return
      setPersonalRules(rules.filter((r) => r.enabled))
      setPersonalStudyDocs(docs)
    })
    return () => {
      cancelled = true
    }
  }, [isPersonal, visible, storeRole, storeViewEpoch])

  React.useEffect(() => {
    if (isNonHiring || !visible || !jobId) {
      setMentionCandidates([])
      return
    }
    let cancelled = false
    fetchCandidateFeed(jobId, { roleMode: storeRole, viewEpoch: storeViewEpoch })
      .then((feed) => {
        if (!cancelled) setMentionCandidates(feed.candidates.slice(0, 12))
      })
      .catch(() => {
        if (!cancelled) setMentionCandidates([])
      })
    return () => {
      cancelled = true
    }
  }, [isGeneral, visible, jobId, storeRole, storeViewEpoch])

  React.useEffect(() => {
    if (!previewImage) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewImage(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [previewImage])

  function removePendingFile(fileId: string) {
    setPendingFiles((prev) => {
      const target = prev.find((x) => x.fileId === fileId)
      if (target?.previewUrl) {
        if (previewImage?.url === target.previewUrl) setPreviewImage(null)
        URL.revokeObjectURL(target.previewUrl)
      }
      return prev.filter((x) => x.fileId !== fileId)
    })
  }

  function clearAllPendingFiles() {
    setPreviewImage(null)
    setPendingFiles((prev) => {
      for (const item of prev) {
        if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
      }
      return []
    })
  }

  async function handleSelectAttachments(files: File[]) {
    if (!files.length || uploadingAttachment) return
    setUploadingAttachment(true)
    const epoch = storeViewEpoch
    try {
      const uploaded: PendingAttachment[] = []
      for (const rawFile of files.slice(0, 10)) {
        const f = isImageFile(rawFile) ? formatPastedImageName(rawFile) : rawFile
        const res = await uploadAgentFile(f, { roleMode: storeRole, viewEpoch: epoch })
        const imageFlag = isImageFile(f)
        uploaded.push({
          ...res,
          isImage: imageFlag,
          previewUrl: imageFlag ? URL.createObjectURL(f) : undefined,
        })
      }
      if (useWorkbenchStore.getState().viewEpoch === epoch) {
        setPendingFiles((prev) => [...prev, ...uploaded])
        const imgCount = uploaded.filter((item) => item.isImage).length
        if (imgCount === uploaded.length) {
          showToast(`已挂载 ${imgCount} 张图片，发送后将自动识别分析`)
        } else if (imgCount > 0) {
          showToast(`已挂载 ${uploaded.length} 个附件与图片，可直接发送或补充提问`)
        } else {
          showToast(`已挂载 ${uploaded.length} 个办公附件，可直接发送或输入分析指令`)
        }
      } else {
        for (const item of uploaded) {
          if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
        }
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : '上传附件失败')
    } finally {
      setUploadingAttachment(false)
    }
  }

  function handleScopeChange(nextVal: string) {
    if (nextVal === 'candidate') {
      setJobScope(null)
      return
    }
    setJobScope(nextVal)
    if (nextVal && onSelectJob) {
      onSelectJob(nextVal)
    }
  }

  /** 发起多智能体任务流（支持同页面多会话独立并发执行，互不阻塞）。 */
  async function send(raw: string, useDrawerContext = false) {
    const trimmed = raw.trim().slice(0, MAX_PROMPT_LENGTH)
    const attached = [...pendingFiles]
    const mentionedSnapshot = [...pinnedMentions]
    if (!trimmed && attached.length === 0) return
    const hasImages = attached.some((item) => item.isImage)
    const allImages = attached.length > 0 && attached.every((item) => item.isImage)
    const baseText =
      trimmed ||
      (allImages
        ? '请识别并分析我上传的图片内容'
        : hasImages
          ? '请识别并分析我上传的图片与附件内容'
          : '请读取并总结我上传的附件内容')
    const candMentions = mentionedSnapshot.filter((m) => m.kind === 'candidate')
    const kbMentions = mentionedSnapshot.filter((m) => m.kind === 'kb')
    const ruleMentions = mentionedSnapshot.filter((m) => m.kind === 'rule')
    const studyMentions = mentionedSnapshot.filter((m) => m.kind === 'study')
    const refParts: string[] = []
    if (candMentions.length > 0) {
      refParts.push(`候选人：${candMentions.map((m) => m.label).join('、')}`)
    }
    if (kbMentions.length > 0) {
      refParts.push(`平台本地知识库文档：${kbMentions.map((m) => `《${m.label}》`).join('、')}`)
    }
    if (studyMentions.length > 0) {
      refParts.push(`个人学习资料：${studyMentions.map((m) => `《${m.label}》`).join('、')}`)
    }
    const text = refParts.length > 0 ? `【已引用 ${refParts.join('；')}】\n${baseText}` : baseText
    const kbDocumentIds = Array.from(new Set(kbMentions.map((m) => m.id).filter(Boolean))).slice(0, 6)
    const manualRuleSlugs = isPersonal
      ? ruleMentions.map((m) => m.code || m.label).filter(Boolean)
      : []
    const targetThread =
      useDrawerContext && current && streamsRef.current.has(current.id) ? undefined : current
    if (targetThread && streamsRef.current.has(targetThread.id)) return

    // 用户主动发出新一轮提问时恢复自动跟随到底部；流式输出期间只要用户向上滚动即立即让出控制权
    shouldAutoFollowRef.current = true
    setShowScrollToBottom(false)

    const role = storeRole
    const viewEpoch = storeViewEpoch
    const candidateId =
      useDrawerContext
        ? storeActiveCandidateId
        : candMentions.length === 1
          ? candMentions[0].id
          : retainedContext?.candidateId ?? null
    const targetJob = useDrawerContext ? storeActiveJobId : jobId
    const mergedSelectedCandidateIds = Array.from(
      new Set([
        ...candMentions.map((m) => m.id),
        ...(targetJob && targetJob === storeActiveJobId ? storeSelectedCandidateIds : []),
      ])
    ).slice(0, 5)
    const context = {
      jobId: targetJob,
      candidateId,
      candidateCode:
        useDrawerContext
          ? activeCandidateCode
          : candMentions.length === 1
            ? candMentions[0].code ?? null
            : retainedContext?.candidateCode ?? null,
    }
    const id = targetThread?.id ?? 'thread-' + ++threadSequence.current
    const index = targetThread?.turns.length ?? 0
    const startedAt = Date.now()
    const controller = new AbortController()
    streamsRef.current.set(id, controller)

    if (useDrawerContext) {
      setJobScope(null)
      if (candidateId) closeDrawer()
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
      startedAt,
      status: '正在理解您的需求…',
    }

    draftsByThreadRef.current.delete(activeKeyRef.current)
    draftsByThreadRef.current.delete(id)
    activeKeyRef.current = id
    setActive(id)
    setInput('')
    setInlineMentionRange(null)
    setSlashRange(null)
    setPinnedMentions([])
    setPreviewImage(null)
    for (const item of attached) {
      if (item.previewUrl) URL.revokeObjectURL(item.previewUrl)
    }
    setPendingFiles([])
    addStreamingId(id)
    setThreads((previous) =>
      targetThread
        ? previous.map((thread) =>
            thread.id === id
              ? { ...thread, loaded: true, context, turns: [...thread.turns, initial] }
              : thread
          )
        : [
            { id, backendThreadId: null, loaded: true, title: text.slice(0, 30), context, turns: [initial] },
            ...previous,
          ]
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
          workspaceId,
          message: text,
          jobId: isNonHiring ? null : targetJob,
          candidateId: isNonHiring ? null : candidateId,
          selectedCandidateIds: isNonHiring ? [] : mergedSelectedCandidateIds,
          fileIds: attached.map((f) => f.fileId),
          ...(kbDocumentIds.length > 0 ? { kbDocumentIds } : {}),
          ...(manualRuleSlugs.length > 0 ? { manualRuleSlugs } : {}),
        },
        { roleMode: role, viewEpoch, signal: controller.signal },
        {
          onStatus: (_, status) => updateTurn((turn) => ({ ...turn, status })),
          onBrief: (briefText) =>
            updateTurn((turn) => ({
              ...turn,
              brief: briefText || turn.brief,
            })),
          onThinking: (_, chunk) =>
            updateTurn((turn) => ({
              ...turn,
              status: '正在深度思考与推理…',
              thinking: (turn.thinking ?? '') + chunk,
              streamingThinking: (turn.streamingThinking ?? '') + chunk,
            })),
          onResetDelta: () =>
            updateTurn((turn) => ({
              ...turn,
              content: '',
            })),
          onTitle: (backendTid, genTitle) => {
            if (!inSameView() || !genTitle.trim()) return
            setThreads((prev) =>
              prev.map((th) =>
                th.id === id || (backendTid && th.backendThreadId === backendTid)
                  ? { ...th, title: genTitle.trim() }
                  : th
              )
            )
          },
          onPlan: (items) => updateTurn((turn) => ({ ...turn, plan: items })),
          onStage: (item: AgentStageEvent) =>
            updateTurn((turn) => {
              const stage = inferTraceStage({ stage: item.stage, kind: item.kind, name: item.name, ok: item.ok })
              const nextEntry: TraceEntry = {
                kind: item.kind ?? 'stage',
                stage,
                agent: item.agent,
                name: item.name,
                summary: item.summary,
                argsPreview: item.argsPreview,
                detail: item.detail,
                planItems: item.planItems,
                parentAgent: item.parentAgent,
                spanId: item.spanId,
                ok: item.ok,
                latencyMs: item.latencyMs,
              }
              return {
                ...turn,
                status: stage === 'synthesis' ? undefined : item.summary,
                streamingThinking: stage === 'thinking' ? '' : turn.streamingThinking,
                plan: stage === 'planning' && item.planItems?.length ? item.planItems : turn.plan,
                trace: [...turn.trace, nextEntry],
              }
            }),
          onAgentStep: (step: AgentStepEvent) => {
            if (step.phase === 'start') {
              updateTurn((turn) => ({
                ...turn,
                status: step.summary,
                trace: [
                  ...turn.trace,
                  {
                    kind: 'agent',
                    stage: step.stage ?? 'sub_agent',
                    agent: step.agent,
                    name: step.label ?? step.agent,
                    summary: step.summary,
                    spanId: step.spanId,
                    ok: true,
                    live: true,
                  },
                ],
              }))
            } else if (step.phase === 'end') {
              updateTurn((turn) => {
                const idx = step.spanId
                  ? turn.trace.findIndex((tr) => tr.stage === 'sub_agent' && tr.spanId === step.spanId)
                  : [...turn.trace]
                      .reverse()
                      .findIndex((tr) => tr.stage === 'sub_agent' && tr.agent === step.agent && tr.live)
                const targetIdx = step.spanId ? idx : idx >= 0 ? turn.trace.length - 1 - idx : -1
                if (targetIdx < 0) return turn
                const nextTrace = [...turn.trace]
                nextTrace[targetIdx] = {
                  ...nextTrace[targetIdx],
                  summary: step.summary || nextTrace[targetIdx].summary,
                  latencyMs: step.latencyMs ?? nextTrace[targetIdx].latencyMs,
                  ok: step.ok ?? true,
                  live: false,
                }
                return { ...turn, trace: nextTrace }
              })
            }
          },
          onToolResult: (res) =>
            updateTurn((turn) => ({
              ...turn,
              trace: [
                ...turn.trace,
                {
                  kind: res.kind ?? 'tool',
                  stage: inferTraceStage({ stage: res.stage, kind: res.kind ?? 'tool', name: res.tool, ok: res.ok }),
                  agent: res.agent,
                  name: res.tool,
                  summary: res.summary,
                  argsPreview: res.argsPreview,
                  parentAgent: res.parentAgent,
                  spanId: res.spanId,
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
          onWorkbenchHandoff: (handoff) =>
            updateTurn((turn) => ({
              ...turn,
              handoff,
            })),
          onActiveRules: (summary) => {
            if (isPersonal && onPersonalActiveRules) {
              onPersonalActiveRules(summary as unknown as PersonalActiveRulesSummary)
            }
          },
          onHabitSuggestion: (suggestion) =>
            updateTurn((turn) => ({
              ...turn,
              habitSuggestion: suggestion,
              habitSuggestionState: 'pending',
            })),
          onDelta: (chunk) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: turn.content + chunk })),
          onReplaceAnswer: (fullText) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: fullText })),
          onCitations: (citations) => updateTurn((turn) => ({ ...turn, citations })),
          onDone: (meta) => {
            if (meta.threadId) {
              saveActiveThreadPointer(meta.threadId, workspaceId)
            }
            // 正文完成后立即解锁输入框，后端随后推送的异步 title 帧将在后台平滑更新标题
            if (streamsRef.current.get(id) === controller) {
              streamsRef.current.delete(id)
              removeStreamingId(id)
            }
            updateTurn(
              (turn) => ({
                ...turn,
                runId: meta.runId ?? turn.runId,
                status: undefined,
                durationMs: Date.now() - turn.startedAt,
              }),
              meta.threadId
            )
          },
        }
      )
    } catch (error) {
      updateTurn((turn) => ({
        ...turn,
        status: undefined,
        durationMs: Date.now() - turn.startedAt,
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
        updateTurn((turn) => ({
          ...turn,
          status: undefined,
          durationMs: turn.durationMs ?? Date.now() - turn.startedAt,
        }))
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
    const role = storeRole
    const viewEpoch = storeViewEpoch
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
      status: '正在确认授权并继续执行…',
      approvals: turn.approvals.map((a) => (a.actionId === actionId ? { ...a, resolving: true } : a)),
    }))

    try {
      await resumeAgentRunStream(
        backendThreadId,
        { actionId, decision, editedArgs },
        { roleMode: role, viewEpoch, signal: controller.signal },
        {
          onStatus: (_, status) => updateTurn((turn) => ({ ...turn, status })),
          onBrief: (briefText) => updateTurn((turn) => ({ ...turn, brief: briefText || turn.brief })),
          onThinking: (_, chunk) =>
            updateTurn((turn) => ({
              ...turn,
              thinking: (turn.thinking ?? '') + chunk,
              streamingThinking: (turn.streamingThinking ?? '') + chunk,
            })),
          onResetDelta: () => updateTurn((turn) => ({ ...turn, content: '' })),
          onPlan: (items) => updateTurn((turn) => ({ ...turn, plan: items })),
          onStage: (item: AgentStageEvent) =>
            updateTurn((turn) => {
              const stage = inferTraceStage({ stage: item.stage, kind: item.kind, name: item.name, ok: item.ok })
              return {
                ...turn,
                streamingThinking: stage === 'thinking' ? '' : turn.streamingThinking,
                plan: stage === 'planning' && item.planItems?.length ? item.planItems : turn.plan,
                trace: [
                  ...turn.trace,
                  {
                    kind: item.kind ?? 'stage',
                    stage,
                    agent: item.agent,
                    name: item.name,
                    summary: item.summary,
                    argsPreview: item.argsPreview,
                    detail: item.detail,
                    planItems: item.planItems,
                    parentAgent: item.parentAgent,
                    spanId: item.spanId,
                    ok: item.ok,
                    latencyMs: item.latencyMs,
                  },
                ],
              }
            }),
          onAgentStep: (step: AgentStepEvent) => {
            if (step.phase === 'start') {
              updateTurn((turn) => ({
                ...turn,
                trace: [
                  ...turn.trace,
                  {
                    kind: 'agent',
                    stage: step.stage ?? 'sub_agent',
                    agent: step.agent,
                    name: step.label ?? step.agent,
                    summary: step.summary,
                    spanId: step.spanId,
                    ok: true,
                    live: true,
                  },
                ],
              }))
            } else if (step.phase === 'end') {
              updateTurn((turn) => {
                const targetIdx = step.spanId
                  ? turn.trace.findIndex((tr) => tr.stage === 'sub_agent' && tr.spanId === step.spanId)
                  : -1
                if (targetIdx < 0) return turn
                const nextTrace = [...turn.trace]
                nextTrace[targetIdx] = {
                  ...nextTrace[targetIdx],
                  summary: step.summary || nextTrace[targetIdx].summary,
                  latencyMs: step.latencyMs ?? nextTrace[targetIdx].latencyMs,
                  ok: step.ok ?? true,
                  live: false,
                }
                return { ...turn, trace: nextTrace }
              })
            }
          },
          onToolResult: (res) =>
            updateTurn((turn) => ({
              ...turn,
              trace: [
                ...turn.trace,
                {
                  kind: res.kind ?? 'tool',
                  stage: inferTraceStage({ stage: res.stage, kind: res.kind ?? 'tool', name: res.tool, ok: res.ok }),
                  agent: res.agent,
                  name: res.tool,
                  summary: res.summary,
                  argsPreview: res.argsPreview,
                  parentAgent: res.parentAgent,
                  spanId: res.spanId,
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
          onWorkbenchHandoff: (handoff) =>
            updateTurn((turn) => ({
              ...turn,
              handoff,
            })),
          onActiveRules: (summary) => {
            if (isPersonal && onPersonalActiveRules) {
              onPersonalActiveRules(summary as unknown as PersonalActiveRulesSummary)
            }
          },
          onHabitSuggestion: (suggestion) =>
            updateTurn((turn) => ({
              ...turn,
              habitSuggestion: suggestion,
              habitSuggestionState: 'pending',
            })),
          onDelta: (chunk) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: turn.content + chunk })),
          onReplaceAnswer: (fullText) =>
            updateTurn((turn) => ({ ...turn, status: undefined, content: fullText })),
          onCitations: (citations) => updateTurn((turn) => ({ ...turn, citations })),
          onDone: (meta) =>
            updateTurn((turn) => ({
              ...turn,
              runId: meta?.runId ?? turn.runId,
              status: undefined,
              durationMs: Date.now() - turn.startedAt,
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
      await undoAgentAction(ledgerId, { roleMode: storeRole, viewEpoch: storeViewEpoch })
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
      showToast('已执行补偿动作，成功撤销该修改')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '撤销失败')
    }
  }

  React.useEffect(() => {
    if (!visible || !storeCopilotPendingPrompt) return
    const prompt = storeCopilotPendingPrompt
    consumeCopilotPendingPrompt()
    void send(prompt, true)
  })

  async function openCitation(citation: CopilotCitationItem, sourceJob: string | null) {
    if (storeOverrideDirty) return showToast('请先完成或放弃当前校准草稿。')
    const epoch = storeViewEpoch
    try {
      let id = sourceJob
      for (const job of id ? [] : jobs) {
        if (useWorkbenchStore.getState().viewEpoch !== epoch) return
        try {
          await fetchCandidateDetail(job.id, citation.candidateId, { roleMode: storeRole, viewEpoch: epoch })
          id = job.id
          break
        } catch {
          // try next job
        }
      }
      if (!id) throw new Error('找不到引用所属岗位。')
      if (useWorkbenchStore.getState().viewEpoch !== epoch) return
      if (storeActiveJobId !== id) setActiveJobId(id)
      openDrawer(citation.candidateId)
      setDrawerTab('left')
      setActiveEvidenceIndex(citation.index)
    } catch {
      if (useWorkbenchStore.getState().viewEpoch === epoch) {
        showToast('无法定位这条原文证据，请检查岗位数据后重试。')
      }
    }
  }

  function handleCopyAnswer(key: string, text: string) {
    if (!navigator.clipboard) return
    void navigator.clipboard.writeText(text).then(() => {
      setCopiedKey(key)
      window.setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev))
      }, 1800)
    })
  }

  const currentScopeValue = retainedContext?.candidateId ? 'candidate' : jobId ?? ''
  const currentScopeKind: 'candidate' | 'job' | 'global' = retainedContext?.candidateId
    ? 'candidate'
    : activeJobObj
      ? 'job'
      : 'global'
  const currentScopeLabel = retainedContext?.candidateId
    ? formatCandidateLabel(retainedContext.candidateCode)
    : activeJobObj
      ? activeJobObj.title
      : '全局任务'

  type ScopeOptionItem = {
    value: string
    group: 'context' | 'jobs' | 'candidates' | 'kb' | 'personal_rules' | 'personal_study'
    kind: 'candidate' | 'global' | 'job' | 'mention_candidate' | 'mention_kb' | 'mention_rule' | 'mention_study'
    label: string
    subtitle: string
    refId?: string
    refCode?: string
  }

  const scopeOptions = React.useMemo(() => {
    const q = scopeQuery.trim().toLowerCase()
    const items: ScopeOptionItem[] = []

    if (isPersonal) {
      for (const r of personalRules.filter((item) => item.kind === 'rule')) {
        if (
          !q ||
          r.name.toLowerCase().includes(q) ||
          r.slug.toLowerCase().includes(q) ||
          r.description.toLowerCase().includes(q) ||
          '规则'.includes(q)
        ) {
          items.push({
            value: `mention:rule:${r.id}`,
            group: 'personal_rules',
            kind: 'mention_rule',
            label: r.name,
            subtitle: `规则包 @${r.slug || r.name} · ${r.description || '本轮点名生效'}`,
            refId: r.id,
            refCode: r.slug || r.name,
          })
        }
      }
      for (const sdoc of personalStudyDocs) {
        if (!q || sdoc.title.toLowerCase().includes(q) || '学习'.includes(q) || '资料'.includes(q)) {
          items.push({
            value: `mention:study:${sdoc.id}`,
            group: 'personal_study',
            kind: 'mention_study',
            label: sdoc.title,
            subtitle: `学习工坊 · ${sdoc.fileType.toUpperCase()} · ${sdoc.masteredNodes}/${sdoc.totalNodes} 关`,
            refId: sdoc.id,
          })
        }
      }
    }

    if (!isNonHiring && retainedContext?.candidateId) {
      const candLabel = formatCandidateLabel(retainedContext.candidateCode)
      if (!q || candLabel.toLowerCase().includes(q) || '当前候选人'.includes(q)) {
        items.push({
          value: 'candidate',
          group: 'context',
          kind: 'candidate',
          label: candLabel,
          subtitle: '围绕当前候选人原文证据与风险点深度追问',
        })
      }
    }

    if (!isNonHiring && (!q || '全局任务'.includes(q) || '通用办公'.includes(q) || '跨岗位'.includes(q))) {
      items.push({
        value: '',
        group: 'context',
        kind: 'global',
        label: '全局任务',
        subtitle: '跨岗位人才检索、企业制度问答与通用办公',
      })
    }

    if (!isNonHiring) {
      for (const job of jobs) {
        const capText = job.capabilities.slice(0, 3).join(' · ')
        const subtitle = capText || job.hardGatesSummary || '聚焦该岗位候选人筛选、对比与规则调优'
        if (
          !q ||
          job.title.toLowerCase().includes(q) ||
          capText.toLowerCase().includes(q) ||
          job.hardGatesSummary.toLowerCase().includes(q)
        ) {
          items.push({
            value: job.id,
            group: 'jobs',
            kind: 'job',
            label: job.title,
            subtitle,
          })
        }
      }

      for (const cand of mentionCandidates) {
        const label = resolveCandidateName(cand.realName, cand.maskedName)
        const scoreVal = cand.overrideScore ?? cand.aiScore
        const scoreText = Number.isFinite(scoreVal) ? `${scoreVal.toFixed(1)} 分` : '待评分'
        const subtitle = `${scoreText} · ${cand.matchedSkills.slice(0, 3).join(' / ') || '点击引用该候选人'}`
        if (
          !q ||
          label.toLowerCase().includes(q) ||
          (cand.realName || '').toLowerCase().includes(q) ||
          cand.maskedName.toLowerCase().includes(q) ||
          formatCandidateLabel(cand.maskedName).toLowerCase().includes(q) ||
          cand.matchedSkills.some((s) => s.toLowerCase().includes(q)) ||
          '候选人'.includes(q)
        ) {
          items.push({
            value: `mention:cand:${cand.id}`,
            group: 'candidates',
            kind: 'mention_candidate',
            label,
            subtitle,
            refId: cand.id,
            refCode: cand.maskedName,
          })
        }
      }
    }

    for (const doc of mentionDocs) {
      const subtitle = doc.category ? `制度与知识库 · ${doc.category}` : '企业知识库文档'
      if (
        !q ||
        doc.title.toLowerCase().includes(q) ||
        (doc.category || '').toLowerCase().includes(q) ||
        '知识库'.includes(q) ||
        '制度'.includes(q)
      ) {
        items.push({
          value: `mention:kb:${doc.id}`,
          group: 'kb',
          kind: 'mention_kb',
          label: doc.title,
          subtitle,
          refId: doc.id,
        })
      }
    }
    return items
  }, [isNonHiring, isPersonal, personalRules, personalStudyDocs, jobs, retainedContext, mentionCandidates, mentionDocs, scopeQuery])

  const activeSlashCatalog = React.useMemo<readonly SlashCommandItem[]>(() => {
    if (isPersonal) {
      const customCmds: SlashCommandItem[] = personalRules
        .filter((r) => r.kind === 'command')
        .map((c) => ({
          cmd: `/${c.slug || c.name}`,
          aliases: [...c.aliases, c.name.toLowerCase(), (c.slug || '').toLowerCase()],
          label: c.description || c.name,
          template: `/${c.slug || c.name} `,
          commandSlug: c.slug || c.name,
        }))
      const seen = new Set(customCmds.map((c) => c.cmd.toLowerCase()))
      return [
        ...customCmds,
        ...PERSONAL_DEFAULT_SLASH_COMMANDS.filter((c) => !seen.has(c.cmd.toLowerCase())),
      ]
    }
    return isGeneral ? GENERAL_SLASH_COMMANDS : SLASH_COMMANDS
  }, [isPersonal, isGeneral, personalRules])

  const slashOptions = React.useMemo(() => {
    const q = slashQuery.trim().toLowerCase()
    if (!q) return [...activeSlashCatalog]
    return activeSlashCatalog.filter(
      (item) =>
        item.cmd.toLowerCase().includes(q) ||
        item.label.toLowerCase().includes(q) ||
        item.aliases.some((a) => a.includes(q))
    )
  }, [slashQuery, activeSlashCatalog])

  const inlineMentionOpen = inlineMentionRange !== null
  const slashMenuOpen = slashRange !== null

  React.useEffect(() => {
    if (!inlineMentionOpen) {
      setScopeQuery('')
      return
    }
    setScopeHighlightIdx(0)
  }, [inlineMentionOpen, scopeOptions.length])

  React.useEffect(() => {
    if (!inlineMentionOpen && !slashMenuOpen) return
    const handleOutside = (event: MouseEvent) => {
      const target = event.target as Node | null
      if (!target) return
      if (
        inlineMentionRef.current?.contains(target) ||
        slashMenuRef.current?.contains(target) ||
        inputRef.current?.contains(target)
      ) {
        return
      }
      setInlineMentionRange(null)
      setSlashRange(null)
      setScopeQuery('')
      setSlashQuery('')
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [inlineMentionOpen, slashMenuOpen])

  React.useEffect(() => {
    if (scopeHighlightIdx >= scopeOptions.length) {
      setScopeHighlightIdx(Math.max(0, scopeOptions.length - 1))
    }
  }, [scopeOptions.length, scopeHighlightIdx])

  React.useEffect(() => {
    if (slashHighlightIdx >= slashOptions.length) {
      setSlashHighlightIdx(Math.max(0, slashOptions.length - 1))
    }
  }, [slashOptions.length, slashHighlightIdx])

  const selectSlashCommand = (cmd: SlashCommandItem) => {
    if (!slashRange) return
    const before = input.slice(0, slashRange.start)
    const after = input.slice(slashRange.end)
    const nextText = before + cmd.template + after
    const nextCaret = (before + cmd.template).length
    setInput(nextText)
    setSlashRange(null)
    setSlashQuery('')
    window.requestAnimationFrame(() => {
      inputRef.current?.focus()
      inputRef.current?.setSelectionRange(nextCaret, nextCaret)
    })
  }

  const selectScopeAndClose = (nextVal: string) => {
    const chosen = scopeOptions.find((o) => o.value === nextVal)
    if (
      chosen &&
      (chosen.kind === 'mention_candidate' ||
        chosen.kind === 'mention_kb' ||
        chosen.kind === 'mention_rule' ||
        chosen.kind === 'mention_study') &&
      chosen.refId
    ) {
      const mentionKind: PinnedMention['kind'] =
        chosen.kind === 'mention_candidate'
          ? 'candidate'
          : chosen.kind === 'mention_rule'
            ? 'rule'
            : chosen.kind === 'mention_study'
              ? 'study'
              : 'kb'
      setPinnedMentions((prev) =>
        prev.some((m) => m.kind === mentionKind && m.id === chosen.refId)
          ? prev
          : [...prev, { kind: mentionKind, id: chosen.refId!, label: chosen.label, code: chosen.refCode }]
      )
    } else {
      handleScopeChange(nextVal)
    }
    if (inlineMentionRange) {
      const before = input.slice(0, inlineMentionRange.start)
      const after = input.slice(inlineMentionRange.end)
      const nextText = (before + after).replace(/\s{2,}/g, ' ')
      const nextCaret = Math.min(inlineMentionRange.start, nextText.length)
      setInput(nextText)
      setInlineMentionRange(null)
      setScopeQuery('')
      window.requestAnimationFrame(() => {
        inputRef.current?.focus()
        inputRef.current?.setSelectionRange(nextCaret, nextCaret)
      })
      return
    }
    setScopeQuery('')
    window.requestAnimationFrame(() => inputRef.current?.focus())
  }

  const handleComposerDropFiles = (files: File[]) => {
    if (!files.length) return
    const classified = classifyDroppedFiles(files, !isNonHiring && hr && jobs.length > 0)

    if (classified.legacyDocFiles.length > 0) {
      showToast(`暂不支持旧版 .doc 格式（${classified.legacyDocFiles[0]}），请另存为 .docx 或 PDF`)
    } else if (
      classified.unsupportedFiles.length > 0 &&
      classified.resumeCandidates.length === 0 &&
      classified.chatAttachments.length === 0
    ) {
      showToast(`暂不支持该文件类型：${classified.unsupportedFiles[0]}`)
    }

    if (classified.resumeCandidates.length > 0) {
      setPendingResumes((prev) => {
        const merged = [...prev, ...classified.resumeCandidates].slice(0, 50)
        return merged
      })
      setResumeTargetJobId((prev) => prev ?? jobId ?? jobs[0]?.id ?? null)
      if (classified.truncatedResumes > 0) {
        showToast(`单批最多筛选 50 份简历，超出部分（${classified.truncatedResumes} 份）未加入`)
      } else {
        showToast(`已识别 ${classified.resumeCandidates.length} 份简历，确认目标岗位后点击「开始筛选」即可入队`)
      }
    }

    if (classified.chatAttachments.length > 0) {
      if (classified.truncatedChatAttachments > 0) {
        showToast(`单次对话最多挂载 10 个办公附件，超出部分（${classified.truncatedChatAttachments} 个）未加入`)
      }
      void handleSelectAttachments(classified.chatAttachments)
    }
  }

  const handleSubmitPendingResumes = () => {
    if (!pendingResumes.length) return
    const target = resumeTargetJobId ?? jobId ?? jobs[0]?.id ?? null
    const batch = [...pendingResumes]
    setPendingResumes([])
    onUpload(batch, target)
  }

  const handleSwitchResumesToChatDocs = () => {
    if (!pendingResumes.length) return
    const docs = [...pendingResumes]
    setPendingResumes([])
    if (docs.length > 10) {
      showToast(`对话模式单次最多分析 10 个文件，已挂载前 10 个`)
    }
    void handleSelectAttachments(docs.slice(0, 10))
  }

  const handleTextareaPaste = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const dt = event.clipboardData
    if (!dt) return
    const pastedFiles: File[] = []
    if (dt.items && dt.items.length > 0) {
      for (const item of Array.from(dt.items)) {
        if (item.kind === 'file') {
          const f = item.getAsFile()
          if (f) pastedFiles.push(f)
        }
      }
    } else if (dt.files && dt.files.length > 0) {
      pastedFiles.push(...Array.from(dt.files))
    }
    if (pastedFiles.length === 0) return
    event.preventDefault()
    void handleSelectAttachments(pastedFiles)
  }

  const contextScopeItems = scopeOptions.filter((item) => item.group === 'context')
  const jobScopeItems = scopeOptions.filter((item) => item.group === 'jobs')
  const candidateScopeItems = scopeOptions.filter((item) => item.group === 'candidates')
  const kbScopeItems = scopeOptions.filter((item) => item.group === 'kb')

  const renderScopeOptionList = () => (
    <div role="listbox" aria-label="提问范围与岗位选项" className="hj-floating-scroll mt-1.5 max-h-[260px] overflow-y-auto pr-0.5">
      {contextScopeItems.length > 0 && (
        <div className="space-y-0.5">
          {contextScopeItems.map((item) => {
            const globalIdx = scopeOptions.findIndex((o) => o.value === item.value)
            const isSelected = currentScopeValue === item.value
            const isHighlighted = scopeHighlightIdx === globalIdx
            return (
              <button
                key={item.value || '__global__'}
                type="button"
                role="option"
                aria-selected={isSelected}
                onMouseDown={(e) => e.preventDefault()}
                onMouseEnter={() => setScopeHighlightIdx(globalIdx)}
                onClick={() => selectScopeAndClose(item.value)}
                className={cn(
                  'flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors',
                  isHighlighted || isSelected ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                )}
              >
                <span
                  className={cn(
                    'mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border',
                    item.kind === 'candidate'
                      ? 'border-[#bfdbfe] bg-[#eff6ff] text-[#1d4ed8]'
                      : 'border-[#e4e5e9] bg-white text-[#3f3f46]'
                  )}
                  aria-hidden
                >
                  {item.kind === 'candidate' ? <UserCheck size={14} /> : <Globe size={14} />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium leading-tight text-[#18181b]">
                    {item.label}
                  </span>
                  <span className="mt-0.5 block truncate text-[11.5px] leading-snug text-[#71717a]">
                    {item.subtitle}
                  </span>
                </span>
                {isSelected && (
                  <Check size={14} className="mt-1 shrink-0 text-[#18181b]" aria-hidden />
                )}
              </button>
            )
          })}
        </div>
      )}

      {jobScopeItems.length > 0 && (
        <>
          {contextScopeItems.length > 0 && (
            <hr aria-hidden="true" className="my-1.5 border-[#f0f1f3]" />
          )}
          <div className="flex items-center justify-between px-2.5 pb-1 pt-0.5 text-[11px] font-medium text-[#71717a]">
            <span>指定招聘岗位 JD</span>
            <span className="rounded-full bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[10.5px] text-[#52525b]">
              {jobScopeItems.length}
            </span>
          </div>
          <div className="space-y-0.5">
            {jobScopeItems.map((item) => {
              const globalIdx = scopeOptions.findIndex((o) => o.value === item.value)
              const isSelected = currentScopeValue === item.value
              const isHighlighted = scopeHighlightIdx === globalIdx
              return (
                <button
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setScopeHighlightIdx(globalIdx)}
                  onClick={() => selectScopeAndClose(item.value)}
                  className={cn(
                    'flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors',
                    isHighlighted || isSelected ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                  )}
                >
                  <span
                    className={cn(
                      'mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border',
                      isSelected
                        ? 'border-[#d4d4d8] bg-white text-[#18181b]'
                        : 'border-[#eceef1] bg-[#fafafa] text-[#52525b]'
                    )}
                    aria-hidden
                  >
                    <JdBadgeIcon className="h-[14px] w-[14px]" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span
                      className={cn(
                        'block truncate text-[13px] leading-tight text-[#18181b]',
                        isSelected ? 'font-semibold' : 'font-medium'
                      )}
                    >
                      {item.label}
                    </span>
                    <span className="mt-0.5 block truncate text-[11px] leading-snug text-[#71717a]">
                      {item.subtitle}
                    </span>
                  </span>
                  {isSelected && (
                    <Check size={14} className="mt-1 shrink-0 text-[#18181b]" aria-hidden />
                  )}
                </button>
              )
            })}
          </div>
        </>
      )}

      {candidateScopeItems.length > 0 && (
        <>
          <hr aria-hidden="true" className="my-1.5 border-[#f0f1f3]" />
          <div className="flex items-center justify-between px-2.5 pb-1 pt-0.5 text-[11px] font-medium text-[#71717a]">
            <span>引用候选人（可多选）</span>
            <span className="rounded-full bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[10.5px] text-[#52525b]">
              {candidateScopeItems.length}
            </span>
          </div>
          <div className="space-y-0.5">
            {candidateScopeItems.map((item) => {
              const globalIdx = scopeOptions.findIndex((o) => o.value === item.value)
              const isPinned = pinnedMentions.some((m) => m.kind === 'candidate' && m.id === item.refId)
              const isHighlighted = scopeHighlightIdx === globalIdx
              return (
                <button
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={isPinned}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setScopeHighlightIdx(globalIdx)}
                  onClick={() => selectScopeAndClose(item.value)}
                  className={cn(
                    'flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors',
                    isHighlighted || isPinned ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                  )}
                >
                  <span
                    className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#bfdbfe] bg-[#eff6ff] text-[#1d4ed8]"
                    aria-hidden
                  >
                    <UserCheck size={14} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium leading-tight text-[#18181b]">
                      {item.label}
                    </span>
                    <span className="mt-0.5 block truncate text-[11px] leading-snug text-[#71717a]">
                      {item.subtitle}
                    </span>
                  </span>
                  {isPinned && (
                    <Check size={14} className="mt-1 shrink-0 text-[#1d4ed8]" aria-hidden />
                  )}
                </button>
              )
            })}
          </div>
        </>
      )}

      {kbScopeItems.length > 0 && (
        <>
          <hr aria-hidden="true" className="my-1.5 border-[#f0f1f3]" />
          <div className="flex items-center justify-between px-2.5 pb-1 pt-0.5 text-[11px] font-medium text-[#71717a]">
            <span>引用企业知识库文档</span>
            <span className="rounded-full bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[10.5px] text-[#52525b]">
              {kbScopeItems.length}
            </span>
          </div>
          <div className="space-y-0.5">
            {kbScopeItems.map((item) => {
              const globalIdx = scopeOptions.findIndex((o) => o.value === item.value)
              const isPinned = pinnedMentions.some((m) => m.kind === 'kb' && m.id === item.refId)
              const isHighlighted = scopeHighlightIdx === globalIdx
              return (
                <button
                  key={item.value}
                  type="button"
                  role="option"
                  aria-selected={isPinned}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setScopeHighlightIdx(globalIdx)}
                  onClick={() => selectScopeAndClose(item.value)}
                  className={cn(
                    'flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors',
                    isHighlighted || isPinned ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                  )}
                >
                  <span
                    className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#e4e5e9] bg-[#fafafa] text-[#3f3f46]"
                    aria-hidden
                  >
                    <BookOpen size={14} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium leading-tight text-[#18181b]">
                      {item.label}
                    </span>
                    <span className="mt-0.5 block truncate text-[11px] leading-snug text-[#71717a]">
                      {item.subtitle}
                    </span>
                  </span>
                  {isPinned && (
                    <Check size={14} className="mt-1 shrink-0 text-[#18181b]" aria-hidden />
                  )}
                </button>
              )
            })}
          </div>
        </>
      )}

      {scopeOptions.length === 0 && (
        <div className="px-3 py-6 text-center text-[12px] text-[#71717a]">
          未找到匹配的岗位、候选人或知识库文档
        </div>
      )}
    </div>
  )

  const hasContextChips = currentScopeKind !== 'global' || pinnedMentions.length > 0

  const renderComposer = (isHomeMode: boolean) => (
    <div className="composer-stack">
      <form
        className={cn('composer', dragging && 'is-drop-target')}
        onSubmit={(event) => {
          event.preventDefault()
          if (!input.trim() && pendingFiles.length === 0 && pendingResumes.length > 0) {
            handleSubmitPendingResumes()
            return
          }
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
          handleComposerDropFiles(Array.from(event.dataTransfer.files))
        }}
      >
        {inlineMentionOpen && (
          <div
            ref={inlineMentionRef}
            className="composer-inline-mention hj-floating-menu"
            role="dialog"
            aria-label="提及岗位、候选人或知识库文档"
          >
            <div className="composer-inline-mention-head">
              <span className="inline-flex items-center gap-1.5 font-medium text-[#18181b]">
                <AtSign size={13} aria-hidden />
                <span>提及岗位 / 候选人 / 知识库</span>
                {scopeQuery && (
                  <span className="rounded bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[11px] text-[#52525b]">
                    {scopeQuery}
                  </span>
                )}
              </span>
              <span className="text-[11px] text-[#71717a]">↑↓ 切换 · Enter 选中 · Esc 关闭</span>
            </div>
            {renderScopeOptionList()}
          </div>
        )}

        {slashMenuOpen && (
          <div
            ref={slashMenuRef}
            className="composer-inline-mention hj-floating-menu"
            role="dialog"
            aria-label={isPersonal ? '个人快捷技能' : isGeneral ? '通用快捷指令' : '招聘快捷指令'}
          >
            <div className="composer-inline-mention-head">
              <span className="inline-flex items-center gap-1.5 font-medium text-[#18181b]">
                <Terminal size={13} aria-hidden />
                <span>{isPersonal ? '我的 / 快捷技能' : isGeneral ? '通用快捷指令' : '招聘快捷指令'}</span>
                {slashQuery && (
                  <span className="rounded bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[11px] text-[#52525b]">
                    /{slashQuery}
                  </span>
                )}
              </span>
              <span className="text-[11px] text-[#71717a]">↑↓ 切换 · Enter 填充 · Esc 关闭</span>
            </div>
            <div role="listbox" aria-label="快捷指令列表" className="hj-floating-scroll mt-1.5 max-h-[240px] space-y-0.5 overflow-y-auto pr-0.5">
              {slashOptions.map((item, idx) => (
                <button
                  key={item.cmd}
                  type="button"
                  role="option"
                  aria-selected={slashHighlightIdx === idx}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setSlashHighlightIdx(idx)}
                  onClick={() => selectSlashCommand(item)}
                  className={cn(
                    'flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors',
                    slashHighlightIdx === idx ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                  )}
                >
                  <span className="inline-flex min-w-[66px] shrink-0 items-center justify-center rounded-md border border-[#e4e5e9] bg-[#fafafa] px-2 py-0.5 font-mono text-[12px] font-semibold text-[#18181b]">
                    {item.cmd}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-[12.5px] text-[#52525b]">
                    {item.label}
                  </span>
                </button>
              ))}
              {slashOptions.length === 0 && (
                <div className="px-3 py-5 text-center text-[12px] text-[#71717a]">
                  未找到匹配的快捷指令
                </div>
              )}
            </div>
          </div>
        )}

        {dragging && (
          <div className="composer-drop-overlay" role="status">
            <FileUp size={15} aria-hidden />
            <span>
              {isNonHiring
                ? '松开即可上传文档、笔记、表格或图片进入对话分析'
                : '松开即可上传附件（简历、办公文档、表格与图片由系统自动识别）'}
            </span>
          </div>
        )}

        {pendingResumes.length > 0 && (
          <div
            role="status"
            className="mx-3 mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#d4d4d8] bg-[#fafafa] px-3 py-2 text-[12px]"
          >
            <div className="flex min-w-0 flex-wrap items-center gap-2 text-[#18181b]">
              <FileUp size={14} className="shrink-0 text-[#18181b]" aria-hidden />
              <span className="font-medium">
                已识别 <strong>{pendingResumes.length}</strong> 份简历，将自动脱敏并进入筛选队列：
              </span>
              <select
                aria-label="选择简历筛选目标岗位"
                value={resumeTargetJobId ?? jobId ?? jobs[0]?.id ?? ''}
                onChange={(e) => setResumeTargetJobId(e.target.value)}
                className="max-w-[200px] truncate rounded-lg border border-[#d4d4d8] bg-white px-2 py-1 text-[12px] font-medium text-[#18181b]"
              >
                {jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.title}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                onClick={handleSwitchResumesToChatDocs}
                className="rounded-lg border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11.5px] text-[#52525b] transition-colors hover:bg-[#f4f4f5] hover:text-[#18181b]"
              >
                仅在对话中阅读
              </button>
              <button
                type="button"
                onClick={() => setPendingResumes([])}
                aria-label="取消待筛选简历"
                className="rounded-lg px-2 py-1 text-[11.5px] text-[#71717a] hover:bg-[#f4f4f5] hover:text-[#18181b]"
              >
                清除
              </button>
              <button
                type="button"
                onClick={handleSubmitPendingResumes}
                className="rounded-lg bg-[#18181b] px-3 py-1 text-[11.5px] font-medium text-white transition-colors hover:bg-[#27272a]"
              >
                立即开始筛选
              </button>
            </div>
          </div>
        )}

        {pendingFiles.length > 0 && (
          <div className="composer-media-wrap">
            <div className="composer-media-strip" aria-label="已上传的图片与附件">
              {pendingFiles.map((f) => {
                const ext = (f.fileExt || getFileExt(f.fileName) || 'file').toUpperCase()
                const sizeLabel = formatFileSizeShort(f.sizeBytes)
                if (f.isImage && f.previewUrl) {
                  return (
                    <Tooltip key={f.fileId}>
                      <TooltipTrigger asChild>
                        <div className="composer-img-tile">
                          <button
                            type="button"
                            className="composer-img-tile-preview"
                            onClick={() => setPreviewImage({ url: f.previewUrl!, name: f.fileName })}
                            aria-label={`预览图片 ${f.fileName}`}
                          >
                            <img src={f.previewUrl} alt={f.fileName} className="composer-img-tile-img" />
                          </button>
                          <button
                            type="button"
                            className="composer-tile-remove"
                            aria-label={`移除图片 ${f.fileName}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              removePendingFile(f.fileId)
                            }}
                          >
                            <X size={12} strokeWidth={2.2} aria-hidden />
                          </button>
                        </div>
                      </TooltipTrigger>
                      <TooltipContent
                        side="bottom"
                        sideOffset={8}
                        className="rounded-xl border-0 bg-[#09090b] px-3 py-1.5 text-[12px] font-medium text-white shadow-[0_6px_18px_rgba(0,0,0,0.22)]"
                      >
                        {f.fileName}
                      </TooltipContent>
                    </Tooltip>
                  )
                }
                const tone = getFileExtTone(ext.toLowerCase())
                return (
                  <Tooltip key={f.fileId}>
                    <TooltipTrigger asChild>
                      <div className="composer-file-tile">
                        <div className="composer-file-tile-head">
                          <span className={cn('composer-file-ext', `is-${tone}`)}>{ext}</span>
                          {sizeLabel && <span className="composer-file-size">{sizeLabel}</span>}
                        </div>
                        <span className="composer-file-name">{f.fileName}</span>
                        <button
                          type="button"
                          className="composer-tile-remove"
                          aria-label={`移除附件 ${f.fileName}`}
                          onClick={() => removePendingFile(f.fileId)}
                        >
                          <X size={12} strokeWidth={2.2} aria-hidden />
                        </button>
                      </div>
                    </TooltipTrigger>
                    <TooltipContent
                      side="bottom"
                      sideOffset={8}
                      className="rounded-xl border-0 bg-[#09090b] px-3 py-1.5 text-[12px] font-medium text-white shadow-[0_6px_18px_rgba(0,0,0,0.22)]"
                    >
                      {f.fileName}
                      {sizeLabel ? ` · ${sizeLabel}` : ''}
                    </TooltipContent>
                  </Tooltip>
                )
              })}
            </div>
            {pendingFiles.length >= 4 && (
              <div className="composer-media-meta">
                <span>已挂载 {pendingFiles.length} 个附件（可横向滑动查看）</span>
                <button
                  type="button"
                  className="composer-media-clear"
                  onClick={clearAllPendingFiles}
                >
                  全部清空
                </button>
              </div>
            )}
          </div>
        )}

        {hasContextChips && (
          <div className="composer-context-bar" aria-label="已挂载的上下文引用">
            {currentScopeKind !== 'global' && (
              <span
                className={cn(
                  'composer-ctx-chip',
                  currentScopeKind === 'candidate' ? 'is-candidate' : 'is-job'
                )}
              >
                <span className="composer-ctx-chip-static">
                  <span className="composer-ctx-at" aria-hidden>@</span>
                  {currentScopeKind === 'candidate' ? (
                    <UserCheck size={12.5} className="shrink-0" aria-hidden />
                  ) : (
                    <JdBadgeIcon className="h-[13px] w-[13px] shrink-0" />
                  )}
                  <span className="composer-ctx-label">{currentScopeLabel}</span>
                </span>
                <button
                  type="button"
                  className="composer-ctx-remove"
                  aria-label="取消指定岗位，切回全局任务"
                  onClick={() => handleScopeChange('')}
                >
                  <X size={11} aria-hidden />
                </button>
              </span>
            )}

            {pinnedMentions.map((m) => (
              <span
                key={`${m.kind}:${m.id}`}
                className={cn(
                  'composer-ctx-chip',
                  m.kind === 'candidate' ? 'is-candidate' : 'is-kb'
                )}
              >
                <span className="composer-ctx-chip-static">
                  <span className="composer-ctx-at" aria-hidden>@</span>
                  {m.kind === 'candidate' ? (
                    <UserCheck size={12} className="shrink-0" aria-hidden />
                  ) : (
                    <BookOpen size={12} className="shrink-0" aria-hidden />
                  )}
                  <span className="composer-ctx-label">{m.label}</span>
                </span>
                <button
                  type="button"
                  className="composer-ctx-remove"
                  aria-label={`移除引用 ${m.label}`}
                  onClick={() =>
                    setPinnedMentions((prev) =>
                      prev.filter((item) => !(item.kind === m.kind && item.id === m.id))
                    )
                  }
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
          maxLength={MAX_PROMPT_LENGTH}
          aria-invalid="false"
          placeholder={
            isPersonal
              ? isHomeMode
                ? '直接提问、记待办或说“记住…”，键入 / 唤起个人技能，@ 挂载规则包或学习资料…'
                : '继续追问，支持 / 个人技能、@ 挂载规则或学习资料，或直接说“记住…”沉淀习惯…'
              : isGeneral
                ? isHomeMode
                  ? '输入提问，键入 @ 引用企业知识库，/ 唤起快捷指令，或拖拽/粘贴文档、表格与截图…'
                  : '继续追问，支持 @ 引用知识库、/ 快捷指令、拖拽或 Ctrl+V 粘贴文档与截图…'
                : isHomeMode
                ? '输入提问，键入 @ 提及岗位/候选人/知识库，/ 唤起快捷指令，或 Ctrl+V 粘贴截图…'
                : '继续追问，支持 @ 提及上下文、/ 快捷指令、拖拽或 Ctrl+V 粘贴截图与文件…'
          }
          onChange={(event) => {
            const nextVal = event.target.value
            const caret = event.target.selectionStart ?? nextVal.length
            setInput(nextVal)
            const mention = extractInlineMention(nextVal, caret)
            if (mention) {
              setSlashRange(null)
              setSlashQuery('')
              setInlineMentionRange({ start: mention.start, end: mention.end })
              setScopeQuery(mention.query)
              setScopeHighlightIdx(0)
              return
            }
            if (inlineMentionRange) {
              setInlineMentionRange(null)
              setScopeQuery('')
            }
            const slash = extractInlineSlash(nextVal, caret)
            if (slash) {
              setSlashRange({ start: slash.start, end: slash.end })
              setSlashQuery(slash.query)
              setSlashHighlightIdx(0)
            } else if (slashRange) {
              setSlashRange(null)
              setSlashQuery('')
            }
          }}
          onPaste={handleTextareaPaste}
          onKeyDown={(event) => {
            if (slashMenuOpen) {
              if (event.key === 'ArrowDown') {
                event.preventDefault()
                if (slashOptions.length) {
                  setSlashHighlightIdx((prev) => (prev + 1) % slashOptions.length)
                }
                return
              }
              if (event.key === 'ArrowUp') {
                event.preventDefault()
                if (slashOptions.length) {
                  setSlashHighlightIdx((prev) => (prev - 1 + slashOptions.length) % slashOptions.length)
                }
                return
              }
              if (
                (event.key === 'Enter' || event.key === 'Tab') &&
                !event.nativeEvent.isComposing &&
                event.keyCode !== 229
              ) {
                const chosen = slashOptions[slashHighlightIdx]
                if (chosen) {
                  event.preventDefault()
                  selectSlashCommand(chosen)
                  return
                }
              }
              if (event.key === 'Escape') {
                event.preventDefault()
                setSlashRange(null)
                setSlashQuery('')
                return
              }
            }
            if (inlineMentionOpen) {
              if (event.key === 'ArrowDown') {
                event.preventDefault()
                if (scopeOptions.length) {
                  setScopeHighlightIdx((prev) => (prev + 1) % scopeOptions.length)
                }
                return
              }
              if (event.key === 'ArrowUp') {
                event.preventDefault()
                if (scopeOptions.length) {
                  setScopeHighlightIdx((prev) => (prev - 1 + scopeOptions.length) % scopeOptions.length)
                }
                return
              }
              if (
                (event.key === 'Enter' || event.key === 'Tab') &&
                !event.nativeEvent.isComposing &&
                event.keyCode !== 229
              ) {
                const chosen = scopeOptions[scopeHighlightIdx]
                if (chosen) {
                  event.preventDefault()
                  selectScopeAndClose(chosen.value)
                  return
                }
              }
              if (event.key === 'Escape') {
                event.preventDefault()
                setInlineMentionRange(null)
                setScopeQuery('')
                return
              }
            }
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

        <input
          ref={attachRef}
          type="file"
          hidden
          multiple
          accept=".pdf,.docx,.doc,.pptx,.ppt,.wps,.et,.dps,.rtf,.odt,.ods,.odp,.epub,.html,.htm,.txt,.xlsx,.xls,.csv,.md,.json,.png,.jpg,.jpeg,.webp,.bmp,.gif"
          onChange={(e) => {
            const files = Array.from(e.target.files ?? [])
            e.target.value = ''
            handleComposerDropFiles(files)
          }}
        />

        <div className="composer-tools">
          <div className="composer-tools-left">
            {/* 统一单一上传入口（简历自动识别入筛选队列，表格/图片/制度文档自动进对话分析） */}
            <button
              type="button"
              className="composer-icon-btn composer-plus-btn"
              disabled={activeIsStreaming || uploadingAttachment}
              onClick={() => attachRef.current?.click()}
              data-codex-tip={
                uploadingAttachment
                  ? '附件上传中…'
                  : isNonHiring
                    ? '上传办公文档、表格或图片进行对话分析'
                    : '上传文件（简历自动筛选，文档/表格/图片对话分析）'
              }
              aria-label={isNonHiring ? '上传文档、表格或图片' : '上传文件或简历'}
            >
              <Plus size={16} className="composer-plus-icon" aria-hidden />
            </button>
          </div>

          <div className="composer-tools-right">
            {input.length > 4800 && (
              <span
                className={cn(
                  'composer-char-count',
                  input.length >= MAX_PROMPT_LENGTH && 'is-limit'
                )}
                aria-live="polite"
              >
                {input.length} / {MAX_PROMPT_LENGTH}
              </span>
            )}
            {activeIsStreaming && active ? (
              <button
                className="send is-stop"
                type="button"
                aria-label="停止当前会话生成"
                onClick={() => streamsRef.current.get(active)?.abort()}
              >
                <Square size={12} fill="currentColor" aria-hidden />
              </button>
            ) : (
              <button
                className="send"
                type="submit"
                aria-label={
                  !input.trim() && pendingFiles.length === 0 && pendingResumes.length > 0
                    ? '开始筛选已选简历'
                    : '发送提问'
                }
                disabled={
                  activeIsStreaming ||
                  (!input.trim() && pendingFiles.length === 0 && pendingResumes.length === 0)
                }
              >
                <ArrowUp className="icon" aria-hidden />
              </button>
            )}
          </div>
        </div>
      </form>
    </div>
  )

  return (
    <section className={cn('agent', !current && 'is-home')} hidden={!visible} aria-label="招聘与办公多智能体">
      {current ? (
        <>
          <div
            ref={threadScrollRef}
            className="thread-scroll"
            tabIndex={-1}
            onWheel={handleThreadWheel}
            onScroll={handleThreadScroll}
            onPointerDown={handleThreadPointerDown}
            onKeyDown={handleThreadKeyDown}
            onTouchStart={handleThreadTouchStart}
            onTouchMove={handleThreadTouchMove}
          >
            <div className="thread">
              {loadingThreadId === current.id && current.turns.length === 0 ? (
                <p className="thinking" role="status" aria-live="polite">
                  <span className="thinking-dot animate-pulse" aria-hidden />
                  <span>正在加载历史会话…</span>
                </p>
              ) : null}
              {current.turns.map((turn, index) => {
                const durText = formatDuration(turn.durationMs)
                const copyId = `${current.id}-${index}`
                const isTurnDone = !activeIsStreaming || index < current.turns.length - 1
                const visibleContent =
                  turn.approvals.length > 0 &&
                  /^已准备就绪待执行动作[，,。]/.test(turn.content.trim())
                    ? ''
                    : turn.content

                return (
                  <article className="turn" key={index}>
                    <div className="question">
                      <p>{formatDisplayText(turn.question)}</p>
                      {turn.attachedFiles.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          {turn.attachedFiles.map((f) => (
                            <span
                              key={f.fileId}
                              className="inline-flex items-center gap-1 rounded-md bg-black/5 px-2 py-0.5 text-[11px] text-[#3f3f46]"
                            >
                              {IMAGE_FILE_EXTS.has((f.fileExt || getFileExt(f.fileName)).toLowerCase()) ? (
                                <ImageIcon size={11} aria-hidden />
                              ) : (
                                <Paperclip size={11} aria-hidden />
                              )}
                              {f.fileName}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="answer">
                      {/* 图1顶部：开场任务摘要（明确说明要做什么、输出什么） */}
                      {turn.brief && <p className="turn-brief">{formatDisplayText(turn.brief)}</p>}

                      {/* 任务规划进度卡片（极简浅灰圆角清单，置于思考链路折叠区上方保持常驻清晰可见） */}
                      {turn.plan.length > 0 && (
                        <TaskPlanChecklist
                          items={turn.plan}
                          settled={
                            isTurnDone &&
                            !turn.error &&
                            !turn.approvals.some((a) => !a.resolved && !a.expiredHint)
                          }
                        />
                      )}

                      {/* 思考与执行步骤（默认收起，保持回答正文清爽；需要核对过程时按需展开） */}
                      {(() => {
                        const organizedTrace = organizeTraceTimeline(turn.trace)
                        const hasLiveThinking = Boolean(!isTurnDone && turn.streamingThinking?.trim())
                        const visibleSteps = organizedTrace.length + (hasLiveThinking ? 1 : 0)
                        if (visibleSteps === 0 && !durText && !turn.thinking) return null
                        return (
                          <details className="trace-disclosure">
                            <summary className="trace-summary">
                              {!isTurnDone && <span className="thinking-dot animate-pulse" aria-hidden />}
                              <span>
                                {durText
                                  ? `已完成分析 · 用时 ${durText}`
                                  : !isTurnDone
                                    ? '正在分析与核查数据'
                                    : '查看分析过程'}
                                {visibleSteps > 0 ? ` · ${visibleSteps} 步` : ''}
                              </span>
                              <ChevronRight size={13} className="trace-chevron" aria-hidden />
                            </summary>

                            <div className="trace-panel">
                              {organizedTrace.length > 0 && (
                                <ul className="trace-list trace-timeline" aria-label="思考与执行阶段时间线">
                                  {organizedTrace.map(({ entry: tr, nested }, ti) => {
                                    const meta = TRACE_STAGE_META[tr.stage] ?? TRACE_STAGE_META.tool_call
                                    const latText = formatStepLatency(tr.latencyMs)
                                    const isFail = tr.ok === false
                                    const toolSubLabel =
                                      tr.stage === 'tool_call'
                                        ? formatAgentTraceBadge('tool', tr.agent, tr.name)
                                        : null
                                    return (
                                      <li
                                        key={`${tr.stage}-${tr.spanId ?? ''}-${ti}`}
                                        data-stage={tr.stage}
                                        className={cn(
                                          'trace-item',
                                          nested && 'is-nested',
                                          isFail && 'is-fail',
                                          tr.live && 'is-live'
                                        )}
                                      >
                                        <div className="trace-item-main">
                                          <span className="trace-step-icon" aria-hidden>
                                            {tr.live ? (
                                              <span className="thinking-dot animate-pulse" />
                                            ) : isFail ? (
                                              <AlertCircle size={13} className="text-[#71717a]" />
                                            ) : tr.stage === 'thinking' ? (
                                              <Brain size={13} className="text-[#71717a]" />
                                            ) : tr.stage === 'planning' ? (
                                              <CheckCircle2 size={13} className="text-[#71717a]" />
                                            ) : tr.stage === 'orchestration' ? (
                                              <Zap size={13} className="text-[#71717a]" />
                                            ) : tr.stage === 'sub_agent' ? (
                                              <Bot size={13} className="text-[#52525b]" />
                                            ) : tr.stage === 'reflection' ? (
                                              <RotateCcw size={13} className="text-[#71717a]" />
                                            ) : tr.stage === 'synthesis' ? (
                                              <CheckCircle2 size={13} className="text-[#71717a]" />
                                            ) : (
                                              <Terminal size={13} className="text-[#71717a]" />
                                            )}
                                          </span>
                                          <span
                                            className={cn(
                                              'trace-stage-pill',
                                              meta.tone,
                                              isFail && 'is-fail'
                                            )}
                                          >
                                            {meta.badge}
                                          </span>
                                          {toolSubLabel && (
                                            <span className="trace-sub-label">{toolSubLabel}</span>
                                          )}
                                          <span className="trace-item-summary">
                                            {isFail && tr.stage === 'tool_call'
                                              ? `执行失败：${formatDisplayText(tr.summary)}`
                                              : formatDisplayText(tr.summary).replace(/\s*[（(]degraded[)）]/gi, '（规则兜底）')}
                                          </span>
                                          {latText && <span className="trace-latency">{latText}</span>}
                                        </div>

                                        {tr.stage === 'thinking' && tr.detail && (
                                          <details className="trace-args-disclosure">
                                            <summary className="trace-args-summary">展开推理细节</summary>
                                            <div className="trace-thinking-body trace-detail-box">
                                              {formatDisplayText(tr.detail)}
                                            </div>
                                          </details>
                                        )}

                                        {tr.stage !== 'thinking' && tr.detail && (
                                          <div className="trace-note-line">{formatDisplayText(tr.detail)}</div>
                                        )}

                                        {tr.argsPreview &&
                                          tr.argsPreview !== '{}' &&
                                          !['lark_cli', 'dingtalk_cli', 'wecom_cli', 'submit_action'].includes(
                                            tr.name
                                          ) && (
                                            <details className="trace-args-disclosure">
                                              <summary className="trace-args-summary">查看调用参数</summary>
                                              <pre className="trace-args-pre">{tr.argsPreview}</pre>
                                            </details>
                                          )}
                                      </li>
                                    )
                                  })}
                                </ul>
                              )}

                              {hasLiveThinking && (
                                <div className="trace-thinking-box">
                                  <div className="trace-thinking-head">
                                    <Brain size={12.5} className="text-[#71717a]" aria-hidden />
                                    <span className="trace-stage-pill is-thinking">理解分析</span>
                                    <span>正在整理思路…</span>
                                  </div>
                                  <div className="trace-thinking-body">{turn.streamingThinking}</div>
                                </div>
                              )}
                            </div>
                          </details>
                        )
                      })()}

                      {turn.status && (
                        <p className="thinking" role="status" aria-live="polite">
                          <span className="thinking-dot animate-pulse" aria-hidden />
                          <span>{turn.status}</span>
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

                      {visibleContent && (
                        <CopilotMarkdown
                          content={visibleContent}
                          citations={turn.citations}
                          runId={turn.runId}
                          artifactVersions={turn.artifactVersions}
                          onArtifactPersisted={(blkIdx, nextHtml, verState) => {
                            setThreads((prev) =>
                              prev.map((th) =>
                                th.id !== current.id
                                  ? th
                                  : {
                                      ...th,
                                      turns: th.turns.map((t, tIdx) =>
                                        tIdx !== index
                                          ? t
                                          : {
                                              ...t,
                                              content: replaceMarkdownHtmlBlock(t.content, blkIdx, nextHtml),
                                              artifactVersions: {
                                                ...(t.artifactVersions ?? {}),
                                                [String(blkIdx)]: verState,
                                              },
                                            }
                                      ),
                                    }
                              )
                            )
                          }}
                          onClickCitation={(citation) => void openCitation(citation, turn.jobId)}
                        />
                      )}

                      {isTurnDone && turn.attachedFiles.length > 0 && (() => {
                        const upgrades = buildFileUpgradePrompts(turn.attachedFiles, turn.content)
                        if (!upgrades.length) return null
                        return (
                          <div className="omni-upgrade-row" aria-label="将文档转为交互办公作品">
                            <span className="omni-upgrade-label">一键升维为交互作品：</span>
                            {upgrades.map((item) => (
                              <button
                                key={item.label}
                                type="button"
                                className="omni-upgrade-chip"
                                disabled={streamingIds.includes(current.id)}
                                onClick={() => void send(item.prompt)}
                              >
                                <span>{item.label}</span>
                                <ArrowUpRight size={12.5} aria-hidden="true" />
                              </button>
                            ))}
                          </div>
                        )
                      })()}

                      {turn.executed.map((ex, ei) => {
                        const deadlineMs = ex.undoUntil ? Date.parse(ex.undoUntil) : 0
                        const remMin =
                          deadlineMs > nowMs ? Math.max(1, Math.ceil((deadlineMs - nowMs) / 60000)) : 0
                        const dlUrl =
                          typeof ex.result?.downloadUrl === 'string' ? ex.result.downloadUrl : null
                        return (
                          <div key={`${ex.ledgerId}-${ei}`} className="codex-artifact-card">
                            <div className="codex-artifact-head">
                              <div className="codex-artifact-meta">
                                <CheckCircle2
                                  size={15}
                                  className={ex.undone ? 'text-[#71717a]' : 'text-[#15803d]'}
                                  aria-hidden
                                />
                                <span>{ex.undone ? `已撤销：${ex.label}` : `已执行：${ex.label}`}</span>
                              </div>
                              <div className="codex-artifact-actions">
                                {dlUrl && !ex.undone && (
                                  <a href={dlUrl} download className="codex-ghost-btn">
                                    <Download size={12} aria-hidden />
                                    <span>下载文件</span>
                                  </a>
                                )}
                                {ex.undoable && !ex.undone && remMin > 0 && hr && (
                                  <button
                                    type="button"
                                    onClick={() => void handleUndo(current.id, index, ex.ledgerId)}
                                    className="codex-ghost-btn"
                                  >
                                    <RotateCcw size={12} aria-hidden />
                                    <span>撤销 · {remMin}m</span>
                                  </button>
                                )}
                              </div>
                            </div>
                          </div>
                        )
                      })}

                      {turn.handoff && (
                        <div className="mt-3 rounded-2xl border border-[#dcdde2] bg-[#fafafa] p-3.5">
                          <div className="flex flex-wrap items-center justify-between gap-2.5">
                            <div className="min-w-0 flex-1">
                              <div className="text-[13px] font-semibold text-[#18181b]">
                                建议前往「{turn.handoff.targetName}」继续处理
                              </div>
                              <p className="mt-0.5 text-[12px] leading-relaxed text-[#52525b]">
                                {turn.handoff.reason}
                              </p>
                            </div>
                            {turn.handoff.canAccess && onSwitchWorkbench ? (
                              <button
                                type="button"
                                onClick={() =>
                                  onSwitchWorkbench(turn.handoff!.targetWorkbench, turn.handoff!.prompt)
                                }
                                className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#27272a]"
                              >
                                <span>切换并继续处理</span>
                                <ArrowUpRight size={13.5} aria-hidden />
                              </button>
                            ) : (
                              <span className="shrink-0 rounded-full border border-[#e4e5e9] bg-white px-3 py-1 text-[11.5px] text-[#71717a]">
                                需管理员开通招聘工作台权限
                              </span>
                            )}
                          </div>
                        </div>
                      )}

                      {isPersonal && turn.habitSuggestion && turn.habitSuggestionState !== 'dismissed' && (
                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#d1fae5] bg-[#ecfdf5]/70 px-3.5 py-2.5 text-[12px]">
                          <div className="flex min-w-0 flex-1 items-center gap-2 text-[#065f46]">
                            <Brain size={14} className="shrink-0" aria-hidden />
                            <span className="truncate">
                              <strong>顺手记为个人习惯？</strong> {turn.habitSuggestion}
                            </span>
                          </div>
                          {turn.habitSuggestionState === 'accepted' ? (
                            <span className="inline-flex shrink-0 items-center gap-1 font-medium text-[#047857]">
                              <Check size={13} aria-hidden />
                              <span>已存入我的规则</span>
                            </span>
                          ) : (
                            <div className="flex shrink-0 items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  const sug = turn.habitSuggestion!
                                  void createPersonalRule(
                                    {
                                      kind: 'habit',
                                      name: sug.slice(0, 28),
                                      description: '采纳自 AI 对话观察提议',
                                      contentMd: sug,
                                      applyMode: 'always',
                                      source: 'suggested_accepted',
                                      enabled: true,
                                    },
                                    { roleMode: storeRole, viewEpoch: storeViewEpoch }
                                  )
                                    .then(() => {
                                      setThreads((prev) =>
                                        prev.map((th) =>
                                          th.id !== current?.id
                                            ? th
                                            : {
                                                ...th,
                                                turns: th.turns.map((t, tIdx) =>
                                                  tIdx === index ? { ...t, habitSuggestionState: 'accepted' } : t
                                                ),
                                              }
                                        )
                                      )
                                      showToast('已记入个人习惯记忆，可在「我的规则」随时开关或移除')
                                    })
                                    .catch((err) => showToast(err instanceof Error ? err.message : '保存习惯失败'))
                                }}
                                className="rounded-full bg-[#047857] px-3 py-1 text-[11.5px] font-medium text-white hover:bg-[#065f46]"
                              >
                                一键记住
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  setThreads((prev) =>
                                    prev.map((th) =>
                                      th.id !== current?.id
                                        ? th
                                        : {
                                            ...th,
                                            turns: th.turns.map((t, tIdx) =>
                                              tIdx === index ? { ...t, habitSuggestionState: 'dismissed' } : t
                                            ),
                                          }
                                    )
                                  )
                                }
                                className="rounded-full px-2 py-1 text-[11.5px] text-[#52525b] hover:bg-white/80"
                              >
                                忽略
                              </button>
                            </div>
                          )}
                        </div>
                      )}

                      {turn.error && (
                        <p role="alert" className="mt-2 text-[13px] text-[#b91c1c]">
                          {turn.error}
                        </p>
                      )}

                      {turn.citations.length > 0 && (
                        <div className="citations" aria-label="原文引用">
                          {turn.citations.map((citation) => (
                            <button
                              key={`${citation.tag}-${citation.candidateId}`}
                              type="button"
                              className="citation"
                              title={formatDisplayText(citation.quote)}
                              onClick={() => void openCitation(citation, turn.jobId)}
                            >
                              {formatCandidateLabel(citation.candidateCode)} · {formatEvidenceTag(citation.tag)} ↗
                            </button>
                          ))}
                        </div>
                      )}

                      {isTurnDone && visibleContent && (
                        <div className="answer-actions">
                          <button
                            type="button"
                            className="answer-action-btn"
                            title="复制回答内容"
                            aria-label="复制回答内容"
                            onClick={() => handleCopyAnswer(copyId, visibleContent)}
                          >
                            {copiedKey === copyId ? (
                              <>
                                <Check size={13} aria-hidden />
                                <span>已复制</span>
                              </>
                            ) : (
                              <Copy size={13} aria-hidden />
                            )}
                          </button>
                        </div>
                      )}
                    </div>
                  </article>
                )
              })}
              <div ref={end} className="thread-end-sentinel" aria-hidden="true" />
            </div>
          </div>

          <div className="chat-compose">
            {showScrollToBottom && (
              <button
                ref={scrollToBottomBtnRef}
                type="button"
                className="scroll-to-bottom-btn"
                aria-label="回到底部"
                title="回到底部"
                onClick={() => {
                  shouldAutoFollowRef.current = true
                  setShowScrollToBottom(false)
                  scrollThreadToBottom('smooth')
                }}
              >
                <ArrowDown size={15} strokeWidth={1.9} aria-hidden="true" />
              </button>
            )}
            {renderComposer(false)}
          </div>
        </>
      ) : (
        <div className="agent-home-wrap">
          <div className="agent-home-center">
            <span className="agent-mark-home" aria-hidden />

            <h1 className="agent-home-heading">
              {isPersonal ? (
                '按你的规则，今天一起推进什么？'
              ) : isGeneral ? (
                '今天想处理什么工作？'
              ) : activeJobObj ? (
                <>
                  你想让我们在
                  <button
                    type="button"
                    className="codex-job-inline"
                    onClick={() => inputRef.current?.focus()}
                    title="在下方输入框键入 @ 即可切换岗位"
                  >
                    {activeJobObj.title}
                  </button>
                  中推进什么？
                </>
              ) : (
                '今天想推进哪项招聘任务？'
              )}
            </h1>

            <div className="home-starters-stack" aria-label="快捷任务建议">
              {(isPersonal ? PERSONAL_STARTERS : isGeneral ? GENERAL_STARTERS : starters)
                .filter((s) => !storeSystemRole || (s.roles as readonly string[]).includes(storeSystemRole))
                .slice(0, 4)
                .map(({ icon: Icon, label, desc, text }) => (
                <button
                  className="home-starter-row"
                  type="button"
                  key={label}
                  onClick={() => void send(text)}
                >
                  <span className="home-starter-icon" aria-hidden>
                    <Icon size={15} />
                  </span>
                  <span className="home-starter-body">
                    <span className="home-starter-title">{label}</span>
                    <span className="home-starter-desc">{desc}</span>
                  </span>
                  <ArrowUpRight size={15} className="home-starter-arrow" aria-hidden />
                </button>
              ))}
            </div>
          </div>

          <div className="agent-home-bottom">{renderComposer(true)}</div>
        </div>
      )}

      {previewImage && (
        <div
          className="composer-lightbox"
          role="dialog"
          aria-modal="true"
          aria-label={`图片预览 ${previewImage.name}`}
          onClick={() => setPreviewImage(null)}
        >
          <div className="composer-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div className="composer-lightbox-head">
              <span className="truncate text-[13px] font-medium text-[#18181b]">{previewImage.name}</span>
              <button
                type="button"
                className="composer-lightbox-close"
                aria-label="关闭预览"
                onClick={() => setPreviewImage(null)}
              >
                <X size={16} aria-hidden />
              </button>
            </div>
            <img src={previewImage.url} alt={previewImage.name} className="composer-lightbox-img" />
          </div>
        </div>
      )}
    </section>
  )
}
