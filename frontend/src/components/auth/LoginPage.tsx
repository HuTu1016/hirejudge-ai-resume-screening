import * as React from 'react'
import { AlertTriangle, ArrowLeft, ArrowRight } from 'lucide-react'
import { loginAccount } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import '@/styles/login.css'

type LoginLang = 'zh' | 'en'

const LOGIN_COPY = {
  zh: {
    backHome: '智筛产品介绍',
    eyebrow: 'OMNIWORK · 智能工作平台',
    artLine1: '智能办公底座，',
    artLine2: '多工作台协同。',
    artSub: '通用 AI 办公 · 智筛招聘工作台 · 企业知识库',
    watermark: 'OMNIWORK · MULTI-WORKBENCH',
    heading: '登录智能工作',
    subtitle: '使用企业分配的账号密码登录，自动匹配所属工作台',
    usernameLabel: '企业账号',
    usernamePlaceholder: '请输入企业账号',
    passwordLabel: '登录密码',
    passwordPlaceholder: '请输入账号密码',
    submit: '立即进入工作台',
    submitting: '正在验证身份…',
    emptyError: '请输入企业账号与登录密码',
    fallbackError: '登录失败，请核对账号与密码',
    welcomePrefix: '欢迎回来，',
  },
  en: {
    backHome: 'HireJudge Showcase',
    eyebrow: 'OMNIWORK · WORKSPACE PLATFORM',
    artLine1: 'One AI workspace,',
    artLine2: 'specialized workbenches.',
    artSub: 'General AI Work · HireJudge Screening · Shared Knowledge & RBAC',
    watermark: 'OMNIWORK · MULTI-WORKBENCH',
    heading: 'Sign in to OmniWork',
    subtitle: 'Authenticate with your enterprise credentials',
    usernameLabel: 'Account',
    usernamePlaceholder: 'Enter your username',
    passwordLabel: 'Password',
    passwordPlaceholder: 'Enter your password',
    submit: 'Enter Workspace',
    submitting: 'Signing in…',
    emptyError: 'Please enter both account and password',
    fallbackError: 'Sign in failed. Please check your credentials.',
    welcomePrefix: 'Welcome back, ',
  },
} as const

/**
 * 智筛 HireJudge 统一企业登录页：
 * 全屏曜石黑画廊 + 暖砂岩艺术字体简介 + 极简深色表单双栏企业通行证。
 */
export function LoginPage() {
  const { setAuthenticatedSession, showToast } = useWorkbenchStore()
  const [lang, setLang] = React.useState<LoginLang>(() => {
    try {
      const saved = window.localStorage.getItem('hirejudge_official_lang')
      if (saved === 'en' || saved === 'zh') return saved
    } catch {
      // 隐私模式忽略
    }
    return 'zh'
  })
  const [username, setUsername] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [submitting, setSubmitting] = React.useState(false)

  const t = LOGIN_COPY[lang]

  const switchLang = (next: LoginLang) => {
    setLang(next)
    try {
      window.localStorage.setItem('hirejudge_official_lang', next)
    } catch {
      // 忽略存储异常
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!username.trim() || !password) {
      setErrorMsg(t.emptyError)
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
        blindView: false,
      })
      if (window.location.pathname.startsWith('/login')) {
        window.history.replaceState(null, '', '/')
      }
      showToast(`${t.welcomePrefix}${res.displayName}`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : t.fallbackError)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="hj-login">
      <header className="hj-login-topbar">
        <a href="/" className="hj-login-brand">
          <span className="hj-login-brand-mark" aria-hidden="true" />
          <span>智能工作 · OmniWork</span>
        </a>

        <div className="hj-login-actions">
          <div className="hj-login-lang" role="group" aria-label="语言切换 / Language">
            <button
              type="button"
              className="hj-login-lang-btn"
              aria-pressed={lang === 'zh'}
              onClick={() => switchLang('zh')}
            >
              中
            </button>
            <button
              type="button"
              className="hj-login-lang-btn"
              aria-pressed={lang === 'en'}
              onClick={() => switchLang('en')}
            >
              EN
            </button>
          </div>

          <a href="/landing" className="hj-login-back">
            <ArrowLeft size={13} aria-hidden="true" />
            <span>{t.backHome}</span>
          </a>
        </div>
      </header>

      <main className="hj-login-stage">
        <section className="hj-login-card" aria-label={t.heading}>
          <div className="hj-login-editorial">
            <div className="hj-login-eyebrow">
              <span className="hj-login-eyebrow-dot" aria-hidden="true" />
              <span>{t.eyebrow}</span>
            </div>

            <div className="hj-login-art-wrap">
              <h1 className="hj-login-art-title">
                {t.artLine1}
                <span className="hj-login-art-accent">{t.artLine2}</span>
              </h1>
              <div className="hj-login-art-rule" aria-hidden="true" />
              <p className="hj-login-art-sub">{t.artSub}</p>
            </div>

            <div className="hj-login-watermark" aria-hidden="true">
              {t.watermark}
            </div>
          </div>

          <div className="hj-login-form-pane">
            <h2 className="hj-login-heading">{t.heading}</h2>
            <p className="hj-login-subtitle">{t.subtitle}</p>

            {errorMsg && (
              <div role="alert" className="hj-login-error">
                <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                <span>{errorMsg}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="hj-login-form" noValidate>
              <div className="hj-login-field">
                <label htmlFor="unified-login-username" className="hj-login-label">
                  {t.usernameLabel}
                </label>
                <input
                  id="unified-login-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  enterKeyHint="next"
                  required
                  autoFocus
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder={t.usernamePlaceholder}
                  className="hj-login-input"
                />
              </div>

              <div className="hj-login-field">
                <label htmlFor="unified-login-password" className="hj-login-label">
                  {t.passwordLabel}
                </label>
                <input
                  id="unified-login-password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  enterKeyHint="done"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={t.passwordPlaceholder}
                  className="hj-login-input"
                />
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="hj-login-submit"
              >
                {submitting ? (
                  <>
                    <span className="hj-login-spinner" aria-hidden="true" />
                    <span>{t.submitting}</span>
                  </>
                ) : (
                  <>
                    <span>{t.submit}</span>
                    <ArrowRight size={15} strokeWidth={2.2} aria-hidden="true" />
                  </>
                )}
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  )
}
