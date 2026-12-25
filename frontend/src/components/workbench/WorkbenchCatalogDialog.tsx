import { Check, FileCheck, GraduationCap, Lock, Plus, Scale } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { UpcomingWorkbenchItem, WorkbenchCatalogItem, WorkbenchId } from '@/types/hirejudge'
import { WorkbenchIconBadge } from './WorkbenchSwitcher'

interface WorkbenchCatalogDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  catalog: WorkbenchCatalogItem[]
  upcoming: UpcomingWorkbenchItem[]
  activeWorkbench: WorkbenchId
  pinnedWorkbenches: WorkbenchId[]
  busy?: boolean
  onOpenWorkbench: (id: WorkbenchId) => void
  onPinAndOpen: (id: WorkbenchId) => void
  onUnpinWorkbench: (id: WorkbenchId) => void
  onRequestExclusiveAccess?: (id: WorkbenchId) => void
}

function UpcomingIcon({ icon }: { icon: string }) {
  if (icon === 'graduation-cap') return <GraduationCap size={16} strokeWidth={1.8} aria-hidden />
  if (icon === 'scale') return <Scale size={16} strokeWidth={1.8} aria-hidden />
  return <FileCheck size={16} strokeWidth={1.8} aria-hidden />
}

/**
 * 「+ 更多工作台」目录弹窗：
 * - 上半区：真实已上线工作台（一键添加/打开/移除；无权限账号展示清晰说明而非伪按钮）；
 * - 下半区：克制灰态只读预告卡片（无不可点伪按钮，直观呈现多垂直工作台延展架构）。
 */
export function WorkbenchCatalogDialog({
  open,
  onOpenChange,
  catalog,
  upcoming,
  activeWorkbench,
  pinnedWorkbenches,
  busy = false,
  onOpenWorkbench,
  onPinAndOpen,
  onUnpinWorkbench,
  onRequestExclusiveAccess,
}: WorkbenchCatalogDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[min(92vw,640px)]">
        <DialogHeader>
          <DialogTitle>工作台目录</DialogTitle>
          <DialogDescription>
            按当前业务场景挂载专属工作台；不同工作台的对话记录与工具能力相互隔离，企业知识库全平台共享。
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-5">
          {/* 上半区：已上线可用工作台 */}
          <section aria-label="可用工作台">
            <div className="mb-2.5 flex items-center justify-between">
              <h3 className="text-[12px] font-semibold tracking-wide text-[#52525b]">已上线工作台</h3>
              <span className="text-[11.5px] text-[#71717a]">
                已挂载 {pinnedWorkbenches.length} 个
              </span>
            </div>

            <div className="grid gap-2.5">
              {catalog.map((item) => {
                const isPinned = pinnedWorkbenches.includes(item.id)
                const isActive = activeWorkbench === item.id
                return (
                  <div
                    key={item.id}
                    className={`flex flex-wrap items-start justify-between gap-3 rounded-2xl border p-3.5 transition-colors ${
                      isActive
                        ? 'border-[#18181b]/25 bg-[#fafafa]'
                        : 'border-[#e4e5e9] bg-white'
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <WorkbenchIconBadge workbenchId={item.id} size="md" />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[13.5px] font-semibold text-[#18181b]">
                            {item.name}
                          </span>
                          {item.isDefault && (
                            <span className="rounded-md border border-[#e4e5e9] bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] font-medium text-[#52525b]">
                              默认底座
                            </span>
                          )}
                          {isActive && (
                            <span className="rounded-md bg-[#18181b] px-1.5 py-0.5 text-[10.5px] font-medium text-white">
                              当前所在
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-[12px] leading-relaxed text-[#52525b]">
                          {item.description}
                        </p>
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5 self-center">
                      {!item.accessible ? (
                        item.publicEntry && onRequestExclusiveAccess ? (
                          <button
                            type="button"
                            onClick={() => {
                              onOpenChange(false)
                              onRequestExclusiveAccess(item.id)
                            }}
                            className="inline-flex items-center gap-1.5 rounded-full border border-[#a7f3d0] bg-[#ecfdf5] px-3 py-1.5 text-[12px] font-medium text-[#047857] transition-colors hover:bg-[#d1fae5]"
                          >
                            <Lock size={12} aria-hidden />
                            <span>验证进入</span>
                          </button>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-[#fafafa] px-2.5 py-1 text-[11.5px] text-[#71717a]">
                            <Lock size={12} aria-hidden />
                            <span>需管理员开通</span>
                          </span>
                        )
                      ) : item.isDefault ? (
                        <button
                          type="button"
                          disabled={busy || isActive}
                          onClick={() => {
                            onOpenWorkbench(item.id)
                            onOpenChange(false)
                          }}
                          className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5] disabled:opacity-50"
                        >
                          {isActive ? (
                            <>
                              <Check size={13} aria-hidden />
                              <span>使用中</span>
                            </>
                          ) : (
                            <span>进入</span>
                          )}
                        </button>
                      ) : isPinned ? (
                        <>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => onUnpinWorkbench(item.id)}
                            className="rounded-full border border-[#e4e5e9] bg-white px-2.5 py-1.5 text-[12px] font-medium text-[#52525b] transition-colors hover:bg-[#fef2f2] hover:text-[#b91c1c] hover:border-[#fecaca]"
                          >
                            移除
                          </button>
                          <button
                            type="button"
                            disabled={busy || isActive}
                            onClick={() => {
                              onOpenWorkbench(item.id)
                              onOpenChange(false)
                            }}
                            className="inline-flex items-center gap-1 rounded-full bg-[#18181b] px-3 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-50"
                          >
                            {isActive ? '使用中' : '打开'}
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            onPinAndOpen(item.id)
                            onOpenChange(false)
                          }}
                          className="inline-flex items-center gap-1 rounded-full bg-[#18181b] px-3 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-50"
                        >
                          <Plus size={13} aria-hidden />
                          <span>添加并打开</span>
                        </button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          </section>

          {/* 下半区：克制灰态规划预告（只读展示，不放不可点击的伪按钮） */}
          {upcoming.length > 0 && (
            <section aria-label="规划中的垂直工作台">
              <div className="mb-2.5 flex items-center justify-between">
                <h3 className="text-[12px] font-semibold tracking-wide text-[#71717a]">
                  即将推出
                </h3>
                <span className="text-[11px] text-[#a1a1aa]">按同一工作台契约持续扩展</span>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                {upcoming.map((u) => (
                  <div
                    key={u.id}
                    className="rounded-xl border border-dashed border-[#e4e5e9] bg-[#fafafa]/80 p-3 text-[#71717a]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[#e4e5e9] bg-white text-[#71717a]">
                        <UpcomingIcon icon={u.icon} />
                      </span>
                      <span className="rounded-full bg-[#f4f4f5] px-2 py-0.5 text-[10px] font-medium text-[#71717a]">
                        规划中
                      </span>
                    </div>
                    <div className="mt-2.5 text-[12.5px] font-semibold text-[#52525b]">
                      {u.name}
                    </div>
                    <p className="mt-1 text-[11.5px] leading-relaxed text-[#71717a]">
                      {u.description}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
