import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight,
  Bell,
  BellOff,
  BookOpen,
  Check,
  Clock,
  Coffee,
  MessageSquare,
  Plus,
  Sparkles,
  Target,
  Zap,
} from 'lucide-react'
import {
  aiCapturePersonalTodos,
  deferPersonalTodo,
  deletePersonalTodo,
  togglePersonalTodo,
  updatePersonalTodo,
} from '@/api/personal'
import { ActiveRulesPill } from '@/components/personal/ActiveRulesPill'
import type { DesktopNotifyPermission } from '@/hooks/use-personal-reminders'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { PersonalOverviewData, PersonalTodoItem } from '@/types/personal'

interface PersonalTodayViewProps {
  overview: PersonalOverviewData | null
  loading: boolean
  desktopPermission: DesktopNotifyPermission
  onRequestDesktopPermission: () => void
  onNavigateView: (view: 'agent' | 'personal_study' | 'personal_todo' | 'personal_rules') => void
  onAskAgent: (prompt: string) => void
  onOpenStudyDoc: (docId: string, nodeId?: string) => void
}

function formatTodayHeading(isoDate?: string): string {
  try {
    const d = isoDate ? new Date(`${isoDate}T00:00:00`) : new Date()
    const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()]
    return `${d.getMonth() + 1} 月 ${d.getDate()} 日 · ${week}`
  } catch {
    return '今日聚焦'
  }
}

/**
 * 「高瑞杰的工作台」默认首屏：今日聚焦总览
 * 一屏收束：万能一句速记/问 AI 栏 + 立马要做核心清单 + 短/长期目标进度 + 学习工坊续学与复习入口 + 碎片空闲推荐。
 */
export function PersonalTodayView({
  overview,
  loading,
  desktopPermission,
  onRequestDesktopPermission,
  onNavigateView,
  onAskAgent,
  onOpenStudyDoc,
}: PersonalTodayViewProps) {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast } = useWorkbenchStore()
  const ctx = { roleMode: role, viewEpoch }

  const [quickInput, setQuickInput] = React.useState('')
  const [capturing, setCapturing] = React.useState(false)
  const [freeMinutes, setFreeMinutes] = React.useState<number>(30)
  const [busyTodoId, setBusyTodoId] = React.useState<string | null>(null)

  function invalidatePersonalData() {
    void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
    void queryClient.invalidateQueries({ queryKey: ['personalTodos'] })
    void queryClient.invalidateQueries({ queryKey: ['personalGoals'] })
  }

  async function handleQuickCapture(e: React.FormEvent) {
    e.preventDefault()
    const txt = quickInput.trim()
    if (!txt || capturing) return
    setCapturing(true)
    try {
      const res = await aiCapturePersonalTodos({ text: txt }, ctx)
      setQuickInput('')
      invalidatePersonalData()
      const createdIds = res.created.map((c) => c.id)
      const bucketNames = Array.from(
        new Set(
          res.created.map((c) =>
            c.bucket === 'now'
              ? '立马要做'
              : c.bucket === 'scheduled'
                ? '特定时间'
                : c.bucket === 'anytime'
                  ? '有空要做'
                  : '灵感池'
          )
        )
      ).join('、')
      showToast(`已自动拆解记入 ${res.count} 条（${bucketNames}）`, {
        durationMs: 6000,
        action: {
          label: '撤销',
          onAction: () => {
            void Promise.all(createdIds.map((id) => deletePersonalTodo(id, ctx))).then(() => {
              invalidatePersonalData()
              showToast('已撤回刚刚速记的事项')
            })
          },
        },
      })
    } catch (err) {
      showToast(err instanceof Error ? err.message : '速记拆解失败，请稍后重试')
    } finally {
      setCapturing(false)
    }
  }

  async function handleToggleTodo(todo: PersonalTodoItem) {
    setBusyTodoId(todo.id)
    try {
      const updated = await togglePersonalTodo(todo.id, ctx)
      invalidatePersonalData()
      showToast(
        updated.status === 'done'
          ? `已完成「${todo.title}」`
          : `已恢复待办「${todo.title}」`,
        {
          durationMs: 5000,
          action: {
            label: '撤销',
            onAction: () => {
              void togglePersonalTodo(todo.id, ctx).then(() => invalidatePersonalData())
            },
          },
        }
      )
    } catch (err) {
      showToast(err instanceof Error ? err.message : '更新状态失败')
    } finally {
      setBusyTodoId(null)
    }
  }

  async function handleQuickDefer(todo: PersonalTodoItem) {
    setBusyTodoId(todo.id)
    try {
      const res = await deferPersonalTodo(todo.id, 'tomorrow', ctx)
      invalidatePersonalData()
      showToast(res.gentleHint || `已将「${todo.title}」顺延至明天`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '顺延失败')
    } finally {
      setBusyTodoId(null)
    }
  }

  async function handlePromoteAnytime(todo: PersonalTodoItem) {
    setBusyTodoId(todo.id)
    try {
      await updatePersonalTodo(todo.id, { bucket: 'now' }, ctx)
      invalidatePersonalData()
      showToast(`已将「${todo.title}」加入今日立马要做`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '移动失败')
    } finally {
      setBusyTodoId(null)
    }
  }

  const todayTodos = overview?.todayTodos ?? []
  const goals = overview?.goals ?? []
  const recentStudyDocs = overview?.recentStudyDocs ?? []
  const counts = overview?.counts
  const overloadLimit = overview?.prefs.dailyOverloadLimit ?? 5
  const anytimePool = (overview?.anytimeSuggestions ?? []).filter(
    (t) => (t.energyMinutes ?? 30) <= freeMinutes
  )

  return (
    <div className="mx-auto flex w-full max-w-[1140px] flex-col gap-5 px-5 py-6">
      {/* 顶部问候与状态胶囊 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[12px] font-medium text-[#71717a]">
            {formatTodayHeading(overview?.todayDate)} · 高瑞杰的工作台
          </div>
          <h1 className="mt-0.5 text-[22px] font-semibold tracking-tight text-[#18181b]">
            今日聚焦，稳步推进
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ActiveRulesPill
            scene="chat"
            liveOverride={overview?.activeRules}
            onManageRules={() => onNavigateView('personal_rules')}
          />
          {desktopPermission === 'granted' ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-[#d1fae5] bg-[#ecfdf5] px-2.5 py-1 text-[11.5px] font-medium text-[#047857]">
              <Bell size={12} aria-hidden />
              <span>桌面提醒已开启</span>
            </span>
          ) : desktopPermission === 'supported_default' ? (
            <button
              type="button"
              onClick={onRequestDesktopPermission}
              className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11.5px] font-medium text-[#52525b] transition-colors hover:bg-[#f4f4f5] hover:text-[#18181b]"
            >
              <Bell size={12} aria-hidden />
              <span>开启桌面提醒</span>
            </button>
          ) : desktopPermission === 'denied' ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-[#fafafa] px-2.5 py-1 text-[11.5px] text-[#71717a]">
              <BellOff size={12} aria-hidden />
              <span>仅站内提醒</span>
            </span>
          ) : null}
        </div>
      </div>

      {/* 万能一句速记 / 指挥栏 */}
      <form
        onSubmit={handleQuickCapture}
        className="rounded-2xl border border-[#dcdde2] bg-white p-2.5 shadow-[0_6px_24px_-12px_rgba(15,23,42,0.12)] transition-colors focus-within:border-[#18181b]"
      >
        <div className="flex flex-wrap items-center gap-2">
          <Sparkles size={16} className="ml-1.5 shrink-0 text-[#047857]" aria-hidden />
          <input
            type="text"
            value={quickInput}
            onChange={(e) => setQuickInput(e.target.value)}
            placeholder="随手记一条想法、任务或计划（例：今晚立马整理笔记，明天下午3点前做分享，有空刷完论文），回车 AI 自动分流…"
            aria-label="快速记待办或直接提问 AI 搭档"
            className="min-w-[220px] flex-1 bg-transparent px-1 py-1.5 text-[13.5px] text-[#18181b] outline-none placeholder:text-[#a1a1aa]"
          />
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="submit"
              disabled={capturing || !quickInput.trim()}
              className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-45"
            >
              <Plus size={13.5} aria-hidden />
              <span>{capturing ? '拆解中…' : '智能记待办'}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                const q = quickInput.trim()
                setQuickInput('')
                if (q) onAskAgent(q)
                else onNavigateView('agent')
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-[#fafafa] px-3 py-1.5 text-[12px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
            >
              <MessageSquare size={13} aria-hidden />
              <span>问 AI 搭档</span>
            </button>
          </div>
        </div>
      </form>

      {/* 轻量数字概览带 */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <button
          type="button"
          onClick={() => onNavigateView('personal_todo')}
          className="flex items-center justify-between rounded-2xl border border-[#e4e5e9] bg-white px-4 py-3 text-left transition-colors hover:border-[#d4d4d8]"
        >
          <div>
            <div className="text-[11.5px] text-[#71717a]">今日立马要做</div>
            <div className="mt-0.5 text-[20px] font-semibold text-[#18181b]">{counts?.now ?? 0}</div>
          </div>
          <Zap size={17} className="text-[#18181b]" aria-hidden />
        </button>

        <button
          type="button"
          onClick={() => onNavigateView('personal_todo')}
          className="flex items-center justify-between rounded-2xl border border-[#e4e5e9] bg-white px-4 py-3 text-left transition-colors hover:border-[#d4d4d8]"
        >
          <div>
            <div className="text-[11.5px] text-[#71717a]">今日已完成</div>
            <div className="mt-0.5 text-[20px] font-semibold text-[#047857]">{counts?.doneToday ?? 0}</div>
          </div>
          <Check size={17} className="text-[#047857]" aria-hidden />
        </button>

        <button
          type="button"
          onClick={() => onNavigateView('personal_study')}
          className="flex items-center justify-between rounded-2xl border border-[#e4e5e9] bg-white px-4 py-3 text-left transition-colors hover:border-[#d4d4d8]"
        >
          <div>
            <div className="text-[11.5px] text-[#71717a]">学习待巩固微卡</div>
            <div className="mt-0.5 text-[20px] font-semibold text-[#1d4ed8]">{counts?.dueReviews ?? 0}</div>
          </div>
          <BookOpen size={17} className="text-[#1d4ed8]" aria-hidden />
        </button>

        <button
          type="button"
          onClick={() => onNavigateView('personal_todo')}
          className="flex items-center justify-between rounded-2xl border border-[#e4e5e9] bg-white px-4 py-3 text-left transition-colors hover:border-[#d4d4d8]"
        >
          <div>
            <div className="text-[11.5px] text-[#71717a]">灵感与有空池</div>
            <div className="mt-0.5 text-[20px] font-semibold text-[#52525b]">
              {(counts?.inbox ?? 0) + (counts?.anytime ?? 0)}
            </div>
          </div>
          <Clock size={17} className="text-[#71717a]" aria-hidden />
        </button>
      </div>

      {/* 主区双栏平衡布局 */}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.35fr)_minmax(300px,0.95fr)]">
        {/* 左栏：立马要做 + 短期/长期目标 */}
        <div className="space-y-4">
          <section className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h2 className="text-[14.5px] font-semibold text-[#18181b]">立马要做 · 今日焦点</h2>
                {todayTodos.length > overloadLimit && (
                  <span className="rounded-full bg-[#fffbeb] px-2 py-0.5 text-[11px] font-medium text-[#b45309] ring-1 ring-inset ring-[#fde68a]">
                    今日偏满，建议聚焦核心 {overloadLimit} 件
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => onNavigateView('personal_todo')}
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[#52525b] hover:text-[#18181b]"
              >
                <span>全部待办</span>
                <ArrowRight size={13} aria-hidden />
              </button>
            </div>

            {loading ? (
              <div className="py-8 text-center text-[12.5px] text-[#a1a1aa]">正在整理今日聚焦清单…</div>
            ) : todayTodos.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#e4e5e9] bg-[#fafafa] px-4 py-7 text-center">
                <p className="text-[13px] font-medium text-[#18181b]">今天还没有积压的「立马要做」事项</p>
                <p className="mt-1 text-[12px] text-[#71717a]">
                  在上方速记框随口写一句，或从右侧「我有空」挑 1 件事推进你的目标。
                </p>
              </div>
            ) : (
              <ul className="space-y-2">
                {todayTodos.slice(0, 8).map((todo) => (
                  <li
                    key={todo.id}
                    className="group flex items-start justify-between gap-3 rounded-xl border border-[#f0f1f3] bg-[#fafafa]/70 px-3 py-2.5 transition-colors hover:border-[#dcdde2] hover:bg-white"
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-2.5">
                      <button
                        type="button"
                        disabled={busyTodoId === todo.id}
                        aria-label={`标记完成：${todo.title}`}
                        onClick={() => void handleToggleTodo(todo)}
                        className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-[#a1a1aa] bg-white text-transparent transition-colors hover:border-[#18181b] hover:text-[#18181b]"
                      >
                        <Check size={12} aria-hidden />
                      </button>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[13px] font-medium text-[#18181b]">{todo.title}</span>
                          {todo.autoSurfaced && (
                            <span className="rounded-md bg-[#eff6ff] px-1.5 py-0.5 text-[10.5px] font-medium text-[#1d4ed8]">
                              今日到期浮升
                            </span>
                          )}
                          {todo.priority === 1 && (
                            <span className="rounded-md bg-[#fef2f2] px-1.5 py-0.5 text-[10.5px] font-medium text-[#b91c1c]">
                              高优
                            </span>
                          )}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-[#71717a]">
                          {todo.goalTitle && (
                            <span className="inline-flex items-center gap-1 text-[#047857]">
                              <Target size={11} aria-hidden />
                              <span>{todo.goalTitle}</span>
                            </span>
                          )}
                          {todo.energyMinutes && <span>约 {todo.energyMinutes} 分钟</span>}
                          {todo.sourceStudyDocId && (
                            <button
                              type="button"
                              onClick={() =>
                                onOpenStudyDoc(todo.sourceStudyDocId!, todo.sourceStudyNodeId ?? undefined)
                              }
                              className="inline-flex items-center gap-1 font-medium text-[#1d4ed8] hover:underline"
                            >
                              <BookOpen size={11} aria-hidden />
                              <span>直达学习关卡</span>
                            </button>
                          )}
                        </div>
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={busyTodoId === todo.id}
                      onClick={() => void handleQuickDefer(todo)}
                      className="shrink-0 rounded-full px-2 py-1 text-[11px] text-[#71717a] opacity-0 transition-opacity hover:bg-[#f4f4f5] hover:text-[#18181b] group-hover:opacity-100 focus:opacity-100"
                    >
                      顺延明天
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* 短期 / 长期目标进度 */}
          <section className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[14.5px] font-semibold text-[#18181b]">短期 / 长期目标进度</h2>
              <button
                type="button"
                onClick={() => onNavigateView('personal_todo')}
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[#52525b] hover:text-[#18181b]"
              >
                <span>管理目标</span>
                <ArrowRight size={13} aria-hidden />
              </button>
            </div>

            {goals.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#e4e5e9] bg-[#fafafa] px-4 py-5 text-center text-[12px] text-[#71717a]">
                还没有设定短期或长期目标，去「待办与目标」立 1~3 个清晰目标，让每天的行动更有方向感。
              </div>
            ) : (
              <div className="space-y-2.5">
                {goals.slice(0, 5).map((g) => (
                  <div key={g.id} className="rounded-xl border border-[#f0f1f3] bg-[#fafafa]/60 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ${
                            g.horizon === 'long_term'
                              ? 'bg-[#18181b] text-white'
                              : 'bg-[#ecfdf5] text-[#047857]'
                          }`}
                        >
                          {g.horizon === 'long_term' ? '长期' : '短期'}
                        </span>
                        <span className="truncate text-[13px] font-medium text-[#18181b]">{g.title}</span>
                      </div>
                      <span className="shrink-0 text-[12px] font-semibold text-[#18181b]">
                        {g.progress}%
                      </span>
                    </div>
                    <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[#e4e5e9]">
                      <div
                        className="h-full rounded-full bg-[#18181b] transition-all"
                        style={{ width: `${Math.min(100, Math.max(0, g.progress))}%` }}
                      />
                    </div>
                    <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#71717a]">
                      <span>
                        关联任务 {g.doneTodos}/{g.totalTodos}
                        {g.targetDate ? ` · 目标日 ${g.targetDate}` : ''}
                      </span>
                      {g.stalledDays >= 5 && (
                        <span className="text-[#b45309]">已 {g.stalledDays} 天未推进</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* 右栏：学习工坊续学与复习 + 我现在有空 */}
        <div className="space-y-4">
          <section className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[14.5px] font-semibold text-[#18181b]">学习工坊 · 续学与举一反三</h2>
              <button
                type="button"
                onClick={() => onNavigateView('personal_study')}
                className="inline-flex items-center gap-1 text-[12px] font-medium text-[#52525b] hover:text-[#18181b]"
              >
                <span>进入工坊</span>
                <ArrowRight size={13} aria-hidden />
              </button>
            </div>

            {recentStudyDocs.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#e4e5e9] bg-[#fafafa] px-4 py-6 text-center">
                <p className="text-[12.5px] font-medium text-[#18181b]">拖入 Markdown / PDF 开始高效学习</p>
                <p className="mt-1 text-[11.5px] text-[#71717a]">
                  AI 帮你 10 秒定制路线，通过费曼复述、一题三变与跨文档联想真正学透。
                </p>
                <button
                  type="button"
                  onClick={() => onNavigateView('personal_study')}
                  className="mt-3 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
                >
                  上传第一份学习资料
                </button>
              </div>
            ) : (
              <div className="space-y-2">
                {recentStudyDocs.map((doc) => {
                  const pct = doc.totalNodes > 0 ? Math.round((doc.masteredNodes * 100) / doc.totalNodes) : 0
                  return (
                    <button
                      key={doc.id}
                      type="button"
                      onClick={() => onOpenStudyDoc(doc.id)}
                      className="flex w-full flex-col rounded-xl border border-[#f0f1f3] bg-[#fafafa]/70 p-3 text-left transition-colors hover:border-[#d4d4d8] hover:bg-white"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[13px] font-medium text-[#18181b]">{doc.title}</span>
                        <span className="shrink-0 rounded-md bg-[#eff6ff] px-1.5 py-0.5 text-[10.5px] font-medium uppercase text-[#1d4ed8]">
                          {doc.fileType}
                        </span>
                      </div>
                      <div className="mt-2 flex items-center justify-between text-[11px] text-[#71717a]">
                        <span>
                          {doc.totalNodes > 0
                            ? `已掌握 ${doc.masteredNodes}/${doc.totalNodes} 关`
                            : '待定制学习路线'}
                        </span>
                        <span>预计 {doc.estimatedMinutes} 分钟</span>
                      </div>
                      {doc.totalNodes > 0 && (
                        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#e4e5e9]">
                          <div className="h-full rounded-full bg-[#1d4ed8]" style={{ width: `${pct}%` }} />
                        </div>
                      )}
                    </button>
                  )
                })}
              </div>
            )}

            {(counts?.dueReviews ?? 0) > 0 && (
              <button
                type="button"
                onClick={() => onNavigateView('personal_study')}
                className="mt-3 flex w-full items-center justify-between rounded-xl border border-[#bfdbfe] bg-[#eff6ff] px-3.5 py-2.5 text-[12px] font-medium text-[#1d4ed8] transition-colors hover:bg-[#dbeafe]"
              >
                <span>今日有 {counts?.dueReviews} 张间隔复习微卡待巩固（约 3 分钟）</span>
                <ArrowRight size={14} aria-hidden />
              </button>
            )}
          </section>

          {/* 我现在有空 · 碎片行动推荐 */}
          <section className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <Coffee size={15} className="text-[#52525b]" aria-hidden />
                <h2 className="text-[14px] font-semibold text-[#18181b]">我现在有空</h2>
              </div>
              <div className="flex items-center gap-1">
                {[15, 30, 60].map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setFreeMinutes(m)}
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      freeMinutes === m
                        ? 'bg-[#18181b] text-white'
                        : 'bg-[#f4f4f5] text-[#52525b] hover:bg-[#e4e5e9]'
                    }`}
                  >
                    {m}分
                  </button>
                ))}
              </div>
            </div>

            {anytimePool.length === 0 ? (
              <p className="py-3 text-[12px] text-[#71717a]">
                「有空要做」里暂无 {freeMinutes} 分钟内可完成的事项。
              </p>
            ) : (
              <ul className="space-y-1.5">
                {anytimePool.slice(0, 3).map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-xl bg-[#fafafa] px-3 py-2"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[12.5px] font-medium text-[#18181b]">{item.title}</div>
                      <div className="text-[11px] text-[#71717a]">
                        约 {item.energyMinutes ?? 30} 分钟{item.goalTitle ? ` · ${item.goalTitle}` : ''}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={busyTodoId === item.id}
                      onClick={() => void handlePromoteAnytime(item)}
                      className="shrink-0 rounded-full border border-[#d4d4d8] bg-white px-2.5 py-1 text-[11px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                    >
                      就做这个
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
