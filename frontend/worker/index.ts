interface Env {
  ASSETS: { fetch(request: Request): Promise<Response> }
  BACKEND_ORIGIN?: string
}

const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'host',
])

/**
 * 智筛 HireJudge Cloudflare Workers 边缘入口：
 * - /api/* 请求透明反代至 Hugging Face Space 后端（原生透传 SSE 流式事件、JWT 与文件上传，免跨站 CORS 并优化国内链路）；
 * - 其余路径交由 Workers Static Assets 静态资源与 SPA 路由直接响应。
 */
export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const incomingUrl = new URL(request.url)

    if (!incomingUrl.pathname.startsWith('/api/')) {
      return env.ASSETS.fetch(request)
    }

    const backendOrigin = (env.BACKEND_ORIGIN ?? '').trim().replace(/\/+$/, '')
    if (!backendOrigin) {
      return new Response(
        JSON.stringify({
          code: 'BACKEND_ORIGIN_NOT_CONFIGURED',
          detail: '尚未在 Cloudflare Workers 环境变量中配置 BACKEND_ORIGIN（Hugging Face Space 地址）。',
        }),
        {
          status: 503,
          headers: { 'content-type': 'application/json; charset=utf-8' },
        }
      )
    }

    const targetUrl = `${backendOrigin}${incomingUrl.pathname}${incomingUrl.search}`
    const forwardHeaders = new Headers()
    request.headers.forEach((value, key) => {
      if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
        forwardHeaders.set(key, value)
      }
    })
    forwardHeaders.set('x-forwarded-host', incomingUrl.host)
    forwardHeaders.set('x-forwarded-proto', incomingUrl.protocol.replace(':', ''))

    const method = request.method.toUpperCase()
    const hasBody = method !== 'GET' && method !== 'HEAD'

    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: hasBody ? request.body : undefined,
      redirect: 'manual',
    })

    const responseHeaders = new Headers(upstream.headers)
    responseHeaders.delete('content-encoding')
    if (responseHeaders.get('content-type')?.includes('text/event-stream')) {
      responseHeaders.set('cache-control', 'no-cache')
      responseHeaders.set('x-accel-buffering', 'no')
    }

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    })
  },
}
