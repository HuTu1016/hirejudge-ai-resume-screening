import * as React from 'react'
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

/**
 * AI 蓝紫激光扫描光束 + 放射粒子神经束 + 底部密集发散流光根系 + 四周折线引出磨砂标签
 * 修复说明：
 * 1. 当 scanProgress 达到 1.0（40% 关键帧）时，激光束保留在卡片底沿化作高强度电光蓝托底能量带（进入第 3 幕才随 act3Progress 淡出）；
 * 2. 底部发散神经流光线加密为双层 21 条曲线 + 散落发光微粒，1:1 还原 act2_end_40pct_f0096.png。
 */
export function LaserScannerOverlay({
  candidate,
  scanProgress,
  act3Progress,
  className,
}: LaserScannerOverlayProps) {
  const beamFadeOut = Math.max(0, 1 - act3Progress * 2.5)
  const beamActive = scanProgress > 0.01 && beamFadeOut > 0.02
  const beamYPercent = Math.min(98.5, Math.max(2, scanProgress * 98.5))

  // 中段（14% ~ 85%）激发出中心蓝色放射星芒神经丝（复刻 25% F0061）
  const burstOpacity =
    scanProgress > 0.12 && scanProgress < 0.86
      ? Math.sin(((scanProgress - 0.12) / 0.74) * Math.PI)
      : 0

  // 底部发散蓝色神经流光簇（scanProgress > 0.55 时在卡片底部绽放，在 40% 处达到最亮峰值，进入第 3 幕后随 act3Progress 渐隐）
  const bottomTendrilsOpacity =
    scanProgress > 0.55
      ? Math.min(1, (scanProgress - 0.55) / 0.25) * Math.max(0, 1 - act3Progress * 1.65)
      : 0

  // 左侧两个标签在 scanProgress 达到对应高度后弹出，并在第 2、3、4、5 幕一直保留
  const showLeftTop = scanProgress >= 0.32
  const showLeftBottom = scanProgress >= 0.64

  // 右侧三个标签在 scanProgress 达到高度后弹出，在第 3 幕右侧评分球展开时平滑让位
  const rightFade = Math.max(0, 1 - act3Progress * 2.2)
  const showRightTop = scanProgress >= 0.26 && rightFade > 0.02
  const showRightMid = scanProgress >= 0.48 && rightFade > 0.02
  const showRightBottom = scanProgress >= 0.7 && rightFade > 0.02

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
                'linear-gradient(90deg, rgba(56,189,248,0.85) 0%, rgba(168,85,247,0.9) 52%, rgba(56,189,248,0.85) 100%)',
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
            className="absolute left-[50%] top-1/2 h-14 w-24 -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{
              background:
                'radial-gradient(ellipse, rgba(255,255,255,1) 0%, rgba(56,189,248,0.85) 40%, rgba(168,85,247,0) 75%)',
            }}
          />
        </div>
      )}

      {/* 2. 卡片中部激光激发的放射状蓝色粒子神经网 */}
      {burstOpacity > 0.02 && (
        <svg
          viewBox="0 0 368 460"
          className="absolute inset-0 z-20 h-full w-full overflow-visible"
          style={{ opacity: burstOpacity }}
        >
          <g
            transform={`translate(190, ${(beamYPercent / 100) * 440})`}
            stroke="#7dd3fc"
            strokeWidth="1.25"
            fill="none"
          >
            {[
              'M0 0 C-40 -35, -85 -70, -130 -95',
              'M0 0 C-50 -15, -95 -30, -145 -40',
              'M0 0 C-45 20, -95 45, -140 75',
              'M0 0 C-25 45, -55 95, -85 135',
              'M0 0 C35 -40, 75 -85, 115 -115',
              'M0 0 C45 -10, 95 -20, 138 -25',
              'M0 0 C40 25, 85 55, 130 88',
              'M0 0 C20 50, 45 95, 70 140',
              'M0 0 C-10 -50, -22 -95, -35 -135',
              'M0 0 C12 50, 25 100, 35 145',
            ].map((d, i) => (
              <path key={i} d={d} strokeOpacity="0.78" strokeDasharray="4 3" />
            ))}
            {[
              [-130, -95],
              [-145, -40],
              [-140, 75],
              [-85, 135],
              [115, -115],
              [138, -25],
              [130, 88],
              [70, 140],
              [-65, -52],
              [72, -58],
              [-75, 38],
              [68, 44],
            ].map(([cx, cy], idx) => (
              <circle key={idx} cx={cx} cy={cy} r="2.8" fill="#e0f2fe" stroke="#38bdf8" strokeWidth="1" />
            ))}
          </g>
        </svg>
      )}

      {/* 3. 卡片底部向地面绽放的密集蓝色弧形神经网格流光簇（1:1 复刻 33% F0080 与 40% F0096） */}
      {bottomTendrilsOpacity > 0.02 && (
        <div
          className="absolute -bottom-28 -left-28 -right-28 z-10 h-44"
          style={{ opacity: bottomTendrilsOpacity }}
        >
          {/* 卡片下沿电光蓝高光底座光晕 */}
          <div
            className="mx-auto h-7 w-[82%] rounded-full blur-md"
            style={{
              background:
                'linear-gradient(90deg, rgba(56,189,248,0) 0%, rgba(186,230,253,0.98) 50%, rgba(56,189,248,0) 100%)',
            }}
          />
          <svg viewBox="0 0 600 170" className="-mt-4 h-full w-full overflow-visible">
            <defs>
              <linearGradient id="tendrilGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#ffffff" stopOpacity="1" />
                <stop offset="35%" stopColor="#7dd3fc" stopOpacity="0.9" />
                <stop offset="80%" stopColor="#0ea5e9" stopOpacity="0.55" />
                <stop offset="100%" stopColor="#0284c7" stopOpacity="0.1" />
              </linearGradient>
            </defs>
            {[
              { d: 'M250 10 C190 25, 110 55, 45 78', ex: 45, ey: 78 },
              { d: 'M255 10 C200 35, 130 70, 72 98', ex: 72, ey: 98 },
              { d: 'M260 10 C210 45, 150 85, 102 115', ex: 102, ey: 115 },
              { d: 'M266 10 C225 55, 175 98, 136 128', ex: 136, ey: 128 },
              { d: 'M272 10 C240 62, 200 108, 170 138', ex: 170, ey: 138 },
              { d: 'M278 10 C255 68, 225 115, 204 146', ex: 204, ey: 146 },
              { d: 'M284 10 C268 72, 248 122, 236 152', ex: 236, ey: 152 },
              { d: 'M290 10 C280 75, 270 125, 265 156', ex: 265, ey: 156 },
              { d: 'M296 10 C294 76, 292 126, 290 158', ex: 290, ey: 158 },
              { d: 'M302 10 C306 76, 310 126, 315 158', ex: 315, ey: 158 },
              { d: 'M308 10 C318 75, 330 125, 342 156', ex: 342, ey: 156 },
              { d: 'M314 10 C330 72, 352 122, 370 152', ex: 370, ey: 152 },
              { d: 'M320 10 C345 68, 375 115, 400 146', ex: 400, ey: 146 },
              { d: 'M326 10 C360 62, 400 108, 432 138', ex: 432, ey: 138 },
              { d: 'M332 10 C375 55, 425 98, 466 128', ex: 466, ey: 128 },
              { d: 'M338 10 C390 45, 450 85, 500 115', ex: 500, ey: 115 },
              { d: 'M344 10 C405 35, 475 70, 530 98', ex: 530, ey: 98 },
              { d: 'M350 10 C415 25, 495 55, 558 78', ex: 558, ey: 78 },
            ].map((item, idx) => (
              <g key={idx}>
                <path d={item.d} fill="none" stroke="url(#tendrilGrad)" strokeWidth="1.5" />
                <circle cx={item.ex} cy={item.ey} r="2.6" fill="#e0f2fe" stroke="#38bdf8" strokeWidth="0.8" />
              </g>
            ))}
          </svg>
        </div>
      )}

      {/* 4. 四周 SVG 折线引出结构化磨砂标签 */}
      {/* 左上标签：工作经验：5年 */}
      <div
        className={cn(
          'absolute -left-[185px] top-[31%] z-30 flex items-center transition-all duration-500 max-lg:-left-[135px]',
          showLeftTop ? 'translate-x-0 opacity-100' : 'translate-x-4 opacity-0'
        )}
      >
        <div className="rounded-xl border border-sky-200/65 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.leftTop}
        </div>
        <svg viewBox="0 0 70 48" className="-ml-1 h-12 w-16 overflow-visible">
          <circle cx="4" cy="14" r="3" fill="#e0f2fe" />
          <path d="M4 14 L68 42" stroke="rgba(224,242,254,0.9)" strokeWidth="1.5" fill="none" />
          <path d="M4 18 L68 46" stroke="rgba(56,189,248,0.6)" strokeWidth="1" fill="none" />
          <circle cx="68" cy="42" r="2.5" fill="#38bdf8" />
        </svg>
      </div>

      {/* 左下标签：学历背景：硕士 */}
      <div
        className={cn(
          'absolute -left-[180px] top-[72%] z-30 flex items-center transition-all duration-500 max-lg:-left-[130px]',
          showLeftBottom ? 'translate-x-0 opacity-100' : 'translate-x-4 opacity-0'
        )}
      >
        <div className="rounded-xl border border-sky-200/65 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.leftBottom}
        </div>
        <svg viewBox="0 0 68 54" className="-ml-1 h-12 w-16 overflow-visible">
          <circle cx="4" cy="34" r="3" fill="#e0f2fe" />
          <path d="M4 34 L64 4" stroke="rgba(224,242,254,0.9)" strokeWidth="1.5" fill="none" />
          <circle cx="64" cy="4" r="2.5" fill="#38bdf8" />
        </svg>
      </div>

      {/* 右上标签：技能领域：AI/算法 */}
      <div
        className={cn(
          'absolute -right-[195px] top-[19%] z-30 flex items-center transition-all duration-500',
          showRightTop ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightTop ? rightFade : 0 }}
      >
        <svg viewBox="0 0 76 64" className="-mr-1 h-14 w-[72px] overflow-visible">
          <circle cx="4" cy="58" r="2.5" fill="#38bdf8" />
          <path d="M4 58 L72 16" stroke="rgba(224,242,254,0.9)" strokeWidth="1.5" fill="none" />
          <circle cx="72" cy="16" r="3" fill="#e0f2fe" />
        </svg>
        <div className="rounded-xl border border-sky-200/65 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightTop}
        </div>
      </div>

      {/* 右中标签：核心栈：Python/深度学习 */}
      <div
        className={cn(
          'absolute -right-[215px] top-[48%] z-30 flex items-center transition-all duration-500',
          showRightMid ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightMid ? rightFade : 0 }}
      >
        <svg viewBox="0 0 76 28" className="-mr-1 h-7 w-[72px] overflow-visible">
          <circle cx="2" cy="18" r="2.5" fill="#38bdf8" />
          <path d="M2 18 L72 12" stroke="rgba(224,242,254,0.9)" strokeWidth="1.5" fill="none" />
          <circle cx="72" cy="12" r="3" fill="#e0f2fe" />
        </svg>
        <div className="rounded-xl border border-sky-200/65 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightMiddle}
        </div>
      </div>

      {/* 右下标签：学历背景：硕士 */}
      <div
        className={cn(
          'absolute -right-[185px] top-[70%] z-30 flex items-center transition-all duration-500',
          showRightBottom ? 'translate-x-0' : '-translate-x-4 opacity-0'
        )}
        style={{ opacity: showRightBottom ? rightFade : 0 }}
      >
        <svg viewBox="0 0 74 52" className="-mr-1 h-12 w-[72px] overflow-visible">
          <circle cx="2" cy="6" r="2.5" fill="#38bdf8" />
          <path d="M2 6 L70 38" stroke="rgba(224,242,254,0.9)" strokeWidth="1.5" fill="none" />
          <circle cx="70" cy="38" r="3" fill="#e0f2fe" />
        </svg>
        <div className="rounded-xl border border-sky-200/65 bg-slate-900/85 px-3.5 py-2 text-xs font-bold tracking-wide text-white shadow-[0_0_22px_rgba(56,189,248,0.35)] backdrop-blur-xl sm:text-[13px]">
          {candidate.calloutTags.rightBottom}
        </div>
      </div>
    </div>
  )
}
