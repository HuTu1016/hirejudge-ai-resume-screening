import type { RoleMode } from '@/types/hirejudge'
import { getMemoryAdminToken } from '@/api/auth-token'

/** 可选云端直连后端源站（留空则走同源 /api 代理，适配 Vite 开发代理与 Cloudflare Workers 边缘反代） */
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')

/** 拼接后端 API 完整请求地址（同源代理模式返回相对路径，直连模式自动补齐源站域名）。 */
export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  const normalized = path.startsWith('/') ? path : `/${path}`
  return API_BASE_URL ? `${API_BASE_URL}${normalized}` : normalized
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details?: Record<string, unknown>

  constructor(status: number, message: string, code = 'API_ERROR', details?: Record<string, unknown>) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

export interface RequestOptions extends RequestInit {
  viewEpoch: number
  roleMode: RoleMode
  adminOnly?: boolean
  timeoutMs?: number
}

/**
 * 统一请求包装：
 * - 自动附带 X-View-Epoch 与 X-Role-Mode
 * - 支持超时与 AbortController 原子中止
 * - 若回包时页面视角已被切回盲筛（epoch 过期），由调用方校验后静默丢弃
 */
export async function apiRequest<T>(url: string, options: RequestOptions): Promise<T> {
  const { viewEpoch, roleMode, adminOnly = false, timeoutMs = 15000, headers, signal, ...rest } = options
  const controller = new AbortController()
  const onExternalAbort = () => controller.abort(signal?.reason)

  if (signal) {
    if (signal.aborted) {
      controller.abort(signal.reason)
    } else {
      signal.addEventListener('abort', onExternalAbort, { once: true })
    }
  }

  const timer = window.setTimeout(() => controller.abort('REQUEST_TIMEOUT'), timeoutMs)

  try {
    const bearer = getMemoryAdminToken()
    const res = await fetch(resolveApiUrl(url), {
      ...rest,
      signal: controller.signal,
      headers: {
        ...(rest.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
        'X-View-Epoch': String(viewEpoch),
        'X-Role-Mode': roleMode,
        ...(adminOnly ? { 'X-Admin-Scope': 'true' } : {}),
        ...headers,
      },
    })

    if (!res.ok) {
      let payload: Record<string, unknown> | undefined
      try {
        payload = (await res.json()) as Record<string, unknown>
      } catch {
        payload = undefined
      }
      const msg =
        (typeof payload?.detail === 'string' && payload.detail) ||
        (typeof payload?.message === 'string' && payload.message) ||
        `请求失败（HTTP ${res.status}）`
      const code = typeof payload?.code === 'string' ? payload.code : `HTTP_${res.status}`
      throw new ApiError(res.status, msg, code, payload)
    }

    if (res.status === 204) {
      return undefined as T
    }
    return (await res.json()) as T
  } catch (err) {
    if (err instanceof ApiError) throw err
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiError(0, '请求已中止', 'ABORTED')
    }
    throw new ApiError(0, '无法连接至后端服务（/api/v1），请检查 FastAPI 是否已启动', 'NETWORK_ERROR')
  } finally {
    window.clearTimeout(timer)
    signal?.removeEventListener('abort', onExternalAbort)
  }
}
