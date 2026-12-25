import * as React from 'react'
import { Briefcase, Check, ChevronRight, Compass, Lock, PlusSquare, Sparkles, X } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { WorkbenchCatalogItem, WorkbenchId } from '@/types/hirejudge'
import { WORKBENCH_REGISTRY } from '@/workbenches/registry'

interface WorkbenchSwitcherProps {
  activeWorkbench: WorkbenchId
  pinnedWorkbenches: WorkbenchId[]
  catalog?: WorkbenchCatalogItem[]
  collapsed: boolean
  onSelectWorkbench: (id: WorkbenchId) => void
  onRequestExclusiveAccess?: (id: WorkbenchId) => void
  onUnpinWorkbench: (id: WorkbenchId) => void
  onOpenCatalog: () => void
}

export function WorkbenchIconBadge({
  workbenchId,
  size = 'sm',
}: {
  workbenchId: WorkbenchId
  size?: 'sm' | 'md'
}) {
  const boxCls =
    size === 'md'
      ? 'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl'
      : 'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg'
  if (workbenchId === 'general') {
    return (
      <span
        className={`${boxCls} bg-[#18181b] text-white shadow-sm`}
        aria-hidden
      >
        <Sparkles size={size === 'md' ? 16 : 13} strokeWidth={2} />
      </span>
    )
  }
  if (workbenchId === 'grj') {
    return (
      <span
        className={`${boxCls} bg-[#ecfdf5] text-[#047857] ring-1 ring-inset ring-[#a7f3d0]`}
        aria-hidden
      >
        <Compass size={size === 'md' ? 16 : 13} strokeWidth={2} />
      </span>
    )
  }
  return (
    <span
      className={`${boxCls} bg-[#eff6ff] text-[#1d4ed8] ring-1 ring-inset ring-[#bfdbfe]`}
      aria-hidden
    >
      <Briefcase size={size === 'md' ? 16 : 13} strokeWidth={2} />
    </span>
  )
}

/**
 * 豆包工作风格左上角工作台切换器：
 * - 顶部显示当前工作台图标与名称 + `>` 箭头；
 * - 下拉展示默认台（不可移除）、已钉选垂直台（悬停显示 × 移除，附顶部 Undo 撤回）及「+ 更多工作台」。
 */
export function WorkbenchSwitcher({
  activeWorkbench,
  pinnedWorkbenches,
  catalog = [],
  collapsed,
  onSelectWorkbench,
  onRequestExclusiveAccess,
  onUnpinWorkbench,
  onOpenCatalog,
}: WorkbenchSwitcherProps) {
  const [open, setOpen] = React.useState(false)
  const current = WORKBENCH_REGISTRY[activeWorkbench]
  const lockedPublicEntries = catalog.filter(
    (item) => item.publicEntry && !item.accessible && !pinnedWorkbenches.includes(item.id)
  )

  const triggerButton = (
    <button
      type="button"
      className={collapsed ? 'workbench-trigger is-collapsed' : 'workbench-trigger'}
      aria-label={`当前工作台：${current.shortName}，点击切换工作台`}
      aria-expanded={open}
      aria-haspopup="menu"
    >
      <WorkbenchIconBadge workbenchId={activeWorkbench} />
      {!collapsed && (
        <>
          <span className="workbench-trigger-name">{current.shortName}</span>
          <ChevronRight
            size={14}
            className={`workbench-trigger-chevron${open ? ' is-open' : ''}`}
            aria-hidden
          />
        </>
      )}
    </button>
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      {collapsed ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>{triggerButton}</PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent
            side="right"
            sideOffset={8}
            className="rounded-full border-0 bg-[#18181b] px-2.5 py-1 text-[11.5px] font-medium text-white shadow-md"
          >
            {current.shortName}（点击切换）
          </TooltipContent>
        </Tooltip>
      ) : (
        <PopoverTrigger asChild>{triggerButton}</PopoverTrigger>
      )}

      <PopoverContent
        side={collapsed ? 'right' : 'bottom'}
        align="start"
        sideOffset={8}
        className="workbench-switcher-menu w-[248px] rounded-2xl border border-[#e4e5e9] bg-white p-1.5 shadow-[0_14px_38px_-10px_rgba(15,23,42,0.16),0_2px_8px_rgba(15,23,42,0.06)]"
      >
        <div role="menu" aria-label="切换工作台" className="space-y-0.5">
          {pinnedWorkbenches.map((wid) => {
            const meta = WORKBENCH_REGISTRY[wid]
            if (!meta) return null
            const isActive = wid === activeWorkbench
            return (
              <div
                key={wid}
                className={`group flex items-center gap-1 rounded-xl px-2 py-1.5 transition-colors ${
                  isActive ? 'bg-[#f4f4f5]' : 'hover:bg-[#f4f4f5]'
                }`}
              >
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={isActive}
                  onClick={() => {
                    setOpen(false)
                    onSelectWorkbench(wid)
                  }}
                  className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                >
                  <WorkbenchIconBadge workbenchId={wid} />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-[#18181b]">
                    {meta.shortName}
                  </span>
                  {meta.isDefault && (
                    <span className="shrink-0 rounded-md border border-[#e4e5e9] bg-white px-1.5 py-0.5 text-[10.5px] font-normal leading-none text-[#71717a]">
                      默认
                    </span>
                  )}
                </button>

                <div className="flex h-6 w-6 shrink-0 items-center justify-center">
                  {meta.removable ? (
                    <>
                      {isActive && (
                        <Check
                          size={15}
                          className="text-[#18181b] group-hover:hidden group-focus-within:hidden"
                          aria-hidden
                        />
                      )}
                      <button
                        type="button"
                        aria-label={`从切换列表移除 ${meta.shortName}`}
                        title="从切换列表移除（可在更多工作台中重新添加）"
                        onClick={(e) => {
                          e.stopPropagation()
                          setOpen(false)
                          onUnpinWorkbench(wid)
                        }}
                        className={`${
                          isActive
                            ? 'hidden group-hover:inline-flex group-focus-within:inline-flex'
                            : 'inline-flex opacity-60 group-hover:opacity-100'
                        } h-6 w-6 items-center justify-center rounded-md text-[#71717a] transition-colors hover:bg-[#e4e5e9] hover:text-[#18181b]`}
                      >
                        <X size={13.5} aria-hidden />
                      </button>
                    </>
                  ) : (
                    isActive && <Check size={15} className="text-[#18181b]" aria-hidden />
                  )}
                </div>
              </div>
            )
          })}

          {/* 全员可见的专属入口（非授权账号点击弹出专属身份验证切号弹窗） */}
          {lockedPublicEntries.map((item) => (
            <div
              key={item.id}
              className="group flex items-center gap-1 rounded-xl px-2 py-1.5 transition-colors hover:bg-[#f4f4f5]"
            >
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  onRequestExclusiveAccess?.(item.id)
                }}
                className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
              >
                <WorkbenchIconBadge workbenchId={item.id} />
                <span className="min-w-0 flex-1 truncate text-[13.5px] font-medium text-[#18181b]">
                  {item.shortName}
                </span>
                <span className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#d1fae5] bg-[#ecfdf5] px-1.5 py-0.5 text-[10.5px] font-medium leading-none text-[#047857]">
                  <Lock size={10} aria-hidden />
                  <span>{item.badge || '专属'}</span>
                </span>
              </button>
            </div>
          ))}
        </div>

        <div className="my-1.5 border-t border-[#f0f1f3]" />

        <button
          type="button"
          onClick={() => {
            setOpen(false)
            onOpenCatalog()
          }}
          className="flex w-full items-center gap-2.5 rounded-xl px-2 py-2 text-left text-[13.5px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
        >
          <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center text-[#3f3f46]" aria-hidden>
            <PlusSquare size={17} strokeWidth={1.75} />
          </span>
          <span>更多工作台</span>
        </button>
      </PopoverContent>
    </Popover>
  )
}
