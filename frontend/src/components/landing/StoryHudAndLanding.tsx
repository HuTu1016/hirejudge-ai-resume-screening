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
import { OFFICIAL_COPY, type OfficialLang } from './landing-i18n'
import '@/styles/landing.css'

type OfficialTheme = 'dark' | 'light'

const MANAGER_PAIN_ICONS = [
  FileText,
  SearchX,
  MailX,
  CalendarX2,
  BellOff,
  Users,
  History,
  TrendingDown,
]

const CANDIDATE_PAIN_ICONS = [Mail, Clock, AlertCircle, BellOff, HelpCircle]

const PIPELINE_ICONS = [
  FileText,
  ScanSearch,
  FileSearch,
  MessageSquare,
  Calendar,
  SlidersHorizontal,
  Trophy,
]

const CAPABILITY_ICONS = [
  ScanSearch,
  ShieldCheck,
  Bot,
  FileSearch,
  Send,
  UserCheck,
  Archive,
  BookOpen,
]

/**
 * 智筛 HireJudge 官方落地页（`/` 与 `/landing`）：
 * 支持中英文双语无缝切换（中文 / EN）与明暗外观切换，采用高对比 Swiss Editorial 视觉规范，
 * 全面呈现企业级智能简历筛选与招聘决策平台的核心价值。
 */
export default function StoryHudAndLanding() {
  const [lang, setLang] = React.useState<OfficialLang>(() => {
    try {
      const saved = window.localStorage.getItem('hirejudge_official_lang')
      if (saved === 'en' || saved === 'zh') return saved
    } catch {
      // ignore storage failure
    }
    return 'zh'
  })

  const [theme, setTheme] = React.useState<OfficialTheme>(() => {
    try {
      const saved = window.localStorage.getItem('hirejudge_official_theme')
      if (saved === 'light' || saved === 'dark') return saved
    } catch {
      // ignore storage failure
    }
    return 'dark'
  })

  const copy = OFFICIAL_COPY[lang]

  const [mobileMenuOpen, setMobileMenuOpen] = React.useState(false)
  const [activeSection, setActiveSection] = React.useState<string>('')
  const [selectedCandId, setSelectedCandId] = React.useState<string>('c1')
  const [blindPreview, setBlindPreview] = React.useState<boolean>(false)
  const [openFaqIdx, setOpenFaqIdx] = React.useState<number | null>(0)

  // 联系表单状态（topicIdx 随语言自动同步）
  const [contactName, setContactName] = React.useState('')
  const [contactEmail, setContactEmail] = React.useState('')
  const [contactTopicIdx, setContactTopicIdx] = React.useState(0)
  const [contactMsg, setContactMsg] = React.useState('')
  const [contactErrorKey, setContactErrorKey] = React.useState<'errName' | 'errEmail' | 'errMsg' | null>(null)
  const [contactSent, setContactSent] = React.useState(false)

  const activeCand = React.useMemo(
    () => copy.candidates.find((c) => c.id === selectedCandId) ?? copy.candidates[0],
    [copy.candidates, selectedCandId]
  )

  React.useEffect(() => {
    document.title = copy.pageTitle
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en'
    document
      .querySelector('#theme-color-meta')
      ?.setAttribute('content', theme === 'dark' ? '#121110' : '#f4f1eb')
    try {
      window.localStorage.setItem('hirejudge_official_theme', theme)
      window.localStorage.setItem('hirejudge_official_lang', lang)
    } catch {
      // ignore storage failure
    }
  }, [theme, lang, copy.pageTitle])

  // 滚动监听当前活跃章节，驱动导航栏朱砂橙下划线（位于首屏 #top 时不误亮下划线）
  React.useEffect(() => {
    const ids = ['top', ...copy.navItems.map((n) => n.id)]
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
  }, [copy.navItems])

  const handleContactSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setContactErrorKey(null)
    if (contactName.trim().length < 2) {
      setContactErrorKey('errName')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contactEmail.trim())) {
      setContactErrorKey('errEmail')
      return
    }
    if (contactMsg.trim().length < 6) {
      setContactErrorKey('errMsg')
      return
    }
    setContactSent(true)
    setContactMsg('')
  }

  return (
    <div className="hj-official" data-official-theme={theme}>
      <a href="#main-content" className="off-skip-link">
        {copy.skipToContent}
      </a>

      {/* ==================== 顶部导航栏 ==================== */}
      <header className="off-header">
        <div className="off-container off-header-inner">
          <a href="#top" className="off-brand">
            <span className="off-brand-mark" aria-hidden="true" />
            <span>HireJudge</span>
          </a>

          <nav className="off-nav" aria-label={copy.navAriaLabel}>
            {copy.navItems.map((item) => (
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
            {/* 中英文双语切换器 */}
            <div className="off-lang-switch" role="group" aria-label="语言切换 / Language">
              <button
                type="button"
                className="off-lang-opt"
                aria-pressed={lang === 'zh'}
                onClick={() => setLang('zh')}
              >
                中
              </button>
              <button
                type="button"
                className="off-lang-opt"
                aria-pressed={lang === 'en'}
                onClick={() => setLang('en')}
              >
                EN
              </button>
            </div>

            <button
              type="button"
              className="off-theme-btn"
              onClick={() => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))}
              aria-label={theme === 'dark' ? copy.themeToLight : copy.themeToDark}
              title={theme === 'dark' ? copy.themeToLight : copy.themeToDark}
            >
              {theme === 'dark' ? (
                <Sun size={16} strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <Moon size={16} strokeWidth={1.75} aria-hidden="true" />
              )}
            </button>

            <a href="/workbench" className="off-signin-link">
              {copy.signInLabel}
            </a>

            <a href="/workbench" className="off-btn-primary is-sm">
              {copy.startNowLabel}
            </a>

            <button
              type="button"
              className="off-mobile-toggle"
              aria-expanded={mobileMenuOpen}
              aria-controls="off-mobile-nav"
              aria-label={mobileMenuOpen ? copy.closeMenuAria : copy.openMenuAria}
              onClick={() => setMobileMenuOpen((v) => !v)}
            >
              {mobileMenuOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
            </button>
          </div>
        </div>

        {mobileMenuOpen && (
          <nav id="off-mobile-nav" className="off-mobile-drawer" aria-label={copy.mobileNavAriaLabel}>
            <ul className="off-mobile-drawer-list">
              {copy.navItems.map((item) => (
                <li key={item.id}>
                  <a href={`#${item.id}`} onClick={() => setMobileMenuOpen(false)}>
                    {item.label}
                  </a>
                </li>
              ))}
              <li>
                <a href="/workbench">{copy.mobileWorkbenchLink}</a>
              </li>
            </ul>
          </nav>
        )}
      </header>

      <main id="main-content">
        {/* ==================== 首屏全屏黑底容器（Hero + 关键指标条，精准撑满 100dvh） ==================== */}
        <div className="off-first-screen">
          {/* ==================== Band 1: Hero 首屏（深曜石黑） ==================== */}
          <section id="top" className="off-band-dark off-hero">
            <div className="off-container off-hero-grid">
              <div>
                <p className="off-eyebrow">{copy.hero.eyebrow}</p>
                <h1 className="off-h1">
                  {copy.hero.titleLine1}
                  <br />
                  <span className="off-accent-text">{copy.hero.titleLine2}</span>
                </h1>
                <p className="off-lead">{copy.hero.lead}</p>

                <div className="off-cta-row">
                  <a href="/workbench" className="off-btn-primary">
                    {copy.hero.primaryCta}
                  </a>
                  <a href="#how-it-works" className="off-btn-outline-dark">
                    {copy.hero.secondaryCta}
                  </a>
                </div>

                <ul className="off-check-row">
                  {copy.hero.checks.map((item) => (
                    <li key={item}>
                      <span className="off-check-mark" aria-hidden="true">
                        ✓
                      </span>
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>

              {/* 右侧：可交互纸面候选人排序演示卡 */}
              <div>
                <div className="off-paper-card" aria-label={copy.hero.cardAria}>
                  <div className="off-paper-meta">
                    <span>{copy.hero.cardMetaLeft}</span>
                    <span>{copy.hero.cardMetaRight}</span>
                  </div>
                  <p className="off-paper-job">{copy.hero.jobTitle}</p>
                  <hr className="off-paper-divider" />

                  <div>
                    {copy.candidates.map((cand) => {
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
                              {blindPreview
                                ? cand.blindCode
                                : lang === 'zh'
                                  ? `${cand.realName}（${cand.blindCode}）`
                                  : `${cand.realName} (${cand.blindCode})`}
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
                  <span>{copy.hero.caption}</span>
                  <button
                    type="button"
                    className="off-blind-toggle"
                    onClick={() => setBlindPreview((v) => !v)}
                    aria-pressed={blindPreview}
                  >
                    {blindPreview ? (
                      <>
                        <Lock size={11} aria-hidden="true" />
                        <span>{copy.hero.blindOn}</span>
                      </>
                    ) : (
                      <>
                        <Eye size={11} aria-hidden="true" />
                        <span>{copy.hero.blindOff}</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </section>

          {/* ==================== Band 2: 关键指标条 ==================== */}
          <section className="off-stats-band">
            <div className="off-container off-stats-grid">
              {copy.stats.map((st) => (
                <div key={st.value}>
                  <div className="off-stat-val">{st.value}</div>
                  <div className="off-stat-label">{st.label}</div>
                </div>
              ))}
            </div>
          </section>
        </div>

        {/* ==================== Band 3: 招聘痛点（#why，暖砂岩纸） ==================== */}
        <section id="why" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">{copy.problem.eyebrow}</p>
            <h2 className="off-h2">
              {copy.problem.titleLine1}
              <br />
              <span className="off-rust-text">{copy.problem.titleLine2}</span>
            </h2>
            <p className="off-lead">{copy.problem.lead}</p>

            <div className="off-problem-grid">
              <div>
                <h3 className="off-col-eyebrow">{copy.problem.managerHeading}</h3>
                <ul className="off-hairline-list">
                  {copy.problem.managerPains.map((text, idx) => {
                    const Icon = MANAGER_PAIN_ICONS[idx % MANAGER_PAIN_ICONS.length]
                    return (
                      <li key={text}>
                        <Icon size={17} strokeWidth={1.7} className="off-problem-icon" aria-hidden="true" />
                        <span>{text}</span>
                      </li>
                    )
                  })}
                </ul>
              </div>

              <div>
                <h3 className="off-col-eyebrow is-rust">{copy.problem.candidateHeading}</h3>
                <ul className="off-hairline-list">
                  {copy.problem.candidatePains.map((text, idx) => {
                    const Icon = CANDIDATE_PAIN_ICONS[idx % CANDIDATE_PAIN_ICONS.length]
                    return (
                      <li key={text}>
                        <Icon size={17} strokeWidth={1.7} className="off-problem-icon" aria-hidden="true" />
                        <span>{text}</span>
                      </li>
                    )
                  })}
                </ul>
              </div>
            </div>
          </div>
        </section>

        {/* ==================== Band 4: 全流程平台（#meet-hirejudge，深曜石黑） ==================== */}
        <section id="meet-hirejudge" className="off-band-dark">
          <div className="off-container">
            <p className="off-eyebrow">{copy.meet.eyebrow}</p>
            <h2 className="off-h2">
              {copy.meet.titleLine1}
              <br />
              <span className="off-accent-text">{copy.meet.titleLine2}</span>
            </h2>

            <div className="off-pipeline-strip" aria-label={copy.meet.pipelineAria}>
              {copy.meet.pipelineSteps.map((label, idx) => {
                const Icon = PIPELINE_ICONS[idx % PIPELINE_ICONS.length]
                return (
                  <React.Fragment key={label}>
                    <span className="off-pipeline-node">
                      <Icon size={14} strokeWidth={1.8} aria-hidden="true" />
                      <span>{label}</span>
                    </span>
                    {idx < copy.meet.pipelineSteps.length - 1 && (
                      <span className="off-pipeline-arrow" aria-hidden="true">
                        →
                      </span>
                    )}
                  </React.Fragment>
                )
              })}
            </div>

            <p className="off-eyebrow" style={{ marginTop: 22, marginBottom: 0 }}>
              {copy.meet.subEyebrow}
            </p>

            <div className="off-cap-grid">
              {copy.meet.capabilities.map((cap, idx) => {
                const Icon = CAPABILITY_ICONS[idx % CAPABILITY_ICONS.length]
                return (
                  <article key={cap.title} className="off-cap-cell">
                    <div className="off-cap-icon-box" aria-hidden="true">
                      <Icon size={17} strokeWidth={1.8} />
                    </div>
                    <h3 className="off-cap-title">{cap.title}</h3>
                    <p className="off-cap-desc">{cap.desc}</p>
                  </article>
                )
              })}
            </div>

            <div className="off-cta-row" style={{ marginTop: 40 }}>
              <a href="/workbench" className="off-btn-primary">
                {copy.meet.cta}
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-dark-muted)' }}>{copy.meet.ctaNote}</span>
            </div>
          </div>
        </section>

        {/* ==================== Band 5: 三步工作原理（#how-it-works，暖砂岩纸） ==================== */}
        <section id="how-it-works" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">{copy.howItWorks.eyebrow}</p>
            <h2 className="off-h2">
              {copy.howItWorks.titleLine1}
              <br />
              <span className="off-rust-text">{copy.howItWorks.titleLine2}</span>
            </h2>
            <p className="off-lead">{copy.howItWorks.lead}</p>

            <div className="off-steps-grid">
              {copy.howItWorks.steps.map((step, idx) => (
                <div key={step.title} className="off-step-col">
                  <div className="off-step-num" aria-hidden="true">
                    {idx + 1}
                  </div>
                  <h3 className="off-step-title">{step.title}</h3>
                  <p className="off-step-desc">{step.desc}</p>
                  <span className="off-step-tag">
                    {step.tagPrefix}
                    {step.tagHighlight && (
                      <strong style={{ color: 'var(--off-rust)' }}>{step.tagHighlight}</strong>
                    )}
                  </span>
                </div>
              ))}
            </div>

            <div className="off-cta-row" style={{ marginTop: 44 }}>
              <a href="/workbench" className="off-btn-primary">
                {copy.howItWorks.cta}
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-cream-muted)' }}>{copy.howItWorks.ctaNote}</span>
            </div>
          </div>
        </section>

        {/* ==================== Band 6: 产品实景（#features，深曜石黑） ==================== */}
        <section id="features" className="off-band-dark">
          <div className="off-container">
            <p className="off-eyebrow">{copy.features.eyebrow}</p>
            <h2 className="off-h2">
              {copy.features.titleLine1}
              <br />
              <span className="off-accent-text">{copy.features.titleLine2}</span>
            </h2>

            <div className="off-showcase-stack">
              {/* 实景 1：AI 证据化评分卡 */}
              <div className="off-showcase-row">
                <div>
                  <p className="off-eyebrow is-accent">{copy.features.scoring.eyebrow}</p>
                  <h3 className="off-h3">{copy.features.scoring.title}</h3>
                  <ul className="off-feature-bullets">
                    {copy.features.scoring.bullets.map((b) => (
                      <li key={b}>
                        <Check
                          size={16}
                          className="off-accent-text"
                          style={{ marginTop: 3, flex: 'none' }}
                          aria-hidden="true"
                        />
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="off-paper-card" aria-label={copy.features.scoring.cardAria}>
                  <div className="off-paper-meta">
                    <span>{copy.features.scoring.cardMetaLeft}</span>
                    <span>{copy.features.scoring.cardMetaRight}</span>
                  </div>
                  <p className="off-paper-job">
                    {blindPreview
                      ? activeCand.blindCode
                      : lang === 'zh'
                        ? `${activeCand.realName}（${activeCand.blindCode}）`
                        : `${activeCand.realName} (${activeCand.blindCode})`}
                  </p>
                  <hr className="off-paper-divider" />

                  <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 12 }}>
                    <div>
                      <div className="off-paper-meta" style={{ justifyContent: 'flex-start' }}>
                        <span>{copy.features.scoring.overallLabel}</span>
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
                        letterSpacing: '0.06em',
                        color: '#6b655c',
                      }}
                    >
                      <div>{copy.features.scoring.decideLine1}</div>
                      <div>{copy.features.scoring.decideLine2}</div>
                    </div>
                  </div>

                  <hr className="off-paper-divider" />

                  <div style={{ display: 'grid', gap: 13 }}>
                    {copy.features.scoring.dimWeights.map((row) => {
                      const val = activeCand.dims[row.dimIdx]?.value ?? 85
                      return (
                        <div key={row.name}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13 }}>
                            <span>
                              <strong>{row.name}</strong>{' '}
                              <span style={{ fontFamily: 'var(--off-font-mono)', fontSize: 11, color: '#6b655c' }}>
                                {copy.features.scoring.weightPrefix}
                                {row.weight}
                              </span>
                            </span>
                            <span style={{ fontFamily: 'var(--off-font-mono)', fontWeight: 600 }}>{val}</span>
                          </div>
                          <div className="off-score-bar-track">
                            <div className="off-score-bar-fill" style={{ inlineSize: `${val}%` }} />
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  <hr className="off-paper-divider" />

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
                    <div>
                      <div className="off-paper-meta" style={{ marginBottom: 8 }}>
                        <span>{copy.features.scoring.matchedHeading}</span>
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
                        <span>{copy.features.scoring.missingHeading}</span>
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

                  <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.65, color: '#3b3732' }}>
                    {activeCand.evidenceQuote}
                  </p>
                </div>
              </div>

              {/* 实景 2：定制面试题与结构化面评 */}
              <div className="off-showcase-row">
                <div className="off-paper-card" aria-label={copy.features.interview.cardAria}>
                  <div className="off-paper-meta">
                    <span>{copy.features.interview.cardMetaLeft}</span>
                    <span>{copy.features.interview.cardMetaRight}</span>
                  </div>
                  <p className="off-paper-job">{copy.features.interview.cardTitle}</p>
                  <hr className="off-paper-divider" />

                  <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                    <div className="off-calendar-box" aria-hidden="true">
                      <span style={{ fontFamily: 'var(--off-font-mono)', fontSize: 10, color: '#6b655c' }}>
                        {copy.features.interview.dayLabel}
                      </span>
                      <strong style={{ fontFamily: 'var(--off-font-display)', fontSize: 22, lineHeight: 1 }}>16</strong>
                    </div>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: 15 }}>{copy.features.interview.timeTitle}</div>
                      <div style={{ fontSize: 13, color: '#6b655c', marginTop: 2 }}>
                        {copy.features.interview.timeSub}
                      </div>
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 8,
                          marginTop: 8,
                          fontSize: 12,
                          color: '#5a554e',
                        }}
                      >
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
                          {copy.features.interview.avatar1}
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
                          {copy.features.interview.avatar2}
                        </span>
                        <span>{copy.features.interview.panelNote}</span>
                      </div>
                    </div>
                  </div>

                  <hr className="off-paper-divider" />

                  <div className="off-paper-meta" style={{ marginBottom: 8 }}>
                    <span>{copy.features.interview.resultLabel}</span>
                    <span style={{ color: 'var(--off-olive)', fontWeight: 700 }}>
                      {copy.features.interview.resultBadge}
                    </span>
                  </div>
                  <div
                    style={{ display: 'flex', gap: 3, color: '#121110', marginBottom: 8 }}
                    aria-label={copy.features.interview.starsAria}
                  >
                    {[1, 2, 3, 4].map((s) => (
                      <Star key={s} size={14} fill="currentColor" aria-hidden="true" />
                    ))}
                    <Star size={14} aria-hidden="true" />
                  </div>
                  <p style={{ margin: 0, fontSize: 13, color: '#3b3732', lineHeight: 1.65 }}>
                    {copy.features.interview.feedback}
                  </p>
                </div>

                <div>
                  <p className="off-eyebrow is-accent">{copy.features.interview.eyebrow}</p>
                  <h3 className="off-h3">{copy.features.interview.title}</h3>
                  <ul className="off-feature-bullets">
                    {copy.features.interview.bullets.map((b) => (
                      <li key={b}>
                        <Check
                          size={16}
                          className="off-accent-text"
                          style={{ marginTop: 3, flex: 'none' }}
                          aria-hidden="true"
                        />
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              {/* 实景 3：规范化候选人邮件与审批 */}
              <div className="off-showcase-row">
                <div>
                  <p className="off-eyebrow is-accent">{copy.features.email.eyebrow}</p>
                  <h3 className="off-h3">{copy.features.email.title}</h3>
                  <ul className="off-feature-bullets">
                    {copy.features.email.bullets.map((b) => (
                      <li key={b}>
                        <Check
                          size={16}
                          className="off-accent-text"
                          style={{ marginTop: 3, flex: 'none' }}
                          aria-hidden="true"
                        />
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="off-paper-card" aria-label={copy.features.email.cardAria}>
                  <div className="off-paper-meta">
                    <span>{copy.features.email.cardMetaLeft}</span>
                    <span>{copy.features.email.cardMetaRight}</span>
                  </div>
                  <p className="off-paper-job">{copy.features.email.cardTitle}</p>
                  <hr className="off-paper-divider" />

                  <dl
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '68px 1fr',
                      rowGap: 6,
                      margin: 0,
                      fontSize: 13,
                    }}
                  >
                    <dt style={{ color: '#6b655c' }}>{copy.features.email.fromLabel}</dt>
                    <dd style={{ margin: 0 }}>{copy.features.email.fromVal}</dd>
                    <dt style={{ color: '#6b655c' }}>{copy.features.email.toLabel}</dt>
                    <dd style={{ margin: 0 }}>{copy.features.email.toVal}</dd>
                    <dt style={{ color: '#6b655c' }}>{copy.features.email.subjectLabel}</dt>
                    <dd style={{ margin: 0, fontWeight: 600 }}>{copy.features.email.subjectVal}</dd>
                  </dl>

                  <hr className="off-paper-divider" />

                  <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.65, color: '#2b2824' }}>
                    {copy.features.email.body}
                  </p>

                  <hr className="off-paper-divider" />

                  <div className="off-paper-meta" style={{ color: 'var(--off-olive)', fontWeight: 600 }}>
                    <span>{copy.features.email.sentFooter}</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="off-cta-row" style={{ marginTop: 20 }}>
              <a href="/workbench" className="off-btn-primary">
                {copy.features.cta}
              </a>
              <span style={{ fontSize: 13.5, color: 'var(--off-dark-muted)' }}>{copy.features.ctaNote}</span>
            </div>
          </div>
        </section>

        {/* ==================== Band 7: 智能协同与可控审批（#autopilot，暖砂岩纸） ==================== */}
        <section id="autopilot" className="off-band-cream">
          <div className="off-container">
            <p className="off-eyebrow">{copy.autopilot.eyebrow}</p>
            <h2 className="off-h2">
              {copy.autopilot.titleLine1}
              <br />
              <span className="off-rust-text">{copy.autopilot.titleLine2}</span>
            </h2>
            <p className="off-lead">{copy.autopilot.lead}</p>

            <div className="off-steps-grid">
              {copy.autopilot.columns.map((col) => (
                <div key={col.title} className="off-step-col">
                  <p className="off-eyebrow is-accent" style={{ marginBottom: 10 }}>
                    {col.tag}
                  </p>
                  <h3 className="off-step-title">{col.title}</h3>
                  <p className="off-step-desc">{col.desc}</p>
                </div>
              ))}
            </div>

            <blockquote className="off-auto-quote">{copy.autopilot.quote}</blockquote>

            <div className="off-cta-row" style={{ marginTop: 32 }}>
              <a href="/workbench" className="off-btn-primary">
                {copy.autopilot.cta}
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
            <p className="off-eyebrow">{copy.pricing.eyebrow}</p>
            <h2 className="off-h2">
              {copy.pricing.titleLine1}
              <br />
              <span className="off-rust-text">{copy.pricing.titleLine2}</span>
            </h2>
            <p className="off-lead">{copy.pricing.lead}</p>

            <div className="off-pricing-grid">
              {copy.pricing.plans.map((plan) => (
                <article
                  key={plan.name}
                  className={plan.featured ? 'off-price-card is-featured' : 'off-price-card'}
                >
                  <div className="off-price-head">
                    <h3 className="off-price-name">{plan.name}</h3>
                    {plan.badge && <span className="off-price-badge">{plan.badge}</span>}
                  </div>
                  <div className="off-price-figure">
                    <span className="off-price-num">{plan.price}</span>
                    <span className="off-price-unit">{plan.unit}</span>
                  </div>
                  <p
                    style={{
                      margin: 0,
                      fontSize: 13.5,
                      color: plan.featured ? '#b0a99e' : '#5a554e',
                    }}
                  >
                    {plan.desc}
                  </p>
                  <ul className="off-price-list">
                    {plan.bullets.map((b) => (
                      <li key={b}>
                        <Check
                          size={14}
                          style={{
                            marginTop: 3,
                            flex: 'none',
                            color: plan.featured ? 'var(--off-accent)' : 'var(--off-olive)',
                          }}
                          aria-hidden="true"
                        />
                        <span>{b}</span>
                      </li>
                    ))}
                  </ul>
                  <a
                    href={plan.href}
                    className={plan.featured ? 'off-btn-primary' : 'off-btn-outline-light'}
                    style={{ inlineSize: '100%' }}
                  >
                    {plan.cta}
                  </a>
                </article>
              ))}
            </div>
          </div>
        </section>

        {/* ==================== Band 9: 常见问题（#faq，深曜石黑） ==================== */}
        <section id="faq" className="off-band-dark">
          <div className="off-container off-faq-grid">
            <div>
              <p className="off-eyebrow">{copy.faq.eyebrow}</p>
              <h2 className="off-h2">
                {copy.faq.titleLine1}
                <br />
                <span className="off-accent-text">{copy.faq.titleLine2}</span>
              </h2>
              <p className="off-lead">
                {copy.faq.leadPrefix}{' '}
                <a href="#contact" className="off-signin-link" style={{ fontSize: 14, letterSpacing: 0 }}>
                  {copy.faq.leadLink}
                </a>
              </p>
            </div>

            <div className="off-faq-list">
              {copy.faq.items.map((item, idx) => {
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
              <p className="off-eyebrow">{copy.contact.eyebrow}</p>
              <h2 className="off-h2">
                {copy.contact.titleLine1}
                <br />
                <span className="off-rust-text">{copy.contact.titleLine2}</span>
              </h2>
              <p className="off-lead">
                {copy.contact.leadPrefix}
                <a
                  href={`mailto:${copy.contact.emailAddress}`}
                  style={{
                    color: 'var(--off-cream-ink)',
                    fontWeight: 600,
                    textDecoration: 'none',
                    borderBottom: '1.5px solid var(--off-rust)',
                  }}
                >
                  {copy.contact.emailAddress}
                </a>
                {copy.contact.leadSuffix}
              </p>
            </div>

            <div className="off-contact-card">
              <form onSubmit={handleContactSubmit} noValidate>
                <div className="off-form-row-2">
                  <div className="off-field">
                    <label htmlFor="off-contact-name">{copy.contact.nameLabel}</label>
                    <input
                      id="off-contact-name"
                      type="text"
                      autoComplete="name"
                      required
                      placeholder={copy.contact.namePlaceholder}
                      value={contactName}
                      onChange={(e) => {
                        setContactName(e.target.value)
                        setContactSent(false)
                      }}
                    />
                  </div>
                  <div className="off-field">
                    <label htmlFor="off-contact-email">{copy.contact.emailLabel}</label>
                    <input
                      id="off-contact-email"
                      type="email"
                      autoComplete="email"
                      required
                      placeholder={copy.contact.emailPlaceholder}
                      value={contactEmail}
                      onChange={(e) => {
                        setContactEmail(e.target.value)
                        setContactSent(false)
                      }}
                    />
                  </div>
                </div>

                <div className="off-field">
                  <label htmlFor="off-contact-topic">{copy.contact.topicLabel}</label>
                  <select
                    id="off-contact-topic"
                    value={contactTopicIdx}
                    onChange={(e) => setContactTopicIdx(Number(e.target.value))}
                  >
                    {copy.contact.topics.map((topic, idx) => (
                      <option key={topic} value={idx}>
                        {topic}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="off-field">
                  <label htmlFor="off-contact-msg">{copy.contact.msgLabel}</label>
                  <textarea
                    id="off-contact-msg"
                    rows={4}
                    required
                    placeholder={copy.contact.msgPlaceholder}
                    value={contactMsg}
                    onChange={(e) => {
                      setContactMsg(e.target.value)
                      setContactSent(false)
                    }}
                  />
                </div>

                <div aria-live="polite" style={{ minHeight: 22, marginBottom: 10 }}>
                  {contactErrorKey && (
                    <p role="alert" style={{ margin: 0, fontSize: 13, color: 'var(--off-brick)', fontWeight: 500 }}>
                      {copy.contact[contactErrorKey]}
                    </p>
                  )}
                  {contactSent && (
                    <p style={{ margin: 0, fontSize: 13, color: 'var(--off-olive)', fontWeight: 600 }}>
                      {copy.contact.successMsg}
                    </p>
                  )}
                </div>

                <button type="submit" className="off-btn-primary">
                  {copy.contact.submitLabel}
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
                {copy.ctaBand.eyebrow}
              </p>
              <h2 className="off-h2">{copy.ctaBand.title}</h2>
              <p style={{ margin: '14px 0 0', fontSize: 16, maxWidth: '46ch', color: 'rgba(18, 17, 16, 0.84)' }}>
                {copy.ctaBand.desc}
              </p>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 12 }}>
              <a href="/workbench" className="off-btn-obsidian">
                {copy.ctaBand.primaryCta}
              </a>
              <span style={{ fontSize: 13, color: 'rgba(18, 17, 16, 0.8)' }}>
                {copy.ctaBand.subPrefix}{' '}
                <a
                  href="/workbench"
                  style={{
                    color: '#121110',
                    fontWeight: 700,
                    textDecoration: 'underline',
                    textUnderlineOffset: 3,
                  }}
                >
                  {copy.ctaBand.subLink}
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
              <p
                style={{
                  margin: '14px 0 0',
                  fontSize: 13.5,
                  lineHeight: 1.65,
                  color: 'var(--off-dark-muted)',
                  maxWidth: '30ch',
                }}
              >
                {copy.footer.brandDesc}
              </p>
            </div>

            {copy.footer.cols.map((col) => (
              <div key={col.title}>
                <h3 className="off-footer-col-title">{col.title}</h3>
                <ul className="off-footer-links">
                  {col.links.map((lk) => (
                    <li key={lk.label}>
                      <a href={lk.href}>{lk.label}</a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          <div className="off-footer-bottom">
            <div className="off-tech-badges">
              <span>{copy.footer.trustPrefix}</span>
              {copy.footer.trustBadges.map((badge) => (
                <span key={badge} className="off-tech-badge">
                  {badge}
                </span>
              ))}
              <LayoutGrid size={13} aria-hidden="true" style={{ opacity: 0.7 }} />
            </div>
            <span>{copy.footer.copyright}</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
