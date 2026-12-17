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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { formatCandidateLabel, resolveCandidateName } from '@/utils/formatters'
import type { JobProfile } from '@/types/hirejudge'

interface TalentPoolDialogProps {
  jobs: JobProfile[]
  onRevived: (targetJobId: string) => void
}

export function TalentPoolDialog({ jobs, onRevived }: TalentPoolDialogProps) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    activeJobId,
    talentPoolDialogOpen,
    setTalentPoolDialogOpen,
    setActiveJobId,
    showToast,
  } = useWorkbenchStore()

  const [tab, setTab] = React.useState<'all' | 'recommend'>('recommend')
  const [keyword, setKeyword] = React.useState('')
  const [targetJobId, setTargetJobId] = React.useState<string>(activeJobId ?? jobs[0]?.id ?? '')
  const [revivingId, setRevivingId] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (talentPoolDialogOpen && !targetJobId && (activeJobId || jobs[0]?.id)) {
      setTargetJobId(activeJobId ?? jobs[0]?.id ?? '')
    }
  }, [talentPoolDialogOpen, activeJobId, jobs, targetJobId])

  const poolQuery = useQuery({
    queryKey: ['talentPool', keyword, viewEpoch],
    enabled: talentPoolDialogOpen && role === 'hr_admin',
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchTalentPool(keyword, { signal, roleMode: role, viewEpoch }),
  })

  const recommendQuery = useQuery({
    queryKey: ['talentPoolRecommend', targetJobId, viewEpoch],
    enabled: talentPoolDialogOpen && role === 'hr_admin' && Boolean(targetJobId),
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) =>
      fetchTalentPoolRecommendations(targetJobId, { signal, roleMode: role, viewEpoch }),
  })

  const handleRevive = async (entryId: string, displayLabel: string) => {
    if (!targetJobId) {
      showToast('请先选择需要复捞进入的目标岗位')
      return
    }
    setRevivingId(entryId)
    try {
      const res = await reviveTalentToJob(entryId, targetJobId, { roleMode: role, viewEpoch })
      showToast(
        `已成功将 ${displayLabel} 跨岗复捞为 ${formatCandidateLabel(res.newCandidateCode)}（新岗位评分 ${res.aiScore} 分 · ${res.tier}）`
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['talentPool'] }),
        queryClient.invalidateQueries({ queryKey: ['talentPoolRecommend'] }),
        queryClient.invalidateQueries({ queryKey: ['candidateFeed'] }),
      ])
      setActiveJobId(targetJobId)
      onRevived(targetJobId)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '复捞候选人失败')
    } finally {
      setRevivingId(null)
    }
  }

  return (
    <Dialog open={talentPoolDialogOpen} onOpenChange={setTalentPoolDialogOpen}>
      <DialogContent className="flex h-[84vh] max-w-4xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <DialogTitle className="flex items-center gap-2">
            <Database className="h-4 w-4 text-accent" aria-hidden="true" />
            <span>企业人才库（淘汰简历防吃灰 · pgvector 跨岗智能复捞）</span>
          </DialogTitle>
          <DialogDescription>
            初筛或面试淘汰的候选人自动沉淀于此；选择任意新岗位即可通过本地 BGE-512 向量相似度跨岗召回高匹配遗珠并一键复捞重评。
          </DialogDescription>
        </DialogHeader>

        {/* 顶部工具与 Tab */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border-subtle pb-3">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setTab('recommend')}
              className={`inline-flex items-center gap-1.5 rounded-control border px-3 py-1.5 text-xs font-medium ${
                tab === 'recommend'
                  ? 'border-accent bg-accent-soft text-accent'
                  : 'border-border-control bg-surface text-ink-secondary hover:bg-surface-hover'
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              <span>跨岗向量智能召回</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('all')}
              className={`inline-flex items-center gap-1.5 rounded-control border px-3 py-1.5 text-xs font-medium ${
                tab === 'all'
                  ? 'border-accent bg-accent-soft text-accent'
                  : 'border-border-control bg-surface text-ink-secondary hover:bg-surface-hover'
              }`}
            >
              <span>全部沉淀档案（{poolQuery.data?.length ?? 0}）</span>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <label htmlFor="talent-target-job" className="text-xs text-ink-secondary">
              目标复捞岗位：
            </label>
            <select
              id="talent-target-job"
              value={targetJobId}
              onChange={(e) => setTargetJobId(e.target.value)}
              className="h-8 max-w-[260px] rounded-control border border-border-control bg-surface px-2 text-xs text-ink-primary"
            >
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title}
                </option>
              ))}
            </select>
            <Button
              variant="default"
              size="sm"
              loading={poolQuery.isFetching || recommendQuery.isFetching}
              onClick={() => {
                void poolQuery.refetch()
                void recommendQuery.refetch()
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            </Button>
          </div>
        </div>

        {tab === 'all' && (
          <div className="relative shrink-0">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink-muted" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜索历史沉淀人才的姓名、技能、院校、标签或编号..."
              className="h-9 w-full rounded-control border border-border-control bg-surface pl-8 pr-3 text-xs text-ink-primary"
            />
          </div>
        )}

        <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
          {tab === 'recommend' ? (
            (recommendQuery.data?.length ?? 0) === 0 ? (
              <div className="rounded-card border border-dashed border-border-control bg-canvas p-8 text-center text-xs text-ink-muted">
                {recommendQuery.isLoading
                  ? '正在执行 pgvector 512 维语义向量跨岗召回...'
                  : '当前人才库暂无待激活候选人。在看板对不匹配候选人发送婉拒邮件或录入面试淘汰后，系统将自动沉淀至此防止简历吃灰。'}
              </div>
            ) : (
              recommendQuery.data!.map((item) => (
                <div
                  key={item.id}
                  className="rounded-card border border-border-subtle bg-surface p-3.5 shadow-card"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-bold text-ink-primary">
                          {resolveCandidateName(item.realName, item.candidateCode)}
                        </span>
                        <Badge variant="success">向量匹配 {item.similarityScore}%</Badge>
                        <Badge variant="neutral">原岗位：{item.sourceJobTitle}</Badge>
                        <Badge variant="warning">
                          {item.eliminatedStage === 'screening' ? '初筛沉淀' : '面试沉淀'}
                        </Badge>
                      </div>
                      <div className="text-xs text-ink-secondary">{item.schoolPlaintext}</div>
                      <div className="text-xs font-medium text-accent">{item.recommendReason}</div>
                    </div>

                    <Button
                      variant="primary"
                      size="sm"
                      loading={revivingId === item.id}
                      onClick={() => void handleRevive(item.id, resolveCandidateName(item.realName, item.candidateCode))}
                    >
                      <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>一键复捞至目标岗位</span>
                    </Button>
                  </div>

                  <p className="mt-2 text-xs text-ink-secondary">{item.aiSummary}</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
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
                </div>
              ))
            )
          ) : (poolQuery.data?.length ?? 0) === 0 ? (
            <div className="rounded-card border border-dashed border-border-control bg-canvas p-8 text-center text-xs text-ink-muted">
              暂无匹配的企业人才库沉淀记录
            </div>
          ) : (
            poolQuery.data!.map((item) => (
              <div
                key={item.id}
                className="rounded-card border border-border-subtle bg-surface p-3.5 shadow-card"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-ink-primary">
                        {resolveCandidateName(item.realName, item.candidateCode)}
                      </span>
                      <Badge variant={item.status === 'revived' ? 'success' : 'calibrated'}>
                        {item.status === 'revived' ? '已复捞激活' : '待激活'}
                      </Badge>
                      <Badge variant="neutral">原岗位：{item.sourceJobTitle}</Badge>
                      <span className="text-xs text-ink-muted">历史分：{item.lastScore}</span>
                    </div>
                    <div className="text-xs text-ink-secondary">{item.schoolPlaintext}</div>
                    {item.eliminationReason && (
                      <div className="text-[11px] text-ink-muted">
                        沉淀原因：{item.eliminationReason}
                      </div>
                    )}
                  </div>

                  {item.status === 'active' && (
                    <Button
                      variant="default"
                      size="sm"
                      loading={revivingId === item.id}
                      onClick={() => void handleRevive(item.id, resolveCandidateName(item.realName, item.candidateCode))}
                    >
                      <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>复捞至选中岗位</span>
                    </Button>
                  )}
                </div>
                <p className="mt-2 text-xs text-ink-secondary">{item.aiSummary}</p>
              </div>
            ))
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
