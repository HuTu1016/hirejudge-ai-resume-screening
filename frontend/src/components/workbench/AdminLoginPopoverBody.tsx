import * as React from 'react'
import { AlertTriangle, ShieldAlert } from 'lucide-react'
import { loginHrAdmin } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { Button } from '@/components/ui/button'

interface AdminLoginPopoverBodyProps {
  onCancel: () => void
  onSuccess: () => void
}

/**
 * 公网安全 HR 管理员身份登录表单（顶栏与左栏共用）：
 * - 调用 POST /api/v1/auth/login 校验账号密码并获取后端签发的 HS256 JWT；
 * - 严禁在前端源码硬编码或预填任何明文密码；令牌仅存纯内存，切回盲筛即吊销。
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
    <form onSubmit={handleSubmit} className="space-y-3">
      <div className="flex items-start gap-2">
        <ShieldAlert
          className="mt-0.5 h-4 w-4 shrink-0 text-warning-fg"
          strokeWidth={1.75}
          aria-hidden="true"
        />
        <div className="space-y-1">
          <p className="text-[13px] font-bold text-ink-primary">HR 管理员身份认证</p>
          <p className="text-xs leading-relaxed text-ink-secondary">
            通过服务端 JWT 签发认证后解锁实名 PII、岗位配置与批量筛选；切回盲筛时立即销毁内存令牌并服务端吊销。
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

      <div className="space-y-2">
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
            className="h-8 w-full rounded-control border border-border-control bg-surface px-2.5 text-xs text-ink-primary focus:border-border-focus"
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
            className="h-8 w-full rounded-control border border-border-control bg-surface px-2.5 text-xs text-ink-primary focus:border-border-focus"
          />
        </div>
      </div>

      <div className="flex justify-end gap-2 pt-1">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          保持盲筛
        </Button>
        <Button type="submit" variant="primary" size="sm" loading={isSubmitting}>
          验证并进入管理员模式
        </Button>
      </div>
    </form>
  )
}
