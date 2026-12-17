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
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import {
  createKbDocument,
  deleteAgentMemory,
  deleteKbDocument,
  downloadAgentFileBlob,
  fetchAgentFiles,
  fetchAgentMemories,
  fetchKbDocuments,
  uploadAgentFile,
  upsertAgentMemory,
} from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'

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
 * 一级全屏视图：企业制度向量知识库（512d ONNX BGE）、智能体长期工作偏好记忆（R9 防偏见）与办公附件/导出记录。
 */
export function KnowledgeAndMemoryView({ onRequestAdminLogin }: KnowledgeAndMemoryViewProps) {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast, openCopilotWithPrompt, registerObjectUrl } = useWorkbenchStore()
  const hr = role === 'hr_admin'

  const [tab, setTab] = React.useState<'kb' | 'memories' | 'files'>('kb')
  const [expandedDocId, setExpandedDocId] = React.useState<string | null>(null)

  // KB 新增表单
  const [kbFormOpen, setKbFormOpen] = React.useState(false)
  const [kbTitle, setKbTitle] = React.useState('')
  const [kbCategory, setKbCategory] = React.useState('hr_policy')
  const [kbContent, setKbContent] = React.useState('')
  const [kbBusy, setKbBusy] = React.useState(false)
  const [kbError, setKbError] = React.useState<string | null>(null)
  const mdImportRef = React.useRef<HTMLInputElement>(null)

  // 偏好记忆表单
  const [memScope, setMemScope] = React.useState('global')
  const [memKey, setMemKey] = React.useState('')
  const [memValue, setMemValue] = React.useState('')
  const [memBusy, setMemBusy] = React.useState(false)
  const [memError, setMemError] = React.useState<string | null>(null)

  // 文件上传
  const [uploadingFile, setUploadingFile] = React.useState(false)
  const fileUploadRef = React.useRef<HTMLInputElement>(null)

  const kbQuery = useQuery({
    queryKey: ['kbDocuments', viewEpoch],
    queryFn: ({ signal }) => fetchKbDocuments({ signal, roleMode: role, viewEpoch }),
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
    if (!hr) return onRequestAdminLogin()
    if (kbTitle.trim().length < 2 || kbContent.trim().length < 10) {
      setKbError('请填写至少 2 字的标题与 10 字以上的制度正文。')
      return
    }
    setKbBusy(true)
    try {
      await createKbDocument(
        { title: kbTitle.trim(), category: kbCategory, contentText: kbContent.trim() },
        { roleMode: role, viewEpoch }
      )
      setKbTitle('')
      setKbContent('')
      setKbFormOpen(false)
      await queryClient.invalidateQueries({ queryKey: ['kbDocuments'] })
      showToast('企业制度文档已切片建立 512 维向量索引并入库')
    } catch (err) {
      setKbError(err instanceof Error ? err.message : '文档入库失败')
    } finally {
      setKbBusy(false)
    }
  }

  async function handleDeleteKb(id: string, title: string) {
    if (!hr) return onRequestAdminLogin()
    try {
      await deleteKbDocument(id, { roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['kbDocuments'] })
      showToast(`已删除知识库文档「${title}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '删除文档失败')
    }
  }

  function handleImportLocalText(file: File | undefined) {
    if (!file) return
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
  }

  async function handleSaveMemory(e: React.FormEvent) {
    e.preventDefault()
    setMemError(null)
    if (!hr) return onRequestAdminLogin()
    if (!memKey.trim() || !memValue.trim()) {
      setMemError('请填写偏好键名与具体偏好内容。')
      return
    }
    setMemBusy(true)
    try {
      await upsertAgentMemory(
        { scope: memScope.trim() || 'global', memKey: memKey.trim(), memValue: memValue.trim() },
        { roleMode: role, viewEpoch }
      )
      setMemKey('')
      setMemValue('')
      await queryClient.invalidateQueries({ queryKey: ['agentMemories'] })
      showToast('已保存智能体长期工作偏好')
    } catch (err) {
      setMemError(err instanceof Error ? err.message : '保存偏好失败')
    } finally {
      setMemBusy(false)
    }
  }

  async function handleDeleteMemory(id: string) {
    if (!hr) return onRequestAdminLogin()
    try {
      await deleteAgentMemory(id, { roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['agentMemories'] })
      showToast('已移除该条偏好记忆')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '删除偏好失败')
    }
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

  const docs = kbQuery.data ?? []
  const memories = memoriesQuery.data ?? []
  const files = filesQuery.data ?? []

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="kicker">智能体知识底座</p>
          <h1>企业知识库、偏好记忆与文件中心</h1>
          <p>
            管理本地 ONNX 512 维向量制度库、合规工作偏好记忆（严禁参与简历评分）以及 DataAgent 办公附件与导出文件。
          </p>
        </div>
        <div className="actions">
          <div className="segments" role="tablist" aria-label="知识底座子模块">
            <button
              type="button"
              role="tab"
              aria-pressed={tab === 'kb'}
              aria-selected={tab === 'kb'}
              onClick={() => setTab('kb')}
            >
              企业制度库 ({docs.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-pressed={tab === 'memories'}
              aria-selected={tab === 'memories'}
              onClick={() => setTab('memories')}
            >
              偏好记忆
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
      </header>

      {/* Tab 1: 企业制度向量知识库 */}
      {tab === 'kb' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[#5c616b]">
              ResearchAgent 问答企业规章、试用期、职级薪资带与内推奖时，将自动按语义检索下方切片。
            </span>
            <div className="actions">
              <button
                type="button"
                className="button"
                onClick={() => void kbQuery.refetch()}
              >
                <RefreshCw size={14} aria-hidden />
                <span>刷新</span>
              </button>
              {hr ? (
                <button
                  type="button"
                  className="button primary"
                  onClick={() => setKbFormOpen((v) => !v)}
                >
                  <Plus size={14} aria-hidden />
                  <span>{kbFormOpen ? '收起录入表单' : '新增制度文档'}</span>
                </button>
              ) : (
                <button type="button" className="button" onClick={onRequestAdminLogin}>
                  登录 HR 管理知识库
                </button>
              )}
            </div>
          </div>

          {kbFormOpen && hr && (
            <form onSubmit={handleCreateKb} className="panel space-y-3 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[14px] font-semibold text-[#18181b]">
                  新增企业制度文档（自动切片 + 512 维向量索引）
                </h2>
                <div>
                  <button
                    type="button"
                    className="button"
                    onClick={() => mdImportRef.current?.click()}
                  >
                    <FileUp size={14} aria-hidden />
                    <span>导入本地 .md / .txt</span>
                  </button>
                  <input
                    ref={mdImportRef}
                    type="file"
                    hidden
                    accept=".md,.txt,.markdown"
                    onChange={(e) => {
                      handleImportLocalText(e.target.files?.[0])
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

              <div className="grid gap-3 sm:grid-cols-3">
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
                  {kbBusy ? '正在切片向量化…' : '保存并建立向量索引'}
                </button>
              </div>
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
              <p className="empty">暂无企业知识库文档。</p>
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
                            <span className="tier good">{doc.chunkCount} 切片</span>
                          </div>
                          {doc.contentPreview && !isOpen && (
                            <p className="line-clamp-2 text-[12.5px] leading-relaxed text-[#5c616b]">
                              {doc.contentPreview}
                            </p>
                          )}
                          <p className="text-[11.5px] text-[#71717a]">
                            上传人：{doc.uploadedBy} · 来源：{doc.sourceName || 'admin'} · 入库时间：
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
                                `请基于企业知识库文档《${doc.title}》，提炼最关键的制度条款、适用边界和常见执行注意事项。`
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

      {/* Tab 2: 智能体长期工作偏好记忆 */}
      {tab === 'memories' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#ebebee] bg-[#fafafa] px-4 py-3 text-xs text-[#3f3f46]">
            <div className="flex items-center gap-2">
              <ShieldCheck size={15} className="shrink-0 text-[#15803d]" aria-hidden />
              <span>
                <strong>公平性保护防线已启用</strong>：长期记忆仅可保存周报模板、邮件落款、排期时段等办公协作偏好；任何性别、年龄、婚育、地域、院校歧视或明文个人隐私均会被服务端自动拦截，且永不参与候选人评分。
              </span>
            </div>
            {!hr && (
              <button type="button" className="button shrink-0" onClick={onRequestAdminLogin}>
                登录 HR 编辑偏好
              </button>
            )}
          </div>

          {hr && (
            <form onSubmit={handleSaveMemory} className="panel space-y-3 p-4">
              <h2 className="text-[14px] font-semibold text-[#18181b]">新增 / 更新工作偏好</h2>
              {memError && (
                <div role="alert" className="flex items-center gap-2 rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]">
                  <AlertTriangle size={14} aria-hidden />
                  <span>{memError}</span>
                </div>
              )}
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
                  <span>作用范围</span>
                  <input
                    type="text"
                    value={memScope}
                    onChange={(e) => setMemScope(e.target.value)}
                    placeholder="global"
                    className="rounded-lg border border-[#dcdde2] bg-white px-3 py-2 text-[13px] font-normal"
                  />
                </label>
                <label className="grid gap-1 text-xs font-medium text-[#3f3f46] sm:col-span-2">
                  <span>偏好键名（如 weekly_report_style / email_signature）</span>
                  <input
                    type="text"
                    value={memKey}
                    onChange={(e) => setMemKey(e.target.value)}
                    placeholder="例如：weekly_report_style"
                    className="rounded-lg border border-[#dcdde2] bg-white px-3 py-2 text-[13px] font-normal"
                  />
                </label>
              </div>
              <label className="grid gap-1 text-xs font-medium text-[#3f3f46]">
                <span>偏好说明</span>
                <textarea
                  rows={2}
                  value={memValue}
                  onChange={(e) => setMemValue(e.target.value)}
                  placeholder="例如：招聘周报优先用表格列出各岗位漏斗转化率，并在文末给出 3 条下周行动项。"
                  className="rounded-lg border border-[#dcdde2] bg-white p-3 text-[13px] font-normal"
                />
              </label>
              <div className="flex justify-end">
                <button type="submit" className="button primary" disabled={memBusy}>
                  {memBusy ? '正在校验保存…' : '保存偏好'}
                </button>
              </div>
            </form>
          )}

          <section className="panel" aria-label="偏好记忆列表">
            {memoriesQuery.isLoading ? (
              <p className="empty" role="status">
                正在加载长期偏好记忆…
              </p>
            ) : memories.length === 0 ? (
              <p className="empty">暂无长期工作偏好记录，HR 可在上方添加或在对话中让智能体记住常用办公偏好。</p>
            ) : (
              <ul className="stack">
                {memories.map((m) => (
                  <li key={m.id}>
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Brain size={14} className="shrink-0 text-[#5c616b]" aria-hidden />
                        <code className="rounded bg-[#f3f4f6] px-1.5 py-0.5 font-mono text-xs text-[#18181b]">
                          {m.scope}.{m.memKey}
                        </code>
                        <span className="text-[11.5px] text-[#71717a]">
                          更新于 {formatIso(m.updatedAt)} · {m.updatedBy}
                        </span>
                      </div>
                      <p className="text-[13px] text-[#3f3f46]">{m.memValue}</p>
                    </div>
                    {hr && (
                      <button
                        type="button"
                        className="button text-[#b91c1c]"
                        aria-label={`删除偏好 ${m.memKey}`}
                        onClick={() => void handleDeleteMemory(m.id)}
                      >
                        <Trash2 size={13} aria-hidden />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      {/* Tab 3: 办公附件与导出文件 */}
      {tab === 'files' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[#5c616b]">
              展示当前视角上传给 DataAgent 的 Excel / CSV / Word / PDF 文件以及智能体导出的统计报表。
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
                accept=".xlsx,.csv,.docx,.pdf,.md,.txt,.json"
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
                        <span className="tier">.{f.fileExt}</span>
                        <span className="text-xs text-[#71717a]">{formatBytes(f.sizeBytes)}</span>
                      </div>
                      <p className="text-[11.5px] text-[#71717a]">
                        句柄：{f.fileId.slice(0, 8)}… · 角色：{f.roleMode === 'hr_admin' ? 'HR 管理员' : '业务协作者'} · {formatIso(f.createdAt)}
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
