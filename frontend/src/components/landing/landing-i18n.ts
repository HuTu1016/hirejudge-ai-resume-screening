export type OfficialLang = 'zh' | 'en'

export interface BilingualCandidate {
  id: string
  blindCode: string
  realName: string
  status: string
  heroStatus: string
  score: number
  isTop?: boolean
  dims: { label: string; value: number }[]
  matched: string[]
  missing: string[]
  evidenceQuote: string
  heroEvidence: string
  summary: string
  heroVerdict: string
}

export interface OfficialCopy {
  pageTitle: string
  skipToContent: string
  navAriaLabel: string
  mobileNavAriaLabel: string
  navItems: { id: string; label: string }[]
  themeToLight: string
  themeToDark: string
  langToggleAria: string
  signInLabel: string
  startNowLabel: string
  openMenuAria: string
  closeMenuAria: string
  mobileWorkbenchLink: string

  hero: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    lead: string
    primaryCta: string
    secondaryCta: string
    checks: string[]
    cardAria: string
    cardMetaLeft: string
    cardMetaRight: string
    jobTitle: string
    caption: string
    blindOn: string
    blindOff: string
    stage: {
      windowBreadcrumb: string
      pauseDemo: string
      resumeDemo: string
      sidebarNav: string[]
      activeJobCount: string
      weights: { label: string; pct: string }[]
      colCandidate: string
      colTags: string
      colVerify: string
      colScore: string
      verifyingLabel: string
      verifiedLabel: string
      privacyCard: {
        badge: string
        title: string
        activeLabel: string
        standbyLabel: string
        nameField: string
        contactField: string
        contactRaw: string
        contactMasked: string
        llmRuleLabel: string
        llmRuleVal: string
      }
      copilotCard: {
        title: string
        modeBadge: string
        prompt: string
        steps: string[]
        footerNote: string
      }
      evidenceCard: {
        title: string
        quoteLabel: string
        matchedLabel: string
        missingLabel: string
      }
    }
  }

  candidates: BilingualCandidate[]

  stats: { value: string; label: string }[]

  problem: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    lead: string
    managerHeading: string
    candidateHeading: string
    managerPains: string[]
    candidatePains: string[]
  }

  meet: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    pipelineAria: string
    pipelineSteps: string[]
    subEyebrow: string
    capabilities: { title: string; desc: string }[]
    cta: string
    ctaNote: string
  }

  howItWorks: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    lead: string
    steps: { title: string; desc: string; tagPrefix: string; tagHighlight?: string }[]
    cta: string
    ctaNote: string
  }

  features: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    scoring: {
      eyebrow: string
      title: string
      bullets: string[]
      cardAria: string
      cardMetaLeft: string
      cardMetaRight: string
      overallLabel: string
      decideLine1: string
      decideLine2: string
      weightPrefix: string
      dimWeights: { name: string; weight: string; dimIdx: number }[]
      matchedHeading: string
      missingHeading: string
    }
    interview: {
      eyebrow: string
      title: string
      bullets: string[]
      cardAria: string
      cardMetaLeft: string
      cardMetaRight: string
      cardTitle: string
      dayLabel: string
      timeTitle: string
      timeSub: string
      avatar1: string
      avatar2: string
      panelNote: string
      resultLabel: string
      resultBadge: string
      starsAria: string
      feedback: string
    }
    email: {
      eyebrow: string
      title: string
      bullets: string[]
      cardAria: string
      cardMetaLeft: string
      cardMetaRight: string
      cardTitle: string
      fromLabel: string
      fromVal: string
      toLabel: string
      toVal: string
      subjectLabel: string
      subjectVal: string
      body: string
      sentFooter: string
    }
    cta: string
    ctaNote: string
  }

  autopilot: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    lead: string
    columns: { tag: string; title: string; desc: string }[]
    quote: string
    cta: string
  }

  pricing: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    lead: string
    plans: {
      name: string
      badge?: string
      price: string
      unit: string
      desc: string
      bullets: string[]
      cta: string
      href: string
      featured?: boolean
    }[]
  }

  faq: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    leadPrefix: string
    leadLink: string
    items: { q: string; a: string }[]
  }

  contact: {
    eyebrow: string
    titleLine1: string
    titleLine2: string
    leadPrefix: string
    leadSuffix: string
    emailAddress: string
    nameLabel: string
    namePlaceholder: string
    emailLabel: string
    emailPlaceholder: string
    topicLabel: string
    topics: string[]
    msgLabel: string
    msgPlaceholder: string
    submitLabel: string
    errName: string
    errEmail: string
    errMsg: string
    successMsg: string
  }

  ctaBand: {
    eyebrow: string
    title: string
    desc: string
    primaryCta: string
    subPrefix: string
    subLink: string
  }

  footer: {
    brandDesc: string
    cols: { title: string; links: { label: string; href: string }[] }[]
    trustPrefix: string
    trustBadges: string[]
    copyright: string
  }
}

export const OFFICIAL_COPY: Record<OfficialLang, OfficialCopy> = {
  zh: {
    pageTitle: '智筛 HireJudge — 企业级智能简历筛选与招聘决策平台',
    skipToContent: '跳至正文内容',
    navAriaLabel: '主导航',
    mobileNavAriaLabel: '移动端导航',
    navItems: [
      { id: 'how-it-works', label: '工作流程' },
      { id: 'features', label: '核心功能' },
      { id: 'autopilot', label: '智能协同' },
      { id: 'pricing', label: '版本方案' },
      { id: 'faq', label: '常见问题' },
      { id: 'contact', label: '联系我们' },
    ],
    themeToLight: '切换至浅色外观',
    themeToDark: '切换至深色外观',
    langToggleAria: '切换界面语言为英文',
    signInLabel: '登录工作台',
    startNowLabel: '立即体验',
    openMenuAria: '打开导航菜单',
    closeMenuAria: '关闭导航菜单',
    mobileWorkbenchLink: '进入招聘工作台 →',

    hero: {
      eyebrow: '智能招聘决策平台 · 从简历初筛到正式录用',
      titleLine1: '精准招对合适的人，',
      titleLine2: '不必逐份翻阅简历。',
      lead: '智筛 HireJudge 帮助企业自动化完成简历评分、原文依据核验、送模隐私脱敏与候选人进度通知，让招聘团队与业务面试官专注于真正匹配的人选。',
      primaryCta: '立即进入招聘工作台',
      secondaryCta: '了解工作流程',
      checks: ['开箱即用 · 无需复杂配置', '送入大模型前自动脱敏 · 严守隐私安全', '每项评分直连简历原文依据'],
      cardAria: '交互式智能排序与送模脱敏演示卡片',
      cardMetaLeft: '演示岗位 · 智能排序',
      cardMetaRight: '按匹配度推荐',
      jobTitle: '资深后端研发工程师',
      caption: '自动完成解析、评分与优先排序',
      blindOn: '大模型送模脱敏态',
      blindOff: '团队实名视图',
      stage: {
        windowBreadcrumb: '岗位与候选人 · 资深后端研发工程师',
        pauseDemo: '暂停演示',
        resumeDemo: '恢复演示',
        sidebarNav: ['招聘智能体', '岗位与候选人', '招聘进度', 'Offer 与发件箱', '知识库与记忆'],
        activeJobCount: '128 份 → 推荐 12 人',
        weights: [
          { label: '技能', pct: '35%' },
          { label: '项目', pct: '30%' },
          { label: '年限', pct: '20%' },
          { label: '学历', pct: '15%' },
        ],
        colCandidate: '候选人',
        colTags: '核心命中',
        colVerify: '核验结论',
        colScore: '匹配度',
        verifyingLabel: '核验中…',
        verifiedLabel: '已核验',
        privacyCard: {
          badge: '隐私金库',
          title: '隐私零外泄 · 仅送脱敏履历',
          activeLabel: '已脱敏',
          standbyLabel: '脱敏护航',
          nameField: '姓名',
          contactField: '手机',
          contactRaw: '138****9021',
          contactMasked: '[已加密隔离]',
          llmRuleLabel: '安全结果',
          llmRuleVal: 'AES-GCM 隔离 · 隐私不出内网',
        },
        copilotCard: {
          title: 'HireJudge Copilot',
          modeBadge: '人工审批',
          prompt: '对比 Top 2 并生成一面追问与约面',
          steps: [
            '已核验 6 处简历原文依据',
            '已输出 5 道定制面试追问',
            '约面邮件已就绪 · 待确认发送',
          ],
          footerNote: '每步可追溯 · 确认后再发送',
        },
        evidenceCard: {
          title: '原文依据',
          quoteLabel: '核心原文证据',
          matchedLabel: '命中',
          missingLabel: '待核实',
        },
      },
    },

    candidates: [
      {
        id: 'c1',
        blindCode: '候选人 001',
        realName: '林致远',
        status: '强烈推荐 · 建议安排初面',
        heroStatus: '强烈推荐 · 进入初面',
        score: 92,
        isTop: true,
        dims: [
          { label: '技能匹配', value: 94 },
          { label: '工作年限', value: 88 },
          { label: '项目经验', value: 93 },
          { label: '教育背景', value: 90 },
        ],
        matched: ['企业级系统架构', '核心业务落地', '团队管理', '跨部门协作'],
        missing: ['海外市场经验'],
        evidenceQuote:
          '【简历原文依据 01】主导企业核心业务平台从零到一建设与迭代，带领 12 人研发团队完成多期交付，核心业务处理效率提升 41%。',
        heroEvidence: '主导核心平台 0→1 建设，带队 12 人交付，处理效率提升 41%。',
        summary: '具备 6 年中大型企业级系统架构与项目落地经验，核心能力与岗位要求高度契合，仅在海外业务拓展方面尚待面试确认。',
        heroVerdict: '评估结论：6 年核心架构实战，效率提升 41%，建议直通初面。',
      },
      {
        id: 'c2',
        blindCode: '候选人 002',
        realName: '苏婉清',
        status: '建议复核 · 需重点面谈核实',
        heroStatus: '建议复核 · 核实统筹深度',
        score: 81,
        dims: [
          { label: '技能匹配', value: 84 },
          { label: '工作年限', value: 78 },
          { label: '项目经验', value: 82 },
          { label: '教育背景', value: 86 },
        ],
        matched: ['业务流程设计', '数据分析', '产品交付', '客户调研'],
        missing: ['大型团队管理', '复杂项目统筹'],
        evidenceQuote:
          '【简历原文依据 02】负责企业内部业务数字化平台需求规划与上线推进，核心流程流转准确率提升至 91.4%。',
        heroEvidence: '负责业务数字化平台上线，核心流程准确率达 91.4%。',
        summary: '专业基础扎实、业务理解清晰，但在独立统筹大型跨部门项目方面履历相对较少，建议一面围绕项目管理深度展开追问。',
        heroVerdict: '评估结论：业务流程准确率 91.4%，建议一面核实大团队统筹经验。',
      },
      {
        id: 'c3',
        blindCode: '候选人 003',
        realName: '陈明哲',
        status: '已入人才库 · 暂不符合当前岗位',
        heroStatus: '已入人才库 · 暂不匹配',
        score: 64,
        dims: [
          { label: '技能匹配', value: 66 },
          { label: '工作年限', value: 60 },
          { label: '项目经验', value: 62 },
          { label: '教育背景', value: 75 },
        ],
        matched: ['基础数据处理', '报表整理'],
        missing: ['系统架构经验', '项目全流程负责', '核心业务实战'],
        evidenceQuote:
          '【简历原文依据 03】过往工作以日常数据报表维护与基础信息整理为主，暂未承担核心系统设计与完整项目交付职责。',
        heroEvidence: '以日常报表维护为主，暂无核心架构主导与完整交付经历。',
        summary: '履历偏重基础数据支持方向，与当前核心岗位要求存在差距，系统已将其自动分类归档至企业人才库，便于后续其他岗位匹配。',
        heroVerdict: '评估结论：偏重日常报表支持，已自动归档至企业人才库。',
      },
    ],

    stats: [
      { value: '10 倍提效', label: '批量简历自动化解析与四维初筛排序，显著缩短初筛周期' },
      { value: '100% 可溯源', label: '每一条匹配理由与风险提示均直接关联简历原文片段' },
      { value: '全流程留痕', label: '隐私信息加密隔离，关键审批、发信与调分操作全程可审计' },
    ],

    problem: {
      eyebrow: '行业现状 · 常见痛点',
      titleLine1: '招聘本不该',
      titleLine2: '如此耗时费力。',
      lead: '岗位一经发布，简历堆积、标准不一与沟通延迟往往随之而来。',
      managerHeading: '对于招聘团队与面试官',
      candidateHeading: '对于求职候选人',
      managerPains: [
        '单一岗位收到数百份简历，招聘人员与业务负责人难以逐份细读',
        '筛选高度依赖个人主观经验，缺少客观统一的评分标准与原文依据',
        '约面、通过与婉拒通知需手动逐一发送，沟通耗时长且容易疏漏',
        '多位面试官提问缺乏协同，面试记录分散在文档与即时通讯工具中',
        '简历时间线冲突、内容注水或异常信息难以在初筛阶段及时识别',
        '姓名、性别、年龄等非能力信息容易造成隐性偏见，影响招聘公平性',
        '过往优秀的未录用候选人未能有效沉淀，新岗位开启时难以再次检索复用',
        '一次不匹配的录用决策，会显著拉长业务周期并增加用人成本',
      ],
      candidatePains: [
        '简历投递后缺乏明确回执，候选人无法确认是否进入评估流程',
        '初筛反馈周期过长，优质候选人在等待过程中容易转向其他机会',
        '未通过初筛或面试后未能及时获得礼貌回复，影响企业雇主品牌形象',
        '面试安排变更与会前提醒不够规范，整体应聘体验缺乏专业感',
        '终面结束后定薪与录用审批进度不清晰，候选人等待过程充满不确定性',
      ],
    },

    meet: {
      eyebrow: '认识智筛 · 一体化招聘闭环',
      titleLine1: '完整的招聘工作流，',
      titleLine2: '汇聚于同一智能工作台。',
      pipelineAria: '七阶段招聘全流程',
      pipelineSteps: ['简历汇总', '智能初筛', '原文核验', '通知触达', '面试评估', '面评校准', '录用发函'],
      subEyebrow: '全流程协同 · 8 项核心能力原生集成',
      capabilities: [
        {
          title: '有据可依的智能初筛',
          desc: '按岗位核心技能、项目经验、工作年限与教育背景自动综合评分，每条结论均标明简历原文出处。',
        },
        {
          title: '大模型隐私脱敏保护',
          desc: '简历送入外部大模型前自动剥离姓名、手机、邮箱与证件号并加密存储，企业内部授权成员直接高效查看真实档案。',
        },
        {
          title: '全流程招聘智能助手',
          desc: '通过自然语言即可完成岗位拆解、候选人横向对比、招聘转化诊断、制度查询与办公表格分析。',
        },
        {
          title: '定制化面试提问单',
          desc: '结合候选人履历亮点与待核实事项，自动生成结构化重点面试题及评估参考，一键分享给面试官。',
        },
        {
          title: '规范化候选人邮件触达',
          desc: '内置约面邀请、面试通过、礼貌婉拒与正式录用全流程邮件模板，支持企业邮箱直发与防重复发送校验。',
        },
        {
          title: '面评沉淀与录用审批',
          desc: '统一记录各轮面试评价、人工分数复核与定薪审批进度，确保每一项关键录用决定清晰可追溯。',
        },
        {
          title: '企业人才库智能复用',
          desc: '未进入本轮录用的优质候选人自动分类归档，后续开启新岗位时可按能力要求一键检索并重新激活。',
        },
        {
          title: '企业知识库与质量门控',
          desc: '支持导入公司薪酬职级、试用期与招聘规范制度随时问答；内置异常简历识别与多维度质量校验机制。',
        },
      ],
      cta: '立即进入工作台体验',
      ctaNote: '无需绑定支付方式 · 支持在线体验与企业私有化部署',
    },

    howItWorks: {
      eyebrow: '工作流程 · 简洁高效',
      titleLine1: '从发布岗位到正式录用，',
      titleLine2: '只需三个步骤。',
      lead: '您只需明确岗位要求，繁杂的简历初筛、重点提炼与进度跟进交由智筛完成。',
      steps: [
        {
          title: '发布岗位并设定筛选标准',
          desc: '录入职位描述或由智能助手协助完善要求，灵活设定技能、项目、经验与学历评分权重及必备任职门槛。',
          tagPrefix: '岗位标准 · 权重与门槛配置',
        },
        {
          title: '批量上传简历自动评估排序',
          desc: '支持拖拽批量上传 PDF 与 Word 简历，系统自动完成隐私脱敏、综合打分并标记每条结论对应的原文位置。',
          tagPrefix: '综合匹配度',
          tagHighlight: '92 / 100',
        },
        {
          title: '协同面试、复核并完成录用',
          desc: '一键生成针对性面试提问单，沉淀面试官评价与人工分数复核结果，经审批确认后统一发出约面或录用通知。',
          tagPrefix: '面试评价 · 录用审批闭环',
        },
      ],
      cta: '立即创建首个招聘岗位',
      ctaNote: '支持批量拖拽上传简历 · 实时查看解析进度',
    },

    features: {
      eyebrow: '核心功能 · 产品实景',
      titleLine1: '走进智筛工作台，',
      titleLine2: '清晰透明的核验体验。',
      scoring: {
        eyebrow: '智能评分与原文核验',
        title: '不仅知道谁合适，更清楚为什么合适。',
        bullets: [
          '四维百分制评分清晰拆解，调整岗位权重即可实时重算排序',
          '已匹配能力与待核实短板一目了然，点击依据标签直达简历原句',
          '核验侧栏支持自由拉伸，拉宽后自动呈现左侧简历原文与右侧结论双栏对照',
        ],
        cardAria: '智能四维评分卡示例',
        cardMetaLeft: '核验面板示例',
        cardMetaRight: '资深后端研发工程师',
        overallLabel: '综合匹配度',
        decideLine1: '最终决策权',
        decideLine2: '始终由您掌握',
        weightPrefix: '权重 ',
        dimWeights: [
          { name: '技能匹配', weight: '35%', dimIdx: 0 },
          { name: '项目经验', weight: '30%', dimIdx: 2 },
          { name: '工作年限', weight: '20%', dimIdx: 1 },
          { name: '教育背景', weight: '15%', dimIdx: 3 },
        ],
        matchedHeading: '已匹配要点',
        missingHeading: '待核实项',
      },
      interview: {
        eyebrow: '定制面试题与面评协作',
        title: '重点追问一触即达，面评记录有据可依。',
        bullets: [
          '针对每位候选人的履历亮点与待核实项，自动生成带评估要点的定制面试提问单',
          '面试打分、评语与人工复核记录统一沉淀，多人协作互不覆盖且完整可回溯',
          '未通过候选人自动归档至企业人才库，通过后可直接发起定薪与电子录用函审批',
        ],
        cardAria: '面试安排与结构化面评示例',
        cardMetaLeft: '面试协作示例',
        cardMetaRight: '视频面试 · 会议同步',
        cardTitle: '专业初面 · 林致远',
        dayLabel: '周四',
        timeTitle: '上午 10:30 · 60 分钟',
        timeSub: '已生成 5 道定制化面试题 · 面试官与候选人日程已同步',
        avatar1: 'HR',
        avatar2: '业务',
        panelNote: '2 位面试官协同评审',
        resultLabel: '面试评估结论',
        resultBadge: '建议录用 · 88 分',
        starsAria: '面试评分 4 星',
        feedback:
          '对复杂业务平台拆分与系统稳定性保障思路清晰，过往项目复盘数据详实，与团队当前发展阶段高度匹配，建议推进至定薪与录用审批。',
      },
      email: {
        eyebrow: '候选人邮件与进度触达',
        title: '让每一位候选人及时获得清晰回应。',
        bullets: [
          '涵盖约面邀请、面试通过、礼貌婉拒与正式录用全流程可编辑模板',
          '支持对接企业自有邮箱直接发信，发送前均经确认把关，杜绝误发漏发',
          '每一封通知与录用函自动归档至发件箱与候选人履历记录，投递状态随时可查',
        ],
        cardAria: '候选人邮件模板示例',
        cardMetaLeft: '邮件通知示例',
        cardMetaRight: '全流程标准模板',
        cardTitle: '面试邀请通知 · 资深后端研发工程师',
        fromLabel: '发件人',
        fromVal: 'recruiting@hirejudge.cn',
        toLabel: '收件人',
        toVal: '林致远（发送前自动匹配候选人加密邮箱）',
        subjectLabel: '主题',
        subjectVal: '【智筛招聘】资深后端研发工程师 — 初面邀请通知',
        body: '您好，非常感谢您投递我们的资深后端研发工程师岗位。经过初筛评估，我们诚挚邀请您于本周四上午 10:30 参加线上面试，期待与您深入交流……',
        sentFooter: '已发送 · 同步归档至发件箱与候选人时间线',
      },
      cta: '进入在线工作台亲自体验',
      ctaNote: '完整开放智能助手对话、简历核验与历史会话持久化管理',
    },

    autopilot: {
      eyebrow: '智能协同 · 安全可控',
      titleLine1: '过程清晰可见，',
      titleLine2: '审批可控可撤回。',
      lead: '按团队管理习惯设定操作权限，智能助手在后台高效协同，每一步分析与执行均透明可查。',
      columns: [
        {
          tag: '透明分析',
          title: '思考过程与执行步骤清晰呈现',
          desc: '每次提问先概括任务目标与交付内容，并完整展示推理过程、调用步骤与处理耗时，告别黑盒式回复。',
        },
        {
          tag: '高效交付',
          title: '多维对比、诊断与文档即时预览',
          desc: '一句话即可生成候选人横向对比表、招聘转化诊断、办公表格统计，以及支持在线直接预览与下载的网页或报告文档。',
        },
        {
          tag: '权限把关',
          title: '人工审批确认与限时一键撤回',
          desc: '默认模式下所有写操作与外发邮件均需人工确认后执行；开启高效自动模式后，常规操作仍保留限时一键撤回保障。',
        },
      ],
      quote: '最终决定权始终掌握在您手中，随时可按需切换「人工审批」或「高效自动」模式。',
      cta: '立即体验招聘智能助手',
    },

    pricing: {
      eyebrow: '版本方案 · 透明清晰',
      titleLine1: '清晰透明的版本方案，',
      titleLine2: '核心功能全部包含。',
      lead: '支持免费本地部署体验，也面向成长型团队与中大型企业提供标准托管及私有化交付，不按面试官人数重复计费。',
      plans: [
        {
          name: '开源体验版',
          price: '¥0',
          unit: '免费本地部署',
          desc: '全功能本地运行，快速搭建完整智能招聘工作台。',
          bullets: [
            '招聘智能助手全流程对话与办公文档分析',
            '大模型送模脱敏保护与简历原文证据核验',
            '企业知识库、人才库沉淀与质量校验工具',
          ],
          cta: '立即进入工作台',
          href: '/workbench',
        },
        {
          name: '团队托管版',
          price: '¥299',
          unit: '每月 · 不限成员数',
          desc: '按月灵活订阅，随时调整，无额外席位与开通费用。',
          bullets: [
            '不限在招岗位数量与候选人简历存储空间',
            '多通道智能模型自动切换，高峰期稳定响应',
            '企业专属域名发信与自动化录用通知流程',
          ],
          cta: '预约团队试用',
          href: '#contact',
        },
        {
          name: '企业私有化版',
          badge: '推荐方案',
          price: '¥2,390',
          unit: '每年 · 节省 20%',
          desc: '专有环境部署与自有模型接入，满足严苛合规审计要求。',
          bullets: [
            '全量企业内网私有化部署，候选人数据全程不出内网',
            '支持对接飞书、钉钉、企业统一登录与内部审批流',
            '专属行业评估标准定制与企业级技术响应保障',
          ],
          cta: '联系企业部署顾问',
          href: '#contact',
          featured: true,
        },
      ],
    },

    faq: {
      eyebrow: '常见问题 · 使用解答',
      titleLine1: '常见问题，',
      titleLine2: '为您清晰解答。',
      leadPrefix: '未找到您关心的问题？',
      leadLink: '直接提交留言',
      items: [
        {
          q: '智筛 HireJudge 是如何对每份简历进行评分的？评估结果是否客观可靠？',
          a: '系统会先对上传的简历进行标准化解析与隐私脱敏，再依据您在岗位中设定的能力权重与任职门槛逐项评估。每一项得分与推荐理由都直接关联简历原文片段，招聘人员在核验面板中点击即可对照原句复核，避免缺乏依据的主观臆断。',
        },
        {
          q: '系统会在未经确认的情况下自动淘汰候选人或外发邮件吗？',
          a: '不会。所有涉及候选人状态变更、岗位规则调整及对外发送邮件的关键操作，均设有严格的权限确认机制。默认模式下，系统会先呈现完整的操作预览卡片，经由授权的招聘负责人人工确认后方可执行；即便开启高效自动模式，核心敏感操作仍需人工审批，且常规操作支持限时一键撤回。',
        },
        {
          q: '系统如何兼顾企业内部高效协作与候选人隐私数据安全？',
          a: '简历进入系统时，候选人的姓名、手机号、邮箱与身份证号会自动识别并加密存入隐私金库，仅将脱敏后的履历正文送入外部大模型进行评分与分析，彻底防止隐私泄露给第三方模型。同时，已登录且具备对应岗位权限的企业成员（HR、业务面试官、审批主管）可在工作台直接查看候选人真实姓名与联系方式（身份证号永久不明文展示或导出），兼顾安全合规与招聘协同效率。',
        },
        {
          q: '除了筛选简历，智能助手还能协助 HR 团队处理哪些日常工作？',
          a: '除招聘筛选外，智能助手还可协助完成多候选人横向对比分析、招聘漏斗转化诊断、定制面试题、整理招聘周报，同时支持查阅企业内部规章制度、分析上传的 Excel 或文档附件，以及直接生成可在线预览的网页与结构化文档。',
        },
        {
          q: '是否支持使用公司自己的企业邮箱发送约面和录用通知？',
          a: '支持。系统可对接您现有的企业邮箱或常用工作邮箱，直接使用企业官方发信地址发送约面邀请、进度反馈与正式录用通知书。在未启用正式发信前，系统亦支持模拟预演模式，便于团队安全测试全流程模板。',
        },
        {
          q: '我们非常重视简历数据安全，是否支持企业内部私有化部署？',
          a: '完全支持。智筛 HireJudge 提供标准容器化部署方案，可完整部署在企业自有服务器或专有云环境中，确保岗位信息、候选人简历与面试评价数据完全留存于企业内部，并支持接入企业合规的大模型服务。',
        },
      ],
    },

    contact: {
      eyebrow: '联系我们 · 咨询支持',
      titleLine1: '还有其他疑问？',
      titleLine2: '我们随时为您解答。',
      leadPrefix: '欢迎发送邮件至 ',
      leadSuffix: '，或直接进入在线工作台体验完整招聘流程。',
      emailAddress: 'support@hirejudge.cn',
      nameLabel: '姓名 / 称呼',
      namePlaceholder: '例如：张经理',
      emailLabel: '工作邮箱',
      emailPlaceholder: 'you@company.com',
      topicLabel: '咨询主题',
      topics: ['私有化部署与产品演示', '企业邮箱与内部系统对接', '团队版试用与报价咨询', '其他产品问题'],
      msgLabel: '需求说明',
      msgPlaceholder: '请简要说明您的企业规模、月均简历处理量或期望了解的功能场景…',
      submitLabel: '提交咨询留言',
      errName: '请填写您的姓名或称呼（至少 2 个字符）。',
      errEmail: '请填写有效的企业或工作邮箱地址。',
      errMsg: '请简要说明您的团队规模或招聘需求（至少 6 个字符）。',
      successMsg: '已收到您的咨询留言，我们将在 1 个工作日内通过邮箱与您取得联系。',
    },

    ctaBand: {
      eyebrow: '智筛 HIREJUDGE',
      title: '告别低效繁琐的简历初筛。',
      desc: '减少机械重复的简历翻阅时间，把团队最宝贵的判断力留给真正值得录用的人选。',
      primaryCta: '立即进入招聘工作台',
      subPrefix: '已有企业账号？',
      subLink: '直接打开工作台',
    },

    footer: {
      brandDesc: '面向企业招聘团队的智能简历筛选与人才决策平台，让每一项人才评估客观透明、有据可依。',
      cols: [
        {
          title: '产品介绍',
          links: [
            { label: '工作流程', href: '#how-it-works' },
            { label: '核心功能', href: '#features' },
            { label: '智能协同与审批', href: '#autopilot' },
            { label: '版本与部署', href: '#pricing' },
            { label: '常见问题', href: '#faq' },
          ],
        },
        {
          title: '功能模块',
          links: [
            { label: '招聘智能助手', href: '/workbench' },
            { label: '岗位与候选人看板', href: '/workbench' },
            { label: '企业人才库', href: '/workbench' },
            { label: '企业知识库', href: '/workbench' },
          ],
        },
        {
          title: '快速入口',
          links: [
            { label: '招聘工作台入口', href: '/workbench' },
            { label: '企业账号统一登录', href: '/workbench' },
            { label: '预约产品演示', href: '#contact' },
          ],
        },
        {
          title: '安全与合规',
          links: [
            { label: '大模型隐私脱敏保护', href: '#faq' },
            { label: '审批确认与撤回机制', href: '#faq' },
            { label: '技术支持与咨询', href: '#contact' },
          ],
        },
      ],
      trustPrefix: '安全保障',
      trustBadges: ['隐私加密隔离', '全程操作留痕', '支持私有化部署'],
      copyright: '© 2026 智筛 HIREJUDGE · 保留所有权利',
    },
  },

  en: {
    pageTitle: 'HireJudge — Enterprise AI Resume Screening & Hiring Decision Platform',
    skipToContent: 'Skip to main content',
    navAriaLabel: 'Primary navigation',
    mobileNavAriaLabel: 'Mobile navigation',
    navItems: [
      { id: 'how-it-works', label: 'How it works' },
      { id: 'features', label: 'Features' },
      { id: 'autopilot', label: 'Collaboration' },
      { id: 'pricing', label: 'Plans' },
      { id: 'faq', label: 'FAQ' },
      { id: 'contact', label: 'Contact' },
    ],
    themeToLight: 'Switch to light appearance',
    themeToDark: 'Switch to dark appearance',
    langToggleAria: 'Switch language to Chinese',
    signInLabel: 'Sign in',
    startNowLabel: 'Open App',
    openMenuAria: 'Open navigation menu',
    closeMenuAria: 'Close navigation menu',
    mobileWorkbenchLink: 'Open Hiring Workbench →',

    hero: {
      eyebrow: 'AI-POWERED HIRING · FROM APPLICATION TO OFFER',
      titleLine1: 'Hire the right person',
      titleLine2: 'without reading every resume.',
      lead: 'HireJudge scores every applicant against your role criteria, links every conclusion to exact resume evidence, strips PII before any external AI call, and keeps every candidate informed.',
      primaryCta: 'Open Hiring Workbench',
      secondaryCta: 'See how it works',
      checks: [
        'Ready out of the box',
        'Automatic PII masking before LLM calls',
        'Every score backed by resume citations',
      ],
      cardAria: 'Interactive candidate ranking and AI privacy protection preview card',
      cardMetaLeft: 'EXAMPLE ROLE',
      cardMetaRight: 'RANKED BY FIT',
      jobTitle: 'Senior Backend Engineer',
      caption: 'SCORED, RANKED AND SHORTLISTED FOR YOU.',
      blindOn: 'LLM sanitized view',
      blindOff: 'Team real-name view',
      stage: {
        windowBreadcrumb: 'Jobs & Candidates · Senior Backend Engineer',
        pauseDemo: 'Pause',
        resumeDemo: 'Play',
        sidebarNav: ['AI Assistant', 'Jobs & Candidates', 'Pipeline', 'Offers & Outbox', 'Knowledge Base'],
        activeJobCount: '128 → 12 shortlisted',
        weights: [
          { label: 'Skills', pct: '35%' },
          { label: 'Projects', pct: '30%' },
          { label: 'Exp', pct: '20%' },
          { label: 'Edu', pct: '15%' },
        ],
        colCandidate: 'Candidate',
        colTags: 'Matched',
        colVerify: 'Verdict',
        colScore: 'Fit',
        verifyingLabel: 'Checking…',
        verifiedLabel: 'Verified',
        privacyCard: {
          badge: 'PII Vault',
          title: 'Zero PII Sent to LLMs',
          activeLabel: 'Masked',
          standbyLabel: 'Protected',
          nameField: 'Name',
          contactField: 'Phone',
          contactRaw: '138****9021',
          contactMasked: '[ENCRYPTED]',
          llmRuleLabel: 'Guarantee',
          llmRuleVal: 'AES-GCM · Local Vault Only',
        },
        copilotCard: {
          title: 'HireJudge Copilot',
          modeBadge: 'Approval Gate',
          prompt: 'Compare Top 2 & prep round-1 invite',
          steps: [
            '6 resume citations verified',
            '5 tailored interview questions ready',
            'Invite drafted · awaiting OK',
          ],
          footerNote: 'Auditable · Sends only on approval',
        },
        evidenceCard: {
          title: 'Source Proof',
          quoteLabel: 'Key evidence',
          matchedLabel: 'Matched',
          missingLabel: 'To verify',
        },
      },
    },

    candidates: [
      {
        id: 'c1',
        blindCode: 'Candidate 001',
        realName: 'Lin Zhiyuan',
        status: 'STRONG FIT · SHORTLISTED',
        heroStatus: 'STRONG FIT · INTERVIEW',
        score: 92,
        isTop: true,
        dims: [
          { label: 'SKILLS', value: 94 },
          { label: 'EXPERIENCE', value: 88 },
          { label: 'PROJECTS', value: 93 },
          { label: 'EDUCATION', value: 90 },
        ],
        matched: ['System Architecture', 'Core Delivery', 'Team Leadership', 'Cross-functional'],
        missing: ['Overseas expansion'],
        evidenceQuote:
          '[Source 01] Led end-to-end architecture and rollout of core enterprise platform with a 12-person engineering team, improving processing efficiency by 41%.',
        heroEvidence: 'Led core platform 0→1 with 12 engineers; +41% throughput.',
        summary:
          'Six years of enterprise system architecture and full-cycle delivery experience. Strongly aligned on core technical and leadership requirements.',
        heroVerdict: 'Verdict: 6 yrs core architecture, +41% throughput — advance to round 1.',
      },
      {
        id: 'c2',
        blindCode: 'Candidate 002',
        realName: 'Su Wanqing',
        status: 'REVIEW · VERIFY IN INTERVIEW',
        heroStatus: 'REVIEW · PROBE SCOPE',
        score: 81,
        dims: [
          { label: 'SKILLS', value: 84 },
          { label: 'EXPERIENCE', value: 78 },
          { label: 'PROJECTS', value: 82 },
          { label: 'EDUCATION', value: 86 },
        ],
        matched: ['Process Design', 'Data Analytics', 'Product Delivery', 'Client Research'],
        missing: ['Large team leadership', 'Program governance'],
        evidenceQuote:
          '[Source 02] Designed and launched internal workflow digitalization platform, raising operational accuracy to 91.4%.',
        heroEvidence: 'Shipped workflow platform; raised process accuracy to 91.4%.',
        summary:
          'Solid domain fundamentals and clear execution record. Limited experience leading large cross-functional programs—worth probing in round one.',
        heroVerdict: 'Verdict: 91.4% workflow accuracy — probe program scale in round 1.',
      },
      {
        id: 'c3',
        blindCode: 'Candidate 003',
        realName: 'Chen Mingzhe',
        status: 'TALENT POOL · NOT A FIT NOW',
        heroStatus: 'ARCHIVED · LOW FIT',
        score: 64,
        dims: [
          { label: 'SKILLS', value: 66 },
          { label: 'EXPERIENCE', value: 60 },
          { label: 'PROJECTS', value: 62 },
          { label: 'EDUCATION', value: 75 },
        ],
        matched: ['Data Reporting', 'Operations Support'],
        missing: ['System Architecture', 'End-to-end Ownership', 'Production Delivery'],
        evidenceQuote:
          '[Source 03] Focused primarily on routine report maintenance and dataset cleanup without core system design ownership.',
        heroEvidence: 'Routine reporting & data cleanup; no core architecture ownership.',
        summary:
          'Stronger fit for operations analytics than senior architecture. Automatically archived in your company talent pool for future roles.',
        heroVerdict: 'Verdict: Reporting-focused background — archived to talent pool.',
      },
    ],

    stats: [
      { value: '10× Faster', label: 'Automated batch resume parsing and structured ranking for every opening' },
      { value: '100% Verifiable', label: 'Every score, strength, and risk flag cites exact resume statements' },
      { value: 'Full Audit Trail', label: 'Encrypted privacy isolation with traceable approvals, edits, and emails' },
    ],

    problem: {
      eyebrow: 'THE PROBLEM',
      titleLine1: "Hiring shouldn't be",
      titleLine2: 'this time-consuming.',
      lead: 'The moment a role goes live, resume overload, inconsistent screening, and delayed replies arrive together.',
      managerHeading: 'FOR THE HIRING TEAM',
      candidateHeading: 'FOR THE CANDIDATE',
      managerPains: [
        'Hundreds of resumes arrive for one opening with no time to read them thoroughly',
        'Screening relies on gut feel without unified scoring criteria or source evidence',
        'Sending interview invites, passes, and rejections manually is slow and error-prone',
        'Interviewers prepare questions in silos while feedback scatters across chats and docs',
        'Timeline gaps, inflated claims, and resume anomalies are easy to miss under pressure',
        'Personal details like name or age can introduce unconscious bias into early review',
        'Strong silver-medalist candidates sit idle in folders instead of being rediscovered',
        'One misaligned hire costs months of momentum, team focus, and budget',
      ],
      candidatePains: [
        'No clear acknowledgment after submitting a resume',
        'Slow screening delays outreach until top candidates accept elsewhere',
        'Rejected candidates receive silence, hurting your employer brand',
        'Inconsistent interview updates and reminders create an unprofessional experience',
        'Opaque compensation and offer approval progress leaves finalists uncertain',
      ],
    },

    meet: {
      eyebrow: 'MEET HIREJUDGE',
      titleLine1: 'Your entire hiring workflow,',
      titleLine2: 'unified in one workspace.',
      pipelineAria: 'Seven-stage hiring workflow',
      pipelineSteps: [
        'Intake',
        'Screening',
        'Verification',
        'Outreach',
        'Interview',
        'Evaluation',
        'Offer',
      ],
      subEyebrow: 'ALL IN ONE PLACE · 8 INTEGRATED CAPABILITIES',
      capabilities: [
        {
          title: 'Evidence-backed screening',
          desc: 'Every resume is scored across skills, projects, experience, and education with direct quotes from the source text.',
        },
        {
          title: 'AI privacy & PII vault',
          desc: 'Names, phones, emails, and IDs are encrypted and stripped before any external LLM call, while authorized teammates view real candidate profiles directly.',
        },
        {
          title: 'AI hiring assistant',
          desc: 'Ask in plain language to compare candidates, diagnose hiring bottlenecks, check company policies, or analyze spreadsheets.',
        },
        {
          title: 'Tailored interview guides',
          desc: 'Automatically generate focused interview questions and evaluation rubrics anchored to each candidate’s highlights and gaps.',
        },
        {
          title: 'Automated candidate emails',
          desc: 'Editable templates for invites, next-round updates, courteous rejections, and offers—sent directly from your work email.',
        },
        {
          title: 'Feedback & offer approvals',
          desc: 'Centralize panel ratings, manual score reviews, and compensation approvals in one auditable decision record.',
        },
        {
          title: 'Searchable talent pool',
          desc: 'Promising past applicants are structured and archived automatically so you can resurface great fits for future openings.',
        },
        {
          title: 'Company policy & quality guardrails',
          desc: 'Import compensation bands and hiring handbooks for instant Q&A, backed by automated quality and anomaly checks.',
        },
      ],
      cta: 'Open Hiring Workbench',
      ctaNote: 'No payment card required · Cloud or private deployment',
    },

    howItWorks: {
      eyebrow: 'HOW IT WORKS',
      titleLine1: 'From job opening to offer',
      titleLine2: 'in three clear steps.',
      lead: 'You define what great looks like. HireJudge handles the reading, verification, and follow-through.',
      steps: [
        {
          title: 'Define the role and criteria',
          desc: 'Enter your job description or let the assistant refine it, then set four-dimension weights and must-have qualifications.',
          tagPrefix: 'ROLE CRITERIA · WEIGHTS & REQUIREMENTS',
        },
        {
          title: 'Upload resumes for instant ranking',
          desc: 'Drop PDF or Word resumes in bulk. Every profile is anonymized, scored out of 100, and mapped to exact resume evidence.',
          tagPrefix: 'MATCH SCORE',
          tagHighlight: '92 / 100',
        },
        {
          title: 'Interview, align, and send offers',
          desc: 'Share tailored interview guides, capture panel evaluations, confirm approvals, and deliver timely updates or offers.',
          tagPrefix: 'INTERVIEW · OFFER APPROVAL',
        },
      ],
      cta: 'Create Your First Role',
      ctaNote: 'Batch PDF & Word upload · Live queue progress',
    },

    features: {
      eyebrow: 'SEE IT IN ACTION',
      titleLine1: 'Inside HireJudge,',
      titleLine2: 'clarity at every decision.',
      scoring: {
        eyebrow: 'EVIDENCE-BACKED SCORING',
        title: 'Know why someone fits, not just who.',
        bullets: [
          'Transparent 100-point breakdown across four weighted dimensions with instant re-ranking',
          'Matched strengths and open gaps highlighted side by side with clickable source quotes',
          'Resizable verification drawer expands smoothly into split-screen resume and scorecard comparison',
        ],
        cardAria: 'Interactive scoring verification panel example',
        cardMetaLeft: 'EXAMPLE · SCORECARD',
        cardMetaRight: 'SENIOR BACKEND ENGINEER',
        overallLabel: 'OVERALL MATCH',
        decideLine1: 'YOU DECIDE',
        decideLine2: 'THE NEXT STEP',
        weightPrefix: '',
        dimWeights: [
          { name: 'Skills', weight: '35%', dimIdx: 0 },
          { name: 'Projects', weight: '30%', dimIdx: 2 },
          { name: 'Experience', weight: '20%', dimIdx: 1 },
          { name: 'Education', weight: '15%', dimIdx: 3 },
        ],
        matchedHeading: 'MATCHED',
        missingHeading: 'TO VERIFY',
      },
      interview: {
        eyebrow: 'INTERVIEWS & EVALUATIONS',
        title: 'Structured questions ready, feedback captured cleanly.',
        bullets: [
          'Custom interview guides generated around each candidate’s verified achievements and open questions',
          'Panel ratings, written notes, and manual score adjustments recorded without overwriting teammates',
          'Archive non-selected profiles to your talent pool or move approved finalists straight to offer review',
        ],
        cardAria: 'Interview schedule and structured evaluation card example',
        cardMetaLeft: 'EXAMPLE · INTERVIEW',
        cardMetaRight: 'VIDEO CALL',
        cardTitle: 'First Round · Lin Zhiyuan',
        dayLabel: 'THU',
        timeTitle: '10:30 AM · 60 min',
        timeSub: '5 tailored questions ready · Calendar synced for panel & candidate',
        avatar1: 'HR',
        avatar2: 'HM',
        panelNote: '2 interviewers collaborating',
        resultLabel: 'EVALUATION',
        resultBadge: 'RECOMMEND: HIRE · 88',
        starsAria: 'Interview rating 4 out of 5 stars',
        feedback:
          'Clear architectural thinking on platform scalability and reliability with concrete delivery metrics. Strongly aligned with our current stage.',
      },
      email: {
        eyebrow: 'CANDIDATE COMMUNICATIONS',
        title: 'Every candidate receives a timely, professional reply.',
        bullets: [
          'Editable templates covering interview invites, progression updates, polite rejections, and offers',
          'Send directly from your company email address with explicit approval before dispatch',
          'Every message and offer letter is logged automatically in your outbox and candidate timeline',
        ],
        cardAria: 'Candidate email template preview card',
        cardMetaLeft: 'EMAIL TEMPLATE',
        cardMetaRight: 'FULL LIFECYCLE',
        cardTitle: 'Interview Invitation · Senior Backend Engineer',
        fromLabel: 'From',
        fromVal: 'recruiting@hirejudge.cn',
        toLabel: 'To',
        toVal: 'Lin Zhiyuan (verified encrypted contact on dispatch)',
        subjectLabel: 'Subject',
        subjectVal: 'Interview Invitation: Senior Backend Engineer',
        body: 'Hello, thank you for applying for our Senior Backend Engineer role. After reviewing your experience, we would love to invite you to an online interview this Thursday at 10:30 AM…',
        sentFooter: 'SENT · SAVED TO OUTBOX & CANDIDATE HISTORY',
      },
      cta: 'Try the Live Workbench',
      ctaNote: 'Full assistant dialogue, evidence verification, and persistent history',
    },

    autopilot: {
      eyebrow: 'TRANSPARENT COLLABORATION',
      titleLine1: 'Clear reasoning,',
      titleLine2: 'full approval control.',
      lead: 'Configure permissions to fit your governance standards. Every step of analysis and execution remains visible and reversible.',
      columns: [
        {
          tag: 'TRANSPARENT',
          title: 'Visible reasoning and execution steps',
          desc: 'Every response opens with a concise summary of what it will do, followed by visible reasoning, step history, and timing.',
        },
        {
          tag: 'PRODUCTIVE',
          title: 'Comparisons, reports, and live preview',
          desc: 'Generate side-by-side candidate tables, funnel diagnostics, spreadsheet summaries, and live-previewable web pages or documents.',
        },
        {
          tag: 'GOVERNED',
          title: 'Human approval with one-click undo',
          desc: 'Write actions and outbound emails wait for explicit confirmation by default, while high-efficiency mode keeps time-limited undo protection.',
        },
      ],
      quote: 'You remain in complete control—switch between Approval Mode and Automated Mode anytime.',
      cta: 'Explore the AI Hiring Assistant',
    },

    pricing: {
      eyebrow: 'PLANS & DEPLOYMENT',
      titleLine1: 'Simple, transparent plans.',
      titleLine2: 'Every core capability included.',
      lead: 'Start free with self-hosting, or choose managed cloud and private enterprise deployment with zero per-interviewer seat fees.',
      plans: [
        {
          name: 'Open Edition',
          price: '$0',
          unit: 'FREE SELF-HOSTED',
          desc: 'Full local deployment to experience the complete hiring workbench.',
          bullets: [
            'AI hiring assistant & office document analysis',
            'LLM PII desensitization & source-backed verification',
            'Company policy knowledge base & talent pool',
          ],
          cta: 'Open Workbench',
          href: '/workbench',
        },
        {
          name: 'Team Cloud',
          price: '$29',
          unit: 'PER MONTH · UNLIMITED SEATS',
          desc: 'Flexible monthly plan. Cancel anytime with no per-user charges.',
          bullets: [
            'Unlimited active roles and candidate records',
            'Multi-model failover for reliable peak screening',
            'Custom company email delivery & offer workflows',
          ],
          cta: 'Request Team Trial',
          href: '#contact',
        },
        {
          name: 'Enterprise Private',
          badge: 'RECOMMENDED',
          price: '$23',
          unit: 'PER MONTH, BILLED YEARLY · SAVE 20%',
          desc: 'Dedicated private deployment and custom model integration for strict compliance.',
          bullets: [
            'Full on-premise or private cloud deployment—data never leaves your network',
            'SSO, enterprise messaging, and internal approval integrations',
            'Custom evaluation benchmarks & dedicated SLA support',
          ],
          cta: 'Contact Enterprise Team',
          href: '#contact',
          featured: true,
        },
      ],
    },

    faq: {
      eyebrow: 'FAQ',
      titleLine1: 'Questions,',
      titleLine2: 'clearly answered.',
      leadPrefix: "Can't find what you need?",
      leadLink: 'Send us a message',
      items: [
        {
          q: 'How does HireJudge score resumes, and how can we trust the results?',
          a: 'Each uploaded resume is parsed, anonymized, and evaluated against the weighted criteria and must-have qualifications you configure for the role. Every score and rationale links directly to verbatim text in the resume so reviewers can verify conclusions in one click.',
        },
        {
          q: 'Will the system reject candidates or send emails without our approval?',
          a: 'Never. Any action that changes hiring status, updates job criteria, or sends external email passes through an explicit permission gate. By default, HireJudge pauses and shows a clear approval card before executing, and routine actions also support time-limited one-click undo.',
        },
        {
          q: 'How does HireJudge protect candidate privacy when using AI models?',
          a: 'Personal identifiers such as name, phone number, email, and government ID are automatically stripped and encrypted in an AES-GCM vault before any text is sent to external LLMs. Inside the workbench, authenticated teammates with role access to the job see real candidate names and contact details directly (while government IDs are never displayed or exported).',
        },
        {
          q: 'What else can the AI assistant help our HR team with beyond screening?',
          a: 'Beyond resume evaluation, the assistant prepares side-by-side candidate comparisons, diagnoses hiring funnel drop-offs, drafts tailored interview guides, answers internal company policy questions, analyzes Excel or document attachments, and creates live-previewable HTML pages or reports.',
        },
        {
          q: 'Can interview invites and offer emails be sent from our own company address?',
          a: 'Yes. HireJudge connects to your company email server so invites, feedback, and official offer letters arrive from your own domain. Before going live, teams can also test all email templates safely in preview mode.',
        },
        {
          q: 'Can we deploy HireJudge privately inside our own infrastructure?',
          a: 'Yes. HireJudge ships with standard containerized deployment for on-premise servers or private clouds, keeping all resumes, evaluations, and company policies strictly inside your environment while supporting compliant enterprise AI models.',
        },
      ],
    },

    contact: {
      eyebrow: 'CONTACT',
      titleLine1: 'Still have questions?',
      titleLine2: "We're glad to help.",
      leadPrefix: 'Email us directly at ',
      leadSuffix: ', or explore the live workbench right away.',
      emailAddress: 'support@hirejudge.cn',
      nameLabel: 'NAME',
      namePlaceholder: 'Your name',
      emailLabel: 'WORK EMAIL',
      emailPlaceholder: 'you@company.com',
      topicLabel: 'TOPIC',
      topics: [
        'Private deployment & live demo',
        'Email & enterprise integrations',
        'Team plan & pricing inquiry',
        'Other product questions',
      ],
      msgLabel: 'MESSAGE',
      msgPlaceholder: 'Tell us about your team size, monthly hiring volume, or workflow needs…',
      submitLabel: 'Send message',
      errName: 'Please enter your name (at least 2 characters).',
      errEmail: 'Please enter a valid work email address.',
      errMsg: 'Please briefly describe your hiring team or question (at least 6 characters).',
      successMsg: 'Thank you for reaching out! Our team will respond via email within 1 business day.',
    },

    ctaBand: {
      eyebrow: 'HIREJUDGE',
      title: 'Stop managing hiring chaos.',
      desc: 'Spend less time manually sifting through resumes and more time connecting with the people worth hiring.',
      primaryCta: 'Open Hiring Workbench',
      subPrefix: 'Already have a workspace account?',
      subLink: 'Launch Workbench',
    },

    footer: {
      brandDesc:
        'Enterprise AI resume screening and hiring decision platform. Transparent, verifiable, and built for modern recruiting teams.',
      cols: [
        {
          title: 'PRODUCT',
          links: [
            { label: 'How it works', href: '#how-it-works' },
            { label: 'Features', href: '#features' },
            { label: 'Collaboration', href: '#autopilot' },
            { label: 'Plans', href: '#pricing' },
            { label: 'FAQ', href: '#faq' },
          ],
        },
        {
          title: 'WORKSPACE',
          links: [
            { label: 'AI Hiring Assistant', href: '/workbench' },
            { label: 'Jobs & Candidates', href: '/workbench' },
            { label: 'Talent Pool', href: '/workbench' },
            { label: 'Knowledge Base', href: '/workbench' },
          ],
        },
        {
          title: 'ACCESS',
          links: [
            { label: 'Hiring Workbench', href: '/workbench' },
            { label: 'Team Sign In', href: '/workbench' },
            { label: 'Request Live Demo', href: '#contact' },
          ],
        },
        {
          title: 'TRUST',
          links: [
            { label: 'AI Privacy & PII Vault', href: '#faq' },
            { label: 'Approval & Undo Policy', href: '#faq' },
            { label: 'Support', href: '#contact' },
          ],
        },
      ],
      trustPrefix: 'SECURITY & TRUST',
      trustBadges: ['ENCRYPTED PRIVACY', 'AUDIT TRAIL', 'PRIVATE DEPLOYMENT'],
      copyright: '© 2026 HIREJUDGE · ALL RIGHTS RESERVED',
    },
  },
}
