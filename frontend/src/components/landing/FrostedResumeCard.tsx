import { cn } from '@/lib/utils'
import type { CandidateCardModel } from './landing-data'

/**
 * 100% 纯 HTML DIV + CSS 几何绘制的职场人物头像（零 img、零 svg，F12 检查全为真实 DOM 节点）
 */
export function CandidateAvatarDiv({
  className,
  size = 'md',
}: {
  className?: string
  size?: 'sm' | 'md' | 'lg'
}) {
  const boxCls =
    size === 'lg'
      ? 'h-16 w-16'
      : size === 'md'
        ? 'h-10 w-10'
        : 'h-6 w-6'
  const headCls =
    size === 'lg'
      ? 'top-[11px] h-[22px] w-[20px]'
      : size === 'md'
        ? 'top-[7px] h-[14px] w-[13px]'
        : 'top-[4px] h-[8px] w-[8px]'
  const hairCls =
    size === 'lg'
      ? 'top-[9px] h-[11px] w-[22px]'
      : size === 'md'
        ? 'top-[6px] h-[7px] w-[14px]'
        : 'top-[3px] h-[4px] w-[9px]'
  const bodyCls =
    size === 'lg'
      ? '-bottom-[4px] h-[25px] w-[44px]'
      : size === 'md'
        ? '-bottom-[3px] h-[16px] w-[28px]'
        : '-bottom-[2px] h-[10px] w-[17px]'

  return (
    <div
      aria-hidden="true"
      className={cn(
        'relative shrink-0 overflow-hidden rounded-full border border-white/30 bg-gradient-to-b from-slate-300/85 to-slate-400/75 shadow-inner',
        boxCls,
        className
      )}
    >
      {/* 头部面庞 DIV */}
      <div
        className={cn(
          'absolute left-1/2 -translate-x-1/2 rounded-full bg-gradient-to-b from-slate-100 to-slate-200 shadow-sm',
          headCls
        )}
      />
      {/* 短发轮廓 DIV */}
      <div
        className={cn(
          'absolute left-1/2 -translate-x-1/2 rounded-t-full rounded-br-md bg-slate-600/90',
          hairCls
        )}
      />
      {/* 肩部半身 DIV */}
      <div
        className={cn(
          'absolute left-1/2 -translate-x-1/2 rounded-t-[999px] bg-gradient-to-b from-slate-500 to-slate-600',
          bodyCls
        )}
      />
    </div>
  )
}

/** 纯 CSS 几何小锁图标（零 SVG） */
export function CssLockBadge({ locked }: { locked: boolean }) {
  return (
    <span aria-hidden="true" className="relative inline-flex h-3.5 w-3 items-center justify-center">
      {/* 锁梁 */}
      <span
        className={cn(
          'absolute -top-[1px] h-2 w-2 rounded-t-full border-[1.5px] border-b-0 transition-transform',
          locked
            ? 'border-amber-300 translate-y-0'
            : 'border-sky-300 -translate-y-[2px] translate-x-[2px]'
        )}
      />
      {/* 锁体 */}
      <span
        className={cn(
          'absolute bottom-0 h-2 w-2.5 rounded-[2px]',
          locked ? 'bg-amber-300' : 'bg-sky-300'
        )}
      />
    </span>
  )
}

interface MainResumeGlassCardProps {
  candidate: CandidateCardModel
  /** 第 2 幕激光扫描进度 0 -> 1 */
  scanProgress: number
  /** 是否开启 AES-GCM 盲评脱敏显示 */
  blindMode: boolean
  onToggleBlindMode?: () => void
  className?: string
}

/**
 * 核心 3D 磨砂玻璃主简历卡（100% 纯 HTML DIV + CSS 3D 样式，零 img、零 svg）
 */
export function MainResumeGlassCard({
  candidate,
  scanProgress,
  blindMode,
  onToggleBlindMode,
  className,
}: MainResumeGlassCardProps) {
  const isScanned = scanProgress >= 0.42
  const isBottomScanned = scanProgress >= 0.78

  return (
    <div
      className={cn(
        'group relative w-[340px] select-none rounded-[28px] p-[1.5px] transition-shadow duration-500 sm:w-[368px]',
        className
      )}
      style={{
        transformStyle: 'preserve-3d',
        background:
          'linear-gradient(145deg, rgba(255,255,255,0.5) 0%, rgba(148,163,184,0.2) 38%, rgba(56,189,248,0.32) 78%, rgba(255,255,255,0.42) 100%)',
        boxShadow: isBottomScanned
          ? '0 26px 70px -12px rgba(2,6,23,0.9), 0 12px 36px -6px rgba(56,189,248,0.35), inset 0 1px 1px rgba(255,255,255,0.48)'
          : '0 26px 70px -12px rgba(2,6,23,0.9), inset 0 1px 1px rgba(255,255,255,0.4)',
      }}
    >
      {/* 左侧 3D 亚克力厚玻璃折射侧边 */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-[7px] bottom-5 top-5 w-[7px] rounded-l-full"
        style={{
          background:
            'linear-gradient(180deg, rgba(226,232,240,0.48) 0%, rgba(148,163,184,0.22) 50%, rgba(56,189,248,0.38) 100%)',
          transform: 'rotateY(-72deg) translateZ(2px)',
          transformOrigin: 'right center',
        }}
      />

      {/* 卡片主体毛玻璃层 */}
      <div
        className="relative overflow-hidden rounded-[26.5px] px-6 pb-6 pt-7 backdrop-blur-2xl"
        style={{
          background:
            'linear-gradient(165deg, rgba(38,44,54,0.82) 0%, rgba(24,28,36,0.88) 55%, rgba(16,20,28,0.93) 100%)',
        }}
      >
        {/* 45° 斜向玻璃镜面高光反射带 */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              'linear-gradient(122deg, rgba(255,255,255,0.16) 0%, rgba(255,255,255,0.06) 34%, rgba(255,255,255,0) 35.5%)',
          }}
        />

        {/* 第 1 层：纯 DIV 头像 + 姓名 + 职位 + 盲评脱敏按钮 */}
        <div className="relative z-10 flex items-center gap-4">
          <CandidateAvatarDiv size="lg" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              {blindMode ? (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/45 bg-amber-400/15 px-2.5 py-0.5 font-mono text-base font-semibold tracking-tight text-amber-200">
                  <CssLockBadge locked={true} />
                  <span>{candidate.blindCode}</span>
                </span>
              ) : (
                <h3 className="truncate text-2xl font-bold tracking-wide text-white drop-shadow-sm">
                  {candidate.name} <span className="font-normal text-white/75">-</span>
                </h3>
              )}
              {onToggleBlindMode && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    onToggleBlindMode()
                  }}
                  title={blindMode ? '点击恢复明文姓名' : '点击体验 AES-GCM 盲评脱敏'}
                  className="ml-auto inline-flex h-7 items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.06] px-2.5 text-[11px] text-slate-300 transition hover:border-sky-400/50 hover:bg-sky-400/15 hover:text-white"
                >
                  <CssLockBadge locked={blindMode} />
                  <span>{blindMode ? '已脱敏' : '脱敏'}</span>
                </button>
              )}
            </div>
            <p className="mt-1 truncate text-[15px] font-medium text-slate-200/90">{candidate.role}</p>
          </div>
        </div>

        {/* 第 2 层：通讯骨架条 + 纯 CSS 消息气泡与纯 CSS 铃铛微图标槽 */}
        <div className="relative z-10 mt-6 flex items-center justify-between rounded-2xl border border-white/[0.08] bg-white/[0.05] px-4 py-3.5 shadow-inner">
          <div className="flex flex-col gap-2">
            <div className="h-2.5 w-16 rounded-full bg-slate-300/30" />
            <div className="h-2.5 w-28 rounded-full bg-slate-300/25" />
          </div>
          <div className="flex items-center gap-2.5">
            {/* 纯 CSS 消息气泡胶囊 */}
            <div className="flex h-8 w-12 items-center justify-start rounded-xl border border-white/10 bg-white/[0.07] px-2.5">
              <div className="relative h-3 w-4 rounded-[3px] bg-white/90">
                <span className="absolute -bottom-1 left-1 h-1.5 w-1.5 rotate-45 bg-white/90" />
              </div>
            </div>
            {/* 纯 CSS 铃铛图标 */}
            <div className="flex h-8 w-8 items-center justify-center rounded-full border border-white/10 bg-white/[0.07]">
              <div className="relative flex flex-col items-center">
                <span className="h-2.5 w-2.5 rounded-t-full bg-slate-300/85" />
                <span className="h-[2px] w-3.5 rounded-full bg-slate-300/85" />
                <span className="mt-[1px] h-1 w-1 rounded-full bg-slate-300/85" />
              </div>
            </div>
          </div>
        </div>

        {/* 第 3 层：核心技能说明内嵌槽 */}
        <div className="relative z-10 mt-3.5 overflow-hidden rounded-2xl border border-white/[0.09] bg-white/[0.05] px-4 py-3.5">
          <div className="flex items-start gap-2.5">
            <span className="mt-1 h-9 w-[2.5px] shrink-0 rounded-full bg-sky-400/85 shadow-[0_0_8px_rgba(56,189,248,0.85)]" />
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-medium tracking-wider text-slate-400">说明 · 履历摘要</p>
              <p className="mt-0.5 truncate text-[15px] font-semibold text-white">
                {candidate.highlightSkills}，{candidate.highlightExp}
              </p>
              <p className="mt-0.5 truncate text-xs text-slate-400/85">{candidate.school}</p>
            </div>
          </div>
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-4 -top-4 h-20 w-20 rounded-full border-[6px] border-white/[0.04]"
          />
        </div>

        {/* 第 4 层：随第 2 幕激光扫描动态激活的结构化胶囊区 */}
        <div className="relative z-10 mt-3.5 min-h-[96px]">
          {!isScanned ? (
            <div className="space-y-2.5 pt-1">
              <p className="text-xs font-medium text-slate-300/85">技能与经历待解析</p>
              <div className="grid grid-cols-2 gap-3">
                <div className="flex h-11 items-center gap-2.5 rounded-xl border border-white/[0.08] bg-white/[0.05] px-3">
                  {/* 纯 CSS 棱镜播放指示符 */}
                  <span className="inline-block h-0 w-0 border-y-[5px] border-l-[8px] border-y-transparent border-l-sky-400" />
                  <div className="h-2.5 w-16 rounded-full bg-slate-300/30" />
                </div>
                <div className="h-11 rounded-xl border border-white/[0.08] bg-white/[0.05]" />
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="flex items-center gap-2.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-2">
                <span className="inline-flex items-center rounded-lg border border-sky-300/90 bg-sky-400/20 px-3 py-1 text-sm font-semibold text-white shadow-[0_0_18px_rgba(56,189,248,0.45)]">
                  {candidate.highlightSkills}
                </span>
                <span className="text-sm font-semibold text-slate-100">{candidate.highlightExp}</span>
              </div>
              <div className="flex items-center gap-2.5 rounded-xl border border-white/[0.09] bg-white/[0.04] px-3.5 py-2.5">
                <span className="h-4 w-[2.5px] shrink-0 rounded-full bg-sky-400" />
                <p className="truncate text-xs font-medium text-slate-200">{candidate.engineeringSummary}</p>
              </div>
            </div>
          )}
        </div>

        {/* 第 5 层：底部「专业技能」双轨进度面板 */}
        <div className="relative z-10 mt-4 border-t border-white/[0.08] pt-3.5">
          <div className="flex items-center justify-between text-xs text-slate-300/85">
            <span>专业技能</span>
            {isScanned && (
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-sky-300 shadow-[0_0_8px_#38bdf8]" />
                <span className="h-2.5 w-2.5 rounded-full bg-white shadow-[0_0_10px_#fff]" />
              </div>
            )}
            <span className="font-mono text-[11px] text-slate-400">{isScanned ? '100' : ''}</span>
          </div>

          <div className="mt-2 flex items-center gap-3 rounded-xl border border-white/[0.08] bg-white/[0.05] px-3 py-2.5">
            <CandidateAvatarDiv size="sm" className="rounded-lg" />
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between text-[11px] text-slate-300">
                <span>综合技能掌握度</span>
              </div>
              <div className="mt-1.5 space-y-1.5">
                <div className="h-1.5 w-20 overflow-hidden rounded-full bg-white/10">
                  <div
                    className="h-full rounded-full bg-sky-400 shadow-[0_0_8px_#38bdf8] transition-all duration-500"
                    style={{ width: isScanned ? '78%' : '35%' }}
                  />
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/15">
                  <div
                    className="h-full rounded-full bg-white transition-all duration-700"
                    style={{ width: isScanned ? `${candidate.skillBarScore}%` : '48%' }}
                  />
                </div>
              </div>
            </div>
            <div className="flex items-center gap-1 font-mono text-xs font-semibold text-slate-200">
              {isScanned ? (
                <>
                  <span className="text-slate-400">)</span>
                  <span>{candidate.skillBarScore}</span>
                </>
              ) : (
                <span className="flex h-6 w-6 items-center justify-center rounded-full border border-white/15 text-slate-300">
                  ›
                </span>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * 纯 CSS `conic-gradient` 圆环进度图组件（零 SVG，F12 检查为标准 CSS 锥形渐变）
 */
export function CssConicDonut({
  percent,
  sizePx = 56,
  thicknessPx = 6,
  color = '#38bdf8',
  trackColor = 'rgba(255,255,255,0.12)',
  label,
  className,
}: {
  percent: number
  sizePx?: number
  thicknessPx?: number
  color?: string
  trackColor?: string
  label?: string
  className?: string
}) {
  const innerSize = sizePx - thicknessPx * 2
  return (
    <div
      className={cn('relative inline-flex shrink-0 items-center justify-center rounded-full', className)}
      style={{
        width: sizePx,
        height: sizePx,
        background: `conic-gradient(${color} 0% ${percent}%, ${trackColor} ${percent}% 100%)`,
        boxShadow: `0 0 16px ${color}40`,
      }}
    >
      <div
        className="flex items-center justify-center rounded-full bg-[#111722]"
        style={{ width: innerSize, height: innerSize }}
      >
        {label && <span className="font-mono text-[11px] font-bold text-white">{label}</span>}
      </div>
    </div>
  )
}

/**
 * 纯 CSS `clip-path: polygon(...)` + 多采样柱生成的波形面积曲线图（零 SVG，100% CSS 样式）
 */
export function CssWaveformAreaChart({
  heights = [30, 48, 82, 76, 38, 46, 78, 88, 62, 42],
  polygon = 'polygon(0% 82%, 11% 68%, 24% 22%, 36% 26%, 48% 72%, 60% 62%, 74% 24%, 86% 28%, 94% 58%, 100% 66%, 100% 100%, 0% 100%)',
  className,
}: {
  heights?: number[]
  polygon?: string
  className?: string
}) {
  return (
    <div
      className={cn(
        'relative h-16 w-full overflow-hidden rounded-xl border border-white/10 bg-slate-950/50 px-2 pb-1.5 pt-2',
        className
      )}
    >
      {/* 3 条纯 CSS 水平参考网格线 */}
      <div className="pointer-events-none absolute inset-x-2 top-3 border-b border-dashed border-white/[0.07]" />
      <div className="pointer-events-none absolute inset-x-2 top-1/2 border-b border-dashed border-white/[0.07]" />
      <div className="pointer-events-none absolute inset-x-2 bottom-3 border-b border-dashed border-white/[0.07]" />

      {/* 纯 CSS clip-path 连续面积渐变层 */}
      <div
        className="pointer-events-none absolute inset-x-2 bottom-1.5 top-2"
        style={{
          clipPath: polygon,
          background:
            'linear-gradient(180deg, rgba(125,211,252,0.65) 0%, rgba(56,189,248,0.22) 65%, rgba(56,189,248,0.02) 100%)',
        }}
      />

      {/* 顶部采样点与发光垂线阵列（纯 DIV） */}
      <div className="relative z-10 flex h-full items-end justify-between gap-1">
        {heights.map((h, idx) => (
          <div key={idx} className="flex h-full flex-1 flex-col items-center justify-end">
            <div
              className="relative w-[2px] rounded-full bg-gradient-to-t from-sky-400/20 to-sky-300/80"
              style={{ height: `${h}%` }}
            >
              <span className="absolute -top-1 left-1/2 h-1.5 w-1.5 -translate-x-1/2 rounded-full bg-sky-200 shadow-[0_0_6px_#38bdf8]" />
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * 第 1–2 幕主简历卡左下前侧叠加的高透磨砂玻璃方卡
 */
export function ForegroundTranslucentCard({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'pointer-events-none h-[210px] w-[195px] rounded-[22px] border border-white/25 p-4 backdrop-blur-md',
        className
      )}
      style={{
        background:
          'linear-gradient(150deg, rgba(255,255,255,0.14) 0%, rgba(30,36,46,0.38) 55%, rgba(15,20,28,0.52) 100%)',
        boxShadow: '0 20px 50px rgba(0,0,0,0.65), inset 0 1px 1px rgba(255,255,255,0.35)',
      }}
    >
      <div className="flex items-center gap-2.5">
        <CandidateAvatarDiv size="sm" />
        <span className="text-xs font-semibold tracking-wider text-white/85">档案</span>
      </div>
    </div>
  )
}

/**
 * 第 4–5 幕左侧「张华 - 88分」与右侧「王丽 - 85分」可点击候选人玻璃卡（100% 纯 DIV + CSS，零 SVG）
 */
export function ConstellationCandidateCard({
  name,
  score,
  variant,
  active,
  blindMode,
  blindCode,
  onClick,
  className,
}: {
  name: string
  score: number
  variant: 'donut' | 'area'
  active?: boolean
  blindMode?: boolean
  blindCode?: string
  onClick?: () => void
  className?: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'group relative text-left transition-all duration-300 focus:outline-none',
        variant === 'donut' ? 'w-[172px]' : 'w-[224px]',
        className
      )}
    >
      <div
        className={cn(
          'overflow-hidden rounded-[20px] border p-4 backdrop-blur-xl transition-all',
          active
            ? 'border-sky-300/85 bg-slate-900/90 shadow-[0_0_30px_rgba(56,189,248,0.4)]'
            : 'border-white/25 bg-slate-900/75 hover:border-sky-300/60 hover:bg-slate-900/85'
        )}
        style={{
          boxShadow: '0 18px 45px rgba(0,0,0,0.78), inset 0 1px 1px rgba(255,255,255,0.3)',
        }}
      >
        <div className="flex items-center gap-2.5">
          <CandidateAvatarDiv size="sm" />
          <div className="min-w-0">
            <p className="truncate text-sm font-bold text-white">
              {blindMode && blindCode ? blindCode : `${name} - ${score}分`}
            </p>
            <p className="truncate text-[10px] text-slate-400">
              {variant === 'donut' ? '向量召回 · 强烈推荐' : '资深研发 · 综合评估'}
            </p>
          </div>
        </div>

        {variant === 'donut' ? (
          <div className="mt-3 space-y-2.5">
            <p className="text-[10px] text-slate-400">| 匹配维度分布</p>
            <div className="flex items-center justify-between gap-2">
              <CssConicDonut percent={80} sizePx={54} thicknessPx={6} label="80%" />
              <div className="space-y-1 text-[10px] text-slate-300">
                <div className="flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
                  <span>技能 90%</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-cyan-300" />
                  <span>项目 87%</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-indigo-400" />
                  <span>学历 89%</span>
                </div>
              </div>
            </div>
            <div className="space-y-1 border-t border-white/10 pt-2 font-mono text-[10px] text-slate-400">
              <div className="flex justify-between">
                <span>检索相似度</span>
                <span className="text-slate-200">0.91</span>
              </div>
              <div className="flex justify-between">
                <span>证据核验率</span>
                <span className="text-sky-300">100%</span>
              </div>
            </div>
          </div>
        ) : (
          <div className="mt-3">
            <div className="flex items-center justify-between text-[10px] text-slate-400">
              <span>| 能力评估曲线</span>
              <span className="text-sky-300">{score} / 100</span>
            </div>
            <CssWaveformAreaChart className="mt-2" />
          </div>
        )}
      </div>
    </button>
  )
}

/**
 * 背景与星图四周的装饰型数据玻璃卡（100% 纯 DIV + CSS，零 SVG）
 */
export function AmbientGlassCard({
  kind,
  className,
}: {
  kind: 'area-chart' | 'dual-ring' | 'blurred-resume' | 'logo-tile'
  className?: string
}) {
  if (kind === 'logo-tile') {
    return (
      <div
        aria-hidden="true"
        className={cn(
          'flex h-28 w-28 items-center justify-center rounded-2xl border border-white/20 bg-white/[0.06] backdrop-blur-md',
          className
        )}
      >
        {/* 纯 CSS 几何 S 线条块 */}
        <div className="flex flex-col gap-1.5">
          <div className="h-2.5 w-10 rounded-r-full border-2 border-white/35" />
          <div className="h-2.5 w-10 rounded-l-full border-2 border-white/35" />
        </div>
      </div>
    )
  }

  if (kind === 'dual-ring') {
    return (
      <div
        aria-hidden="true"
        className={cn(
          'w-40 rounded-2xl border border-white/20 bg-slate-900/70 p-3.5 backdrop-blur-md',
          className
        )}
      >
        <div className="h-2 w-12 rounded-full bg-white/25" />
        <div className="mt-3 flex items-center justify-around">
          <CssConicDonut percent={65} sizePx={46} thicknessPx={5} label="65%" />
          <CssConicDonut percent={68} sizePx={46} thicknessPx={5} label="68%" />
        </div>
      </div>
    )
  }

  if (kind === 'blurred-resume') {
    return (
      <div
        aria-hidden="true"
        className={cn(
          'w-48 rounded-2xl border border-white/20 bg-slate-900/70 p-4 backdrop-blur-md',
          className
        )}
      >
        <div className="flex items-center gap-2.5">
          <CandidateAvatarDiv size="sm" />
          <div className="space-y-1.5">
            <div className="h-2.5 w-14 rounded-full bg-white/45" />
            <div className="h-2 w-20 rounded-full bg-white/25" />
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <div className="h-7 rounded-lg bg-white/[0.07]" />
          <div className="h-7 rounded-lg bg-white/[0.07]" />
        </div>
        <div className="mt-3 space-y-2">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-3/5 rounded-full bg-sky-400/70" />
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-2/5 rounded-full bg-sky-400/50" />
          </div>
        </div>
      </div>
    )
  }

  return (
    <div
      aria-hidden="true"
      className={cn(
        'w-52 rounded-2xl border border-white/20 bg-slate-900/70 p-3.5 backdrop-blur-md',
        className
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="h-3.5 w-3.5 rounded-full bg-sky-400/40" />
          <div className="h-2 w-14 rounded-full bg-white/35" />
        </div>
        <div className="h-5 w-5 rounded-full border-2 border-white/20" />
      </div>
      <CssWaveformAreaChart
        className="mt-3"
        heights={[28, 44, 36, 68, 52, 84, 70, 92, 76, 80]}
        polygon="polygon(0% 78%, 14% 60%, 28% 68%, 45% 36%, 62% 52%, 78% 20%, 92% 32%, 100% 24%, 100% 100%, 0% 100%)"
      />
    </div>
  )
}
