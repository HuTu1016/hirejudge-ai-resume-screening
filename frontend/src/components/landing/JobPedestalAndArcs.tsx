import { cn } from '@/lib/utils'

/**
 * 3D 立体冰蓝色 S 型多面体晶块 SVG（复刻「高级算法工程师」底座屏中央的立体几何 S 图标）
 */
export function HoloCrystalSIcon({ className, tilted = false }: { className?: string; tilted?: boolean }) {
  return (
    <svg
      viewBox="0 0 120 120"
      className={cn('h-28 w-28 drop-shadow-[0_12px_26px_rgba(56,189,248,0.65)]', className)}
      style={tilted ? { transform: 'rotate(-16deg) skewX(-6deg)' } : undefined}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="crystalTop" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="50%" stopColor="#bae6fd" />
          <stop offset="100%" stopColor="#38bdf8" />
        </linearGradient>
        <linearGradient id="crystalSide" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#7dd3fc" />
          <stop offset="100%" stopColor="#1d4ed8" />
        </linearGradient>
        <linearGradient id="crystalInner" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#0284c7" />
          <stop offset="100%" stopColor="#e0f2fe" />
        </linearGradient>
      </defs>
      <path
        d="M64 14 L96 30 L96 48 L50 28 L38 35 L78 55 L64 66 L20 44 L20 26 Z"
        fill="url(#crystalTop)"
        stroke="rgba(255,255,255,0.88)"
        strokeWidth="1.4"
      />
      <path
        d="M20 44 L64 66 L78 55 L78 65 L34 45 L20 54 Z"
        fill="url(#crystalInner)"
        opacity="0.92"
      />
      <path
        d="M54 52 L98 74 L98 92 L54 108 L22 92 L22 74 L68 94 L80 86 L40 66 Z"
        fill="url(#crystalSide)"
        stroke="rgba(224,242,254,0.9)"
        strokeWidth="1.4"
      />
      <path
        d="M64 14 L20 26 L64 48 M40 66 L80 86 L54 108"
        fill="none"
        stroke="#ffffff"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  )
}

/**
 * 右侧核心 3D 全息岗位底座：「高级算法工程师」
 * 修复增强：大幅提升底座双层导光板的青白体积光强度，并在底座正前方还原参考图中的白色发光微箭头。
 */
export function MainJobPedestal({
  title = '高级算法工程师',
  tiltedIcon = false,
  className,
}: {
  title?: string
  tiltedIcon?: boolean
  className?: string
}) {
  return (
    <div
      className={cn('relative flex w-[256px] select-none flex-col items-center', className)}
      style={{ transformStyle: 'preserve-3d' }}
    >
      {/* 1. 立式磨砂玻璃全息晶屏 */}
      <div
        className="relative z-20 flex h-[232px] w-[220px] flex-col items-center justify-between overflow-hidden rounded-[22px] border border-white/45 px-4 pb-5 pt-5 backdrop-blur-xl"
        style={{
          background:
            'linear-gradient(155deg, rgba(255,255,255,0.22) 0%, rgba(56,189,248,0.16) 48%, rgba(15,23,42,0.78) 100%)',
          boxShadow:
            '0 20px 50px rgba(0,0,0,0.8), inset 0 1px 2px rgba(255,255,255,0.65), inset 0 -16px 32px rgba(56,189,248,0.38)',
        }}
      >
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              'linear-gradient(125deg, rgba(255,255,255,0.26) 0%, rgba(255,255,255,0.05) 40%, transparent 42%)',
          }}
        />

        <div className="relative z-10 flex flex-1 items-center justify-center">
          <HoloCrystalSIcon tilted={tiltedIcon} />
        </div>

        <h3 className="relative z-10 text-center text-2xl font-extrabold tracking-wider text-white drop-shadow-[0_2px_16px_rgba(255,255,255,0.75)]">
          {title}
        </h3>

        <div
          aria-hidden="true"
          className="absolute bottom-0 inset-x-5 h-2 rounded-full bg-white shadow-[0_0_20px_6px_#38bdf8]"
        />
      </div>

      {/* 2. 中层全息高能发光能量托盘与双层阶梯底座 */}
      <div className="relative z-10 -mt-1.5 flex w-[244px] flex-col items-center">
        {/* 上层透明导光折射台面 */}
        <div
          className="h-5 w-[198px] rounded-lg border border-white/80"
          style={{
            background:
              'linear-gradient(180deg, rgba(224,242,254,0.85) 0%, rgba(56,189,248,0.4) 100%)',
            boxShadow: '0 0 28px rgba(56,189,248,0.9)',
          }}
        />
        {/* 中心高能青白灯芯层（复刻 act3_end 底座中间刺眼的青白光块） */}
        <div
          className="-mt-1 h-7 w-[182px] rounded-b-xl border-x border-b border-white/90"
          style={{
            background:
              'linear-gradient(180deg, rgba(186,230,253,0.95) 0%, #ffffff 55%, rgba(56,189,248,0.9) 100%)',
            boxShadow: '0 8px 36px 6px rgba(56,189,248,0.95)',
          }}
        />
        {/* 底层宽厚暗黑金属底座 */}
        <div
          className="-mt-1.5 flex h-10 w-[248px] items-center justify-center rounded-2xl border border-white/25"
          style={{
            background: 'linear-gradient(180deg, #1e293b 0%, #090d16 65%, #020617 100%)',
            boxShadow: '0 22px 45px rgba(0,0,0,0.95), inset 0 2px 4px rgba(255,255,255,0.35)',
          }}
        >
          <div className="h-2 w-32 rounded-full bg-white shadow-[0_0_18px_4px_#38bdf8]" />
        </div>
        {/* 底座正前方地面白色发光微箭头（复刻 act3_end_65pct 底座前方的 ↗ 发光光标） */}
        <div
          aria-hidden="true"
          className="mt-1.5 flex items-center justify-center text-xs font-bold text-sky-100 drop-shadow-[0_0_8px_#38bdf8]"
        >
          ↗
        </div>
      </div>
    </div>
  )
}

/**
 * 次级 3D 全息岗位节点：「数据科学家」与「架构师」
 */
export function SecondaryJobPedestal({
  title,
  kind,
  className,
}: {
  title: string
  kind: 'scientist' | 'architect'
  className?: string
}) {
  return (
    <div className={cn('flex select-none flex-col items-center', className)}>
      {kind === 'scientist' ? (
        <svg viewBox="0 0 80 70" className="h-14 w-16 drop-shadow-[0_6px_16px_rgba(56,189,248,0.6)]">
          <path
            d="M42 8 L68 20 L68 32 L42 22 L24 30 L56 44 L42 54 L12 38 L12 22 Z"
            fill="#e0f2fe"
            stroke="#fff"
            strokeWidth="1"
          />
          <path
            d="M12 38 L42 54 L66 42 L66 52 L42 64 L12 48 Z"
            fill="#0284c7"
            stroke="#7dd3fc"
            strokeWidth="1"
          />
        </svg>
      ) : (
        <svg viewBox="0 0 80 76" className="h-14 w-16 drop-shadow-[0_6px_16px_rgba(56,189,248,0.6)]">
          {[
            { x: 14, y: 26, h: 38, fill: '#7dd3fc' },
            { x: 28, y: 12, h: 52, fill: '#e0f2fe' },
            { x: 42, y: 22, h: 42, fill: '#38bdf8' },
            { x: 56, y: 30, h: 34, fill: '#93c5fd' },
          ].map((col, idx) => (
            <rect
              key={idx}
              x={col.x}
              y={col.y}
              width="10"
              height={col.h}
              rx="1.5"
              fill={col.fill}
              stroke="rgba(255,255,255,0.8)"
              strokeWidth="0.9"
            />
          ))}
        </svg>
      )}
      <span className="-mt-1 text-sm font-bold tracking-wide text-white drop-shadow-[0_2px_8px_rgba(0,0,0,0.95)]">
        {title}
      </span>
      <div className="mt-1 h-2.5 w-20 rounded-full border border-sky-200/75 bg-sky-300/40 shadow-[0_0_16px_#38bdf8]" />
      <div className="mt-0.5 h-2 w-24 rounded-full bg-slate-900/95 shadow-lg" />
    </div>
  )
}

/**
 * 左下前景全息能量发射台
 */
export function LeftForegroundEmitterPedestal({ className }: { className?: string }) {
  return (
    <div aria-hidden="true" className={cn('relative flex select-none flex-col items-center', className)}>
      <div className="relative flex h-20 w-28 items-center justify-center">
        <div
          className="absolute inset-x-1 top-6 h-10 rounded-full border-[3px] border-sky-200/80"
          style={{
            transform: 'rotateX(65deg) rotateZ(-14deg)',
            boxShadow: '0 0 18px rgba(56,189,248,0.75)',
          }}
        />
        <svg viewBox="0 0 80 64" className="relative z-10 h-16 w-20">
          <rect x="20" y="24" width="9" height="32" rx="1" fill="#7dd3fc" opacity="0.9" />
          <rect x="31" y="14" width="10" height="42" rx="1" fill="#ffffff" />
          <rect x="43" y="20" width="9" height="36" rx="1" fill="#38bdf8" opacity="0.95" />
          <rect x="54" y="28" width="8" height="28" rx="1" fill="#93c5fd" opacity="0.8" />
        </svg>
      </div>
      <div
        className="-mt-2 h-6 w-36 rounded-xl border border-white/85"
        style={{
          background: 'linear-gradient(180deg, rgba(224,242,254,0.9) 0%, rgba(14,165,233,0.5) 100%)',
          boxShadow: '0 0 30px rgba(56,189,248,0.9)',
        }}
      />
      <div className="-mt-1 h-5 w-44 rounded-xl border border-white/25 bg-slate-950 shadow-2xl" />
    </div>
  )
}

/**
 * 第 4–5 幕全景星图跨节点发光脉冲弧线 + 「岗位匹配度 95%」悬浮双环徽章 + 地面发光导光轨
 * 坐标已与下移后的第 4–5 幕星图各节点（避免顶部导航栏遮挡）严格重新对齐。
 */
export function ConstellationArcsOverlay({
  matchRate = 95,
  opacity = 1,
  className,
}: {
  matchRate?: number
  opacity?: number
  className?: string
}) {
  if (opacity <= 0.01) return null

  return (
    <div
      aria-hidden="true"
      className={cn('pointer-events-none absolute inset-0 select-none overflow-hidden', className)}
      style={{ opacity }}
    >
      <svg
        viewBox="0 0 1440 900"
        preserveAspectRatio="xMidYMid slice"
        className="h-full w-full"
      >
        <defs>
          <linearGradient id="arcCyanGrad" x1="0" y1="1" x2="1" y2="0">
            <stop offset="0%" stopColor="#ffffff" stopOpacity="0.95" />
            <stop offset="45%" stopColor="#38bdf8" stopOpacity="0.95" />
            <stop offset="85%" stopColor="#7dd3fc" stopOpacity="0.92" />
            <stop offset="100%" stopColor="#e0f2fe" stopOpacity="0.95" />
          </linearGradient>

          <linearGradient id="arcPurpleGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.9" />
            <stop offset="48%" stopColor="#e879f9" stopOpacity="0.98" />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.92" />
          </linearGradient>

          <filter id="arcGlow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="4.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* 1. 地面发光导光轨 */}
        <g stroke="#38bdf8" strokeOpacity="0.7" strokeWidth="2.2" filter="url(#arcGlow)">
          <line x1="40" y1="815" x2="325" y2="755" />
          <line x1="385" y1="748" x2="875" y2="700" />
          <line x1="980" y1="715" x2="1420" y2="780" />
        </g>

        {/* 2. 弧线簇 A：从左侧「张华-88分」(x:200, y:545) 与左上卡片 (x:260, y:310) 飞向中央 92 分评分球 (x:555, y:455) */}
        <g filter="url(#arcGlow)" fill="none">
          <path
            d="M 200 545 C 285 415, 425 390, 555 455"
            stroke="url(#arcCyanGrad)"
            strokeWidth="3.2"
          />
          <path
            d="M 205 553 C 300 435, 430 410, 555 465"
            stroke="#bae6fd"
            strokeOpacity="0.6"
            strokeWidth="1.4"
            strokeDasharray="6 4"
          />
          <path
            d="M 260 315 C 355 290, 455 340, 545 440"
            stroke="url(#arcCyanGrad)"
            strokeWidth="2.4"
          />
        </g>

        {/* 3. 弧线簇 B（核心主干能量束）：从左下全息发射台 (x:345, y:705) -> 92分评分球 (x:560, y:455) -> 95%圆环 (x:715, y:395) -> 高级算法工程师底座 (x:915, y:495) */}
        <g filter="url(#arcGlow)" fill="none">
          <path
            d="M 345 705 C 405 565, 480 480, 560 455"
            stroke="url(#arcCyanGrad)"
            strokeWidth="4.2"
          />
          <path
            d="M 358 708 C 420 578, 490 492, 565 462"
            stroke="#ffffff"
            strokeOpacity="0.85"
            strokeWidth="1.6"
          />
          <path
            d="M 565 452 C 665 365, 800 375, 915 495"
            stroke="url(#arcCyanGrad)"
            strokeWidth="3.8"
          />
          <path
            d="M 565 462 C 675 390, 795 400, 910 508"
            stroke="#e0f2fe"
            strokeOpacity="0.7"
            strokeWidth="1.5"
            strokeDasharray="8 5"
          />
        </g>

        {/* 4. 弧线簇 C（高位跨岗位紫粉大拱线）：从 92 分球经过上方「数据科学家」(x:825, y:265) 飞向右侧「架构师」(x:1065, y:370) 与「王丽-85分」(x:1145, y:585) */}
        <g filter="url(#arcGlow)" fill="none">
          <path
            d="M 575 435 C 680 240, 920 215, 1065 375"
            stroke="url(#arcPurpleGrad)"
            strokeWidth="3.2"
          />
          <path
            d="M 580 442 C 690 256, 915 232, 1060 382"
            stroke="#f5d0fe"
            strokeOpacity="0.7"
            strokeWidth="1.3"
            strokeDasharray="5 5"
          />
          <path
            d="M 1065 380 C 1135 435, 1165 510, 1150 585"
            stroke="url(#arcCyanGrad)"
            strokeWidth="2.8"
          />
        </g>

        {/* 5. 沿弧线分布的星光脉冲粒子 */}
        {[
          [255, 475, 3],
          [325, 425, 2.5],
          [415, 410, 3.2],
          [415, 590, 3.5],
          [470, 515, 2.8],
          [640, 395, 3.2],
          [715, 290, 3],
          [825, 255, 3.5],
          [955, 280, 3],
          [1025, 330, 2.6],
          [835, 425, 3.2],
          [1138, 475, 2.8],
        ].map(([cx, cy, r], i) => (
          <circle
            key={i}
            cx={cx}
            cy={cy}
            r={r}
            fill="#ffffff"
            stroke="#38bdf8"
            strokeWidth="1.2"
            filter="url(#arcGlow)"
          />
        ))}
      </svg>

      {/* 6. 主弧线中央悬浮的「岗位匹配度 95%」发光双环徽章 */}
      <div
        className="absolute left-[48.5%] top-[42%] flex -translate-x-1/2 -translate-y-1/2 items-center"
        style={{ transform: 'translate(-50%, -50%) translateZ(40px)' }}
      >
        <div
          className="-mr-2 rounded-l-xl border border-white/35 bg-slate-900/85 py-1.5 pl-3.5 pr-4 text-sm font-bold tracking-wider text-white backdrop-blur-xl"
          style={{
            boxShadow: '0 10px 25px rgba(0,0,0,0.7), inset 0 1px 1px rgba(255,255,255,0.4)',
          }}
        >
          岗位匹配度
        </div>

        <div
          className="relative flex h-20 w-20 items-center justify-center rounded-full border-2 border-teal-200/85 bg-slate-950/85 backdrop-blur-xl"
          style={{
            boxShadow:
              '0 0 30px rgba(45,212,191,0.65), inset 0 0 16px rgba(56,189,248,0.5)',
          }}
        >
          <svg viewBox="0 0 76 76" className="absolute inset-0 h-full w-full -rotate-90">
            <circle cx="38" cy="38" r="31" stroke="rgba(255,255,255,0.16)" strokeWidth="5" fill="none" />
            <circle
              cx="38"
              cy="38"
              r="31"
              stroke="#5eead4"
              strokeWidth="5.5"
              strokeDasharray="182 195"
              strokeLinecap="round"
              fill="none"
            />
          </svg>
          <span className="font-mono text-xl font-extrabold tracking-tight text-white drop-shadow-[0_0_8px_rgba(94,234,212,0.95)]">
            {matchRate}%
          </span>
        </div>
      </div>
    </div>
  )
}
