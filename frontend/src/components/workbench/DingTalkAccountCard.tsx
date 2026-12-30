import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, Copy, ExternalLink, Link2, Loader2, RefreshCw, Unlink } from 'lucide-react'
import { resolveApiUrl } from '@/api/client'
import {
  type AuthContext,
  fetchDingTalkStatus,
  fetchLarkStatus,
  fetchWeComStatus,
  logoutDingTalk,
  logoutLark,
  logoutWeCom,
  startDingTalkLogin,
  startLarkLogin,
  startWeComLogin,
} from '@/api/hirejudge'
import type { DingTalkBindingStatus } from '@/types/hirejudge'

type ProviderKey = 'lark' | 'dingtalk' | 'wecom'

interface ProviderConfig {
  key: ProviderKey
  label: string
  scanAppName: string
  accentBg: string
  accentText: string
  fetchStatus: (ctx: AuthContext, sessionId?: string) => Promise<DingTalkBindingStatus>
  startLogin: (ctx: AuthContext) => Promise<{
    sessionId: string
    mode?: string
    stepHint?: string | null
    verificationUrl: string
    userCode?: string | null
    expiresIn: number
    qrImageUrl?: string
    markdownQr?: string
  }>
  logout: (ctx: AuthContext) => Promise<{ ok: boolean; disconnected: boolean; message: string }>
}

const PROVIDERS: ProviderConfig[] = [
  {
    key: 'lark',
    label: '飞书',
    scanAppName: '手机飞书',
    accentBg: 'bg-[#eef2ff]',
    accentText: 'text-[#4f46e5]',
    fetchStatus: (ctx, sid = '') => fetchLarkStatus(ctx, sid),
    startLogin: (ctx) => startLarkLogin(ctx, 'all'),
    logout: (ctx) => logoutLark(ctx),
  },
  {
    key: 'dingtalk',
    label: '钉钉',
    scanAppName: '手机钉钉',
    accentBg: 'bg-[#eff6ff]',
    accentText: 'text-[#2563eb]',
    fetchStatus: (ctx, sid = '') => fetchDingTalkStatus(ctx, sid),
    startLogin: (ctx) => startDingTalkLogin(ctx, false),
    logout: (ctx) => logoutDingTalk(ctx),
  },
  {
    key: 'wecom',
    label: '企业微信',
    scanAppName: '手机企业微信',
    accentBg: 'bg-[#ecfdf5]',
    accentText: 'text-[#059669]',
    fetchStatus: (ctx, sid = '') => fetchWeComStatus(ctx, sid),
    startLogin: (ctx) => startWeComLogin(ctx),
    logout: (ctx) => logoutWeCom(ctx),
  },
]

interface SingleProviderPanelProps {
  cfg: ProviderConfig
  authCtx: AuthContext
  active: boolean
  onNotify?: (msg: string) => void
}

function SingleProviderPanel({ cfg, authCtx, active, onNotify }: SingleProviderPanelProps) {
  const [status, setStatus] = useState<DingTalkBindingStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [starting, setStarting] = useState(false)
  const [disconnecting, setDisconnecting] = useState(false)
  const [confirmUnbind, setConfirmUnbind] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [copiedState, setCopiedState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const [copyStatusText, setCopyStatusText] = useState('')
  const copyTimerRef = useRef<number | null>(null)

  const pending = status?.pendingLogin ?? null
  const pendingSessionId = pending?.sessionId || ''

  const loadStatus = useCallback(
    async (sessionId = '', silent = false) => {
      if (!silent) setLoading(true)
      setErrorMsg(null)
      try {
        const res = await cfg.fetchStatus(authCtx, sessionId)
        setStatus(res)
        if (res.connected) {
          setConfirmUnbind(false)
        }
      } catch (err) {
        if (!silent) {
          setErrorMsg(err instanceof Error ? err.message : `暂时无法获取${cfg.label}连接状态，请稍后重试`)
        }
      } finally {
        if (!silent) setLoading(false)
      }
    },
    [authCtx, cfg]
  )

  useEffect(() => {
    if (!active) {
      setConfirmUnbind(false)
      return
    }
    void loadStatus('', false)
  }, [active, loadStatus])

  useEffect(() => {
    if (!active || !pendingSessionId || status?.connected) return
    const timer = window.setInterval(() => {
      void loadStatus(pendingSessionId, true)
    }, 4000)
    return () => window.clearInterval(timer)
  }, [active, pendingSessionId, status?.connected, loadStatus])

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current)
      }
    }
  }, [])

  const handleStartLogin = async () => {
    setStarting(true)
    setErrorMsg(null)
    try {
      const started = await cfg.startLogin(authCtx)
      setStatus((prev) => ({
        ok: true,
        installed: true,
        connected: false,
        status: 'pending',
        accountLabel: prev?.accountLabel || '',
        orgName: prev?.orgName || '',
        corpId: prev?.corpId || '',
        externalUserId: prev?.externalUserId || '',
        pendingLogin: {
          sessionId: started.sessionId,
          mode: started.mode,
          status: 'awaiting_scan',
          stepHint: started.stepHint,
          verificationUrl: started.verificationUrl,
          userCode: started.userCode,
          expiresIn: started.expiresIn,
          qrImageUrl: started.qrImageUrl,
          markdownQr: started.markdownQr,
        },
      }))
      onNotify?.(`已生成您的专属${cfg.label}扫码二维码，请在${cfg.scanAppName}中确认授权`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `发起${cfg.label}扫码授权失败，请稍后重试`)
    } finally {
      setStarting(false)
    }
  }

  const handleLogout = async () => {
    setDisconnecting(true)
    setErrorMsg(null)
    try {
      await cfg.logout(authCtx)
      setConfirmUnbind(false)
      await loadStatus('', false)
      onNotify?.(`已断开您的${cfg.label}连接并清除个人凭据缓存`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `断开${cfg.label}连接失败，请稍后重试`)
    } finally {
      setDisconnecting(false)
    }
  }

  const handleCopyCode = async (code: string) => {
    if (!code) return
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current)
    }
    try {
      await navigator.clipboard.writeText(code)
      setCopiedState('copied')
      setCopyStatusText('已复制')
    } catch {
      setCopiedState('failed')
      setCopyStatusText('复制失败')
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopiedState('idle')
      setCopyStatusText('')
    }, 2000)
  }

  const connected = Boolean(status?.connected)
  const installed = status?.installed !== false

  return (
    <div
      data-testid={`cli-binding-${cfg.key}`}
      className="rounded-xl border border-[#e4e5e9] bg-white p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex h-6 w-6 items-center justify-center rounded-lg ${cfg.accentBg} ${cfg.accentText}`}
          >
            <Link2 size={13} aria-hidden />
          </span>
          <div className="text-xs font-semibold text-[#18181b]">{cfg.label}</div>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
              connected
                ? 'bg-[#ecfdf5] text-[#047857]'
                : pending
                  ? 'bg-[#eff6ff] text-[#1d4ed8]'
                  : 'bg-[#f4f4f5] text-[#52525b]'
            }`}
          >
            {loading && !status
              ? '检查中…'
              : connected
                ? '已连接'
                : pending
                  ? '待扫码'
                  : installed
                    ? '未连接'
                    : '未就绪'}
          </span>
          {installed && !connected && !pending ? (
            <button
              type="button"
              onClick={() => void handleStartLogin()}
              disabled={starting || loading}
              className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#18181b] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#27272a] disabled:opacity-60"
            >
              {starting ? <Loader2 size={11} className="animate-spin" aria-hidden /> : null}
              <span>扫码连接</span>
            </button>
          ) : null}
        </div>
      </div>

      {errorMsg ? (
        <div className="mt-2 rounded-lg border border-[#fecaca] bg-[#fef2f2] px-2.5 py-1.5 text-[11px] leading-relaxed text-[#b91c1c]">
          {errorMsg}
        </div>
      ) : null}

      {!installed ? (
        <p className="mt-2 text-[11px] leading-relaxed text-[#71717a]">
          当前运行环境尚未安装{cfg.label}协同组件，请联系管理员启用，不影响其他办公功能。
        </p>
      ) : connected ? (
        <div className="mt-2 space-y-2">
          <div className="rounded-lg bg-[#fafafa] px-2.5 py-1.5 text-[11px] text-[#3f3f46]">
            已绑定：{status?.accountLabel || status?.orgName || `当前个人${cfg.label}账号`}
          </div>
          {!confirmUnbind ? (
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => void loadStatus('', false)}
                disabled={loading}
                className="inline-flex items-center gap-1 rounded-lg border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11px] font-medium text-[#52525b] hover:bg-[#f4f4f5] disabled:opacity-50"
              >
                <RefreshCw size={11} className={loading ? 'animate-spin' : ''} aria-hidden />
                <span>刷新状态</span>
              </button>
              <button
                type="button"
                onClick={() => setConfirmUnbind(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-[#fecaca] bg-[#fff5f5] px-2.5 py-1 text-[11px] font-medium text-[#b91c1c] hover:bg-[#fee2e2]"
              >
                <Unlink size={11} aria-hidden />
                <span>断开{cfg.label}</span>
              </button>
            </div>
          ) : (
            <div className="rounded-lg border border-[#fecaca] bg-[#fef2f2] p-2.5">
              <p className="text-[11px] leading-relaxed text-[#991b1b]">
                断开后将立即退出并清除您本人的{cfg.label}授权凭据，后续使用需重新扫码。确认继续吗？
              </p>
              <div className="mt-2 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmUnbind(false)}
                  disabled={disconnecting}
                  className="rounded-lg border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11px] font-medium text-[#52525b] hover:bg-[#f4f4f5]"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={() => void handleLogout()}
                  disabled={disconnecting}
                  className="inline-flex items-center gap-1 rounded-lg bg-[#dc2626] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#b91c1c] disabled:opacity-60"
                >
                  {disconnecting ? <Loader2 size={11} className="animate-spin" aria-hidden /> : null}
                  <span>确认断开</span>
                </button>
              </div>
            </div>
          )}
        </div>
      ) : pending ? (
        <div className="mt-2.5 space-y-2">
          {pending.qrImageUrl ? (
            <div className="flex flex-col items-center rounded-lg border border-[#e4e5e9] bg-[#fafafa] p-2.5">
              <img
                src={resolveApiUrl(pending.qrImageUrl)}
                alt={`${cfg.label}扫码授权二维码`}
                className="h-36 w-36 rounded-md bg-white p-1 object-contain shadow-xs"
              />
              <span className="mt-1.5 text-center text-[11px] text-[#52525b]">
                {pending.stepHint || `请使用${cfg.scanAppName}扫码确认授权`}
              </span>
            </div>
          ) : null}

          {pending.userCode ? (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-[#e4e5e9] bg-[#fafafa] px-2.5 py-1.5">
              <div className="text-[11px] text-[#52525b]">
                授权码：<span className="font-mono font-semibold text-[#18181b]">{pending.userCode}</span>
              </div>
              <span className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void handleCopyCode(pending.userCode || '')}
                  aria-label={`复制${cfg.label}授权码`}
                  className="inline-flex min-h-6 min-w-6 items-center gap-1 rounded-md border border-[#e4e5e9] bg-white px-2 py-0.5 text-[11px] text-[#3f3f46] hover:bg-[#f4f4f5]"
                >
                  {copiedState === 'copied' ? (
                    <Check size={12} className="text-[#059669]" aria-hidden />
                  ) : (
                    <Copy size={12} aria-hidden />
                  )}
                  <span>复制</span>
                </button>
                <span role="status" className="text-[11px] text-[#059669]">
                  {copyStatusText}
                </span>
              </span>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2">
            {pending.verificationUrl ? (
              <a
                href={pending.verificationUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2563eb] hover:underline"
              >
                <span>在浏览器中打开授权页</span>
                <ExternalLink size={11} aria-hidden />
              </a>
            ) : (
              <span />
            )}
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => void loadStatus(pendingSessionId, false)}
                disabled={loading}
                className="inline-flex items-center gap-1 rounded-lg border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
              >
                <RefreshCw size={11} className={loading ? 'animate-spin' : ''} aria-hidden />
                <span>我已确认</span>
              </button>
              <button
                type="button"
                onClick={() => void handleStartLogin()}
                disabled={starting}
                className="rounded-lg border border-[#e4e5e9] bg-white px-2 py-1 text-[11px] text-[#52525b] hover:bg-[#f4f4f5]"
              >
                刷新码
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}

interface DingTalkAccountCardProps {
  authCtx: AuthContext
  active: boolean
  onNotify?: (msg: string) => void
}

export function DingTalkAccountCard({ authCtx, active, onNotify }: DingTalkAccountCardProps) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between px-0.5">
        <span className="text-[11px] font-medium text-[#52525b]">外部协同账号（个人数据独立隔离）</span>
      </div>
      {PROVIDERS.map((cfg) => (
        <SingleProviderPanel
          key={cfg.key}
          cfg={cfg}
          authCtx={authCtx}
          active={active}
          onNotify={onNotify}
        />
      ))}
    </div>
  )
}
