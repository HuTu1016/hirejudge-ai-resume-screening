import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, FileCode2, Settings2, SlidersHorizontal, Sparkles } from 'lucide-react'
import { fetchPersonalActiveRules, fetchPersonalRules, updatePersonalRule } from '@/api/personal'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { PersonalActiveRulesSummary, PersonalScene } from '@/types/personal'

interface ActiveRulesPillProps {
  scene: PersonalScene
  liveOverride?: PersonalActiveRulesSummary | null
  onManageRules: () => void
}

/**
 * 顶部透明「本次生效约束」胶囊：
 * 直观展示当前场景下究竟套用了 ME.md、哪些场景规则包与多少条个人习惯，支持当场开关规则。
 */
export function ActiveRulesPill({ scene, liveOverride, onManageRules }: ActiveRulesPillProps) {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast } = useWorkbenchStore()
  const [open, setOpen] = React.useState(false)
  const [busyId, setBusyId] = React.useState<string | null>(null)
  const ctx = { roleMode: role, viewEpoch }

  const activeQuery = useQuery({
    queryKey: ['personalActiveRules', scene, viewEpoch],
    queryFn: ({ signal }) => fetchPersonalActiveRules(scene, { ...ctx, signal }),
  })

  const rulesQuery = useQuery({
    queryKey: ['personalRulesList', 'rule', viewEpoch],
    enabled: open,
    queryFn: ({ signal }) => fetchPersonalRules({ ...ctx, signal }, 'rule'),
  })

  const summary = liveOverride ?? activeQuery.data
  const badges = summary?.badges ?? []
  const activeCount =
    (summary?.constitutionEnabled ? 1 : 0) +
    (summary?.activeRuleCount ?? 0) +
    ((summary?.activeHabitCount ?? 0) > 0 ? 1 : 0)

  const labelText =
    activeCount === 0
      ? '未启用 .md 约束'
      : [
          summary?.constitutionEnabled ? 'ME.md' : null,
          summary && summary.activeRuleCount > 0 ? `${summary.activeRuleCount} 条规则` : null,
          summary && summary.activeHabitCount > 0 ? `${summary.activeHabitCount} 条习惯` : null,
        ]
          .filter(Boolean)
          .join(' + ')

  async function handleQuickToggle(ruleId: string, nextEnabled: boolean, name: string) {
    setBusyId(ruleId)
    try {
      await updatePersonalRule(ruleId, { enabled: nextEnabled }, ctx)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['personalActiveRules'] }),
        queryClient.invalidateQueries({ queryKey: ['personalRulesList'] }),
        queryClient.invalidateQueries({ queryKey: ['personalOverview'] }),
      ])
      showToast(nextEnabled ? `已启用规则「${name}」` : `已暂停规则「${name}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换规则状态失败')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11.5px] font-medium text-[#3f3f46] shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-colors hover:border-[#d4d4d8] hover:bg-[#fafafa] hover:text-[#18181b]"
          title="查看并管理当前生效的个人 .md 宪章、规则包与习惯"
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${activeCount > 0 ? 'bg-[#10b981]' : 'bg-[#a1a1aa]'}`}
            aria-hidden
          />
          <FileCode2 size={12.5} className="text-[#52525b]" aria-hidden />
          <span className="max-w-[200px] truncate">{labelText}</span>
        </button>
      </PopoverTrigger>

      <PopoverContent
        side="bottom"
        align="end"
        sideOffset={6}
        className="w-[310px] rounded-2xl border border-[#e4e5e9] bg-white p-3 shadow-[0_14px_38px_-10px_rgba(15,23,42,0.16)]"
      >
        <div className="flex items-center justify-between gap-2 pb-2">
          <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-[#18181b]">
            <SlidersHorizontal size={13.5} aria-hidden />
            <span>当前生效约束（仅本工作台）</span>
          </div>
          <span className="rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] text-[#52525b]">
            {scene === 'study' ? '学习工坊' : scene === 'todo' ? '待办规划' : 'AI 搭档'}
          </span>
        </div>

        {badges.length > 0 ? (
          <div className="space-y-1.5 border-y border-[#f0f1f3] py-2">
            {badges.map((b) => (
              <div
                key={`${b.kind}-${b.id}`}
                className="flex items-center justify-between gap-2 rounded-lg bg-[#fafafa] px-2.5 py-1.5 text-[12px]"
              >
                <span className="flex min-w-0 items-center gap-1.5 text-[#18181b]">
                  <Sparkles size={12} className="shrink-0 text-[#059669]" aria-hidden />
                  <span className="truncate font-medium">{b.name}</span>
                </span>
                <span className="shrink-0 text-[10.5px] text-[#71717a]">
                  {b.kind === 'constitution'
                    ? `v${b.version ?? 1}`
                    : b.kind === 'habit_group'
                      ? '自动注入'
                      : b.mode === 'always'
                        ? '始终'
                        : b.mode === 'scene'
                          ? '按场景'
                          : '点名'}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <div className="border-y border-[#f0f1f3] py-3 text-center text-[12px] text-[#71717a]">
            尚未配置个人宪章或启用规则包，AI 正按默认模式工作。
          </div>
        )}

        {rulesQuery.data && rulesQuery.data.length > 0 && (
          <div className="mt-2">
            <div className="mb-1.5 text-[11px] font-medium text-[#71717a]">快捷开关规则包</div>
            <div className="max-h-[150px] space-y-1 overflow-y-auto">
              {rulesQuery.data.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  disabled={busyId === r.id}
                  onClick={() => void handleQuickToggle(r.id, !r.enabled, r.name)}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] transition-colors hover:bg-[#f4f4f5] disabled:opacity-50"
                >
                  <span className="min-w-0 flex-1 truncate text-[#18181b]">{r.name}</span>
                  <span
                    className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                      r.enabled
                        ? 'border-[#18181b] bg-[#18181b] text-white'
                        : 'border-[#d4d4d8] bg-white text-transparent'
                    }`}
                  >
                    <Check size={11} aria-hidden />
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="mt-2.5 flex justify-end">
          <button
            type="button"
            onClick={() => {
              setOpen(false)
              onManageRules()
            }}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-3 py-1.5 text-[11.5px] font-medium text-white transition-colors hover:bg-[#27272a]"
          >
            <Settings2 size={12.5} aria-hidden />
            <span>前往「我的规则」定制</span>
          </button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
