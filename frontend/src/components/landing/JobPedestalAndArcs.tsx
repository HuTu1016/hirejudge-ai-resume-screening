import { cn } from '@/lib/utils'
import { CssConicDonut } from './FrostedResumeCard'

/**
 * 100% 纯 HTML DIV + CSS 3D 立体冰蓝色 S 晶块（零 SVG，由真实 3D 玻璃棱柱与侧厚阴影拼接而成）
 */
export function HoloCrystalS3D({ className, tilted = false }: { className?: string; tilted?: boolean }) {
  return (
    <div
      aria-hidden="true"
      className={cn('relative flex h-28 w-28 items-center justify-center', className)}
      style={{
        transformStyle: 'preserve-3d',
        transform: tilted ? 'rotateX(16deg) rotateY(-18deg) rotateZ(-14deg)' : 'rotateX(12deg) rotateY(-12deg)',
      }}
    >
      {/* 上折立体冰蓝晶臂 */}
      <div
        className="absolute left-3 top-3 h-7 w-20 rounded-md border border-white/85"
        style={{
          transform: 'skewX(-28deg) rotate(-14deg) translateZ(10px)',
          background: 'linear-gradient(135deg, #ffffff 0%, #bae6fd 45%, #38bdf8 100%)',
          boxShadow: '0 6px 0 #0369a1, 0 12px 24px rgba(56,189,248,0.65)',
        }}
      />
      {/* 中段交叉斜折脊梁 */}
      <div
        className="absolute left-4 top-[42px] h-7 w-20 rounded-md border border-sky-100/80"
        style={{
          transform: 'skewX(28deg) rotate(18deg) translateZ(4px)',
          background: 'linear-gradient(135deg, #e0f2fe 0%, #38bdf8 55%, #1d4ed8 100%)',
          boxShadow: '0 5px 0 #1e3a8a, 0 10px 22px rgba(14,165,233,0.6)',
        }}
      />
      {/* 下折立体冰蓝晶臂 */}
      <div
        className="absolute bottom-4 right-3 h-7 w-20 rounded-md border border-sky-200/85"
        style={{
          transform: 'skewX(-28deg) rotate(-14deg) translateZ(12px)',
          background: 'linear-gradient(135deg, #bae6fd 0%, #38bdf8 50%, #2563eb 100%)',
          boxShadow: '0 6px 0 #1e40af, 0 14px 26px rgba(56,189,248,0.65)',
        }}
      />
    </div>
  )
}

/**
 * 纯 CSS 3D 立体冰蓝水晶立柱（单个柱子由正面 + 右侧面厚度构成，零 SVG）
 */
function Css3DPillar({ heightPx, widthPx = 11, bright = false }: { heightPx: number; widthPx?: number; bright?: boolean }) {
  return (
    <div
      className="relative rounded-t-[2px] border border-white/75"
      style={{
        width: `${widthPx}px`,
        height: `${heightPx}px`,
        background: bright
          ? 'linear-gradient(180deg, #ffffff 0%, #bae6fd 45%, #38bdf8 100%)'
          : 'linear-gradient(180deg, #bae6fd 0%, #38bdf8 55%, #1d4ed8 100%)',
        boxShadow: '3px 0 0 rgba(3,105,161,0.85), 0 0 12px rgba(56,189,248,0.55)',
      }}
    />
  )
}

/**
 * 右侧核心 3D 全息岗位底座：「高级算法工程师」（100% 纯 DIV + CSS 3D，零 SVG）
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
            '0 20px 50px rgba(0,0,0,0.82), inset 0 1px 2px rgba(255,255,255,0.65), inset 0 -16px 32px rgba(56,189,248,0.38)',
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
          <HoloCrystalS3D tilted={tiltedIcon} />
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
        <div
          className="h-5 w-[198px] rounded-lg border border-white/80"
          style={{
            background:
              'linear-gradient(180deg, rgba(224,242,254,0.85) 0%, rgba(56,189,248,0.42) 100%)',
            boxShadow: '0 0 28px rgba(56,189,248,0.9)',
          }}
        />
        <div
          className="-mt-1 h-7 w-[182px] rounded-b-xl border-x border-b border-white/90"
          style={{
            background:
              'linear-gradient(180deg, rgba(186,230,253,0.95) 0%, #ffffff 55%, rgba(56,189,248,0.92) 100%)',
            boxShadow: '0 8px 36px 6px rgba(56,189,248,0.95)',
          }}
        />
        <div
          className="-mt-1.5 flex h-10 w-[248px] items-center justify-center rounded-2xl border border-white/25"
          style={{
            background: 'linear-gradient(180deg, #1e293b 0%, #090d16 65%, #020617 100%)',
            boxShadow: '0 22px 45px rgba(0,0,0,0.95), inset 0 2px 4px rgba(255,255,255,0.35)',
          }}
        >
          <div className="h-2 w-32 rounded-full bg-white shadow-[0_0_18px_4px_#38bdf8]" />
        </div>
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
 * 次级 3D 全息岗位节点：「数据科学家」与「架构师」（100% 纯 DIV + CSS 3D，零 SVG）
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
        /* 数据科学家：纯 CSS 3D 折叠双晶块 */
        <div className="relative mb-1 flex h-12 w-16 items-center justify-center">
          <div
            className="absolute top-1 h-4 w-11 rounded border border-white/85"
            style={{
              transform: 'skewX(-25deg) rotate(-10deg)',
              background: 'linear-gradient(135deg, #ffffff 0%, #7dd3fc 100%)',
              boxShadow: '0 4px 0 #0284c7, 0 0 14px rgba(56,189,248,0.6)',
            }}
          />
          <div
            className="absolute bottom-1 h-4 w-11 rounded border border-sky-200/80"
            style={{
              transform: 'skewX(-25deg) rotate(-10deg)',
              background: 'linear-gradient(135deg, #bae6fd 0%, #0284c7 100%)',
              boxShadow: '0 4px 0 #1e3a8a, 0 0 14px rgba(56,189,248,0.6)',
            }}
          />
        </div>
      ) : (
        /* 架构师：4 根纯 CSS 3D 冰蓝水晶立柱簇 */
        <div className="mb-1 flex h-14 items-end gap-1.5">
          <Css3DPillar heightPx={34} widthPx={9} />
          <Css3DPillar heightPx={48} widthPx={10} bright />
          <Css3DPillar heightPx={38} widthPx={9} />
          <Css3DPillar heightPx={28} widthPx={8} />
        </div>
      )}
      <span className="text-sm font-bold tracking-wide text-white drop-shadow-[0_2px_8px_rgba(0,0,0,0.95)]">
        {title}
      </span>
      <div className="mt-1 h-2.5 w-20 rounded-full border border-sky-200/75 bg-sky-300/40 shadow-[0_0_16px_#38bdf8]" />
      <div className="mt-0.5 h-2 w-24 rounded-full bg-slate-900/95 shadow-lg" />
    </div>
  )
}

/**
 * 左下前景全息能量发射台（100% 纯 DIV + CSS 3D 立柱簇与椭圆光环，零 SVG）
 */
export function LeftForegroundEmitterPedestal({ className }: { className?: string }) {
  return (
    <div aria-hidden="true" className={cn('relative flex select-none flex-col items-center', className)}>
      <div className="relative flex h-20 w-28 items-end justify-center pb-2">
        {/* 倾斜椭圆光环 */}
        <div
          className="absolute inset-x-1 top-6 h-10 rounded-full border-[3px] border-sky-200/80"
          style={{
            transform: 'rotateX(65deg) rotateZ(-14deg)',
            boxShadow: '0 0 18px rgba(56,189,248,0.75)',
          }}
        />
        {/* 4 根纯 CSS 3D 发光水晶柱 */}
        <div className="relative z-10 flex items-end gap-1.5">
          <Css3DPillar heightPx={32} widthPx={9} />
          <Css3DPillar heightPx={44} widthPx={10} bright />
          <Css3DPillar heightPx={36} widthPx={9} />
          <Css3DPillar heightPx={26} widthPx={8} />
        </div>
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

/** 纯 CSS 拱形发光弧线单元（由 border-top + border-radius: 50% + clip-path 精确裁出上半拱弧，零 SVG） */
function CssEnergyArc({
  left,
  top,
  width,
  height,
  rotateDeg,
  color = '#38bdf8',
  thickness = 3,
  dashed = false,
}: {
  left: number
  top: number
  width: number
  height: number
  rotateDeg: number
  color?: string
  thickness?: number
  dashed?: boolean
}) {
  return (
    <div
      className="pointer-events-none absolute rounded-[50%]"
      style={{
        left: `${left}px`,
        top: `${top}px`,
        width: `${width}px`,
        height: `${height}px`,
        transform: `rotate(${rotateDeg}deg)`,
        borderTop: `${thickness}px ${dashed ? 'dashed' : 'solid'} ${color}`,
        borderLeft: `${thickness * 0.6}px solid transparent`,
        borderRight: `${thickness * 0.6}px solid transparent`,
        borderBottom: '0px solid transparent',
        clipPath: 'inset(0 0 48% 0)',
        filter: `drop-shadow(0 0 10px ${color}) drop-shadow(0 0 22px ${color}99)`,
      }}
    />
  )
}

/**
 * 第 4–5 幕全景星图跨节点纯 CSS 发光拱形飞线 + 地面导光轨 + 「岗位匹配度 95%」纯 CSS 圆环徽章
 * 100% 零 SVG、零 IMG，所有飞线与星点均为独立 HTML DIV / SPAN！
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

  // 沿各条飞线分布的星光脉冲粒子（独立 SPAN）
  const arcParticles = [
    { x: 255, y: 472, s: 6 },
    { x: 335, y: 422, s: 5 },
    { x: 420, y: 408, s: 6 },
    { x: 408, y: 585, s: 7 },
    { x: 468, y: 508, s: 5 },
    { x: 642, y: 392, s: 6 },
    { x: 718, y: 288, s: 6 },
    { x: 825, y: 252, s: 7 },
    { x: 952, y: 276, s: 6 },
    { x: 1028, y: 326, s: 5 },
    { x: 838, y: 422, s: 6 },
    { x: 1138, y: 472, s: 5 },
  ]

  return (
    <div
      aria-hidden="true"
      className={cn('pointer-events-none absolute inset-0 select-none overflow-hidden', className)}
      style={{ opacity }}
    >
      {/* 1. 纯 CSS 地面透视发光导光轨（独立 DIV） */}
      <div
        className="absolute h-[2px] w-[310px] origin-left bg-gradient-to-r from-sky-400/20 via-sky-300 to-sky-200"
        style={{
          left: '40px',
          top: '808px',
          transform: 'rotate(-11deg)',
          boxShadow: '0 0 12px #38bdf8',
        }}
      />
      <div
        className="absolute h-[2px] w-[500px] origin-left bg-gradient-to-r from-sky-200 via-sky-400 to-sky-200"
        style={{
          left: '382px',
          top: '746px',
          transform: 'rotate(-5.5deg)',
          boxShadow: '0 0 14px #38bdf8',
        }}
      />
      <div
        className="absolute h-[2px] w-[440px] origin-left bg-gradient-to-r from-sky-200 via-sky-400 to-sky-400/20"
        style={{
          left: '975px',
          top: '712px',
          transform: 'rotate(8.5deg)',
          boxShadow: '0 0 12px #38bdf8',
        }}
      />

      {/* 2. 纯 CSS 拱形能量飞线簇（零 SVG） */}
      {/* 弧线 A：张华-88分 -> 中央 92 分评分球 */}
      <CssEnergyArc left={195} top={395} width={375} height={260} rotateDeg={-12} color="#38bdf8" thickness={3.5} />
      <CssEnergyArc left={205} top={408} width={365} height={250} rotateDeg={-11} color="#bae6fd" thickness={1.5} dashed />

      {/* 弧线 B：左下全息发射台 -> 92 分球 */}
      <CssEnergyArc left={290} top={455} width={320} height={360} rotateDeg={-48} color="#7dd3fc" thickness={4} />

      {/* 弧线 C（主干弧线）：92 分球 -> 95% 匹配环 -> 高级算法工程师 */}
      <CssEnergyArc left={555} top={375} width={380} height={240} rotateDeg={8} color="#38bdf8" thickness={4} />
      <CssEnergyArc left={560} top={388} width={375} height={235} rotateDeg={9} color="#e0f2fe" thickness={1.5} dashed />

      {/* 弧线 D（高位紫粉跨岗位大拱线）：92 分球 -> 数据科学家 -> 架构师 */}
      <CssEnergyArc left={565} top={230} width={520} height={380} rotateDeg={-5} color="#e879f9" thickness={3.2} />
      <CssEnergyArc left={575} top={244} width={505} height={365} rotateDeg={-5} color="#7dd3fc" thickness={1.5} dashed />

      {/* 弧线 E：架构师 -> 右侧王丽-85分 */}
      <CssEnergyArc left={1020} top={365} width={190} height={220} rotateDeg={52} color="#38bdf8" thickness={3} />

      {/* 3. 沿弧线分布的星光脉冲微粒（独立 SPAN） */}
      {arcParticles.map((pt, i) => (
        <span
          key={i}
          className="absolute rounded-full bg-white"
          style={{
            left: `${pt.x}px`,
            top: `${pt.y}px`,
            width: `${pt.s}px`,
            height: `${pt.s}px`,
            boxShadow: '0 0 10px 2px #38bdf8, 0 0 18px 4px rgba(186,230,253,0.75)',
          }}
        />
      ))}

      {/* 4. 主弧线中央悬浮的「岗位匹配度 95%」纯 CSS 发光双环徽章（向右上微移，与左侧通过筛选绿牌保持清晰呼吸间距） */}
      <div
        className="absolute left-[51.5%] top-[39.5%] flex -translate-x-1/2 -translate-y-1/2 items-center"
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
          className="relative flex h-[84px] w-[84px] items-center justify-center rounded-full border-2 border-teal-200/85 bg-slate-950/90 backdrop-blur-xl"
          style={{
            boxShadow:
              '0 0 32px rgba(45,212,191,0.7), inset 0 0 18px rgba(56,189,248,0.55)',
          }}
        >
          <CssConicDonut
            percent={matchRate}
            sizePx={72}
            thicknessPx={6.5}
            color="#5eead4"
            trackColor="rgba(255,255,255,0.14)"
            label={`${matchRate}%`}
            className="[&_span]:text-base [&_span]:font-extrabold"
          />
        </div>
      </div>
    </div>
  )
}
