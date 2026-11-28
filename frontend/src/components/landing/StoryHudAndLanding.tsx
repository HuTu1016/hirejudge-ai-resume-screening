import * as React from 'react'
import { cn } from '@/lib/utils'
import {
  CANDIDATE_MODELS,
  LANGGRAPH_AGENTS,
  STAGE7_GATES,
  STORY_ACTS,
  getActIndex,
} from './landing-data'
import { CssLockBadge } from './FrostedResumeCard'
import { Stage3DViewport } from './Stage3DViewport'

/** 纯 CSS 三条层叠筛选线品牌标志（零 SVG） */
function CssBrandMark({ size = 'md' }: { size?: 'sm' | 'md' }) {
  const box = size === 'sm' ? 'h-6 w-6 rounded-md' : 'h-8 w-8 rounded-lg'
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex shrink-0 flex-col items-center justify-center gap-[3px] border border-sky-400/45 bg-sky-400/15 shadow-[0_0_16px_rgba(56,189,248,0.25)]',
        box
      )}
    >
      <span className="h-[2px] w-4 rounded-full bg-sky-300" />
      <span className="h-[2px] w-2.5 rounded-full bg-sky-200" />
      <span className="h-[2px] w-1.5 rounded-full bg-white" />
    </span>
  )
}

/**
 * 智筛 (HireJudge) 官网首页 `/`
 * 100% 纯 HTML DOM + CSS 3D 代码实现（零 <img>、零 <canvas>、零 <svg>）
 * 修复说明：
 * 1. 顶部导航栏全部 whitespace-nowrap shrink-0，开启盲评模式绝不换行；
 * 2. 移除遮挡右侧 3D 底座的宽导轨，改用最右边缘 26px 极简刻度指示器 + 底部字幕舱内置 01~05 分幕胶囊一键切换。
 */
export default function StoryHudAndLanding() {
  const trackRef = React.useRef<HTMLElement>(null)
  const [progress, setProgress] = React.useState(0)
  const [selectedId, setSelectedId] = React.useState<string>('liming')
  const [blindMode, setBlindMode] = React.useState(false)
  const [hudCollapsed, setHudCollapsed] = React.useState(false)

  const activeCandidate = React.useMemo(
    () => CANDIDATE_MODELS.find((c) => c.id === selectedId) ?? CANDIDATE_MODELS[0],
    [selectedId]
  )
  const activeActIdx = getActIndex(progress)
  const activeAct = STORY_ACTS[activeActIdx]

  React.useEffect(() => {
    const root = document.documentElement
    root.style.backgroundColor = '#080a0f'
    root.style.colorScheme = 'dark'
    document.querySelector('#theme-color-meta')?.setAttribute('content', '#080a0f')
    document.title = '智筛 HireJudge — 基于大模型智能体的智能简历筛选与岗位匹配系统'
  }, [])

  React.useEffect(() => {
    let targetP = 0
    let currentP = 0
    let rafId = 0

    const tick = () => {
      const diff = targetP - currentP
      if (Math.abs(diff) < 0.0008) {
        currentP = targetP
        setProgress(currentP)
        rafId = 0
        return
      }
      currentP += diff * 0.16
      setProgress(currentP)
      rafId = requestAnimationFrame(tick)
    }

    const onScroll = () => {
      const track = trackRef.current
      if (!track) return
      const rect = track.getBoundingClientRect()
      const scrollable = rect.height - window.innerHeight
      targetP = scrollable > 0 ? Math.min(1, Math.max(0, -rect.top / scrollable)) : 0
      if (!rafId) rafId = requestAnimationFrame(tick)
    }

    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      cancelAnimationFrame(rafId)
    }
  }, [])

  const scrollToAct = (idx: number) => {
    const track = trackRef.current
    if (!track) return
    const scrollable = track.offsetHeight - window.innerHeight
    const anchorRatios = [0.0, 0.39, 0.62, 0.84, 0.96]
    const top = track.offsetTop + (anchorRatios[idx] ?? 0) * scrollable
    window.scrollTo({ top, behavior: 'smooth' })
  }

  return (
    <div className="min-h-screen bg-[#080a0f] text-slate-100 antialiased selection:bg-sky-400/30 selection:text-white">
      {/* ==================== 顶部单行极简毛玻璃导航栏（严禁折行） ==================== */}
      <header className="fixed inset-x-0 top-0 z-50 border-b border-white/[0.07] bg-[#080a0f]/70 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-8">
          <a href="#story" className="flex shrink-0 items-center gap-2.5 whitespace-nowrap">
            <CssBrandMark />
            <span className="text-base font-bold tracking-tight text-white">智筛</span>
            <span className="hidden font-mono text-xs text-slate-400 xl:inline">HireJudge · Pure CSS 3D</span>
          </a>

          {/* 中部：紧凑候选人切换 + AES-GCM 盲评切换（单行不换行） */}
          <div className="hidden shrink-0 items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] p-1 lg:flex">
            <span className="whitespace-nowrap px-2 text-[11px] text-slate-400">焦点:</span>
            {CANDIDATE_MODELS.map((c, idx) => {
              const active = c.id === activeCandidate.id
              const shortBlind = `#${String.fromCharCode(65 + idx)}0${idx + 1}`
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setSelectedId(c.id)}
                  className={cn(
                    'whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium transition-all',
                    active
                      ? 'bg-sky-400/25 text-white shadow-[0_0_12px_rgba(56,189,248,0.35)] ring-1 ring-sky-300/60'
                      : 'text-slate-400 hover:text-slate-200'
                  )}
                >
                  {blindMode ? shortBlind : c.name} · {c.finalScore}分
                </button>
              )
            })}
            <div className="mx-1 h-3.5 w-px bg-white/10" />
            <button
              type="button"
              onClick={() => setBlindMode((v) => !v)}
              className={cn(
                'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1 text-xs font-medium transition-all',
                blindMode
                  ? 'bg-amber-400/20 text-amber-200 ring-1 ring-amber-300/60'
                  : 'text-slate-300 hover:bg-white/10'
              )}
            >
              <CssLockBadge locked={blindMode} />
              <span>{blindMode ? '盲评脱敏中' : '明文视图'}</span>
            </button>
          </div>

          {/* 右侧：章节锚点 + 纯享切换 + 工作台入口 */}
          <nav aria-label="主导航" className="flex shrink-0 items-center gap-2">
            <a
              href="#architecture"
              className="hidden whitespace-nowrap rounded-md px-2 py-1.5 text-xs font-medium text-slate-300 transition hover:text-white md:inline-block"
            >
              四智能体架构
            </a>
            <a
              href="#evaluation"
              className="hidden whitespace-nowrap rounded-md px-2 py-1.5 text-xs font-medium text-slate-300 transition hover:text-white md:inline-block"
            >
              九项评测
            </a>
            <button
              type="button"
              onClick={() => setHudCollapsed((v) => !v)}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-white/15 bg-white/[0.05] px-3 text-xs text-slate-300 transition hover:border-white/30 hover:text-white"
            >
              <span className={cn('h-1.5 w-1.5 rounded-full', hudCollapsed ? 'bg-sky-300' : 'bg-slate-400')} />
              <span>{hudCollapsed ? '显示字幕' : '纯享 3D'}</span>
            </button>
            <a
              href="/workbench"
              className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-gradient-to-r from-sky-400 to-cyan-300 px-3.5 text-xs font-bold text-slate-950 shadow-[0_0_20px_rgba(56,189,248,0.45)] transition hover:brightness-110"
            >
              <span>进入工作台</span>
              <span aria-hidden="true">→</span>
            </a>
          </nav>
        </div>
      </header>

      {/* ==================== 五幕滚动 3D 叙事轨道（600vh） ==================== */}
      <section
        ref={trackRef}
        id="story"
        aria-label="五幕 3D 滚动交互叙事"
        className="relative h-[600vh]"
      >
        <div className="sticky top-0 h-[100svh] w-full overflow-hidden">
          {/* 底层 100% 纯 HTML DIV + CSS 3D 舞台 */}
          <Stage3DViewport
            progress={progress}
            activeCandidate={activeCandidate}
            onSelectCandidate={setSelectedId}
            blindMode={blindMode}
            onToggleBlindMode={() => setBlindMode((v) => !v)}
          />

          {/* 最右侧极窄（26px）垂直刻度指示条，绝不遮挡舞台右侧的岗位底座与王丽卡片 */}
          <nav
            aria-label="五幕刻度导轨"
            className="absolute right-2.5 top-1/2 z-40 hidden -translate-y-1/2 flex-col items-center gap-2.5 md:flex"
          >
            {STORY_ACTS.map((act, i) => {
              const active = i === activeActIdx
              return (
                <button
                  key={act.id}
                  type="button"
                  onClick={() => scrollToAct(i)}
                  title={`${act.indexLabel} · ${act.eyebrow}`}
                  aria-label={`跳转到第 ${i + 1} 幕：${act.eyebrow}`}
                  aria-current={active ? 'step' : undefined}
                  className="group flex flex-col items-center gap-1 py-0.5"
                >
                  <span
                    className={cn(
                      'font-mono text-[10px] font-bold transition-colors',
                      active ? 'text-sky-300' : 'text-slate-600 group-hover:text-slate-300'
                    )}
                  >
                    {act.indexLabel}
                  </span>
                  <span
                    className={cn(
                      'w-[3px] rounded-full transition-all duration-300',
                      active
                        ? 'h-7 bg-sky-300 shadow-[0_0_10px_#38bdf8]'
                        : 'h-3 bg-white/15 group-hover:bg-white/40'
                    )}
                  />
                </button>
              )
            })}
          </nav>

          {/* 底部 VisionOS 悬浮叙事字幕舱（内置 01~05 分幕快速切换按钮） */}
          {!hudCollapsed && (
            <div className="pointer-events-none absolute inset-x-0 bottom-3 z-40 flex flex-col items-center gap-2 px-4 sm:bottom-4">
              {/* 上方超紧凑 01~05 分幕一键跳转胶囊 */}
              <div className="pointer-events-auto hidden items-center gap-1 rounded-full border border-white/10 bg-slate-950/75 p-1 backdrop-blur-xl sm:flex">
                {STORY_ACTS.map((act, i) => {
                  const active = i === activeActIdx
                  return (
                    <button
                      key={act.id}
                      type="button"
                      onClick={() => scrollToAct(i)}
                      className={cn(
                        'whitespace-nowrap rounded-full px-3 py-1 text-[11px] font-medium transition-all',
                        active
                          ? 'bg-sky-400/25 text-white ring-1 ring-sky-300/60'
                          : 'text-slate-400 hover:bg-white/5 hover:text-slate-200'
                      )}
                    >
                      <span className="mr-1 font-mono font-bold text-sky-300">{act.indexLabel}</span>
                      {act.eyebrow.split(' · ')[0]}
                    </button>
                  )
                })}
              </div>

              {/* 字幕舱主体 */}
              <div className="pointer-events-auto flex w-full max-w-[1040px] flex-col justify-between gap-3 rounded-2xl border border-white/15 bg-slate-950/80 px-5 py-3 shadow-[0_20px_50px_rgba(0,0,0,0.85)] backdrop-blur-2xl md:flex-row md:items-center">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center rounded-md bg-sky-400/20 px-2 py-0.5 font-mono text-[11px] font-bold text-sky-300 ring-1 ring-sky-300/40">
                      {activeAct.indexLabel} / 05 · {activeAct.rangeLabel}
                    </span>
                    <span className="text-xs font-semibold tracking-wider text-slate-300">
                      {activeAct.eyebrow}
                    </span>
                    <span className="hidden font-mono text-[11px] text-slate-500 sm:inline">
                      | {Math.round(progress * 100)}%
                    </span>
                  </div>
                  <h1 className="mt-1 truncate text-base font-bold text-white sm:text-[17px]">
                    {activeAct.title}
                  </h1>
                  <p className="mt-0.5 line-clamp-1 text-xs text-slate-300/90 sm:text-[13px]">
                    {activeAct.subtitle}
                  </p>
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {activeAct.metrics.map((m) => (
                    <div
                      key={m.label}
                      className="rounded-xl border border-white/10 bg-white/[0.04] px-3 py-1.5"
                    >
                      <p className="text-[10px] text-slate-400">{m.label}</p>
                      <p className="font-mono text-xs font-bold text-sky-200">{m.value}</p>
                    </div>
                  ))}
                  <a
                    href="/workbench"
                    className="inline-flex h-10 items-center gap-1.5 whitespace-nowrap rounded-xl bg-sky-400 px-4 text-xs font-bold text-slate-950 shadow-[0_0_20px_rgba(56,189,248,0.4)] transition hover:bg-sky-300"
                  >
                    <span>体验工作台</span>
                    <span aria-hidden="true">→</span>
                  </a>
                </div>
              </div>
            </div>
          )}

          {/* 底边全局滚动进度细线 */}
          <div aria-hidden="true" className="absolute inset-x-0 bottom-0 z-50 h-[2px] bg-white/10">
            <div
              className="h-full origin-left bg-gradient-to-r from-sky-400 via-cyan-300 to-purple-400"
              style={{ transform: `scaleX(${progress})` }}
            />
          </div>
        </div>
      </section>

      {/* ==================== 下半页：LangGraph 四智能体工程架构 ==================== */}
      <section
        id="architecture"
        className="relative z-10 border-t border-white/10 bg-[#080a0f] px-6 py-24 sm:px-10 lg:px-16"
      >
        <div className="mx-auto max-w-6xl">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <div>
              <p className="inline-flex items-center gap-2 font-mono text-xs font-semibold uppercase tracking-widest text-sky-300">
                <span className="h-2 w-2 rounded-full bg-sky-400 shadow-[0_0_8px_#38bdf8]" />
                <span>LangGraph 4-Agent Pipeline</span>
              </p>
              <h2 className="mt-3 text-3xl font-bold tracking-tight text-white sm:text-4xl">
                四智能体协同流水线 + 代码级确定性防伪裁决
              </h2>
            </div>
            <p className="max-w-md text-sm leading-relaxed text-slate-400">
              大模型仅负责语义理解与证据提取；最终加权总分、一票否决封顶（≤50分）与越狱注入锁定全部由后端确定性代码执行。
            </p>
          </div>

          <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {LANGGRAPH_AGENTS.map((agent) => (
              <div
                key={agent.id}
                className="flex flex-col justify-between rounded-2xl border border-white/10 bg-white/[0.03] p-6 backdrop-blur-md transition hover:border-sky-400/40 hover:bg-white/[0.05]"
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-bold text-sky-300">NODE {agent.step}</span>
                    <span className="rounded-full border border-white/10 bg-white/5 px-2.5 py-0.5 font-mono text-[11px] text-slate-300">
                      {agent.id}
                    </span>
                  </div>
                  <h3 className="mt-5 text-lg font-bold text-white">{agent.title}</h3>
                  <p className="mt-2.5 text-xs leading-relaxed text-slate-400">{agent.summary}</p>
                </div>
                <div className="mt-6 space-y-1.5 border-t border-white/10 pt-4 font-mono text-[11px] text-slate-300">
                  {agent.io.map((line) => (
                    <p key={line} className="truncate">
                      {line}
                    </p>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ==================== Stage 7 九项量化门控评测矩阵 ==================== */}
      <section
        id="evaluation"
        className="relative z-10 border-t border-white/10 bg-[#0b0e16] px-6 py-24 sm:px-10 lg:px-16"
      >
        <div className="mx-auto max-w-6xl">
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <div>
              <p className="inline-flex items-center gap-2 font-mono text-xs font-semibold uppercase tracking-widest text-emerald-300">
                <span className="h-2 w-2 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399]" />
                <span>Stage 7 Quantitative Gates (V1 → V2 → V3)</span>
              </p>
              <h2 className="mt-3 text-3xl font-bold tracking-tight text-white sm:text-4xl">
                九道量化评测门控，V3 生产核验版 100% 通过
              </h2>
            </div>
            <a
              href="/workbench"
              className="inline-flex h-11 items-center gap-2 self-start rounded-full bg-sky-400 px-6 text-sm font-bold text-slate-950 shadow-[0_0_24px_rgba(56,189,248,0.4)] transition hover:bg-sky-300"
            >
              <span>进入招聘工作台实测</span>
              <span aria-hidden="true">→</span>
            </a>
          </div>

          <div className="mt-12 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {STAGE7_GATES.map((g) => (
              <div
                key={g.code}
                className="rounded-2xl border border-white/10 bg-slate-950/70 p-5 transition hover:border-sky-400/40"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-sky-300">{g.code}</span>
                  <span className="rounded-full border border-emerald-400/40 bg-emerald-400/15 px-2.5 py-0.5 font-mono text-[11px] font-bold text-emerald-300">
                    PASS
                  </span>
                </div>
                <h3 className="mt-3 text-sm font-semibold text-slate-200">{g.name}</h3>
                <p className="mt-4 font-mono text-3xl font-extrabold tracking-tight text-white tabular-nums">
                  {g.v3}
                </p>
                <div className="mt-3 flex items-center justify-between border-t border-white/10 pt-3 font-mono text-[11px] text-slate-400">
                  <span>V1 基线: {g.v1}</span>
                  <span>V2: {g.v2}</span>
                  <span>门控: {g.threshold}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ==================== 页脚 ==================== */}
      <footer className="border-t border-white/10 bg-[#080a0f] px-6 py-10 text-xs text-slate-500 sm:px-10 lg:px-16">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 sm:flex-row">
          <div className="flex items-center gap-2 text-slate-300">
            <CssBrandMark size="sm" />
            <span className="font-semibold">智筛 HireJudge</span>
            <span className="text-slate-500">· 基于大模型智能体的智能简历筛选与岗位匹配系统</span>
          </div>
          <div className="flex items-center gap-4">
            <a href="#story" className="hover:text-slate-300">
              返回 3D 舞台顶部
            </a>
            <a href="/workbench" className="font-semibold text-sky-300 hover:text-sky-200">
              打开招聘工作台 →
            </a>
          </div>
        </div>
      </footer>
    </div>
  )
}
