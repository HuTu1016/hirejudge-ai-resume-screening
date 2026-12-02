import { useState, type MouseEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  Bot,
  Briefcase,
  Database,
  FileCheck2,
  FlaskConical,
  Layers,
  LayoutDashboard,
  Lock,
  Mail,
  Moon,
  ShieldCheck,
  Sun,
  Unlock,
} from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { AdminLoginPopoverBody } from '@/components/workbench/AdminLoginPopoverBody'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { cn } from '@/lib/utils'

interface LeftRailNavProps {
  queueActiveCount: number
  onFocusJobsSelector: () => void
}

/** 左一栏 48px 极简图标栏（EXPERIENCE.md §2.1） */
export function LeftRailNav({ queueActiveCount, onFocusJobsSelector }: LeftRailNavProps) {
  const queryClient = useQueryClient()
  const {
    role,
    darkMode,
    islandOpen,
    copilotOpen,
    setDarkMode,
    toggleIsland,
    setCopilotOpen,
    setSafetyDialogOpen,
    setEvalLabDialogOpen,
    setEmailOutboxDialogOpen,
    setTalentPoolDialogOpen,
    setOfferCenterDialogOpen,
    switchToBlindMode,
  } = useWorkbenchStore()

  const [popoverOpen, setPopoverOpen] = useState(false)
  const isHr = role === 'hr_admin'

  function handleRoleClick(e: MouseEvent<HTMLButtonElement>) {
    if (!isHr) {
      setPopoverOpen(true)
    } else {
      e.preventDefault()
      setPopoverOpen(false)
      switchToBlindMode(queryClient)
    }
  }

  return (
    <nav
      aria-label="主工作台图标导航"
      className="z-20 flex w-12 shrink-0 flex-col items-center justify-between border-r border-border-subtle bg-surface py-3 max-[420px]:w-10"
    >
      <div className="flex flex-col items-center gap-2">
        <a
          href="/"
          aria-label="返回智筛官网首页"
          title="返回智筛 3D 官网首页"
          className="flex h-8 w-8 items-center justify-center rounded-control border border-border-subtle bg-accent-soft text-accent transition-colors hover:border-border-control"
        >
          <Layers className="h-4 w-4" aria-hidden="true" />
        </a>

        <button
          type="button"
          aria-current="page"
          aria-label="筛选工作台"
          className="flex h-9 w-9 items-center justify-center rounded-control border border-calibrated-border bg-accent-soft text-accent transition-colors"
        >
          <LayoutDashboard className="h-4 w-4" aria-hidden="true" />
        </button>

        <button
          type="button"
          aria-label="打开 AI 招聘智能体副驾驶"
          title="AI 招聘智能体问答副驾驶（盲筛/HR 双视角）"
          aria-expanded={copilotOpen}
          onClick={() => setCopilotOpen(!copilotOpen)}
          className={cn(
            'flex h-9 w-9 items-center justify-center rounded-control border transition-colors',
            copilotOpen
              ? 'border-calibrated-border bg-accent-soft text-accent'
              : 'border-transparent text-ink-secondary hover:bg-surface-hover hover:text-ink-primary'
          )}
        >
          <Bot className="h-4 w-4" aria-hidden="true" />
        </button>

        {isHr && (
          <>
            <button
              type="button"
              aria-label="切换或配置岗位规则"
              onClick={onFocusJobsSelector}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <Briefcase className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="打开隐私安全舱"
              onClick={() => setSafetyDialogOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="打开评测门控实验室"
              title="评测门控实验室"
              onClick={() => setEvalLabDialogOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <FlaskConical className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="打开 QQ 邮箱发件记录箱"
              title="QQ 邮箱发件箱与邮件预览"
              onClick={() => setEmailOutboxDialogOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <Mail className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="打开企业人才库（防淘汰吃灰与跨岗复捞）"
              title="企业人才库（跨岗向量召回）"
              onClick={() => setTalentPoolDialogOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <Database className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="打开录用定薪审批与电子 Offer 中心"
              title="Offer 审批、催办与电子签发中心"
              onClick={() => setOfferCenterDialogOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
            >
              <FileCheck2 className="h-4 w-4" aria-hidden="true" />
            </button>
          </>
        )}
      </div>

      <div className="flex flex-col items-center gap-2">
        <button
          type="button"
          aria-label={`灵动岛解析队列（${queueActiveCount} 项进行中）`}
          aria-expanded={islandOpen}
          onClick={() => toggleIsland()}
          className={cn(
            'relative flex h-9 w-9 items-center justify-center rounded-control border transition-colors',
            islandOpen
              ? 'border-calibrated-border bg-accent-soft text-accent'
              : 'border-transparent text-ink-secondary hover:bg-surface-hover hover:text-ink-primary'
          )}
        >
          <Layers className="h-4 w-4" aria-hidden="true" />
          {queueActiveCount > 0 && (
            <span
              role="status"
              aria-atomic="true"
              className="tabular-nums-strict absolute right-0.5 top-0.5 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-accent px-1 text-[10px] font-semibold text-ink-on-accent"
            >
              {queueActiveCount}
              <span className="sr-only">解析队列当前 {queueActiveCount} 份简历处理中</span>
            </span>
          )}
        </button>

        <button
          type="button"
          aria-label={isHr ? '切换为亮色 Slate 模式' : '切换亮暗主题'}
          onClick={() => setDarkMode(!darkMode)}
          className="flex h-9 w-9 items-center justify-center rounded-control border border-transparent text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink-primary"
        >
          {darkMode ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
        </button>

        <Popover
          open={popoverOpen}
          onOpenChange={(next) => {
            if (next && isHr) {
              return
            }
            setPopoverOpen(next)
          }}
        >
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={isHr ? '退出管理员并切回面试官盲筛模式' : '登录 HR 管理员模式'}
              onClick={handleRoleClick}
              className={cn(
                'flex h-9 w-9 items-center justify-center rounded-control border transition-colors',
                isHr
                  ? 'border-admin-border bg-admin-bg text-admin-fg'
                  : 'border-blind-border bg-blind-bg text-blind-fg hover:border-border-control'
              )}
            >
              {isHr ? <Unlock className="h-4 w-4" aria-hidden="true" /> : <Lock className="h-4 w-4" aria-hidden="true" />}
            </button>
          </PopoverTrigger>
          <PopoverContent side="right" align="end" className="w-80">
            <AdminLoginPopoverBody
              onCancel={() => setPopoverOpen(false)}
              onSuccess={() => setPopoverOpen(false)}
            />
          </PopoverContent>
        </Popover>
      </div>
    </nav>
  )
}
