import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  Brain,
  Check,
  CheckCircle2,
  Download,
  FileText,
  FileUp,
  Layers,
  Link2,
  ListPlus,
  RefreshCw,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
  Wand2,
  X,
} from 'lucide-react'
import {
  addStudyNodeToTodo,
  answerStudyNodeDrill,
  createPersonalTodo,
  createStudyReviewCard,
  customizeStudyRoadmap,
  deleteStudyDocument,
  exportStudyMasteryNotes,
  fetchPersonalGoals,
  fetchStudyDocumentDetail,
  fetchStudyDocuments,
  fetchStudyReviewCards,
  generateStudyNodeDrills,
  gradeStudyReviewCard,
  requestStudySelectionAssist,
  submitFeynmanExplanation,
  updateStudyMasteryNotes,
  uploadStudyDocument,
} from '@/api/personal'
import { ActiveRulesPill } from '@/components/personal/ActiveRulesPill'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { StudyNodeItem, StudyReviewCardItem } from '@/types/personal'

type StudyCabinTab = 'guide' | 'feynman' | 'drills' | 'notes_review'

interface PersonalStudyViewProps {
  onManageRules: () => void
  onNavigateTodo: () => void
}

/**
 * AI 举一反三学习工坊（Markdown / PDF）：
 * 1. 零配置拖入 .md / .pdf 或直接粘贴 Markdown，自动按标题树与 PDF 页码切片 + 512 维向量入库；
 * 2. 10 秒定制化学习路线向导（速览抓框架 / 实战能上手 / 底层举一反三）；
 * 3. 左屏原文目录与页码锚点高亮 + 划词 4 动作浮窗；
 * 4. 右屏四模式举一反三互动舱（导学与跨文档联想桥 / 费曼讲给 AI 听 / 一题三变迁移 / 内化笔记 & SM-2 间隔复习）；
 * 5. 与待办严格保持松耦合：仅在手动点击「加入待办」时才推入待办并支持一键回跳。
 */
export function PersonalStudyView({ onManageRules, onNavigateTodo }: PersonalStudyViewProps) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    showToast,
    personalStudyTarget,
    clearPersonalStudyTarget,
    registerObjectUrl,
  } = useWorkbenchStore()
  const ctx = { roleMode: role, viewEpoch }

  const [activeDocId, setActiveDocId] = React.useState<string | null>(null)
  const [activeNodeId, setActiveNodeId] = React.useState<string | null>(null)
  const [cabinTab, setCabinTab] = React.useState<StudyCabinTab>('guide')
  const [highlightedSectionId, setHighlightedSectionId] = React.useState<string | null>(null)

  // 上传与粘贴 Markdown
  const [pasteMode, setPasteMode] = React.useState(false)
  const [pasteTitle, setPasteTitle] = React.useState('')
  const [pasteContent, setPasteContent] = React.useState('')
  const [uploading, setUploading] = React.useState(false)
  const [dragging, setDragging] = React.useState(false)
  const fileInputRef = React.useRef<HTMLInputElement>(null)

  // 10 秒定制路线弹窗 / 卡片
  const [customizeOpen, setCustomizeOpen] = React.useState(false)
  const [masteryTarget, setMasteryTarget] = React.useState<'overview' | 'practical' | 'transfer'>('transfer')
  const [paceMode, setPaceMode] = React.useState<'single_session' | 'multi_day'>('single_session')
  const [paceDays, setPaceDays] = React.useState(3)
  const [linkGoalId, setLinkGoalId] = React.useState('')
  const [customizing, setCustomizing] = React.useState(false)

  // 费曼复述状态
  const [feynmanText, setFeynmanText] = React.useState('')
  const [feynmanBusy, setFeynmanBusy] = React.useState(false)

  // 一题三变作答状态
  const [drillBusy, setDrillBusy] = React.useState(false)
  const [drillDrafts, setDrillDrafts] = React.useState<Record<string, string>>({})
  const [answeringDrillId, setAnsweringDrillId] = React.useState<string | null>(null)
  const [revealedRefIds, setRevealedRefIds] = React.useState<Record<string, boolean>>({})

  // 左屏划词即时动作
  const [selectionState, setSelectionState] = React.useState<{ text: string; sectionId?: string } | null>(null)
  const [selectionResult, setSelectionResult] = React.useState<{
    mode: 'analogy' | 'drill' | 'card'
    title: string
    answerMd?: string
    referenceAnswer?: string
    frontPrompt?: string
    backAnswer?: string
    quote: string
    sectionId?: string
  } | null>(null)
  const [selectionBusy, setSelectionBusy] = React.useState(false)

  // 手动「加入待办」松耦合确认弹窗
  const [todoModalNode, setTodoModalNode] = React.useState<StudyNodeItem | null>(null)
  const [todoBucket, setTodoBucket] = React.useState<'now' | 'scheduled' | 'anytime'>('now')
  const [todoDate, setTodoDate] = React.useState('')
  const [todoGoalId, setTodoGoalId] = React.useState('')
  const [addingTodo, setAddingTodo] = React.useState(false)

  // 内化笔记与全局复习模式
  const [notesDraft, setNotesDraft] = React.useState('')
  const [notesDirty, setNotesDirty] = React.useState(false)
  const [notesBusy, setNotesBusy] = React.useState(false)
  const [reviewOpen, setReviewOpen] = React.useState(false)
  const [flippedCardIds, setFlippedCardIds] = React.useState<Record<string, boolean>>({})
  const [gradingCardId, setGradingCardId] = React.useState<string | null>(null)

  const sectionRefs = React.useRef<Record<string, HTMLElement | null>>({})

  const docsQuery = useQuery({
    queryKey: ['studyDocuments', viewEpoch],
    queryFn: ({ signal }) => fetchStudyDocuments({ ...ctx, signal }),
  })

  const goalsQuery = useQuery({
    queryKey: ['personalGoals', viewEpoch],
    queryFn: ({ signal }) => fetchPersonalGoals({ ...ctx, signal }, false),
  })

  const detailQuery = useQuery({
    queryKey: ['studyDocDetail', activeDocId, viewEpoch],
    enabled: Boolean(activeDocId),
    queryFn: ({ signal }) => fetchStudyDocumentDetail(activeDocId!, { ...ctx, signal }),
  })

  const dueCardsQuery = useQuery({
    queryKey: ['studyDueReviewCards', viewEpoch],
    queryFn: ({ signal }) => fetchStudyReviewCards({ ...ctx, signal }, { dueOnly: true }),
  })

  // 响应从「今日聚焦」或「待办」回跳指定学习资料与关卡
  React.useEffect(() => {
    if (!personalStudyTarget) return
    setActiveDocId(personalStudyTarget.docId)
    if (personalStudyTarget.nodeId) {
      setActiveNodeId(personalStudyTarget.nodeId)
    }
    clearPersonalStudyTarget()
  }, [personalStudyTarget, clearPersonalStudyTarget])

  const detail = detailQuery.data ?? null
  const nodes = detail?.nodes ?? []
  const activeNode = nodes.find((n) => n.id === activeNodeId) ?? nodes[0] ?? null
  const dueCards = dueCardsQuery.data ?? []

  React.useEffect(() => {
    if (detail && !notesDirty) {
      setNotesDraft(detail.masteryNotesMd || '')
    }
  }, [detail, notesDirty])

  React.useEffect(() => {
    if (detail && detail.nodes.length > 0 && (!activeNodeId || !detail.nodes.some((n) => n.id === activeNodeId))) {
      setActiveNodeId(detail.nodes[0].id)
    }
  }, [detail, activeNodeId])

  function invalidateStudy() {
    void queryClient.invalidateQueries({ queryKey: ['studyDocuments'] })
    void queryClient.invalidateQueries({ queryKey: ['studyDocDetail'] })
    void queryClient.invalidateQueries({ queryKey: ['studyDueReviewCards'] })
    void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
  }

  function jumpToSection(sectionId: string) {
    if (!sectionId) return
    setHighlightedSectionId(sectionId)
    const el = sectionRefs.current[sectionId]
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }

  async function handleUploadFile(file: File) {
    setUploading(true)
    const fd = new FormData()
    fd.append('file', file, file.name)
    try {
      const created = await uploadStudyDocument(fd, ctx)
      invalidateStudy()
      setActiveDocId(created.id)
      setActiveNodeId(null)
      setNotesDirty(false)
      setCustomizeOpen(true)
      showToast(`已解析《${created.title}》（${created.tocSections.length} 个结构化章节），选定掌握度即可开启学习`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '解析学习资料失败')
    } finally {
      setUploading(false)
    }
  }

  async function handleSubmitPastedMarkdown(e: React.FormEvent) {
    e.preventDefault()
    if (pasteContent.trim().length < 20) {
      showToast('请粘贴至少 20 字以上的 Markdown 学习内容')
      return
    }
    setUploading(true)
    const fd = new FormData()
    fd.append('pasted_markdown', pasteContent.trim())
    if (pasteTitle.trim()) fd.append('title', pasteTitle.trim())
    try {
      const created = await uploadStudyDocument(fd, ctx)
      setPasteTitle('')
      setPasteContent('')
      setPasteMode(false)
      invalidateStudy()
      setActiveDocId(created.id)
      setActiveNodeId(null)
      setNotesDirty(false)
      setCustomizeOpen(true)
      showToast(`已导入《${created.title}》，10 秒定制你的专属学习路线`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '导入失败')
    } finally {
      setUploading(false)
    }
  }

  async function handleCustomizeRoadmap(e: React.FormEvent) {
    e.preventDefault()
    if (!activeDocId) return
    setCustomizing(true)
    try {
      const updated = await customizeStudyRoadmap(
        activeDocId,
        {
          masteryTarget,
          paceMode,
          paceDays: paceMode === 'multi_day' ? paceDays : 1,
          goalId: linkGoalId || null,
        },
        ctx
      )
      queryClient.setQueryData(['studyDocDetail', activeDocId, viewEpoch], updated)
      invalidateStudy()
      setCustomizeOpen(false)
      if (updated.nodes.length > 0) {
        setActiveNodeId(updated.nodes[0].id)
        if (updated.nodes[0].sourceSectionIds[0]) {
          jumpToSection(updated.nodes[0].sourceSectionIds[0])
        }
      }
      showToast(`已生成 ${updated.nodes.length} 关定制学习路线，随时可开始费曼复述与举一反三`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '生成学习路线失败')
    } finally {
      setCustomizing(false)
    }
  }

  async function handleFeynmanSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!activeNode || feynmanText.trim().length < 6) {
      showToast('请用至少 6 个字的大白话写出你的理解')
      return
    }
    setFeynmanBusy(true)
    try {
      const res = await submitFeynmanExplanation(activeNode.id, feynmanText.trim(), ctx)
      setFeynmanText('')
      invalidateStudy()
      if (res.attempt.anchorSectionId) {
        jumpToSection(res.attempt.anchorSectionId)
      }
      showToast(`费曼体检完成：${res.attempt.verdict}（${res.attempt.masteryScore} 分）`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '费曼检验失败')
    } finally {
      setFeynmanBusy(false)
    }
  }

  async function handleGenerateDrills(forceRefresh = false) {
    if (!activeNode) return
    setDrillBusy(true)
    try {
      await generateStudyNodeDrills(activeNode.id, forceRefresh, ctx)
      invalidateStudy()
      showToast('已生成「一题三变」举一反三迁移练习')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '生成举一反三题目失败')
    } finally {
      setDrillBusy(false)
    }
  }

  async function handleAnswerDrill(drillId: string) {
    if (!activeNode) return
    const ans = (drillDrafts[drillId] || '').trim()
    if (ans.length < 2) {
      showToast('先写下你的思考思路再提交点评')
      return
    }
    setAnsweringDrillId(drillId)
    try {
      await answerStudyNodeDrill(activeNode.id, drillId, ans, ctx)
      invalidateStudy()
      showToast('教练已完成作答点评')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '点评失败')
    } finally {
      setAnsweringDrillId(null)
    }
  }

  function handleLeftPaneMouseUp(sectionId?: string) {
    const sel = window.getSelection()?.toString().trim() ?? ''
    if (sel.length >= 4 && sel.length <= 1600) {
      setSelectionState({ text: sel, sectionId })
    } else if (sel.length === 0) {
      setSelectionState(null)
    }
  }

  async function handleSelectionAction(mode: 'analogy' | 'drill' | 'card' | 'todo') {
    if (!selectionState || !detail) return
    const { text, sectionId } = selectionState
    setSelectionState(null)

    if (mode === 'todo') {
      try {
        await createPersonalTodo(
          {
            title: `深入搞懂：${text.slice(0, 60)}`,
            notes: `摘自学习工坊《${detail.title}》：\n${text}`,
            itemType: 'idea',
            bucket: 'inbox',
            goalId: detail.goalId ?? null,
          },
          ctx
        )
        void queryClient.invalidateQueries({ queryKey: ['personalTodos'] })
        void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
        showToast('已将这段划选灵感存入待办「灵感想法池」', {
          action: { label: '去查看', onAction: onNavigateTodo },
        })
      } catch (err) {
        showToast(err instanceof Error ? err.message : '存入灵感失败')
      }
      return
    }

    setSelectionBusy(true)
    try {
      const res = await requestStudySelectionAssist(
        detail.id,
        { selectedText: text, mode, sectionId },
        ctx
      )
      setSelectionResult({
        mode,
        ...res,
        quote: text,
        sectionId,
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '划词解析失败')
    } finally {
      setSelectionBusy(false)
    }
  }

  async function handleConfirmAddNodeToTodo(e: React.FormEvent) {
    e.preventDefault()
    if (!todoModalNode) return
    setAddingTodo(true)
    try {
      await addStudyNodeToTodo(
        todoModalNode.id,
        {
          bucket: todoBucket,
          scheduledDate: todoDate || null,
          goalId: todoGoalId || null,
          energyMinutes: 25,
        },
        ctx
      )
      setTodoModalNode(null)
      invalidateStudy()
      void queryClient.invalidateQueries({ queryKey: ['personalTodos'] })
      showToast(`已将「${todoModalNode.title}」加入待办（支持点击直跳本关卡）`, {
        action: { label: '去待办看看', onAction: onNavigateTodo },
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '加入待办失败')
    } finally {
      setAddingTodo(false)
    }
  }

  async function handleSynthesizeNotes() {
    if (!detail) return
    setNotesBusy(true)
    try {
      const res = await exportStudyMasteryNotes(detail.id, ctx)
      setNotesDraft(res.masteryNotesMd)
      setNotesDirty(false)
      invalidateStudy()
      showToast('已提炼你的费曼复述、踩坑点与迁移思考生成《内化笔记.md》')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '汇总内化笔记失败')
    } finally {
      setNotesBusy(false)
    }
  }

  async function handleSaveNotes() {
    if (!detail) return
    setNotesBusy(true)
    try {
      await updateStudyMasteryNotes(detail.id, notesDraft, ctx)
      setNotesDirty(false)
      invalidateStudy()
      showToast('内化笔记已保存')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存笔记失败')
    } finally {
      setNotesBusy(false)
    }
  }

  function handleDownloadNotesMd() {
    if (!detail || !notesDraft.trim()) return
    const blob = new Blob([notesDraft], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    registerObjectUrl(url)
    const a = document.createElement('a')
    a.href = url
    a.download = `${detail.title.slice(0, 40)}-内化笔记.md`
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1500)
  }

  async function handleGradeCard(card: StudyReviewCardItem, rating: 'forgot' | 'fuzzy' | 'mastered') {
    setGradingCardId(card.id)
    try {
      const updated = await gradeStudyReviewCard(card.id, rating, ctx)
      invalidateStudy()
      showToast(`已记录复习，下次巩固安排在 ${updated.intervalDays} 天后`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '提交复习打分失败')
    } finally {
      setGradingCardId(null)
    }
  }

  const docs = docsQuery.data ?? []
  const goals = goalsQuery.data ?? []

  // =========================================================================
  // 视图 A：专题库与上传首页（未进入具体专题时）
  // =========================================================================
  if (!activeDocId) {
    return (
      <div className="mx-auto flex w-full max-w-[1140px] flex-col gap-5 px-5 py-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-[19px] font-semibold tracking-tight text-[#18181b]">
              学习工坊 · Markdown / PDF 举一反三引擎
            </h1>
            <p className="mt-1 text-[12.5px] text-[#71717a]">
              拒绝“看完总结三天忘光”：上传资料自动拆关卡，通过费曼大白话体检、一题三变迁移与跨文档联想桥真正学透。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <ActiveRulesPill scene="study" onManageRules={onManageRules} />
            {dueCards.length > 0 && (
              <button
                type="button"
                onClick={() => setReviewOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#1d4ed8] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#1e40af]"
              >
                <Layers size={13.5} aria-hidden />
                <span>今日待巩固微卡（{dueCards.length}）</span>
              </button>
            )}
          </div>
        </div>

        {/* 零配置上传 / 粘贴 Markdown 区 */}
        <section
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            const file = e.dataTransfer.files?.[0]
            if (file) void handleUploadFile(file)
          }}
          className={`rounded-2xl border-2 border-dashed p-5 transition-colors ${
            dragging ? 'border-[#18181b] bg-[#f4f4f5]' : 'border-[#d4d4d8] bg-white'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".md,.markdown,.pdf,.txt"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void handleUploadFile(f)
              e.target.value = ''
            }}
          />

          {!pasteMode ? (
            <div className="flex flex-col items-center justify-center py-4 text-center">
              <span className="inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-[#f4f4f5] text-[#18181b]">
                <FileUp size={20} aria-hidden />
              </span>
              <h2 className="mt-3 text-[14.5px] font-semibold text-[#18181b]">
                {uploading ? '正在结构化解析目录与语义切片…' : '拖入 Markdown 或 PDF 学习资料，马上开始举一反三'}
              </h2>
              <p className="mt-1 max-w-[520px] text-[12px] text-[#71717a]">
                支持 `.md`、`.pdf`（含扫描版自动 OCR）与 `.txt`，系统自动保留章节与页码锚点，无需手填繁琐分类表单。
              </p>
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-4 py-2 text-[12.5px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                >
                  <FileUp size={14} aria-hidden />
                  <span>选择 MD / PDF 文件</span>
                </button>
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => setPasteMode(true)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-[#d4d4d8] bg-white px-4 py-2 text-[12.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                >
                  <FileText size={14} aria-hidden />
                  <span>直接粘贴 Markdown 笔记</span>
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSubmitPastedMarkdown} className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-[13.5px] font-semibold text-[#18181b]">粘贴 Markdown 学习内容</span>
                <button
                  type="button"
                  onClick={() => setPasteMode(false)}
                  className="text-[12px] text-[#71717a] hover:text-[#18181b]"
                >
                  返回文件上传
                </button>
              </div>
              <input
                type="text"
                value={pasteTitle}
                onChange={(e) => setPasteTitle(e.target.value)}
                placeholder="专题标题（留空则自动读取 Markdown 第一个 # 一级标题）"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[13px] outline-none focus:border-[#18181b]"
              />
              <textarea
                rows={8}
                value={pasteContent}
                onChange={(e) => setPasteContent(e.target.value)}
                placeholder="粘贴你要吃透的技术文章、课程讲义或读书笔记（支持 # / ## / ### 标题与代码块）…"
                className="w-full rounded-xl border border-[#d4d4d8] bg-[#fafafa] p-3 font-mono text-[12.5px] outline-none focus:border-[#18181b] focus:bg-white"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setPasteMode(false)}
                  className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={uploading}
                  className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
                >
                  {uploading ? '正在解析…' : '解析并定制学习路线'}
                </button>
              </div>
            </form>
          )}
        </section>

        {/* 已上传专题库 */}
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[14.5px] font-semibold text-[#18181b]">我的学习专题（{docs.length}）</h2>
          </div>

          {docs.length === 0 ? (
            <div className="rounded-2xl border border-[#e4e5e9] bg-white p-8 text-center text-[12.5px] text-[#71717a]">
              还没有学习专题，把一份你想吃透的 Markdown 或 PDF 拖到上方即可开启。
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {docs.map((doc) => {
                const pct = doc.totalNodes > 0 ? Math.round((doc.masteredNodes * 100) / doc.totalNodes) : 0
                return (
                  <article
                    key={doc.id}
                    className="group flex flex-col justify-between rounded-2xl border border-[#e4e5e9] bg-white p-4 transition-colors hover:border-[#a1a1aa]"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setActiveDocId(doc.id)
                            setActiveNodeId(null)
                            setNotesDirty(false)
                          }}
                          className="text-left text-[14px] font-semibold text-[#18181b] hover:underline"
                        >
                          {doc.title}
                        </button>
                        <span className="shrink-0 rounded-md bg-[#eff6ff] px-1.5 py-0.5 text-[10.5px] font-semibold uppercase text-[#1d4ed8]">
                          {doc.fileType}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-2 text-[12px] leading-relaxed text-[#52525b]">
                        {doc.summaryBrief || `预计研学 ${doc.estimatedMinutes} 分钟`}
                      </p>
                      <div className="mt-3 flex items-center justify-between text-[11.5px] text-[#71717a]">
                        <span>
                          {doc.totalNodes > 0
                            ? `进度 ${doc.masteredNodes}/${doc.totalNodes} 关（${pct}%）`
                            : '待 10 秒定制路线'}
                        </span>
                        {(doc.dueCards ?? 0) > 0 && (
                          <span className="font-medium text-[#1d4ed8]">{doc.dueCards} 卡待巩固</span>
                        )}
                      </div>
                      {doc.totalNodes > 0 && (
                        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#e4e5e9]">
                          <div className="h-full rounded-full bg-[#18181b]" style={{ width: `${pct}%` }} />
                        </div>
                      )}
                    </div>

                    <div className="mt-4 flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setActiveDocId(doc.id)
                          setActiveNodeId(null)
                          setNotesDirty(false)
                        }}
                        className="rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
                      >
                        {doc.totalNodes > 0 ? '继续举一反三' : '定制路线开练'}
                      </button>
                      <button
                        type="button"
                        aria-label={`删除专题：${doc.title}`}
                        onClick={() => {
                          void deleteStudyDocument(doc.id, ctx).then(() => {
                            invalidateStudy()
                            showToast(`已移除专题《${doc.title}》`)
                          })
                        }}
                        className="rounded-full p-1.5 text-[#a1a1aa] hover:bg-[#fef2f2] hover:text-[#dc2626]"
                      >
                        <Trash2 size={14} aria-hidden />
                      </button>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </section>

        {/* 全局间隔复习翻卡弹窗 */}
        <Dialog open={reviewOpen} onOpenChange={setReviewOpen}>
          <DialogContent className="max-w-[min(92vw,560px)]">
            <DialogHeader>
              <DialogTitle>今日待巩固微卡（{dueCards.length} 张）</DialogTitle>
              <DialogDescription>先在脑中主动回忆 5 秒再翻开规律，诚实自评后会按间隔重复自动安排下次巩固。</DialogDescription>
            </DialogHeader>
            {dueCards.length === 0 ? (
              <div className="py-8 text-center text-[13px] text-[#047857]">今日待复习微卡已全部巩固完成！</div>
            ) : (
              <div className="max-h-[420px] space-y-3 overflow-y-auto">
                {dueCards.map((card) => {
                  const flipped = Boolean(flippedCardIds[card.id])
                  return (
                    <div key={card.id} className="rounded-2xl border border-[#e4e5e9] bg-[#fafafa] p-4">
                      <div className="mb-1.5 text-[11px] text-[#71717a]">
                        来源：《{card.documentTitle || '学习专题'}》 · 已复习 {card.reviewCount} 次
                      </div>
                      <div className="text-[13.5px] font-semibold leading-relaxed text-[#18181b]">
                        {card.frontPrompt}
                      </div>
                      {!flipped ? (
                        <button
                          type="button"
                          onClick={() => setFlippedCardIds((prev) => ({ ...prev, [card.id]: true }))}
                          className="mt-3 rounded-full border border-[#18181b] bg-white px-3.5 py-1 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                        >
                          已想过，查看核心规律
                        </button>
                      ) : (
                        <div className="mt-3 space-y-3 border-t border-[#e4e5e9] pt-3">
                          <div className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-[#3f3f46]">
                            {card.backAnswer}
                          </div>
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              disabled={gradingCardId === card.id}
                              onClick={() => void handleGradeCard(card, 'forgot')}
                              className="rounded-full border border-[#fecaca] bg-[#fef2f2] px-3 py-1 text-[11.5px] font-medium text-[#b91c1c]"
                            >
                              忘了（明天再练）
                            </button>
                            <button
                              type="button"
                              disabled={gradingCardId === card.id}
                              onClick={() => void handleGradeCard(card, 'fuzzy')}
                              className="rounded-full border border-[#fde68a] bg-[#fffbeb] px-3 py-1 text-[11.5px] font-medium text-[#b45309]"
                            >
                              有点模糊
                            </button>
                            <button
                              type="button"
                              disabled={gradingCardId === card.id}
                              onClick={() => void handleGradeCard(card, 'mastered')}
                              className="rounded-full bg-[#047857] px-3 py-1 text-[11.5px] font-medium text-white"
                            >
                              彻底掌握
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </DialogContent>
        </Dialog>
      </div>
    )
  }

  // =========================================================================
  // 视图 B：双屏沉浸式「原文锚定 + 举一反三互动舱」
  // =========================================================================
  return (
    <div className="flex h-full min-h-0 flex-col bg-[#fafafa]">
      {/* 顶栏 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e4e5e9] bg-white px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setActiveDocId(null)
              setSelectionState(null)
              setSelectionResult(null)
            }}
            className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] px-2.5 py-1 text-[12px] font-medium text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]"
          >
            <ArrowLeft size={13} aria-hidden />
            <span>专题库</span>
          </button>
          <h1 className="truncate text-[14.5px] font-semibold text-[#18181b]">
            {detail?.title ?? '正在载入学习资料…'}
          </h1>
          {detail && (
            <span className="shrink-0 rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[11px] text-[#52525b]">
              {detail.masteryTarget === 'overview'
                ? '速览框架'
                : detail.masteryTarget === 'transfer'
                  ? '深度举一反三'
                  : '实战上手'}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ActiveRulesPill scene="study" onManageRules={onManageRules} />
          <button
            type="button"
            onClick={() => setCustomizeOpen(true)}
            className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-white px-3 py-1 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
          >
            <Wand2 size={12.5} aria-hidden />
            <span>{nodes.length > 0 ? '重新定制路线' : '10 秒定制路线'}</span>
          </button>
        </div>
      </div>

      {/* 双屏主体 */}
      <div className="grid min-h-0 flex-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]">
        {/* 左屏：结构化原文 + 目录锚定 + 划词 4 动作 */}
        <section
          aria-label="学习资料原文与目录"
          className="flex min-h-0 flex-col border-r border-[#e4e5e9] bg-white"
        >
          {/* 目录锚点条 */}
          {detail && detail.tocSections.length > 1 && (
            <div className="flex items-center gap-1.5 overflow-x-auto border-b border-[#f0f1f3] px-4 py-2">
              {detail.tocSections.map((sec) => {
                const active = highlightedSectionId === sec.sectionId
                return (
                  <button
                    key={sec.sectionId}
                    type="button"
                    onClick={() => jumpToSection(sec.sectionId)}
                    className={`shrink-0 rounded-full px-2.5 py-1 text-[11.5px] transition-colors ${
                      active
                        ? 'bg-[#18181b] font-medium text-white'
                        : 'bg-[#f4f4f5] text-[#52525b] hover:bg-[#e4e5e9]'
                    }`}
                  >
                    {sec.heading.slice(0, 22)}
                  </button>
                )
              })}
            </div>
          )}

          {/* 划词即时工具条 */}
          {selectionState && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#d1fae5] bg-[#ecfdf5] px-4 py-2 text-[12px]">
              <span className="max-w-[200px] truncate text-[#065f46]">
                已划选：“{selectionState.text}”
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void handleSelectionAction('analogy')}
                  className="rounded-full bg-[#18181b] px-2.5 py-1 text-[11px] font-medium text-white"
                >
                  生活类比讲透
                </button>
                <button
                  type="button"
                  onClick={() => void handleSelectionAction('drill')}
                  className="rounded-full border border-[#047857] bg-white px-2.5 py-1 text-[11px] font-medium text-[#047857]"
                >
                  出 1 道迁移题
                </button>
                <button
                  type="button"
                  onClick={() => void handleSelectionAction('card')}
                  className="rounded-full border border-[#d4d4d8] bg-white px-2.5 py-1 text-[11px] font-medium text-[#18181b]"
                >
                  生成复习卡
                </button>
                <button
                  type="button"
                  onClick={() => void handleSelectionAction('todo')}
                  className="rounded-full border border-[#d4d4d8] bg-white px-2.5 py-1 text-[11px] font-medium text-[#18181b]"
                >
                  记为灵感
                </button>
                <button
                  type="button"
                  aria-label="关闭划词工具条"
                  onClick={() => setSelectionState(null)}
                  className="p-0.5 text-[#52525b]"
                >
                  <X size={13} aria-hidden />
                </button>
              </div>
            </div>
          )}

          {/* 划词即时解析结果卡 */}
          {(selectionBusy || selectionResult) && (
            <div className="border-b border-[#e4e5e9] bg-[#fafafa] px-4 py-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[12.5px] font-semibold text-[#18181b]">
                  {selectionBusy ? '正在结合你的规则解析划选片段…' : selectionResult?.title}
                </span>
                <button
                  type="button"
                  onClick={() => setSelectionResult(null)}
                  className="text-[11.5px] text-[#71717a] hover:text-[#18181b]"
                >
                  收起
                </button>
              </div>
              {selectionResult && !selectionBusy && (
                <div className="mt-2 space-y-2 text-[12.5px] leading-relaxed text-[#3f3f46]">
                  {selectionResult.answerMd && (
                    <div className="whitespace-pre-wrap">{selectionResult.answerMd}</div>
                  )}
                  {selectionResult.frontPrompt && (
                    <div className="rounded-xl border border-[#e4e5e9] bg-white p-2.5">
                      <div className="font-medium text-[#18181b]">问：{selectionResult.frontPrompt}</div>
                      <div className="mt-1 text-[#52525b]">规律：{selectionResult.backAnswer}</div>
                      <button
                        type="button"
                        onClick={() => {
                          if (!detail) return
                          void createStudyReviewCard(
                            {
                              documentId: detail.id,
                              nodeId: activeNode?.id ?? null,
                              cardType: 'concept',
                              frontPrompt: selectionResult.frontPrompt!,
                              backAnswer: selectionResult.backAnswer || selectionResult.quote,
                              sourceQuote: selectionResult.quote,
                              sourceSectionId: selectionResult.sectionId || '',
                            },
                            ctx
                          ).then(() => {
                            invalidateStudy()
                            setSelectionResult(null)
                            showToast('已加入学习工坊间隔复习队列')
                          })
                        }}
                        className="mt-2 rounded-full bg-[#18181b] px-3 py-1 text-[11px] font-medium text-white"
                      >
                        存入复习微卡
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 原文段落滚动区 */}
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
            {detail?.tocSections.map((sec) => {
              const isHighlighted = highlightedSectionId === sec.sectionId
              return (
                <article
                  key={sec.sectionId}
                  ref={(el) => {
                    sectionRefs.current[sec.sectionId] = el
                  }}
                  onMouseUp={() => handleLeftPaneMouseUp(sec.sectionId)}
                  className={`rounded-2xl border p-4 transition-all ${
                    isHighlighted
                      ? 'border-[#10b981] bg-[#ecfdf5]/35 shadow-sm'
                      : 'border-[#f0f1f3] bg-white'
                  }`}
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="text-[14px] font-semibold text-[#18181b]">{sec.heading}</h2>
                    <span className="shrink-0 rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] text-[#71717a]">
                      {sec.pageStart === sec.pageEnd ? `第 ${sec.pageStart} 页` : `第 ${sec.pageStart}-${sec.pageEnd} 页`}
                    </span>
                  </div>
                  <div className="whitespace-pre-wrap text-[13px] leading-7 text-[#27272a]">
                    {sec.content}
                  </div>
                </article>
              )
            })}
          </div>
        </section>

        {/* 右屏：学习路线关卡 + 四模式举一反三互动舱 */}
        <section aria-label="举一反三互动舱" className="flex min-h-0 flex-col bg-[#fafafa]">
          {nodes.length === 0 ? (
            <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
              <Sparkles size={26} className="text-[#047857]" aria-hidden />
              <h2 className="mt-3 text-[15.5px] font-semibold text-[#18181b]">
                先花 10 秒定制你的学习路线
              </h2>
              <p className="mt-1 max-w-[400px] text-[12.5px] text-[#71717a]">
                告诉我你想学到什么程度，AI 会结合你的 ME.md 规则把这份资料拆成 3~6 个循序渐进的举一反三关卡。
              </p>
              <button
                type="button"
                onClick={() => setCustomizeOpen(true)}
                className="mt-4 rounded-full bg-[#18181b] px-5 py-2 text-[13px] font-medium text-white hover:bg-[#27272a]"
              >
                开始定制学习路线
              </button>
            </div>
          ) : (
            <>
              {/* 关卡切换条 + 松耦合「加入待办」 */}
              <div className="border-b border-[#e4e5e9] bg-white px-4 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
                    {nodes.map((n) => {
                      const active = activeNode?.id === n.id
                      return (
                        <button
                          key={n.id}
                          type="button"
                          onClick={() => {
                            setActiveNodeId(n.id)
                            if (n.sourceSectionIds[0]) jumpToSection(n.sourceSectionIds[0])
                          }}
                          className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-[12px] font-medium transition-colors ${
                            active
                              ? 'bg-[#18181b] text-white'
                              : 'border border-[#e4e5e9] bg-white text-[#52525b] hover:bg-[#f4f4f5]'
                          }`}
                        >
                          {n.status === 'mastered' ? (
                            <CheckCircle2 size={12.5} className={active ? 'text-[#34d399]' : 'text-[#047857]'} aria-hidden />
                          ) : (
                            <span className="text-[11px] opacity-75">{n.orderIndex + 1}</span>
                          )}
                          <span className="max-w-[140px] truncate">{n.title}</span>
                        </button>
                      )
                    })}
                  </div>

                  {activeNode && (
                    <button
                      type="button"
                      onClick={() => {
                        setTodoModalNode(activeNode)
                        setTodoBucket('now')
                        setTodoDate('')
                        setTodoGoalId(detail?.goalId ?? '')
                      }}
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-3 py-1 text-[11.5px] font-medium transition-colors ${
                        activeNode.linkedTodoId
                          ? 'border border-[#d1fae5] bg-[#ecfdf5] text-[#047857]'
                          : 'border border-[#d4d4d8] bg-white text-[#18181b] hover:bg-[#f4f4f5]'
                      }`}
                    >
                      {activeNode.linkedTodoId ? (
                        <>
                          <Check size={12} aria-hidden />
                          <span>已加待办</span>
                        </>
                      ) : (
                        <>
                          <ListPlus size={12.5} aria-hidden />
                          <span>加入待办</span>
                        </>
                      )}
                    </button>
                  )}
                </div>

                {/* 四模式 Tab */}
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {[
                    { id: 'guide' as const, label: '导学与联想' },
                    { id: 'feynman' as const, label: '费曼讲给 AI 听' },
                    { id: 'drills' as const, label: '一题三变 · 举一反三' },
                    { id: 'notes_review' as const, label: `内化笔记 & 复习 (${detail?.reviewCards.length ?? 0})` },
                  ].map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setCabinTab(t.id)}
                      className={`rounded-lg px-2.5 py-1 text-[12px] font-medium transition-colors ${
                        cabinTab === t.id
                          ? 'bg-[#f4f4f5] text-[#18181b]'
                          : 'text-[#71717a] hover:text-[#18181b]'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* 右屏模式内容区 */}
              <div className="min-h-0 flex-1 overflow-y-auto p-4">
                {activeNode && cabinTab === 'guide' && (
                  <div className="space-y-4">
                    <div className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-[15px] font-semibold text-[#18181b]">
                          第 {activeNode.orderIndex + 1} 关 · {activeNode.title}
                        </h3>
                        <span className="rounded-md bg-[#f4f4f5] px-2 py-0.5 text-[11px] text-[#52525b]">
                          第 {activeNode.dayIndex} 天 · {activeNode.sourcePageHint || '原文'}
                        </span>
                      </div>
                      <div className="mt-3 space-y-2.5 text-[13px] leading-relaxed text-[#3f3f46]">
                        <div>
                          <div className="text-[11.5px] font-semibold text-[#71717a]">核心机制导引</div>
                          <p className="mt-0.5">{activeNode.keyConcept}</p>
                        </div>
                        <div>
                          <div className="text-[11.5px] font-semibold text-[#71717a]">通关标准</div>
                          <p className="mt-0.5">{activeNode.learningObjective}</p>
                        </div>
                      </div>

                      {activeNode.sourceSectionIds.length > 0 && (
                        <div className="mt-3 flex flex-wrap items-center gap-1.5">
                          <span className="text-[11.5px] text-[#71717a]">定位左屏原文：</span>
                          {activeNode.sourceSectionIds.map((sid) => {
                            const sec = detail?.tocSections.find((s) => s.sectionId === sid)
                            return (
                              <button
                                key={sid}
                                type="button"
                                onClick={() => jumpToSection(sid)}
                                className="rounded-full border border-[#d1fae5] bg-[#ecfdf5] px-2.5 py-0.5 text-[11.5px] font-medium text-[#047857] hover:bg-[#d1fae5]"
                              >
                                {sec ? sec.heading.slice(0, 18) : sid} ↗
                              </button>
                            )
                          })}
                        </div>
                      )}

                      <div className="mt-4 flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => setCabinTab('feynman')}
                          className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
                        >
                          先做费曼大白话复述
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setCabinTab('drills')
                            if (activeNode.transferDrills.length === 0) {
                              void handleGenerateDrills(false)
                            }
                          }}
                          className="rounded-full border border-[#d4d4d8] bg-white px-4 py-1.5 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                        >
                          直接挑战一题三变
                        </button>
                      </div>
                    </div>

                    {/* 跨文档联想桥 */}
                    <div className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
                      <div className="flex items-center gap-1.5 text-[13.5px] font-semibold text-[#18181b]">
                        <Link2 size={15} className="text-[#1d4ed8]" aria-hidden />
                        <span>跨文档联想桥（打通你的历史学习资料）</span>
                      </div>
                      {activeNode.crossDocLinks.length === 0 ? (
                        <p className="mt-2 text-[12px] text-[#71717a]">
                          当你上传第 2 份及以上学习资料后，系统会自动通过 512 维语义向量在此高亮底层原理相通的历史知识点。
                        </p>
                      ) : (
                        <div className="mt-2.5 space-y-2">
                          {activeNode.crossDocLinks.map((bridge, idx) => (
                            <div key={`${bridge.docId}-${idx}`} className="rounded-xl border border-[#eff6ff] bg-[#f8fafc] p-3">
                              <div className="flex items-center justify-between gap-2 text-[12px]">
                                <button
                                  type="button"
                                  onClick={() => setActiveDocId(bridge.docId)}
                                  className="font-semibold text-[#1d4ed8] hover:underline"
                                >
                                  《{bridge.docTitle}》 · {bridge.heading}
                                </button>
                                <span className="text-[11px] text-[#71717a]">
                                  语义关联 {Math.round(bridge.similarity * 100)}%
                                </span>
                              </div>
                              <p className="mt-1 line-clamp-2 text-[12px] text-[#52525b]">{bridge.excerpt}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {activeNode && cabinTab === 'feynman' && (
                  <div className="space-y-4">
                    <form onSubmit={handleFeynmanSubmit} className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
                      <div className="flex items-center gap-1.5 text-[14px] font-semibold text-[#18181b]">
                        <Brain size={15} className="text-[#047857]" aria-hidden />
                        <span>费曼检验：用自己的大白话讲给 AI 听</span>
                      </div>
                      <p className="mt-1 text-[12px] text-[#71717a]">
                        假装对面坐着一位刚入行的朋友，尽量少背原文术语，把「{activeNode.title}」解决了什么问题、怎么运作的讲清楚。
                      </p>
                      <textarea
                        rows={5}
                        value={feynmanText}
                        onChange={(e) => setFeynmanText(e.target.value)}
                        placeholder="写下你的大白话复述（AI 会精准揪出偷用的黑话与逻辑跳跃，并指回原文补漏）…"
                        className="mt-3 w-full rounded-xl border border-[#d4d4d8] bg-[#fafafa] p-3 text-[13px] outline-none focus:border-[#18181b] focus:bg-white"
                      />
                      <div className="mt-2.5 flex justify-end">
                        <button
                          type="submit"
                          disabled={feynmanBusy}
                          className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                        >
                          {feynmanBusy ? '正在严格体检…' : '提交费曼复述'}
                        </button>
                      </div>
                    </form>

                    {/* 历次费曼体检结果 */}
                    {activeNode.feynmanAttempts.slice().reverse().map((att) => (
                      <article key={att.id} className="rounded-2xl border border-[#e4e5e9] bg-white p-4 space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[13.5px] font-semibold text-[#18181b]">
                            体检结论：{att.verdict}（{att.masteryScore} 分）
                          </span>
                          {att.anchorSectionId && (
                            <button
                              type="button"
                              onClick={() => jumpToSection(att.anchorSectionId!)}
                              className="text-[11.5px] font-medium text-[#047857] hover:underline"
                            >
                              回左屏原文补漏 ↗
                            </button>
                          )}
                        </div>
                        <div className="rounded-xl bg-[#fafafa] px-3 py-2 text-[12px] text-[#52525b]">
                          你的复述：{att.explanation}
                        </div>
                        {att.strengths.length > 0 && (
                          <div className="text-[12.5px] text-[#065f46]">
                            <strong>讲透的地方：</strong>
                            {att.strengths.join('；')}
                          </div>
                        )}
                        {att.jargonFlags.length > 0 && (
                          <div className="rounded-xl bg-[#fffbeb] px-3 py-2 text-[12px] text-[#b45309]">
                            <strong>黑话依赖提示：</strong>
                            {att.jargonFlags.join('；')}
                          </div>
                        )}
                        {att.logicGaps.length > 0 && (
                          <div className="rounded-xl bg-[#fef2f2] px-3 py-2 text-[12px] text-[#b91c1c]">
                            <strong>逻辑盲区：</strong>
                            {att.logicGaps.join('；')}
                          </div>
                        )}
                        {att.analogyBoost && (
                          <div className="text-[12.5px] text-[#3f3f46]">
                            <strong>通俗类比加固：</strong>
                            {att.analogyBoost}
                          </div>
                        )}
                        {att.guidingQuestion && (
                          <div className="text-[12.5px] font-medium text-[#18181b]">
                            追问思考：{att.guidingQuestion}
                          </div>
                        )}
                        {att.suggestedCard && detail && (
                          <button
                            type="button"
                            onClick={() => {
                              void createStudyReviewCard(
                                {
                                  documentId: detail.id,
                                  nodeId: activeNode.id,
                                  cardType: 'feynman_gap',
                                  frontPrompt: att.suggestedCard!.front,
                                  backAnswer: att.suggestedCard!.back,
                                  sourceSectionId: att.anchorSectionId || '',
                                },
                                ctx
                              ).then(() => {
                                invalidateStudy()
                                showToast('已将该费曼盲区转为间隔复习微卡')
                              })
                            }}
                            className="rounded-full border border-[#d4d4d8] px-3 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                          >
                            把这条盲区存入复习微卡
                          </button>
                        )}
                      </article>
                    ))}
                  </div>
                )}

                {activeNode && cabinTab === 'drills' && (
                  <div className="space-y-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <h3 className="text-[14px] font-semibold text-[#18181b]">一题三变 · 举一反三迁移工坊</h3>
                        <p className="text-[12px] text-[#71717a]">
                          换场景迁移 → 反转前提找反例 → 跨知识联想桥，逼出真正的底层迁移力。
                        </p>
                      </div>
                      <button
                        type="button"
                        disabled={drillBusy}
                        onClick={() => void handleGenerateDrills(activeNode.transferDrills.length > 0)}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                      >
                        <RefreshCw size={12.5} className={drillBusy ? 'animate-spin' : ''} aria-hidden />
                        <span>{activeNode.transferDrills.length > 0 ? '换一批三连击' : '生成一题三变'}</span>
                      </button>
                    </div>

                    {activeNode.transferDrills.length === 0 ? (
                      <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-8 text-center text-[12.5px] text-[#71717a]">
                        点击右上角「生成一题三变」，AI 会结合你的 ME.md 规则与历史资料出 3 道递进迁移思考题。
                      </div>
                    ) : (
                      activeNode.transferDrills.map((d) => {
                        const revealed = Boolean(revealedRefIds[d.id] || d.feedback)
                        return (
                          <article key={d.id} className="rounded-2xl border border-[#e4e5e9] bg-white p-4 space-y-2.5">
                            <div className="flex items-center justify-between gap-2">
                              <span className="rounded-md bg-[#eff6ff] px-2 py-0.5 text-[11.5px] font-semibold text-[#1d4ed8]">
                                {d.kindLabel}
                              </span>
                              {d.score !== null && (
                                <span className="text-[12px] font-semibold text-[#047857]">教练评分 {d.score}</span>
                              )}
                            </div>
                            <p className="text-[13.5px] font-medium leading-relaxed text-[#18181b]">{d.question}</p>
                            {d.hint && (
                              <p className="text-[12px] text-[#71717a]">思考抓手：{d.hint}</p>
                            )}
                            <textarea
                              rows={3}
                              value={drillDrafts[d.id] ?? d.userAnswer ?? ''}
                              onChange={(e) => setDrillDrafts((prev) => ({ ...prev, [d.id]: e.target.value }))}
                              placeholder="写下你的迁移解法或反例分析（提交后揭晓参考拆解并获得教练犀利点评）…"
                              className="w-full rounded-xl border border-[#d4d4d8] bg-[#fafafa] p-2.5 text-[12.5px] outline-none focus:border-[#18181b] focus:bg-white"
                            />
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => setRevealedRefIds((prev) => ({ ...prev, [d.id]: !prev[d.id] }))}
                                className="text-[11.5px] text-[#71717a] hover:text-[#18181b]"
                              >
                                {revealed ? '隐藏参考要点' : '直接看参考拆解'}
                              </button>
                              <button
                                type="button"
                                disabled={answeringDrillId === d.id}
                                onClick={() => void handleAnswerDrill(d.id)}
                                className="rounded-full bg-[#18181b] px-3.5 py-1 text-[12px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
                              >
                                {answeringDrillId === d.id ? '点评中…' : '提交作答获取点评'}
                              </button>
                            </div>
                            {d.feedback && (
                              <div className="rounded-xl border border-[#d1fae5] bg-[#ecfdf5]/60 p-3 text-[12.5px] leading-relaxed text-[#065f46]">
                                <strong>教练点评：</strong>
                                {d.feedback}
                              </div>
                            )}
                            {revealed && d.referenceAnswer && (
                              <div className="rounded-xl bg-[#fafafa] p-3 text-[12px] leading-relaxed text-[#3f3f46]">
                                <strong>参考拆解要点：</strong>
                                {d.referenceAnswer}
                              </div>
                            )}
                          </article>
                        )
                      })
                    )}
                  </div>
                )}

                {detail && cabinTab === 'notes_review' && (
                  <div className="space-y-4">
                    {/* 内化笔记 */}
                    <div className="rounded-2xl border border-[#e4e5e9] bg-white p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-[14px] font-semibold text-[#18181b]">《我的内化笔记.md》</h3>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={notesBusy}
                            onClick={() => void handleSynthesizeNotes()}
                            className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] px-3 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                          >
                            <Sparkles size={12} aria-hidden />
                            <span>自动提炼汇总</span>
                          </button>
                          <button
                            type="button"
                            disabled={notesBusy}
                            onClick={() => void handleSaveNotes()}
                            className="inline-flex items-center gap-1 rounded-full bg-[#18181b] px-3 py-1 text-[11.5px] font-medium text-white"
                          >
                            <Save size={12} aria-hidden />
                            <span>保存</span>
                          </button>
                          <button
                            type="button"
                            disabled={!notesDraft.trim()}
                            onClick={handleDownloadNotesMd}
                            className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] px-3 py-1 text-[11.5px] text-[#52525b] hover:bg-[#f4f4f5] disabled:opacity-40"
                          >
                            <Download size={12} aria-hidden />
                            <span>下载 .md</span>
                          </button>
                        </div>
                      </div>
                      <textarea
                        rows={9}
                        value={notesDraft}
                        onChange={(e) => {
                          setNotesDraft(e.target.value)
                          setNotesDirty(true)
                        }}
                        placeholder="点击「自动提炼汇总」，系统会把你在本专题的大白话复述、暴露过的盲区与举一反三实战思考沉淀成一份精炼的个人内化笔记…"
                        className="w-full rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-3 font-mono text-[12px] leading-relaxed outline-none focus:border-[#18181b] focus:bg-white"
                      />
                    </div>

                    {/* 本专题间隔复习微卡 */}
                    <div className="rounded-2xl border border-[#e4e5e9] bg-white p-4 space-y-2.5">
                      <h3 className="text-[14px] font-semibold text-[#18181b]">
                        本专题间隔复习微卡（{detail.reviewCards.length}）
                      </h3>
                      {detail.reviewCards.length === 0 ? (
                        <p className="text-[12px] text-[#71717a]">
                          在左屏划选原文点「生成复习卡」，或把费曼盲区存入，这里就会自动按 1→3→7→15 天节奏帮你巩固。
                        </p>
                      ) : (
                        detail.reviewCards.map((c) => {
                          const flipped = Boolean(flippedCardIds[c.id])
                          return (
                            <div key={c.id} className="rounded-xl border border-[#f0f1f3] bg-[#fafafa] p-3">
                              <div className="flex items-center justify-between gap-2 text-[11px] text-[#71717a]">
                                <span>{c.isDue ? '待巩固' : `间隔 ${c.intervalDays} 天`}</span>
                                <button
                                  type="button"
                                  onClick={() => setFlippedCardIds((prev) => ({ ...prev, [c.id]: !prev[c.id] }))}
                                  className="inline-flex items-center gap-1 text-[#18181b] hover:underline"
                                >
                                  <RotateCcw size={11} aria-hidden />
                                  <span>{flipped ? '收起答案' : '翻转看规律'}</span>
                                </button>
                              </div>
                              <div className="mt-1 text-[13px] font-medium text-[#18181b]">{c.frontPrompt}</div>
                              {flipped && (
                                <div className="mt-2 space-y-2 border-t border-[#e4e5e9] pt-2">
                                  <div className="whitespace-pre-wrap text-[12px] text-[#3f3f46]">{c.backAnswer}</div>
                                  <div className="flex flex-wrap gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => void handleGradeCard(c, 'forgot')}
                                      className="rounded-full bg-[#fef2f2] px-2.5 py-0.5 text-[11px] text-[#b91c1c]"
                                    >
                                      忘了
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void handleGradeCard(c, 'fuzzy')}
                                      className="rounded-full bg-[#fffbeb] px-2.5 py-0.5 text-[11px] text-[#b45309]"
                                    >
                                      模糊
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void handleGradeCard(c, 'mastered')}
                                      className="rounded-full bg-[#047857] px-2.5 py-0.5 text-[11px] text-white"
                                    >
                                      已掌握
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          )
                        })
                      )}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </div>

      {/* 弹窗：10 秒定制化学习路线 */}
      <Dialog open={customizeOpen} onOpenChange={setCustomizeOpen}>
        <DialogContent className="max-w-[min(92vw,500px)]">
          <DialogHeader>
            <DialogTitle>10 秒定制你的专属学习路线</DialogTitle>
            <DialogDescription>选定掌握深度与节奏，系统自动拆出 3~6 个举一反三关卡（已自动套用你的 ME.md 规则）。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCustomizeRoadmap} className="space-y-4">
            <div className="space-y-2">
              <div className="text-[12px] font-medium text-[#3f3f46]">1. 这份资料你想学到什么程度？</div>
              <div className="grid gap-2">
                {[
                  { id: 'overview' as const, title: '速览抓框架（15 分钟）', desc: '快速理清核心脉络与关键术语' },
                  { id: 'practical' as const, title: '实战能上手（标准掌握）', desc: '吃透原理并在工作或代码中直接用起来' },
                  { id: 'transfer' as const, title: '底层融会贯通（深度举一反三 · 推荐）', desc: '深挖边界反例、费曼体检与跨场景迁移' },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setMasteryTarget(opt.id)}
                    className={`rounded-xl border p-3 text-left transition-colors ${
                      masteryTarget === opt.id
                        ? 'border-[#18181b] bg-[#fafafa]'
                        : 'border-[#e4e5e9] bg-white hover:bg-[#fafafa]'
                    }`}
                  >
                    <div className="text-[13px] font-semibold text-[#18181b]">{opt.title}</div>
                    <div className="mt-0.5 text-[11.5px] text-[#71717a]">{opt.desc}</div>
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <div className="text-[12px] font-medium text-[#3f3f46]">2. 学习节奏</div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setPaceMode('single_session')}
                  className={`rounded-full px-3.5 py-1.5 text-[12px] font-medium ${
                    paceMode === 'single_session'
                      ? 'bg-[#18181b] text-white'
                      : 'border border-[#e4e5e9] bg-white text-[#52525b]'
                  }`}
                >
                  今天一口气冲完
                </button>
                <button
                  type="button"
                  onClick={() => setPaceMode('multi_day')}
                  className={`rounded-full px-3.5 py-1.5 text-[12px] font-medium ${
                    paceMode === 'multi_day'
                      ? 'bg-[#18181b] text-white'
                      : 'border border-[#e4e5e9] bg-white text-[#52525b]'
                  }`}
                >
                  分多天渐进消化
                </button>
                {paceMode === 'multi_day' && (
                  <input
                    type="number"
                    min={2}
                    max={14}
                    value={paceDays}
                    onChange={(e) => setPaceDays(Math.max(2, Math.min(14, Number(e.target.value) || 3)))}
                    aria-label="学习天数"
                    className="w-16 rounded-xl border border-[#d4d4d8] px-2.5 py-1 text-center text-[12.5px]"
                  />
                )}
              </div>
            </div>

            {goals.length > 0 && (
              <div>
                <label htmlFor="study-goal" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  挂靠成长目标（可选）
                </label>
                <select
                  id="study-goal"
                  value={linkGoalId}
                  onChange={(e) => setLinkGoalId(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px]"
                >
                  <option value="">暂不挂靠目标</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      [{g.horizon === 'long_term' ? '长期' : '短期'}] {g.title}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <DialogFooter>
              <button
                type="button"
                onClick={() => setCustomizeOpen(false)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                稍后再定
              </button>
              <button
                type="submit"
                disabled={customizing}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {customizing ? '正在生成关卡…' : '生成定制学习路线'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 弹窗：松耦合手动将指定关卡「加入待办」 */}
      <Dialog open={Boolean(todoModalNode)} onOpenChange={(open) => !open && setTodoModalNode(null)}>
        <DialogContent className="max-w-[min(92vw,440px)]">
          <DialogHeader>
            <DialogTitle>将本关卡加入「待办与目标」</DialogTitle>
            <DialogDescription>
              按需同步至你的行动清单，在待办里点一下即可直接跳回「{todoModalNode?.title}」继续演练。
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleConfirmAddNodeToTodo} className="space-y-3">
            <div>
              <label htmlFor="node-todo-bucket" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                放入时机桶
              </label>
              <select
                id="node-todo-bucket"
                value={todoBucket}
                onChange={(e) => setTodoBucket(e.target.value as 'now' | 'scheduled' | 'anytime')}
                className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px]"
              >
                <option value="now">立马要做（今日聚焦）</option>
                <option value="scheduled">特定时间</option>
                <option value="anytime">有空要做</option>
              </select>
            </div>
            {todoBucket === 'scheduled' && (
              <div>
                <label htmlFor="node-todo-date" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  计划学习日期
                </label>
                <input
                  id="node-todo-date"
                  type="date"
                  value={todoDate}
                  onChange={(e) => setTodoDate(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px]"
                />
              </div>
            )}
            {goals.length > 0 && (
              <div>
                <label htmlFor="node-todo-goal" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  关联成长目标（可选）
                </label>
                <select
                  id="node-todo-goal"
                  value={todoGoalId}
                  onChange={(e) => setTodoGoalId(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px]"
                >
                  <option value="">不挂靠目标</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      [{g.horizon === 'long_term' ? '长期' : '短期'}] {g.title}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <DialogFooter>
              <button
                type="button"
                onClick={() => setTodoModalNode(null)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={addingTodo}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {addingTodo ? '同步中…' : '确认加入待办'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
