import * as React from 'react'
import {
  AlertCircle,
  Archive,
  BellOff,
  BookOpen,
  Bot,
  Calendar,
  CalendarX2,
  Check,
  Clock,
  Eye,
  FileSearch,
  FileText,
  HelpCircle,
  History,
  LayoutGrid,
  Lock,
  Mail,
  MailX,
  Menu,
  MessageSquare,
  Moon,
  ScanSearch,
  SearchX,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Star,
  Sun,
  TrendingDown,
  Trophy,
  UserCheck,
  Users,
  X,
} from 'lucide-react'
import '@/styles/landing.css'

type OfficialTheme = 'dark' | 'light'

interface HeroCandidate {
  id: string
  blindCode: string
  realName: string
  status: string
  score: number
  isTop?: boolean
  dims: { label: string; value: number }[]
  matched: string[]
  missing: string[]
  evidenceQuote: string
  summary: string
}

const HERO_CANDIDATES: HeroCandidate[] = [
  {
    id: 'c1',
    blindCode: 'CAND-001',
    realName: '林致远',
    status: '强烈推荐 · 已入围初面',
    score: 92,
    isTop: true,
    dims: [
      { label: '技能匹配', value: 94 },
      { label: '经验年限', value: 88 },
      { label: '项目实战', value: 93 },
      { label: '学历背景', value: 90 },
    ],
    matched: ['Python', 'LangGraph', 'pgvector', 'FastAPI'],
    missing: ['Go 高并发'],
    evidenceQuote:
      '[E1] 主导多智能体检索问答与 Postgres 检查点编排平台落地，日均处理 12 万次简历与文档解析，P95 延迟降低 41%。',
    summary: '具备 6 年后端与大模型智能体全链路工程落地经验，核心技能高度契合，仅缺少 Go 微服务实战经历。',
  },
  {
    id: 'c2',
    blindCode: 'CAND-002',
    realName: '苏婉清',
    status: '建议复核 · 待核查细节',
    score: 81,
    dims: [
      { label: '技能匹配', value: 84 },
      { label: '经验年限', value: 78 },
      { label: '项目实战', value: 82 },
      { label: '学历背景', value: 86 },
    ],
    matched: ['Python', 'FastAPI', 'PostgreSQL', 'RAG'],
    missing: ['多智能体编排', '生产级评测'],
    evidenceQuote:
      '[E2] 负责企业内部 RAG 知识库检索服务开发与向量索引调优，召回准确率提升至 91.4%。',
    summary: 'Python 后端与 RAG 基础扎实，但尚未主导复杂多智能体审批工作流，建议一面重点追问架构拆解能力。',
  },
  {
    id: 'c3',
    blindCode: 'CAND-003',
    realName: '陈明哲',
    status: '已入人才库 · 暂不推荐',
    score: 64,
    dims: [
      { label: '技能匹配', value: 66 },
      { label: '经验年限', value: 60 },
      { label: '项目实战', value: 62 },
      { label: '学历背景', value: 75 },
    ],
    matched: ['Python', 'SQL'],
    missing: ['LLM 智能体', 'FastAPI 异步并发', '向量检索'],
    evidenceQuote:
      '[E3] 主要从事传统报表脚本维护与离线数据清洗，暂未涉及生产级高并发 API 与大模型应用研发。',
    summary: '偏重传统数据分析方向，与当前大模型智能体后端岗位核心门槛存在明显差距，已自动沉淀至企业人才库。',
  },
]

const NAV_ITEMS = [
  { id: 'how-it-works', label: '工作原理' },
  { id: 'features', label: '核心特性' },
  { id: 'autopilot', label: '多智能体' },
  { id: 'pricing', label: '版本方案' },
  { id: 'faq', label: '常见问题' },
  { id: 'contact', label: '联系我们' },
]

const MANAGER_PAINS = [
  { icon: FileText, text: '单岗位涌入数百份简历，业务与 HR 根本没时间逐份细读' },
  { icon: SearchX, text: '凭主观印象打分，说不清为什么推荐、缺少简历原文依据' },
  { icon: MailX, text: '约面、通过、婉拒邮件靠手动复制粘贴，候选人迟迟收不到反馈' },
  { icon: CalendarX2, text: '多位面试官各自准备问题，针对性追问与面评记录分散在聊天记录里' },
  { icon: BellOff, text: '隐性提示词注入、时间线重叠与简历夸大难以及时识别拦截' },
  { icon: Users, text: '姓名、院校、年龄等敏感字段易引发无意识偏见，缺乏规范盲评流程' },
  { icon: History, text: '历史落榜的优秀候选人散落在本地文件夹吃灰，新开岗无法跨岗捞人' },
  { icon: TrendingDown, text: '一次错误录用消耗团队数月周期、预算与业务推进节奏' },
]

const CANDIDATE_PAINS = [
  { icon: Mail, text: '简历投递后石沉大海，不知道是否已进入初筛流程' },
  { icon: Clock, text: '明明高度匹配岗位，却因人工翻阅太慢错过最佳约面窗口' },
  { icon: AlertCircle, text: '初筛或面试淘汰后没有任何回复，损害企业雇主品牌口碑' },
  { icon: BellOff, text: '面试前缺乏清晰会议信息与提醒，体验零散不专业' },
  { icon: HelpCircle, text: '终面结束后定薪与 Offer 审批进度不透明，迟迟得不到明确结果' },
]

const PIPELINE_STEPS = [
  { icon: FileText, label: '简历入池' },
  { icon: ScanSearch, label: 'AI 盲评初筛' },
  { icon: FileSearch, label: '原文证据核验' },
  { icon: MessageSquare, label: '自动触达沟通' },
  { icon: Calendar, label: 'P0 题与面试' },
  { icon: SlidersHorizontal, label: '面评与校准' },
  { icon: Trophy, label: '定薪发 Offer' },
]

const CAPABILITY_CELLS = [
  {
    icon: ScanSearch,
    title: 'AI 原文证据化初筛',
    desc: '按岗位四维权重与硬门槛自动打分，每条结论绑定 [E#] 简历原文定位，拒绝黑盒幻觉。',
  },
  {
    icon: ShieldCheck,
    title: 'AES-GCM 6+1 盲评防偏',
    desc: '面试官默认盲筛只读视角，实名与联系方式物理隔离加密存储，HR 授权解敏全程审计留痕。',
  },
  {
    icon: Bot,
    title: 'OmniSupervisor 多智能体',
    desc: '总控协同 7 大专业子智能体，覆盖搜人、漏斗诊断、制度检索、Excel 分析与实时思考链路。',
  },
  {
    icon: FileSearch,
    title: 'P0 级定制面试追问单',
    desc: '针对候选人经历断层与能力 Gap 一键生成结构化 P0 面试题与评分标准，一键复制发给面试官。',
  },
  {
    icon: Send,
    title: '自动化候选人邮件触达',
    desc: '内置约面、通过、婉拒与 Offer 全流程模板，支持企业/QQ 邮箱直发与防重复发送审计。',
  },
  {
    icon: UserCheck,
    title: '面评沉淀与定薪审批',
    desc: '面试打分、人工分数校准与 Offer 审批流统一沉淀，写操作受审批卡片闸门保护。',
  },
  {
    icon: Archive,
    title: '企业人才库跨岗捞人',
    desc: '未录用优质候选人自动打标入库，新岗位发布后基于 pgvector 语义检索一键复筛激活。',
  },
  {
    icon: BookOpen,
    title: '知识库与九项评测门控',
    desc: '企业试用期、职级薪资带制度向量化入库；内置安全防注入与 9 项自动化质量门控持续护航。',
  },
]

const FAQ_ITEMS = [
  {
    q: '智筛 HireJudge 是如何给每份简历打分的？会不会出现大模型幻觉？',
    a: '系统先将 PDF/DOCX 简历做结构化切片与 PII 脱敏，再按当前岗位的技能、项目、经历、学历四维权重与硬门槛逐项核验。每一条评分理由都强制绑定简历原文 [E1]~[E4] 锚点；触发边界分或安全风险时还会自动进入规则深审与多模型交叉校验，点击核验抽屉即可直接高亮溯源原文。',
  },
  {
    q: 'AI 会擅自替我淘汰候选人或直接发邮件吗？',
    a: '不会。所有改变业务状态或对外发信的写操作均经过统一权限闸门：默认「帮我批准」模式下，智能体会在执行前冻结检查点并弹出审批卡片，只有经 HR 管理员点击批准后才真正落地；即便切换到 30 分钟「Turbo 自动执行」，特权与合规红线仍强制拦截，且常规内部写操作支持 10 分钟内一键补偿撤销。',
  },
  {
    q: '「面试官盲筛模式」如何保障候选人隐私与招聘公平？',
    a: '简历入库时系统自动剥离姓名、手机、邮箱、身份证等敏感字段并用 AES-256-GCM 独立加密存库。面试官默认在盲筛只读视角下以 CAND-001 匿名编号查看能力证据；只有通过 JWT 认证的 HR 管理员才可按需解敏，且切回盲筛模式会立即销毁前端内存中的明文状态。',
  },
  {
    q: '除了筛选简历，总控多智能体还能帮招聘和 HR 团队做什么？',
    a: 'OmniSupervisor 协同 7 个专业子智能体（岗位、简历、匹配、总结、触达、数据分析、制度调研），支持多候选人横向 PK 表、招聘漏斗瓶颈与 What-If 推演、Excel/CSV 办公附件统计、企业制度向量问答、联网薪酬调研，甚至可直接生成可实时预览的 HTML 报告与 Markdown 文档。',
  },
  {
    q: '支持使用我们自己的企业邮箱发送约面和 Offer 邮件吗？',
    a: '支持。后端原生内置 SSL SMTP 发信引擎，配置企业邮箱或 QQ 邮箱授权码后即可直接发送约面、面试通过、婉拒及电子 Offer 邮件；未配置真实授权码时会自动运行在安全沙盒预演模式，所有发信记录均沉淀在发件箱与审计账本中。',
  },
  {
    q: '可以私有化部署在公司内网或自己的服务器上吗？',
    a: '完全支持。项目基于 FastAPI + LangGraph + PostgreSQL (pgvector) + Redis + React 18 构建，提供标准 Docker 容器编排与一键启动脚本，支持接入天翼星辰、阿里云百炼或任意 OpenAI 兼容私有大模型接口，数据 100% 掌握在企业自有库中。',
  },
]

/**
 * 智筛 HireJudge 官方落地页（`/` 与 `/landing`）：
 * 遵循 ui-ux-pro-max 与 modern-web-guidance 规范，对标 hirejudge.com 的
 * Swiss Editorial 深曜石黑 / 暖砂岩纸 / 朱砂橙高对比交替视觉语言，全面呈现智筛真实产品力。
 */
export default function StoryHudAndLanding() {
  const [theme, setTheme] = React.useState<OfficialTheme>(() => {
    try {
      const saved = window.localStorage.getItem('hirejudge_official_theme')
      if (saved === 'light' || saved === 'dark') return saved
    } catch {
      // 忽略无痕模式存储限制
    }
    return 'dark'
  })
  const [mobileMenuOpen, setMobileMenuOpen] = React.useState(false)
  const [activeSection, setActiveSection] = React.useState<string>('')
  const [selectedCandId, setSelectedCandId] = React.useState<string>(HERO_CANDIDATES[0].id)
  const [blindPreview, setBlindPreview] = React.useState<boolean>(true)
  const [openFaqIdx, setOpenFaqIdx] = React.useState<number | null>(0)

  // 联系表单状态
  const [contactName, setContactName] = React.useState('')
  const [contactEmail, setContactEmail] = React.useState('')
  const [contactTopic, setContactTopic] = React.useState('私有化部署与架构咨询')
  const [contactMsg, setContactMsg] = React.useState('')
  const [contactError, setContactError] = React.useState<string | null>(null)
  const [contactSent, setContactSent] = React.useState(false)

  const activeCand = React.useMemo(
    () => HERO_CANDIDATES.find((c) => c.id === selectedCandId) ?? HERO_CANDIDATES[0],
    [selectedCandId]
  )

  React.useEffect(() => {
    document.title = '智筛 HireJudge — AI 智能简历筛选与多智能体招聘决策平台'
    document
      .querySelector('#theme-color-meta')
      ?.setAttribute('content', theme === 'dark' ? '#121110' : '#f4f1eb')
    try {
      window.localStorage.setItem('hirejudge_official_theme', theme)
    } catch {
      // 忽略存储限制
    }
  }, [theme])

  // 滚动监听当前活跃章节，驱动导航栏朱砂橙下划线（位于首屏 #top 时不误亮下划线）
  React.useEffect(() => {
    const ids = ['top', ...NAV_ITEMS.map((n) => n.id)]
    const nodes = ids
      .map((id) => document.getElementById(id))
      .filter((el): el is HTMLElement => el !== null)
    if (!nodes.length || typeof IntersectionObserver === 'undefined') return

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)
        if (visible[0]?.target.id) {
          setActiveSection(visible[0].target.id === 'top' ? '' : visible[0].target.id)
        }
      },
      { rootMargin: '-22% 0px -58% 0px', threshold: [0.05, 0.2, 0.5] }
    )
    for (const node of nodes) observer.observe(node)
    return () => observer.disconnect()
  }, [])

  const handleContactSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setContactError(null)
    if (contactName.trim().length < 2) {
      setContactError('请填写您的姓名或称呼（至少 2 个字符）。')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contactEmail.trim())) {
      setContactError('请填写有效的企业或个人邮箱地址。')
      return
    }
    if (contactMsg.trim().length < 6) {
      setContactError('请简要说明您的团队规模或招聘场景（至少 6 个字符）。')
      return
    }
    setContactSent(true)
    setContactMsg('')
  }

  return (
    <div className="hj-official" data-official-theme={theme}>
      <a href="#main-content" className="off-skip-link">
        跳至正文内容
      </a>

      {/* ==================== 顶部导航栏 ==================== */}
      <header className="off-header">
        <div className="off-container off-header-inner">
          <a href="#top" className="off-brand">
            <span className="off-brand-mark" aria-hidden="true" />
            <span>HireJudge</span>
          </a>

          <nav className="off-nav" aria-label="主导航">
            {NAV_ITEMS.map((item) => (
              <a
                key={item.id}
                href={`#${item.id}`}
                aria-current={activeSection === item.id ? 'true' : undefined}
                className="off-nav-link"
              >
                {item.label}
              </a>
            ))}
          </nav>

          <div className="off-header-actions">
            <button
              type="button"
              className="off-theme-btn"
              onClick={() => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))}
              aria-label={theme === 'dark' ? '切换至浅色砂岩外观' : '切换至深色曜石外观'}
              title={theme === 'dark' ? '切换至浅色外观' : '切换至深色外观'}
            >
              {theme === 'dark' ? (
                <Sun size={16} strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Moon size={16} strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>

            <a href="/workbench" className="off-signin-link">
              登录工作台
            </a>

            <a href="/workbench" className="off-btn-primary is-sm">
              立即体验
            </a>

            <button
              type="button"
              className="off-mobile-toggle"
              aria-expanded={mobileMenuOpen}
              aria-controls="off-mobile-nav"
              aria-label={mobileMenuOpen ? '关闭导航菜单' : '打开导航菜单'}
              onClick={() => setMobileMenuOpen((v) => !v)}
            >
              {mobileMenuOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
            </button>
          </div>
        </div>

        {mobileMenuOpen && (
          <nav id="off-mobile-nav" className="off-mobile-drawer" aria-label="移动端导航">
            <ul className="off-mobile-drawer-list">
              {NAV_ITEMS.map((item) => (
                <li key={item.id}>
                  <a href={`#${item.id}`} onClick={() => setMobileMenuOpen(false)}>
                    {item.label}
                  </a>
                </li>
              ))}
              <li>
                <a href="/workbench">进入招聘工作台 →</a>
              </li>
            </ul>
          </nav>
        )}
      </header>

      <main id="main-content">
        {/* ==================== Band 1: Hero 首屏（深曜石黑） ==================== */}
        <section id="top" className="off-band-dark off-hero">
          <div className="off-container off-hero-grid">
            <div>
              <p className="off-eyebrow">AI-POWERED HIRING · 从简历入池到录用决策</p>
              <h1 className="off-h1">
                精准招对合适的人，
                <br />
                <span className="off-accent-text">不必逐份翻阅简历。</span>
              </h1>
              <p className="off-lead">
                智筛 HireJudge 融合多智能体协同、原文证据溯源与 AES-GCM 盲评机制，自动完成初筛打分、风险拦截、P0 面试题定制与候选人沟通，让您只把时间留给真正匹配的人。
              </p>

              <div className="off-cta-row">
                <a href="/workbench" className="off-btn-primary">
                  立即进入招聘工作台
                </a>
                <a href="#how-it-works" className="off-btn-outline-dark">
                  了解工作原理
                </a>
              </div>

              <ul className="off-check-row" aria-label="核心优势摘要">
                <li>
                  <span className="off-check-mark" aria-hidden="true">
                    ✓
                  </span>
                  <span>开箱即用 · 零繁琐配置</span>
                </li>
                <li>
                  <span className="off-check-mark" aria-hidden="true">
                    ✓
                  </span>
                  <span>AES-GCM 物理盲筛去偏</span>
                </li>
                <li>
                  <span className="off-check-mark" aria-hidden="true">
                    ✓
                  </span>
                  <span>每分评估绑定原文 [E#] 证据</span>
                </li>
              </ul>
            </div>

            {/* 右侧：可交互纸面候选人排序演示卡（完全对标 hirejudge.com 经典首屏视觉） */}
            <div>
              <div className="off-paper-card" aria-label="交互式智能排序与盲评演示卡片">
                <div className="off-paper-meta">
                  <span>EXAMPLE · 在招岗位</span>
                  <span>RANKED BY FIT</span>
                </div>
                <p className="off-paper-job">高级 Python 后端与大模型智能体工程师</p>
                <hr className="off-paper-divider" />

                <div>
                  {HERO_CANDIDATES.map((cand) => {
                    const isSelected = cand.id === activeCand.id
                    return (
                      <button
                        key={cand.id}
                        type="button"
                        aria-pressed={isSelected}
                        onClick={() => setSelectedCandId(cand.id)}
                        className="off-hero-cand-row"
                      >
                        <div className="off-hero-cand-head">
                          <span className="off-hero-cand-name">
                            {blindPreview ? cand.blindCode : `${cand.realName}（${cand.blindCode}）`}
                          </span>
                          <span className={cand.isTop ? 'off-hero-cand-score is-top' : 'off-hero-cand-score'}>
                            {cand.score}
                          </span>
                        </div>
                        <div className="off-hero-cand-status">{cand.status}</div>

                        {isSelected && (
                          <>
                            <div className="off-hero-dim-grid">
                              {cand.dims.map((d) => (
                                <div key={d.label} className="off-hero-dim-item">
                                  <span>{d.label}</span>
                                  <strong>{d.value}</strong>
                                </div>
                              ))}
                            </div>
                            <div className="off-chip-group">
                              {cand.matched.map((skill) => (
                                <span key={skill} className="off-chip-match">
                                  {skill}
                                </span>
                              ))}
                            </div>
                          </>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="off-paper-caption">
                <span>SCORED, RANKED AND SHORTLISTED FOR YOU.</span>
                <button
                  type="button"
                  className="off-blind-toggle"
                  onClick={() => setBlindPreview((v) => !v)}
                  aria-pressed={blindPreview}
                >
                  {blindPreview ? (
                    <>
                      <Lock size={11} aria-hidden="true" />
                      <span>盲筛脱敏态</span>
                    </>
                  ) : (
                    <>
                      <Eye size={11} aria-hidden="true" />
                      <span>HR 解敏态</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* ==================== Band 2: 关键指标条 ==================== */}
        <section className="off-stats-band" aria-label="核心性能与架构指标">
          <div className="off-container off-stats-grid">
            <div>
              <div className="off-stat-val">52+</div>
              <div className="off-stat-label">OmniSupervisor 与 7 大子智能体已注册生产级工具</div>
            </div>
            <div>
              <div className="off-stat-val">100%</div>
              <div className="off-stat-label">评分理由强制绑定 [E#] 简历原文子串可核验定位</div>
            </div>
            <div>
              <div className="off-stat-val">6+1 层</div>
              <div className="off-stat-label">AES-256-GCM 隐私金库隔离与全链路不可篡改审计</div>
            </div>
          </div>
        </section>

        {/* ==================== Band 3: 招聘痛点（#why，暖砂岩纸） ==================== */}
        <section id="why" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">THE PROBLEM · 行业现状</p>
            <h2 className="off-h2">
              招聘本不该
              <br />
              <span className="off-rust-text">如此低效混乱。</span>
            </h2>
            <p className="off-lead">岗位一经发布，简历堆积、评估失真与沟通断层往往同时爆发。</p>

            <div className="off-problem-grid">
              <div>
                <h3 className="off-col-eyebrow">FOR THE HIRING TEAM · 招聘团队与面试官</h3>
                <ul className="off-hairline-list">
                  {MANAGER_PAINS.map(({ icon: Icon, text }) => (
                    <li key={text}>
                      <Icon size={17} strokeWidth={1.7} className="off-problem-icon" aria-hidden="true" />
                      <span>{text}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <h3 className="off-col-eyebrow is-rust">FOR THE CANDIDATE · 候选人求职体验</h3>
                <ul className="off-hairline-list">
                  {CANDIDATE_PAINS.map(({ icon: Icon, text }) => (
                    <li key={text}>
                      <Icon size={17} strokeWidth={1.7} className="off-problem-icon" aria-hidden="true" />
                      <span>{text}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        {/* ==================== Band 4: 全流程平台（#meet-hirejudge，深曜石黑） ==================== */}
        <section id="meet-hirejudge" className="off-band-dark">
          <div className="off-container">
            <p className="off-eyebrow">MEET HIREJUDGE · 全链路闭环</p>
            <h2 className="off-h2">
              整个招聘全流程，
              <br />
              <span className="off-accent-text">收口于一个 AI 工作台。</span>
            </h2>

            <div className="off-pipeline-strip" aria-label="七阶段招聘全流程">
              {PIPELINE_STEPS.map((step, idx) => {
                const Icon = step.icon
                return (
                  <React.Fragment key={step.label}>
                    <span className="off-pipeline-node">
                      <Icon size={14} strokeWidth={1.8} aria-hidden="true" />
                      <span>{step.label}</span>
                    </span>
                    {idx < PIPELINE_STEPS.length - 1 && (
                      <span className="off-pipeline-arrow" aria-hidden="true">
                        →
                      </span>
                    )}
                  </React.Fragment>
                )
              })}
            </div>

            <p className="off-eyebrow" style={{ marginTop: 22, marginBottom: 0 }}>
              ALL IN ONE WORKSPACE · 8 大核心模块原生集成
            </p>

            <div className="off-cap-grid">
              {CAPABILITY_CELLS.map(({ icon: Icon, title, desc }) => (
                <article key={title} className="off-cap-cell">
                  <div className="off-cap-icon-box" aria-hidden="true">
                    <Icon size={17} strokeWidth={1.8} />
                  </div>
                  <h3 className="off-cap-title">{title}</h3>
                  <p className="off-cap-desc">{desc}</p>
                </article>
              ))}
            </div>

            <div className="off-cta-row" style={{ marginTop: 40 }}>
              <a href="/workbench" className="off-btn-primary">
                立即进入工作台体验
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-dark-muted)' }}>
                无需信用卡 · 本地与私有化开箱即用
              </span>
            </div>
          </div>
        </section>

        {/* ==================== Band 5: 三步工作原理（#how-it-works，暖砂岩纸） ==================== */}
        <section id="how-it-works" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">HOW IT WORKS · 工作原理</p>
            <h2 className="off-h2">
              从发布岗位到正式发 Offer，
              <br />
              <span className="off-rust-text">只需三步。</span>
            </h2>
            <p className="off-lead">您只需定义岗位标准，繁琐的阅读、核验与跟进交给智筛 HireJudge。</p>

            <div className="off-steps-grid">
              <div className="off-step-col">
                <div className="off-step-num" aria-hidden="true">
                  1
                </div>
                <h3 className="off-step-title">配置岗位 JD 与四维权重</h3>
                <p className="off-step-desc">
                  创建岗位 JD 或让 JobAgent 自动拆解技能、项目、经历与学历权重，设定学历/年限硬门槛与合规审计规则。
                </p>
                <span className="off-step-tag">JD 权重 · 硬门槛规则引擎</span>
              </div>

              <div className="off-step-col">
                <div className="off-step-num" aria-hidden="true">
                  2
                </div>
                <h3 className="off-step-title">AI 批量解析并原文溯源打分</h3>
                <p className="off-step-desc">
                  拖拽批量上传 PDF/DOCX 简历，系统自动脱敏入库、识别提示词注入并输出百分制得分与 [E1]-[E4] 原文定位。
                </p>
                <span className="off-step-tag">
                  MATCH SCORE <strong style={{ color: 'var(--off-rust)' }}>92 / 100</strong>
                </span>
              </div>

              <div className="off-step-col">
                <div className="off-step-num" aria-hidden="true">
                  3
                </div>
                <h3 className="off-step-title">定制追问、面评与 Offer 闭环</h3>
                <p className="off-step-desc">
                  一键生成 P0 深度面试题，沉淀面试官打分与人工校准记录，审批通过后自动发出约面通知或正式电子 Offer。
                </p>
                <span className="off-step-tag">INTERVIEW · OFFER 审批闭环</span>
              </div>
            </div>

            <div className="off-cta-row" style={{ marginTop: 44 }}>
              <a href="/workbench" className="off-btn-primary">
                立即创建首个岗位 JD
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-cream-muted)' }}>
                支持批量拖拽 PDF / DOCX · 实时队列进度追踪
              </span>
            </div>
          </div>
        </section>

        {/* ==================== Band 6: 产品实景（#features，深曜石黑） ==================== */}
        <section id="features" className="off-band-dark">
          <div className="off-container">
            <p className="off-eyebrow">SEE IT IN ACTION · 产品实景</p>
            <h2 className="off-h2">
              走进智筛 HireJudge，
              <br />
              <span className="off-accent-text">眼见为实的核验体验。</span>
            </h2>

            <div className="off-showcase-stack">
              {/* 实景 1：AI 证据化评分卡 */}
              <div className="off-showcase-row">
                <div>
                  <p className="off-eyebrow is-accent">AI SCORING · 原文证据化评分</p>
                  <h3 className="off-h3">不仅知道谁合适，更清楚为什么合适。</h3>
                  <ul className="off-feature-bullets">
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>四维加权百分制透明拆解，动态调整权重即时重排</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>已匹配技能与缺失 Gap 一目了然，点击 [E#] 直达简历原句</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>右栏可拖拽拉宽自动进入双栏对照：左侧纸面简历、右侧核验结论</span>
                    </li>
                  </ul>
                </div>

                <div className="off-paper-card" aria-label="AI 四维评分卡实景示例">
                  <div className="off-paper-meta">
                    <span>EXAMPLE · 证据核验面板</span>
                    <span>高级 PYTHON 后端与智能体工程师</span>
                  </div>
                  <p className="off-paper-job">
                    {blindPreview ? activeCand.blindCode : `${activeCand.realName}（${activeCand.blindCode}）`}
                  </p>
                  <hr className="off-paper-divider" />

                  <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 12 }}>
                    <div>
                      <div className="off-paper-meta" style={{ justifyContent: 'flex-start' }}>
                        <span>OVERALL MATCH</span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, marginTop: 4 }}>
                        <span
                          style={{
                            fontFamily: 'var(--off-font-display)',
                            fontSize: 44,
                            fontWeight: 700,
                            lineHeight: 1,
                            color: 'var(--off-olive)',
                            fontVariantNumeric: 'tabular-nums',
                          }}
                        >
                          {activeCand.score}
                        </span>
                        <span style={{ fontFamily: 'var(--off-font-mono)', fontSize: 13, color: '#6b655c' }}>
                          / 100
                        </span>
                      </div>
                    </div>
                    <div
                      style={{
                        textAlign: 'end',
                        fontFamily: 'var(--off-font-mono)',
                        fontSize: 10.5,
                        letterSpacing: '0.08em',
                        color: '#6b655c',
                      }}
                    >
                      <div>YOU DECIDE</div>
                      <div>THE NEXT STEP</div>
                    </div>
                  </div>

                  <hr className="off-paper-divider" />

                  <div style={{ display: 'grid', gap: 13 }}>
                    {[
                      { name: '技能匹配', weight: '35%', score: activeCand.dims[0].value },
                      { name: '项目实战', weight: '30%', score: activeCand.dims[2].value },
                      { name: '经验年限', weight: '20%', score: activeCand.dims[1].value },
                      { name: '学历背景', weight: '15%', score: activeCand.dims[3].value },
                    ].map((row) => (
                      <div key={row.name}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
                          <span>
                            <strong>{row.name}</strong>{' '}
                            <span style={{ fontFamily: 'var(--off-font-mono)', fontSize: 11, color: '#6b655c' }}>
                              {row.weight}
                            </span>
                          </span>
                          <span style={{ fontFamily: 'var(--off-font-mono)', fontWeight: 600 }}>{row.score}</span>
                        </div>
                        <div className="off-score-bar-track">
                          <div className="off-score-bar-fill" style={{ inlineSize: `${row.score}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>

                  <hr className="off-paper-divider" />

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                    <div>
                      <div className="off-paper-meta" style={{ marginBottom: 8 }}>
                        <span>MATCHED · 已命中</span>
                      </div>
                      <div className="off-chip-group" style={{ marginTop: 0 }}>
                        {activeCand.matched.map((m) => (
                          <span key={m} className="off-chip-match">
                            {m}
                          </span>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="off-paper-meta" style={{ marginBottom: 8 }}>
                        <span>GAP · 待核实缺口</span>
                      </div>
                      <div className="off-chip-group" style={{ marginTop: 0 }}>
                        {activeCand.missing.map((m) => (
                          <span key={m} className="off-chip-miss">
                            {m}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>

                  <hr className="off-paper-divider" />

                  <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.62, color: '#3b3732' }}>
                    {activeCand.evidenceQuote}
                  </p>
                </div>
              </div>

              {/* 实景 2：P0 定制面试与结构化面评 */}
              <div className="off-showcase-row">
                <div className="off-paper-card" aria-label="面试安排与 P0 追问单示例">
                  <div className="off-paper-meta">
                    <span>EXAMPLE · 面试与 P0 追问</span>
                    <span>VIDEO CALL · 腾讯会议</span>
                  </div>
                  <p className="off-paper-job">技术一面 · CAND-001</p>
                  <hr className="off-paper-divider" />

                  <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                    <div className="off-calendar-box" aria-hidden="true">
                      <span style={{ fontFamily: 'var(--off-font-mono)', fontSize: 10, color: '#6b655c' }}>THU</span>
                      <strong style={{ fontFamily: 'var(--off-font-display)', fontSize: 22, lineHeight: 1 }}>16</strong>
                    </div>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: 15 }}>10:30 AM · 60 分钟</div>
                      <div style={{ fontSize: 13, color: '#6b655c', marginTop: 2 }}>
                        已生成 5 道 P0 级简历锚定追问 · 面试官与候选人已同步
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, fontSize: 12, color: '#5a554e' }}>
                        <span
                          style={{
                            display: 'inline-grid',
                            placeItems: 'center',
                            inlineSize: 24,
                            blockSize: 24,
                            borderRadius: 999,
                            background: '#dcd5c9',
                            fontFamily: 'var(--off-font-mono)',
                            fontSize: 10,
                            fontWeight: 700,
                          }}
                        >
                          HR
                        </span>
                        <span
                          style={{
                            display: 'inline-grid',
                            placeItems: 'center',
                            inlineSize: 24,
                            blockSize: 24,
                            borderRadius: 999,
                            background: '#dcd5c9',
                            fontFamily: 'var(--off-font-mono)',
                            fontSize: 10,
                            fontWeight: 700,
                          }}
                        >
                          TL
                        </span>
                        <span>2 位面试官协同盲评</span>
                      </div>
                    </div>
                  </div>

                  <hr className="off-paper-divider" />

                  <div className="off-paper-meta" style={{ marginBottom: 8 }}>
                    <span>INTERVIEW RESULT</span>
                    <span style={{ color: 'var(--off-olive)', fontWeight: 700 }}>RECOMMEND: HIRE · 88分</span>
                  </div>
                  <div style={{ display: 'flex', gap: 3, color: '#121110', marginBottom: 8 }} aria-label="面试评分 4.5 星">
                    {[1, 2, 3, 4].map((s) => (
                      <Star key={s} size={14} fill="currentColor" aria-hidden="true" />
                    ))}
                    <Star size={14} aria-hidden="true" />
                  </div>
                  <p style={{ margin: 0, fontSize: 13, color: '#3b3732', lineHeight: 1.6 }}>
                    对 LangGraph 检查点中断恢复与 pgvector 混合召回拆解非常清晰，工程架构思考扎实，建议直接进入定薪与 Offer 审批。
                  </p>
                </div>

                <div>
                  <p className="off-eyebrow is-accent">INTERVIEWS & P0 QUESTIONS · 面试与面评</p>
                  <h3 className="off-h3">定制追问一触即达，面评沉淀有据可依。</h3>
                  <ul className="off-feature-bullets">
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>针对每位候选人真实简历亮点与缺口，自动生成带评分标准的 P0 提问单</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>面评打分、人工分数校准与乐观锁并发冲突保护，记录完整可回溯</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>淘汰自动归档至企业人才库，通过后一键发起定薪与电子 Offer 审批</span>
                    </li>
                  </ul>
                </div>
              </div>

              {/* 实景 3：自动化候选人邮件与审批 */}
              <div className="off-showcase-row">
                <div>
                  <p className="off-eyebrow is-accent">CANDIDATE EMAILS & OFFER · 自动化触达</p>
                  <h3 className="off-h3">不让任何一位候选人石沉大海。</h3>
                  <ul className="off-feature-bullets">
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>覆盖约面邀请、面试通过、礼貌婉拒与正式 Offer 全阶段可编辑模板</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>支持自有企业/QQ SMTP 邮箱直发，发送前均经过审批闸门确认防误发</span>
                    </li>
                    <li>
                      <Check size={16} className="off-accent-text" style={{ marginTop: 3, flex: 'none' }} aria-hidden="true" />
                      <span>每封邮件与 Offer 附件自动归档至发件箱与审计账本，随时追踪投递状态</span>
                    </li>
                  </ul>
                </div>

                <div className="off-paper-card" aria-label="候选人自动邮件模板示例">
                  <div className="off-paper-meta">
                    <span>EMAIL TEMPLATE · 发件箱实景</span>
                    <span>全流程模板</span>
                  </div>
                  <p className="off-paper-job">面试邀请通知 · 高级 Python 后端工程师</p>
                  <hr className="off-paper-divider" />

                  <dl
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '64px 1fr',
                      rowGap: 6,
                      margin: 0,
                      fontSize: 13,
                    }}
                  >
                    <dt style={{ color: '#6b655c' }}>发件人</dt>
                    <dd style={{ margin: 0 }}>recruiting@hirejudge.cn</dd>
                    <dt style={{ color: '#6b655c' }}>收件人</dt>
                    <dd style={{ margin: 0 }}>CAND-001（AES-GCM 发送前按需解敏）</dd>
                    <dt style={{ color: '#6b655c' }}>主题</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>【智筛招聘】高级 Python 后端与智能体工程师 — 一面邀请</dd>
                  </dl>

                  <hr className="off-paper-divider" />

                  <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.65, color: '#2b2824' }}>
                    您好，非常感谢您投递我们的高级 Python 后端岗位。我们在核验您的多智能体与分布式架构实战经历后，诚邀您于本周四上午 10:30 参加线上一面……
                  </p>

                  <hr className="off-paper-divider" />

                  <div className="off-paper-meta" style={{ color: 'var(--off-olive)', fontWeight: 600 }}>
                    <span>SENT · 已写入审计账本与候选人时间线</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="off-cta-row" style={{ marginTop: 20 }}>
              <a href="/workbench" className="off-btn-primary">
                进入真实工作台亲自试用
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-dark-muted)' }}>
                完整开放多智能体对话 · 支持 HTML 实时预览与历史会话持久化
              </span>
            </div>
          </div>
        </section>

        {/* ==================== Band 7: AI 自动驾驶与可控闸门（#autopilot，暖砂岩纸） ==================== */}
        <section id="autopilot" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">AI AUTOPILOT · OMNISUPERVISOR</p>
            <h2 className="off-h2">
              可控可撤回的
              <br />
              <span className="off-rust-text">智能招聘自动驾驶。</span>
            </h2>
            <p className="off-lead">按岗位设定权限与规则，总控智能体实时展示思考推理与工具链路，替您处理繁重事务。</p>

            <div className="off-steps-grid">
              <div className="off-step-col">
                <p className="off-eyebrow is-accent" style={{ marginBottom: 10 }}>
                  DECIDES · 智能研判
                </p>
                <h3 className="off-step-title">实时透明的模型思考与初筛</h3>
                <p className="off-step-desc">
                  每一轮问答先呈现开场任务摘要，再展开真实模型推理链路与子智能体调用耗时，杜绝黑盒输出。
                </p>
              </div>

              <div className="off-step-col">
                <p className="off-eyebrow is-accent" style={{ marginBottom: 10 }}>
                  WRITES · 拆解与生成
                </p>
                <h3 className="off-step-title">岗位拆解、PK 对比与文档预览</h3>
                <p className="off-step-desc">
                  一句话即可完成多候选人横向 PK、招聘漏斗诊断、Excel 附件分析，以及可沙盒实时预览的 HTML 与周报成品。
                </p>
              </div>

              <div className="off-step-col">
                <p className="off-eyebrow is-accent" style={{ marginBottom: 10 }}>
                  SENDS · 审批与撤销闸门
                </p>
                <h3 className="off-step-title">帮我批准 / Turbo 30m 自由切换</h3>
                <p className="off-step-desc">
                  默认「帮我批准」卡片确认后执行；开启 Turbo 模式自动落地常规写操作，并内置 10 分钟补偿式一键撤销。
                </p>
              </div>
            </div>

            <blockquote className="off-auto-quote">
              最终决定权始终归您所有。随时在「帮我批准」与「Turbo 自动执行」间一键切换。
            </blockquote>

            <div className="off-cta-row" style={{ marginTop: 32 }}>
              <a href="/workbench" className="off-btn-primary">
                立即体验总控多智能体
              </a>
            </div>
          </div>
        </section>

        {/* ==================== Band 8: 版本与部署方案（#pricing，暖砂岩纸） ==================== */}
        <section
          id="pricing"
          className="off-band-cream"
          style={{ borderBlockStart: '1px solid var(--off-cream-line)' }}
        >
          <div className="off-container">
            <p className="off-eyebrow">PLANS & DEPLOYMENT · 版本与部署</p>
            <h2 className="off-h2">
              透明清晰的方案，
              <br />
              <span className="off-rust-text">核心能力全部包含。</span>
            </h2>
            <p className="off-lead">
              支持本地免费开源体验，也支持面向成长团队与中大型企业的全栈私有化部署，不按面试官席位重复收费。
            </p>

            <div className="off-pricing-grid">
              {/* 方案 1：开源自部署 */}
              <article className="off-price-card">
                <div className="off-price-head">
                  <h3 className="off-price-name">开源体验版</h3>
                </div>
                <div className="off-price-figure">
                  <span className="off-price-num">¥0</span>
                  <span className="off-price-unit">永久免费自部署</span>
                </div>
                <p style={{ margin: 0, fontSize: 13.5, color: '#5a554e' }}>
                  全功能本地运行，Docker 一键拉起完整工作台。
                </p>
                <ul className="off-price-list">
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>OmniSupervisor + 7 大子智能体与 52 个工具</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>AES-GCM 盲筛隔离与 [E#] 原文核验抽屉</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>pgvector 企业知识库、人才库与评测门控</span>
                  </li>
                </ul>
                <a href="/workbench" className="off-btn-outline-light" style={{ inlineSize: '100%' }}>
                  立即进入工作台
                </a>
              </article>

              {/* 方案 2：成长团队版 */}
              <article className="off-price-card">
                <div className="off-price-head">
                  <h3 className="off-price-name">团队托管版</h3>
                </div>
                <div className="off-price-figure">
                  <span className="off-price-num">¥299</span>
                  <span className="off-price-unit">每月 · 不限席位</span>
                </div>
                <p style={{ margin: 0, fontSize: 13.5, color: '#5a554e' }}>
                  按月灵活订阅，随时可取消，不按团队成员数加价。
                </p>
                <ul className="off-price-list">
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>不限在招岗位 JD 与候选人简历存储量</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>多模型池自动容灾切换（星辰 / 百炼等）</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-olive)' }} aria-hidden="true" />
                    <span>企业域名 SMTP 邮件直发与自动化 Offer 流程</span>
                  </li>
                </ul>
                <a href="#contact" className="off-btn-outline-light" style={{ inlineSize: '100%' }}>
                  预约团队试用
                </a>
              </article>

              {/* 方案 3：企业私有化版（深曜石黑高亮推荐卡） */}
              <article className="off-price-card is-featured">
                <div className="off-price-head">
                  <h3 className="off-price-name">企业私有化版</h3>
                  <span className="off-price-badge">推荐方案</span>
                </div>
                <div className="off-price-figure">
                  <span className="off-price-num">¥2,390</span>
                  <span className="off-price-unit">每年 · 立省 20%</span>
                </div>
                <p style={{ margin: 0, fontSize: 13.5, color: '#b0a99e' }}>
                  独立 VPC 与自有大模型接入，全链路合规审计交付。
                </p>
                <ul className="off-price-list">
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-accent)' }} aria-hidden="true" />
                    <span>全量私有化部署，简历与 PII 金库不出企业内网</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-accent)' }} aria-hidden="true" />
                    <span>支持对接飞书 / 钉钉 / SSO 与内部 OA 审批流</span>
                  </li>
                  <li>
                    <Check size={14} style={{ marginTop: 3, flex: 'none', color: 'var(--off-accent)' }} aria-hidden="true" />
                    <span>专属黄金评测集定制与 7×12 技术支持 SLA</span>
                  </li>
                </ul>
                <a href="#contact" className="off-btn-primary" style={{ inlineSize: '100%' }}>
                  联系企业部署顾问
                </a>
              </article>
            </div>
          </div>
        </section>

        {/* ==================== Band 9: 常见问题（#faq，深曜石黑） ==================== */}
        <section id="faq" className="off-band-dark">
          <div className="off-container off-faq-grid">
            <div>
              <p className="off-eyebrow">FAQ · 常见问题</p>
              <h2 className="off-h2">
                常见问题，
                <br />
                <span className="off-accent-text">一文解答。</span>
              </h2>
              <p className="off-lead">
                没找到您关心的问题？{' '}
                <a href="#contact" className="off-signin-link" style={{ fontSize: 14, letterSpacing: 0 }}>
                  直接给我们留言
                </a>
              </p>
            </div>

            <div className="off-faq-list">
              {FAQ_ITEMS.map((item, idx) => {
                const isOpen = openFaqIdx === idx
                const panelId = `faq-panel-${idx}`
                return (
                  <div key={item.q} className="off-faq-item">
                    <h3 style={{ margin: 0 }}>
                      <button
                        type="button"
                        className="off-faq-trigger"
                        aria-expanded={isOpen}
                        aria-controls={panelId}
                        onClick={() => setOpenFaqIdx(isOpen ? null : idx)}
                      >
                        <span>{item.q}</span>
                        <span className="off-faq-plus" aria-hidden="true">
                          +
                        </span>
                      </button>
                    </h3>
                    {isOpen && (
                      <div id={panelId} className="off-faq-panel">
                        {item.a}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        </section>

        {/* ==================== Band 10: 联系我们（#contact，暖砂岩纸） ==================== */}
        <section id="contact" className="off-band-cream">
          <div className="off-container off-contact-grid">
            <div>
              <p className="off-eyebrow">CONTACT · 联系我们</p>
              <h2 className="off-h2">
                还有疑问？
                <br />
                <span className="off-rust-text">我们随时为您解答。</span>
              </h2>
              <p className="off-lead">
                也可以直接发送邮件至{' '}
                <a
                  href="mailto:support@hirejudge.cn"
                  style={{
                    color: 'var(--off-cream-ink)',
                    fontWeight: 600,
                    textDecoration: 'none',
                    borderBottom: '1.5px solid var(--off-rust)',
                  }}
                >
                  support@hirejudge.cn
                </a>
                ，或直接进入在线工作台亲自体验全部功能。
              </p>
            </div>

            <div className="off-contact-card">
              <form onSubmit={handleContactSubmit} noValidate>
                <div className="off-form-row-2">
                  <div className="off-field">
                    <label htmlFor="off-contact-name">姓名 / 称呼</label>
                    <input
                      id="off-contact-name"
                      type="text"
                      autoComplete="name"
                      required
                      placeholder="例如：张经理"
                      value={contactName}
                      onChange={(e) => {
                        setContactName(e.target.value)
                        setContactSent(false)
                      }}
                    />
                  </div>
                  <div className="off-field">
                    <label htmlFor="off-contact-email">联系邮箱</label>
                    <input
                      id="off-contact-email"
                      type="email"
                      autoComplete="email"
                      required
                      placeholder="you@company.com"
                      value={contactEmail}
                      onChange={(e) => {
                        setContactEmail(e.target.value)
                        setContactSent(false)
                      }}
                    />
                  </div>
                </div>

                <div className="off-field">
                  <label htmlFor="off-contact-topic">咨询主题</label>
                  <select
                    id="off-contact-topic"
                    value={contactTopic}
                    onChange={(e) => setContactTopic(e.target.value)}
                  >
                    <option value="私有化部署与架构咨询">私有化部署与架构咨询</option>
                    <option value="多智能体与模型接入方案">多智能体与模型接入方案</option>
                    <option value="团队版试用与报价">团队版试用与报价</option>
                    <option value="其他产品问题">其他产品问题</option>
                  </select>
                </div>

                <div className="off-field">
                  <label htmlFor="off-contact-msg">需求说明</label>
                  <textarea
                    id="off-contact-msg"
                    rows={4}
                    required
                    placeholder="请简要介绍您的招聘团队规模、月均简历量或希望对接的内部系统…"
                    value={contactMsg}
                    onChange={(e) => {
                      setContactMsg(e.target.value)
                      setContactSent(false)
                    }}
                  />
                </div>

                <div aria-live="polite" style={{ minHeight: 22, marginBottom: 10 }}>
                  {contactError && (
                    <p role="alert" style={{ margin: 0, fontSize: 13, color: 'var(--off-brick)', fontWeight: 500 }}>
                      {contactError}
                    </p>
                  )}
                  {contactSent && (
                    <p style={{ margin: 0, fontSize: 13, color: 'var(--off-olive)', fontWeight: 600 }}>
                      已收到您的咨询留言！我们将在 1 个工作日内通过邮箱联系您。
                    </p>
                  )}
                </div>

                <button type="submit" className="off-btn-primary">
                  发送咨询留言
                </button>
              </form>
            </div>
          </div>
        </section>

        {/* ==================== Band 11: 朱砂橙强号召条（#start） ==================== */}
        <section id="start" className="off-band-accent">
          <div className="off-container off-cta-band-grid">
            <div>
              <p className="off-eyebrow" style={{ marginBottom: 12 }}>
                HIREJUDGE · 智筛
              </p>
              <h2 className="off-h2">告别低效混乱的简历筛选。</h2>
              <p style={{ margin: '14px 0 0', fontSize: 16, maxWidth: '46ch', color: 'rgba(18, 17, 16, 0.84)' }}>
                少花时间逐份翻阅简历，把真正宝贵的判断力留给值得录用的候选人。
              </p>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 12 }}>
              <a href="/workbench" className="off-btn-obsidian">
                立即进入招聘工作台
              </a>
              <span style={{ fontSize: 13, color: 'rgba(18, 17, 16, 0.8)' }}>
                已有账号或体验盲筛？{' '}
                <a
                  href="/workbench"
                  style={{
                    color: '#121110',
                    fontWeight: 700,
                    textDecoration: 'underline',
                    textUnderlineOffset: 3,
                  }}
                >
                  直接打开工作台
                </a>
              </span>
            </div>
          </div>
        </section>
      </main>

      {/* ==================== Band 12: 页脚（深曜石黑） ==================== */}
      <footer className="off-footer">
        <div className="off-container">
          <div className="off-footer-grid">
            <div>
              <a href="#top" className="off-brand">
                <span className="off-brand-mark" aria-hidden="true" />
                <span>HireJudge</span>
              </a>
              <p style={{ margin: '14px 0 0', fontSize: 13.5, lineHeight: 1.65, color: 'var(--off-dark-muted)', maxWidth: '30ch' }}>
                面向企业招聘团队的下一代 AI 简历筛选与多智能体人才决策平台。每一分评估皆有原文可溯。
              </p>
            </div>

            <div>
              <h3 className="off-footer-col-title">PRODUCT · 产品</h3>
              <ul className="off-footer-links">
                <li>
                  <a href="#how-it-works">工作原理</a>
                </li>
                <li>
                  <a href="#features">产品实景</a>
                </li>
                <li>
                  <a href="#autopilot">多智能体自动驾驶</a>
                </li>
                <li>
                  <a href="#pricing">版本与部署</a>
                </li>
                <li>
                  <a href="#faq">常见问题</a>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="off-footer-col-title">WORKSPACE · 工作区</h3>
              <ul className="off-footer-links">
                <li>
                  <a href="/workbench">招聘总控智能体</a>
                </li>
                <li>
                  <a href="/workbench">岗位与候选人看板</a>
                </li>
                <li>
                  <a href="/workbench">企业人才库</a>
                </li>
                <li>
                  <a href="/workbench">知识库与偏好记忆</a>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="off-footer-col-title">ACCOUNT · 入口</h3>
              <ul className="off-footer-links">
                <li>
                  <a href="/workbench">面试官盲筛入口</a>
                </li>
                <li>
                  <a href="/workbench">HR 管理员登录</a>
                </li>
                <li>
                  <a href="#contact">预约私有化演示</a>
                </li>
              </ul>
            </div>

            <div>
              <h3 className="off-footer-col-title">TRUST · 合规与安全</h3>
              <ul className="off-footer-links">
                <li>
                  <a href="#faq">AES-256-GCM 盲评说明</a>
                </li>
                <li>
                  <a href="#faq">人工审批与撤销机制</a>
                </li>
                <li>
                  <a href="#contact">技术支持与反馈</a>
                </li>
              </ul>
            </div>
          </div>

          <div className="off-footer-bottom">
            <div className="off-tech-badges" aria-label="核心架构与安全保障">
              <span>POWERED BY</span>
              <span className="off-tech-badge">LANGGRAPH</span>
              <span className="off-tech-badge">PGVECTOR</span>
              <span className="off-tech-badge">AES-256-GCM</span>
              <LayoutGrid size={13} aria-hidden="true" style={{ opacity: 0.7 }} />
            </div>
            <span>© 2026 智筛 HIREJUDGE · ALL RIGHTS RESERVED</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
