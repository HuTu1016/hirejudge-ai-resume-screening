import * as React from 'react'
import {
  motion,
  useMotionValueEvent,
  useReducedMotion,
  useScroll,
  useSpring,
  useTransform,
} from 'motion/react'
import {
  Archive,
  BookOpen,
  Bot,
  Check,
  Columns2,
  Eye,
  FileSearch,
  FileText,
  Inbox,
  Lock,
  Pause,
  Play,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import type { BilingualCandidate, OfficialCopy, OfficialLang } from './landing-i18n'

interface HeroScrollStageProps {
  /** 当前语言的官网文案配置 */
  copy: OfficialCopy
  /** 当前界面语言（zh / en） */
  lang: OfficialLang
  /** 当前选中的候选人（与下方评分实景卡双向同步） */
  activeCand: BilingualCandidate
  /** 切换选中候选人回调 */
  onSelectCandidate: (id: string) => void
  /** 是否开启大模型送模脱敏态（与下方评分实景卡双向同步） */
  blindPreview: boolean
  /** 切换送模脱敏态回调 */
  onToggleBlindPreview: () => void
}

const SIDEBAR_ICONS = [Bot, FileText, Columns2, Inbox, BookOpen]
const ENTER_EASE: [number, number, number, number] = [0.22, 1, 0.36, 1]

/**
 * 首屏 Hero 滚动剧场（参考 Attio 首屏滚动交互，融合智筛 HireJudge Swiss Editorial 视觉规范）：
 * - 桌面端（>= 1024px 且未开启减少动态效果）：
 *   1. 首屏顶部居中呈现标题与双 CTA，下方自然露出主工作台窗口上半截；
 *   2. 向下滚动 0% -> 36%：标题区原地连续淡出并轻度虚化退场，同时关闭点击响应；
 *   3. 向下滚动 10% -> 68%：主工作台升至视口中央并微缩至 0.935，3 张真实业务协作副窗
 *      （隐私脱敏闸门、招聘智能体 Copilot、原文依据核验抽屉）从背后扇形滑出；
 *   4. 向下滚动 68% -> 100%：四窗全景稳定停留缓冲后随页面自然上移，承接下方指标条。
 * - 移动端（< 1024px）或开启 prefers-reduced-motion 时：自动降级为清晰无遮挡的静态纵向布局。
 */
export function HeroScrollStage({
  copy,
  lang,
  activeCand,
  onSelectCandidate,
  blindPreview,
  onToggleBlindPreview,
}: HeroScrollStageProps) {
  const runwayRef = React.useRef<HTMLElement>(null)
  const frameRef = React.useRef<HTMLDivElement>(null)
  const copyRef = React.useRef<HTMLDivElement>(null)
  const mainRef = React.useRef<HTMLDivElement>(null)
  const prefersReduced = Boolean(useReducedMotion())

  const [isDesktop, setIsDesktop] = React.useState<boolean>(() => {
    if (typeof window === 'undefined') return true
    return window.matchMedia('(min-width: 1024px)').matches
  })

  const [initialMainY, setInitialMainY] = React.useState<number>(250)
  const [copyMuted, setCopyMuted] = React.useState(false)
  const [satInteractive, setSatInteractive] = React.useState(false)
  const [demoPaused, setDemoPaused] = React.useState(false)
  const [verifyingIdx, setVerifyingIdx] = React.useState<number | null>(null)
  const [copilotStepIdx, setCopilotStepIdx] = React.useState<number>(2)

  // 监听桌面端断点变化，避免窄屏启用横向扇形展开导致遮挡
  React.useEffect(() => {
    if (typeof window === 'undefined') return
    const mq = window.matchMedia('(min-width: 1024px)')
    const onChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches)
    setIsDesktop(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])

  const enableScrollChoreography = isDesktop && !prefersReduced

  // 按实际渲染尺寸动态计算 scrollY=0 时主窗口下移距离，彻底杜绝任意屏幕高度/缩放下的重叠
  React.useLayoutEffect(() => {
    if (!enableScrollChoreography) return

    const measure = () => {
      const frame = frameRef.current
      const copyEl = copyRef.current
      const mainEl = mainRef.current
      if (!frame || !copyEl || !mainEl) return
      const frameH = frame.clientHeight
      const copyBottom = copyEl.offsetTop + copyEl.offsetHeight
      const mainH = mainEl.offsetHeight || 420
      const centeredTop = (frameH - mainH) / 2
      // 保证主窗顶边始终位于标题区底部下方至少 44px，并在首屏下半区露出自然半截
      const desiredTop = Math.max(copyBottom + 44, Math.round(frameH * 0.53))
      const nextY = Math.max(160, Math.round(desiredTop - centeredTop))
      setInitialMainY((prev) => (Math.abs(prev - nextY) <= 1 ? prev : nextY))
    }

    measure()
    window.addEventListener('resize', measure)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    if (ro) {
      if (frameRef.current) ro.observe(frameRef.current)
      if (copyRef.current) ro.observe(copyRef.current)
      if (mainRef.current) ro.observe(mainRef.current)
    }
    return () => {
      window.removeEventListener('resize', measure)
      ro?.disconnect()
    }
  }, [enableScrollChoreography, lang])

  // 以 Hero 跑道容器顶部贴合 64px 粘性顶栏为起点（scrollY = 0），底边到达视口底边为终点
  const { scrollYProgress } = useScroll({
    target: runwayRef,
    offset: ['start 64px', 'end end'],
  })

  // 紧致无过冲阻尼，兼顾 Windows 滚轮分段步进与触控板跟手顺滑度
  const smoothProgress = useSpring(scrollYProgress, {
    stiffness: 240,
    damping: 34,
    mass: 0.25,
  })

  // 随滚动切换文字区与副窗的点击响应，防止淡出文字误吞主工作台点击事件
  useMotionValueEvent(scrollYProgress, 'change', (latest) => {
    if (!enableScrollChoreography) return
    const nextCopyMuted = latest > 0.16
    const nextSatInteractive = latest > 0.28
    setCopyMuted((prev) => (prev === nextCopyMuted ? prev : nextCopyMuted))
    setSatInteractive((prev) => (prev === nextSatInteractive ? prev : nextSatInteractive))
  })

  // 当切换为静态降级态时恢复完整可交互状态；动态态则同步初始滚动进度（防止中途刷新误态）
  React.useEffect(() => {
    if (!enableScrollChoreography) {
      setCopyMuted(false)
      setSatInteractive(true)
      return
    }
    const current = scrollYProgress.get()
    setCopyMuted(current > 0.16)
    setSatInteractive(current > 0.28)
  }, [enableScrollChoreography, scrollYProgress])

  // 主工作台与智能体副窗的温和动态演示循环（支持用户一键暂停，并遵循 reduced-motion）
  React.useEffect(() => {
    if (prefersReduced || demoPaused) {
      setVerifyingIdx(null)
      setCopilotStepIdx(2)
      return
    }
    let cycle = 0
    let resetTimer: number | undefined
    const interval = window.setInterval(() => {
      const candCount = copy.candidates.length
      if (candCount > 0) {
        const target = cycle % candCount
        setVerifyingIdx(target)
        resetTimer = window.setTimeout(() => {
          setVerifyingIdx(null)
        }, 1150)
      }
      setCopilotStepIdx(cycle % copy.hero.stage.copilotCard.steps.length)
      cycle += 1
    }, 3400)

    return () => {
      window.clearInterval(interval)
      if (resetTimer !== undefined) window.clearTimeout(resetTimer)
    }
  }, [prefersReduced, demoPaused, copy.candidates.length, copy.hero.stage.copilotCard.steps.length])

  // ==================== 连续滚动插值映射（仅操作 GPU 合成属性与轻量滤镜） ====================
  // 1. 顶部居中标题区：在主窗上浮覆盖前快速淡出虚化退入景深
  const copyOpacity = useTransform(smoothProgress, [0, 0.16, 0.28], [1, 0.36, 0])
  const copyY = useTransform(smoothProgress, [0, 0.28], [0, -24])
  const copyScale = useTransform(smoothProgress, [0, 0.28], [1, 0.968])
  const copyBlur = useTransform(smoothProgress, [0, 0.11, 0.27], ['blur(0px)', 'blur(1.5px)', 'blur(6px)'])

  // 2. 底部光感气氛层随展开增强
  const glowOpacity = useTransform(smoothProgress, [0, 0.48], [0.42, 0.95])

  // 3. 中央主工作台窗口：由动态安全位置上浮至正中央并微缩至 0.935
  const mainY = useTransform(smoothProgress, [0, 0.46], [initialMainY, 0])
  const mainScale = useTransform(smoothProgress, [0.08, 0.56], [1, 0.935])

  // 4. 三张协作副窗：错峰扇形滑出，构建 1 主窗 + 3 副窗立体工作台全景
  const satPrivacyOpacity = useTransform(smoothProgress, [0.16, 0.36, 0.6], [0, 0.88, 1])
  const satPrivacyX = useTransform(smoothProgress, [0.16, 0.62], [116, 0])
  const satPrivacyY = useTransform(smoothProgress, [0.16, 0.62], [86, 0])
  const satPrivacyScale = useTransform(smoothProgress, [0.16, 0.62], [0.88, 1])

  const satCopilotOpacity = useTransform(smoothProgress, [0.24, 0.44, 0.66], [0, 0.94, 1])
  const satCopilotX = useTransform(smoothProgress, [0.24, 0.66], [46, 0])
  const satCopilotY = useTransform(smoothProgress, [0.24, 0.66], [48, 0])
  const satCopilotScale = useTransform(smoothProgress, [0.24, 0.66], [0.92, 1])

  const satEvidenceOpacity = useTransform(smoothProgress, [0.19, 0.4, 0.63], [0, 0.9, 1])
  const satEvidenceX = useTransform(smoothProgress, [0.19, 0.64], [-116, 0])
  const satEvidenceY = useTransform(smoothProgress, [0.19, 0.64], [78, 0])
  const satEvidenceScale = useTransform(smoothProgress, [0.19, 0.64], [0.88, 1])

  const stage = copy.hero.stage
  const formatCandidateName = (cand: BilingualCandidate) =>
    blindPreview
      ? cand.blindCode
      : lang === 'zh'
        ? `${cand.realName}（${cand.blindCode}）`
        : `${cand.realName} (${cand.blindCode})`

  // 统一错峰进场辅助配置（reduced-motion 时直接呈现最终静止态）
  const enterMotion = (delay: number) =>
    prefersReduced
      ? {}
      : {
          initial: { opacity: 0, y: 12, filter: 'blur(4px)' },
          animate: { opacity: 1, y: 0, filter: 'blur(0px)' },
          transition: { duration: 0.48, delay, ease: ENTER_EASE },
        }

  // 静态降级态显式重置行内动画样式，防止桌面滚动中途缩窄至移动端时残留 opacity:0 / transform
  const staticResetStyle: React.CSSProperties = {
    opacity: 1,
    transform: 'none',
    filter: 'none',
    pointerEvents: 'auto',
  }

  return (
    <section
      id="top"
      ref={runwayRef}
      className={
        enableScrollChoreography
          ? 'off-band-dark off-hero-runway is-scroll-stage'
          : 'off-band-dark off-hero-runway is-static-stage'
      }
    >
      <div ref={frameRef} className="off-hero-sticky-frame">
        {/* 建筑感细竖纹与克制暖橙气氛基底 */}
        <motion.div
          className="off-hero-atmosphere"
          aria-hidden="true"
          style={enableScrollChoreography ? { opacity: glowOpacity } : undefined}
        />

        {/* ==================== 上层：居中标题与双 CTA（滚动时原地虚化退场） ==================== */}
        <motion.div
          ref={copyRef}
          className="off-hero-copy-layer"
          style={
            enableScrollChoreography
              ? {
                  opacity: copyOpacity,
                  y: copyY,
                  scale: copyScale,
                  filter: copyBlur,
                  pointerEvents: copyMuted ? 'none' : 'auto',
                }
              : staticResetStyle
          }
        >
          <div className="off-container off-hero-copy-inner">
            <motion.div className="off-hero-pill-wrap" {...enterMotion(0.02)}>
              <span className="off-hero-pill">
                <span className="off-hero-pill-dot" aria-hidden="true" />
                <span>{copy.hero.eyebrow}</span>
              </span>
            </motion.div>

            <motion.h1 className="off-h1 off-hero-title" {...enterMotion(0.09)}>
              {copy.hero.titleLine1}
              <br />
              <span className="off-accent-text">{copy.hero.titleLine2}</span>
            </motion.h1>

            <motion.p className="off-lead off-hero-lead" {...enterMotion(0.16)}>
              {copy.hero.lead}
            </motion.p>

            <motion.div className="off-cta-row off-hero-cta-center" {...enterMotion(0.22)}>
              <a href="/workbench" className="off-btn-primary">
                {copy.hero.primaryCta}
              </a>
              <a href="#how-it-works" className="off-btn-outline-dark">
                {copy.hero.secondaryCta}
              </a>
            </motion.div>
          </div>
        </motion.div>

        {/* ==================== 下层：1 主工作台 + 3 联动副窗全景舞台 ==================== */}
        <div className="off-hero-stage-shell">
          <div className="off-hero-stage-canvas">
            {/* ---------- 副窗 1（左上 · 浅骨白纸面）：大模型送模隐私脱敏闸门 ---------- */}
            <motion.aside
              aria-label={stage.privacyCard.title}
              className={
                blindPreview
                  ? 'off-hero-sat off-hero-sat-privacy is-blind-active'
                  : 'off-hero-sat off-hero-sat-privacy'
              }
              style={
                enableScrollChoreography
                  ? {
                      opacity: satPrivacyOpacity,
                      x: satPrivacyX,
                      y: satPrivacyY,
                      scale: satPrivacyScale,
                      pointerEvents: satInteractive ? 'auto' : 'none',
                    }
                  : staticResetStyle
              }
            >
              <div className="off-sat-head">
                <span className="off-sat-title-group">
                  <ShieldCheck size={13} strokeWidth={2} className="off-sat-icon-olive" aria-hidden="true" />
                  <span>{stage.privacyCard.badge}</span>
                </span>
                <button
                  type="button"
                  className="off-sat-pill-btn"
                  onClick={onToggleBlindPreview}
                  aria-pressed={blindPreview}
                >
                  {blindPreview ? stage.privacyCard.activeLabel : stage.privacyCard.standbyLabel}
                </button>
              </div>
              <p className="off-sat-sub">{stage.privacyCard.title}</p>
              <div className="off-sat-redact-list">
                <div className="off-sat-redact-row">
                  <span className="off-sat-field">{stage.privacyCard.nameField}</span>
                  <span className="off-sat-raw">{activeCand.realName}</span>
                  <span className="off-sat-arrow" aria-hidden="true">
                    →
                  </span>
                  <span className="off-sat-token">{activeCand.blindCode}</span>
                </div>
                <div className="off-sat-redact-row">
                  <span className="off-sat-field">{stage.privacyCard.contactField}</span>
                  <span className="off-sat-raw">{stage.privacyCard.contactRaw}</span>
                  <span className="off-sat-arrow" aria-hidden="true">
                    →
                  </span>
                  <span className="off-sat-token">{stage.privacyCard.contactMasked}</span>
                </div>
              </div>
              <div className="off-sat-foot">
                <strong>{stage.privacyCard.llmRuleVal}</strong>
              </div>
            </motion.aside>

            {/* ---------- 中央主窗（骨白纸面高对比）：HireJudge 岗位与候选人工作台 ---------- */}
            {/* 注意：禁止在 animate 中设置 y，避免进场结束后覆盖 scroll 驱动的 mainY 导致主窗上跳遮挡标题 */}
            <motion.div
              ref={mainRef}
              className="off-hero-main-window"
              aria-label={copy.hero.cardAria}
              style={
                enableScrollChoreography
                  ? {
                      y: mainY,
                      scale: mainScale,
                    }
                  : staticResetStyle
              }
              {...(prefersReduced
                ? {}
                : {
                    initial: { opacity: 0 },
                    animate: { opacity: 1 },
                    transition: { duration: 0.52, delay: 0.2, ease: ENTER_EASE },
                  })}
            >
              {/* 顶部窗口工具条 */}
              <div className="off-win-chrome">
                <div className="off-win-chrome-left">
                  <span className="off-win-dots" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                  <span className="off-win-crumb">{stage.windowBreadcrumb}</span>
                </div>

                <div className="off-win-chrome-actions">
                  <button
                    type="button"
                    className={blindPreview ? 'off-win-blind-btn is-on' : 'off-win-blind-btn'}
                    onClick={onToggleBlindPreview}
                    aria-pressed={blindPreview}
                  >
                    {blindPreview ? (
                      <>
                        <Lock size={11} aria-hidden="true" />
                        <span>{copy.hero.blindOn}</span>
                      </>
                    ) : (
                      <>
                        <Eye size={11} aria-hidden="true" />
                        <span>{copy.hero.blindOff}</span>
                      </>
                    )}
                  </button>

                  {!prefersReduced && (
                    <button
                      type="button"
                      className="off-win-pause-btn"
                      onClick={() => setDemoPaused((p) => !p)}
                      aria-label={demoPaused ? stage.resumeDemo : stage.pauseDemo}
                      title={demoPaused ? stage.resumeDemo : stage.pauseDemo}
                    >
                      {demoPaused ? (
                        <Play size={11} aria-hidden="true" />
                      ) : (
                        <Pause size={11} aria-hidden="true" />
                      )}
                      <span>{demoPaused ? stage.resumeDemo : stage.pauseDemo}</span>
                    </button>
                  )}
                </div>
              </div>

              {/* 工作台双栏内容区 */}
              <div className="off-win-body">
                {/* 左侧微型模块导航（桌面宽屏展示） */}
                <div className="off-win-sidebar" aria-hidden="true">
                  <div className="off-win-side-brand">
                    <span className="off-brand-mark is-xs" />
                    <span>HireJudge</span>
                  </div>
                  <ul className="off-win-side-nav">
                    {stage.sidebarNav.map((label, idx) => {
                      const Icon = SIDEBAR_ICONS[idx % SIDEBAR_ICONS.length]
                      return (
                        <li key={label} className={idx === 1 ? 'is-active' : undefined}>
                          <Icon size={13} strokeWidth={1.8} />
                          <span>{label}</span>
                        </li>
                      )
                    })}
                  </ul>
                  <div className="off-win-side-job">
                    <Archive size={12} strokeWidth={1.8} />
                    <div>
                      <strong>{copy.hero.jobTitle}</strong>
                      <span>{stage.activeJobCount}</span>
                    </div>
                  </div>
                </div>

                {/* 右侧候选人排序与权重主区 */}
                <div className="off-win-main">
                  <div className="off-win-toolbar">
                    <div>
                      <p className="off-win-job-title">{copy.hero.jobTitle}</p>
                    </div>

                    <div className="off-win-weights" aria-label={copy.hero.caption}>
                      {stage.weights.map((w) => (
                        <span key={w.label} className="off-win-weight-pill">
                          <span>{w.label}</span>
                          <strong>{w.pct}</strong>
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* 表头 */}
                  <div className="off-win-table-head" aria-hidden="true">
                    <span>{stage.colCandidate}</span>
                    <span>{stage.colTags}</span>
                    <span>{stage.colVerify}</span>
                    <span style={{ textAlign: 'end' }}>{stage.colScore}</span>
                  </div>

                  {/* 候选人可点击排序列表 */}
                  <div className="off-win-rows">
                    {copy.candidates.map((cand, idx) => {
                      const isSelected = cand.id === activeCand.id
                      const isVerifying = verifyingIdx === idx && !isSelected
                      return (
                        <button
                          key={cand.id}
                          type="button"
                          aria-pressed={isSelected}
                          onClick={() => onSelectCandidate(cand.id)}
                          className={isSelected ? 'off-win-row is-selected' : 'off-win-row'}
                        >
                          <div className="off-win-row-top">
                            <div className="off-win-cand-col">
                              <span className="off-win-cand-name">{formatCandidateName(cand)}</span>
                              <span className="off-win-cand-status">{cand.heroStatus}</span>
                            </div>

                            <div className="off-win-tags-col">
                              {cand.matched.slice(0, 2).map((skill) => (
                                <span key={skill} className="off-chip-match is-compact">
                                  {skill}
                                </span>
                              ))}
                            </div>

                            <div className="off-win-verify-col">
                              <span
                                className={
                                  isVerifying ? 'off-win-ai-pill is-thinking' : 'off-win-ai-pill'
                                }
                              >
                                <Sparkles size={10} aria-hidden="true" />
                                <span>{isVerifying ? stage.verifyingLabel : stage.verifiedLabel}</span>
                              </span>
                            </div>

                            <div className="off-win-score-col">
                              <span className={cand.isTop ? 'off-hero-cand-score is-top' : 'off-hero-cand-score'}>
                                {cand.score}
                              </span>
                            </div>
                          </div>

                          {isSelected && (
                            <div className="off-win-row-detail">
                              <div className="off-win-dim-strip">
                                {cand.dims.map((d) => (
                                  <div key={d.label} className="off-win-dim-chip">
                                    <span>{d.label}</span>
                                    <strong>{d.value}</strong>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </button>
                      )
                    })}
                  </div>

                  <div className="off-win-footer-note is-verdict">
                    <span>{activeCand.heroVerdict}</span>
                  </div>
                </div>
              </div>
            </motion.div>

            {/* ---------- 副窗 2（左下前景 · 深曜石黑高对比）：招聘智能体 Copilot 执行流 ---------- */}
            <motion.aside
              aria-label={stage.copilotCard.title}
              className="off-hero-sat off-hero-sat-copilot"
              style={
                enableScrollChoreography
                  ? {
                      opacity: satCopilotOpacity,
                      x: satCopilotX,
                      y: satCopilotY,
                      scale: satCopilotScale,
                      pointerEvents: satInteractive ? 'auto' : 'none',
                    }
                  : staticResetStyle
              }
            >
              <div className="off-sat-dark-head">
                <span className="off-sat-dark-brand">
                  <Bot size={13} strokeWidth={2} className="off-accent-text" aria-hidden="true" />
                  <span>{stage.copilotCard.title}</span>
                </span>
                <span className="off-sat-mode-badge">{stage.copilotCard.modeBadge}</span>
              </div>

              <div className="off-sat-prompt-box">
                <span className="off-accent-text" aria-hidden="true">
                  &gt;
                </span>
                <span>{stage.copilotCard.prompt}</span>
              </div>

              <ul className="off-sat-step-list">
                {stage.copilotCard.steps.map((stepText, idx) => {
                  const isActive = idx === copilotStepIdx
                  return (
                    <li key={stepText} className={isActive ? 'is-live' : undefined}>
                      <span className="off-sat-step-mark" aria-hidden="true">
                        {isActive ? '●' : <Check size={11} strokeWidth={2.4} />}
                      </span>
                      <span>{stepText}</span>
                    </li>
                  )
                })}
              </ul>

              <div className="off-sat-dark-foot">
                <span className="off-sat-live-dot" aria-hidden="true" />
                <span>{stage.copilotCard.footerNote}</span>
              </div>
            </motion.aside>

            {/* ---------- 副窗 3（右侧 · 骨白纸面）：简历原文依据核验抽屉（随候选人联动） ---------- */}
            <motion.aside
              aria-label={stage.evidenceCard.title}
              className="off-hero-sat off-hero-sat-evidence"
              style={
                enableScrollChoreography
                  ? {
                      opacity: satEvidenceOpacity,
                      x: satEvidenceX,
                      y: satEvidenceY,
                      scale: satEvidenceScale,
                      pointerEvents: satInteractive ? 'auto' : 'none',
                    }
                  : staticResetStyle
              }
            >
              <div className="off-sat-head">
                <span className="off-sat-title-group">
                  <FileSearch size={13} strokeWidth={2} className="off-sat-icon-rust" aria-hidden="true" />
                  <span>{stage.evidenceCard.title}</span>
                </span>
                <span className="off-sat-score-pill">{activeCand.score} / 100</span>
              </div>

              <div className="off-sat-ev-cand">{formatCandidateName(activeCand)}</div>

              <div className="off-sat-quote-block">
                <span className="off-sat-quote-label">{stage.evidenceCard.quoteLabel}</span>
                <p>{activeCand.heroEvidence}</p>
              </div>

              <div className="off-sat-bars">
                {activeCand.dims.map((dim) => (
                  <div key={dim.label} className="off-sat-bar-item">
                    <div className="off-sat-bar-meta">
                      <span>{dim.label}</span>
                      <strong>{dim.value}</strong>
                    </div>
                    <div className="off-sat-bar-track">
                      <div className="off-sat-bar-fill" style={{ inlineSize: `${dim.value}%` }} />
                    </div>
                  </div>
                ))}
              </div>

              <div className="off-sat-chip-row">
                {activeCand.matched.slice(0, 2).map((m) => (
                  <span key={m} className="off-chip-match is-compact">
                    {m}
                  </span>
                ))}
                {activeCand.missing.slice(0, 1).map((m) => (
                  <span key={m} className="off-chip-miss is-compact">
                    {m}
                  </span>
                ))}
              </div>
            </motion.aside>
          </div>
        </div>
      </div>
    </section>
  )
}
