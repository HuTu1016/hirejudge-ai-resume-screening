import * as React from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Briefcase, Sparkles, AlertTriangle, RotateCcw, SlidersHorizontal, Users } from 'lucide-react'
import {
  createJob,
  fetchJobMembers,
  fetchUsers,
  parseJobDescription,
  recalculateJobWeights,
  updateJob,
  updateJobMembers,
} from '@/api/hirejudge'
import { DIMENSION_HINTS, DIMENSION_LABELS } from '@/constants/labels'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { DimensionWeights, UserItem } from '@/types/hirejudge'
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

const DEFAULT_WEIGHTS: DimensionWeights = {
  skill: 40,
  project: 30,
  experience: 20,
  education: 10,
}

const DEFAULT_REDLINES = '简历造假, 竞业限制未解除'

const WEIGHT_FIELDS: Array<{ key: keyof DimensionWeights; label: string; hint: string }> = [
  { key: 'skill', label: DIMENSION_LABELS.skill, hint: DIMENSION_HINTS.skill },
  { key: 'project', label: DIMENSION_LABELS.project, hint: DIMENSION_HINTS.project },
  { key: 'experience', label: DIMENSION_LABELS.experience, hint: DIMENSION_HINTS.experience },
  { key: 'education', label: DIMENSION_LABELS.education, hint: DIMENSION_HINTS.education },
]

const JOB_TEMPLATES: JobTemplatePreset[] = [
  {
    id: 'blank',
    label: '空白自定义',
    title: '',
    department: '',
    description: '',
    capabilities: '',
    hardGates: '',
    redlines: DEFAULT_REDLINES,
    weights: { ...DEFAULT_WEIGHTS },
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
    redlines: DEFAULT_REDLINES,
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
    capabilities: 'Java/Python, 高并发架构, PostgreSQL, Redis, Docker, 性能优化',
    hardGates: '本科及以上学历 · 具备服务端工程研发与系统落地经验',
    redlines: DEFAULT_REDLINES,
    weights: { skill: 45, project: 25, experience: 15, education: 15 },
  },
]

function normalizeWeightsToInt(raw: DimensionWeights): DimensionWeights {
  const keys: Array<keyof DimensionWeights> = ['skill', 'project', 'experience', 'education']
  const clamped = keys.map((k) => Math.max(0, Math.min(100, Math.round(Number(raw[k]) || 0))))
  const sum = clamped.reduce((acc, v) => acc + v, 0)
  if (sum <= 0) {
    return { ...DEFAULT_WEIGHTS }
  }
  const scaled = clamped.map((v) => (v * 100) / sum)
  const floors = scaled.map((v) => Math.floor(v))
  let remain = 100 - floors.reduce((acc, v) => acc + v, 0)
  const order = scaled
    .map((v, idx) => ({ idx, frac: v - floors[idx] }))
    .sort((a, b) => b.frac - a.frac)
  for (let i = 0; i < remain; i += 1) {
    floors[order[i % order.length].idx] += 1
  }
  // 确保最多只有 1 个维度为 0（满足后端校验约束）
  while (floors.filter((v) => v === 0).length > 1) {
    const zeroIdx = floors.indexOf(0)
    const maxVal = Math.max(...floors)
    const maxIdx = floors.indexOf(maxVal)
    if (maxVal <= 5 || maxIdx === zeroIdx) break
    floors[zeroIdx] = 5
    floors[maxIdx] -= 5
  }
  return {
    skill: floors[0],
    project: floors[1],
    experience: floors[2],
    education: floors[3],
  }
}

/**
 * 联动配平四维权重：用户修改任一维度为 nextVal 时，系统自动按比例分配剩余 (100 - nextVal) 给其余三项，
 * 并确保总和恒为 100 且最多 1 项为 0，永远不让用户手工做加减算术。
 */
function rebalanceWeightsOnChange(
  prev: DimensionWeights,
  changedKey: keyof DimensionWeights,
  rawNextVal: number
): DimensionWeights {
  const keys: Array<keyof DimensionWeights> = ['skill', 'project', 'experience', 'education']
  const clampedVal = Math.max(0, Math.min(90, Math.round(rawNextVal)))
  const others = keys.filter((k) => k !== changedKey)
  const remaining = 100 - clampedVal
  const otherSum = others.reduce((acc, k) => acc + Math.max(0, prev[k]), 0)

  const allocated: number[] = []
  if (otherSum <= 0) {
    const base = Math.floor(remaining / others.length)
    let rem = remaining - base * others.length
    for (let i = 0; i < others.length; i += 1) {
      allocated.push(base + (rem > 0 ? 1 : 0))
      if (rem > 0) rem -= 1
    }
  } else {
    const scaled = others.map((k) => (Math.max(0, prev[k]) * remaining) / otherSum)
    const floors = scaled.map((v) => Math.floor(v))
    let rem = remaining - floors.reduce((a, b) => a + b, 0)
    const order = scaled
      .map((v, idx) => ({ idx, frac: v - floors[idx] }))
      .sort((a, b) => b.frac - a.frac)
    for (let i = 0; i < rem; i += 1) {
      floors[order[i % order.length].idx] += 1
    }
    allocated.push(...floors)
  }

  const next: DimensionWeights = { ...prev, [changedKey]: clampedVal }
  others.forEach((k, idx) => {
    next[k] = allocated[idx]
  })
  return normalizeWeightsToInt(next)
}

export function JobCreateDialog({ hasAnyOverrides = false }: { hasAnyOverrides?: boolean }) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    jobCreateDialogOpen,
    editingJob,
    setJobCreateDialogOpen,
    setActiveJobId,
    showToast,
  } = useWorkbenchStore()

  const isEditMode = Boolean(editingJob)

  const [activePreset, setActivePreset] = React.useState<string>('blank')
  const [title, setTitle] = React.useState('')
  const [department, setDepartment] = React.useState('')
  const [description, setDescription] = React.useState('')
  const [prevDescBeforeAi, setPrevDescBeforeAi] = React.useState<string | null>(null)
  const [capsRaw, setCapsRaw] = React.useState('')
  const [hardGates, setHardGates] = React.useState('')
  const [redlinesRaw, setRedlinesRaw] = React.useState(DEFAULT_REDLINES)
  const [weights, setWeights] = React.useState<DimensionWeights>({ ...DEFAULT_WEIGHTS })
  const [isParsing, setIsParsing] = React.useState(false)
  const [isSaving, setIsSaving] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [assignableUsers, setAssignableUsers] = React.useState<UserItem[]>([])
  const [selectedMemberIds, setSelectedMemberIds] = React.useState<string[]>([])
  const [preserveOverrides, setPreserveOverrides] = React.useState(true)

  React.useEffect(() => {
    if (!jobCreateDialogOpen) return
    let cancelled = false
    void fetchUsers({ roleMode: role, viewEpoch })
      .then((list) => {
        if (!cancelled) {
          setAssignableUsers(
            list.filter((u) => u.isActive && (u.role === 'interviewer' || u.role === 'approver'))
          )
        }
      })
      .catch(() => {})
    if (editingJob) {
      void fetchJobMembers(editingJob.id, { roleMode: role, viewEpoch })
        .then((members) => {
          if (!cancelled) setSelectedMemberIds(members.map((m) => m.userId))
        })
        .catch(() => {})
    } else {
      setSelectedMemberIds([])
    }
    return () => {
      cancelled = true
    }
  }, [jobCreateDialogOpen, editingJob, role, viewEpoch])

  React.useEffect(() => {
    if (!jobCreateDialogOpen) return
    setErrorMsg(null)
    setPrevDescBeforeAi(null)
    setPreserveOverrides(true)
    if (editingJob) {
      setActivePreset('blank')
      setTitle(editingJob.title ?? '')
      setDepartment(editingJob.department ?? '')
      setDescription(editingJob.description ?? '')
      setCapsRaw((editingJob.capabilities ?? []).join(', '))
      setHardGates(editingJob.hardGatesSummary ?? '')
      setRedlinesRaw(
        editingJob.redlineKeywords && editingJob.redlineKeywords.length > 0
          ? editingJob.redlineKeywords.join(', ')
          : DEFAULT_REDLINES
      )
      setWeights(normalizeWeightsToInt(editingJob.weights ?? DEFAULT_WEIGHTS))
    } else {
      setActivePreset('blank')
      setTitle('')
      setDepartment('')
      setDescription('')
      setCapsRaw('')
      setHardGates('')
      setRedlinesRaw(DEFAULT_REDLINES)
      setWeights({ ...DEFAULT_WEIGHTS })
    }
  }, [jobCreateDialogOpen, editingJob])

  const applyPreset = (preset: JobTemplatePreset) => {
    setActivePreset(preset.id)
    setTitle(preset.title)
    setDepartment(preset.department)
    setDescription(preset.description)
    setPrevDescBeforeAi(null)
    setCapsRaw(preset.capabilities)
    setHardGates(preset.hardGates)
    setRedlinesRaw(preset.redlines)
    setWeights({ ...preset.weights })
    setErrorMsg(null)
  }

  const splitCsv = (raw: string) =>
    raw
      .split(/[\n,，、]+/)
      .map((s) => s.trim())
      .filter(Boolean)

  const handleWeightChange = (key: keyof DimensionWeights, rawVal: string | number) => {
    const parsed = typeof rawVal === 'number' ? rawVal : Number.parseInt(rawVal, 10)
    const nextVal = Number.isNaN(parsed) ? 0 : Math.max(0, Math.min(90, parsed))
    setWeights((prev) => rebalanceWeightsOnChange(prev, key, nextVal))
    setErrorMsg(null)
  }

  const handleParseJd = async () => {
    setErrorMsg(null)
    const trimmedTitle = title.trim()
    const trimmedDesc = description.trim()
    if (trimmedTitle.length < 2 && trimmedDesc.length < 4) {
      setErrorMsg('请先填写岗位名称（至少 2 个字）或在下方输入几句岗位要求，AI 将自动对照市场标准生成完整 JD')
      return
    }
    setIsParsing(true)
    try {
      const draft = await parseJobDescription(
        {
          title: trimmedTitle,
          department: department.trim(),
          description: trimmedDesc,
        },
        { roleMode: role, viewEpoch }
      )
      if (!trimmedTitle && draft.title) {
        setTitle(draft.title)
      }
      if (!department.trim() && draft.department) {
        setDepartment(draft.department)
      }
      if (draft.description && draft.description.trim()) {
        setPrevDescBeforeAi(description)
        setDescription(draft.description.trim())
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
      setWeights(normalizeWeightsToInt(draft.weights))
      showToast('已对标市场标准生成完整岗位 JD、能力标签与默认四维权重，您可继续手动微调')
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'AI 生成岗位 JD 与画像失败')
    } finally {
      setIsParsing(false)
    }
  }

  const handleUndoAiDescription = () => {
    if (prevDescBeforeAi === null) return
    setDescription(prevDescBeforeAi)
    setPrevDescBeforeAi(null)
    showToast('已恢复生成前的 JD 文本')
  }

  const weightChanged =
    Boolean(editingJob) &&
    (['skill', 'project', 'experience', 'education'] as const).some(
      (k) => Math.round(editingJob?.weights?.[k] ?? 0) !== Math.round(weights[k])
    )

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (title.trim().length < 2) {
      setErrorMsg('岗位名称至少需要 2 个字符')
      return
    }
    const finalWeights = normalizeWeightsToInt(weights)

    const payload = {
      title: title.trim(),
      department: department.trim() || '综合业务部',
      description: description.trim(),
      capabilities: splitCsv(capsRaw),
      weights: finalWeights,
      hardGatesSummary: hardGates.trim(),
      redlineKeywords: splitCsv(redlinesRaw),
    }

    setIsSaving(true)
    try {
      if (editingJob) {
        const saved = await updateJob(editingJob.id, payload, { roleMode: role, viewEpoch })
        if (weightChanged && hasAnyOverrides && !preserveOverrides) {
          await recalculateJobWeights(
            saved.id,
            { weights: finalWeights, preserveOverrides: false },
            { roleMode: role, viewEpoch }
          )
        }
        if (assignableUsers.length > 0) {
          await updateJobMembers(saved.id, selectedMemberIds, { roleMode: role, viewEpoch }).catch(() => {})
        }
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['jobs'] }),
          queryClient.invalidateQueries({ queryKey: ['candidateFeed'] }),
          queryClient.invalidateQueries({ queryKey: ['candidateDetail'] }),
        ])
        setJobCreateDialogOpen(false)
        showToast(
          weightChanged
            ? `已保存岗位「${saved.title}」并按新权重重算候选人排名`
            : `已保存岗位「${saved.title}」的修改`
        )
      } else {
        const created = await createJob(payload, { roleMode: role, viewEpoch })
        if (selectedMemberIds.length > 0) {
          await updateJobMembers(created.id, selectedMemberIds, { roleMode: role, viewEpoch }).catch(() => {})
        }
        await queryClient.invalidateQueries({ queryKey: ['jobs'] })
        setActiveJobId(created.id)
        setJobCreateDialogOpen(false)
        showToast(`已创建岗位「${created.title}」并切换为当前筛选岗位`)
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : editingJob ? '岗位保存失败' : '岗位创建失败')
    } finally {
      setIsSaving(false)
    }
  }

  return (
    <Dialog open={jobCreateDialogOpen} onOpenChange={setJobCreateDialogOpen}>
      <DialogContent className="w-[740px] max-w-[95vw] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#e4e5e9] bg-[#f4f4f5] text-[#18181b]">
              <Briefcase className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            </span>
            <span>{isEditMode ? '编辑招聘岗位与评估规则' : '新建招聘岗位与智能生成 JD'}</span>
          </DialogTitle>
          <DialogDescription>
            {isEditMode
              ? '可直接编辑岗位名称、JD 正文、核心能力标签、四维评估权重、硬门槛与红线词；也可使用 AI 对标市场标准重新补全 JD。'
              : '支持研发、销售、财务、法务、产品、运营、HR 等全行业岗位；仅填岗位名称或几句要点，即可由 AI 对标市场标准生成完整职责与任职要求。'}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {!isEditMode && (
            <div>
              <div className="mb-2 text-[11px] font-medium text-ink-muted">
                快捷职能参考模板（可直接套用，或选「空白自定义」仅输入岗位名称由 AI 生成）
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
                        ? 'bg-[#18181b] text-white shadow-sm'
                        : 'border border-border-subtle bg-surface/80 text-ink-secondary hover:border-border-control hover:text-ink-primary'
                    )}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {errorMsg && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-2xl border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs text-danger-fg"
            >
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
                placeholder="例如：高级 Java 后端工程师 / 大客户销售经理 / 财务经理"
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
                placeholder="可留空，AI 生成时将按岗位自动推断"
                className="apple-input min-h-[38px] w-full px-3.5 text-xs"
              />
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="job-jd-textarea" className="text-xs font-medium text-ink-secondary">
                岗位职责与任职要求（JD 正文）
              </label>
              <div className="flex items-center gap-1.5">
                {prevDescBeforeAi !== null && (
                  <button
                    type="button"
                    onClick={handleUndoAiDescription}
                    className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-surface px-2.5 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:border-border-control hover:text-ink-primary"
                  >
                    <RotateCcw className="h-3 w-3" aria-hidden="true" />
                    <span>撤销上次生成</span>
                  </button>
                )}
                <Button
                  type="button"
                  size="sm"
                  variant="glass"
                  onClick={handleParseJd}
                  loading={isParsing}
                  className="gap-1.5 text-xs"
                >
                  <Sparkles className="h-3.5 w-3.5 text-[#18181b]" strokeWidth={1.75} aria-hidden="true" />
                  <span>{isParsing ? '正在对标市场生成…' : 'AI 智能生成 JD 与岗位画像'}</span>
                </Button>
              </div>
            </div>
            <textarea
              id="job-jd-textarea"
              rows={6}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="填岗位名称或粘贴几句业务要求，点击右上角「AI 智能生成 JD 与岗位画像」，系统会完整保留您的要求并自动补全岗位职责、能力标签与默认评估权重…"
              className="apple-input w-full rounded-2xl p-3 text-xs leading-relaxed"
            />
          </div>

          <div>
            <label htmlFor="job-caps-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
              核心能力与资质标签（逗号分隔）
            </label>
            <input
              id="job-caps-input"
              type="text"
              value={capsRaw}
              onChange={(e) => setCapsRaw(e.target.value)}
              placeholder="由 AI 自动提炼或手动编辑核心技能、工具与资质证书词"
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

          {/* 高级筛选规则与协作授权（新建时默认自动配置并折叠，编辑时展开） */}
          <details
            open={isEditMode}
            className="rounded-2xl border border-border-subtle bg-surface/80 px-3.5 py-3"
          >
            <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 text-xs font-medium text-ink-primary">
              <span className="inline-flex items-center gap-1.5">
                <SlidersHorizontal className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                <span>评估权重、门槛与协作授权</span>
              </span>
              <span className="text-[11px] font-normal text-ink-muted">
                技能 {weights.skill}% · 项目 {weights.project}% · 经验 {weights.experience}% · 学历 {weights.education}%（拖动自动配平）
              </span>
            </summary>

            <div className="mt-3 space-y-3 border-t border-border-subtle pt-3">
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                {WEIGHT_FIELDS.map(({ key, label, hint }) => (
                  <div
                    key={key}
                    className="rounded-xl border border-border-subtle/80 bg-canvas px-2.5 py-2"
                  >
                    <div className="mb-1.5 flex items-center justify-between gap-1">
                      <label
                        htmlFor={`job-weight-${key}`}
                        className="text-xs font-medium text-ink-primary"
                        title={hint}
                      >
                        {label}
                      </label>
                      <div className="flex items-center gap-0.5">
                        <input
                          id={`job-weight-${key}`}
                          type="number"
                          min={0}
                          max={90}
                          step={1}
                          value={weights[key]}
                          aria-label={`${label}权重百分比`}
                          onChange={(e) => handleWeightChange(key, e.target.value)}
                          className="w-12 rounded-md border border-border-subtle bg-surface px-1.5 py-0.5 text-right font-mono text-xs font-semibold text-ink-primary tabular-nums outline-none focus:border-[#18181b]"
                        />
                        <span className="text-[11px] text-ink-muted">%</span>
                      </div>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={90}
                      step={1}
                      value={weights[key]}
                      aria-label={`${label}权重滑块`}
                      onChange={(e) => handleWeightChange(key, Number(e.target.value))}
                      className="h-1.5 w-full cursor-pointer accent-[#18181b]"
                    />
                    <div className="mt-1 truncate text-[10px] text-ink-muted">{hint}</div>
                  </div>
                ))}
              </div>

              {isEditMode && weightChanged && hasAnyOverrides && (
                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-border-subtle bg-canvas px-3 py-2 text-xs text-ink-primary">
                  <input
                    type="checkbox"
                    checked={preserveOverrides}
                    onChange={(e) => setPreserveOverrides(e.target.checked)}
                    className="h-4 w-4 accent-[#18181b]"
                  />
                  <span>重算排名时保留已有人工校准分（取消勾选将按新权重全部重评）</span>
                </label>
              )}

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="job-gates-input" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                    硬门槛条件（未满足时总分封顶 ≤50 分）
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
                    风险提示词（仅填负向诚信或合规风险词）
                  </label>
                  <input
                    id="job-redlines-input"
                    type="text"
                    value={redlinesRaw}
                    onChange={(e) => setRedlinesRaw(e.target.value)}
                    placeholder="例如：简历造假, 竞业限制未解除"
                    className="apple-input min-h-[38px] w-full px-3.5 text-xs"
                  />
                </div>
              </div>

              {assignableUsers.length > 0 && (
                <div className="rounded-xl border border-border-subtle bg-canvas px-3 py-2.5">
                  <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-ink-primary">
                    <Users className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                    <span>岗位协作成员（勾选可查看该岗位的面试官与审批主管）</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {assignableUsers.map((u) => {
                      const checked = selectedMemberIds.includes(u.id)
                      return (
                        <button
                          key={u.id}
                          type="button"
                          onClick={() =>
                            setSelectedMemberIds((prev) =>
                              prev.includes(u.id) ? prev.filter((id) => id !== u.id) : [...prev, u.id]
                            )
                          }
                          className={cn(
                            'rounded-full border px-3 py-1 text-xs transition-colors',
                            checked
                              ? 'border-[#18181b] bg-[#18181b] text-white'
                              : 'border-border-subtle bg-surface text-ink-secondary hover:border-border-control hover:text-ink-primary'
                          )}
                        >
                          {u.displayName}（{u.role === 'approver' ? '审批主管' : '面试官'}）
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>
          </details>

          <DialogFooter className="pt-2">
            <Button type="button" variant="ghost" onClick={() => setJobCreateDialogOpen(false)}>
              取消
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={isSaving}
              disabled={isParsing}
              className="!bg-[#18181b] !text-white hover:!bg-[#27272a]"
            >
              {isEditMode ? '保存岗位修改' : '确认创建岗位'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
