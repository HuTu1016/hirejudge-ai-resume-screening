import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Briefcase, Sparkles, AlertTriangle } from 'lucide-react'
import { createJob, parseJobDescription } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { DimensionWeights } from '@/types/hirejudge'
import { cn } from '@/lib/utils'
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

interface JobTemplatePreset {
  id: string
  label: string
  title: string
  department: string
  description: string
  capabilities: string
  hardGates: string
  redlines: string
  weights: DimensionWeights
}

const JOB_TEMPLATES: JobTemplatePreset[] = [
  {
    id: 'blank',
    label: '空白自定义',
    title: '',
    department: '',
    description: '',
    capabilities: '',
    hardGates: '',
    redlines: '简历造假, 竞业限制未解除',
    weights: { skill: 40, project: 30, experience: 20, education: 10 },
  },
  {
    id: 'sales',
    label: '销售与市场',
    title: 'B2B 企业大客户销售经理',
    department: '市场与销售中心',
    description:
      '负责政企与中大型客户开拓及年度续约增购，具备 3 年以上 B2B 大客户销售、招投标与商务谈判经验，有千万级年回款业绩者优先，大专及以上学历。',
    capabilities: 'B2B销售, 大客户开拓, 商务谈判, 招投标, CRM管理, 渠道拓展',
    hardGates: '大专及以上学历 · 具备 B2B 大客户拓展与独立签单业绩经验',
    redlines: '简历造假, 商业舞弊, 竞业限制未解除',
    weights: { skill: 30, project: 40, experience: 25, education: 5 },
  },
  {
    id: 'finance',
    label: '财务与法务',
    title: '高级财务经理（CPA / 税务筹划）',
    department: '财务与风控部',
    description:
      '负责集团合并财务报表编制、年度预算管控、高新/研发税务筹划及内控审计配合，持有 CPA 证书，本科及以上学历，财会/审计/金融相关专业，5 年以上财务管理经验。',
    capabilities: 'CPA, 合并报表, 税务筹划, 预算管理, 内控审计, SAP/ERP',
    hardGates: '本科及以上学历 · 持有 CPA 或中级以上会计资质 · 具备合并报表与税务实操经验',
    redlines: '简历造假, 财务造假, 违法违纪',
    weights: { skill: 45, project: 25, experience: 20, education: 10 },
  },
  {
    id: 'product',
    label: '产品与增长',
    title: '资深增长产品经理（商业化方向）',
    department: '产品与增长部',
    description:
      '主导核心 App 与 SaaS 商业化变现路径设计，精通 PRD 撰写、A/B 测试、漏斗转化分析与用户留存增长策略，具备跨研发/设计/运营协同推进经验，本科及以上学历。',
    capabilities: '用户增长, 商业化变现, PRD, A/B测试, 数据分析, ROI优化',
    hardGates: '本科及以上学历 · 3 年以上互联网或 SaaS 产品增长实操经验',
    redlines: '简历造假, 竞业限制未解除',
    weights: { skill: 35, project: 35, experience: 20, education: 10 },
  },
  {
    id: 'hr',
    label: 'HR 与行政',
    title: '高级 HRBP / 组织发展专家',
    department: '人力资源部',
    description:
      '深度对接核心业务部门，统筹关键岗位招聘交付、绩效考核落地、人才盘点、干部培养与劳动合规及员工关系处理，本科及以上学历，熟悉劳动法与组织诊断工具。',
    capabilities: 'HRBP, 人才招聘, 绩效管理, 组织发展, 员工关系, 劳动法合规',
    hardGates: '本科及以上学历 · 3 年以上 HRBP 或人力多模块实操经验',
    redlines: '简历造假, 泄密违纪, 竞业限制未解除',
    weights: { skill: 35, project: 25, experience: 30, education: 10 },
  },
  {
    id: 'tech',
    label: '技术研发',
    title: '高级后端与系统架构工程师',
    department: '技术研发部',
    description:
      '负责高并发服务端架构设计与核心业务系统研发，精通主流后端语言、关系型数据库、缓存与容器化部署，具备分布式系统性能优化与线上稳定性治理经验，本科及以上学历。',
    capabilities: 'Python, FastAPI, PostgreSQL, Redis, Docker, 高并发架构',
    hardGates: '本科及以上学历 · 具备服务端工程研发与系统落地经验',
    redlines: '简历造假, 竞业限制未解除',
    weights: { skill: 45, project: 25, experience: 15, education: 15 },
  },
]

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

  const [activePreset, setActivePreset] = React.useState<string>('blank')
  const [title, setTitle] = React.useState('')
  const [department, setDepartment] = React.useState('')
  const [description, setDescription] = React.useState('')
  const [capsRaw, setCapsRaw] = React.useState('')
  const [hardGates, setHardGates] = React.useState('')
  const [redlinesRaw, setRedlinesRaw] = React.useState('简历造假, 竞业限制未解除')
  const [weights, setWeights] = React.useState<DimensionWeights>({
    skill: 40,
    project: 30,
    experience: 20,
    education: 10,
  })
  const [isParsing, setIsParsing] = React.useState(false)
  const [isCreating, setIsCreating] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)

  const applyPreset = (preset: JobTemplatePreset) => {
    setActivePreset(preset.id)
    setTitle(preset.title)
    setDepartment(preset.department)
    setDescription(preset.description)
    setCapsRaw(preset.capabilities)
    setHardGates(preset.hardGates)
    setRedlinesRaw(preset.redlines)
    setWeights(preset.weights)
    setErrorMsg(null)
  }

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
        { title: title.trim() || '未命名招聘岗位', description: description.trim() },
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
      showToast('已由全行业 JobAgent 智能提取岗位能力胶囊、四维权重与硬性门槛')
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
          department: department.trim() || '综合业务部',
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

  const weightTotal = weights.skill + weights.project + weights.experience + weights.education

  return (
    <Dialog open={jobCreateDialogOpen} onOpenChange={setJobCreateDialogOpen}>
      <DialogContent className="w-[700px] max-w-[95vw] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-accent">
              <Briefcase className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            </span>
            <span>新建招聘岗位与全行业 JD 智能解析</span>
          </DialogTitle>
          <DialogDescription>
            支持研发、销售、财务、法务、产品、运营、HR、供应链等全部公司职能；粘贴任意岗位 JD 即可由 JobAgent 自动拆解画像。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* 全行业快捷职能模板 */}
          <div>
            <div className="mb-2 text-[11px] font-medium text-ink-muted">
              快捷职能参考模板（可直接套用或选「空白自定义」粘贴任意行业 JD）
            </div>
            <div className="flex flex-wrap gap-1.5">
              {JOB_TEMPLATES.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => applyPreset(preset)}
                  className={cn(
                    'rounded-full px-3 py-1.5 text-xs font-medium transition-all',
                    activePreset === preset.id
                      ? 'bg-accent text-white shadow-sm'
                      : 'border border-border-subtle bg-surface/80 text-ink-secondary hover:border-border-control hover:text-ink-primary'
                  )}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          {errorMsg && (
            <div className="flex items-start gap-2 rounded-2xl border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs text-danger-fg">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="job-title-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                岗位名称
              </label>
              <input
                id="job-title-input"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：B2B大客户销售 / 财务经理 / 产品经理 / 后端研发"
                className="apple-input min-h-[38px] w-full px-3.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="job-dept-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                所属部门
              </label>
              <input
                id="job-dept-input"
                type="text"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                placeholder="例如：市场销售部 / 财务风控部 / 产品部 / 研发部"
                className="apple-input min-h-[38px] w-full px-3.5 text-xs"
              />
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label htmlFor="job-jd-textarea" className="text-xs font-medium text-ink-secondary">
                岗位职责与任职要求原文（JD）
              </label>
              <Button
                type="button"
                size="sm"
                variant="glass"
                onClick={handleParseJd}
                loading={isParsing}
                className="gap-1.5 text-xs"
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
              placeholder="粘贴任意行业岗位 JD 原文（如财务CPA/税务筹划、B2B大客户开拓、增长产品经理、HRBP、法务合规或技术研发等）..."
              className="apple-input w-full rounded-2xl p-3 text-xs leading-relaxed"
            />
          </div>

          <div>
            <label htmlFor="job-caps-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
              核心能力与资质胶囊（逗号分隔）
            </label>
            <input
              id="job-caps-input"
              type="text"
              value={capsRaw}
              onChange={(e) => setCapsRaw(e.target.value)}
              placeholder="由 AI 智能提取或手动输入该岗位核心能力/证书词"
              className="apple-input min-h-[38px] w-full px-3.5 text-xs"
            />
            {splitCsv(capsRaw).length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {splitCsv(capsRaw).map((cap) => (
                  <Badge key={cap} variant="neutral" translate="no">
                    {cap}
                  </Badge>
                ))}
              </div>
            )}
          </div>

          {/* 当前四维权重预览条 */}
          <div className="rounded-2xl border border-border-subtle bg-surface/80 px-3.5 py-2.5">
            <div className="mb-1.5 flex items-center justify-between text-[11px] text-ink-muted">
              <span>当前四维评估权重配置</span>
              <span className="font-mono font-semibold text-ink-primary tabular-nums">
                合计 {weightTotal}%
              </span>
            </div>
            <div className="grid grid-cols-4 gap-2 text-center text-xs tabular-nums">
              <div className="rounded-xl bg-canvas px-2 py-1.5">
                <div className="text-[10px] text-ink-muted">技能</div>
                <div className="font-semibold text-ink-primary">{weights.skill}%</div>
              </div>
              <div className="rounded-xl bg-canvas px-2 py-1.5">
                <div className="text-[10px] text-ink-muted">项目</div>
                <div className="font-semibold text-ink-primary">{weights.project}%</div>
              </div>
              <div className="rounded-xl bg-canvas px-2 py-1.5">
                <div className="text-[10px] text-ink-muted">经验</div>
                <div className="font-semibold text-ink-primary">{weights.experience}%</div>
              </div>
              <div className="rounded-xl bg-canvas px-2 py-1.5">
                <div className="text-[10px] text-ink-muted">学历</div>
                <div className="font-semibold text-ink-primary">{weights.education}%</div>
              </div>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="job-gates-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                硬门槛一票否决条件（触发后 ≤50 分封顶）
              </label>
              <input
                id="job-gates-input"
                type="text"
                value={hardGates}
                onChange={(e) => setHardGates(e.target.value)}
                placeholder="例如：本科及以上学历 · 具备相关岗位实操经验"
                className="apple-input min-h-[38px] w-full px-3.5 text-xs"
              />
            </div>
            <div>
              <label htmlFor="job-redlines-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                风控预警红线词（仅填负向诚信/合规风险词）
              </label>
              <input
                id="job-redlines-input"
                type="text"
                value={redlinesRaw}
                onChange={(e) => setRedlinesRaw(e.target.value)}
                className="apple-input min-h-[38px] w-full px-3.5 text-xs"
              />
            </div>
          </div>

          <DialogFooter className="pt-2">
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
