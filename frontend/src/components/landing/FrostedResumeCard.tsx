import { Lock, Unlock } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { CandidateCardModel } from './landing-data'

/** SVG 职场人物半身剪影头像（复刻参考图中浅灰蓝圆形头像） */
export function CandidateAvatarSvg({ className, size = 'md' }: { className?: string; size?: 'sm' | 'md' | 'lg' }) {
  const dim = size === 'lg' ? 'h-16 w-16' : size === 'md' ? 'h-10 w-10' : 'h-6 w-6'
  return (
    <div
      className={cn(
        'relative shrink-0 overflow-hidden rounded-full border border-white/25 bg-gradient-to-b from-slate-300/85 to-slate-400/75 shadow-inner',
        dim,
        className
      )}
    >
      <svg viewBox="0 0 64 64" className="h-full w-full" aria-hidden="true">
        {/* 肩部半身 */}
        <path d="M10 62c2-13 11-20 22-20s20 7 22 20H10z" fill="#7c889b" />
        {/* 颈部与脸部 */}
        <circle cx="32" cy="25" r="11" fill="#dce3ec" />
        {/* 短发轮廓 */}
        <path
          d="M21 24c0-8 5-13 12-13 6 0 11 4 11 11 0 1-1 3-2 3-1-4-4-6-8-6-3 0-6 1-9 3-2 1-3 2-4 2z"
          fill="#687386"
        />
      </svg>
    </div>
  )
}

interface MainResumeGlassCardProps {
  candidate: CandidateCardModel
  /** 第 2 幕激光扫描进度 0 -> 1（0 表示未扫描，>0.45 激活高亮技能胶囊，1 表示扫描完成） */
  scanProgress: number
  /** 是否开启 AES-GCM 盲评脱敏显示 */
  blindMode: boolean
  onToggleBlindMode?: () => void
  className?: string
}

/**
 * 核心 3D 磨砂玻璃主简历卡（1:1 纯代码复刻参考图「李明 - 资深软件工程师」卡片）
 * 包含：7px 3D 左侧玻璃厚度边、45° 镜面斜向反光带、5 层内部结构、随激光扫描动态激活的高亮胶囊。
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
          'linear-gradient(145deg, rgba(255,255,255,0.48) 0%, rgba(148,163,184,0.18) 38%, rgba(56,189,248,0.28) 78%, rgba(255,255,255,0.38) 100%)',
        boxShadow: isBottomScanned
          ? '0 26px 70px -12px rgba(2,6,23,0.88), 0 12px 36px -6px rgba(56,189,248,0.32), inset 0 1px 1px rgba(255,255,255,0.45)'
          : '0 26px 70px -12px rgba(2,6,23,0.88), inset 0 1px 1px rgba(255,255,255,0.38)',
      }}
    >
      {/* 左侧 3D 亚克力厚玻璃折射侧边 */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-[7px] bottom-5 top-5 w-[7px] rounded-l-full"
        style={{
          background:
            'linear-gradient(180deg, rgba(226,232,240,0.45) 0%, rgba(148,163,184,0.2) 50%, rgba(56,189,248,0.35) 100%)',
          transform: 'rotateY(-72deg) translateZ(2px)',
          transformOrigin: 'right center',
        }}
      />

      {/* 卡片主体毛玻璃层 */}
      <div
        className="relative overflow-hidden rounded-[26.5px] px-6 pb-6 pt-7 backdrop-blur-2xl"
        style={{
          background:
            'linear-gradient(165deg, rgba(38,44,54,0.78) 0%, rgba(24,28,36,0.84) 55%, rgba(18,22,30,0.9) 100%)',
        }}
      >
        {/* 45° 斜向玻璃镜面高光反射带（参考图最具质感的斜切反光） */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              'linear-gradient(122deg, rgba(255,255,255,0.16) 0%, rgba(255,255,255,0.06) 34%, rgba(255,255,255,0) 35.5%)',
          }}
        />

        {/* 第 1 层：头像 + 姓名 + 职位 + 可交互盲评脱敏切换 */}
        <div className="relative z-10 flex items-center gap-4">
          <CandidateAvatarSvg size="lg" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              {blindMode ? (
                <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/45 bg-amber-400/15 px-2.5 py-0.5 font-mono text-base font-semibold tracking-tight text-amber-200">
                  <Lock className="h-3.5 w-3.5 text-amber-300" />
                  {candidate.blindCode}
                </span>
              ) : (
                <h3 className="truncate text-2xl font-bold tracking-wide text-white drop-shadow-sm">
                  {candidate.name} <span className="font-normal text-white/75">-</span>
                </h3>
              )}
              {onToggleBlindMode && (
                <button
                  type="button"
                  onClick={onToggleBlindMode}
                  title={blindMode ? '点击恢复明文姓名' : '点击体验 AES-GCM 盲评脱敏'}
                  className="ml-auto inline-flex h-7 items-center gap-1 rounded-full border border-white/15 bg-white/[0.06] px-2.5 text-[11px] text-slate-300 transition hover:border-sky-400/50 hover:bg-sky-400/15 hover:text-white"
                >
                  {blindMode ? <Unlock className="h-3 w-3 text-amber-300" /> : <Lock className="h-3 w-3 text-sky-300" />}
                  <span>{blindMode ? '已脱敏' : '脱敏'}</span>
                </button>
              )}
            </div>
            <p className="mt-1 truncate text-[15px] font-medium text-slate-200/90">{candidate.role}</p>
          </div>
        </div>

        {/* 第 2 层：通讯骨架条 + 消息气泡与铃铛微图标槽 */}
        <div className="relative z-10 mt-6 flex items-center justify-between rounded-2xl border border-white/[0.08] bg-white/[0.05] px-4 py-3.5 shadow-inner">
          <div className="flex flex-col gap-2">
            <div className="h-2.5 w-16 rounded-full bg-slate-300/30" />
            <div className="h-2.5 w-28 rounded-full bg-slate-300/25" />
          </div>
          <div className="flex items-center gap-2.5">
            {/* 消息气泡胶囊 */}
            <div className="flex h-8 w-12 items-center justify-start rounded-xl border border-white/10 bg-white/[0.07] px-2">
              <svg viewBox="0 0 20 20" className="h-4 w-4 text-white/90" fill="currentColor" aria-hidden="true">
                <path d="M3 5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H8l-4 3v-3H5a2 2 0 0 1-2-2V5z" />
              </svg>
            </div>
            {/* 铃铛图标 */}
            <div className="flex h-8 w-8 items-center justify-center rounded-full border border-white/10 bg-white/[0.07]">
              <svg viewBox="0 0 20 20" className="h-4 w-4 text-slate-300/85" fill="currentColor" aria-hidden="true">
                <path d="M10 2a5 5 0 0 0-5 5v3.2L3.6 12a1 1 0 0 0 .7 1.7h11.4a1 1 0 0 0 .7-1.7L15 10.2V7a5 5 0 0 0-5-5zm0 16a2.2 2.2 0 0 1-2.1-1.6h4.2A2.2 2.2 0 0 1 10 18z" />
              </svg>
            </div>
          </div>
        </div>

        {/* 第 3 层：核心技能说明内嵌槽 */}
        <div className="relative z-10 mt-3.5 overflow-hidden rounded-2xl border border-white/[0.09] bg-white/[0.05] px-4 py-3.5">
          <div className="flex items-start gap-2.5">
            <span className="mt-1 h-9 w-[2.5px] shrink-0 rounded-full bg-sky-400/80 shadow-[0_0_8px_rgba(56,189,248,0.8)]" />
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-medium tracking-wider text-slate-400">说明 · 履历摘要</p>
              <p className="mt-0.5 truncate text-[15px] font-semibold text-white">
                {candidate.highlightSkills}，{candidate.highlightExp}
              </p>
              <p className="mt-0.5 truncate text-xs text-slate-400/85">{candidate.school}</p>
            </div>
          </div>
          {/* 右侧半透明装饰环 */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-4 -top-4 h-20 w-20 rounded-full border-[6px] border-white/[0.04]"
          />
        </div>

        {/* 第 4 层：随第 2 幕激光扫描动态激活的结构化胶囊区 */}
        <div className="relative z-10 mt-3.5 min-h-[96px]">
          {!isScanned ? (
            /* 第 1 幕未扫描态：标题 + 两个并排磨砂骨架槽（复刻 act1_start_00pct_f0001.png） */
            <div className="space-y-2.5 pt-1">
              <p className="text-xs font-medium text-slate-300/85">技能与经历待解析</p>
              <div className="grid grid-cols-2 gap-3">
                <div className="flex h-11 items-center gap-2.5 rounded-xl border border-white/[0.08] bg-white/[0.05] px-3">
                  <svg viewBox="0 0 20 20" className="h-4 w-4 shrink-0 text-sky-400" fill="none" stroke="currentColor" strokeWidth="1.8">
                    <path d="M5 4v12M8 5l7 5-7 5V5z" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                  <div className="h-2.5 w-16 rounded-full bg-slate-300/30" />
                </div>
                <div className="h-11 rounded-xl border border-white/[0.08] bg-white/[0.05]" />
              </div>
            </div>
          ) : (
            /* 第 2–5 幕已扫描态：发光蓝色胶囊 + 工程技术领域（复刻 act2_end_40pct_f0096.png） */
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
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/10 text-slate-200">
              <svg viewBox="0 0 20 20" className="h-4 w-4" fill="currentColor" aria-hidden="true">
                <circle cx="10" cy="7" r="3.2" />
                <path d="M4.5 16.5c.8-3.2 3-4.8 5.5-4.8s4.7 1.6 5.5 4.8h-11z" />
              </svg>
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between text-[11px] text-slate-300">
                <span>综合技能掌握度</span>
              </div>
              {/* 双轨进度条 */}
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
 * 第 1–2 幕主简历卡左下前侧叠加的高透磨砂玻璃方卡（复刻 act1_start 左下角前景透明方片）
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
        <CandidateAvatarSvg size="sm" />
        <span className="text-xs font-semibold tracking-wider text-white/85">档案</span>
      </div>
    </div>
  )
}

/**
 * 第 4–5 幕左侧「张华 - 88分」（带 80% 环形图）与右侧「王丽 - 85分」（带双峰面积折线图）可点击候选人玻璃卡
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
        variant === 'donut' ? 'w-[165px]' : 'w-[220px]',
        className
      )}
    >
      <div
        className={cn(
          'overflow-hidden rounded-[20px] border p-4 backdrop-blur-xl transition-all',
          active
            ? 'border-sky-300/80 bg-slate-900/85 shadow-[0_0_30px_rgba(56,189,248,0.35)]'
            : 'border-white/25 bg-slate-900/70 hover:border-sky-300/60 hover:bg-slate-900/80'
        )}
        style={{
          boxShadow: '0 18px 45px rgba(0,0,0,0.75), inset 0 1px 1px rgba(255,255,255,0.28)',
        }}
      >
        <div className="flex items-center gap-2.5">
          <CandidateAvatarSvg size="sm" />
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
          /* 复刻「张华 - 88分」卡片内部的 80% 环形图 + 右侧三点指标 + 底部两行分值 */
          <div className="mt-3 space-y-2.5">
            <p className="text-[10px] text-slate-400">| 匹配维度分布</p>
            <div className="flex items-center justify-between gap-2">
              <div className="relative flex h-14 w-14 items-center justify-center">
                <svg viewBox="0 0 60 60" className="h-full w-full -rotate-90">
                  <circle cx="30" cy="30" r="22" stroke="rgba(255,255,255,0.12)" strokeWidth="6" fill="none" />
                  <circle
                    cx="30"
                    cy="30"
                    r="22"
                    stroke="#38bdf8"
                    strokeWidth="6"
                    strokeDasharray="110 140"
                    strokeLinecap="round"
                    fill="none"
                  />
                </svg>
                <span className="absolute font-mono text-[11px] font-bold text-white">80%</span>
              </div>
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
          /* 复刻「王丽 - 85分」卡片内部的双峰青蓝色渐变面积折线图 */
          <div className="mt-3">
            <div className="flex items-center justify-between text-[10px] text-slate-400">
              <span>| 能力评估曲线</span>
              <span className="text-sky-300">{score} / 100</span>
            </div>
            <div className="mt-2 overflow-hidden rounded-xl border border-white/10 bg-slate-950/45 p-2">
              <svg viewBox="0 0 180 72" className="h-16 w-full" aria-hidden="true">
                <defs>
                  <linearGradient id="wangliAreaGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.55" />
                    <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.02" />
                  </linearGradient>
                </defs>
                {/* 水平参考网格虚线 */}
                <line x1="0" y1="18" x2="180" y2="18" stroke="rgba(255,255,255,0.07)" strokeDasharray="2 2" />
                <line x1="0" y1="36" x2="180" y2="36" stroke="rgba(255,255,255,0.07)" strokeDasharray="2 2" />
                <line x1="0" y1="54" x2="180" y2="54" stroke="rgba(255,255,255,0.07)" strokeDasharray="2 2" />
                {/* 双峰面积路径 */}
                <path
                  d="M0 58 C18 52, 32 16, 48 18 C66 20, 78 52, 98 46 C118 40, 132 18, 150 22 C164 25, 172 44, 180 48 L180 70 L0 70 Z"
                  fill="url(#wangliAreaGrad)"
                />
                <path
                  d="M0 58 C18 52, 32 16, 48 18 C66 20, 78 52, 98 46 C118 40, 132 18, 150 22 C164 25, 172 44, 180 48"
                  fill="none"
                  stroke="#7dd3fc"
                  strokeWidth="2"
                />
              </svg>
            </div>
          </div>
        )}
      </div>
    </button>
  )
}

/**
 * 背景与星图四周的装饰型数据玻璃卡（折线趋势卡 / 双圆环 65%·68% 指标卡 / 几何 E 徽标卡 / 背景虚化简历卡）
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
        <svg viewBox="0 0 48 48" className="h-14 w-14 text-white/35" fill="none" stroke="currentColor" strokeWidth="4">
          <path d="M16 14h16a4 4 0 0 1 4 4v2a4 4 0 0 1-4 4H16a4 4 0 0 0-4 4v2a4 4 0 0 0 4 4h18" strokeLinecap="round" />
        </svg>
      </div>
    )
  }

  if (kind === 'dual-ring') {
    return (
      <div
        aria-hidden="true"
        className={cn(
          'w-40 rounded-2xl border border-white/20 bg-slate-900/65 p-3.5 backdrop-blur-md',
          className
        )}
      >
        <div className="h-2 w-12 rounded-full bg-white/25" />
        <div className="mt-3 flex items-center justify-around">
          {[
            { pct: '65%', dash: '68 100' },
            { pct: '68%', dash: '72 100' },
          ].map((item) => (
            <div key={item.pct} className="relative flex h-12 w-12 items-center justify-center">
              <svg viewBox="0 0 44 44" className="h-full w-full -rotate-90">
                <circle cx="22" cy="22" r="16" stroke="rgba(255,255,255,0.12)" strokeWidth="4.5" fill="none" />
                <circle
                  cx="22"
                  cy="22"
                  r="16"
                  stroke="#38bdf8"
                  strokeWidth="4.5"
                  strokeDasharray={item.dash}
                  strokeLinecap="round"
                  fill="none"
                />
              </svg>
              <span className="absolute font-mono text-[10px] font-semibold text-slate-200">{item.pct}</span>
            </div>
          ))}
        </div>
      </div>
    )
  }

  if (kind === 'blurred-resume') {
    return (
      <div
        aria-hidden="true"
        className={cn(
          'w-48 rounded-2xl border border-white/20 bg-slate-900/65 p-4 backdrop-blur-md',
          className
        )}
      >
        <div className="flex items-center gap-2.5">
          <CandidateAvatarSvg size="sm" />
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

  /* area-chart：背景与右上角的青蓝色面积折线趋势玻璃卡 */
  return (
    <div
      aria-hidden="true"
      className={cn(
        'w-52 rounded-2xl border border-white/20 bg-slate-900/65 p-3.5 backdrop-blur-md',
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
      <svg viewBox="0 0 180 70" className="mt-3 h-16 w-full">
        <defs>
          <linearGradient id="ambientAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.5" />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.0" />
          </linearGradient>
        </defs>
        <path
          d="M0 52 L28 42 L55 48 L88 26 L118 36 L148 16 L180 28 L180 68 L0 68 Z"
          fill="url(#ambientAreaGrad)"
        />
        <path
          d="M0 52 L28 42 L55 48 L88 26 L118 36 L148 16 L180 28"
          fill="none"
          stroke="#7dd3fc"
          strokeWidth="2"
        />
      </svg>
    </div>
  )
}
