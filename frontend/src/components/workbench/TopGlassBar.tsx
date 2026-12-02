import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  Bot,
  Database,
  Eye,
  FileCheck2,
  Layers,
  LayoutDashboard,
  Lock,
  Moon,
  PanelLeft,
  ShieldCheck,
  Sun,
  type LucideIcon,
} from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { AdminLoginPopoverBody } from '@/components/workbench/AdminLoginPopoverBody'
import { ModelPoolStatusBadge } from '@/components/workbench/ModelPoolStatusBadge'
import { useWorkbenchStore, type WorkspaceView } from '@/stores/workbench-store'
import { cn } from '@/lib/utils'

interface TopGlassBarProps {
  queueActiveCount: number
}

interface NavTabItem {
  id: WorkspaceView
  label: string
  icon: LucideIcon
  adminOnly?: boolean
}

const WORKSPACE_TABS: NavTabItem[] = [
  { id: 'screening', label: '筛选看板', icon: LayoutDashboard },
  { id: 'talent_pool', label: '企业人才库', icon: Database, adminOnly: true },
  { id: 'offers', label: 'Offer 与发件', icon: FileCheck2, adminOnly: true },
  { id: 'governance', label: '安全与评测', icon: ShieldCheck },
]

/** 顶部单行悬浮毛玻璃导航壳体（Apple macOS Tahoe 风格，严格控制单行 <= 56px） */
export function TopGlassBar({ queueActiveCount }: TopGlassBarProps) {
  const queryClient = useQueryClient()
  const {
    role,
    darkMode,
    activeWorkspaceView,
    sidebarCollapsed,
    islandOpen,
    copilotOpen,
    setDarkMode,
    setActiveWorkspaceView,
    setSidebarCollapsed,
    toggleIsland,
    setCopilotOpen,
    switchToBlindMode,
  } = useWorkbenchStore()

  const [rolePopoverOpen, setRolePopoverOpen] = React.useState(false)
  const isHr = role === 'hr_admin'

  const visibleTabs = React.useMemo(
    () => WORKSPACE_TABS.filter((tab) => !tab.adminOnly || isHr),
    [isHr]
  )

  const handleSelectView = (view: WorkspaceView) => {
    if (view === activeWorkspaceView) return
    const docWithVt = document as Document & {
      startViewTransition?: (cb: () => void) => void
    }
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (!reduced && typeof docWithVt.startViewTransition === 'function') {
      docWithVt.startViewTransition(() => {
        setActiveWorkspaceView(view)
      })
    } else {
      setActiveWorkspaceView(view)
    }
  }

  return (
    <header
      aria-label="智筛工作台全局毛玻璃导航栏"
      className="glass-chrome sticky top-0 z-30 shrink-0 border-b"
    >
      <div className="mx-auto flex min-h-[54px] max-w-[1680px] items-center justify-between gap-3 px-4 sm:px-6">
        {/* 左侧：品牌标识 + 侧栏折叠开关 */}
        <div className="flex shrink-0 items-center gap-2">
          <a
            href="/"
            aria-label="返回智筛官网首页"
            title="返回智筛官网首页"
            className="group inline-flex items-center gap-2 rounded-full py-1 pl-1 pr-2.5 transition-colors hover:bg-elevated-muted/70"
          >
            <span
              aria-hidden="true"
              className="flex h-7 w-7 items-center justify-center rounded-[9px] bg-accent text-ink-on-accent shadow-[0_2px_8px_rgba(0,113,227,0.32)] transition-transform duration-200 group-hover:scale-[1.04]"
            >
              <Layers className="h-3.5 w-3.5" strokeWidth={2} />
            </span>
            <span className="text-[14px] font-semibold tracking-tight text-ink-primary">
              智筛
            </span>
            <span className="hidden font-mono text-[11px] font-medium text-ink-muted 2xl:inline">
              HireJudge
            </span>
          </a>

          {activeWorkspaceView === 'screening' && (
            <button
              type="button"
              onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
              aria-label={sidebarCollapsed ? '展开岗位与权重侧栏' : '收起岗位与权重侧栏'}
              aria-pressed={!sidebarCollapsed}
              title={sidebarCollapsed ? '展开岗位规则侧栏' : '收起岗位规则侧栏'}
              className={cn(
                'hidden h-8 w-8 items-center justify-center rounded-full border transition-colors xl:inline-flex',
                sidebarCollapsed
                  ? 'border-border-subtle bg-surface text-ink-secondary hover:text-ink-primary'
                  : 'border-transparent text-ink-secondary hover:bg-elevated-muted/75 hover:text-ink-primary'
              )}
            >
              <PanelLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            </button>
          )}
        </div>

        {/* 中部：Apple 分段胶囊工作域导航 */}
        <nav
          aria-label="一级工作视图切换"
          className="apple-segmented flex items-center gap-0.5 overflow-x-auto"
        >
          {visibleTabs.map((tab) => {
            const Icon = tab.icon
            const active = activeWorkspaceView === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                data-testid={`workspace-nav-${tab.id}`}
                aria-current={active ? 'page' : undefined}
                onClick={() => handleSelectView(tab.id)}
                className={cn(
                  'apple-segmented-item inline-flex min-h-[30px] shrink-0 items-center gap-1.5 whitespace-nowrap px-3.5 py-1 text-xs font-medium',
                  active ? 'text-ink-primary font-semibold' : 'text-ink-secondary hover:text-ink-primary'
                )}
              >
                <Icon
                  className={cn('h-3.5 w-3.5 shrink-0', active ? 'text-accent' : 'text-ink-muted')}
                  strokeWidth={1.85}
                  aria-hidden="true"
                />
                <span>{tab.label}</span>
              </button>
            )
          })}
        </nav>

        {/* 右侧：状态监控、灵动队列胶囊、AI 副驾驶、主题与双视角切换 */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <div className="hidden lg:block">
            <ModelPoolStatusBadge />
          </div>

          {/* 灵动队列胶囊 */}
          <button
            type="button"
            data-testid="queue-island-trigger"
            aria-label={`灵动解析队列（${queueActiveCount} 项进行中）`}
            aria-expanded={islandOpen}
            onClick={() => toggleIsland()}
            className={cn(
              'relative inline-flex min-h-[32px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all',
              islandOpen
                ? 'border-calibrated-border bg-accent-soft text-accent'
                : 'border-border-subtle bg-surface/80 text-ink-secondary hover:border-border-control hover:text-ink-primary'
            )}
          >
            <Layers className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span className="hidden sm:inline">队列</span>
            {queueActiveCount > 0 && (
              <span
                role="status"
                aria-atomic="true"
                className="tabular-nums-strict inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-accent px-1 text-[10px] font-semibold text-ink-on-accent"
              >
                {queueActiveCount}
              </span>
            )}
          </button>

          {/* AI 招聘智能体问答副驾驶 */}
          <button
            type="button"
            data-testid="copilot-toggle-btn"
            aria-label="切换 AI 招聘智能体副驾驶"
            aria-expanded={copilotOpen}
            onClick={() => setCopilotOpen(!copilotOpen)}
            className={cn(
              'inline-flex min-h-[32px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all',
              copilotOpen
                ? 'border-transparent bg-accent text-ink-on-accent shadow-[0_2px_10px_rgba(0,113,227,0.3)]'
                : 'border-border-subtle bg-surface/80 text-ink-primary hover:border-border-control hover:bg-surface'
            )}
          >
            <Bot className="h-3.5 w-3.5 shrink-0" strokeWidth={1.85} aria-hidden="true" />
            <span className="hidden md:inline">AI 助手</span>
          </button>

          {/* 亮/暗主题切换 */}
          <button
            type="button"
            data-testid="theme-toggle-btn"
            aria-label={darkMode ? '切换至浅色纸面模式' : '切换至深色暗夜模式'}
            title={darkMode ? '浅色模式' : '深色模式'}
            onClick={() => setDarkMode(!darkMode)}
            className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-border-subtle bg-surface/80 text-ink-secondary transition-colors hover:border-border-control hover:text-ink-primary"
          >
            {darkMode ? (
              <Sun className="h-3.5 w-3.5" strokeWidth={1.85} aria-hidden="true" />
            ) : (
              <Moon className="h-3.5 w-3.5" strokeWidth={1.85} aria-hidden="true" />
            )}
          </button>

          {/* 权限视角胶囊 */}
          {isHr ? (
            <button
              type="button"
              data-testid="switch-to-blind-btn"
              onClick={() => switchToBlindMode(queryClient)}
              className="inline-flex min-h-[32px] items-center gap-1.5 rounded-full border border-admin-border bg-admin-bg px-3 py-1 text-xs font-semibold text-admin-fg transition-colors hover:bg-warning-bg-hover"
            >
              <Eye className="h-3.5 w-3.5 shrink-0" strokeWidth={1.85} aria-hidden="true" />
              <span className="hidden sm:inline">HR 管理员 · 切回盲筛</span>
              <span className="sm:hidden">切盲筛</span>
            </button>
          ) : (
            <Popover open={rolePopoverOpen} onOpenChange={setRolePopoverOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  data-testid="enter-admin-trigger"
                  className="inline-flex min-h-[32px] items-center gap-1.5 rounded-full border border-blind-border bg-blind-bg px-3 py-1 text-xs font-medium text-blind-fg transition-colors hover:border-border-control hover:text-ink-primary"
                >
                  <Lock className="h-3.5 w-3.5 shrink-0" strokeWidth={1.85} aria-hidden="true" />
                  <span className="hidden sm:inline">面试官盲筛</span>
                </button>
              </PopoverTrigger>
              <PopoverContent align="end" className="w-80">
                <AdminLoginPopoverBody
                  onCancel={() => setRolePopoverOpen(false)}
                  onSuccess={() => setRolePopoverOpen(false)}
                />
              </PopoverContent>
            </Popover>
          )}
        </div>
      </div>
    </header>
  )
}
