/**
 * 纯内存 HR 管理员 JWT 访问令牌容器：
 * - 严禁持久化到 localStorage / sessionStorage，防止公网 XSS 窃取凭证；
 * - 切回面试官盲筛模式或刷新页面即刻销毁。
 */
let _memoryAdminToken: string | null = null

export function getMemoryAdminToken(): string | null {
  return _memoryAdminToken
}

export function setMemoryAdminToken(token: string | null): void {
  _memoryAdminToken = token
}
