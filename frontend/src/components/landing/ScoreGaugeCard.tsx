import { cn } from '@/lib/utils'
import type { CandidateCardModel } from './landing-data'

interface ScoreGaugeCardProps {
  candidate: CandidateCardModel
  /** 第 3 幕评分攀升进度 0 -> 1（0 时显示 81 分，1 时锁定 92 分并展开顶部「通过筛选」翠绿发光牌） */
  gaugeProgress: number
  /** 是否发射右上粉紫白能量指针光束（在 >= 0.65 时激活，复刻 act3_end_65pct_f0155.png） */
  showLaserPointer?: boolean
  className?: string
}

/**
 * 3D 悬浮星环综合评分球 + 顶部「通过筛选」翠绿霓虹牌 + 下部四维进度条与柱状/圆环图表卡
 * 修复说明：底部 6 根柱状图采用明确像素高度与发光渐变，确保在任意缩放比例下 100% 清晰渲染。
 */
export function ScoreGaugeCard({
  candidate,
  gaugeProgress,
  showLaserPointer = true,
  className,
}: ScoreGaugeCardProps) {
  const clamped = Math.min(1, Math.max(0, gaugeProgress))
  const currentScore = Math.round(
    candidate.baseScore + (candidate.finalScore - candidate.baseScore) * Math.min(1, clamped * 1.35)
  )
  const passedVisible = clamped >= 0.3

  const bars = [
    { label: '专业技能', score: candidate.dimensions.skill, color: 'from-sky-400 to-emerald-300' },
    { label: '经验契合', score: candidate.dimensions.experience, color: 'from-sky-400 to-lime-300' },
    { label: '项目经历', score: candidate.dimensions.project, color: 'from-emerald-400 to-sky-300' },
  ]

  // 6 根柱状图的明确像素高度（满分 54px）
  const columnHeights = [46, 26, 52, 24, 42, 50]

  return (
    <div
      className={cn('relative flex w-[256px] select-none flex-col items-center', className)}
      style={{ transformStyle: 'preserve-3d' }}
    >
      {/* 1. 顶部翠绿色霓虹发光牌「通过筛选」 */}
      <div className="relative z-30 mb-2 flex h-[54px] items-center justify-center">
        {passedVisible ? (
          <div
            className="relative flex h-[52px] w-[198px] items-center justify-center rounded-2xl border-2 border-emerald-300/95 px-6 backdrop-blur-xl transition-all duration-500"
            style={{
              background:
                'linear-gradient(180deg, rgba(16,185,129,0.38) 0%, rgba(6,78,59,0.65) 100%)',
              boxShadow:
                '0 0 32px rgba(52,211,153,0.65), inset 0 0 18px rgba(110,231,183,0.5)',
            }}
          >
            <span
              aria-hidden="true"
              className="absolute -top-1 left-1/2 h-2 w-14 -translate-x-1/2 rounded-full bg-emerald-200 blur-[2px]"
            />
            <span
              aria-hidden="true"
              className="absolute -bottom-1 left-1/2 h-2 w-14 -translate-x-1/2 rounded-full bg-emerald-200 blur-[2px]"
            />
            <span className="text-2xl font-bold tracking-widest text-white drop-shadow-[0_0_12px_rgba(167,243,208,0.95)]">
              通过筛选
            </span>
          </div>
        ) : (
          <div className="h-3.5 w-12 rounded-full border border-emerald-300/80 bg-emerald-400/40 shadow-[0_0_16px_#34d399]" />
        )}
      </div>

      {/* 2. 中部 3D 玻璃球体 + 倾斜银白金属立体星环 */}
      <div className="relative z-20 flex h-44 w-44 items-center justify-center" style={{ transformStyle: 'preserve-3d' }}>
        {/* 外围倾斜 3D 银白立体椭圆轨道环 */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -inset-4 rounded-full"
          style={{
            transform: 'rotateX(58deg) rotateY(-12deg) rotateZ(-8deg)',
            border: '12px solid rgba(226,232,240,0.75)',
            boxShadow:
              '0 10px 24px rgba(0,0,0,0.65), inset 0 2px 6px rgba(255,255,255,0.95), 0 0 20px rgba(148,163,184,0.45)',
          }}
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -inset-1 rounded-full border border-white/40"
          style={{
            transform: 'rotateX(58deg) rotateY(-12deg) rotateZ(-8deg)',
          }}
        />

        {/* 核心球形磨砂玻璃罩 */}
        <div
          className="relative flex h-40 w-40 flex-col items-center justify-center overflow-hidden rounded-full border border-white/45 backdrop-blur-xl"
          style={{
            background:
              'radial-gradient(circle at 35% 25%, rgba(255,255,255,0.32) 0%, rgba(56,189,248,0.2) 42%, rgba(15,23,42,0.78) 85%)',
            boxShadow:
              '0 16px 40px rgba(0,0,0,0.7), inset 0 4px 16px rgba(255,255,255,0.5), inset 0 -8px 20px rgba(56,189,248,0.32)',
          }}
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-4 top-1.5 h-12 rounded-full bg-gradient-to-b from-white/35 to-transparent"
          />

          <div className="relative flex items-baseline justify-center">
            <span className="font-mono text-6xl font-bold tracking-tight text-white drop-shadow-[0_2px_14px_rgba(255,255,255,0.6)] tabular-nums">
              {currentScore}
            </span>
            <span className="ml-1 text-lg font-semibold text-white/95">分</span>
          </div>

          <div className="mt-1 flex items-center gap-1 text-sm font-bold tracking-wide text-sky-300 drop-shadow">
            <span>综合评分</span>
            <span className="text-xs">▲</span>
          </div>
        </div>

        {/* 右上粉紫亮白能量射线指针（复刻 act3_end_65pct_f0155.png） */}
        {showLaserPointer && clamped >= 0.65 && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute left-[46%] top-[44%] z-30 h-2.5 w-28 origin-left -rotate-[16deg]"
          >
            <div
              className="h-full w-full rounded-full"
              style={{
                background: 'linear-gradient(90deg, #ffffff 0%, #f0abfc 58%, rgba(232,121,249,0) 100%)',
                boxShadow: '0 0 16px 4px rgba(240,171,252,0.95), 0 0 28px 8px rgba(56,189,248,0.75)',
              }}
            />
            <span className="absolute -left-2 -top-2 h-6 w-6 rounded-full bg-white blur-[3px]" />
          </div>
        )}
      </div>

      {/* 3. 下部圆角玻璃数据面板（四维评分条 + 6 根高对比柱状图 + 双色圆环图） */}
      <div
        className="relative z-10 -mt-7 w-full rounded-[24px] border border-white/35 px-5 pb-5 pt-10 backdrop-blur-2xl"
        style={{
          background:
            'linear-gradient(170deg, rgba(38,46,60,0.85) 0%, rgba(18,24,34,0.92) 100%)',
          boxShadow: '0 24px 55px rgba(0,0,0,0.85), inset 0 1px 1px rgba(255,255,255,0.4)',
        }}
      >
        {/* 三条四维水平进度条 */}
        <div className="space-y-2.5">
          {bars.map((b) => (
            <div key={b.label} className="space-y-1">
              <div className="flex items-center justify-between text-xs font-medium text-slate-200">
                <span>
                  {b.label}：<span className="font-mono font-bold text-white">{b.score}</span>
                </span>
                <span className="font-mono text-xs font-bold text-white">{b.score}</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/15">
                <div
                  className={cn('h-full rounded-full bg-gradient-to-r transition-all duration-500', b.color)}
                  style={{ width: `${Math.round(b.score * (0.4 + 0.6 * clamped))}%` }}
                />
              </div>
            </div>
          ))}
        </div>

        {/* 底部左右并排：左侧 6 根青蓝/紫蓝渐变柱状图（明确像素高度！） + 右侧青蓝双色圆环图 */}
        <div className="mt-4 flex items-end justify-between border-t border-white/10 pt-4">
          <div className="flex h-[54px] items-end gap-2.5">
            {columnHeights.map((hPx, i) => (
              <div
                key={i}
                className="w-3 rounded-t-sm transition-all duration-500"
                style={{
                  height: `${hPx}px`,
                  background:
                    i % 2 === 0
                      ? 'linear-gradient(180deg, #7dd3fc 0%, #38bdf8 55%, #0284c7 100%)'
                      : 'linear-gradient(180deg, #93c5fd 0%, #60a5fa 55%, #4f46e5 100%)',
                  boxShadow: '0 0 10px rgba(56,189,248,0.35)',
                }}
              />
            ))}
          </div>

          {/* 右侧青蓝圆环饼图 */}
          <div className="relative h-14 w-14 shrink-0">
            <svg viewBox="0 0 56 56" className="h-full w-full -rotate-90">
              <circle cx="28" cy="28" r="20" stroke="#60a5fa" strokeOpacity="0.4" strokeWidth="8.5" fill="none" />
              <circle
                cx="28"
                cy="28"
                r="20"
                stroke="#38bdf8"
                strokeWidth="8.5"
                strokeDasharray="84 126"
                strokeLinecap="round"
                fill="none"
              />
            </svg>
          </div>
        </div>
      </div>
    </div>
  )
}
