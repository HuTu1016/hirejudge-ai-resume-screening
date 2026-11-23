import type { CandidateSummary, RecommendationTier, StatusBadgeKind } from '@/types/hirejudge'

export const fmtInt = new Intl.NumberFormat('zh-CN')
export const fmtScore = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})

export function safeText(val: unknown, fallback = '-'): string {
  if (val === null || val === undefined) return fallback
  const s = String(val).replace(/\s+/g, ' ').trim()
  return s.length > 0 ? s : fallback
}

export function effectiveScore(c: Pick<CandidateSummary, 'aiScore' | 'overrideScore'>): number {
  const raw =
    c.overrideScore !== null && c.overrideScore !== undefined && !Number.isNaN(Number(c.overrideScore))
      ? Number(c.overrideScore)
      : Number(c.aiScore ?? 0)
  return Number.isFinite(raw) ? raw : 0
}

export const TIER_BADGE_VARIANT: Record<RecommendationTier, 'success' | 'warning' | 'danger'> = {
  强烈推荐: 'success',
  建议复核: 'warning',
  不予推荐: 'danger',
}

export const TIER_ANCHOR_CLASS: Record<RecommendationTier, string> = {
  强烈推荐: 'bg-success-solid',
  建议复核: 'bg-warning-solid',
  不予推荐: 'bg-danger-solid',
}

export const TIER_BAR_COLOR: Record<RecommendationTier, string> = {
  强烈推荐: 'var(--success-solid)',
  建议复核: 'var(--warning-solid)',
  不予推荐: 'var(--danger-solid)',
}

export const STATUS_BADGE_META: Record<
  StatusBadgeKind,
  { variant: 'calibrated' | 'warning' | 'danger'; label: string }
> = {
  calibrated: { variant: 'calibrated', label: '已人工校准' },
  model_divergence: { variant: 'warning', label: '分歧待复核' },
  rule_changed: { variant: 'warning', label: '规则变更待复核' },
  prompt_injection: { variant: 'danger', label: '注入已拦截' },
  knockout_failed: { variant: 'danger', label: '未过硬门槛' },
}
