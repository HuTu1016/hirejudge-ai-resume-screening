import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  BookOpen,
  Brain,
  ChevronDown,
  ChevronUp,
  Download,
  FileSpreadsheet,
  FileUp,
  MessageSquarePlus,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react'
import {
  createKbDocument,
  deleteAgentFile,
  deleteAgentMemory,
  deleteKbDocument,
  downloadAgentFileBlob,
  fetchAgentFiles,
  fetchAgentMemories,
  fetchKbDocuments,
  searchKbDocuments,
  uploadAgentFile,
  uploadKbDocumentFile,
  upsertAgentMemory,
} from '@/api/hirejudge'
import { WORKSPACE_SCOPE_LABELS } from '@/constants/labels'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { KbSearchResponse, WorkspaceScopeId } from '@/types/hirejudge'

const CATEGORY_OPTIONS = [
  { value: 'hr_policy', label: '人事与试用期制度' },
  { value: 'compensation', label: '职级与薪酬福利' },
  { value: 'benefits', label: '福利与年假' },
  { value: 'interview_guide', label: '面试官规范手册' },
  { value: 'compliance', label: '招聘合规与公平准则' },
  { value: 'general', label: '通用办公制度' },
]

function categoryLabel(cat: string): string {
  return CATEGORY_OPTIONS.find((item) => item.value === cat)?.label ?? cat
}

function formatKbSource(sourceName: string): string {
  const s = (sourceName || '').trim()
  if (!s || s === 'admin_api' || s === 'manual') return '手动录入'
  if (s.startsWith('file:')) return `文件上传：${s.slice(5)}`
  if (s === 'builtin_handbook') return '历史预置示例'
  return s
}

function formatMatchMode(mode: string): string {
  if (mode === 'hybrid') return '语义+关键词混合命中'
  if (mode === 'keyword') return '精准关键词命中'
  return '语义向量命中'
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function formatIso(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

interface KnowledgeAndMemoryViewProps {
  onRequestAdminLogin: () => void
}

/**
 * 一级全屏视图：企业制度库、助手办公习惯与历史附件。
 */
export function KnowledgeAndMemoryView({ onRequestAdminLogin: _onRequestAdminLogin }: KnowledgeAndMemoryViewProps) {
  const queryClient = useQueryClient()
  const { role, systemRole, viewEpoch, showToast, openCopilotWithPrompt, registerObjectUrl } = useWorkbenchStore()
  const hr = role === 'hr_admin'
  const canAccessHiring = systemRole !== 'member'

  const [tab, setTab] = React.useState<'kb' | 'memories' | 'files'>('kb')
  const [scopeFilter, setScopeFilter] = React.useState<'all' | WorkspaceScopeId>('all')
  const [expandedDocId, setExpandedDocId] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (!hr && tab !== 'kb') {
      setTab('kb')
    }
  }, [hr, tab])

  // 制度文档新增表单
  const [kbFormOpen, setKbFormOpen] = React.useState(false)
  const [kbTitle, setKbTitle] = React.useState('')
  const [kbCategory, setKbCategory] = React.useState('general')
  const [kbWorkspaceScope, setKbWorkspaceScope] = React.useState<WorkspaceScopeId>('global')
  const [kbContent, setKbContent] = React.useState('')
  const [kbBusy, setKbBusy] = React.useState(false)
  const [kbError, setKbError] = React.useState<string | null>(null)
  const mdImportRef = React.useRef<HTMLInputElement>(null)

  // 办公习惯表单（只需输入自然语言，系统自动生成内部键名）
  const [memValue, setMemValue] = React.useState('')
  const [memBusy, setMemBusy] = React.useState(false)
  const [memError, setMemError] = React.useState<string | null>(null)

  // 延迟可撤销删除状态（与全局撤销 Toast 悬停暂停联动）
  const [hiddenDocIds, setHiddenDocIds] = React.useState<string[]>([])
  const [hiddenMemIds, setHiddenMemIds] = React.useState<string[]>([])
  const [hiddenFileIds, setHiddenFileIds] = React.useState<string[]>([])

  // 知识库真实混合检索试测
  const [searchInput, setSearchInput] = React.useState('')
  const [searchBusy, setSearchBusy] = React.useState(false)
  const [searchError, setSearchError] = React.useState<string | null>(null)
  const [searchResult, setSearchResult] = React.useState<KbSearchResponse | null>(null)

  // 文件上传
  const [uploadingFile, setUploadingFile] = React.useState(false)
  const fileUploadRef = React.useRef<HTMLInputElement>(null)

  const kbQuery = useQuery({
    queryKey: ['kbDocuments', scopeFilter, viewEpoch],
    queryFn: ({ signal }) =>
      fetchKbDocuments(
        { signal, roleMode: role, viewEpoch },
        scopeFilter === 'all' ? undefined : scopeFilter
      ),
  })

  const memoriesQuery = useQuery({
    queryKey: ['agentMemories', viewEpoch],
    enabled: tab === 'memories',
    queryFn: ({ signal }) => fetchAgentMemories({ signal, roleMode: role, viewEpoch }),
  })

  const filesQuery = useQuery({
    queryKey: ['agentFiles', role, viewEpoch],
    enabled: tab === 'files',
    queryFn: ({ signal }) => fetchAgentFiles({ signal, roleMode: role, viewEpoch }),
  })

  async function handleCreateKb(e: React.FormEvent) {
    e.preventDefault()
    setKbError(null)
    if (!hr) return
    if (kbTitle.trim().length < 2 || kbContent.trim().length < 10) {
      setKbError('请填写至少 2 字的标题与 10 字以上的制度正文。')
      return
    }
    setKbBusy(true)
    try {
      await createKbDocument(
        {
          title: kbTitle.trim(),
          category: kbCategory,
          workspaceId: kbWorkspaceScope,
          contentText: kbContent.trim(),
        },
        { roleMode: role, viewEpoch }
      )
      setKbTitle('')
      setKbContent('')
      setKbFormOpen(false)
      await queryClient.invalidateQueries({ queryKey: ['kbDocuments'] })
      showToast('制度文档已保存，智能助手问答时将自动引用')
    } catch (err) {
      setKbError(err instanceof Error ? err.message : '文档保存失败')
    } finally {
      setKbBusy(false)
    }
  }

  function handleDeleteKb(id: string, title: string) {
    if (!hr || hiddenDocIds.includes(id)) return
    setHiddenDocIds((prev) => [...prev, id])
    let cancelled = false
    showToast(`已移除制度文档「${title}」`, {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        void deleteKbDocument(id, { roleMode: role, viewEpoch })
          .then(() => queryClient.invalidateQueries({ queryKey: ['kbDocuments'] }))
          .catch((err) => {
            setHiddenDocIds((prev) => prev.filter((item) => item !== id))
            showToast(err instanceof Error ? err.message : '删除文档失败')
          })
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setHiddenDocIds((prev) => prev.filter((item) => item !== id))
          showToast(`已恢复制度文档「${title}」`)
        },
      },
    })
  }

  async function handleImportKbFile(file: File | undefined) {
    if (!file || !hr || kbBusy) return
    const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
    if (ext === 'md' || ext === 'markdown' || ext === 'txt') {
      const reader = new FileReader()
      reader.onload = () => {
        const text = typeof reader.result === 'string' ? reader.result : ''
        if (!kbTitle.trim()) {
          setKbTitle(file.name.replace(/\.[^.]+$/, ''))
        }
        setKbContent(text.slice(0, 60000))
        showToast(`已载入本地文件「${file.name}」，点击下方按钮即可向量化入库`)
      }
      reader.readAsText(file, 'utf-8')
      return
    }

    setKbError(null)
    setKbBusy(true)
    try {
      const created = await uploadKbDocumentFile(
        file,
        {
          title: kbTitle.trim() || undefined,
          category: kbCategory,
          workspaceId: kbWorkspaceScope,
        },
        { roleMode: role, viewEpoch }
      )
      setKbTitle('')
      setKbContent('')
      setKbFormOpen(false)
      await queryClient.invalidateQueries({ queryKey: ['kbDocuments'] })
      showToast(`已自动解析「${created.title}」并生成 ${created.chunkCount} 个结构化知识切片`)
    } catch (err) {
      setKbError(err instanceof Error ? err.message : '文档解析入库失败，请检查文件是否加密或损坏')
    } finally {
      setKbBusy(false)
    }
  }

  async function handleSaveMemory(e: React.FormEvent) {
    e.preventDefault()
    setMemError(null)
    if (!hr) return
    const cleaned = memValue.trim()
    if (cleaned.length < 4) {
      setMemError('请填写一句完整的办公习惯说明（至少 4 个字）。')
      return
    }
    const autoKey = `habit_${Date.now().toString(36)}`
    setMemBusy(true)
    try {
      await upsertAgentMemory(
        { scope: 'global', memKey: autoKey, memValue: cleaned },
        { roleMode: role, viewEpoch }
      )
      setMemValue('')
      await queryClient.invalidateQueries({ queryKey: ['agentMemories'] })
      showToast('已记住该条办公习惯偏好')
    } catch (err) {
      setMemError(err instanceof Error ? err.message : '保存偏好失败')
    } finally {
      setMemBusy(false)
    }
  }

  function handleDeleteMemory(id: string) {
    if (!hr || hiddenMemIds.includes(id)) return
    setHiddenMemIds((prev) => [...prev, id])
    let cancelled = false
    showToast('已移除该条办公习惯偏好', {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        void deleteAgentMemory(id, { roleMode: role, viewEpoch })
          .then(() => queryClient.invalidateQueries({ queryKey: ['agentMemories'] }))
          .catch((err) => {
            setHiddenMemIds((prev) => prev.filter((item) => item !== id))
            showToast(err instanceof Error ? err.message : '删除偏好失败')
          })
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setHiddenMemIds((prev) => prev.filter((item) => item !== id))
          showToast('已恢复该条办公习惯偏好')
        },
      },
    })
  }

  async function handleUploadOfficeFile(files: File[]) {
    if (!files.length || uploadingFile) return
    setUploadingFile(true)
    try {
      for (const f of files.slice(0, 3)) {
        await uploadAgentFile(f, { roleMode: role, viewEpoch })
      }
      await queryClient.invalidateQueries({ queryKey: ['agentFiles'] })
      showToast(`已上传 ${Math.min(3, files.length)} 个办公附件`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '上传办公附件失败')
    } finally {
      setUploadingFile(false)
    }
  }

  async function handleDownloadFile(fileId: string, fileName: string) {
    try {
      const blob = await downloadAgentFileBlob(fileId, { roleMode: role, viewEpoch })
      const url = URL.createObjectURL(blob)
      registerObjectUrl(url)
      const link = document.createElement('a')
      link.href = url
      link.download = fileName
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1500)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '下载文件失败')
    }
  }

  async function handleSearchKb(e: React.FormEvent) {
    e.preventDefault()
    const q = searchInput.trim()
    setSearchError(null)
    if (q.length < 2) {
      setSearchError('请输入至少 2 个字的关键词或问题再检索。')
      return
    }
    setSearchBusy(true)
    try {
      const res = await searchKbDocuments(
        q,
        { roleMode: role, viewEpoch },
        {
          workspaceId: scopeFilter === 'all' ? undefined : scopeFilter,
          topK: 5,
        }
      )
      setSearchResult(res)
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : '检索失败，请稍后重试')
    } finally {
      setSearchBusy(false)
    }
  }

  function handleDeleteFile(fileId: string, fileName: string) {
    if (!hr || hiddenFileIds.includes(fileId)) return
    setHiddenFileIds((prev) => [...prev, fileId])
    let cancelled = false
    showToast(`已移除办公文件「${fileName}」`, {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        void deleteAgentFile(fileId, { roleMode: role, viewEpoch })
          .then(() => queryClient.invalidateQueries({ queryKey: ['agentFiles'] }))
          .catch((err) => {
            setHiddenFileIds((prev) => prev.filter((item) => item !== fileId))
            showToast(err instanceof Error ? err.message : '删除办公文件失败')
          })
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setHiddenFileIds((prev) => prev.filter((item) => item !== fileId))
          showToast(`已恢复办公文件「${fileName}」`)
        },
      },
    })
  }

  const docs = (kbQuery.data ?? []).filter((d) => !hiddenDocIds.includes(d.id))
  const memories = (memoriesQuery.data ?? []).filter((m) => !hiddenMemIds.includes(m.id))
  const files = (filesQuery.data ?? []).filter((f) => !hiddenFileIds.includes(f.fileId))

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>知识库与办公习惯</h1>
          <p>
            {hr
              ? '管理全平台共享与各工作台专属的企业制度文档、助手办公习惯以及对话上传或导出的办公文件。'
              : '查阅企业规章制度与通用办公手册，在「智能工作」等工作台提问时系统将自动引用。'}
          </p>
        </div>
        {hr && (
          <div className="actions">
            <div className="segments" role="tablist" aria-label="企业制度库切换">
              <button
                type="button"
                role="tab"
                aria-pressed={tab === 'kb'}
                aria-selected={tab === 'kb'}
                onClick={() => setTab('kb')}
              >
                制度文档 ({docs.length})
              </button>
              <button
                type="button"
                role="tab"
                aria-pressed={tab === 'memories'}
                aria-selected={tab === 'memories'}
                onClick={() => setTab('memories')}
              >
                助手办公习惯
              </button>
              <button
                type="button"
                role="tab"
                aria-pressed={tab === 'files'}
                aria-selected={tab === 'files'}
                onClick={() => setTab('files')}
              >
                办公附件与导出
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Tab 1: 企业制度文档 */}
      {tab === 'kb' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="按工作台作用域筛选">
              {(
                [
                  { id: 'all', label: '全部文档' },
                  { id: 'global', label: WORKSPACE_SCOPE_LABELS.global },
                  { id: 'general', label: WORKSPACE_SCOPE_LABELS.general },
                  ...(canAccessHiring ? [{ id: 'hiring', label: WORKSPACE_SCOPE_LABELS.hiring }] : []),
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setScopeFilter(opt.id as 'all' | WorkspaceScopeId)}
                  className={`rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors ${
                    scopeFilter === opt.id
                      ? 'border-[#18181b] bg-[#18181b] text-white'
                      : 'border-[#dcdde2] bg-white text-[#52525b] hover:bg-[#f4f4f5]'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <div className="actions">
              <button
                type="button"
                className="button"
                onClick={() => void kbQuery.refetch()}
              >
                <RefreshCw size={14} aria-hidden />
                <span>刷新</span>
              </button>
              {hr && (
                <button
                  type="button"
                  className="button primary"
                  onClick={() => setKbFormOpen((v) => !v)}
                >
                  <Plus size={14} aria-hidden />
                  <span>{kbFormOpen ? '收起录入表单' : '新增制度文档'}</span>
                </button>
              )}
            </div>
          </div>

          {kbFormOpen && hr && (
            <form onSubmit={handleCreateKb} className="panel space-y-3 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[14px] font-semibold text-[#18181b]">
                  新增企业制度文档
                </h2>
                <div>
                  <button
                    type="button"
                    className="button"
                    disabled={kbBusy}
                    onClick={() => mdImportRef.current?.click()}
                  >
                    <FileUp size={14} aria-hidden />
                    <span>{kbBusy ? '正在解析入库…' : '上传 PDF / Word / PPT / WPS / MD'}</span>
                  </button>
                  <input
                    ref={mdImportRef}
                    type="file"
                    hidden
                    accept=".pdf,.docx,.doc,.pptx,.ppt,.wps,.rtf,.html,.htm,.odt,.md,.txt,.markdown"
                    onChange={(e) => {
                      void handleImportKbFile(e.target.files?.[0])
                      e.target.value = ''
                    }}
                  />
                </div>
              </div>

              {kbError && (
                <div role="alert" className="flex items-center gap-2 rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]">
                  <AlertTriangle size={14} aria-hidden />
                  <span>{kbError}</span>
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-4">
                <label className="grid gap-1 text-xs font-medium text-[#3f3f46] sm:col-span-2">
                  <span>文档标题</span>
                  <input
                    type="text"
                    value={kbTitle}
                    onChange={(e) => setKbTitle(e.target.value)}
                    placeholder="例如：2026 版研发序列职级与定薪管理办法"
                    className="rounded-lg border border-[#dcdde2] bg-white px-3 py-2 text-[13px] font-normal text-[#18181b]"
                  />
                </label>
                <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
                  <span>制度分类</span>
                  <select
                    value={kbCategory}
                    onChange={(e) => setKbCategory(e.target.value)}
                    className="rounded-lg border border-[#dcdde2] bg-white px-3 py-2 text-[13px] font-normal text-[#18181b]"
                  >
                    {CATEGORY_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
                  <span>可见工作台范围</span>
                  <select
                    value={kbWorkspaceScope}
                    onChange={(e) => setKbWorkspaceScope(e.target.value as WorkspaceScopeId)}
                    className="rounded-lg border border-[#dcdde2] bg-white px-3 py-2 text-[13px] font-normal text-[#18181b]"
                  >
                    <option value="global">{WORKSPACE_SCOPE_LABELS.global}</option>
                    <option value="general">{WORKSPACE_SCOPE_LABELS.general}</option>
                    <option value="hiring">{WORKSPACE_SCOPE_LABELS.hiring}</option>
                  </select>
                </label>
              </div>

              <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
                <span>制度正文内容</span>
                <textarea
                  rows={6}
                  value={kbContent}
                  onChange={(e) => setKbContent(e.target.value)}
                  placeholder="粘贴或导入企业规章制度全文（支持 Markdown 标题与分条列表，系统将自动切分向量）…"
                  className="rounded-lg border border-[#dcdde2] bg-white p-3 text-[13px] font-normal leading-relaxed text-[#18181b]"
                />
              </label>

              <div className="flex justify-end gap-2">
                <button type="button" className="button" onClick={() => setKbFormOpen(false)}>
                  取消
                </button>
                <button type="submit" className="button primary" disabled={kbBusy}>
                  {kbBusy ? '正在保存…' : '保存制度文档'}
                </button>
              </div>
            </form>
          )}

          {docs.length > 0 && (
            <form onSubmit={handleSearchKb} className="panel space-y-2.5 p-3.5" aria-label="知识库实时混合检索">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative min-w-[220px] flex-1">
                  <Search
                    size={14}
                    aria-hidden
                    className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#71717a]"
                  />
                  <input
                    type="text"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="输入条款号、制度问题或关键词，实时验证真实向量与关键词召回…"
                    className="w-full rounded-lg border border-[#dcdde2] bg-white py-1.5 pl-8 pr-8 text-[13px] text-[#18181b] outline-none focus:border-[#18181b]"
                  />
                  {(searchInput || searchResult) && (
                    <button
                      type="button"
                      aria-label="清空检索结果"
                      onClick={() => {
                        setSearchInput('')
                        setSearchResult(null)
                        setSearchError(null)
                      }}
                      className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-[#71717a] hover:bg-[#f4f4f5] hover:text-[#18181b]"
                    >
                      <X size={13} aria-hidden />
                    </button>
                  )}
                </div>
                <button type="submit" className="button" disabled={searchBusy}>
                  <Search size={13} aria-hidden />
                  <span>{searchBusy ? '检索中…' : '检索验证'}</span>
                </button>
              </div>
              {searchError && (
                <p role="alert" className="text-xs text-[#b91c1c]">
                  {searchError}
                </p>
              )}
              {searchResult && (
                <div className="space-y-2 border-t border-[#ebebee] pt-2.5">
                  <p className="text-xs text-[#52525b]">
                    在 {searchResult.totalDocuments} 份已入库文档中命中{' '}
                    <strong className="text-[#18181b]">{searchResult.matches.length}</strong> 条相关切片
                  </p>
                  {searchResult.matches.length === 0 ? (
                    <p className="text-xs text-[#71717a]">未匹配到相关条款，请尝试更换更具体的关键词。</p>
                  ) : (
                    <ul className="space-y-2">
                      {searchResult.matches.map((m, idx) => (
                        <li
                          key={`${m.documentId}-${m.chunkIndex}-${idx}`}
                          className="rounded-lg border border-[#e4e5e9] bg-[#fafafa] p-2.5 text-xs"
                        >
                          <div className="mb-1 flex flex-wrap items-center gap-2">
                            <strong className="text-[#18181b]">{m.title}</strong>
                            <span className="rounded-full border border-[#dcdde2] bg-white px-2 py-0.5 text-[11px] text-[#3f3f46]">
                              {formatMatchMode(m.matchMode)}
                            </span>
                            <span className="text-[11px] text-[#71717a]">
                              语义相关度 {Math.round(Math.max(0, m.similarity) * 100)}%
                            </span>
                          </div>
                          <p className="whitespace-pre-wrap leading-relaxed text-[#3f3f46]">
                            {m.excerpt}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </form>
          )}

          <section className="panel" aria-label="知识库文档列表">
            {kbQuery.isLoading ? (
              <p className="empty" role="status">
                正在加载企业制度知识库…
              </p>
            ) : kbQuery.isError ? (
              <div className="empty" role="alert">
                加载知识库失败。{' '}
                <button type="button" className="button ml-2" onClick={() => void kbQuery.refetch()}>
                  重试
                </button>
              </div>
            ) : docs.length === 0 ? (
              <div className="empty space-y-2.5">
                <p>暂无已入库的企业知识库文档。</p>
                {hr && (
                  <button
                    type="button"
                    className="button primary"
                    onClick={() => setKbFormOpen(true)}
                  >
                    <Plus size={14} aria-hidden />
                    <span>上传或录入第一份制度文档</span>
                  </button>
                )}
              </div>
            ) : (
              <ul className="stack">
                {docs.map((doc) => {
                  const isOpen = expandedDocId === doc.id
                  return (
                    <li key={doc.id} className="flex-col items-stretch gap-2">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <BookOpen size={15} className="shrink-0 text-[#5c616b]" aria-hidden />
                            <strong className="text-[14px] font-semibold text-[#18181b]">
                              {doc.title}
                            </strong>
                            <span className="tier">{categoryLabel(doc.category)}</span>
                            <span className="rounded-full border border-[#e4e5e9] bg-[#fafafa] px-2 py-0.5 text-[11px] text-[#52525b]">
                              {WORKSPACE_SCOPE_LABELS[(doc.workspaceId as WorkspaceScopeId) || 'global'] ?? '全平台共享'}
                            </span>
                          </div>
                          {doc.contentPreview && !isOpen && (
                            <p className="line-clamp-2 text-[12.5px] leading-relaxed text-[#5c616b]">
                              {doc.contentPreview}
                            </p>
                          )}
                          <p className="text-[11.5px] text-[#71717a]">
                            {doc.chunkCount} 个知识切片 · 上传人：{doc.uploadedBy} · 来源：{formatKbSource(doc.sourceName)} · 入库时间：
                            {formatIso(doc.createdAt)}
                          </p>
                        </div>

                        <div className="actions shrink-0">
                          <button
                            type="button"
                            className="button"
                            onClick={() => setExpandedDocId(isOpen ? null : doc.id)}
                          >
                            {isOpen ? (
                              <>
                                <ChevronUp size={13} aria-hidden />
                                <span>收起全文</span>
                              </>
                            ) : (
                              <>
                                <ChevronDown size={13} aria-hidden />
                                <span>查看全文</span>
                              </>
                            )}
                          </button>
                          <button
                            type="button"
                            className="button"
                            onClick={() =>
                              openCopilotWithPrompt(
                                `请直接读取平台本地企业知识库文档《${doc.title}》，提炼最关键的制度条款、适用边界和常见执行注意事项。`
                              )
                            }
                          >
                            <MessageSquarePlus size={13} aria-hidden />
                            <span>问智能体</span>
                          </button>
                          {hr && (
                            <button
                              type="button"
                              className="button text-[#b91c1c]"
                              aria-label={`删除文档 ${doc.title}`}
                              onClick={() => void handleDeleteKb(doc.id, doc.title)}
                            >
                              <Trash2 size={13} aria-hidden />
                            </button>
                          )}
                        </div>
                      </div>

                      {isOpen && (
                        <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-lg border border-[#ebebee] bg-[#fafafa] p-3.5 font-sans text-[13px] leading-[1.7] text-[#1f2328]">
                          {doc.contentText || doc.contentPreview || '（无正文预览）'}
                        </pre>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* Tab 2: 助手办公习惯 */}
      {tab === 'memories' && hr && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#ebebee] bg-[#fafafa] px-4 py-3 text-xs text-[#3f3f46]">
            <div className="flex items-center gap-2">
              <ShieldCheck size={15} className="shrink-0 text-[#15803d]" aria-hidden />
              <span>
                <strong>公平评估隔离</strong>：此处仅记录周报格式、邮件落款、排期偏好等办公习惯，永不参与候选人简历评分，也不允许写入任何歧视性条件。
              </span>
            </div>
          </div>

          <form onSubmit={handleSaveMemory} className="panel space-y-3 p-4">
            <h2 className="text-[14px] font-semibold text-[#18181b]">新增办公习惯</h2>
            {memError && (
              <div role="alert" className="flex items-center gap-2 rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]">
                <AlertTriangle size={14} aria-hidden />
                <span>{memError}</span>
              </div>
            )}
            <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
              <span>希望智能助手长期记住的习惯</span>
              <textarea
                rows={2}
                value={memValue}
                onChange={(e) => setMemValue(e.target.value)}
                placeholder="直接用自然语言描述，例如：招聘周报优先用表格列出各岗位漏斗转化率，并在文末给出 3 条下周行动建议。"
                className="rounded-lg border border-[#dcdde2] bg-white p-3 text-[13px] font-normal"
              />
            </label>
            <div className="flex justify-end">
              <button type="submit" className="button primary" disabled={memBusy}>
                {memBusy ? '正在保存…' : '记住这条习惯'}
              </button>
            </div>
          </form>

          <section className="panel" aria-label="已记住的办公习惯">
            {memoriesQuery.isLoading ? (
              <p className="empty" role="status">
                正在加载办公习惯…
              </p>
            ) : memories.length === 0 ? (
              <p className="empty">暂无已保存的办公习惯，您可以在上方写一条或在对话中告诉智能助手。</p>
            ) : (
              <ul className="stack">
                {memories.map((m) => (
                  <li key={m.id}>
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Brain size={14} className="shrink-0 text-[#5c616b]" aria-hidden />
                        <p className="text-[13.5px] font-medium text-[#18181b]">{m.memValue}</p>
                      </div>
                      <span className="block text-[11.5px] text-[#71717a]">
                        更新于 {formatIso(m.updatedAt)} · {m.updatedBy}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="button text-[#b91c1c]"
                      aria-label="删除该条办公习惯"
                      onClick={() => handleDeleteMemory(m.id)}
                    >
                      <Trash2 size={13} aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* Tab 3: 办公附件与导出文件 */}
      {tab === 'files' && hr && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[#5c616b]">
              展示对话中上传的表格与办公文档，以及智能助手为您导出的统计报表。
            </span>
            <div className="actions">
              <button type="button" className="button" onClick={() => void filesQuery.refetch()}>
                <RefreshCw size={14} aria-hidden />
                <span>刷新</span>
              </button>
              <button
                type="button"
                className="button primary"
                disabled={uploadingFile}
                onClick={() => fileUploadRef.current?.click()}
              >
                <FileUp size={14} aria-hidden />
                <span>{uploadingFile ? '上传中…' : '上传办公文档 / 表格'}</span>
              </button>
              <input
                ref={fileUploadRef}
                type="file"
                hidden
                multiple
                accept=".xlsx,.xls,.csv,.docx,.doc,.pptx,.ppt,.wps,.et,.dps,.rtf,.odt,.ods,.odp,.epub,.html,.htm,.pdf,.md,.txt,.json"
                onChange={(e) => {
                  const list = Array.from(e.target.files ?? [])
                  e.target.value = ''
                  void handleUploadOfficeFile(list)
                }}
              />
            </div>
          </div>

          <section className="panel" aria-label="办公文件列表">
            {filesQuery.isLoading ? (
              <p className="empty" role="status">
                正在加载文件记录…
              </p>
            ) : files.length === 0 ? (
              <p className="empty">当前视角暂无办公附件或导出文件记录。</p>
            ) : (
              <ul className="stack">
                {files.map((f) => (
                  <li key={f.fileId}>
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <FileSpreadsheet size={15} className="shrink-0 text-[#5c616b]" aria-hidden />
                        <strong className="truncate text-[13.5px] font-semibold text-[#18181b]">
                          {f.fileName}
                        </strong>
                        <span className="text-xs text-[#71717a]">{formatBytes(f.sizeBytes)}</span>
                      </div>
                      <p className="text-[11.5px] text-[#71717a]">
                        上传于 {formatIso(f.createdAt)}
                      </p>
                    </div>
                    <div className="actions">
                      <button
                        type="button"
                        className="button"
                        onClick={() => void handleDownloadFile(f.fileId, f.fileName)}
                      >
                        <Download size={13} aria-hidden />
                        <span>下载</span>
                      </button>
                      <button
                        type="button"
                        className="button"
                        onClick={() =>
                          openCopilotWithPrompt(
                            `请分析我已上传的文件「${f.fileName}」（fileId: ${f.fileId}），汇总关键指标、异常项与结论建议。`
                          )
                        }
                      >
                        <MessageSquarePlus size={13} aria-hidden />
                        <span>智能体分析</span>
                      </button>
                      {hr && (
                        <button
                          type="button"
                          className="button text-[#b91c1c]"
                          aria-label={`删除办公文件 ${f.fileName}`}
                          onClick={() => handleDeleteFile(f.fileId, f.fileName)}
                        >
                          <Trash2 size={13} aria-hidden />
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
