/**
 * 当前浏览器标签页级 JWT 访问令牌存储：
 * - 使用 sessionStorage + 内存双备份，刷新页面保持登录态、关闭标签页自动清理；
 * - 严禁写入 localStorage；点击退出登录时立即清空并调用服务端吊销黑名单。
 */
const SESSION_TOKEN_KEY = 'hirejudge:auth_token'
let _memoryToken: string | null = null

export function getMemoryAdminToken(): string | null {
  if (_memoryToken) return _memoryToken
  try {
    const stored = window.sessionStorage.getItem(SESSION_TOKEN_KEY)
    if (stored) {
      _memoryToken = stored
      return stored
    }
  } catch {
    // 隐私模式忽略
  }
  return null
}

export function setMemoryAdminToken(token: string | null): void {
  _memoryToken = token
  try {
    if (token) {
      window.sessionStorage.setItem(SESSION_TOKEN_KEY, token)
    } else {
      window.sessionStorage.removeItem(SESSION_TOKEN_KEY)
    }
  } catch {
    // 隐私模式忽略
  }
}
