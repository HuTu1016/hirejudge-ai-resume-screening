import * as React from 'react'
import {
  ArrowRight,
  ChevronDown,
  Eye,
  EyeOff,
  Layers,
  Lock,
  ShieldCheck,
  Sparkles,
  Unlock,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import {
  CANDIDATE_MODELS,
  LANGGRAPH_AGENTS,
  STAGE7_GATES,
  STORY_ACTS,
  getActIndex,
} from './landing-data'
import { Stage3DViewport } from './Stage3DViewport'

/**
 * 智筛 (HireJudge) 官网首页 `/`
 * 100% 纯代码程序化 3D 舞台（CSS 3D + HTML/DOM + SVG）+ 滚动驱动五幕叙事 + 四智能体架构 + Stage 7 九项量化门控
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

  // 同步深空黑根背景与标题
  React.useEffect(() => {
    const root = document.documentElement
    root.style.backgroundColor = '#080a0f'
    root.style.colorScheme = 'dark'
    document.querySelector('#theme-color-meta')?.setAttribute('content', '#080a0f')
    document.title = '智筛 HireJudge — 基于大模型智能体的智能简历筛选与岗位匹配系统'
  }, [])

  // 监听滚动并使用 rAF 平滑插值驱动 3D 舞台进度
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
    // 跳转到该幕区间的中段，让该幕核心视觉处于最佳完成态
    const act = STORY_ACTS[idx]
    const anchorRatio = idx === 0 ? 0.02 : idx === STORY_ACTS.length - 1 ? 0.96 : (act.start + act.end) * 0.5
    const top = track.offsetTop + anchorRatio * scrollable
    window.scrollTo({ top, behavior: 'smooth' })
  }

  return (
    <div className="min-h-screen bg-[#080a0f] text-slate-100 antialiased selection:bg-sky-400/30 selection:text-white">
      {/* ==================== 顶部极简毛玻璃导航栏 ==================== */}
      <header className="fixed inset-x-0 top-0 z-50 border-b border-white/[0.07] bg-[#080a0f]/65 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between px-4 sm:px-8">
          <a href="#story" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-sky-400/40 bg-sky-400/15 text-sky-300 shadow-[0_0_16px_rgba(56,189,248,0.25)]">
              <Layers className="h-4 w-4" />
            </span>
            <span className="text-base font-bold tracking-tight text-white">智筛</span>
            <span className="hidden font-mono text-xs text-slate-400 sm:inline">HireJudge · 3D Engine</span>
          </a>

          {/* 中部：实时交互控制台（候选人切换 + 盲评脱敏切换） */}
          <div className="hidden items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] p-1 lg:flex">
            <span className="px-2.5 text-[11px] text-slate-400">舞台焦点候选人:</span>
            {CANDIDATE_MODELS.map((c) => {
              const active = c.id === activeCandidate.id
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setSelectedId(c.id)}
                  className={cn(
                    'rounded-full px-3 py-1 text-xs font-medium transition-all',
                    active
                      ? 'bg-sky-400/25 text-white shadow-[0_0_12px_rgba(56,189,248,0.35)] ring-1 ring-sky-300/60'
                      : 'text-slate-400 hover:text-slate-200'
                  )}
                >
                  {blindMode ? c.blindCode : c.name} · {c.finalScore}分
                </button>
              )
            })}
            <div className="mx-1 h-3.5 w-px bg-white/10" />
            <button
              type="button"
              onClick={() => setBlindMode((v) => !v)}
              className={cn(
                'inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-medium transition-all',
                blindMode
                  ? 'bg-amber-400/20 text-amber-200 ring-1 ring-amber-300/60'
                  : 'text-slate-300 hover:bg-white/10'
              )}
            >
              {blindMode ? <Lock className="h-3 w-3 text-amber-300" /> : <Unlock className="h-3 w-3 text-sky-300" />}
              <span>{blindMode ? 'AES-GCM 盲评已开启' : '明文视图'}</span>
            </button>
          </div>

          {/* 右侧：章节锚点 + 进入工作台 */}
          <nav aria-label="主导航" className="flex items-center gap-2 sm:gap-3">
            <a
              href="#architecture"
              className="hidden rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:text-white md:inline-block"
            >
              四智能体架构
            </a>
            <a
              href="#evaluation"
              className="hidden rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:text-white md:inline-block"
            >
              九项量化评测
            </a>
            <button
              type="button"
              onClick={() => setHudCollapsed((v) => !v)}
              title={hudCollapsed ? '显示叙事字幕舱' : '隐藏字幕舱（纯享 3D 舞台）'}
              className="inline-flex h-8 items-center gap-1 rounded-full border border-white/15 bg-white/[0.05] px-3 text-xs text-slate-300 transition hover:border-white/30 hover:text-white"
            >
              {hudCollapsed ? <Eye className="h-3.5 w-3.5 text-sky-300" /> : <EyeOff className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{hudCollapsed ? '显示字幕' : '纯享 3D'}</span>
            </button>
            <a
              href="/workbench"
              className="inline-flex h-8 items-center gap-1.5 rounded-full bg-gradient-to-r from-sky-400 to-cyan-300 px-4 text-xs font-bold text-slate-950 shadow-[0_0_20px_rgba(56,189,248,0.45)] transition hover:brightness-110"
            >
              <span>进入招聘工作台</span>
              <ArrowRight className="h-3.5 w-3.5" />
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
          {/* 底层 100% 纯代码程序化 3D 舞台 */}
          <Stage3DViewport
            progress={progress}
            activeCandidate={activeCandidate}
            onSelectCandidate={setSelectedId}
            blindMode={blindMode}
            onToggleBlindMode={() => setBlindMode((v) => !v)}
          />

          {/* 右侧五幕垂直分幕导轨（点击可直达任意一幕最佳观察帧） */}
          <nav
            aria-label="五幕分镜快速切换"
            className="absolute right-4 top-1/2 z-40 hidden -translate-y-1/2 flex-col gap-1.5 rounded-2xl border border-white/10 bg-slate-950/60 p-2 backdrop-blur-xl md:flex lg:right-7"
          >
            {STORY_ACTS.map((act, i) => {
              const active = i === activeActIdx
              return (
                <button
                  key={act.id}
                  type="button"
                  onClick={() => scrollToAct(i)}
                  aria-current={active ? 'step' : undefined}
                  className={cn(
                    'group flex items-center justify-end gap-2.5 rounded-xl px-2.5 py-1.5 text-right transition-all',
                    active ? 'bg-sky-400/20 text-white ring-1 ring-sky-300/50' : 'text-slate-400 hover:bg-white/5 hover:text-slate-200'
                  )}
                >
                  <span className="text-[11px] font-medium">{act.eyebrow.split(' · ')[0]}</span>
                  <span
                    className={cn(
                      'font-mono text-[11px] font-bold',
                      active ? 'text-sky-300' : 'text-slate-500'
                    )}
                  >
                    {act.indexLabel}
                  </span>
                </button>
              )
            })}
          </nav>

          {/* 底部紧凑型 VisionOS 悬浮叙事字幕舱（落在地面下沿，绝不遮挡舞台中央 3D 卡片） */}
          {!hudCollapsed && (
            <div className="pointer-events-none absolute inset-x-0 bottom-3 z-40 flex justify-center px-4 sm:bottom-5">
              <div className="pointer-events-auto flex w-full max-w-[1040px] flex-col justify-between gap-4 rounded-2xl border border-white/15 bg-slate-950/75 px-5 py-3.5 shadow-[0_20px_50px_rgba(0,0,0,0.85)] backdrop-blur-2xl md:flex-row md:items-center">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="inline-flex items-center rounded-md bg-sky-400/20 px-2 py-0.5 font-mono text-xs font-bold text-sky-300 ring-1 ring-sky-300/40">
                      {activeAct.indexLabel} / 05 · {activeAct.rangeLabel}
                    </span>
                    <span className="text-xs font-semibold tracking-wider text-slate-300">
                      {activeAct.eyebrow}
                    </span>
                    <span className="hidden text-[11px] text-slate-500 sm:inline">
                      | 当前滚动 {Math.round(progress * 100)}%
                    </span>
                  </div>
                  <h1 className="mt-1 truncate text-base font-bold text-white sm:text-lg">
                    {activeAct.title}
                  </h1>
                  <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-slate-300/90 sm:text-[13px]">
                    {activeAct.subtitle}
                  </p>
                </div>

                {/* 右侧指标胶囊与快捷跳转 */}
                <div className="flex shrink-0 flex-wrap items-center gap-2.5">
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
                    className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-sky-400 px-4 text-xs font-bold text-slate-950 shadow-[0_0_20px_rgba(56,189,248,0.4)] transition hover:bg-sky-300"
                  >
                    <span>体验工作台</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </a>
                </div>
              </div>
            </div>
          )}

          {/* 首幕右下滚动引导 */}
          {activeActIdx === 0 && (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute bottom-6 right-6 z-30 hidden items-center gap-1.5 text-xs text-slate-400 xl:flex"
            >
              <span>向下滚动推进 3D 镜头</span>
              <ChevronDown className="h-4 w-4 animate-bounce text-sky-300" />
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
                <Sparkles className="h-3.5 w-3.5" />
                LangGraph 4-Agent Pipeline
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
                <ShieldCheck className="h-3.5 w-3.5" />
                Stage 7 Quantitative Gates (V1 → V2 → V3)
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
              <ArrowRight className="h-4 w-4" />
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
            <Layers className="h-4 w-4 text-sky-400" />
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
