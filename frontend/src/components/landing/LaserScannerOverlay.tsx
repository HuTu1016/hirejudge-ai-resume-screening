import { cn } from '@/lib/utils'
import type { CandidateCardModel } from './landing-data'

interface LaserScannerOverlayProps {
  candidate: CandidateCardModel
  /** 第 2 幕扫描进度 0 -> 1 */
  scanProgress: number
  /** 第 3 幕过渡进度 0 -> 1 */
  act3Progress: number
  className?: string
}

/** 纯 CSS 发光斜向引出连接杆（零 SVG） */
function CssCalloutWire({
  widthPx,
  angleDeg,
  dotSide,
}: {
  widthPx: number
  angleDeg: number
  dotSide: 'left' | 'right'
}) {
  return (
    <div
      className="relative flex items-center"
      style={{
        width: `${widthPx}px`,
        transform: `rotate(${angleDeg}deg)`,
        transformOrigin: dotSide === 'left' ? 'left center' : 'right center',
      }}
    >
      {/* 起点光珠 */}
      <span className="h-2 w-2 shrink-0 rounded-full bg-sky-100 shadow-[0_0_8px_#38bdf8]" />
      {/* 发光连接杆 */}
      <div
        className="h-[1.5px] flex-1"
        style={{
          background:
            'linear-gradient(90deg, rgba(224,242,254,0.95) 0%, rgba(56,189,248,0.8) 55%, rgba(224,242,254,0.95) 100%)',
          boxShadow: '0 0 8px rgba(56,189,248,0.7)',
        }}
      />
      {/* 终点光珠 */}
      <span className="h-2 w-2 shrink-0 rounded-full bg-sky-300 shadow-[0_0_8px_#38bdf8]" />
    </div>
  )
}

/** 100% 纯 HTML DIV + CSS 绘制的 AI 激光扫描束、放射火花、底部发散神经流光线与四周引出标签（零 img、零 svg） */
export function LaserScannerOverlay({
  candidate,
  scanProgress,
  act3Progress,
  className,
}: LaserScannerOverlayProps) {
  const beamFadeOut = Math.max(0, 1 - act3Progress * 2.5)
  const beamActive = scanProgress > 0.01 && beamFadeOut > 0.02
  const beamYPercent = Math.min(98.5, Math.max(2, scanProgress * 98.5))

  // 中段（12% ~ 86%）激发出中心蓝色放射星芒神经丝
  const burstOpacity =
    scanProgress > 0.12 && scanProgress < 0.86
      ? Math.sin(((scanProgress - 0.12) / 0.74) * Math.PI)
      : 0

  // 底部发散蓝色神经流光簇（在 40% 处达到最亮峰值，进入第 3 幕渐隐）
  const bottomTendrilsOpacity =
    scanProgress > 0.52
      ? Math.min(1, (scanProgress - 0.52) / 0.25) * Math.max(0, 1 - act3Progress * 1.65)
      : 0

  const showLeftTop = scanProgress >= 0.32
  const showLeftBottom = scanProgress >= 0.64
  const rightFade = Math.max(0, 1 - act3Progress * 2.2)
  const showRightTop = scanProgress >= 0.26 && rightFade > 0.02
  const showRightMid = scanProgress >= 0.48 && rightFade > 0.02
  const showRightBottom = scanProgress >= 0.7 && rightFade > 0.02

  // 18 根底部发散蓝色光线角度与长度（纯 CSS 旋转 DIV）
  const bottomRays = [
    { angle: 66, len: 148, xOff: -72 },
    { angle: 58, len: 158, xOff: -64 },
    { angle: 50, len: 162, xOff: -55 },
    { angle: 42, len: 160, xOff: -46 },
    { angle: 34, len: 154, xOff: -37 },
    { angle: 26, len: 148, xOff: -28 },
    { angle: 18, len: 142, xOff: -19 },
    { angle: 10, len: 138, xOff: -10 },
    { angle: 3, len: 135, xOff: -3 },
    { angle: -3, len: 135, xOff: 3 },
    { angle: -10, len: 138, xOff: 10 },
    { angle: -18, len: 142, xOff: 19 },
    { angle: -26, len: 148, xOff: 28 },
    { angle: -34, len: 154, xOff: 37 },
    { angle: -42, len: 160, xOff: 46 },
    { angle: -50, len: 162, xOff: 55 },
    { angle: -58, len: 158, xOff: 64 },
    { angle: -66, len: 148, xOff: 72 },
  ]

  // 12 根扫描中心放射火花线（纯 CSS 旋转 DIV）
  const burstRays = [
    { deg: -155, len: 130 },
    { deg: -130, len: 118 },
    { deg: -105, len: 105 },
    { deg: -72, len: 112 },
    { deg: -42, len: 126 },
    { deg: -16, len: 132 },
    { deg: 14, len: 128 },
    { deg: 40, len: 122 },
    { deg: 70, len: 110 },
    { deg: 108, len: 108 },
    { deg: 136, len: 120 },
    { deg: 162, len: 134 },
  ]

  return (
    <div
      aria-hidden="true"
      className={cn('pointer-events-none absolute inset-0 select-none', className)}
      style={{ transformStyle: 'preserve-3d' }}
    >
      {/* 1. 横向穿透激光束（扫描到底部时化作卡片底沿高能电光蓝弧光） */}
      {beamActive && (
        <div
          className="absolute -left-3 -right-3 z-30"
          style={{
            top: `${beamYPercent}%`,
            opacity: beamFadeOut,
            transform: 'translateY(-50%) translateZ(24px)',
          }}
        >
          <div
            className="h-10 w-full blur-md"
            style={{
              background:
                'linear-gradient(90deg, rgba(56,189,248,0.85) 0%, rgba(168,85,247,0.92) 52%, rgba(56,189,248,0.85) 100%)',
            }}
          />
          <div
            className="absolute inset-x-0 top-1/2 h-[4px] -translate-y-1/2 rounded-full"
            style={{
              background:
                'linear-gradient(90deg, #38bdf8 0%, #ffffff 30%, #e0f2fe 65%, #a855f7 100%)',
              boxShadow:
                '0 0 20px 5px rgba(56,189,248,0.98), 0 0 42px 10px rgba(14,165,233,0.85)',
            }}
          />
          <div
            className="absolute left-1/2 top-1/2 h-14 w-24 -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{
              background:
                'radial-gradient(ellipse, rgba(255,255,255,1) 0%, rgba(56,189,248,0.85) 40%, rgba(168,85,247,0) 75%)',
            }}
          />
        </div>
      )}

      {/* 2. 卡片中部激光激发的 12 条纯 CSS 放射粒子光丝 */}
      {burstOpacity > 0.02 && (
        <div
          className="absolute left-1/2 z-20"
          style={{
            top: `${beamYPercent}%`,
            opacity: burstOpacity,
          }}
        >
          {burstRays.map((ray, i) => (
            <div
              key={i}
              className="absolute left-0 top-0 flex origin-left items-center"
              style={{
                width: `${ray.len}px`,
                transform: `rotate(${ray.deg}deg)`,
              }}
            >
              <div
                className="h-[1.5px] flex-1"
                style={{
                  background:
                    'linear-gradient(90deg, rgba(255,255,255,0.95) 0%, rgba(56,189,248,0.75) 55%, rgba(56,189,248,0.15) 100%)',
                }}
              />
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-sky-100 shadow-[0_0_8px_#38bdf8]" />
            </div>
          ))}
        </div>
      )}

      {/* 3. 卡片底部向地面绽放的 18 条纯 CSS 蓝色发散神经流光线 */}
      {bottomTendrilsOpacity > 0.02 && (
        <div
          className="absolute -bottom-32 left-1/2 z-10 h-36 w-[440px] -translate-x-1/2"
          style={{ opacity: bottomTendrilsOpacity }}
        >
          {/* 卡片下沿电光蓝高光底座光晕 */}
          <div
            className="mx-auto h-6 w-[76%] rounded-full blur-md"
            style={{
              background:
                'linear-gradient(90deg, rgba(56,189,248,0) 0%, rgba(186,230,253,0.98) 50%, rgba(56,189,248,0) 100%)',
            }}
          />
          {/* 18 条以底边中心点为原点的纯 DIV 辐射光线 + 末端发光圆点 */}
          <div className="relative mx-auto -mt-2 h-full w-full">
            {bottomRays.map((ray, idx) => (
              <div
                key={idx}
                className="absolute top-0 flex origin-top flex-col items-center"
                style={{
                  left: `calc(50% + ${ray.xOff}px)`,
                  height: `${ray.len}px`,
                  transform: `rotate(${ray.angle}deg)`,
                }}
              >
                <div
                  className="w-[1.5px] flex-1"
                  style={{
                    background:
                      'linear-gradient(180deg, rgba(255,255,255,0.98) 0%, rgba(125,211,252,0.85) 38%, rgba(14,165,233,0.4) 85%, rgba(2,132,199,0.05) 100%)',
                  }}
                />
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-sky-100 shadow-[0_0_8px_#38bdf8]" />
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 4. 四周纯 CSS 发光杆引出的 5 个结构化磨砂标签 */}
      {/* 左上标签：工作经验：5年 */}
      <div
        className={cn(
          'absolute -left-[190px] top-[31%] z-30 flex items-center transition-all duration-500 max-lg:-left-[140px]',
          showLeftTop ? 'translate-x-0 opacity-100' : 'translate-x-4 opacity-0'
        )}
      >
        <div className="rounded-xl border border-sky-200/70 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.leftTop}
        </div>
        <div className="-ml-0.5">
          <CssCalloutWire widthPx={74} angleDeg={22} dotSide="left" />
        </div>
      </div>

      {/* 左下标签：学历背景：硕士 */}
      <div
        className={cn(
          'absolute -left-[186px] top-[72%] z-30 flex items-center transition-all duration-500 max-lg:-left-[136px]',
          showLeftBottom ? 'translate-x-0 opacity-100' : 'translate-x-4 opacity-0'
        )}
      >
        <div className="rounded-xl border border-sky-200/70 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.leftBottom}
        </div>
        <div className="-ml-0.5">
          <CssCalloutWire widthPx={72} angleDeg={-24} dotSide="left" />
        </div>
      </div>

      {/* 右上标签：技能领域：AI/算法 */}
      <div
        className={cn(
          'absolute -right-[200px] top-[20%] z-30 flex items-center transition-all duration-500',
          showRightTop ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightTop ? rightFade : 0 }}
      >
        <div className="-mr-0.5">
          <CssCalloutWire widthPx={78} angleDeg={-28} dotSide="right" />
        </div>
        <div className="rounded-xl border border-sky-200/70 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightTop}
        </div>
      </div>

      {/* 右中标签：核心栈：Python/深度学习 */}
      <div
        className={cn(
          'absolute -right-[220px] top-[48%] z-30 flex items-center transition-all duration-500',
          showRightMid ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightMid ? rightFade : 0 }}
      >
        <div className="-mr-0.5">
          <CssCalloutWire widthPx={76} angleDeg={-4} dotSide="right" />
        </div>
        <div className="rounded-xl border border-sky-200/70 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightMiddle}
        </div>
      </div>

      {/* 右下标签：学历背景：硕士 */}
      <div
        className={cn(
          'absolute -right-[190px] top-[70%] z-30 flex items-center transition-all duration-500',
          showRightBottom ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightBottom ? rightFade : 0 }}
      >
        <div className="-mr-0.5">
          <CssCalloutWire widthPx={74} angleDeg={24} dotSide="right" />
        </div>
        <div className="rounded-xl border border-sky-200/70 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightBottom}
        </div>
      </div>
    </div>
  )
}
