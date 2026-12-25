import * as React from 'react'
import { AlertTriangle, Compass, Lock } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { loginAccount, updateWorkbenchPreferences } from '@/api/hirejudge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { WorkbenchId } from '@/types/hirejudge'
import { WORKBENCH_REGISTRY } from '@/workbenches/registry'

interface ExclusiveWorkbenchAuthDialogProps {
  open: boolean
  targetWorkbench: WorkbenchId | null
  onOpenChange: (open: boolean) => void
  onAuthenticatedEnter: (workbenchId: WorkbenchId) => void
}

/**
 * 专属工作台身份验证与就地切号弹窗：
 * - 所有登录用户均可见「高瑞杰的工作台」入口；
 * - 非专属授权账号（非 admin）点击后弹出此窗，使用真实 /api/v1/auth/login 核验身份；
 * - 仅当登录账号具备该工作台访问权时才切换当前会话并直达工作台，杜绝前端伪放行。
 */
export function ExclusiveWorkbenchAuthDialog({
  open,
  targetWorkbench,
  onOpenChange,
  onAuthenticatedEnter,
}: ExclusiveWorkbenchAuthDialogProps) {
  const queryClient = useQueryClient()
  const { currentUser, setAuthenticatedSession, showToast } = useWorkbenchStore()
  const [username, setUsername] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)

  const meta = targetWorkbench ? WORKBENCH_REGISTRY[targetWorkbench] : WORKBENCH_REGISTRY.grj

  React.useEffect(() => {
    if (open) {
      setErrorMsg(null)
      setPassword('')
    }
  }, [open, targetWorkbench])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setErrorMsg(null)
    if (!username.trim() || !password) {
      setErrorMsg('请输入专属管理员账号与登录密码')
      return
    }
    const targetId: WorkbenchId = targetWorkbench ?? 'grj'
    setBusy(true)
    try {
      const res = await loginAccount({ username: username.trim(), password })
      if (!WORKBENCH_REGISTRY[targetId].allowedRoles.includes(res.systemRole)) {
        setErrorMsg(`账号「${res.username}」未开通「${meta.name}」专属权限，请使用开发者管理员账号登录`)
        return
      }
      setAuthenticatedSession(res.accessToken, {
        id: res.userId,
        username: res.username,
        displayName: res.displayName,
        department: res.department,
        systemRole: res.systemRole,
        blindView: false,
      })
      queryClient.clear()
      const nextEpoch = useWorkbenchStore.getState().viewEpoch
      void updateWorkbenchPreferences(
        { lastWorkbench: targetId },
        { roleMode: 'hr_admin', viewEpoch: nextEpoch }
      ).catch(() => {})
      onOpenChange(false)
      onAuthenticatedEnter(targetId)
      showToast(`身份核验通过，已进入「${meta.name}」`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '账号或密码校验失败，请重试')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[min(92vw,420px)]">
        <DialogHeader>
          <div className="mb-1 flex items-center gap-2.5">
            <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-[#ecfdf5] text-[#047857] ring-1 ring-inset ring-[#a7f3d0]">
              <Compass size={18} strokeWidth={2} aria-hidden />
            </span>
            <div>
              <DialogTitle className="text-[15.5px] leading-snug">
                验证进入「{meta.name}」
              </DialogTitle>
              <DialogDescription className="mt-0.5 text-[12px]">
                专属个人空间 · 需切换至授权管理员账号
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="rounded-xl border border-[#e4e5e9] bg-[#fafafa] px-3 py-2.5 text-[12px] leading-relaxed text-[#52525b]">
          <div className="flex items-start gap-2">
            <Lock size={14} className="mt-0.5 shrink-0 text-[#71717a]" aria-hidden />
            <p>
              当前登录账号为 <strong className="font-semibold text-[#18181b]">{currentUser?.displayName || currentUser?.username}</strong>，
              暂未开通该专属工作台权限。验证开发者管理员账号后将自动切换会话并直达工作台。
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label htmlFor="exclusive-wb-username" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
              专属管理员账号
            </label>
            <input
              id="exclusive-wb-username"
              type="text"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="例如 hr_admin"
              className="w-full rounded-xl border border-[#d4d4d8] bg-white px-3 py-2 text-[13px] text-[#18181b] outline-none transition-colors focus:border-[#18181b] focus:ring-2 focus:ring-[#18181b]/10"
            />
          </div>

          <div>
            <label htmlFor="exclusive-wb-password" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
              登录密码
            </label>
            <input
              id="exclusive-wb-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="请输入管理员密码"
              className="w-full rounded-xl border border-[#d4d4d8] bg-white px-3 py-2 text-[13px] text-[#18181b] outline-none transition-colors focus:border-[#18181b] focus:ring-2 focus:ring-[#18181b]/10"
            />
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[12px] text-[#b91c1c]"
            >
              <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="rounded-full border border-[#e4e5e9] bg-white px-3.5 py-1.5 text-[12.5px] font-medium text-[#52525b] transition-colors hover:bg-[#f4f4f5]"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy}
              className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12.5px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-50"
            >
              {busy ? '正在核验…' : '验证并进入'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
