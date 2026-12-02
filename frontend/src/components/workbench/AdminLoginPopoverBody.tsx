import * as React from 'react'
import { AlertTriangle, ShieldCheck } from 'lucide-react'
import { loginHrAdmin } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { Button } from '@/components/ui/button'

interface AdminLoginPopoverBodyProps {
  onCancel: () => void
  onSuccess: () => void
}

/**
 * HR 管理员身份登录表单（JWT 仅存内存，切回盲筛即服务端吊销）
 */
export function AdminLoginPopoverBody({ onCancel, onSuccess }: AdminLoginPopoverBodyProps) {
  const { confirmEnterAdmin } = useWorkbenchStore()
  const [username, setUsername] = React.useState('hr_admin')
  const [password, setPassword] = React.useState('')
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = React.useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!username.trim() || !password) {
      setErrorMsg('请输入管理员账号与密码')
      return
    }
    setIsSubmitting(true)
    try {
      const res = await loginHrAdmin({ username: username.trim(), password })
      confirmEnterAdmin(res.accessToken, res.username)
      setPassword('')
      onSuccess()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '登录认证失败，请核对凭证')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3.5">
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-admin-bg text-admin-fg">
          <ShieldCheck className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
        </span>
        <div className="space-y-0.5">
          <p className="text-[13px] font-semibold text-ink-primary">进入 HR 管理员视角</p>
          <p className="text-[11px] leading-relaxed text-ink-secondary">
            验证后解锁岗位配置、简历上传、人才库、Offer 审批与按需解敏；切回盲筛即毫秒级销毁令牌。
          </p>
        </div>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="flex items-start gap-1.5 rounded-control border border-danger-border bg-danger-bg px-2.5 py-2 text-xs text-danger-fg"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="space-y-2.5">
        <div>
          <label htmlFor="admin-login-username" className="mb-1 block text-[11px] font-medium text-ink-secondary">
            管理员账号
          </label>
          <input
            id="admin-login-username"
            name="username"
            type="text"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="请输入管理员账号"
            className="apple-input min-h-[34px] w-full px-3 text-xs"
          />
        </div>
        <div>
          <label htmlFor="admin-login-password" className="mb-1 block text-[11px] font-medium text-ink-secondary">
            管理员密码
          </label>
          <input
            id="admin-login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="请输入管理员口令"
            className="apple-input min-h-[34px] w-full px-3 text-xs"
          />
        </div>
      </div>

      <div className="flex justify-end gap-2 pt-1">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          保持盲筛
        </Button>
        <Button type="submit" variant="primary" size="sm" loading={isSubmitting}>
          认证并进入
        </Button>
      </div>
    </form>
  )
}
