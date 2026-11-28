import * as React from 'react'
import {
  rangeProgress,
  type CandidateCardModel,
} from './landing-data'
import {
  AmbientGlassCard,
  ConstellationCandidateCard,
  ForegroundTranslucentCard,
  MainResumeGlassCard,
} from './FrostedResumeCard'
import { LaserScannerOverlay } from './LaserScannerOverlay'
import { ScoreGaugeCard } from './ScoreGaugeCard'
import {
  ConstellationArcsOverlay,
  LeftForegroundEmitterPedestal,
  MainJobPedestal,
  SecondaryJobPedestal,
} from './JobPedestalAndArcs'

interface Stage3DViewportProps {
  /** 总体滚动进度 0 -> 1 */
  progress: number
  /** 当前选中的主候选人 */
  activeCandidate: CandidateCardModel
  /** 切换候选人回调 */
  onSelectCandidate: (id: string) => void
  /** 是否开启 AES-GCM 盲评脱敏态 */
  blindMode: boolean
  onToggleBlindMode: () => void
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t
}

function smooth(t: number): number {
  const c = Math.min(1, Math.max(0, t))
  return c * c * (3 - 2 * c)
}

/**
 * 100% 纯代码程序化 3D 演播室舞台容器（零 img、零 canvas、零 svg）
 * 修复说明：
 * 1. 所有远景背景卡强制 translateZ(-160px)，主简历卡 translateZ(35px)，评分球 translateZ(85px)，彻底杜绝 3D 深度穿模；
 * 2. stageScale 上限锁为 1.0，第 4/5 幕顶部节点整体下移至安全区，彻底避免顶部导航栏截断；
 * 3. 右侧「高级算法工程师」底座入场提前到 46%~58%，确保第 3 幕 60% 起即呈现 100% 满亮度完全体。
 */
export function Stage3DViewport({
  progress,
  activeCandidate,
  onSelectCandidate,
  blindMode,
  onToggleBlindMode,
}: Stage3DViewportProps) {
  const containerRef = React.useRef<HTMLDivElement>(null)
  const [stageScale, setStageScale] = React.useState(1)

  React.useEffect(() => {
    const updateScale = () => {
      const w = window.innerWidth
      const h = window.innerHeight
      // 严禁超过 1.0 裁切四周，窄屏等比缩放完整呈现全部节点
      const nextScale = Math.min(1.0, Math.min(w / 1440, h / 900))
      setStageScale(Math.max(0.42, nextScale))
    }
    updateScale()
    window.addEventListener('resize', updateScale)
    return () => window.removeEventListener('resize', updateScale)
  }, [])

  // 五幕分阶段进度
  const p1 = smooth(rangeProgress(progress, 0, 0.15))
  const p2 = rangeProgress(progress, 0.15, 0.4)
  const p3 = smooth(rangeProgress(progress, 0.4, 0.65))
  const p3Pedestal = smooth(rangeProgress(progress, 0.46, 0.58))
  const p4 = smooth(rangeProgress(progress, 0.65, 0.86))
  const p5 = smooth(rangeProgress(progress, 0.88, 1.0))

  // 主简历卡 3D 坐标与姿态（第 4-5 幕左移至 265px，彻底与右侧评分球及「通过筛选」徽标拉开安全净距）
  const mainCardX =
    progress < 0.4
      ? lerp(495, 515, p1)
      : progress < 0.65
        ? lerp(515, 255, p3)
        : lerp(255, 265, p4)

  const mainCardY =
    progress < 0.4
      ? lerp(165, 152, p1)
      : progress < 0.65
        ? lerp(152, 156, p3)
        : lerp(156, 290, p4)

  const mainCardScale =
    progress < 0.4
      ? lerp(0.94, 1.0, p1)
      : progress < 0.65
        ? lerp(1.0, 0.92, p3)
        : lerp(0.92, 0.56, p4) * lerp(1, 0.97, p5)

  const mainCardRotateY =
    progress < 0.4
      ? lerp(-14, -9, p1)
      : progress < 0.65
        ? lerp(-9, -5, p3)
        : lerp(-5, 3, p4)

  // 左下前景半透明方卡
  const fgCardOpacity = Math.max(0, 1 - rangeProgress(progress, 0.24, 0.36))
  const fgCardX = lerp(335, 245, rangeProgress(progress, 0, 0.36))

  // 第 3-5 幕 92 分评分球坐标与缩放（第 4-5 幕右移至 515px，与主简历卡右上角「脱敏」按钮零重叠）
  const gaugeOpacity = smooth(rangeProgress(progress, 0.41, 0.49))
  const gaugeX = lerp(565, 515, p4)
  const gaugeY = lerp(150, 290, p4)
  const gaugeScale = lerp(0.98, 0.6, p4) * lerp(1, 0.97, p5)
  const gaugeFillProgress = rangeProgress(progress, 0.43, 0.6)

  // 右侧「高级算法工程师」全息岗位底座
  const act1RightEdgePreviewOpacity = Math.max(0, 1 - rangeProgress(progress, 0.02, 0.14))
  const pedestalOpacity = p3Pedestal
  const pedestalX = lerp(1240, 1020, p3Pedestal) + (855 - 1020) * p4
  const pedestalY = lerp(360, 340, p4)
  const pedestalScale = lerp(0.94, 0.88, p4) * lerp(1, 0.97, p5)

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden bg-[#080a0f]"
      style={{ perspective: '1400px' }}
    >
      {/* ==================== 1. 演播室深空环境层（暖光顶灯 + 地面反射 + 悬浮光尘） ==================== */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0">
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(ellipse 68% 55% at 52% 46%, rgba(14,116,144,0.16) 0%, rgba(15,23,42,0.35) 48%, rgba(5,7,11,0.96) 100%)',
          }}
        />

        {/* 天花板 4 盏暖白演播室射灯 */}
        {[
          { left: '16%', top: '8%', size: 22 },
          { left: '36%', top: '10%', size: 20 },
          { left: '58%', top: '13%', size: 18 },
          { left: '84%', top: '8%', size: 24 },
        ].map((lamp, idx) => (
          <div
            key={idx}
            className="absolute rounded-full"
            style={{
              left: lamp.left,
              top: lamp.top,
              width: lamp.size,
              height: lamp.size * 0.72,
              background: 'radial-gradient(circle, #fffbeb 0%, #fde68a 55%, rgba(251,191,36,0) 100%)',
              boxShadow: '0 0 28px 8px rgba(251,191,36,0.35)',
            }}
          />
        ))}

        {/* 底部 27% 演播室反射地面 */}
        <div
          className="absolute inset-x-0 bottom-0 h-[28%]"
          style={{
            background:
              'linear-gradient(180deg, rgba(10,14,22,0) 0%, rgba(18,24,36,0.78) 24%, rgba(22,30,44,0.92) 65%, rgba(10,14,20,0.98) 100%)',
          }}
        >
          <div className="h-px w-full bg-gradient-to-r from-transparent via-slate-500/30 to-transparent" />
          <div
            className="mx-auto mt-4 h-32 w-[75%] rounded-full blur-3xl"
            style={{
              background:
                'radial-gradient(ellipse at center, rgba(56,189,248,0.24) 0%, rgba(14,165,233,0.08) 55%, transparent 80%)',
            }}
          />
        </div>

        {/* 悬浮光尘粒子 */}
        {[
          { l: '12%', t: '22%', s: 4, c: 'bg-white/40' },
          { l: '24%', t: '16%', s: 3, c: 'bg-sky-300/50' },
          { l: '45%', t: '19%', s: 5, c: 'bg-white/35' },
          { l: '67%', t: '17%', s: 4, c: 'bg-sky-200/45' },
          { l: '78%', t: '28%', s: 6, c: 'bg-white/25' },
          { l: '88%', t: '22%', s: 3.5, c: 'bg-sky-300/50' },
          { l: '19%', t: '68%', s: 4.5, c: 'bg-sky-400/60' },
          { l: '63%', t: '72%', s: 5, c: 'bg-sky-300/65' },
          { l: '74%', t: '78%', s: 6, c: 'bg-white/75' },
          { l: '83%', t: '69%', s: 4, c: 'bg-sky-400/65' },
        ].map((dot, i) => (
          <span
            key={i}
            className={`absolute rounded-full ${dot.c}`}
            style={{
              left: dot.l,
              top: dot.t,
              width: dot.s,
              height: dot.s,
              boxShadow: '0 0 8px rgba(186,230,253,0.6)',
            }}
          />
        ))}
      </div>

      {/* ==================== 2. 1440 x 900 自适应缩放 3D 舞台层 ==================== */}
      <div
        className="absolute left-1/2 top-1/2 h-[900px] w-[1440px] origin-center"
        style={{
          transform: `translate(-50%, -50%) scale(${stageScale})`,
          transformStyle: 'preserve-3d',
        }}
      >
        {/* ---------- A. 第 1–3 幕远景虚化背景卡片簇（显式负 Z 轴 translateZ(-160px) 彻底避免穿模遮挡主卡） ---------- */}
        <div
          className="pointer-events-none absolute inset-0 transition-opacity duration-500"
          style={{
            opacity: Math.max(0, 1 - p4 * 1.4),
            transform: 'translateZ(-160px)',
          }}
        >
          <AmbientGlassCard
            kind="logo-tile"
            className="absolute left-[45px] top-[170px] opacity-60 blur-[0.5px]"
          />
          {/* 左后方虚化简历副卡：左移避开主卡和左侧引出标签，在第 3 幕平滑淡出绝不重叠 */}
          <AmbientGlassCard
            kind="blurred-resume"
            className="absolute left-[135px] top-[235px] scale-95 blur-[1.5px] transition-opacity duration-500"
          />
          <AmbientGlassCard
            kind="area-chart"
            className="absolute right-[215px] top-[255px] scale-100 opacity-70 blur-[1px]"
          />
          {act1RightEdgePreviewOpacity > 0.01 && (
            <div
              className="absolute -right-[70px] top-[340px]"
              style={{ opacity: act1RightEdgePreviewOpacity }}
            >
              <MainJobPedestal title="高级算法" />
            </div>
          )}
        </div>

        {/* ---------- B. 第 4–5 幕全景星图四周环绕卡片、次级岗位底座与纯 CSS 发光弧线（全部落在顶部导航栏下方安全区） ---------- */}
        {p4 > 0.01 && (
          <div
            className="absolute inset-0"
            style={{
              opacity: p4,
              transform: `scale(${lerp(1.06, 1, p4) * lerp(1, 0.97, p5)})`,
              transformStyle: 'preserve-3d',
            }}
          >
            {/* 左上远景：安全下移至 top 185~220px，绝不被顶部导航截断 */}
            <AmbientGlassCard
              kind="blurred-resume"
              className="pointer-events-none absolute left-[145px] top-[220px] scale-[0.76] opacity-80"
            />
            <AmbientGlassCard
              kind="area-chart"
              className="pointer-events-none absolute left-[320px] top-[190px] scale-[0.74] opacity-80"
            />
            <AmbientGlassCard
              kind="dual-ring"
              className="pointer-events-none absolute left-[490px] top-[185px] scale-[0.8] opacity-85"
            />

            {/* 右上远景：安全下移至 top 175px */}
            <AmbientGlassCard
              kind="area-chart"
              className="pointer-events-none absolute right-[100px] top-[175px] scale-95 opacity-90"
            />
            <AmbientGlassCard
              kind="blurred-resume"
              className="pointer-events-none absolute right-[80px] top-[360px] scale-[0.8] opacity-75"
            />

            {/* 中上方次级岗位底座：「数据科学家」(top 205px) 与「架构师」(top 295px)，完整露出不截断 */}
            <SecondaryJobPedestal
              title="数据科学家"
              kind="scientist"
              className="pointer-events-none absolute left-[765px] top-[205px]"
            />
            <SecondaryJobPedestal
              title="架构师"
              kind="architect"
              className="pointer-events-none absolute left-[1015px] top-[295px]"
            />

            {/* 左下前景：全息柱状能量发射台 */}
            <LeftForegroundEmitterPedestal className="absolute left-[248px] top-[615px]" />

            {/* 左侧近景可点击候选人卡：「张华 - 88分」 */}
            <ConstellationCandidateCard
              name="张华"
              score={88}
              variant="donut"
              blindMode={blindMode}
              blindCode="CANDIDATE_B02"
              active={activeCandidate.id === 'zhanghua'}
              onClick={() => onSelectCandidate('zhanghua')}
              className="absolute left-[106px] top-[425px] z-30"
            />

            {/* 右侧近景可点击候选人卡：「王丽 - 85分」 */}
            <ConstellationCandidateCard
              name="王丽"
              score={85}
              variant="area"
              blindMode={blindMode}
              blindCode="CANDIDATE_C03"
              active={activeCandidate.id === 'wangli'}
              onClick={() => onSelectCandidate('wangli')}
              className="absolute right-[115px] top-[460px] z-30"
            />

            {/* 跨节点纯 CSS 发光拱形弧线 + 「岗位匹配度 95%」纯 CSS 圆环徽章 */}
            <ConstellationArcsOverlay
              matchRate={activeCandidate.matchRate}
              opacity={p4}
              className="z-20"
            />
          </div>
        )}

        {/* ---------- C. 核心主简历卡（「李明 - 资深软件工程师」） + 激光扫描与引出标签（正 Z 轴 35px 绝不被背景卡遮挡） ---------- */}
        <div
          onClick={() => onSelectCandidate('liming')}
          className="absolute z-20 cursor-pointer transition-transform duration-150 ease-out"
          style={{
            left: `${mainCardX}px`,
            top: `${mainCardY}px`,
            transform: `translateZ(35px) scale(${mainCardScale}) rotateY(${mainCardRotateY}deg) rotateX(3deg)`,
            transformStyle: 'preserve-3d',
          }}
        >
          <MainResumeGlassCard
            candidate={activeCandidate}
            scanProgress={p2}
            blindMode={blindMode}
            onToggleBlindMode={onToggleBlindMode}
          />
          <LaserScannerOverlay
            candidate={activeCandidate}
            scanProgress={p2}
            act3Progress={p3}
          />
        </div>

        {/* ---------- D. 第 1–2 幕左下前侧叠加的高透磨砂玻璃方卡 ---------- */}
        {fgCardOpacity > 0.01 && (
          <div
            className="absolute top-[470px] z-30"
            style={{
              left: `${fgCardX}px`,
              opacity: fgCardOpacity,
              transform: 'translateZ(70px) rotateY(-12deg)',
            }}
          >
            <ForegroundTranslucentCard />
          </div>
        )}

        {/* ---------- E. 第 3–5 幕 3D 星环综合评分球（正 Z 轴 85px 悬浮于主卡前侧） ---------- */}
        {gaugeOpacity > 0.01 && (
          <div
            className="absolute z-30"
            style={{
              left: `${gaugeX}px`,
              top: `${gaugeY}px`,
              opacity: gaugeOpacity,
              transform: `translateZ(85px) scale(${gaugeScale}) rotateY(-5deg)`,
              transformStyle: 'preserve-3d',
            }}
          >
            <ScoreGaugeCard
              candidate={activeCandidate}
              gaugeProgress={gaugeFillProgress}
              showLaserPointer={progress >= 0.56 && progress < 0.72}
            />
          </div>
        )}

        {/* ---------- F. 第 3–5 幕右侧「高级算法工程师」3D 全息岗位底座 ---------- */}
        {pedestalOpacity > 0.01 && (
          <div
            className="absolute z-25"
            style={{
              left: `${pedestalX}px`,
              top: `${pedestalY}px`,
              opacity: pedestalOpacity,
              transform: `translateZ(40px) scale(${pedestalScale}) rotateY(-8deg)`,
              transformStyle: 'preserve-3d',
            }}
          >
            <MainJobPedestal
              title="高级算法工程师"
              tiltedIcon={progress < 0.7}
            />
          </div>
        )}
      </div>
    </div>
  )
}
