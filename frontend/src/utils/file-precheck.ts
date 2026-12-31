const ALLOWED_EXTENSIONS = new Set(['pdf', 'docx', 'txt'])
const MAX_FILE_BYTES = 10 * 1024 * 1024
export const MAX_BATCH_COUNT = 50
export const MAX_CHAT_ATTACHMENTS = 10

const OFFICE_DOC_NAME_RE =
  /(?:制度|规范|管理办法|手册|员工手册|周报|月报|报表|汇总|预算|台账|合同|协议|模板|offer|jd|岗位说明|职位描述|组织架构|薪酬方案|面试指南)/i
const RESUME_NAME_RE = /(?:简历|resume|cv|应聘|候选人|求职|个人资料)/i
const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'webp', 'bmp', 'gif'])
const OFFICE_ONLY_EXTS = new Set([
  'xlsx',
  'xls',
  'csv',
  'md',
  'json',
  'doc',
  'pptx',
  'ppt',
  'wps',
  'et',
  'dps',
  'rtf',
  'odt',
  'ods',
  'odp',
  'epub',
  'html',
  'htm',
  'ofd',
])

export interface ClassifiedDropResult {
  resumeCandidates: File[]
  chatAttachments: File[]
  unsupportedFiles: string[]
  legacyDocFiles: string[]
  truncatedResumes: number
  truncatedChatAttachments: number
}

/**
 * 智能识别拖拽/选择文件意图：
 * - 表格/图片/Markdown/JSON 归类为「对话附件」
 * - 拥有岗位管理权限且存在在招岗位时，PDF/DOCX/TXT 默认归类为「候选人简历筛选」（明确命名为公司制度/报表等办公文档除外）
 * - 明确返回截断计数，不再静默丢弃超出上限的文件
 */
export function classifyDroppedFiles(
  files: File[],
  canScreenResumes: boolean
): ClassifiedDropResult {
  const resumeRaw: File[] = []
  const chatRaw: File[] = []
  const unsupportedFiles: string[] = []
  const legacyDocFiles: string[] = []

  for (const file of files) {
    const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
    const isImg = file.type.startsWith('image/') || IMAGE_EXTS.has(ext)
    if (isImg || OFFICE_ONLY_EXTS.has(ext)) {
      chatRaw.push(file)
      continue
    }
    if (ALLOWED_EXTENSIONS.has(ext)) {
      const looksLikeOfficeDoc = OFFICE_DOC_NAME_RE.test(file.name) && !RESUME_NAME_RE.test(file.name)
      if (canScreenResumes && !looksLikeOfficeDoc) {
        resumeRaw.push(file)
      } else {
        chatRaw.push(file)
      }
      continue
    }
    unsupportedFiles.push(file.name)
  }

  return {
    resumeCandidates: resumeRaw.slice(0, MAX_BATCH_COUNT),
    chatAttachments: chatRaw.slice(0, MAX_CHAT_ATTACHMENTS),
    unsupportedFiles,
    legacyDocFiles,
    truncatedResumes: Math.max(0, resumeRaw.length - MAX_BATCH_COUNT),
    truncatedChatAttachments: Math.max(0, chatRaw.length - MAX_CHAT_ATTACHMENTS),
  }
}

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
