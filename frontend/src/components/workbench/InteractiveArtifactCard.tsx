import * as React from 'react'
import {
  AlertTriangle,
  BarChart3,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Clock,
  Code2,
  Copy,
  Download,
  Eye,
  GitBranch,
  History,
  Loader2,
  Maximize2,
  MessageSquareText,
  MoreHorizontal,
  MousePointerClick,
  Pencil,
  Presentation,
  Printer,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from 'lucide-react'
import { mutateRunArtifact, patchRunArtifact } from '@/api/hirejudge'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type {
  ArtifactBlockVersionState,
  ArtifactKind,
  ArtifactVersionEntry,
} from '@/types/hirejudge'
import {
  buildOfflineDownloadHtml,
  buildSafeArtifactFilename,
  buildSandboxedSrcDoc,
  describeStreamingPhase,
  detectArtifactMeta,
  type SandboxSlideState,
  type SelectedArtifactRegion,
} from '@/utils/artifact-sandbox'

type EditMode = 'view' | 'text' | 'pick'

interface InteractiveArtifactCardProps {
  lang: string
  code: string
  closed: boolean
  blockIndex: number
  runId?: string
  initialVersionState?: ArtifactBlockVersionState
  onArtifactPersisted?: (
    blockIndex: number,
    nextHtml: string,
    versionState: ArtifactBlockVersionState
  ) => void
}

function getKindIcon(kind: ArtifactKind) {
  switch (kind) {
    case 'slides':
      return Presentation
    case 'dashboard':
      return BarChart3
    case 'sop':
      return GitBranch
    case 'assessment':
      return ClipboardCheck
    default:
      return Sparkles
  }
}

function formatTimerClock(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60)
  const secs = totalSeconds % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

function makeChannelId(prefix: string): string {
  return `${prefix}-${Math.random().toString(36).slice(2, 10)}-${Date.now().toString(36)}`
}

/**
 * 聊天内嵌「交互式办公作品」卡片 + 原生 `<dialog>` 全屏沉浸舞台：
 * - 生成流式期隐藏黑底代码，显示温润中文进度骨架；
 * - 幻灯片自动 16:9 等比缩放不跑版，支持全屏放映与演讲者提词器；
 * - 支持画布内双击直接改字（0 秒生效）、点选局部区块 AI 微调（外科手术式补丁）与多版本一键回退；
 * - 严格 `sandbox="allow-scripts"` 无同源隔离 + 强 CSP 封锁外联 + 运行异常自动静默自愈。
 */
export function InteractiveArtifactCard({
  lang,
  code,
  closed,
  blockIndex,
  runId,
  initialVersionState,
  onArtifactPersisted,
}: InteractiveArtifactCardProps) {
  const role = useWorkbenchStore((s) => s.role)
  const viewEpoch = useWorkbenchStore((s) => s.viewEpoch)
  const showToast = useWorkbenchStore((s) => s.showToast)

  const normLang = lang.toLowerCase().trim()
  const isSvg = normLang === 'svg'

  // 版本状态：优先使用持久化版本栈，首次本地编辑前以当前流式闭合内容作为 v1 基线
  const [versions, setVersions] = React.useState<ArtifactVersionEntry[]>(() => {
    if (initialVersionState?.versions?.length) return initialVersionState.versions
    return []
  })
  const [activeVersion, setActiveVersion] = React.useState<number>(() => {
    return initialVersionState?.activeVersion ?? 1
  })
  const [currentHtml, setCurrentHtml] = React.useState<string>(code)

  // 同步来自服务端或流式输出的新 code（当没有本地覆盖版本或新内容推进时）
  React.useEffect(() => {
    if (!closed) {
      setCurrentHtml(code)
      return
    }
    if (initialVersionState?.versions?.length) {
      setVersions(initialVersionState.versions)
      setActiveVersion(initialVersionState.activeVersion)
      const hit = initialVersionState.versions.find(
        (v) => v.version === initialVersionState.activeVersion
      )
      setCurrentHtml(hit?.html || code)
    } else if (versions.length === 0) {
      setCurrentHtml(code)
    }
  }, [code, closed, initialVersionState]) // eslint-disable-line react-hooks/exhaustive-deps

  const [viewMode, setViewMode] = React.useState<'preview' | 'code'>('preview')
  const [editMode, setEditMode] = React.useState<EditMode>('view')
  const [fullscreenOpen, setFullscreenOpen] = React.useState(false)
  const [presenterNotesOpen, setPresenterNotesOpen] = React.useState(false)
  const [presenterSeconds, setPresenterSeconds] = React.useState(0)
  const [versionMenuOpen, setVersionMenuOpen] = React.useState(false)
  const [moreMenuOpen, setMoreMenuOpen] = React.useState(false)
  const [copied, setCopied] = React.useState(false)
  const [statusLiveText, setStatusLiveText] = React.useState('')

  // 选中局部微调状态
  const [selectedRegion, setSelectedRegion] = React.useState<SelectedArtifactRegion | null>(null)
  const [patchInstruction, setPatchInstruction] = React.useState('')
  const [patchBusy, setPatchBusy] = React.useState(false)
  const [savingInline, setSavingInline] = React.useState(false)

  // 沙盒运行态 & 自动自愈状态
  const [frameHeight, setFrameHeight] = React.useState<number>(460)
  const [slideState, setSlideState] = React.useState<SandboxSlideState | null>(null)
  const activeSlideIndexRef = React.useRef<number>(0)
  const [runtimeError, setRuntimeError] = React.useState<string | null>(null)
  const [healing, setHealing] = React.useState(false)
  const sandboxReadyRef = React.useRef<boolean>(false)
  const autoHealedKeysRef = React.useRef<Set<string>>(new Set())

  // 气泡内 16:9 幻灯片缩放容器
  const stageWrapRef = React.useRef<HTMLDivElement>(null)
  const [stageWidth, setStageWidth] = React.useState<number>(700)

  // 原生 <dialog> 全屏舞台引用（遵循 Modern Web Guidance：showModal + 零冗余 ARIA）
  const dialogRef = React.useRef<HTMLDialogElement>(null)
  const inlineIframeRef = React.useRef<HTMLIFrameElement>(null)
  const modalIframeRef = React.useRef<HTMLIFrameElement>(null)
  const patchInputRef = React.useRef<HTMLInputElement>(null)

  const modalTitleId = React.useId()
  const inlineChannelRef = React.useRef<string>(makeChannelId('inline'))
  const modalChannelRef = React.useRef<string>(makeChannelId('modal'))

  const streamingMeta = React.useMemo(() => detectArtifactMeta(currentHtml), [currentHtml])
  const inlineSandbox = React.useMemo(
    () => (closed ? buildSandboxedSrcDoc(currentHtml, inlineChannelRef.current, normLang) : null),
    [closed, currentHtml, normLang]
  )
  const modalSandbox = React.useMemo(
    () =>
      closed && fullscreenOpen
        ? buildSandboxedSrcDoc(
            currentHtml,
            modalChannelRef.current,
            normLang,
            activeSlideIndexRef.current
          )
        : null,
    [closed, fullscreenOpen, currentHtml, normLang]
  )

  const meta = inlineSandbox?.meta ?? streamingMeta
  const KindIcon = getKindIcon(meta.kind)
  const isSlides = meta.kind === 'slides' && !isSvg

  // 测量气泡宽度以驱动 16:9 幻灯片等比缩放
  React.useEffect(() => {
    const el = stageWrapRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const update = () => {
      const w = el.clientWidth
      if (w > 120) setStageWidth(w)
    }
    update()
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [closed, viewMode, isSlides])

  // 同步控制原生 <dialog> 的 showModal() / close()
  React.useEffect(() => {
    const dlg = dialogRef.current
    if (!dlg) return
    if (fullscreenOpen && !dlg.open) {
      try {
        dlg.showModal()
      } catch {
        // 某些测试环境下兜底
      }
    } else if (!fullscreenOpen && dlg.open) {
      dlg.close()
    }
  }, [fullscreenOpen])

  // 演讲者计时器（仅在全屏 + 开启演讲者提词时运行）
  React.useEffect(() => {
    if (!fullscreenOpen || !presenterNotesOpen) return
    const timer = window.setInterval(() => {
      setPresenterSeconds((s) => s + 1)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [fullscreenOpen, presenterNotesOpen])

  // 向当前活跃沙盒发送控制指令
  const postToSandboxes = React.useCallback((type: string, payload: Record<string, unknown> = {}) => {
    const targets: Array<{ el: HTMLIFrameElement | null; ch: string }> = [
      { el: inlineIframeRef.current, ch: inlineChannelRef.current },
      { el: modalIframeRef.current, ch: modalChannelRef.current },
    ]
    for (const t of targets) {
      if (t.el?.contentWindow) {
        t.el.contentWindow.postMessage(
          { source: 'omni-host', channelId: t.ch, type, ...payload },
          '*'
        )
      }
    }
  }, [])

  // 编辑模式变更时同步下发到沙盒
  React.useEffect(() => {
    postToSandboxes('SET_MODE', { mode: editMode })
    if (editMode !== 'pick') {
      setSelectedRegion(null)
    }
  }, [editMode, postToSandboxes])

  // 切换到全屏弹窗或退出全屏时，无缝同步当前幻灯片页码与编辑模式
  React.useEffect(() => {
    const t = window.setTimeout(() => {
      postToSandboxes('SET_MODE', { mode: editMode })
      if (isSlides && activeSlideIndexRef.current > 0) {
        postToSandboxes('SLIDE_NAV', { index: activeSlideIndexRef.current })
      } else {
        postToSandboxes('PING')
      }
    }, 160)
    return () => window.clearTimeout(t)
  }, [fullscreenOpen, editMode, isSlides, postToSandboxes])

  // 当选中区域出现时，自动把焦点放到微调输入框
  React.useEffect(() => {
    if (selectedRegion) {
      window.setTimeout(() => patchInputRef.current?.focus(), 60)
    }
  }, [selectedRegion])

  // 切换版本逻辑（同时支持气泡内 & 全屏弹窗 & Toast 撤销按钮）
  const handleSwitchVersion = React.useCallback(
    async (targetVer: number, silent = false) => {
      setVersionMenuOpen(false)
      const localHit = versions.find((v) => v.version === targetVer)
      if (!runId) {
        if (localHit) {
          setCurrentHtml(localHit.html)
          setActiveVersion(localHit.version)
          setRuntimeError(null)
          if (!silent) showToast(`已切换至第 ${targetVer} 版`)
        }
        return
      }
      try {
        const res = await mutateRunArtifact(
          runId,
          { blockIndex, action: 'switch', targetVersion: targetVer },
          { roleMode: role, viewEpoch }
        )
        setCurrentHtml(res.html)
        setActiveVersion(res.activeVersion)
        setVersions(res.versions)
        setRuntimeError(null)
        onArtifactPersisted?.(blockIndex, res.html, {
          activeVersion: res.activeVersion,
          versions: res.versions,
        })
        if (!silent) {
          setStatusLiveText(`已切换至第 ${res.activeVersion} 版`)
          showToast(`已切换至第 ${res.activeVersion} 版`)
        }
      } catch (err) {
        showToast(err instanceof Error ? err.message : '切换版本失败，请稍后重试')
      }
    },
    [versions, runId, blockIndex, role, viewEpoch, onArtifactPersisted, showToast]
  )

  // 保存双击直接改字结果（0 秒乐观生效 + 异步持久化）
  const commitInlineEdit = React.useCallback(
    async (nextHtml: string, beforeText: string, afterText: string) => {
      const prevVersion = activeVersion
      const prevHtml = currentHtml
      const nextLabel = afterText ? `改字：${afterText.slice(0, 14)}` : '直接修改文字'

      // 立即乐观切换画面，零等待感
      setCurrentHtml(nextHtml)
      setRuntimeError(null)

      if (!runId) {
        // 无 runId（如刚流式结束尚未拿到或离线演示）：仍在本地维护多版本栈
        setVersions((prev) => {
          const baseList: ArtifactVersionEntry[] =
            prev.length > 0
              ? prev
              : [
                  {
                    version: 1,
                    label: '初始生成',
                    source: 'initial',
                    title: meta.title,
                    kind: meta.kind,
                    html: prevHtml,
                  },
                ]
          const nextVer = Math.max(...baseList.map((v) => v.version)) + 1
          setActiveVersion(nextVer)
          return [
            ...baseList,
            {
              version: nextVer,
              label: nextLabel,
              source: 'inline_edit',
              title: meta.title,
              kind: meta.kind,
              html: nextHtml,
            },
          ]
        })
        showToast('已即时更新文字内容', {
          durationMs: 5000,
          action: {
            label: '撤销',
            onAction: () => {
              setCurrentHtml(prevHtml)
              setActiveVersion(prevVersion)
            },
          },
        })
        return
      }

      setSavingInline(true)
      try {
        const res = await mutateRunArtifact(
          runId,
          {
            blockIndex,
            action: 'save',
            html: nextHtml,
            label: nextLabel,
            source: 'inline_edit',
          },
          { roleMode: role, viewEpoch }
        )
        setCurrentHtml(res.html)
        setActiveVersion(res.activeVersion)
        setVersions(res.versions)
        onArtifactPersisted?.(blockIndex, res.html, {
          activeVersion: res.activeVersion,
          versions: res.versions,
        })
        const changeHint = beforeText && afterText ? `「${afterText.slice(0, 12)}」` : ''
        setStatusLiveText(`已保存修改${changeHint}为第 ${res.activeVersion} 版`)
        showToast(`已保存为第 ${res.activeVersion} 版${changeHint}`, {
          durationMs: 6000,
          action: {
            label: '撤销',
            onAction: () => void handleSwitchVersion(prevVersion),
          },
        })
      } catch (err) {
        showToast(err instanceof Error ? err.message : '保存修改失败，当前改动仅保留在本地视图')
      } finally {
        setSavingInline(false)
      }
    },
    [
      activeVersion,
      currentHtml,
      runId,
      blockIndex,
      role,
      viewEpoch,
      meta.title,
      meta.kind,
      onArtifactPersisted,
      showToast,
      handleSwitchVersion,
    ]
  )

  // 运行期错误静默自愈（每个交互作品最多自动尝试 1 次，严禁按版本号循环触发！）
  const triggerSelfHeal = React.useCallback(
    async (errMsg: string, manual = false) => {
      if (!runId || healing || patchBusy) return
      // 浏览器无同源沙盒物理拦截 SecurityError（如误调 localStorage）属安全隔离正常行为，不触发无意义循环自愈
      if (!manual && /SecurityError|sandboxed/i.test(errMsg)) return
      const key = `${runId}:${blockIndex}`
      if (!manual && autoHealedKeysRef.current.has(key)) return
      autoHealedKeysRef.current.add(key)

      setHealing(true)
      setRuntimeError('检测到交互组件运行异常，正在自动校准修复…')
      try {
        const res = await patchRunArtifact(
          runId,
          {
            blockIndex,
            mode: 'heal',
            instruction: '修复当前页面脚本运行异常并保持原有界面与业务数据完整',
            currentHtml,
            errorMessage: errMsg,
          },
          { roleMode: role, viewEpoch }
        )
        setCurrentHtml(res.html)
        setActiveVersion(res.activeVersion)
        setVersions(res.versions)
        setRuntimeError(null)
        onArtifactPersisted?.(blockIndex, res.html, {
          activeVersion: res.activeVersion,
          versions: res.versions,
        })
        showToast(`已完成交互组件自动校准（第 ${res.activeVersion} 版）`)
      } catch {
        setRuntimeError('部分交互组件暂未正常响应，你可以点击「重试校准」或切回上一版本。')
      } finally {
        setHealing(false)
      }
    },
    [runId, healing, patchBusy, blockIndex, activeVersion, currentHtml, role, viewEpoch, onArtifactPersisted, showToast]
  )

  // 提交「指哪改哪」局部 AI 微调
  const handleSubmitRegionPatch = React.useCallback(
    async (e?: React.FormEvent) => {
      e?.preventDefault()
      const inst = patchInstruction.trim()
      if (!inst || patchBusy) return
      if (!runId) {
        showToast('当前回复正在收尾保存，请稍候 1 秒后再提交微调')
        return
      }
      const prevVersion = activeVersion
      setPatchBusy(true)
      try {
        const res = await patchRunArtifact(
          runId,
          {
            blockIndex,
            mode: 'edit',
            instruction: inst,
            currentHtml,
            selectedSelector: selectedRegion?.selector,
            selectedSnippet: selectedRegion?.snippet,
          },
          { roleMode: role, viewEpoch }
        )
        setCurrentHtml(res.html)
        setActiveVersion(res.activeVersion)
        setVersions(res.versions)
        setRuntimeError(null)
        setPatchInstruction('')
        setSelectedRegion(null)
        setEditMode('view')
        onArtifactPersisted?.(blockIndex, res.html, {
          activeVersion: res.activeVersion,
          versions: res.versions,
        })
        setStatusLiveText(res.summary)
        showToast(`已更新至第 ${res.activeVersion} 版：${res.summary}`, {
          durationMs: 6500,
          action: {
            label: '撤销',
            onAction: () => void handleSwitchVersion(prevVersion),
          },
        })
      } catch (err) {
        showToast(err instanceof Error ? err.message : '局部微调未完成，请调整描述后重试')
      } finally {
        setPatchBusy(false)
      }
    },
    [
      patchInstruction,
      patchBusy,
      runId,
      activeVersion,
      blockIndex,
      currentHtml,
      selectedRegion,
      role,
      viewEpoch,
      onArtifactPersisted,
      showToast,
      handleSwitchVersion,
    ]
  )

  // 严格校验 source 与 channelId 的沙盒双向消息监听
  React.useEffect(() => {
    if (!closed) return
    const onMessage = (ev: MessageEvent) => {
      const data = ev.data
      if (!data || typeof data !== 'object' || data.source !== 'omni-artifact') return
      const fromInline =
        ev.source === inlineIframeRef.current?.contentWindow &&
        data.channelId === inlineChannelRef.current
      const fromModal =
        ev.source === modalIframeRef.current?.contentWindow &&
        data.channelId === modalChannelRef.current
      if (!fromInline && !fromModal) return

      const payload = (data.payload || {}) as Record<string, unknown>
      if (data.type === 'METRICS') {
        if (fromInline && typeof payload.height === 'number' && payload.height > 180) {
          const clamped = Math.max(360, Math.min(680, Math.ceil(payload.height) + 8))
          setFrameHeight(clamped)
        }
        const acceptSlides = fullscreenOpen ? fromModal : fromInline
        if (acceptSlides && payload.slides && typeof payload.slides === 'object') {
          const sl = payload.slides as Record<string, unknown>
          if (typeof sl.current === 'number' && typeof sl.total === 'number' && sl.total >= 2) {
            activeSlideIndexRef.current = Math.max(0, sl.current - 1)
            setSlideState({
              current: sl.current,
              total: sl.total,
              note: String(sl.note || ''),
              nextTitle: String(sl.nextTitle || ''),
            })
          }
        }
      } else if (data.type === 'READY') {
        sandboxReadyRef.current = true
        if (editMode !== 'view') {
          postToSandboxes('SET_MODE', { mode: editMode })
        }
        if (isSlides && activeSlideIndexRef.current > 0) {
          const targetEl = fromModal ? modalIframeRef.current : inlineIframeRef.current
          const targetCh = fromModal ? modalChannelRef.current : inlineChannelRef.current
          targetEl?.contentWindow?.postMessage(
            { source: 'omni-host', channelId: targetCh, type: 'SLIDE_NAV', index: activeSlideIndexRef.current },
            '*'
          )
        }
      } else if (data.type === 'INLINE_COMMIT') {
        const nextHtml = String(payload.html || '').trim()
        if (nextHtml) {
          void commitInlineEdit(
            nextHtml,
            String(payload.beforeText || ''),
            String(payload.afterText || '')
          )
        }
      } else if (data.type === 'REGION_SELECTED') {
        setSelectedRegion({
          selector: String(payload.selector || ''),
          label: String(payload.label || '选中区块'),
          snippet: String(payload.snippet || ''),
          textPreview: String(payload.textPreview || ''),
        })
      } else if (data.type === 'RUNTIME_ERROR') {
        const errText = String(payload.message || '交互脚本运行异常')
        if (runId) {
          void triggerSelfHeal(errText, false)
        } else {
          setRuntimeError('部分交互组件暂未正常响应，你可以查看或重新生成该页面。')
        }
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [closed, editMode, fullscreenOpen, isSlides, runId, postToSandboxes, commitInlineEdit, triggerSelfHeal])

  // 静态预检 + 3.5 秒 READY 看门狗：彻底杜绝截断或语法错误导致“静默无反应僵尸页面”
  React.useEffect(() => {
    if (!closed || viewMode !== 'preview' || isSvg || !inlineSandbox) return
    sandboxReadyRef.current = false

    if (inlineSandbox.staticIssues.length > 0) {
      const reason = inlineSandbox.staticIssues.join('；')
      if (runId) {
        void triggerSelfHeal(reason, false)
      } else {
        setRuntimeError('检测到该页面脚本未完整闭合，交互功能可能暂不可用，请重新生成或点击重试校准。')
      }
      return
    }

    const watchdog = window.setTimeout(() => {
      if (!sandboxReadyRef.current) {
        setRuntimeError((prev) =>
          prev || '交互组件未能按预期完成初始化，你可以点击「重试校准」自动修复。'
        )
      }
    }, 3500)
    return () => window.clearTimeout(watchdog)
  }, [closed, viewMode, isSvg, inlineSandbox, runId, triggerSelfHeal])

  // 全屏放映模式下的键盘翻页支持（不抢占输入框与改字焦点）
  React.useEffect(() => {
    if (!fullscreenOpen || !isSlides || editMode !== 'view') return
    const onKeyDown = (ev: KeyboardEvent) => {
      const target = ev.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
        return
      }
      if (ev.key === 'ArrowRight' || ev.key === 'PageDown' || ev.key === ' ') {
        ev.preventDefault()
        postToSandboxes('SLIDE_NAV', { delta: 1 })
      } else if (ev.key === 'ArrowLeft' || ev.key === 'PageUp') {
        ev.preventDefault()
        postToSandboxes('SLIDE_NAV', { delta: -1 })
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [fullscreenOpen, isSlides, editMode, postToSandboxes])

  const handleCopyCode = async () => {
    setMoreMenuOpen(false)
    try {
      await navigator.clipboard.writeText(buildOfflineDownloadHtml(currentHtml, normLang))
      setCopied(true)
      setStatusLiveText('已复制完整离线 HTML 源码')
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      showToast('复制失败，请检查浏览器剪贴板权限')
    }
  }

  const handleDownloadOffline = () => {
    setMoreMenuOpen(false)
    const offlineDoc = buildOfflineDownloadHtml(currentHtml, normLang)
    const filename = isSvg
      ? `${buildSafeArtifactFilename(meta.title, activeVersion).replace(/\.html$/, '')}.svg`
      : buildSafeArtifactFilename(meta.title, activeVersion)
    const blob = new Blob([isSvg ? currentHtml : offlineDoc], {
      type: isSvg ? 'image/svg+xml;charset=utf-8' : 'text/html;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1200)
    setStatusLiveText(`已下载离线文件 ${filename}`)
    showToast(`已下载离线单文件「${filename}」（断网可直接双击打开）`)
  }

  const handlePrintPdf = () => {
    setMoreMenuOpen(false)
    postToSandboxes('PRINT')
  }

  const toggleEditMode = (target: EditMode) => {
    setViewMode('preview')
    const next: EditMode = editMode === target ? 'view' : target
    setEditMode(next)
    if (next === 'text') {
      showToast('已开启直接改字：点击页面中任意文字即可原地编辑，回车或点空白处自动保存')
    } else if (next === 'pick') {
      showToast('已开启指哪改哪：点击页面任意卡片、图表或模块即可输入局部微调要求')
    }
  }

  // 1. 生成流式期：隐藏冰冷源码，呈现清爽业务进度骨架卡
  if (!closed) {
    const phaseText = describeStreamingPhase(currentHtml)
    return (
      <div className="omni-artifact-card my-3">
        <div className="omni-artifact-head">
          <div className="omni-artifact-title-wrap">
            <span className="omni-artifact-kind-icon" aria-hidden="true">
              <KindIcon size={14} />
            </span>
            <span className="omni-artifact-title">{meta.title}</span>
            <span className="omni-artifact-badge">{meta.kindLabel}</span>
            <span className="omni-artifact-streaming-pill">
              <Loader2 size={11.5} className="animate-spin" aria-hidden="true" />
              <span>构建中</span>
            </span>
          </div>
          <div className="omni-artifact-toolbar" role="toolbar" aria-label="生成期视图控制">
            <button
              type="button"
              className="omni-tool-btn"
              aria-pressed={viewMode === 'code'}
              onClick={() => setViewMode((m) => (m === 'code' ? 'preview' : 'code'))}
              title="查看实时源码"
            >
              <Code2 size={13} aria-hidden="true" />
              <span>{viewMode === 'code' ? '隐藏源码' : '查看源码'}</span>
            </button>
          </div>
        </div>

        {viewMode === 'code' ? (
          <pre className="code-artifact-pre">
            <code>{currentHtml}</code>
          </pre>
        ) : (
          <div className="omni-streaming-stage" role="status" aria-live="polite">
            <div className="omni-streaming-pulse-row">
              <span className="omni-streaming-dot" aria-hidden="true" />
              <span className="omni-streaming-phase">{phaseText}</span>
            </div>
            <div className="omni-streaming-skeleton-grid" aria-hidden="true">
              <div className="omni-skel-bar is-wide" />
              <div className="omni-skel-cards">
                <div className="omni-skel-box" />
                <div className="omni-skel-box" />
                <div className="omni-skel-box" />
              </div>
              <div className="omni-skel-canvas" />
            </div>
          </div>
        )}
      </div>
    )
  }

  // 计算气泡内 16:9 幻灯片缩放比例
  const slideScale = Math.min(1, Math.max(0.28, stageWidth / 1280))
  const scaledSlideHeight = Math.round(720 * slideScale)

  const renderRegionPatchBar = () => {
    if (!selectedRegion) return null
    return (
      <form className="omni-patch-bar" onSubmit={(e) => void handleSubmitRegionPatch(e)}>
        <div className="omni-patch-bar-top">
          <span className="omni-patch-target-chip">
            <MousePointerClick size={12} aria-hidden="true" />
            <span>已选中「{selectedRegion.label}」</span>
          </span>
          <button
            type="button"
            className="omni-patch-close"
            aria-label="取消选中区块"
            onClick={() => {
              setSelectedRegion(null)
              postToSandboxes('CLEAR_PICK')
            }}
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
        <div className="omni-patch-input-row">
          <input
            ref={patchInputRef}
            type="text"
            value={patchInstruction}
            onChange={(e) => setPatchInstruction(e.target.value)}
            placeholder="输入修改要求，如：把柱状图改成横向条形图 / 调高滑块上限 / 精简文案…"
            disabled={patchBusy}
            className="omni-patch-input"
          />
          <button
            type="submit"
            disabled={patchBusy || !patchInstruction.trim()}
            className="omni-patch-submit"
          >
            {patchBusy ? (
              <>
                <Loader2 size={12.5} className="animate-spin" aria-hidden="true" />
                <span>精修中…</span>
              </>
            ) : (
              <>
                <Send size={12.5} aria-hidden="true" />
                <span>应用微调</span>
              </>
            )}
          </button>
        </div>
      </form>
    )
  }

  const renderEditHintBanner = () => {
    if (runtimeError) {
      return (
        <div className="omni-artifact-notice is-warn" role="status">
          <div className="omni-notice-left">
            {healing ? (
              <Loader2 size={13.5} className="animate-spin shrink-0" aria-hidden="true" />
            ) : (
              <AlertTriangle size={13.5} className="shrink-0" aria-hidden="true" />
            )}
            <span>{runtimeError}</span>
          </div>
          {!healing && runId && (
            <button
              type="button"
              className="omni-notice-btn"
              onClick={() => void triggerSelfHeal(runtimeError, true)}
            >
              <RefreshCw size={12} aria-hidden="true" />
              <span>重试校准</span>
            </button>
          )}
        </div>
      )
    }

    if (editMode === 'text') {
      return (
        <div className="omni-artifact-notice is-info">
          <div className="omni-notice-left">
            <Pencil size={13} className="shrink-0" aria-hidden="true" />
            <span>
              {savingInline
                ? '正在保存文字修改…'
                : '直接改字已开启：点击画面任意文字或数字即可修改，按回车或点空白处自动保存'}
            </span>
          </div>
          <button type="button" className="omni-notice-btn" onClick={() => setEditMode('view')}>
            完成改字
          </button>
        </div>
      )
    }

    if (editMode === 'pick' && !selectedRegion) {
      return (
        <div className="omni-artifact-notice is-info">
          <div className="omni-notice-left">
            <MousePointerClick size={13} className="shrink-0" aria-hidden="true" />
            <span>指哪改哪已开启：点击画面中想调整的卡片、图表、表格或段落，即可提出局部修改要求</span>
          </div>
          <button type="button" className="omni-notice-btn" onClick={() => setEditMode('view')}>
            退出点选
          </button>
        </div>
      )
    }
    return null
  }

  const renderVersionDropdown = () => {
    if (versions.length <= 1) return null
    return (
      <Popover open={versionMenuOpen} onOpenChange={setVersionMenuOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            className="omni-version-pill"
            title="查看历史版本与一键回退"
            aria-label={`当前第 ${activeVersion} 版，点击切换历史版本`}
          >
            <History size={11.5} aria-hidden="true" />
            <span>第 {activeVersion} 版</span>
            <ChevronDown size={11} aria-hidden="true" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          sideOffset={6}
          className="hj-floating-menu w-[256px] rounded-xl border border-[#e4e5e9] bg-white p-1.5 shadow-[0_12px_32px_-8px_rgba(15,23,42,0.16)]"
        >
          <div className="px-2 py-1 text-[11px] font-medium text-[#71717a]">
            版本历史（共 {versions.length} 版 · 一键回退）
          </div>
          <div className="max-h-[220px] space-y-0.5 overflow-y-auto">
            {[...versions].reverse().map((ver) => {
              const isCurrent = ver.version === activeVersion
              return (
                <button
                  key={ver.version}
                  type="button"
                  onClick={() => void handleSwitchVersion(ver.version)}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] transition-colors ${
                    isCurrent
                      ? 'bg-[#f4f4f5] font-semibold text-[#18181b]'
                      : 'text-[#3f3f46] hover:bg-[#f8f9fa]'
                  }`}
                >
                  <span className="min-w-0 flex-1 truncate">
                    第 {ver.version} 版 · {ver.label}
                  </span>
                  {isCurrent && <Check size={13} className="shrink-0 text-[#18181b]" aria-hidden="true" />}
                </button>
              )
            })}
          </div>
        </PopoverContent>
      </Popover>
    )
  }

  return (
    <>
      <div className="omni-artifact-card my-3">
        <div className="omni-artifact-head">
          <div className="omni-artifact-title-wrap">
            <span className="omni-artifact-kind-icon" aria-hidden="true">
              <KindIcon size={14} />
            </span>
            <span className="omni-artifact-title" title={meta.title}>
              {meta.title}
            </span>
            <span className="omni-artifact-badge">{meta.kindLabel}</span>
            {renderVersionDropdown()}
          </div>

          <div className="omni-artifact-toolbar" role="toolbar" aria-label="交互办公作品操作栏">
            {isSlides && slideState && viewMode === 'preview' && (
              <>
                <div className="omni-tool-group" role="group" aria-label="幻灯片翻页">
                  <button
                    type="button"
                    className="omni-tool-icon-btn"
                    aria-label="上一页"
                    title="上一页"
                    disabled={slideState.current <= 1}
                    onClick={() => postToSandboxes('SLIDE_NAV', { delta: -1 })}
                  >
                    <ChevronLeft size={13.5} aria-hidden="true" />
                  </button>
                  <span className="omni-slide-counter">
                    {slideState.current}/{slideState.total}
                  </span>
                  <button
                    type="button"
                    className="omni-tool-icon-btn"
                    aria-label="下一页"
                    title="下一页"
                    disabled={slideState.current >= slideState.total}
                    onClick={() => postToSandboxes('SLIDE_NAV', { delta: 1 })}
                  >
                    <ChevronRight size={13.5} aria-hidden="true" />
                  </button>
                </div>
                <span className="omni-tool-sep" role="separator" aria-orientation="vertical" />
              </>
            )}

            {!isSvg && (
              <div className="omni-tool-group" role="group" aria-label="原地改稿">
                <button
                  type="button"
                  className="omni-tool-btn"
                  aria-pressed={editMode === 'text'}
                  title="点击画面文字直接修改（0 秒生效）"
                  onClick={() => toggleEditMode('text')}
                >
                  <Pencil size={12.5} aria-hidden="true" />
                  <span>改字</span>
                </button>
                <button
                  type="button"
                  className="omni-tool-btn"
                  aria-pressed={editMode === 'pick'}
                  title="点选页面局部区块让 AI 精准微调"
                  onClick={() => toggleEditMode('pick')}
                >
                  <MousePointerClick size={12.5} aria-hidden="true" />
                  <span>指哪改哪</span>
                </button>
              </div>
            )}

            <span className="omni-tool-sep" role="separator" aria-orientation="vertical" />

            <div className="omni-tool-group" role="group" aria-label="展示与导出">
              <button
                type="button"
                className="omni-tool-btn is-primary"
                title={isSlides ? '全屏沉浸放映与演讲提词' : '全屏沉浸查看与改稿'}
                onClick={() => {
                  setViewMode('preview')
                  setFullscreenOpen(true)
                }}
              >
                <Maximize2 size={12.5} aria-hidden="true" />
                <span>{isSlides ? '全屏放映' : '全屏'}</span>
              </button>
              <button
                type="button"
                className="omni-tool-btn"
                title="下载离线单文件（拔网线双击可直接打开）"
                onClick={handleDownloadOffline}
              >
                <Download size={12.5} aria-hidden="true" />
                <span>下载</span>
              </button>

              <Popover open={moreMenuOpen} onOpenChange={setMoreMenuOpen}>
                <PopoverTrigger asChild>
                  <button
                    type="button"
                    className="omni-tool-icon-btn"
                    aria-label="更多操作"
                    title="更多操作（打印 PDF / 查看源码 / 复制）"
                  >
                    <MoreHorizontal size={14} aria-hidden="true" />
                  </button>
                </PopoverTrigger>
                <PopoverContent
                  align="end"
                  sideOffset={6}
                  className="hj-floating-menu w-[176px] rounded-xl border border-[#e4e5e9] bg-white p-1.5 shadow-[0_12px_32px_-8px_rgba(15,23,42,0.16)]"
                >
                  <button
                    type="button"
                    onClick={handlePrintPdf}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[#27272a] hover:bg-[#f4f4f5]"
                  >
                    <Printer size={13} aria-hidden="true" />
                    <span>打印 / 存为 PDF</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setMoreMenuOpen(false)
                      setViewMode((m) => (m === 'code' ? 'preview' : 'code'))
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[#27272a] hover:bg-[#f4f4f5]"
                  >
                    {viewMode === 'code' ? (
                      <>
                        <Eye size={13} aria-hidden="true" />
                        <span>返回实时预览</span>
                      </>
                    ) : (
                      <>
                        <Code2 size={13} aria-hidden="true" />
                        <span>查看 HTML 源码</span>
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleCopyCode()}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[#27272a] hover:bg-[#f4f4f5]"
                  >
                    {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
                    <span>{copied ? '已复制源码' : '复制离线源码'}</span>
                  </button>
                </PopoverContent>
              </Popover>
            </div>
          </div>
        </div>

        {viewMode === 'preview' && renderEditHintBanner()}
        {viewMode === 'preview' && !fullscreenOpen && renderRegionPatchBar()}

        {viewMode === 'preview' && inlineSandbox ? (
          isSlides ? (
            <div ref={stageWrapRef} className="omni-slide-stage-wrap">
              <div
                className="omni-slide-stage-scaler"
                style={{ blockSize: `${scaledSlideHeight}px` }}
              >
                <iframe
                  ref={inlineIframeRef}
                  title={`${meta.title}（安全沙盒预览）`}
                  sandbox="allow-scripts allow-forms allow-modals"
                  srcDoc={inlineSandbox.srcDoc}
                  className="omni-slide-stage-iframe"
                  style={{
                    transform: `scale(${slideScale})`,
                  }}
                />
              </div>
            </div>
          ) : (
            <div className="omni-preview-frame-wrap">
              <iframe
                ref={inlineIframeRef}
                title={`${meta.title}（安全沙盒预览）`}
                sandbox="allow-scripts allow-forms allow-modals"
                srcDoc={inlineSandbox.srcDoc}
                className="omni-preview-iframe"
                style={{ blockSize: `${frameHeight}px` }}
              />
            </div>
          )
        ) : (
          <pre className="code-artifact-pre">
            <code>{buildOfflineDownloadHtml(currentHtml, normLang)}</code>
          </pre>
        )}

        <p className="sr-only" role="status" aria-live="polite">
          {statusLiveText}
        </p>
      </div>

      {/* 原生 <dialog> 全屏沉浸舞台弹窗（支持 16:9 放映、演讲提词与全屏态原地改稿） */}
      <dialog
        ref={dialogRef}
        className="omni-fullscreen-dialog"
        aria-labelledby={modalTitleId}
        onClose={() => {
          setFullscreenOpen(false)
          setPresenterNotesOpen(false)
        }}
      >
        {fullscreenOpen && modalSandbox && (
          <div className="omni-fullscreen-shell">
            <header className="omni-fullscreen-header">
              <div className="omni-artifact-title-wrap">
                <span className="omni-artifact-kind-icon" aria-hidden="true">
                  <KindIcon size={15} />
                </span>
                <h1 id={modalTitleId} className="omni-fullscreen-title">
                  {meta.title}
                </h1>
                <span className="omni-artifact-badge">{meta.kindLabel}</span>
                {versions.length > 1 && (
                  <span className="omni-version-static-pill">第 {activeVersion} 版</span>
                )}
              </div>

              <div className="omni-artifact-toolbar" role="toolbar" aria-label="全屏舞台工具栏">
                {isSlides && slideState && (
                  <>
                    <div className="omni-tool-group" role="group" aria-label="放映翻页">
                      <button
                        type="button"
                        className="omni-tool-icon-btn"
                        aria-label="上一页"
                        title="上一页（←）"
                        disabled={slideState.current <= 1}
                        onClick={() => postToSandboxes('SLIDE_NAV', { delta: -1 })}
                      >
                        <ChevronLeft size={15} aria-hidden="true" />
                      </button>
                      <span className="omni-slide-counter">
                        {slideState.current} / {slideState.total}
                      </span>
                      <button
                        type="button"
                        className="omni-tool-icon-btn"
                        aria-label="下一页"
                        title="下一页（→ / 空格）"
                        disabled={slideState.current >= slideState.total}
                        onClick={() => postToSandboxes('SLIDE_NAV', { delta: 1 })}
                      >
                        <ChevronRight size={15} aria-hidden="true" />
                      </button>
                    </div>
                    <button
                      type="button"
                      className="omni-tool-btn"
                      aria-pressed={presenterNotesOpen}
                      title="展开演讲者提词器与计时器"
                      onClick={() => {
                        setPresenterNotesOpen((v) => {
                          if (!v) setPresenterSeconds(0)
                          return !v
                        })
                      }}
                    >
                      <MessageSquareText size={13} aria-hidden="true" />
                      <span>演讲提词</span>
                    </button>
                    <span className="omni-tool-sep" role="separator" aria-orientation="vertical" />
                  </>
                )}

                {!isSvg && (
                  <div className="omni-tool-group" role="group" aria-label="全屏原地改稿">
                    <button
                      type="button"
                      className="omni-tool-btn"
                      aria-pressed={editMode === 'text'}
                      onClick={() => toggleEditMode('text')}
                    >
                      <Pencil size={13} aria-hidden="true" />
                      <span>直接改字</span>
                    </button>
                    <button
                      type="button"
                      className="omni-tool-btn"
                      aria-pressed={editMode === 'pick'}
                      onClick={() => toggleEditMode('pick')}
                    >
                      <MousePointerClick size={13} aria-hidden="true" />
                      <span>指哪改哪</span>
                    </button>
                  </div>
                )}

                <span className="omni-tool-sep" role="separator" aria-orientation="vertical" />

                <div className="omni-tool-group" role="group" aria-label="导出与退出">
                  <button type="button" className="omni-tool-btn" onClick={handlePrintPdf}>
                    <Printer size={13} aria-hidden="true" />
                    <span>打印 PDF</span>
                  </button>
                  <button type="button" className="omni-tool-btn" onClick={handleDownloadOffline}>
                    <Download size={13} aria-hidden="true" />
                    <span>下载离线版</span>
                  </button>
                  <button
                    type="button"
                    className="omni-tool-icon-btn"
                    aria-label="退出全屏"
                    title="退出全屏（Esc）"
                    onClick={() => setFullscreenOpen(false)}
                  >
                    <X size={16} aria-hidden="true" />
                  </button>
                </div>
              </div>
            </header>

            {renderEditHintBanner()}
            {renderRegionPatchBar()}

            <div className="omni-fullscreen-body">
              <div className={isSlides ? 'omni-fullscreen-stage is-slide-mode' : 'omni-fullscreen-stage'}>
                <iframe
                  ref={modalIframeRef}
                  title={`${meta.title}（全屏沉浸舞台）`}
                  sandbox="allow-scripts allow-forms allow-modals"
                  srcDoc={modalSandbox.srcDoc}
                  className={isSlides ? 'omni-fullscreen-iframe is-slide-16x9' : 'omni-fullscreen-iframe'}
                />
              </div>

              {isSlides && presenterNotesOpen && (
                <aside className="omni-presenter-pane" aria-label="演讲者提词与计时">
                  <div className="omni-presenter-head">
                    <span className="omni-presenter-title">演讲者提词器</span>
                    <span className="omni-presenter-clock">
                      <Clock size={12.5} aria-hidden="true" />
                      <span>{formatTimerClock(presenterSeconds)}</span>
                    </span>
                  </div>
                  <div className="omni-presenter-card">
                    <div className="omni-presenter-label">
                      当前第 {slideState?.current ?? 1} 页口语提示
                    </div>
                    <p className="omni-presenter-text">
                      {slideState?.note ||
                        '本页未单独编写提词备注；建议结合屏幕核心数字进行 30~45 秒重点阐释。'}
                    </p>
                  </div>
                  {slideState?.nextTitle && (
                    <div className="omni-presenter-next">
                      <span className="omni-presenter-label">下一页预告</span>
                      <div className="omni-presenter-next-title">{slideState.nextTitle}</div>
                    </div>
                  )}
                  <div className="omni-presenter-shortcuts">
                    键盘快捷键：← / → 或空格键翻页，Esc 退出放映
                  </div>
                </aside>
              )}
            </div>
          </div>
        )}
      </dialog>
    </>
  )
}
