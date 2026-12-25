import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Brain,
  Check,
  Download,
  FileCode2,
  History,
  Play,
  Plus,
  RotateCcw,
  Save,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
  Wand2,
} from 'lucide-react'
import {
  createPersonalRule,
  deletePersonalRule,
  downloadPersonalDotZip,
  fetchPersonalProfile,
  fetchPersonalRules,
  fetchPersonalRuleTemplates,
  generateConstitutionDraft,
  importPersonalDotFile,
  previewChatWithConstitution,
  rollbackPersonalProfile,
  updatePersonalProfile,
  updatePersonalRule,
} from '@/api/personal'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkbenchStore } from '@/stores/workbench-store'
import type { PersonalRuleApplyMode, PersonalRuleItem, PersonalRuleKind, PersonalRuleTemplate } from '@/types/personal'

type RulesTab = 'constitution' | 'rules' | 'commands' | 'habits'

const SCENE_OPTIONS = [
  { value: 'chat', label: 'AI 搭档对话' },
  { value: 'study', label: '学习工坊' },
  { value: 'todo', label: '待办与目标规划' },
] as const

const APPLY_MODE_LABELS: Record<PersonalRuleApplyMode, string> = {
  always: '始终生效',
  scene: '按场景自动启用',
  manual: '手动 @ 召唤',
}

/**
 * 我的规则（类 Codex AGENTS.md + Cursor .cursor/rules/*.mdc + /commands + Memories 定制中心）：
 * - 严格仅在「高瑞杰的工作台」内部全链路生效；
 * - 支持直接编辑/粘贴原生 .md、3 句话向导生成、历史快照一键回滚、右侧实时试聊验证、以及 .md/.mdc/.zip 双向导入导出。
 */
export function PersonalRulesView() {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast, registerObjectUrl } = useWorkbenchStore()
  const ctx = { roleMode: role, viewEpoch }

  const [tab, setTab] = React.useState<RulesTab>('constitution')
  const [draftMd, setDraftMd] = React.useState('')
  const [constEnabled, setConstEnabled] = React.useState(true)
  const [dirty, setDirty] = React.useState(false)
  const [savingConst, setSavingConst] = React.useState(false)

  // 实时试聊验证舱
  const [testPrompt, setTestPrompt] = React.useState('请用 3 句话向我解释什么是分布式一致性里的 Raft 选举，并按我的个人规则回答。')
  const [previewReply, setPreviewReply] = React.useState<string | null>(null)
  const [previewMeta, setPreviewMeta] = React.useState<string | null>(null)
  const [previewBusy, setPreviewBusy] = React.useState(false)

  // 3 句话向导生成弹窗
  const [wizardOpen, setWizardOpen] = React.useState(false)
  const [wizRole, setWizRole] = React.useState('')
  const [wizStyle, setWizStyle] = React.useState('')
  const [wizTaboo, setWizTaboo] = React.useState('')
  const [wizBusy, setWizBusy] = React.useState(false)

  // 版本快照弹窗
  const [historyOpen, setHistoryOpen] = React.useState(false)
  const [rollbackBusy, setRollbackBusy] = React.useState(false)

  // 模板库弹窗
  const [templatesOpen, setTemplatesOpen] = React.useState(false)

  // 新增/编辑规则或指令弹窗
  const [editorOpen, setEditorOpen] = React.useState(false)
  const [editingItem, setEditingItem] = React.useState<PersonalRuleItem | null>(null)
  const [editorKind, setEditorKind] = React.useState<PersonalRuleKind>('rule')
  const [edName, setEdName] = React.useState('')
  const [edSlug, setEdSlug] = React.useState('')
  const [edDesc, setEdDesc] = React.useState('')
  const [edContent, setEdContent] = React.useState('')
  const [edMode, setEdMode] = React.useState<PersonalRuleApplyMode>('scene')
  const [edScenes, setEdScenes] = React.useState<string[]>(['chat'])
  const [edAliases, setEdAliases] = React.useState('')
  const [edSaving, setEdSaving] = React.useState(false)

  // 快速新增个人习惯
  const [newHabitText, setNewHabitText] = React.useState('')
  const [savingHabit, setSavingHabit] = React.useState(false)
  const [hiddenIds, setHiddenIds] = React.useState<string[]>([])

  const importFileRef = React.useRef<HTMLInputElement>(null)

  const profileQuery = useQuery({
    queryKey: ['personalProfile', viewEpoch],
    queryFn: ({ signal }) => fetchPersonalProfile({ ...ctx, signal }),
  })

  const rulesQuery = useQuery({
    queryKey: ['personalRulesList', 'all', viewEpoch],
    queryFn: ({ signal }) => fetchPersonalRules({ ...ctx, signal }),
  })

  const templatesQuery = useQuery({
    queryKey: ['personalRuleTemplates', viewEpoch],
    enabled: templatesOpen,
    queryFn: ({ signal }) => fetchPersonalRuleTemplates({ ...ctx, signal }),
  })

  React.useEffect(() => {
    if (profileQuery.data && !dirty) {
      setDraftMd(profileQuery.data.constitutionMd)
      setConstEnabled(profileQuery.data.constitutionEnabled)
    }
  }, [profileQuery.data, dirty])

  const allItems = (rulesQuery.data ?? []).filter((item) => !hiddenIds.includes(item.id))
  const rulePacks = allItems.filter((item) => item.kind === 'rule')
  const commands = allItems.filter((item) => item.kind === 'command')
  const habits = allItems.filter((item) => item.kind === 'habit')

  function invalidateAllRules() {
    void queryClient.invalidateQueries({ queryKey: ['personalProfile'] })
    void queryClient.invalidateQueries({ queryKey: ['personalRulesList'] })
    void queryClient.invalidateQueries({ queryKey: ['personalActiveRules'] })
    void queryClient.invalidateQueries({ queryKey: ['personalOverview'] })
  }

  async function handleSaveConstitution(note?: string) {
    setSavingConst(true)
    try {
      const updated = await updatePersonalProfile(
        {
          constitutionMd: draftMd,
          constitutionEnabled: constEnabled,
          versionNote: note || '手动编辑保存',
        },
        ctx
      )
      setDraftMd(updated.constitutionMd)
      setConstEnabled(updated.constitutionEnabled)
      setDirty(false)
      invalidateAllRules()
      showToast(`个人宪章 ME.md 已保存（v${updated.version}），将在本工作台自动生效`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存个人宪章失败')
    } finally {
      setSavingConst(false)
    }
  }

  async function handleToggleConstitutionEnabled(next: boolean) {
    setConstEnabled(next)
    try {
      await updatePersonalProfile({ constitutionEnabled: next }, ctx)
      invalidateAllRules()
      showToast(next ? '已开启个人宪章 ME.md' : '已暂停个人宪章 ME.md')
    } catch (err) {
      setConstEnabled(!next)
      showToast(err instanceof Error ? err.message : '切换宪章状态失败')
    }
  }

  async function handleRollback(version: number) {
    setRollbackBusy(true)
    try {
      const updated = await rollbackPersonalProfile(version, ctx)
      setDraftMd(updated.constitutionMd)
      setDirty(false)
      setHistoryOpen(false)
      invalidateAllRules()
      showToast(`已回滚 ME.md 至 v${version}（当前最新版本 v${updated.version}）`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '回滚历史版本失败')
    } finally {
      setRollbackBusy(false)
    }
  }

  async function handleGenerateWizard(e: React.FormEvent) {
    e.preventDefault()
    if (!wizRole.trim() || !wizStyle.trim() || !wizTaboo.trim()) {
      showToast('请把 3 句话简单填完，AI 才能为你量身生成 ME.md')
      return
    }
    setWizBusy(true)
    try {
      const res = await generateConstitutionDraft(
        { roleBackground: wizRole, communicationStyle: wizStyle, taboosAndGoals: wizTaboo },
        ctx
      )
      setDraftMd(res.constitutionMd)
      setDirty(true)
      setWizardOpen(false)
      showToast('已生成个性化 ME.md 草案，可先在右侧试聊验证后再点击保存')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '生成宪章草案失败')
    } finally {
      setWizBusy(false)
    }
  }

  async function handleRunPreviewChat(e: React.FormEvent) {
    e.preventDefault()
    if (!testPrompt.trim()) return
    setPreviewBusy(true)
    try {
      const res = await previewChatWithConstitution(
        { draftConstitutionMd: draftMd, testPrompt: testPrompt.trim(), scene: 'chat' },
        ctx
      )
      setPreviewReply(res.reply)
      setPreviewMeta(`试跑模型：${res.modelSlot} · 已套用草稿 ${res.usedDraftChars} 字`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '试聊验证失败')
    } finally {
      setPreviewBusy(false)
    }
  }

  function openNewRuleEditor(kind: PersonalRuleKind) {
    setEditingItem(null)
    setEditorKind(kind)
    setEdName('')
    setEdSlug('')
    setEdDesc('')
    setEdContent('')
    setEdMode(kind === 'command' ? 'manual' : 'scene')
    setEdScenes(['study'])
    setEdAliases('')
    setEditorOpen(true)
  }

  function openEditRuleItem(item: PersonalRuleItem) {
    setEditingItem(item)
    setEditorKind(item.kind)
    setEdName(item.name)
    setEdSlug(item.slug)
    setEdDesc(item.description)
    setEdContent(item.contentMd)
    setEdMode(item.applyMode)
    setEdScenes(item.scenes.length ? item.scenes : ['chat'])
    setEdAliases(item.aliases.join(', '))
    setEditorOpen(true)
  }

  async function handleSaveRuleEditor(e: React.FormEvent) {
    e.preventDefault()
    if (!edName.trim() || edContent.trim().length < 2) {
      showToast('请填写规则名称与 Markdown 指令正文')
      return
    }
    setEdSaving(true)
    const aliasesList = edAliases
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    try {
      if (editingItem) {
        await updatePersonalRule(
          editingItem.id,
          {
            name: edName.trim(),
            slug: edSlug.trim() || undefined,
            description: edDesc.trim(),
            contentMd: edContent.trim(),
            applyMode: editorKind === 'command' ? 'manual' : edMode,
            scenes: edMode === 'scene' ? edScenes : [],
            aliases: aliasesList,
          },
          ctx
        )
        showToast(`已更新「${edName.trim()}」`)
      } else {
        await createPersonalRule(
          {
            kind: editorKind,
            name: edName.trim(),
            slug: edSlug.trim() || undefined,
            description: edDesc.trim(),
            contentMd: edContent.trim(),
            applyMode: editorKind === 'command' ? 'manual' : edMode,
            scenes: edMode === 'scene' ? edScenes : [],
            aliases: aliasesList,
            enabled: true,
          },
          ctx
        )
        showToast(`已创建「${edName.trim()}」并立即生效`)
      }
      setEditorOpen(false)
      invalidateAllRules()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存规则失败')
    } finally {
      setEdSaving(false)
    }
  }

  async function handleToggleItem(item: PersonalRuleItem) {
    try {
      await updatePersonalRule(item.id, { enabled: !item.enabled }, ctx)
      invalidateAllRules()
      showToast(!item.enabled ? `已启用「${item.name}」` : `已暂停「${item.name}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换失败')
    }
  }

  function handleDeleteWithUndo(item: PersonalRuleItem) {
    if (hiddenIds.includes(item.id)) return
    setHiddenIds((prev) => [...prev, item.id])
    let cancelled = false
    showToast(`已移除「${item.name}」`, {
      durationMs: 6000,
      onExpire: () => {
        if (cancelled) return
        void deletePersonalRule(item.id, ctx)
          .then(() => invalidateAllRules())
          .catch((err) => {
            setHiddenIds((prev) => prev.filter((id) => id !== item.id))
            showToast(err instanceof Error ? err.message : '删除失败')
          })
      },
      action: {
        label: '撤销',
        onAction: () => {
          cancelled = true
          setHiddenIds((prev) => prev.filter((id) => id !== item.id))
          showToast(`已恢复「${item.name}」`)
        },
      },
    })
  }

  async function handleAddHabit(e: React.FormEvent) {
    e.preventDefault()
    const txt = newHabitText.trim()
    if (txt.length < 4) {
      showToast('请用一句自然语言描述你的个人习惯（至少 4 个字）')
      return
    }
    setSavingHabit(true)
    try {
      await createPersonalRule(
        {
          kind: 'habit',
          name: txt.slice(0, 28),
          description: '手动添加的个人习惯',
          contentMd: txt,
          applyMode: 'always',
          source: 'manual',
          enabled: true,
        },
        ctx
      )
      setNewHabitText('')
      invalidateAllRules()
      showToast('已记住该条个人习惯，对话与学习时将自动遵循')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存习惯失败')
    } finally {
      setSavingHabit(false)
    }
  }

  async function handleApplyTemplate(tpl: PersonalRuleTemplate) {
    try {
      if (tpl.kind === 'constitution') {
        setDraftMd(tpl.contentMd)
        setDirty(true)
        setTab('constitution')
        setTemplatesOpen(false)
        showToast('已载入 ME.md 模板到编辑器，点击「保存宪章」即可生效')
        return
      }
      await createPersonalRule(
        {
          kind: tpl.kind,
          name: tpl.name,
          slug: tpl.slug,
          description: tpl.description,
          contentMd: tpl.contentMd,
          applyMode: tpl.applyMode,
          scenes: tpl.scenes,
          aliases: tpl.aliases,
          source: 'template',
          enabled: true,
        },
        ctx
      )
      setTemplatesOpen(false)
      setTab(tpl.kind === 'command' ? 'commands' : 'rules')
      invalidateAllRules()
      showToast(`已套用模板「${tpl.name}」`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '套用模板失败')
    }
  }

  function handleImportLocalDotFile(file: File | undefined) {
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const text = typeof reader.result === 'string' ? reader.result : ''
      if (!text.trim()) {
        showToast('文件内容为空，无法导入')
        return
      }
      void importPersonalDotFile({ filename: file.name, contentMd: text, targetKind: 'auto' }, ctx)
        .then((res) => {
          invalidateAllRules()
          if (res.importedAs === 'constitution' && res.profile) {
            setDraftMd(res.profile.constitutionMd)
            setDirty(false)
            setTab('constitution')
            showToast(`已将「${file.name}」导入为个人宪章 ME.md`)
          } else {
            setTab(res.importedAs === 'command' ? 'commands' : 'rules')
            showToast(`已导入「${file.name}」至${res.importedAs === 'command' ? '快捷指令' : '场景规则包'}`)
          }
        })
        .catch((err) => showToast(err instanceof Error ? err.message : '导入规则文件失败'))
    }
    reader.readAsText(file, 'utf-8')
  }

  async function handleExportZip() {
    try {
      const blob = await downloadPersonalDotZip(ctx)
      const url = URL.createObjectURL(blob)
      registerObjectUrl(url)
      const a = document.createElement('a')
      a.href = url
      a.download = 'gaoruijie-dotfiles.zip'
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1500)
      showToast('已导出 Cursor / Codex 兼容个人配置包（.zip）')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '导出配置包失败')
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-[1160px] flex-col gap-5 px-5 py-6">
      {/* 顶栏说明与导入导出 */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[19px] font-semibold tracking-tight text-[#18181b]">
            我的规则 · 个性化 .md 与 Dot 定制中心
          </h1>
          <p className="mt-1 text-[12.5px] text-[#71717a]">
            填入一次约束，本工作台内的 AI 搭档、学习工坊与待办规划自动按你的习惯干活；与企业招聘和其他工作台严格隔离。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={importFileRef}
            type="file"
            accept=".md,.mdc,.txt,.cursorrules"
            className="hidden"
            onChange={(e) => {
              handleImportLocalDotFile(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <button
            type="button"
            onClick={() => setTemplatesOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
          >
            <Sparkles size={13.5} aria-hidden />
            <span>精选模板库</span>
          </button>
          <button
            type="button"
            onClick={() => importFileRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
          >
            <Upload size={13.5} aria-hidden />
            <span>导入 .md / .mdc</span>
          </button>
          <button
            type="button"
            onClick={() => void handleExportZip()}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#e4e5e9] bg-white px-3 py-1.5 text-[12px] font-medium text-[#18181b] transition-colors hover:bg-[#f4f4f5]"
          >
            <Download size={13.5} aria-hidden />
            <span>导出配置包</span>
          </button>
        </div>
      </div>

      {/* 四层导航 Tab */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#e4e5e9] pb-2.5" role="tablist">
        {[
          { id: 'constitution' as const, label: '个人宪章 ME.md', icon: FileCode2, count: constEnabled && draftMd.trim() ? '生效中' : '未启用' },
          { id: 'rules' as const, label: '场景规则包 (.mdc)', icon: Sparkles, count: `${rulePacks.filter((r) => r.enabled).length}/${rulePacks.length}` },
          { id: 'commands' as const, label: '快捷指令 (/skill)', icon: Terminal, count: String(commands.length) },
          { id: 'habits' as const, label: '个人习惯记忆', icon: Brain, count: String(habits.length) },
        ].map((t) => {
          const Icon = t.icon
          const active = tab === t.id
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-medium transition-colors ${
                active
                  ? 'bg-[#18181b] text-white'
                  : 'text-[#52525b] hover:bg-[#f4f4f5] hover:text-[#18181b]'
              }`}
            >
              <Icon size={13.5} aria-hidden />
              <span>{t.label}</span>
              <span
                className={`rounded-full px-1.5 py-0.5 text-[10.5px] leading-none ${
                  active ? 'bg-white/20 text-white' : 'bg-[#f4f4f5] text-[#71717a]'
                }`}
              >
                {t.count}
              </span>
            </button>
          )
        })}
      </div>

      {/* Tab 1: ME.md 个人全局宪章 + 右侧实时试聊验证舱 */}
      {tab === 'constitution' && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.9fr)]">
          <section className="flex flex-col rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-[14px] font-semibold text-[#18181b]">ME.md（个人最高约束）</span>
                <span className="rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[11px] text-[#52525b]">
                  v{profileQuery.data?.version ?? 1}
                </span>
                <button
                  type="button"
                  onClick={() => void handleToggleConstitutionEnabled(!constEnabled)}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                    constEnabled
                      ? 'bg-[#ecfdf5] text-[#047857] ring-1 ring-inset ring-[#a7f3d0]'
                      : 'bg-[#f4f4f5] text-[#71717a]'
                  }`}
                >
                  {constEnabled ? '已开启' : '已暂停'}
                </button>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setWizardOpen(true)}
                  className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-[#fafafa] px-2.5 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                >
                  <Wand2 size={12.5} aria-hidden />
                  <span>3 句话帮我写</span>
                </button>
                <button
                  type="button"
                  onClick={() => setHistoryOpen(true)}
                  className="inline-flex items-center gap-1 rounded-full border border-[#e4e5e9] bg-white px-2.5 py-1 text-[11.5px] font-medium text-[#52525b] hover:bg-[#f4f4f5]"
                >
                  <History size={12.5} aria-hidden />
                  <span>历史版本</span>
                </button>
              </div>
            </div>

            <textarea
              value={draftMd}
              onChange={(e) => {
                setDraftMd(e.target.value)
                setDirty(true)
              }}
              rows={16}
              placeholder={`# 我的个人宪章（ME.md）\n\n写下你的背景、喜欢的回答风格、学习要求与绝对雷区。\n例如：\n- 结论先行，拒绝客套和废话；\n- 讲原理必须给通俗类比和边界反例；\n- 如果我的思路有漏洞请直接指出来。`}
              aria-label="个人宪章 ME.md 正文"
              className="w-full flex-1 resize-y rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-3.5 font-mono text-[12.5px] leading-relaxed text-[#18181b] outline-none transition-colors focus:border-[#18181b] focus:bg-white"
            />

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11.5px] text-[#71717a]">
                当前 {draftMd.length} 字 · {dirty ? '有未保存修改' : '已同步生效'}
              </span>
              <button
                type="button"
                disabled={savingConst}
                onClick={() => void handleSaveConstitution()}
                className="inline-flex items-center gap-1.5 rounded-full bg-[#18181b] px-4 py-1.5 text-[12.5px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-50"
              >
                <Save size={13.5} aria-hidden />
                <span>{savingConst ? '保存中…' : '保存宪章'}</span>
              </button>
            </div>
          </section>

          {/* 右侧：实时试聊验证舱 */}
          <section className="flex flex-col rounded-2xl border border-[#e4e5e9] bg-white p-4">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-[13.5px] font-semibold text-[#18181b]">实时试聊验证舱</h2>
              <span className="text-[11px] text-[#71717a]">无需先保存，直接测草稿</span>
            </div>
            <p className="mb-3 text-[12px] text-[#71717a]">
              发一句测试提问，立即核对 AI 是否乖乖遵守左侧你写的 ME.md 约束。
            </p>
            <form onSubmit={handleRunPreviewChat} className="space-y-2">
              <textarea
                value={testPrompt}
                onChange={(e) => setTestPrompt(e.target.value)}
                rows={3}
                aria-label="试聊测试提问"
                className="w-full rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-2.5 text-[12.5px] text-[#18181b] outline-none focus:border-[#18181b] focus:bg-white"
              />
              <button
                type="submit"
                disabled={previewBusy}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-full border border-[#18181b] bg-[#18181b] px-3 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#27272a] disabled:opacity-50"
              >
                <Play size={12.5} aria-hidden />
                <span>{previewBusy ? '正在套用草稿试跑…' : '用当前草稿试聊一句'}</span>
              </button>
            </form>

            <div className="mt-3 flex-1 rounded-xl border border-[#f0f1f3] bg-[#fafafa] p-3">
              {previewReply ? (
                <div className="space-y-2">
                  {previewMeta && <div className="text-[11px] text-[#71717a]">{previewMeta}</div>}
                  <div className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-[#18181b]">
                    {previewReply}
                  </div>
                </div>
              ) : (
                <div className="flex h-full min-h-[160px] items-center justify-center text-center text-[12px] text-[#a1a1aa]">
                  点击上方按钮，立刻看到套用你 ME.md 后的真实回答效果
                </div>
              )}
            </div>
          </section>
        </div>
      )}

      {/* Tab 2: 场景规则包 (.mdc) */}
      {tab === 'rules' && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-[12.5px] text-[#71717a]">
              按不同场景拆成独立规则文件（类似 Cursor `.cursor/rules/*.mdc`），互不打架；设为「手动 @ 召唤」时在 AI 搭档输入 `@规则名` 即可临时套用。
            </p>
            <button
              type="button"
              onClick={() => openNewRuleEditor('rule')}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
            >
              <Plus size={13.5} aria-hidden />
              <span>新建规则包</span>
            </button>
          </div>

          {rulePacks.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-8 text-center">
              <p className="text-[13px] font-medium text-[#18181b]">还没有场景规则包</p>
              <p className="mt-1 text-[12px] text-[#71717a]">
                你可以新建一条，或点击右上角「精选模板库」一键套用《费曼硬核导师》《防过载排期官》。
              </p>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {rulePacks.map((item) => (
                <article
                  key={item.id}
                  className={`flex flex-col justify-between rounded-2xl border p-4 transition-colors ${
                    item.enabled ? 'border-[#e4e5e9] bg-white' : 'border-[#f0f1f3] bg-[#fafafa] opacity-75'
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-[13.5px] font-semibold text-[#18181b]">{item.name}</h3>
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="rounded-md bg-[#f4f4f5] px-1.5 py-0.5 font-mono text-[#52525b]">
                            @{item.slug}
                          </span>
                          <span className="rounded-md bg-[#eff6ff] px-1.5 py-0.5 text-[#1d4ed8]">
                            {APPLY_MODE_LABELS[item.applyMode]}
                          </span>
                          {item.applyMode === 'scene' &&
                            item.scenes.map((sc) => (
                              <span key={sc} className="rounded-md bg-[#ecfdf5] px-1.5 py-0.5 text-[#047857]">
                                {SCENE_OPTIONS.find((o) => o.value === sc)?.label ?? sc}
                              </span>
                            ))}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleToggleItem(item)}
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                          item.enabled
                            ? 'bg-[#18181b] text-white'
                            : 'border border-[#d4d4d8] bg-white text-[#71717a]'
                        }`}
                      >
                        {item.enabled ? '生效中' : '已暂停'}
                      </button>
                    </div>
                    {item.description && (
                      <p className="mt-2 text-[12px] text-[#52525b]">{item.description}</p>
                    )}
                    <pre className="mt-2.5 max-h-[96px] overflow-hidden whitespace-pre-wrap rounded-xl bg-[#fafafa] p-2.5 font-mono text-[11.5px] text-[#3f3f46]">
                      {item.contentMd}
                    </pre>
                  </div>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => openEditRuleItem(item)}
                      className="rounded-full border border-[#e4e5e9] px-3 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteWithUndo(item)}
                      className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11.5px] text-[#dc2626] hover:bg-[#fef2f2]"
                    >
                      <Trash2 size={12} aria-hidden />
                      <span>删除</span>
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Tab 3: 快捷指令 (/skill) */}
      {tab === 'commands' && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-[12.5px] text-[#71717a]">
              把高频套路写成 `.md` 技能，在「AI 搭档」输入框敲 `/` 即可秒选触发（类似 Cursor `.cursor/commands` 与 Codex `SKILL.md`）。
            </p>
            <button
              type="button"
              onClick={() => openNewRuleEditor('command')}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#18181b] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a]"
            >
              <Plus size={13.5} aria-hidden />
              <span>新建 / 快捷技能</span>
            </button>
          </div>

          {commands.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-8 text-center">
              <p className="text-[13px] font-medium text-[#18181b]">还没有自定义 / 快捷指令</p>
              <p className="mt-1 text-[12px] text-[#71717a]">
                可从「精选模板库」一键导入 `/举一反三`、`/费曼检验`、`/拆解大任务`、`/周复盘`。
              </p>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {commands.map((cmd) => (
                <article key={cmd.id} className="rounded-2xl border border-[#e4e5e9] bg-white p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="rounded-lg bg-[#18181b] px-2 py-0.5 font-mono text-[12px] font-medium text-white">
                          /{cmd.slug || cmd.name}
                        </span>
                        <span className="text-[13.5px] font-semibold text-[#18181b]">{cmd.name}</span>
                      </div>
                      {cmd.description && (
                        <p className="mt-1.5 text-[12px] text-[#52525b]">{cmd.description}</p>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleToggleItem(cmd)}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                        cmd.enabled ? 'bg-[#ecfdf5] text-[#047857]' : 'bg-[#f4f4f5] text-[#71717a]'
                      }`}
                    >
                      {cmd.enabled ? '启用' : '暂停'}
                    </button>
                  </div>
                  <pre className="mt-2.5 max-h-[88px] overflow-hidden whitespace-pre-wrap rounded-xl bg-[#fafafa] p-2.5 font-mono text-[11.5px] text-[#3f3f46]">
                    {cmd.contentMd}
                  </pre>
                  <div className="mt-3 flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => openEditRuleItem(cmd)}
                      className="rounded-full border border-[#e4e5e9] px-3 py-1 text-[11.5px] font-medium text-[#18181b] hover:bg-[#f4f4f5]"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteWithUndo(cmd)}
                      className="rounded-full px-2.5 py-1 text-[11.5px] text-[#dc2626] hover:bg-[#fef2f2]"
                    >
                      删除
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Tab 4: 个人习惯记忆 */}
      {tab === 'habits' && (
        <section className="space-y-4">
          <form onSubmit={handleAddHabit} className="flex gap-2 rounded-2xl border border-[#e4e5e9] bg-white p-3">
            <input
              type="text"
              value={newHabitText}
              onChange={(e) => setNewHabitText(e.target.value)}
              placeholder="用自然语言记一条个人习惯（例：晚上 9 点后只安排轻松阅读，别排烧脑架构任务）…"
              aria-label="新增个人习惯"
              className="flex-1 bg-transparent px-2 text-[13px] text-[#18181b] outline-none placeholder:text-[#a1a1aa]"
            />
            <button
              type="submit"
              disabled={savingHabit}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white hover:bg-[#27272a] disabled:opacity-50"
            >
              <Plus size={13.5} aria-hidden />
              <span>记住这条习惯</span>
            </button>
          </form>

          <p className="text-[12px] text-[#71717a]">
            在「AI 搭档」对话中说“记住：…”也会直接沉淀到这里（附 10 分钟可撤回）；AI 观察到的隐含偏好只会出现轻提议卡，经你点头后才会入库。
          </p>

          {habits.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#d4d4d8] bg-white p-8 text-center text-[12.5px] text-[#71717a]">
              还没有沉淀个人习惯，试试在上方直接输入一条，或在 AI 搭档里说一句“记住：以后先给结论”。
            </div>
          ) : (
            <ul className="space-y-2">
              {habits.map((h) => (
                <li
                  key={h.id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-[#e4e5e9] bg-white px-4 py-3"
                >
                  <div className="min-w-0 flex-1">
                    <p className={`text-[13px] leading-relaxed ${h.enabled ? 'text-[#18181b]' : 'text-[#a1a1aa] line-through'}`}>
                      {h.contentMd}
                    </p>
                    <span className="mt-1 inline-block text-[11px] text-[#71717a]">
                      来源：
                      {h.source === 'explicit_chat'
                        ? '对话中直接记住'
                        : h.source === 'suggested_accepted'
                          ? '采纳 AI 观察提议'
                          : '手动录入'}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleToggleItem(h)}
                      className={`rounded-full px-2.5 py-1 text-[11.5px] font-medium ${
                        h.enabled ? 'bg-[#ecfdf5] text-[#047857]' : 'bg-[#f4f4f5] text-[#71717a]'
                      }`}
                    >
                      {h.enabled ? '生效中' : '已暂停'}
                    </button>
                    <button
                      type="button"
                      aria-label={`删除习惯：${h.name}`}
                      onClick={() => handleDeleteWithUndo(h)}
                      className="rounded-full p-1.5 text-[#71717a] hover:bg-[#fef2f2] hover:text-[#dc2626]"
                    >
                      <Trash2 size={14} aria-hidden />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* 弹窗 1：3 句话向导生成 ME.md */}
      <Dialog open={wizardOpen} onOpenChange={setWizardOpen}>
        <DialogContent className="max-w-[min(92vw,500px)]">
          <DialogHeader>
            <DialogTitle>3 句话生成你的个人宪章 ME.md</DialogTitle>
            <DialogDescription>不需要懂提示词工程，像给新同事交底一样随便写，AI 自动帮你整理成清晰约束。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleGenerateWizard} className="space-y-3">
            <div>
              <label htmlFor="wiz-role" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                1. 你目前的角色与正在主攻的方向
              </label>
              <input
                id="wiz-role"
                value={wizRole}
                onChange={(e) => setWizRole(e.target.value)}
                placeholder="例如：AI 应用工程师，近期在猛攻系统架构和高效学习"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>
            <div>
              <label htmlFor="wiz-style" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                2. 你最喜欢的沟通和辅导方式
              </label>
              <input
                id="wiz-style"
                value={wizStyle}
                onChange={(e) => setWizStyle(e.target.value)}
                placeholder="例如：结论先行、通俗类比、多出反例考我，不要长篇废话"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>
            <div>
              <label htmlFor="wiz-taboo" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                3. 你的沟通雷区或近期核心目标
              </label>
              <input
                id="wiz-taboo"
                value={wizTaboo}
                onChange={(e) => setWizTaboo(e.target.value)}
                placeholder="例如：最烦无脑夸奖和瞎画大饼；每天只聚焦 3 件高价值事"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>
            <DialogFooter>
              <button
                type="button"
                onClick={() => setWizardOpen(false)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={wizBusy}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {wizBusy ? '正在生成…' : '生成 ME.md 草案'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 弹窗 2：历史版本回滚 */}
      <Dialog open={historyOpen} onOpenChange={setHistoryOpen}>
        <DialogContent className="max-w-[min(92vw,520px)]">
          <DialogHeader>
            <DialogTitle>ME.md 历史版本快照</DialogTitle>
            <DialogDescription>每次修改都会自动留存快照，改坏了随时一键退回任意版本。</DialogDescription>
          </DialogHeader>
          <div className="max-h-[360px] space-y-2 overflow-y-auto">
            {(profileQuery.data?.versionHistory ?? []).length === 0 ? (
              <p className="py-6 text-center text-[12.5px] text-[#71717a]">暂无历史快照，修改保存后会自动记录。</p>
            ) : (
              (profileQuery.data?.versionHistory ?? []).map((snap) => (
                <div key={snap.version} className="rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12.5px] font-semibold text-[#18181b]">
                      v{snap.version} · {snap.note || '历史快照'}
                    </span>
                    <button
                      type="button"
                      disabled={rollbackBusy}
                      onClick={() => void handleRollback(snap.version)}
                      className="inline-flex items-center gap-1 rounded-full bg-[#18181b] px-3 py-1 text-[11.5px] font-medium text-white hover:bg-[#27272a]"
                    >
                      <RotateCcw size={11.5} aria-hidden />
                      <span>回滚到此版</span>
                    </button>
                  </div>
                  <pre className="mt-2 max-h-[84px] overflow-hidden whitespace-pre-wrap font-mono text-[11px] text-[#52525b]">
                    {snap.contentMd}
                  </pre>
                </div>
              ))
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* 弹窗 3：精选模板库 */}
      <Dialog open={templatesOpen} onOpenChange={setTemplatesOpen}>
        <DialogContent className="max-w-[min(92vw,680px)]">
          <DialogHeader>
            <DialogTitle>开箱精选 .md / .mdc 模板库</DialogTitle>
            <DialogDescription>点击一键套用后可自由二次修改，零门槛搭出你的个人 AI 规则体系。</DialogDescription>
          </DialogHeader>
          <div className="grid max-h-[420px] gap-2.5 overflow-y-auto sm:grid-cols-2">
            {(templatesQuery.data ?? []).map((tpl) => (
              <div key={tpl.id} className="flex flex-col justify-between rounded-xl border border-[#e4e5e9] bg-white p-3.5">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-semibold text-[#18181b]">{tpl.name}</span>
                    <span className="rounded-md bg-[#f4f4f5] px-1.5 py-0.5 text-[10.5px] text-[#52525b]">
                      {tpl.kind === 'constitution' ? 'ME.md' : tpl.kind === 'command' ? '/指令' : '规则包'}
                    </span>
                  </div>
                  <p className="mt-1 text-[11.5px] leading-relaxed text-[#52525b]">{tpl.description}</p>
                </div>
                <button
                  type="button"
                  onClick={() => void handleApplyTemplate(tpl)}
                  className="mt-3 inline-flex w-full items-center justify-center gap-1 rounded-full border border-[#18181b] bg-[#18181b] px-3 py-1.5 text-[11.5px] font-medium text-white hover:bg-[#27272a]"
                >
                  <Check size={12.5} aria-hidden />
                  <span>一键套用</span>
                </button>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>

      {/* 弹窗 4：新建 / 编辑规则包或快捷技能 */}
      <Dialog open={editorOpen} onOpenChange={setEditorOpen}>
        <DialogContent className="max-w-[min(92vw,580px)]">
          <DialogHeader>
            <DialogTitle>
              {editingItem ? '编辑' : '新建'}
              {editorKind === 'command' ? '快捷指令（/skill）' : '场景规则包（.mdc）'}
            </DialogTitle>
            <DialogDescription>
              {editorKind === 'command'
                ? '保存后在 AI 搭档输入框输入 / 即可秒选触发。'
                : '配置生效方式与 Markdown 约束正文，按需自动或手动挂载。'}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveRuleEditor} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="ed-name" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  名称
                </label>
                <input
                  id="ed-name"
                  value={edName}
                  onChange={(e) => setEdName(e.target.value)}
                  placeholder={editorKind === 'command' ? '例如：举一反三三连击' : '例如：费曼硬核导师'}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
              <div>
                <label htmlFor="ed-slug" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  {editorKind === 'command' ? '斜杠触发词（不含 /）' : '@ 召唤代号（可选）'}
                </label>
                <input
                  id="ed-slug"
                  value={edSlug}
                  onChange={(e) => setEdSlug(e.target.value)}
                  placeholder={editorKind === 'command' ? '例如：举一反三' : '例如：feynman-coach'}
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 font-mono text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
            </div>

            <div>
              <label htmlFor="ed-desc" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                简短说明
              </label>
              <input
                id="ed-desc"
                value={edDesc}
                onChange={(e) => setEdDesc(e.target.value)}
                placeholder="一句话说明这套约束或指令用来做什么"
                className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
              />
            </div>

            {editorKind === 'rule' && (
              <div className="space-y-2 rounded-xl border border-[#e4e5e9] bg-[#fafafa] p-3">
                <div className="text-[12px] font-medium text-[#3f3f46]">生效方式</div>
                <div className="flex flex-wrap gap-2">
                  {(['always', 'scene', 'manual'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setEdMode(m)}
                      className={`rounded-full px-3 py-1 text-[11.5px] font-medium ${
                        edMode === m
                          ? 'bg-[#18181b] text-white'
                          : 'border border-[#d4d4d8] bg-white text-[#52525b]'
                      }`}
                    >
                      {APPLY_MODE_LABELS[m]}
                    </button>
                  ))}
                </div>
                {edMode === 'scene' && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-[11.5px] text-[#71717a]">触发场景：</span>
                    {SCENE_OPTIONS.map((sc) => {
                      const on = edScenes.includes(sc.value)
                      return (
                        <button
                          key={sc.value}
                          type="button"
                          onClick={() =>
                            setEdScenes((prev) =>
                              on ? prev.filter((x) => x !== sc.value) : [...prev, sc.value]
                            )
                          }
                          className={`rounded-full px-2.5 py-0.5 text-[11.5px] ${
                            on
                              ? 'bg-[#ecfdf5] font-medium text-[#047857] ring-1 ring-[#a7f3d0]'
                              : 'border border-[#e4e5e9] bg-white text-[#71717a]'
                          }`}
                        >
                          {sc.label}
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {editorKind === 'command' && (
              <div>
                <label htmlFor="ed-aliases" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                  拼音 / 英文别名（逗号分隔，方便快速过滤）
                </label>
                <input
                  id="ed-aliases"
                  value={edAliases}
                  onChange={(e) => setEdAliases(e.target.value)}
                  placeholder="例如：transfer, juyifansan"
                  className="w-full rounded-xl border border-[#d4d4d8] px-3 py-2 text-[12.5px] outline-none focus:border-[#18181b]"
                />
              </div>
            )}

            <div>
              <label htmlFor="ed-content" className="mb-1 block text-[12px] font-medium text-[#3f3f46]">
                Markdown 约束正文
              </label>
              <textarea
                id="ed-content"
                rows={8}
                value={edContent}
                onChange={(e) => setEdContent(e.target.value)}
                placeholder="直接粘贴或编写你的规则约束、思考步骤或输出格式要求…"
                className="w-full rounded-xl border border-[#d4d4d8] bg-[#fafafa] p-3 font-mono text-[12px] outline-none focus:border-[#18181b] focus:bg-white"
              />
            </div>

            <DialogFooter>
              <button
                type="button"
                onClick={() => setEditorOpen(false)}
                className="rounded-full border border-[#e4e5e9] px-3.5 py-1.5 text-[12px] text-[#52525b]"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={edSaving}
                className="rounded-full bg-[#18181b] px-4 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
              >
                {edSaving ? '保存中…' : '保存并生效'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
