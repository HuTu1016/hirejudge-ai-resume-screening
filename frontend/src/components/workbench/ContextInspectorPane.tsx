import * as React from 'react'
import {
  ArrowUpRight,
  FileText,
  MessageSquarePlus,
  Plus,
  Search,
  SlidersHorizontal,
  Users,
  X,
} from 'lucide-react'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { formatCandidateLabel, resolveCandidateName } from '@/utils/formatters'
import type {
  CandidateSummary,
  FunnelStats,
  JobProfile,
  PipelineStage,
  RecommendationTier,
} from '@/types/hirejudge'

const STAGE_LABEL: Record<PipelineStage, string> = {
  screened: '初筛待处理',
  interview_invited: '已约面',
  interview_passed: '面试通过',
  interview_rejected: '已淘汰',
  offer_approval: 'Offer 审批中',
  offer_ready: 'Offer 待发',
  offer_sent: 'Offer 已发',
}

const TIER_CLASS: Record<RecommendationTier, string> = {
  强烈推荐: 'good',
  建议复核: 'review',
  不予推荐: 'low',
}

interface ContextInspectorPaneProps {
  open: boolean
  hr: boolean
  activeJob: JobProfile | null
  candidates: CandidateSummary[]
  funnel: FunnelStats | null
  loading: boolean
  onClose: () => void
  onOpenFullView: () => void
  onOpenRules: () => void
  onUpload: () => void
}

/**
 * Codex 风格右侧上下文检视分栏：在对话旁侧实时检视当前岗位候选人排行、漏斗与评估规则，
 * 点击任意候选人可直接打开双栏简历证据核验抽屉或向智能体追问。
 */
export function ContextInspectorPane({
  open,
  hr,
  activeJob,
  candidates,
  funnel,
  loading,
  onClose,
  onOpenFullView,
  onOpenRules,
  onUpload,
}: ContextInspectorPaneProps) {
  const store = useWorkbenchStore()
  const [tab, setTab] = React.useState<'candidates' | 'rules'>('candidates')
  const [searchOpen, setSearchOpen] = React.useState(false)
  const [keyword, setKeyword] = React.useState('')

  const sortedCandidates = React.useMemo(() => {
    const q = keyword.trim().toLowerCase()
    return [...candidates]
      .filter((c) => {
        if (!q) return true
        return [
          c.realName ?? '',
          c.phone ?? '',
          c.email ?? '',
          c.maskedName,
          formatCandidateLabel(c.maskedName),
          c.schoolPlaintext,
          c.aiSummary,
          ...c.matchedSkills,
        ]
          .join(' ')
          .toLowerCase()
          .includes(q)
      })
      .sort((a, b) => (b.overrideScore ?? b.aiScore) - (a.overrideScore ?? a.aiScore))
  }, [candidates, keyword])

  if (!open) return null

  const weights = activeJob?.weights ?? { skill: 40, project: 30, experience: 20, education: 10 }
  const weightItems = [
    { key: 'skill', label: '技能匹配', value: weights.skill },
    { key: 'project', label: '项目深度', value: weights.project },
    { key: 'experience', label: '履历经验', value: weights.experience },
    { key: 'education', label: '教育背景', value: weights.education },
  ]

  return (
    <aside className="inspector-pane" aria-label="岗位上下文检视栏">
      <div className="inspector-head">
        <div className="inspector-tabs" role="tablist" aria-label="上下文视图切换">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'candidates'}
            className={tab === 'candidates' ? 'inspector-tab is-active' : 'inspector-tab'}
            onClick={() => setTab('candidates')}
          >
            <Users size={14} aria-hidden />
            <span>候选人</span>
            {funnel ? <span className="inspector-count">{funnel.totalCount}</span> : null}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'rules'}
            className={tab === 'rules' ? 'inspector-tab is-active' : 'inspector-tab'}
            onClick={() => setTab('rules')}
          >
            <SlidersHorizontal size={14} aria-hidden />
            <span>岗位规则</span>
          </button>
        </div>

        <div className="inspector-head-actions">
          <button
            type="button"
            className="icon-btn"
            title="进入完整候选人工作台"
            aria-label="进入完整候选人工作台"
            onClick={onOpenFullView}
          >
            <ArrowUpRight size={15} aria-hidden />
          </button>
          <button
            type="button"
            className="icon-btn"
            title="收起右侧分栏"
            aria-label="收起右侧分栏"
            onClick={onClose}
          >
            <X size={15} aria-hidden />
          </button>
        </div>
      </div>

      <div className="inspector-subbar">
        <div className="inspector-subbar-meta">
          <span className="inspector-job-title" title={activeJob?.title ?? '未选择岗位'}>
            {activeJob?.title ?? '未选择岗位'}
          </span>
          {funnel && (
            <span className="inspector-diff-stats" aria-label="推荐统计">
              <span className="stat-pos">+{funnel.recommendedCount} 推荐</span>
              <span className="stat-mid">{funnel.reviewCount} 复核</span>
              {funnel.quarantinedCount > 0 && (
                <span className="stat-neg">-{funnel.quarantinedCount} 隔离</span>
              )}
            </span>
          )}
        </div>
        <div className="inspector-head-actions">
          {tab === 'candidates' && (
            <button
              type="button"
              className={searchOpen ? 'icon-btn is-active' : 'icon-btn'}
              title="搜索候选人"
              aria-label="搜索当前岗位候选人"
              aria-pressed={searchOpen}
              onClick={() => {
                setSearchOpen((v) => !v)
                if (searchOpen) setKeyword('')
              }}
            >
              <Search size={14} aria-hidden />
            </button>
          )}
          {hr && (
            <button
              type="button"
              className="icon-btn"
              title="批量上传简历"
              aria-label="批量上传简历"
              onClick={onUpload}
            >
              <Plus size={15} aria-hidden />
            </button>
          )}
        </div>
      </div>

      {tab === 'candidates' && searchOpen && (
        <div className="inspector-search">
          <input
            type="search"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="筛选候选人编号、院校或技能…"
            aria-label="筛选候选人编号、院校或技能"
            autoFocus
          />
        </div>
      )}

      <div className="inspector-body">
        {tab === 'candidates' ? (
          loading ? (
            <p className="inspector-empty" role="status">
              正在加载候选人数据…
            </p>
          ) : !activeJob ? (
            <p className="inspector-empty">请先在左侧选择一个招聘岗位。</p>
          ) : sortedCandidates.length === 0 ? (
            <div className="inspector-empty">
              <p>{candidates.length ? '未找到匹配筛选条件的候选人。' : '当前岗位暂无候选人记录。'}</p>
              {hr && candidates.length === 0 && (
                <button type="button" className="button mt-3" onClick={onUpload}>
                  上传简历开始筛选
                </button>
              )}
            </div>
          ) : (
            <ul className="inspector-list">
              {sortedCandidates.map((person) => {
                const finalScore = person.overrideScore ?? person.aiScore
                const stage = STAGE_LABEL[person.pipelineStage ?? 'screened']
                const tierCls = TIER_CLASS[person.tier] ?? ''
                const displayName = resolveCandidateName(person.realName, person.maskedName)
                return (
                  <li key={person.id} className="inspector-row">
                    <button
                      type="button"
                      className="inspector-row-main"
                      onClick={() => store.openDrawer(person.id)}
                    >
                      <div className="inspector-row-top">
                        <span className="inspector-name">{displayName}</span>
                        <span className={`tier ${tierCls}`}>{person.tier}</span>
                        <span className="inspector-score">{finalScore}</span>
                      </div>
                      <p className="inspector-meta">
                        <span>{person.schoolPlaintext || '院校信息待补充'}</span>
                        <span aria-hidden>·</span>
                        <span>{stage}</span>
                      </p>
                      {person.matchedSkills.length > 0 && (
                        <div className="inspector-tags">
                          {person.matchedSkills.slice(0, 4).map((skill) => (
                            <span key={skill} className="inspector-tag">
                              {skill}
                            </span>
                          ))}
                        </div>
                      )}
                    </button>
                    <button
                      type="button"
                      className="inspector-ask-btn"
                      title={`向智能体追问 ${displayName}`}
                      aria-label={`向智能体追问 ${displayName}`}
                      onClick={() =>
                        store.openCopilotWithPrompt(
                          `详细分析 ${formatCandidateLabel(person.maskedName)}（${displayName}）的简历原文依据、匹配亮点与面试核实建议。`
                        )
                      }
                    >
                      <MessageSquarePlus size={14} aria-hidden />
                    </button>
                  </li>
                )
              })}
            </ul>
          )
        ) : !activeJob ? (
          <p className="inspector-empty">请先在左侧选择一个招聘岗位。</p>
        ) : (
          <div className="inspector-rules">
            <section className="inspector-card">
              <div className="inspector-card-head">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <SlidersHorizontal size={13} aria-hidden />
                  四维评分权重
                </span>
                {hr && (
                  <button type="button" className="link" onClick={onOpenRules}>
                    调整权重
                  </button>
                )}
              </div>
              <div className="inspector-weight-list">
                {weightItems.map((item) => (
                  <div key={item.key} className="inspector-weight-row">
                    <span>{item.label}</span>
                    <div className="inspector-weight-bar" aria-hidden>
                      <span style={{ width: `${Math.min(100, Math.max(0, item.value))}%` }} />
                    </div>
                    <strong className="number">{item.value}%</strong>
                  </div>
                ))}
              </div>
            </section>

            <section className="inspector-card">
              <div className="inspector-card-head">
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <FileText size={13} aria-hidden />
                  核心考察能力
                </span>
              </div>
              {activeJob.capabilities.length > 0 ? (
                <div className="inspector-tags p-3">
                  {activeJob.capabilities.map((cap) => (
                    <span key={cap} className="inspector-tag">
                      {cap}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="inspector-card-empty">暂未配置核心能力标签</p>
              )}
            </section>

            {activeJob.hardGatesSummary && (
              <section className="inspector-card">
                <div className="inspector-card-head">
                  <span className="font-medium">硬门槛条件</span>
                </div>
                <p className="inspector-jd-text">{activeJob.hardGatesSummary}</p>
              </section>
            )}

            {activeJob.redlineKeywords.length > 0 && (
              <section className="inspector-card">
                <div className="inspector-card-head">
                  <span className="font-medium">风控红线词</span>
                </div>
                <div className="inspector-tags p-3">
                  {activeJob.redlineKeywords.map((kw) => (
                    <span key={kw} className="inspector-tag is-warn">
                      {kw}
                    </span>
                  ))}
                </div>
              </section>
            )}
          </div>
        )}
      </div>
    </aside>
  )
}
