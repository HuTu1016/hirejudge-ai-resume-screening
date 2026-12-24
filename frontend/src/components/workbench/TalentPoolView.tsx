import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Database, RefreshCw, Search, Sparkles, UserPlus } from 'lucide-react'
import {
  fetchTalentPool,
  fetchTalentPoolRecommendations,
  reviveTalentToJob,
} from '@/api/hirejudge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { formatDisplayText, resolveCandidateName } from '@/utils/formatters'
import type { JobProfile } from '@/types/hirejudge'
import { cn } from '@/lib/utils'

interface TalentPoolViewProps {
  jobs: JobProfile[]
  onRevived: (targetJobId: string) => void
}

/** 一级全屏视图：企业人才库（防淘汰简历吃灰 + pgvector 512 维跨岗智能召回） */
export function TalentPoolView({ jobs, onRevived }: TalentPoolViewProps) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    activeJobId,
    setActiveJobId,
    setActiveWorkspaceView,
    showToast,
  } = useWorkbenchStore()

  const [tab, setTab] = React.useState<'recommend' | 'all'>('recommend')
  const [keyword, setKeyword] = React.useState('')
  const [targetJobId, setTargetJobId] = React.useState<string>(activeJobId ?? jobs[0]?.id ?? '')
  const [revivingId, setRevivingId] = React.useState<string | null>(null)
  const [revivedMap, setRevivedMap] = React.useState<
    Record<string, { jobId: string; jobTitle: string; score: number }>
  >({})

  React.useEffect(() => {
    if (!targetJobId && (activeJobId || jobs[0]?.id)) {
      setTargetJobId(activeJobId ?? jobs[0]?.id ?? '')
    }
  }, [activeJobId, jobs, targetJobId])

  const poolQuery = useQuery({
    queryKey: ['talentPool', keyword, viewEpoch],
    enabled: role === 'hr_admin',
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchTalentPool(keyword, { signal, roleMode: role, viewEpoch }),
  })

  const recommendQuery = useQuery({
    queryKey: ['talentPoolRecommend', targetJobId, viewEpoch],
    enabled: role === 'hr_admin' && Boolean(targetJobId),
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) =>
      fetchTalentPoolRecommendations(targetJobId, { signal, roleMode: role, viewEpoch }),
  })

  const handleRevive = async (entryId: string, displayLabel: string) => {
    if (!targetJobId) {
      showToast('请先选择需要复捞进入的目标岗位')
      return
    }
    const targetJobTitle = jobs.find((j) => j.id === targetJobId)?.title ?? '目标岗位'
    setRevivingId(entryId)
    try {
      const res = await reviveTalentToJob(entryId, targetJobId, { roleMode: role, viewEpoch })
      setRevivedMap((prev) => ({
        ...prev,
        [entryId]: { jobId: targetJobId, jobTitle: targetJobTitle, score: res.aiScore },
      }))
      showToast(
        `已将 ${displayLabel} 复捞至「${targetJobTitle}」（评分 ${res.aiScore} 分 · ${res.tier}）`,
        {
          durationMs: 5000,
          action: {
            label: '去查看',
            onAction: () => {
              setActiveJobId(targetJobId)
              setActiveWorkspaceView('screening')
            },
          },
        }
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['talentPool'] }),
        queryClient.invalidateQueries({ queryKey: ['talentPoolRecommend'] }),
        queryClient.invalidateQueries({ queryKey: ['candidateFeed'] }),
      ])
      onRevived(targetJobId)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '复捞候选人失败')
    } finally {
      setRevivingId(null)
    }
  }

  return (
    <div className="flex-1 overflow-y-auto px-5 py-6 sm:px-8">
      <div className="mx-auto max-w-[1200px] space-y-6">
        {/* 顶部标题区 */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-soft text-accent">
                <Database className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
              </span>
              <h1 className="text-xl font-semibold tracking-tight text-ink-primary sm:text-2xl">
                企业人才库与跨岗智能推荐
              </h1>
            </div>
            <p className="text-xs text-ink-muted">
              初筛或面试淘汰候选人自动沉淀于此，通过语义匹配发掘历史优秀人才，一键复捞至新岗位重新评估。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <label htmlFor="talent-target-job" className="text-xs font-medium text-ink-secondary">
              目标复捞岗位
            </label>
            <select
              id="talent-target-job"
              value={targetJobId}
              onChange={(e) => setTargetJobId(e.target.value)}
              className="apple-input min-h-[36px] max-w-[280px] px-3 text-xs font-medium"
            >
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title}
                </option>
              ))}
            </select>
            <Button
              variant="default"
              size="default"
              className="rounded-full"
              loading={poolQuery.isFetching || recommendQuery.isFetching}
              onClick={() => {
                void poolQuery.refetch()
                void recommendQuery.refetch()
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>刷新</span>
            </Button>
          </div>
        </div>

        {/* 分段控制器与搜索条 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div role="tablist" aria-label="人才库视图模式" className="apple-segmented inline-flex gap-0.5">
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'recommend'}
              onClick={() => setTab('recommend')}
              className={cn(
                'apple-segmented-item inline-flex min-h-[30px] items-center gap-1.5 px-4 py-1 text-xs font-medium',
                tab === 'recommend' ? 'text-ink-primary font-semibold' : 'text-ink-secondary'
              )}
            >
              <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              <span>跨岗智能推荐（{recommendQuery.data?.length ?? 0}）</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === 'all'}
              onClick={() => setTab('all')}
              className={cn(
                'apple-segmented-item inline-flex min-h-[30px] items-center gap-1.5 px-4 py-1 text-xs font-medium',
                tab === 'all' ? 'text-ink-primary font-semibold' : 'text-ink-secondary'
              )}
            >
              <span>全部沉淀档案（{poolQuery.data?.length ?? 0}）</span>
            </button>
          </div>

          {tab === 'all' && (
            <div className="relative flex items-center">
              <Search className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-ink-muted" />
              <input
                type="search"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="搜索姓名、技能、院校、标签或编号…"
                className="apple-input min-h-[36px] w-72 rounded-full pl-9 pr-3.5 text-xs placeholder:text-ink-muted"
              />
            </div>
          )}
        </div>

        {/* 内容双栏网格 */}
        {tab === 'recommend' ? (
          (recommendQuery.data?.length ?? 0) === 0 ? (
            <div className="rounded-card border border-dashed border-border-control bg-surface/85 px-6 py-16 text-center shadow-card">
              <p className="text-sm font-semibold text-ink-primary">
                {recommendQuery.isLoading
                  ? '正在智能检索适配的历史候选人…'
                  : '当前人才库暂无待激活候选人'}
              </p>
              <p className="mx-auto mt-1.5 max-w-lg text-xs text-ink-muted">
                在筛选看板发送婉拒邮件或录入面试淘汰结论后，候选人会自动沉淀至此，便于后续新岗位快速复用与复捞。
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {recommendQuery.data!.map((item) => (
                <article
                  key={item.id}
                  className="layered-card flex flex-col justify-between gap-4 p-5"
                >
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[15px] font-semibold text-ink-primary">
                            {resolveCandidateName(item.realName, item.candidateCode)}
                          </span>
                          <Badge variant="success">语义匹配 {item.similarityScore}%</Badge>
                          <Badge variant="warning">
                            {item.eliminatedStage === 'screening' ? '初筛沉淀' : '面试沉淀'}
                          </Badge>
                        </div>
                        <div className="text-xs text-ink-muted">
                          {item.schoolPlaintext} · 原投递：{item.sourceJobTitle}
                        </div>
                      </div>

                      {revivedMap[item.id] ? (
                        <Button
                          variant="default"
                          size="sm"
                          className="rounded-full"
                          onClick={() => {
                            setActiveJobId(revivedMap[item.id].jobId)
                            setActiveWorkspaceView('screening')
                          }}
                        >
                          <span>已复捞 · 去查看 ↗</span>
                        </Button>
                      ) : (
                        <Button
                          variant="primary"
                          size="sm"
                          className="rounded-full"
                          loading={revivingId === item.id}
                          onClick={() => void handleRevive(item.id, resolveCandidateName(item.realName, item.candidateCode))}
                        >
                          <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>一键复捞</span>
                        </Button>
                      )}
                    </div>

                    <div className="rounded-control bg-accent-soft/75 px-3 py-2 text-xs font-medium text-calibrated-fg">
                      {item.recommendReason}
                    </div>

                    <p className="text-[13px] leading-relaxed text-ink-secondary">{formatDisplayText(item.aiSummary)}</p>
                  </div>

                  <div className="flex flex-wrap gap-1.5 border-t border-border-subtle pt-3">
                    {item.matchedSkills.slice(0, 6).map((s) => (
                      <Badge key={s} variant="calibrated">
                        {s}
                      </Badge>
                    ))}
                    {item.tags.map((t) => (
                      <Badge key={t} variant="neutral">
                        #{t}
                      </Badge>
                    ))}
                  </div>
                </article>
              ))}
            </div>
          )
        ) : (poolQuery.data?.length ?? 0) === 0 ? (
          <div className="rounded-card border border-dashed border-border-control bg-surface/85 px-6 py-16 text-center text-xs text-ink-muted shadow-card">
            暂无匹配的企业人才库沉淀记录
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {poolQuery.data!.map((item) => (
              <article key={item.id} className="layered-card space-y-2.5 p-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[15px] font-semibold text-ink-primary">
                        {resolveCandidateName(item.realName, item.candidateCode)}
                      </span>
                      <Badge variant={item.status === 'revived' ? 'success' : 'calibrated'}>
                        {item.status === 'revived' ? '已复捞激活' : '待激活'}
                      </Badge>
                      <span className="tabular-nums-strict text-xs text-ink-muted">
                        历史分 {item.lastScore}
                      </span>
                    </div>
                    <div className="text-xs text-ink-muted">
                      {item.schoolPlaintext} · 原岗位：{item.sourceJobTitle}
                    </div>
                  </div>

                  {revivedMap[item.id] ? (
                    <Button
                      variant="default"
                      size="sm"
                      className="rounded-full"
                      onClick={() => {
                        setActiveJobId(revivedMap[item.id].jobId)
                        setActiveWorkspaceView('screening')
                      }}
                    >
                      <span>已复捞 · 去查看 ↗</span>
                    </Button>
                  ) : item.status === 'active' ? (
                    <Button
                      variant="default"
                      size="sm"
                      className="rounded-full"
                      loading={revivingId === item.id}
                      onClick={() => void handleRevive(item.id, resolveCandidateName(item.realName, item.candidateCode))}
                    >
                      <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>复捞至选中岗位</span>
                    </Button>
                  ) : null}
                </div>

                {item.eliminationReason && (
                  <div className="rounded-control bg-canvas px-3 py-1.5 text-[11px] text-ink-muted">
                    沉淀原因：{item.eliminationReason}
                  </div>
                )}
                <p className="text-[13px] leading-relaxed text-ink-secondary">{item.aiSummary}</p>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
