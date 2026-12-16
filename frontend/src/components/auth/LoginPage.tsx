import * as React from 'react'
import { AlertTriangle, ArrowLeft, Lock, ShieldCheck } from 'lucide-react'
import { loginAccount } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { Button } from '@/components/ui/button'

const ROLE_SUMMARIES = [
  { role: '系统管理员', desc: '账号与权限配置、脱敏词库、系统评测与全量审计' },
  { role: '招聘 HR', desc: '岗位 JD 管理、简历筛选、按需解敏、约面发信与人才库' },
  { role: '业务面试官', desc: '仅看被分配岗位，底层强制盲筛，AI 出题与实名提交面评' },
  { role: '审批主管', desc: '查看负责岗位漏斗，专职完成 Offer 定薪审批与驳回' },
]

/**
 * 智筛 HireJudge 统一企业登录页（单一入口，按账号角色自动进入对应工作台与数据范围）。
 */
export function LoginPage() {
  const { setAuthenticatedSession, showToast } = useWorkbenchStore()
  const [username, setUsername] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [submitting, setSubmitting] = React.useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!username.trim() || !password) {
      setErrorMsg('请输入企业账号与登录密码')
      return
    }
    setSubmitting(true)
    try {
      const res = await loginAccount({ username: username.trim(), password })
      setAuthenticatedSession(res.accessToken, {
        id: res.userId,
        username: res.username,
        displayName: res.displayName,
        department: res.department,
        systemRole: res.systemRole,
        blindView: res.blindView,
      })
      if (window.location.pathname.startsWith('/login')) {
        window.history.replaceState(null, '', '/workbench')
      }
      showToast(`欢迎回来，${res.displayName}`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '登录失败，请核对账号与密码')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-dvh bg-[#fafafa] text-[#18181b] flex flex-col justify-between px-4 py-8">
      <div className="mx-auto w-full max-w-[420px] pt-6 sm:pt-12">
        <a
          href="/"
          className="mb-8 inline-flex items-center gap-1.5 text-xs font-medium text-[#71717a] transition-colors hover:text-[#18181b]"
        >
          <ArrowLeft size={13} aria-hidden />
          <span>返回智筛官网</span>
        </a>

        <div className="rounded-2xl border border-[#e4e5e9] bg-white p-7 shadow-[0_8px_30px_rgba(15,23,42,0.05)]">
          <div className="mb-6 flex items-center gap-3">
            <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-[#18181b] text-white">
              <ShieldCheck size={19} strokeWidth={1.8} aria-hidden />
            </span>
            <div>
              <h1 className="text-[18px] font-semibold tracking-tight text-[#18181b]">
                登录智筛 HireJudge
              </h1>
              <p className="mt-0.5 text-xs text-[#71717a]">
                统一企业账号入口，系统按角色自动匹配工作台权限
              </p>
            </div>
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-xl border border-[#fecaca] bg-[#fef2f2] px-3 py-2.5 text-xs text-[#b91c1c]"
            >
              <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden />
              <span>{errorMsg}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label
                htmlFor="unified-login-username"
                className="mb-1.5 block text-xs font-medium text-[#3f3f46]"
              >
                企业账号
              </label>
              <input
                id="unified-login-username"
                name="username"
                type="text"
                autoComplete="username"
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="请输入账号名"
                className="apple-input min-h-[40px] w-full px-3.5 text-[13px]"
              />
            </div>

            <div>
              <label
                htmlFor="unified-login-password"
                className="mb-1.5 block text-xs font-medium text-[#3f3f46]"
              >
                登录密码
              </label>
              <input
                id="unified-login-password"
                name="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="请输入登录密码"
                className="apple-input min-h-[40px] w-full px-3.5 text-[13px]"
              />
            </div>

            <Button
              type="submit"
              variant="primary"
              loading={submitting}
              className="w-full min-h-[40px] !bg-[#18181b] !text-white hover:!bg-[#27272a]"
            >
              <Lock size={14} className="mr-1.5" aria-hidden />
              <span>进入招聘工作台</span>
            </Button>
          </form>

          <div className="mt-6 border-t border-[#f0f1f3] pt-5">
            <div className="mb-2.5 text-[11px] font-medium text-[#71717a]">
              四类企业角色权限说明
            </div>
            <div className="space-y-2">
              {ROLE_SUMMARIES.map((item) => (
                <div
                  key={item.role}
                  className="flex items-baseline gap-2 text-[11.5px] leading-relaxed"
                >
                  <span className="shrink-0 rounded bg-[#f4f4f5] px-1.5 py-0.5 font-medium text-[#27272a]">
                    {item.role}
                  </span>
                  <span className="text-[#71717a]">{item.desc}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      <footer className="mt-8 text-center text-[11px] text-[#a1a1aa]">
        HireJudge 企业级 AI 招聘与合规盲筛系统 · 会话令牌仅保留于当前标签页，退出即刻吊销
      </footer>
    </div>
  )
}
