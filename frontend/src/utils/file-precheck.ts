const ALLOWED_EXTENSIONS = new Set(['pdf', 'docx', 'txt'])
const MAX_FILE_BYTES = 10 * 1024 * 1024
const MAX_BATCH_COUNT = 50

export interface PrecheckResult {
  validFiles: Array<{ file: File; sha256: string }>
  rejectedReasons: string[]
}

async function computeSha256(file: File): Promise<string> {
  const buffer = await file.arrayBuffer()
  const digest = await window.crypto.subtle.digest('SHA-256', buffer)
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

/**
 * 批量上传客户端预检（EXPERIENCE.md §4.3）：
 * - 单批上限 50 份，单件上限 10MB
 * - 自动拦截 .doc 二进制旧格式与非支持扩展名
 * - 实时计算浏览器端 SHA-256 去重
 */
export async function precheckResumeBatch(files: File[]): Promise<PrecheckResult> {
  const rejectedReasons: string[] = []
  const candidates = files.slice(0, MAX_BATCH_COUNT)
  if (files.length > MAX_BATCH_COUNT) {
    rejectedReasons.push(`单批最多支持 ${MAX_BATCH_COUNT} 份简历，超出部分（${files.length - MAX_BATCH_COUNT} 份）已截断忽略`)
  }

  const seenHashes = new Set<string>()
  const validFiles: Array<{ file: File; sha256: string }> = []

  for (const file of candidates) {
    const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
    if (ext === 'doc') {
      rejectedReasons.push(`已拦截旧版二进制格式 .doc：${file.name}（请另存为 .docx 或 PDF）`)
      continue
    }
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      rejectedReasons.push(`不支持的文件格式：${file.name}`)
      continue
    }
    if (file.size === 0) {
      rejectedReasons.push('跳过空文件：' + file.name)
      continue
    }
    if (file.size > MAX_FILE_BYTES) {
      rejectedReasons.push(`文件超过 10 MB 限制：${file.name}`)
      continue
    }
    // 非安全来源无法调用 SubtleCrypto，交由服务端验证完整哈希。
    const sha256 = window.crypto.subtle ? await computeSha256(file) : ''
    if (sha256 && seenHashes.has(sha256)) {
      rejectedReasons.push(`同批内容哈希重复已跳过：${file.name}`)
      continue
    }
    if (sha256) seenHashes.add(sha256)
    validFiles.push({ file, sha256 })
  }

  return { validFiles, rejectedReasons }
}
