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

/** 线性插值 */
function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t
}

/** 平滑缓动 smoothstep */
function smooth(t: number): number {
  const c = Math.min(1, Math.max(0, t))
  return c * c * (3 - 2 * c)
}

/**
 * 100% 纯代码程序化 3D 演播室舞台容器（1440 x 900 虚拟 3D 坐标系自适应缩放）
 * 零外部图片引用，通过 CSS 3D transform + SVG 动态路径完整还原五幕镜头运镜。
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

  // 根据视口尺寸自适应缩放 1440x900 3D 舞台，保证所有 SVG 飞线与 3D 卡片在任意屏幕上 100% 精确对齐
  React.useEffect(() => {
    const updateScale = () => {
      const w = window.innerWidth
      const h = window.innerHeight
      const scaleW = w / 1440
      const scaleH = h / 900
      // 桌面端保持饱满覆盖，窄屏按宽度留出安全边距
      const nextScale = w < 960 ? Math.max(0.46, scaleW * 1.05) : Math.min(1.18, Math.max(scaleW, scaleH * 0.92))
      setStageScale(nextScale)
    }
    updateScale()
    window.addEventListener('resize', updateScale)
    return () => window.removeEventListener('resize', updateScale)
  }, [])

  // 五幕分阶段平滑进度 (0 -> 1)
  const p1 = smooth(rangeProgress(progress, 0, 0.15)) // 第1幕：推进
  const p2 = rangeProgress(progress, 0.15, 0.4) // 第2幕：激光扫描（线性保证匀速扫过卡片）
  const p3 = smooth(rangeProgress(progress, 0.4, 0.65)) // 第3幕：评分球展开 + 岗位底座入场
  const p3Pedestal = smooth(rangeProgress(progress, 0.56, 0.66)) // 60%~65% 右侧高级算法工程师底座滑入
  const p4 = smooth(rangeProgress(progress, 0.65, 0.86)) // 第4幕：拉开为全景星图矩阵
  const p5 = smooth(rangeProgress(progress, 0.88, 1.0)) // 第5幕：全景定格微呼吸

  // 主简历卡 3D 坐标与姿态插值：
  // Act 1-2：居中偏左 (x: 495 -> 510, y: 175, scale: 0.96 -> 1.03, rotateY: -14deg -> -8deg)
  // Act 3：左移给 92 分评分球让位 (x: 510 -> 235, y: 175 -> 165, scale: 1.03 -> 0.95)
  // Act 4-5：退入星图左中位置 (x: 235 -> 355, y: 165 -> 255, scale: 0.95 -> 0.64)
  const mainCardX =
    progress < 0.4
      ? lerp(490, 515, p1)
      : progress < 0.65
        ? lerp(515, 235, p3)
        : lerp(235, 355, p4)

  const mainCardY =
    progress < 0.4
      ? lerp(180, 168, p1)
      : progress < 0.65
        ? lerp(168, 162, p3)
        : lerp(162, 250, p4)

  const mainCardScale =
    progress < 0.4
      ? lerp(0.95, 1.02, p1)
      : progress < 0.65
        ? lerp(1.02, 0.94, p3)
        : lerp(0.94, 0.64, p4) * lerp(1, 0.97, p5)

  const mainCardRotateY =
    progress < 0.4
      ? lerp(-15, -10, p1)
      : progress < 0.65
        ? lerp(-10, -6, p3)
        : lerp(-6, 4, p4)

  // 左下前景半透明方卡（Act 1 到 Act 2 前半段可见，随扫描推开淡出）
  const fgCardOpacity = Math.max(0, 1 - rangeProgress(progress, 0.24, 0.36))
  const fgCardX = lerp(330, 250, rangeProgress(progress, 0, 0.36))

  // 第 3-5 幕 92 分评分球坐标与缩放：
  // Act 3：紧贴主简历卡右侧 (x: 545, y: 155, scale: 1)
  // Act 4-5：随主简历卡一起缩小退入星图中心偏左 (x: 470, y: 270, scale: 0.66)
  const gaugeOpacity = smooth(rangeProgress(progress, 0.41, 0.49))
  const gaugeX = lerp(550, 465, p4)
  const gaugeY = lerp(160, 265, p4)
  const gaugeScale = lerp(1, 0.65, p4) * lerp(1, 0.97, p5)
  const gaugeFillProgress = rangeProgress(progress, 0.43, 0.62)

  // 右侧「高级算法工程师」主全息底座坐标：
  // Act 1 开头在最右侧边缘露出一半预览（复刻 act1_start 右下边缘），随 Act 1 推进移出；
  // Act 3 末尾 (56%~65%) 正式从右侧入场 (x: 1260 -> 1050, y: 380)，Act 4 拉近至星图右中核心位 (x: 1050 -> 815, y: 380 -> 310)
  const act1RightEdgePreviewOpacity = Math.max(0, 1 - rangeProgress(progress, 0.02, 0.14))
  const pedestalOpacity = p3Pedestal
  const pedestalX = lerp(1240, 1055, p3Pedestal) + (815 - 1055) * p4
  const pedestalY = lerp(385, 315, p4)
  const pedestalScale = lerp(0.95, 0.92, p4) * lerp(1, 0.97, p5)

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden bg-[#080a0f]"
      style={{ perspective: '1400px' }}
    >
      {/* ==================== 1. 演播室深空环境层（暖光顶灯 + 地面反射 + 悬浮光尘） ==================== */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0">
        {/* 深空径向环境底光 */}
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(ellipse 68% 55% at 52% 46%, rgba(14,116,144,0.16) 0%, rgba(15,23,42,0.35) 48%, rgba(5,7,11,0.96) 100%)',
          }}
        />

        {/* 天花板 4 盏暖白演播室射灯（1:1 复刻参考图顶部暖黄色圆形焦外顶灯） */}
        {[
          { left: '16%', top: '5%', size: 22 },
          { left: '36%', top: '7%', size: 20 },
          { left: '58%', top: '11%', size: 18 },
          { left: '84%', top: '4%', size: 24 },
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

        {/* 底部 27% 演播室拉丝金属/暗黑大理石反射地面 */}
        <div
          className="absolute inset-x-0 bottom-0 h-[28%]"
          style={{
            background:
              'linear-gradient(180deg, rgba(10,14,22,0) 0%, rgba(18,24,36,0.78) 24%, rgba(22,30,44,0.92) 65%, rgba(10,14,20,0.98) 100%)',
          }}
        >
          {/* 地面地平线微光分割线 */}
          <div className="h-px w-full bg-gradient-to-r from-transparent via-slate-500/30 to-transparent" />
          {/* 地面卡片冷蓝色倒影辉光 */}
          <div
            className="mx-auto mt-4 h-32 w-[75%] rounded-full blur-3xl transition-opacity duration-500"
            style={{
              background:
                'radial-gradient(ellipse at center, rgba(56,189,248,0.24) 0%, rgba(14,165,233,0.08) 55%, transparent 80%)',
            }}
          />
        </div>

        {/* 空气中悬浮的微米光尘粒子（Bokeh 粒子） */}
        {[
          { l: '12%', t: '22%', s: 4, c: 'bg-white/40' },
          { l: '24%', t: '14%', s: 3, c: 'bg-sky-300/50' },
          { l: '45%', t: '18%', s: 5, c: 'bg-white/35' },
          { l: '67%', t: '16%', s: 4, c: 'bg-sky-200/45' },
          { l: '78%', t: '28%', s: 6, c: 'bg-white/25' },
          { l: '88%', t: '22%', s: 3.5, c: 'bg-sky-300/50' },
          { l: '19%', t: '68%', s: 4.5, c: 'bg-sky-400/60' },
          { l: '63%', t: '72%', s: 5, c: 'bg-sky-300/65' },
          { l: '74%', t: '79%', s: 6, c: 'bg-white/75' },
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
        {/* ---------- A. 第 1–3 幕远景虚化背景卡片簇（随第 4 幕星图展开切换为星图环绕卡片） ---------- */}
        <div
          className="pointer-events-none absolute inset-0 transition-opacity duration-500"
          style={{ opacity: Math.max(0, 1 - p4 * 1.4) }}
        >
          {/* 左上几何徽标方卡 */}
          <AmbientGlassCard
            kind="logo-tile"
            className="absolute left-[65px] top-[160px] opacity-65 blur-[0.5px]"
          />
          {/* 左后方虚化候选人简历副卡 */}
          <AmbientGlassCard
            kind="blurred-resume"
            className="absolute left-[275px] top-[250px] scale-105 opacity-75 blur-[1px]"
          />
          {/* 右后方青蓝色面积折线趋势卡 */}
          <AmbientGlassCard
            kind="area-chart"
            className="absolute right-[265px] top-[285px] scale-105 opacity-75 blur-[1px]"
          />
          {/* 第 1 幕开头最右侧近景半露出的「高级算法工程师」边缘卡 */}
          {act1RightEdgePreviewOpacity > 0.01 && (
            <div
              className="absolute -right-[75px] top-[345px]"
              style={{ opacity: act1RightEdgePreviewOpacity }}
            >
              <MainJobPedestal title="高级算法" />
            </div>
          )}
        </div>

        {/* ---------- B. 第 4–5 幕全景星图四周环绕卡片、次级岗位底座与跨节点发光弧线 ---------- */}
        {p4 > 0.01 && (
          <div
            className="absolute inset-0"
            style={{
              opacity: p4,
              transform: `scale(${lerp(1.08, 1, p4) * lerp(1, 0.97, p5)})`,
              transformStyle: 'preserve-3d',
            }}
          >
            {/* 左上远景：候选人副卡 + 面积折线图卡 + 双圆环 (65% / 68%) 卡 */}
            <AmbientGlassCard
              kind="blurred-resume"
              className="pointer-events-none absolute left-[165px] top-[200px] scale-[0.78] opacity-80"
            />
            <AmbientGlassCard
              kind="area-chart"
              className="pointer-events-none absolute left-[340px] top-[168px] scale-[0.76] opacity-80"
            />
            <AmbientGlassCard
              kind="dual-ring"
              className="pointer-events-none absolute left-[500px] top-[155px] scale-[0.82] opacity-85"
            />

            {/* 右上远景：大号面积折线趋势玻璃卡 + 右后方候选人卡 */}
            <AmbientGlassCard
              kind="area-chart"
              className="pointer-events-none absolute right-[105px] top-[140px] scale-105 opacity-90"
            />
            <AmbientGlassCard
              kind="blurred-resume"
              className="pointer-events-none absolute right-[85px] top-[345px] scale-[0.82] opacity-75"
            />

            {/* 中上方次级岗位底座：「数据科学家」与「架构师」 */}
            <SecondaryJobPedestal
              title="数据科学家"
              kind="scientist"
              className="pointer-events-none absolute left-[785px] top-[175px]"
            />
            <SecondaryJobPedestal
              title="架构师"
              kind="architect"
              className="pointer-events-none absolute left-[1035px] top-[268px]"
            />

            {/* 左下前景：全息柱状能量发射台（飞线起点） */}
            <LeftForegroundEmitterPedestal className="absolute left-[265px] top-[618px]" />

            {/* 左侧近景可点击候选人卡：「张华 - 88分」（带 80% 环形图） */}
            <ConstellationCandidateCard
              name="张华"
              score={88}
              variant="donut"
              blindMode={blindMode}
              blindCode="CANDIDATE_B02"
              active={activeCandidate.id === 'zhanghua'}
              onClick={() => onSelectCandidate('zhanghua')}
              className="absolute left-[118px] top-[415px] z-30"
            />

            {/* 右侧近景可点击候选人卡：「王丽 - 85分」（带双峰面积折线图） */}
            <ConstellationCandidateCard
              name="王丽"
              score={85}
              variant="area"
              blindMode={blindMode}
              blindCode="CANDIDATE_C03"
              active={activeCandidate.id === 'wangli'}
              onClick={() => onSelectCandidate('wangli')}
              className="absolute right-[130px] top-[455px] z-30"
            />

            {/* 跨节点 SVG 发光脉冲飞线 + 「岗位匹配度 95%」悬浮双环徽章 */}
            <ConstellationArcsOverlay
              matchRate={activeCandidate.matchRate}
              opacity={p4}
              className="z-20"
            />
          </div>
        )}

        {/* ---------- C. 核心主简历卡（「李明 - 资深软件工程师」） + 激光扫描与引出标签 ---------- */}
        <div
          onClick={() => onSelectCandidate('liming')}
          className="absolute z-20 cursor-pointer transition-transform duration-150 ease-out"
          style={{
            left: `${mainCardX}px`,
            top: `${mainCardY}px`,
            transform: `scale(${mainCardScale}) rotateY(${mainCardRotateY}deg) rotateX(3deg)`,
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
            className="absolute top-[485px] z-30"
            style={{
              left: `${fgCardX}px`,
              opacity: fgCardOpacity,
              transform: 'rotateY(-12deg) translateZ(45px)',
            }}
          >
            <ForegroundTranslucentCard />
          </div>
        )}

        {/* ---------- E. 第 3–5 幕 3D 星环综合评分球（「81 -> 92分」+「通过筛选」） ---------- */}
        {gaugeOpacity > 0.01 && (
          <div
            className="absolute z-30"
            style={{
              left: `${gaugeX}px`,
              top: `${gaugeY}px`,
              opacity: gaugeOpacity,
              transform: `scale(${gaugeScale}) rotateY(-6deg) translateZ(50px)`,
              transformStyle: 'preserve-3d',
            }}
          >
            <ScoreGaugeCard
              candidate={activeCandidate}
              gaugeProgress={gaugeFillProgress}
              showLaserPointer={progress >= 0.58 && progress < 0.72}
            />
          </div>
        )}

        {/* ---------- F. 第 3 幕末尾至第 5 幕右侧「高级算法工程师」3D 全息岗位底座 ---------- */}
        {pedestalOpacity > 0.01 && (
          <div
            className="absolute z-25"
            style={{
              left: `${pedestalX}px`,
              top: `${pedestalY}px`,
              opacity: pedestalOpacity,
              transform: `scale(${pedestalScale}) rotateY(-8deg) translateZ(20px)`,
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
