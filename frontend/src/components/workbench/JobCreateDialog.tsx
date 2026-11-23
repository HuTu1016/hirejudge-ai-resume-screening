import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Briefcase, Sparkles, AlertTriangle } from 'lucide-react'
import { createJob, parseJobDescription } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { DimensionWeights } from '@/types/hirejudge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'

export function JobCreateDialog() {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    jobCreateDialogOpen,
    setJobCreateDialogOpen,
    setActiveJobId,
    showToast,
  } = useWorkbenchStore()

  const [title, setTitle] = React.useState('')
  const [department, setDepartment] = React.useState('AI 平台研发部')
  const [description, setDescription] = React.useState('')
  const [capsRaw, setCapsRaw] = React.useState('Python, FastAPI, PostgreSQL, LangGraph, Redis')
  const [hardGates, setHardGates] = React.useState('本科及以上学历 · 具备 Python 后端开发经验')
  const [redlinesRaw, setRedlinesRaw] = React.useState('简历造假, 竞业限制未解除')
  const [weights, setWeights] = React.useState<DimensionWeights>({
    skill: 45,
    project: 25,
    experience: 15,
    education: 15,
  })
  const [isParsing, setIsParsing] = React.useState(false)
  const [isCreating, setIsCreating] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)

  const splitCsv = (raw: string) =>
    raw
      .split(/[\n,，、]+/)
      .map((s) => s.trim())
      .filter(Boolean)

  const handleParseJd = async () => {
    setErrorMsg(null)
    if (description.trim().length < 6) {
      setErrorMsg('请先粘贴或输入至少 6 个字符的岗位 JD 描述文本')
      return
    }
    setIsParsing(true)
    try {
      const draft = await parseJobDescription(
        { title: title.trim() || '智能解析技术岗位', description: description.trim() },
        { roleMode: role, viewEpoch }
      )
      if (!title.trim() && draft.title) {
        setTitle(draft.title)
      }
      if (draft.capabilities.length > 0) {
        setCapsRaw(draft.capabilities.join(', '))
      }
      if (draft.hardGatesSummary) {
        setHardGates(draft.hardGatesSummary)
      }
      if (draft.redlineKeywords.length > 0) {
        setRedlinesRaw(draft.redlineKeywords.join(', '))
      }
      setWeights(draft.weights)
      showToast('已由 JobAgent 智能提取岗位能力胶囊、四维权重与硬性门槛')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'JD 智能解析失败')
    } finally {
      setIsParsing(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (title.trim().length < 2) {
      setErrorMsg('岗位名称至少需要 2 个字符')
      return
    }
    const sum = weights.skill + weights.project + weights.experience + weights.education
    if (sum !== 100) {
      setErrorMsg(`四维权重总和必须等于 100%，当前为 ${sum}%`)
      return
    }

    setIsCreating(true)
    try {
      const created = await createJob(
        {
          title: title.trim(),
          department: department.trim(),
          description: description.trim(),
          capabilities: splitCsv(capsRaw),
          weights,
          hardGatesSummary: hardGates.trim(),
          redlineKeywords: splitCsv(redlinesRaw),
        },
        { roleMode: role, viewEpoch }
      )
      await queryClient.invalidateQueries({ queryKey: ['jobs'] })
      setActiveJobId(created.id)
      setJobCreateDialogOpen(false)
      showToast(`已成功创建岗位「${created.title}」并切换为当前筛选岗位`)
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '岗位创建失败')
    } finally {
      setIsCreating(false)
    }
  }

  return (
    <Dialog open={jobCreateDialogOpen} onOpenChange={setJobCreateDialogOpen}>
      <DialogContent className="w-[640px] max-w-[94vw]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Briefcase className="h-4 w-4 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <span>新建招聘岗位与 JD 智能解析</span>
          </DialogTitle>
          <DialogDescription>
            粘贴原始 JD 文本即可调用 JobAgent 自动提取核心能力胶囊、四维评估权重、一票否决硬门槛及风控红线词。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-3">
          {errorMsg && (
            <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="job-title-input" className="mb-1 block text-xs font-medium text-ink-secondary">
                岗位名称
              </label>
              <input
                id="job-title-input"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：大模型智能体研发工程师"
                className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
              />
            </div>
            <div>
              <label htmlFor="job-dept-input" className="mb-1 block text-xs font-medium text-ink-secondary">
                所属部门
              </label>
              <input
                id="job-dept-input"
                type="text"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                placeholder="例如：AI 平台研发部"
                className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
              />
            </div>
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between">
              <label htmlFor="job-jd-textarea" className="text-xs font-medium text-ink-secondary">
                岗位职责与任职要求原文（JD）
              </label>
              <Button
                type="button"
                size="sm"
                onClick={handleParseJd}
                loading={isParsing}
                className="h-7 gap-1 px-2.5 text-xs"
              >
                <Sparkles className="h-3.5 w-3.5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                <span>AI 智能提取岗位画像</span>
              </Button>
            </div>
            <textarea
              id="job-jd-textarea"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="粘贴岗位 JD 原文，例如：要求本科及以上学历，3年以上经验，精通 Python、FastAPI、LangGraph、PostgreSQL/pgvector 与 Redis..."
              className="w-full rounded-control border border-border-control bg-surface p-2.5 text-xs text-ink-primary"
            />
          </div>

          <div>
            <label htmlFor="job-caps-input" className="mb-1 block text-xs font-medium text-ink-secondary">
              核心能力胶囊（逗号分隔）
            </label>
            <input
              id="job-caps-input"
              type="text"
              value={capsRaw}
              onChange={(e) => setCapsRaw(e.target.value)}
              className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
            />
            <div className="mt-1.5 flex flex-wrap gap-1">
              {splitCsv(capsRaw).map((cap) => (
                <Badge key={cap} variant="neutral" translate="no">
                  {cap}
                </Badge>
              ))}
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="job-gates-input" className="mb-1 block text-xs font-medium text-ink-secondary">
                硬门槛一票否决条件（触发后 ≤50 分封顶）
              </label>
              <input
                id="job-gates-input"
                type="text"
                value={hardGates}
                onChange={(e) => setHardGates(e.target.value)}
                className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
              />
            </div>
            <div>
              <label htmlFor="job-redlines-input" className="mb-1 block text-xs font-medium text-ink-secondary">
                风控预警红线词（逗号分隔）
              </label>
              <input
                id="job-redlines-input"
                type="text"
                value={redlinesRaw}
                onChange={(e) => setRedlinesRaw(e.target.value)}
                className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
              />
            </div>
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setJobCreateDialogOpen(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" loading={isCreating}>
              确认创建岗位
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
