import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Bell,
  BookOpen,
  Calendar,
  Check,
  Clock,
  Coffee,
  Lightbulb,
  ListChecks,
  Plus,
  Sparkles,
  Target,
  Trash2,
  Wand2,
  Zap,
} from 'lucide-react'
import {
  aiBreakdownTodo,
  aiCapturePersonalTodos,
  aiPlanTodayTodos,
  aiWeeklyReviewTodos,
  createPersonalGoal,
  createPersonalRule,
  createPersonalTodo,
  deletePersonalGoal,
  deletePersonalTodo,
  deferPersonalTodo,
  fetchPersonalGoals,
  fetchPersonalTodos,
  togglePersonalTodo,
  updatePersonalGoal,
  updatePersonalTodo,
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
import type { DesktopNotifyPermission } from '@/hooks/use-personal-reminders'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type {
  PersonalGoalItem,
  PersonalRepeatRule,
  PersonalTodoBucket,
  PersonalTodoItem,
  PersonalTodoItemType,
} from '@/types/personal'

type TodoViewTab = 'now' | 'scheduled' | 'anytime' | 'inbox' | 'goals'

const BUCKET_META: Record<PersonalTodoBucket, { label: string; desc: string }> = {
  now: { label: '立马要做', desc: '今天必须推进的核心事项（含今日到期自动浮升）' },
  scheduled: { label: '特定时间', desc: '带明确日期或提醒时刻的事项，到点站内+桌面通知' },
  anytime: { label: '有空要做', desc: '无死线但有价值的事项，按空闲时长灵活挑选' },
  inbox: { label: '灵感想法池', desc: '随时丢进来的念头，成熟后再转为任务或拆成计划' },
}

const ITEM_TYPE_LABEL: Record<PersonalTodoItemType, string> = {
  idea: '想法',
  task: '任务',
  plan: '计划',
}

interface PersonalTodoViewProps {
  desktopPermission: DesktopNotifyPermission
  onRequestDesktopPermission: () => void
  onManageRules: () => void
  onOpenStudyDoc: (docId: string, nodeId?: string) => void
}

function toDatetimeLocalValue(iso: string | null): string {
  if (!iso) return ''
  try {
    const d = new Date(iso)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
  } catch {
    return ''
  }
}

/**
 * 极简心流待办与短期 / 长期目标视图：
 * - 四态时机桶（立马要做 / 特定时间 / 有空要做 / 灵感池）× 信息形态（想法 / 任务 / 计划）；
 * - 短期与长期目标双向进度联动、AI 一句速记拆解、AI 理性早规划与周复盘、防拖延微步拆解。
 */
export function PersonalTodoView({
  desktopPermission,
  onRequestDesktopPermission,
  onManageRules,
  onOpenStudyDoc,
}: PersonalTodoViewProps) {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast } = useWorkbenchStore()
  const ctx = { roleMode: role, viewEpoch }

  const [tab, setTab] = React.useState<TodoViewTab>('now')
  const [showDone, setShowDone] = React.useState(false)
  const [anytimeMaxMin, setAnytimeMaxMin] = React.useState<number | null>(null)
  const [captureText, setCaptureText] = React.useState('')
  const [capturing, setCapturing] = React.useState(false)
  const [hiddenTodoIds, setHiddenTodoIds] = React.useState<string[]>([])
  const [busyId, setBusyId] = React.useState<string | null>(null)

  // 新建 / 编辑待办弹窗
  const [todoDialogOpen, setTodoDialogOpen] = React.useState(false)
  const [editingTodo, setEditingTodo] = React.useState<PersonalTodoItem | null>(null)
  const [fTitle, setFTitle] = React.useState('')
  const [fNotes, setFNotes] = React.useState('')
  const [fType, setFType] = React.useState<PersonalTodoItemType>('task')
  const [fBucket, setFBucket] = React.useState<PersonalTodoBucket>('now')
  const [fPriority, setFPriority] = React.useState<1 | 2 | 3>(2)
  const [fEnergy, setFEnergy] = React.useState<string>('30')
  const [fSchedDate, setFSchedDate] = React.useState('')
  const [fRemindAt, setFRemindAt] = React.useState('')
  const [fRepeat, setFRepeat] = React.useState<PersonalRepeatRule>('none')
  const [fGoalId, setFGoalId] = React.useState('')
  const [savingTodo, setSavingTodo] = React.useState(false)

  // 新建 / 编辑目标弹窗
  const [goalDialogOpen, setGoalDialogOpen] = React.useState(false)
  const [editingGoal, setEditingGoal] = React.useState<PersonalGoalItem | null>(null)
  const [gTitle, setGTitle] = React.useState('')
  const [gDesc, setGDesc] = React.useState('')
  const [gHorizon, setGHorizon] = React.useState<'short_term' | 'long_term'>('short_term')
  const [gParentId, setGParentId] = React.useState('')
  const [gTargetDate, setGTargetDate] = React.useState('')
  const [savingGoal, setSavingGoal] = React.useState(false)

  // AI 今日规划 / 周复盘弹窗
  const [aiDialog, setAiDialog] = React.useState<{
    title: string
    markdown: string
    warning?: string
    suggestedHabit?: string
  } | null>(null)
  const [aiBusy, setAiBusy] = React.useState(false)

  const todosQuery = useQuery({
    queryKey: ['personalTodos', showDone ? 'all' : 'todo', viewEpoch],
    queryFn: ({ signal }) =>
      fetchPersonalTodos({ ...ctx, signal }, { bucket: 'all', status: showDone ? 'all' : 'todo' }),
  })

  const goalsQuery = useQuery({
    queryKey: ['personalGoals', viewEpoch],
    queryFn: ({ signal }) => fetchPersonalGoals({ ...ctx, signal }, false),
  })

  const allTodos = (todosQuery.data ?? []).filter((t) => !hiddenTodoIds.includes(t.id))
  const goals = goalsQuery.data ?? []
  const longGoals = goals.filter((g) => g.horizon === 'long_term')
  const shortGoals = goals.filter((g) => g.horizon === 'short_term')

  const visibleTodos = React.useMemo(() => {
    if (tab === 'goals') return []
    let list = allTodos.filter((t) => {
      if (tab === 'now') return t.bucket === 'now' || t.autoSurfaced
      if (tab === 'scheduled') return t.bucket === 'scheduled' && !t.autoSurfaced
      return t.bucket === tab
    })
    if (tab === 'anytime' && anytimeMaxMin !== null) {
      list = list.filter((t) => (t.energyMinutes ?? 30) <= anytimeMaxMin)
    }
    return list
  }, [allTodos, tab, anytimeMaxMin])

  const bucketCounts = React.useMemo(() => {
    const active = allTodos.filter((t) => t.status === 'todo')
    return {
      now: active.filter((t) => t.bucket === 'now' || t.autoSurfaced).length,
      scheduled: active.filter((t) => t.bucket === 'scheduled' && !t.autoSurfaced).length,
      anytime: active.filter((t) => t.bucket === 'anytime').length,
      inbox: active.filter((t) => t.bucket === 'inbox').length,
      goals: goals.filter((g) => g.status === 'active').length,
    }
  }, [allTodos, goals])

  function invalidateAll() {
    void queryClient.invalidateQueries({ queryKey: ['personalTodos'] })
    void queryClient.invalidateQueries({ queryKey: ['personalGoals'] })
    void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
  }

  async function handleAiCapture(e: React.FormEvent) {
    e.preventDefault()
    if (!captureText.trim() || capturing) return
    setCapturing(true)
    try {
      const res = await aiCapturePersonalTodos({ text: captureText.trim() }, ctx)
      setCaptureText('')
      invalidateAll()
      const ids = res.created.map((x) => x.id)
      showToast(`已智能拆解创建 ${res.count} 条事项并自动分流`, {
        durationMs: 6000,
        action: {
          label: '撤销',
          onAction: () => {
            void Promise.all(ids.map((id) => deletePersonalTodo(id, ctx))).then(() => {
              invalidateAll()
              showToast('已撤回刚刚创建的事项')
            })
          },
        },
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '智能速记失败')
    } finally {
      setCapturing(false)
    }
  }

  function openNewTodoDialog(defaultBucket: PersonalTodoBucket = tab === 'goals' ? 'now' : tab) {
    setEditingTodo(null)
    setFTitle('')
    setFNotes('')
    setFType(defaultBucket === 'inbox' ? 'idea' : 'task')
    setFBucket(defaultBucket)
    setFPriority(2)
    setFEnergy('30')
    setFSchedDate('')
    setFRemindAt('')
    setFRepeat('none')
    setFGoalId('')
    setTodoDialogOpen(true)
  }

  function openEditTodoDialog(todo: PersonalTodoItem) {
    setEditingTodo(todo)
    setFTitle(todo.title)
    setFNotes(todo.notes)
    setFType(todo.itemType)
    setFBucket(todo.bucket)
    setFPriority(todo.priority)
    setFEnergy(todo.energyMinutes ? String(todo.energyMinutes) : '')
    setFSchedDate(todo.scheduledDate ?? '')
    setFRemindAt(toDatetimeLocalValue(todo.remindAt))
    setFRepeat(todo.repeatRule)
    setFGoalId(todo.goalId ?? '')
    setTodoDialogOpen(true)
  }

  async function handleSaveTodo(e: React.FormEvent) {
    e.preventDefault()
    if (!fTitle.trim()) {
      showToast('请输入事项标题')
      return
    }
    setSavingTodo(true)
    const energyVal = fEnergy.trim() ? Math.max(5, Math.min(480, Number.parseInt(fEnergy, 10) || 30)) : null
    const remindIso = fRemindAt ? new Date(fRemindAt).toISOString() : null
    try {
      if (editingTodo) {
        await updatePersonalTodo(
          editingTodo.id,
          {
            title: fTitle.trim(),
            notes: fNotes.trim(),
            itemType: fType,
            bucket: fBucket,
            priority: fPriority,
            energyMinutes: energyVal,
            scheduledDate: fSchedDate || null,
            clearSchedule: !fSchedDate,
            remindAt: remindIso,
            clearRemind: !remindIso,
            repeatRule: fRepeat,
            goalId: fGoalId || null,
            clearGoal: !fGoalId,
          },
          ctx
        )
        showToast('已更新待办事项')
      } else {
        await createPersonalTodo(
          {
            title: fTitle.trim(),
            notes: fNotes.trim(),
            itemType: fType,
            bucket: fBucket,
            priority: fPriority,
            energyMinutes: energyVal,
            scheduledDate: fSchedDate || null,
            remindAt: remindIso,
            repeatRule: fRepeat,
            goalId: fGoalId || null,
          },
          ctx
        )
        showToast('已创建待办事项')
      }
      setTodoDialogOpen(false)
      invalidateAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存待办失败')
    } finally {
      setSavingTodo(false)
    }
  }

  async function handleToggle(todo: PersonalTodoItem) {
    setBusyId(todo.id)
    try {
      const updated = await togglePersonalTodo(todo.id, ctx)
      invalidateAll()
      showToast(
        updated.status === 'done'
          ? updated.nextRecurringTodoId
            ? `已完成「${todo.title}」，已自动排好下一周期`
            : `已完成「${todo.title}」`
          : `已恢复「${todo.title}」`
      )
    } catch (err) {
      showToast(err instanceof Error ? err.message : '操作失败')
    } finally {
      setBusyId(null)
    }
  }

  async function handleToggleSubtask(todo: PersonalTodoItem, subId: string) {
    const nextSubs = todo.subtasks.map((s) => (s.id === subId ? { ...s, done: !s.done } : s))
    try {
      await updatePersonalTodo(todo.id, { subtasks: nextSubs }, ctx)
      invalidateAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '更新步骤失败')
    }
  }

  async function handleBreakdown(todo: PersonalTodoItem) {
    setBusyId(todo.id)
    try {
      await aiBreakdownTodo(todo.id, ctx)
      invalidateAll()
      showToast(`已将「${todo.title}」拆解为可执行计划步骤`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '拆解步骤失败')
    } finally {
      setBusyId(null)
    }
  }

  async function handleDefer(todo: PersonalTodoItem, target: 'tomorrow' | 'anytime') {
    setBusyId(todo.id)
    try {
      const res = await deferPersonalTodo(todo.id, target, ctx)
      invalidateAll()
      showToast(res.gentleHint || (target === 'anytime' ? '已移入「有空要做」' : '已顺延至明天'))
    } catch (err) {
      showToast(err instanceof Error ? err.message : '顺延失败')
    } finally {
      setBusyId(null)
    }
  }

  function handleDeleteTodoUndo(todo: PersonalTodoItem) {
    if (hiddenTodoIds.includes(todo.id)) return
    setHiddenTodoIds((prev) => [...prev, todo.id])
    let cancelled = false
    showToast(`已删除「${todo.title}」`, {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        void deletePersonalTodo(todo.id, ctx)
          .then(() => invalidateAll())
          .catch(() => {
            setHiddenTodoIds((prev) => prev.filter((id) => id !== todo.id))
            showToast('删除失败，已恢复显示')
          })
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setHiddenTodoIds((prev) => prev.filter((id) => id !== todo.id))
          showToast(`已恢复「${todo.title}」`)
        },
      },
    })
  }

  function openNewGoal(horizon: 'short_term' | 'long_term' = 'short_term') {
    setEditingGoal(null)
    setGTitle('')
    setGDesc('')
    setGHorizon(horizon)
    setGParentId('')
    setGTargetDate('')
    setGoalDialogOpen(true)
  }

  function openEditGoal(g: PersonalGoalItem) {
    setEditingGoal(g)
    setGTitle(g.title)
    setGDesc(g.description)
    setGHorizon(g.horizon)
    setGParentId(g.parentGoalId ?? '')
    setGTargetDate(g.targetDate ?? '')
    setGoalDialogOpen(true)
  }

  async function handleSaveGoal(e: React.FormEvent) {
    e.preventDefault()
    if (!gTitle.trim()) {
      showToast('请输入目标标题')
      return
    }
    setSavingGoal(true)
    try {
      if (editingGoal) {
        await updatePersonalGoal(
          editingGoal.id,
          {
            title: gTitle.trim(),
            description: gDesc.trim(),
            horizon: gHorizon,
            parentGoalId: gHorizon === 'short_term' && gParentId ? gParentId : null,
            targetDate: gTargetDate || null,
          },
          ctx
        )
        showToast('已更新目标')
      } else {
        await createPersonalGoal(
          {
            title: gTitle.trim(),
            description: gDesc.trim(),
            horizon: gHorizon,
            parentGoalId: gHorizon === 'short_term' && gParentId ? gParentId : null,
            targetDate: gTargetDate || null,
          },
          ctx
        )
        showToast('已新建目标')
      }
      setGoalDialogOpen(false)
      invalidateAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存目标失败')
    } finally {
      setSavingGoal(false)
    }
  }

  async function handleRunAiPlanToday() {
    setAiBusy(true)
    try {
      const res = await aiPlanTodayTodos(ctx)
      setAiDialog({
        title: 'AI 今日聚焦排期建议',
        markdown: res.planMarkdown,
        warning: res.overloadWarning || undefined,
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '生成今日规划失败')
    } finally {
      setAiBusy(false)
    }
  }

  async function handleRunWeeklyReview() {
    setAiBusy(true)
    try {
      const res = await aiWeeklyReviewTodos(ctx)
      setAiDialog({
        title: `近 7 天行动复盘（已完成 ${res.doneCount} 项）`,
        markdown: res.reviewMd,
        suggestedHabit: res.suggestedHabit || undefined,
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '生成周复盘失败')
    } finally {
      setAiBusy(false)
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-[1140px] flex-col gap-5 px-5 py-6">
      {/* 顶栏 */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[19px] font-semibold tracking-tight text-[#18181b]">
            待办与短 / 长期目标
          </h1>
          <p className="mt-1 text-[12.5px] text-[#71717a]">
            按「立马要做 · 特定时间 · 有空要做 · 灵感池」自然分流，每条行动均可锚定你的短期与长期目标。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ActiveRulesPill scene="todo" onManageRules={onManageRules} />
          {desktopPermission === 'supported_default' && (
            <button
              type="button"
              onClick={onRequestDesktopPermission}
              className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
            >
              <Bell size={13} aria-hidden />
              <span>开启桌面提醒</span>
            </button>
          )}
          <button
            type="button"
            disabled={aiBusy}
            onClick={() => void handleRunAiPlanToday()}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
          >
            <Sparkles size={13} aria-hidden />
            <span>AI 排今天</span>
          </button>
          <button
            type="button"
            disabled={aiBusy}
            onClick={() => void handleRunWeeklyReview()}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
          >
            <ListChecks size={13} aria-hidden />
            <span>周复盘</span>
          </button>
          <button
            type="button"
            onClick={() => (tab === 'goals' ? openNewGoal('short_term') : openNewTodoDialog())}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
          >
            <Plus size={13.5} aria-hidden />
            <span>{tab === 'goals' ? '新建目标' : '新建待办'}</span>
          </button>
        </div>
      </div>

      {/* 自然语言一键速记栏 */}
      <form
        onSubmit={handleAiCapture}
        className="flex flex-wrap items-center gap-2 rounded-2xl border border-[#e4e5e9] bg-white p-2.5 focus-within:border-[#18181b]"
      >
        <input
          type="text"
          value={captureText}
          onChange={(e) => setCaptureText(e.target.value)}
          placeholder="一句话随手记多件事（自动区分想法/任务/计划与时间桶，回车直存）…"
          aria-label="自然语言速记待办"
          className="min-w-[200px] flex-1 bg-transparent px-2 py-1 text-[13px] text-[#18181b] outline-none placeholder:text-[#a1a1aa]"
        />
        <button
          type="submit"
          disabled={capturing || !captureText.trim()}
          className="rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a] disabled:opacity-45"
        >
          {capturing ? '正在智能分流…' : 'AI 拆解记入'}
        </button>
      </form>

      {/* 五大视角切换 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e4e5e9] pb-2.5">
        <div className="flex flex-wrap items-center gap-1.5" role="tablist">
          {[
            { id: 'now' as const, label: '立马要做', icon: Zap, count: bucketCounts.now },
            { id: 'scheduled' as const, label: '特定时间', icon: Calendar, count: bucketCounts.scheduled },
            { id: 'anytime' as const, label: '有空要做', icon: Coffee, count: bucketCounts.anytime },
            { id: 'inbox' as const, label: '灵感想法池', icon: Lightbulb, count: bucketCounts.inbox },
            { id: 'goals' as const, label: '短 / 长期目标', icon: Target, count: bucketCounts.goals },
          ].map((t) => {
            const Icon = t.icon
            const active = tab === t.id
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-medium transition-colors ${
                  active
                    ? 'bg-[#18181b] text-white'
                    : 'text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]'
                }`}
              >
                <Icon size={13.5} aria-hidden />
                <span>{t.label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10.5px] leading-none ${
                    active ? 'bg-white/20 text-white' : 'bg-[#f4f4f5] text-[#71717a]'
                  }`}
                >
                  {t.count}
                </span>
              </button>
            )
          })}
        </div>

        {tab !== 'goals' && (
          <div className="flex items-center gap-2">
            {tab === 'anytime' && (
              <div className="flex items-center gap-1 text-[11.5px]">
                <span className="text-[#71717a]">空闲：</span>
                {[null, 15, 30, 60].map((m) => (
                  <button
                    key={String(m)}
                    type="button"
                    onClick={() => setAnytimeMaxMin(m)}
                    className={`rounded-full px-2 py-0.5 ${
                      anytimeMaxMin === m
                        ? 'bg-[#18181b] text-white'
                        : 'bg-[#f4f4f5] text-[#52525b]'
                    }`}
                  >
                    {m === null ? '全部' : `≤${m}分`}
                  </button>
                ))}
              </div>
            )}
            <button
              type="button"
              onClick={() => setShowDone((v) => !v)}
              className={`rounded-full border px-2.5 py-1 text-[11.5px] font-medium ${
                showDone
                  ? 'border-[#18181b] bg-[#18181b] text-white'
                  : 'border-[#e4e5e9] bg-white text-[#52525b]'
              }`}
            >
              {showDone ? '隐藏已完成' : '显示已完成'}
            </button>
          </div>
        )}
      </div>

      {/* 目标视图 */}
      {tab === 'goals' ? (
        <div className="grid gap-4 md:grid-cols-2">
          {(['long_term', 'short_term'] as const).map((hz) => {
            const list = hz === 'long_term' ? longGoals : shortGoals
            return (
              <section key={hz} className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div>
                    <h2 className="text-[14.5px] font-semibold text-[#18181b]">
                      {hz === 'long_term' ? '长期目标（季度 / 年度）' : '短期目标（本周 / 本月冲刺）'}
                    </h2>
                    <p className="text-[11.5px] text-[#71717a]">
                      {hz === 'long_term' ? '建议同时聚焦 1~3 个大方向' : '挂靠长期目标，让每天的待办看得见进展'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => openNewGoal(hz)}
                    className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] px-2.5 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                  >
                    <Plus size={12.5} aria-hidden />
                    <span>添加</span>
                  </button>
                </div>

                {list.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-[#e4e5e9] bg-[#fafafa] p-6 text-center text-[12px] text-[#71717a]">
                    暂无{hz === 'long_term' ? '长期' : '短期'}目标
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {list.map((g) => {
                      const parentName = g.parentGoalId
                        ? longGoals.find((lg) => lg.id === g.parentGoalId)?.title
                        : null
                      return (
                        <article key={g.id} className="rounded-xl border border-[#f0f1f3] bg-[#fafafa]/70 p-3.5">
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <h3 className="text-[13.5px] font-semibold text-[#18181b]">{g.title}</h3>
                              {parentName && (
                                <div className="mt-0.5 text-[11px] text-[#047857]">归属长期目标：{parentName}</div>
                              )}
                              {g.description && (
                                <p className="mt-1 text-[12px] text-[#52525b]">{g.description}</p>
                              )}
                            </div>
                            <span className="shrink-0 text-[13px] font-semibold text-[#18181b]">{g.progress}%</span>
                          </div>
                          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#e4e5e9]">
                            <div
                              className="h-full rounded-full bg-[#18181b]"
                              style={{ width: `${Math.min(100, Math.max(0, g.progress))}%` }}
                            />
                          </div>
                          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#71717a]">
                            <span>
                              关联待办 {g.doneTodos}/{g.totalTodos}
                              {g.targetDate ? ` · 截止 ${g.targetDate}` : ''}
                            </span>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => openEditGoal(g)}
                                className="text-[#52525b] hover:text-[#18181b]"
                              >
                                编辑
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  void deletePersonalGoal(g.id, ctx).then(() => {
                                    invalidateAll()
                                    showToast(`已删除目标「${g.title}」（关联待办已保留）`)
                                  })
                                }}
                                className="text-[#dc2626] hover:underline"
                              >
                                删除
                              </button>
                            </div>
                          </div>
                        </article>
                      )
                    })}
                  </div>
                )}
              </section>
            )
          })}
        </div>
      ) : (
        /* 四大待办时机桶视图 */
        <section className="space-y-2.5">
          <p className="text-[12px] text-[#71717a]">{BUCKET_META[tab].desc}</p>

          {visibleTodos.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-10 text-center">
              <p className="text-[13px] font-medium text-[#18181b]">「{BUCKET_META[tab].label}」暂时清空</p>
              <p className="mt-1 text-[12px] text-[#71717a]">
                在上方速记框随手写一句，或点击右上角「新建待办」添加一条。
              </p>
            </div>
          ) : (
            <ul className="space-y-2">
              {visibleTodos.map((todo) => {
                const isDone = todo.status === 'done'
                const doneSubCnt = todo.subtasks.filter((s) => s.done).length
                return (
                  <li
                    key={todo.id}
                    className={`rounded-2xl border p-3.5 transition-colors ${
                      isDone
                        ? 'border-[#f0f1f3] bg-[#fafafa] opacity-70'
                        : 'border-[#e4e5e9] bg-white hover:border-[#d4d4d8]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex min-w-0 flex-1 items-start gap-2.5">
                        <button
                          type="button"
                          disabled={busyId === todo.id}
                          aria-label={isDone ? `恢复待办：${todo.title}` : `完成待办：${todo.title}`}
                          onClick={() => void handleToggle(todo)}
                          className={`mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors ${
                            isDone
                              ? 'border-[#047857] bg-[#047857] text-white'
                              : 'border-[#a1a1aa] bg-white text-transparent hover:border-[#18181b] hover:text-[#18181b]'
                          }`}
                        >
                          <Check size={12} aria-hidden />
                        </button>

                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={`text-[13.5px] font-medium ${
                                isDone ? 'text-[#71717a] line-through' : 'text-[#18181b]'
                              }`}
                            >
                              {todo.title}
                            </span>
                            <span className="rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] text-[#52525b]">
                              {ITEM_TYPE_LABEL[todo.itemType]}
                            </span>
                            {todo.priority === 1 && (
                              <span className="rounded-md bg-[#fef2f2] px-1.5 py-0.5 text-[10.5px] font-medium text-[#b91c1c]">
                                高优
                              </span>
                            )}
                            {todo.autoSurfaced && (
                              <span className="rounded-md bg-[#eff6ff] px-1.5 py-0.5 text-[10.5px] font-medium text-[#1d4ed8]">
                                今日到期浮升
                              </span>
                            )}
                            {todo.deferCount >= 3 && !isDone && (
                              <span className="rounded-md bg-[#fffbeb] px-1.5 py-0.5 text-[10.5px] font-medium text-[#b45309]">
                                已顺延 {todo.deferCount} 次 · 建议拆小
                              </span>
                            )}
                          </div>

                          {todo.notes && (
                            <p className="mt-1 whitespace-pre-wrap text-[12px] text-[#52525b]">{todo.notes}</p>
                          )}

                          <div className="mt-1.5 flex flex-wrap items-center gap-2.5 text-[11px] text-[#71717a]">
                            {todo.goalTitle && (
                              <span className="inline-flex items-center gap-1 font-medium text-[#047857]">
                                <Target size={11} aria-hidden />
                                <span>{todo.goalTitle}</span>
                              </span>
                            )}
                            {todo.scheduledDate && (
                              <span className="inline-flex items-center gap-1">
                                <Calendar size={11} aria-hidden />
                                <span>{todo.scheduledDate}</span>
                              </span>
                            )}
                            {todo.remindAt && (
                              <span className="inline-flex items-center gap-1 text-[#1d4ed8]">
                                <Bell size={11} aria-hidden />
                                <span>
                                  {new Date(todo.remindAt).toLocaleString('zh-CN', {
                                    month: '2-digit',
                                    day: '2-digit',
                                    hour: '2-digit',
                                    minute: '2-digit',
                                  })}
                                </span>
                              </span>
                            )}
                            {todo.energyMinutes && (
                              <span className="inline-flex items-center gap-1">
                                <Clock size={11} aria-hidden />
                                <span>约 {todo.energyMinutes} 分钟</span>
                              </span>
                            )}
                            {todo.subtasks.length > 0 && (
                              <span>
                                步骤 {doneSubCnt}/{todo.subtasks.length}
                              </span>
                            )}
                            {todo.sourceStudyDocId && (
                              <button
                                type="button"
                                onClick={() =>
                                  onOpenStudyDoc(todo.sourceStudyDocId!, todo.sourceStudyNodeId ?? undefined)
                                }
                                className="inline-flex items-center gap-1 font-medium text-[#1d4ed8] hover:underline"
                              >
                                <BookOpen size={11} aria-hidden />
                                <span>回到学习关卡</span>
                              </button>
                            )}
                          </div>

                          {/* 计划子步骤内联勾选 */}
                          {todo.subtasks.length > 0 && (
                            <ul className="mt-2.5 space-y-1 border-t border-[#f0f1f3] pt-2">
                              {todo.subtasks.map((sub) => (
                                <li key={sub.id} className="flex items-center gap-2 text-[12px]">
                                  <button
                                    type="button"
                                    onClick={() => void handleToggleSubtask(todo, sub.id)}
                                    className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                                      sub.done
                                        ? 'border-[#047857] bg-[#047857] text-white'
                                        : 'border-[#d4d4d8] bg-white text-transparent'
                                    }`}
                                  >
                                    <Check size={10} aria-hidden />
                                  </button>
                                  <span className={sub.done ? 'text-[#a1a1aa] line-through' : 'text-[#3f3f46]'}>
                                    {sub.title}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </div>

                      {/* 快捷动作栏 */}
                      <div className="flex shrink-0 flex-wrap items-center justify-end gap-1">
                        {!isDone && tab === 'inbox' && (
                          <button
                            type="button"
                            onClick={() =>
                              void updatePersonalTodo(todo.id, { bucket: 'now', itemType: 'task' }, ctx).then(() => {
                                invalidateAll()
                                showToast('已转为今日「立马要做」任务')
                              })
                            }
                            className="rounded-full border border-[#e4e5e9] px-2.5 py-1 text-[11px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                          >
                            转立马做
                          </button>
                        )}
                        {!isDone && tab === 'anytime' && (
                          <button
                            type="button"
                            onClick={() =>
                              void updatePersonalTodo(todo.id, { bucket: 'now' }, ctx).then(() => {
                                invalidateAll()
                                showToast('已加入今日「立马要做」')
                              })
                            }
                            className="rounded-full border border-[#e4e5e9] px-2.5 py-1 text-[11px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                          >
                            今天做
                          </button>
                        )}
                        {!isDone && (
                          <button
                            type="button"
                            disabled={busyId === todo.id}
                            onClick={() => void handleBreakdown(todo)}
                            title="用 AI 把这件事拆成 15 分钟能起步的小步骤"
                            className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] px-2.5 py-1 text-[11px] text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]"
                          >
                            <Wand2 size={11} aria-hidden />
                            <span>拆步骤</span>
                          </button>
                        )}
                        {!isDone && tab === 'now' && (
                          <button
                            type="button"
                            onClick={() => void handleDefer(todo, 'tomorrow')}
                            className="rounded-full px-2 py-1 text-[11px] text-[#71717a] hover:bg-[#f4f4f5] hover:text-[#18181b]"
                          >
                            顺延
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => openEditTodoDialog(todo)}
                          className="rounded-full px-2 py-1 text-[11px] text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]"
                        >
                          编辑
                        </button>
                        <button
                          type="button"
                          aria-label={`删除待办：${todo.title}`}
                          onClick={() => handleDeleteTodoUndo(todo)}
                          className="rounded-full p-1 text-[#71717a] hover:bg-[#fef2f2] hover:text-[#dc2626]"
                        >
                          <Trash2 size={13} aria-hidden />
                        </button>
                      </div>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}

      {/* 弹窗：新建 / 编辑待办 */}
      <Dialog open={todoDialogOpen} onOpenChange={setTodoDialogOpen}>
        <DialogContent className="max-w-[min(92vw,540px)]">
          <DialogHeader>
            <DialogTitle>{editingTodo ? '编辑事项' : '新建待办 / 想法 / 计划'}</DialogTitle>
            <DialogDescription>设了具体提醒时刻的事项，到点会触发站内提醒与浏览器桌面通知。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveTodo} className="space-y-3">
            <div>
              <label htmlFor="todo-title" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                事项内容
              </label>
              <input
                id="todo-title"
                value={fTitle}
                onChange={(e) => setFTitle(e.target.value)}
                placeholder="一句话写清楚要做什么或刚闪过的想法"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[13px] outline-none focus:border-[#18181b]"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="todo-type" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  形态
                </label>
                <select
                  id="todo-type"
                  value={fType}
                  onChange={(e) => setFType(e.target.value as PersonalTodoItemType)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="task">任务</option>
                  <option value="plan">计划</option>
                  <option value="idea">想法</option>
                </select>
              </div>
              <div>
                <label htmlFor="todo-bucket" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  执行时机
                </label>
                <select
                  id="todo-bucket"
                  value={fBucket}
                  onChange={(e) => setFBucket(e.target.value as PersonalTodoBucket)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="now">立马要做</option>
                  <option value="scheduled">特定时间</option>
                  <option value="anytime">有空要做</option>
                  <option value="inbox">灵感想法池</option>
                </select>
              </div>
              <div>
                <label htmlFor="todo-prio" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  优先级
                </label>
                <select
                  id="todo-prio"
                  value={fPriority}
                  onChange={(e) => setFPriority(Number(e.target.value) as 1 | 2 | 3)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value={1}>高优先级</option>
                  <option value={2}>常规</option>
                  <option value={3}>低优先级</option>
                </select>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="todo-date" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  计划日期（到期当天自动浮升）
                </label>
                <input
                  id="todo-date"
                  type="date"
                  value={fSchedDate}
                  onChange={(e) => setFSchedDate(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
              <div>
                <label htmlFor="todo-remind" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  精准提醒时刻（可选）
                </label>
                <input
                  id="todo-remind"
                  type="datetime-local"
                  value={fRemindAt}
                  onChange={(e) => setFRemindAt(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="todo-goal" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  挂靠目标
                </label>
                <select
                  id="todo-goal"
                  value={fGoalId}
                  onChange={(e) => setFGoalId(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="">不挂靠目标</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      [{g.horizon === 'long_term' ? '长期' : '短期'}] {g.title}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="todo-energy" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  预估耗时（分钟）
                </label>
                <input
                  id="todo-energy"
                  type="number"
                  min={5}
                  max={480}
                  step={5}
                  value={fEnergy}
                  onChange={(e) => setFEnergy(e.target.value)}
                  placeholder="30"
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
              <div>
                <label htmlFor="todo-repeat" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  周期重复
                </label>
                <select
                  id="todo-repeat"
                  value={fRepeat}
                  onChange={(e) => setFRepeat(e.target.value as PersonalRepeatRule)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="none">不重复</option>
                  <option value="daily">每天</option>
                  <option value="weekdays">每个工作日</option>
                  <option value="weekly">每周</option>
                  <option value="monthly">每月</option>
                </select>
              </div>
            </div>

            <div>
              <label htmlFor="todo-notes" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                补充备注
              </label>
              <textarea
                id="todo-notes"
                rows={3}
                value={fNotes}
                onChange={(e) => setFNotes(e.target.value)}
                placeholder="关键上下文、参考链接或交付标准（可选）"
                className="w-full rounded-xl border border-[#d4d4d8] p-2.5 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>

            <DialogFooter>
              <button
                type="button"
                onClick={() => setTodoDialogOpen(false)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={savingTodo}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {savingTodo ? '保存中…' : '保存'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 弹窗：新建 / 编辑目标 */}
      <Dialog open={goalDialogOpen} onOpenChange={setGoalDialogOpen}>
        <DialogContent className="max-w-[min(92vw,460px)]">
          <DialogHeader>
            <DialogTitle>{editingGoal ? '编辑目标' : '树立短期 / 长期目标'}</DialogTitle>
            <DialogDescription>挂靠待办后进度条自动推进，帮你把每天的小行动对齐大方向。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveGoal} className="space-y-3">
            <div>
              <label htmlFor="goal-title" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                目标名称
              </label>
              <input
                id="goal-title"
                value={gTitle}
                onChange={(e) => setGTitle(e.target.value)}
                placeholder="例如：30 天吃透分布式系统与高并发实战"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[13px] outline-none focus:border-[#18181b]"
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="goal-horizon" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  周期层级
                </label>
                <select
                  id="goal-horizon"
                  value={gHorizon}
                  onChange={(e) => setGHorizon(e.target.value as 'short_term' | 'long_term')}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="short_term">短期目标（本周/本月）</option>
                  <option value="long_term">长期目标（季度/年度）</option>
                </select>
              </div>
              <div>
                <label htmlFor="goal-date" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  目标达成日（可选）
                </label>
                <input
                  id="goal-date"
                  type="date"
                  value={gTargetDate}
                  onChange={(e) => setGTargetDate(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
            </div>
            {gHorizon === 'short_term' && longGoals.length > 0 && (
              <div>
                <label htmlFor="goal-parent" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  挂靠上级长期目标（可选）
                </label>
                <select
                  id="goal-parent"
                  value={gParentId}
                  onChange={(e) => setGParentId(e.target.value)}
                  className="w-full rounded-xl border border-[#d4d4d8] bg-white px-2.5 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                >
                  <option value="">独立短期目标</option>
                  {longGoals.map((lg) => (
                    <option key={lg.id} value={lg.id}>
                      {lg.title}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div>
              <label htmlFor="goal-desc" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                达成标准说明（可选）
              </label>
              <textarea
                id="goal-desc"
                rows={3}
                value={gDesc}
                onChange={(e) => setGDesc(e.target.value)}
                placeholder="做到什么程度算达成？写一句可验收标准"
                className="w-full rounded-xl border border-[#d4d4d8] p-2.5 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>
            <DialogFooter>
              <button
                type="button"
                onClick={() => setGoalDialogOpen(false)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={savingGoal}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {savingGoal ? '保存中…' : '保存目标'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 弹窗：AI 今日规划 / 周复盘 */}
      <Dialog open={Boolean(aiDialog)} onOpenChange={(open) => !open && setAiDialog(null)}>
        <DialogContent className="max-w-[min(92vw,580px)]">
          <DialogHeader>
            <DialogTitle>{aiDialog?.title}</DialogTitle>
            <DialogDescription>已结合你的个人规则与目标进度自动生成。</DialogDescription>
          </DialogHeader>
          {aiDialog?.warning && (
            <div className="rounded-xl border border-[#fde68a] bg-[#fffbeb] px-3 py-2 text-[12px] text-[#b45309]">
              {aiDialog.warning}
            </div>
          )}
          <div className="max-h-[380px] overflow-y-auto whitespace-pre-wrap rounded-xl bg-[#fafafa] p-4 text-[13px] leading-relaxed text-[#18181b]">
            {aiDialog?.markdown}
          </div>
          {aiDialog?.suggestedHabit && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-[#d1fae5] bg-[#ecfdf5] px-3.5 py-2.5 text-[12px] text-[#065f46]">
              <span>复盘提炼习惯：{aiDialog.suggestedHabit}</span>
              <button
                type="button"
                onClick={() => {
                  const h = aiDialog.suggestedHabit!
                  void createPersonalRule(
                    {
                      kind: 'habit',
                      name: h.slice(0, 28),
                      description: '来自周复盘提炼',
                      contentMd: h,
                      applyMode: 'always',
                      source: 'suggested_accepted',
                      enabled: true,
                    },
                    ctx
                  ).then(() => {
                    showToast('已记入个人习惯记忆')
                    setAiDialog((prev) => (prev ? { ...prev, suggestedHabit: undefined } : null))
                  })
                }}
                className="shrink-0 rounded-full bg-[#047857] px-3 py-1 text-[11.5px] font-medium text-white"
              >
                记住习惯
              </button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
