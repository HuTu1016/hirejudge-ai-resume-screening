import * as React from 'react'
import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  Eye,
  FileCheck2,
  Lock,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
  Users,
  Workflow,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import {
  CANDIDATE_MODELS,
  LANGGRAPH_AGENTS,
  STAGE7_GATES,
} from './landing-data'

type LandingTheme = 'light' | 'dark'

const DIMENSION_LABELS: { key: 'skill' | 'project' | 'experience' | 'education'; label: string }[] = [
  { key: 'skill', label: '技能匹配' },
  { key: 'project', label: '项目实战' },
  { key: 'experience', label: '经验年限' },
  { key: 'education', label: '学历背景' },
]

/**
 * 智筛 (HireJudge) 官网首页 `/`
 * 遵循 Apple 极简毛玻璃（Liquid Glass）视觉语言，与 `/workbench` 共享明暗双主题与设计 Token：
 * - 悬浮毛玻璃顶栏（仅 chrome 使用 backdrop-filter）
 * - 首屏可交互双角色盲评 / 四维防伪核验工作台预览窗
 * - Apple Bento 能力矩阵、LangGraph 四智能体流水线与 Stage 7 九项量化门控
 */
export default function StoryHudAndLanding() {
  const [theme, setTheme] = React.useState<LandingTheme>(() => {
    try {
      const saved = window.localStorage.getItem('hirejudge_theme')
      if (saved === 'dark' || saved === 'light') return saved
    } catch {
      // ignore storage failure
    }
    return 'light'
  })
  const [selectedId, setSelectedId] = React.useState<string>('liming')
  const [blindMode, setBlindMode] = React.useState<boolean>(true)

  const activeCandidate = React.useMemo(
    () => CANDIDATE_MODELS.find((c) => c.id === selectedId) ?? CANDIDATE_MODELS[0],
    [selectedId]
  )

  React.useEffect(() => {
    const root = document.documentElement
    root.dataset.theme = theme
    root.style.backgroundColor = ''
    root.style.colorScheme = theme
    document
      .querySelector('#theme-color-meta')
      ?.setAttribute('content', theme === 'dark' ? '#0b0c0f' : '#f5f5f7')
    document.title = '智筛 HireJudge — 企业级可追溯 AI 招聘筛选与人才决策平台'
    try {
      window.localStorage.setItem('hirejudge_theme', theme)
    } catch {
      // ignore
    }
  }, [theme])

  const toggleTheme = () => {
    const next: LandingTheme = theme === 'light' ? 'dark' : 'light'
    const docWithVt = document as Document & {
      startViewTransition?: (cb: () => void) => void
    }
    if (
      typeof docWithVt.startViewTransition === 'function' &&
      !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    ) {
      docWithVt.startViewTransition(() => setTheme(next))
    } else {
      setTheme(next)
    }
  }

  return (
    <div className="apple-workbench-canvas min-h-screen text-ink-primary antialiased">
      {/* ==================== 悬浮毛玻璃顶部导航栏 ==================== */}
      <header className="glass-chrome sticky top-0 z-50 border-b border-border-subtle">
        <div className="mx-auto flex min-h-[56px] max-w-[1160px] items-center justify-between gap-4 px-5 sm:px-8">
          <a href="#top" className="flex shrink-0 items-center gap-2.5 whitespace-nowrap">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-accent text-white shadow-sm">
              <Sparkles className="h-4 w-4" strokeWidth={2} aria-hidden="true" />
            </span>
            <span className="text-[15px] font-semibold tracking-tight text-ink-primary">智筛</span>
            <span className="hidden text-xs font-medium text-ink-muted sm:inline">HireJudge</span>
          </a>

          <nav aria-label="主导航" className="hidden items-center gap-6 text-xs font-medium text-ink-secondary md:flex">
            <a href="#preview" className="transition-colors hover:text-ink-primary">
              盲评预览
            </a>
            <a href="#capabilities" className="transition-colors hover:text-ink-primary">
              核心能力
            </a>
            <a href="#architecture" className="transition-colors hover:text-ink-primary">
              四智能体架构
            </a>
            <a href="#evaluation" className="transition-colors hover:text-ink-primary">
              九项评测门控
            </a>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === 'light' ? '切换到深色外观' : '切换到浅色外观'}
              className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-border-subtle bg-surface/80 text-ink-secondary transition-colors hover:border-border-control hover:text-ink-primary"
            >
              {theme === 'light' ? (
                <Moon className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Sun className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>
            <a
              href="/workbench"
              className="inline-flex min-h-[36px] items-center gap-1.5 whitespace-nowrap rounded-full bg-accent px-4 py-1.5 text-xs font-semibold text-white shadow-sm transition-all hover:bg-accent-hover active:scale-[0.98]"
            >
              <span>进入招聘工作台</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </div>
        </div>
      </header>

      <main id="top">
        {/* ==================== Hero 首屏：Apple 编辑排版 + 可交互产品预览 ==================== */}
        <section className="px-5 pb-20 pt-16 sm:px-8 sm:pt-24">
          <div className="mx-auto max-w-[1040px] text-center">
            <div className="inline-flex items-center gap-2 rounded-full border border-border-subtle bg-surface/90 px-3.5 py-1 text-xs font-medium text-ink-secondary shadow-xs">
              <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              <span>LangGraph 四智能体 · AES-GCM 6+1 盲评防伪核验</span>
            </div>

            <h1 className="mx-auto mt-6 max-w-3xl text-balance text-4xl font-bold tracking-[-0.035em] text-ink-primary sm:text-6xl sm:leading-[1.08]">
              把繁琐初筛交给智能体。
              <br />
              <span className="text-accent">把决定权留给人。</span>
            </h1>

            <p className="mx-auto mt-5 max-w-2xl text-pretty text-base leading-relaxed text-ink-secondary sm:text-lg">
              面向企业招聘团队的下一代 AI 简历筛选与人才决策平台。全链路原文子串核验、确定性硬门槛裁决、三模型交叉仲裁，让每一分评估都清晰可溯。
            </p>

            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <a
                href="/workbench"
                className="inline-flex min-h-[44px] items-center gap-2 rounded-full bg-accent px-7 py-2.5 text-sm font-semibold text-white shadow-md transition-all hover:bg-accent-hover active:scale-[0.98]"
              >
                <span>立即打开招聘工作台</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </a>
              <a
                href="#architecture"
                className="inline-flex min-h-[44px] items-center gap-2 rounded-full border border-border-control bg-surface/90 px-6 py-2.5 text-sm font-medium text-ink-primary transition-colors hover:bg-surface-hover"
              >
                <span>了解四智能体架构</span>
              </a>
            </div>
          </div>

          {/* 交互式 Apple 窗口预览：可实时切换候选人与 AES-GCM 盲评状态 */}
          <div id="preview" className="mx-auto mt-14 max-w-[1040px]">
            <div className="glass-panel overflow-hidden rounded-[26px] p-2 sm:p-3">
              {/* macOS 风格顶栏 */}
              <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full bg-ink-muted/25" aria-hidden="true" />
                  <span className="h-2.5 w-2.5 rounded-full bg-ink-muted/25" aria-hidden="true" />
                  <span className="h-2.5 w-2.5 rounded-full bg-ink-muted/25" aria-hidden="true" />
                  <span className="ml-2 text-xs font-medium text-ink-muted">
                    HireJudge · 双轨盲评核验演示窗
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {/* 候选人切换分段控件 */}
                  <div className="apple-segmented inline-flex items-center gap-0.5" role="tablist" aria-label="演示候选人">
                    {CANDIDATE_MODELS.map((c, idx) => (
                      <button
                        key={c.id}
                        type="button"
                        role="tab"
                        aria-selected={c.id === activeCandidate.id}
                        onClick={() => setSelectedId(c.id)}
                        className={cn(
                          'apple-segmented-item min-h-[28px] px-3 py-1 text-xs font-medium tabular-nums',
                          c.id === activeCandidate.id
                            ? 'font-semibold text-ink-primary'
                            : 'text-ink-secondary hover:text-ink-primary'
                        )}
                      >
                        {blindMode ? `#${String.fromCharCode(65 + idx)}0${idx + 1}` : c.name} · {c.finalScore}分
                      </button>
                    ))}
                  </div>

                  {/* 盲评开关 */}
                  <button
                    type="button"
                    onClick={() => setBlindMode((v) => !v)}
                    className={cn(
                      'inline-flex min-h-[32px] items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-all',
                      blindMode
                        ? 'border-accent/30 bg-accent-soft text-accent'
                        : 'border-border-control bg-surface text-ink-secondary hover:text-ink-primary'
                    )}
                  >
                    {blindMode ? (
                      <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>{blindMode ? 'AES-GCM 盲评脱敏中' : 'HR 授权明文视图'}</span>
                  </button>
                </div>
              </div>

              {/* 内部纯净实底内容舞台（保证高可读性与对比度） */}
              <div className="grid gap-4 rounded-[20px] border border-border-subtle bg-surface p-5 sm:p-7 lg:grid-cols-12">
                {/* 左侧：候选人摘要与脱敏对比 */}
                <div className="flex flex-col justify-between gap-5 lg:col-span-5">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full bg-success-bg px-2.5 py-0.5 text-[11px] font-semibold text-success-fg">
                        {activeCandidate.tier}
                      </span>
                      <span className="rounded-full border border-border-subtle bg-canvas px-2.5 py-0.5 font-mono text-[11px] text-ink-secondary">
                        {activeCandidate.blindCode}
                      </span>
                    </div>

                    <div className="mt-3 flex items-baseline gap-3">
                      <h2 className="text-2xl font-bold tracking-tight text-ink-primary">
                        {blindMode ? activeCandidate.blindCode : activeCandidate.name}
                      </h2>
                      <span className="text-sm text-ink-secondary">{activeCandidate.role}</span>
                    </div>

                    <p className="mt-2 text-xs leading-relaxed text-ink-secondary">
                      {activeCandidate.engineeringSummary}
                    </p>

                    {/* 6+1 隐私护盾对比卡 */}
                    <div className="mt-4 space-y-2 rounded-2xl border border-border-subtle bg-canvas p-3.5 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="text-ink-muted">姓名 / 手机 / 性别</span>
                        <span className={cn('font-mono font-medium', blindMode ? 'text-accent' : 'text-ink-primary')}>
                          {blindMode ? 'AES-GCM 已剥离脱敏' : `${activeCandidate.name} · 138****8012`}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-ink-muted">学历与专业（明文保留）</span>
                        <span className="font-medium text-ink-primary">{activeCandidate.school}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-ink-muted">工作年限</span>
                        <span className="font-medium text-ink-primary tabular-nums">
                          {activeCandidate.experienceYears} 年实战经验
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-between rounded-2xl border border-border-subtle bg-canvas px-4 py-3">
                    <div>
                      <div className="text-[11px] text-ink-muted">512维向量匹配度</div>
                      <div className="mt-0.5 font-mono text-lg font-bold text-ink-primary tabular-nums">
                        {activeCandidate.matchRate}%
                      </div>
                    </div>
                    <div className="h-8 w-px bg-border-subtle" aria-hidden="true" />
                    <div className="text-right">
                      <div className="text-[11px] text-ink-muted">综合核验分</div>
                      <div className="mt-0.5 font-mono text-2xl font-bold text-accent tabular-nums">
                        {activeCandidate.finalScore}
                        <span className="ml-0.5 text-xs font-normal text-ink-muted">/100</span>
                      </div>
                    </div>
                  </div>
                </div>

                {/* 右侧：四维证据子串防伪核验面板 */}
                <div className="flex flex-col justify-between gap-4 rounded-2xl border border-border-subtle bg-canvas p-5 lg:col-span-7">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink-primary">
                      四维加权评估与原文子串防伪核验
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-success-bg px-2.5 py-0.5 text-[11px] font-medium text-success-fg">
                      <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      <span>100% 原文子串验证通过</span>
                    </span>
                  </div>

                  <div className="space-y-3.5">
                    {DIMENSION_LABELS.map((dim) => {
                      const val = activeCandidate.dimensions[dim.key]
                      return (
                        <div key={dim.key}>
                          <div className="mb-1.5 flex items-center justify-between text-xs">
                            <span className="font-medium text-ink-secondary">{dim.label}</span>
                            <span className="font-mono font-semibold text-ink-primary tabular-nums">
                              {val} 分
                            </span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-border-subtle/80">
                            <div
                              className="h-full rounded-full bg-accent transition-[width] duration-500 ease-out"
                              style={{ width: `${val}%` }}
                            />
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  <div className="space-y-2 border-t border-border-subtle pt-3.5">
                    <div className="text-[11px] font-medium text-ink-muted">可追溯原文证据锚点</div>
                    <div className="flex flex-wrap gap-1.5">
                      <span className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-1 text-[11px] text-ink-secondary">
                        <span className="font-mono font-semibold text-accent">[E1]</span>
                        <span>{activeCandidate.calloutTags.rightMiddle}</span>
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-1 text-[11px] text-ink-secondary">
                        <span className="font-mono font-semibold text-accent">[E2]</span>
                        <span>{activeCandidate.calloutTags.leftTop}</span>
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-1 text-[11px] text-ink-secondary">
                        <span className="font-mono font-semibold text-accent">[E3]</span>
                        <span>{activeCandidate.calloutTags.leftBottom}</span>
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ==================== Apple Bento 核心能力矩阵 ==================== */}
        <section id="capabilities" className="border-t border-border-subtle px-5 py-20 sm:px-8">
          <div className="mx-auto max-w-[1160px]">
            <div className="max-w-2xl">
              <p className="text-xs font-semibold uppercase tracking-widest text-accent">
                Core Capabilities
              </p>
              <h2 className="mt-2 text-balance text-3xl font-bold tracking-[-0.025em] text-ink-primary sm:text-4xl">
                专为严谨招聘决策打造的工程底座
              </h2>
            </div>

            <div className="mt-10 grid gap-4 md:grid-cols-6">
              <div className="layered-card flex flex-col justify-between p-6 md:col-span-4">
                <div>
                  <span className="inline-flex h-10 w-10 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <ShieldCheck className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
                  </span>
                  <h3 className="mt-4 text-lg font-semibold text-ink-primary">
                    AES-GCM 6+1 双轨盲评护盾与瞬时隐私销毁
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-ink-secondary">
                    默认以面试官盲评态加载，自动剥离姓名、手机、邮箱、性别、年龄、照片与地址，同时 100% 保留高校、专业与学历明文；HR 管理员令牌仅驻留内存，切回盲筛在 200ms 内触发四层同步销毁。
                  </p>
                </div>
                <div className="mt-6 flex flex-wrap gap-2 text-xs text-ink-muted tabular-nums">
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">PII 零泄露 100%</span>
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">反事实分差 Δ 0.03</span>
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">切回销毁 &lt; 200ms</span>
                </div>
              </div>

              <div className="layered-card flex flex-col justify-between p-6 md:col-span-2">
                <div>
                  <span className="inline-flex h-10 w-10 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <FileCheck2 className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
                  </span>
                  <h3 className="mt-4 text-lg font-semibold text-ink-primary">
                    代码级确定性防伪裁决
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-ink-secondary">
                    大模型不负责最终算分：所有证据引用强制执行原文子串核验，伪造引用直接归零；触发硬门槛或越狱注入由后端代码锁定复核。
                  </p>
                </div>
              </div>

              <div className="layered-card flex flex-col justify-between p-6 md:col-span-2">
                <div>
                  <span className="inline-flex h-10 w-10 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <Cpu className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
                  </span>
                  <h3 className="mt-4 text-lg font-semibold text-ink-primary">
                    三模型交叉仲裁与熔断
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-ink-secondary">
                    Qwen、DeepSeek 与 GLM-4.7 多模型协同推理，边缘分歧自动触发仲裁并实时展示模型池健康度。
                  </p>
                </div>
              </div>

              <div className="layered-card flex flex-col justify-between p-6 md:col-span-4">
                <div>
                  <span className="inline-flex h-10 w-10 items-center justify-center rounded-2xl bg-accent-soft text-accent">
                    <Users className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
                  </span>
                  <h3 className="mt-4 text-lg font-semibold text-ink-primary">
                    从百份简历入队到 Offer 审批发信的全链路闭环
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-ink-secondary">
                    集成异步任务队列、双栏证据核验抽屉、pgvector 跨岗位人才复捞、Offer 审批与 PDF 导出、以及附带 `.ics` 日历附件的 QQ 邮箱批量约面系统。
                  </p>
                </div>
                <div className="mt-6 flex flex-wrap gap-2 text-xs text-ink-muted">
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">筛选看板</span>
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">企业人才库</span>
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">Offer 与发件中心</span>
                  <span className="rounded-full bg-canvas px-3 py-1 font-medium text-ink-primary">安全与评测中心</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ==================== LangGraph 四智能体工程架构 ==================== */}
        <section id="architecture" className="border-t border-border-subtle px-5 py-20 sm:px-8">
          <div className="mx-auto max-w-[1160px]">
            <div className="flex flex-col justify-between gap-5 md:flex-row md:items-end">
              <div>
                <p className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-widest text-accent">
                  <Workflow className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>LangGraph 4-Agent Pipeline</span>
                </p>
                <h2 className="mt-2 text-balance text-3xl font-bold tracking-[-0.025em] text-ink-primary sm:text-4xl">
                  四智能体协同流水线
                </h2>
              </div>
              <p className="max-w-md text-pretty text-sm leading-relaxed text-ink-secondary">
                每个节点均有明确的输入输出契约；最终加权总分、一票否决封顶（≤50分）与越狱注入拦截均由确定性代码守护。
              </p>
            </div>

            <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {LANGGRAPH_AGENTS.map((agent) => (
                <article key={agent.id} className="layered-card flex flex-col justify-between p-6">
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-semibold text-accent">NODE {agent.step}</span>
                      <span className="rounded-full bg-canvas px-2.5 py-0.5 font-mono text-[11px] font-medium text-ink-secondary">
                        {agent.id}
                      </span>
                    </div>
                    <h3 className="mt-4 text-base font-semibold text-ink-primary">{agent.title}</h3>
                    <p className="mt-2 text-xs leading-relaxed text-ink-secondary">{agent.summary}</p>
                  </div>
                  <div className="mt-5 space-y-1.5 border-t border-border-subtle pt-4 font-mono text-[11px] text-ink-muted">
                    {agent.io.map((line) => (
                      <p key={line} className="truncate">
                        {line}
                      </p>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>

        {/* ==================== Stage 7 九项量化门控评测矩阵 ==================== */}
        <section id="evaluation" className="border-t border-border-subtle px-5 py-20 sm:px-8">
          <div className="mx-auto max-w-[1160px]">
            <div className="flex flex-col justify-between gap-5 md:flex-row md:items-end">
              <div>
                <p className="text-xs font-semibold uppercase tracking-widest text-success-fg">
                  Stage 7 Quantitative Gates · V1 → V2 → V3
                </p>
                <h2 className="mt-2 text-balance text-3xl font-bold tracking-[-0.025em] text-ink-primary sm:text-4xl">
                  九道量化评测门控，V3 生产版全项通过
                </h2>
              </div>
              <a
                href="/workbench"
                className="inline-flex min-h-[42px] items-center gap-2 self-start rounded-full bg-accent px-6 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:bg-accent-hover"
              >
                <span>进入工作台实时核验</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            </div>

            <div className="mt-10 grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
              {STAGE7_GATES.map((g) => (
                <div key={g.code} className="layered-card p-5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-semibold text-accent">{g.code}</span>
                    <span className="rounded-full bg-success-bg px-2.5 py-0.5 font-mono text-[11px] font-semibold text-success-fg">
                      PASS
                    </span>
                  </div>
                  <h3 className="mt-2.5 text-sm font-medium text-ink-primary">{g.name}</h3>
                  <p className="mt-3 font-mono text-3xl font-bold tracking-tight text-ink-primary tabular-nums">
                    {g.v3}
                  </p>
                  <div className="mt-3 flex items-center justify-between border-t border-border-subtle pt-3 font-mono text-[11px] text-ink-muted tabular-nums">
                    <span>V1: {g.v1}</span>
                    <span>V2: {g.v2}</span>
                    <span>门控: {g.threshold}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      {/* ==================== 底部行动号召与页脚 ==================== */}
      <footer className="border-t border-border-subtle px-5 py-12 sm:px-8">
        <div className="mx-auto flex max-w-[1160px] flex-col items-center justify-between gap-4 text-xs text-ink-muted sm:flex-row">
          <div className="flex items-center gap-2 text-ink-secondary">
            <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-accent text-white">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="font-semibold text-ink-primary">智筛 HireJudge</span>
            <span>· 企业级可追溯 AI 招聘筛选与人才决策平台</span>
          </div>
          <div className="flex items-center gap-5">
            <a href="#top" className="transition-colors hover:text-ink-primary">
              返回顶部
            </a>
            <a href="/workbench" className="inline-flex items-center gap-1 font-semibold text-accent hover:underline">
              <span>打开招聘工作台</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </div>
        </div>
      </footer>
    </div>
  )
}
