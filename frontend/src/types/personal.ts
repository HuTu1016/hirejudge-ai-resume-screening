export type PersonalScene = 'chat' | 'study' | 'todo'

export interface PersonalProfilePrefs {
  dailyOverloadLimit: number
  defaultFocusMinutes: number
  desktopNotifyEnabled: boolean
}

export interface PersonalProfileSnapshot {
  version: number
  contentMd: string
  savedAt: string
  note?: string
}

export interface PersonalProfile {
  userId: string
  constitutionMd: string
  constitutionEnabled: boolean
  version: number
  versionHistory: PersonalProfileSnapshot[]
  prefs: PersonalProfilePrefs
  updatedAt: string
}

export type PersonalRuleKind = 'rule' | 'command' | 'habit'
export type PersonalRuleApplyMode = 'always' | 'scene' | 'manual'

export interface PersonalRuleItem {
  id: string
  kind: PersonalRuleKind
  name: string
  slug: string
  description: string
  contentMd: string
  applyMode: PersonalRuleApplyMode
  scenes: string[]
  aliases: string[]
  source: string
  priority: number
  enabled: boolean
  createdAt: string
  updatedAt: string
}

export interface PersonalRuleTemplate {
  id: string
  kind: 'constitution' | 'rule' | 'command'
  name: string
  slug: string
  description: string
  applyMode: PersonalRuleApplyMode
  scenes: string[]
  aliases: string[]
  contentMd: string
}

export interface PersonalActiveRuleBadge {
  id: string
  kind: 'constitution' | 'rule' | 'habit_group' | 'command'
  name: string
  slug?: string
  mode?: string
  version?: number
  count?: number
}

export interface PersonalActiveRulesSummary {
  constitutionEnabled: boolean
  activeRuleCount: number
  activeHabitCount: number
  activeCommandName: string | null
  totalChars: number
  badges: PersonalActiveRuleBadge[]
}

export interface PersonalGoalItem {
  id: string
  parentGoalId: string | null
  horizon: 'short_term' | 'long_term'
  title: string
  description: string
  targetDate: string | null
  status: 'active' | 'completed' | 'archived'
  progressMode: 'auto' | 'manual'
  manualProgress: number
  progress: number
  totalTodos: number
  doneTodos: number
  stalledDays: number
  createdAt: string
  updatedAt: string
}

export interface PersonalSubtaskItem {
  id: string
  title: string
  done: boolean
}

export type PersonalTodoItemType = 'idea' | 'task' | 'plan'
export type PersonalTodoBucket = 'inbox' | 'now' | 'scheduled' | 'anytime'
export type PersonalRepeatRule = 'none' | 'daily' | 'weekdays' | 'weekly' | 'monthly'

export interface PersonalTodoItem {
  id: string
  goalId: string | null
  goalTitle: string | null
  title: string
  notes: string
  itemType: PersonalTodoItemType
  bucket: PersonalTodoBucket
  autoSurfaced: boolean
  status: 'todo' | 'done' | 'dropped'
  priority: 1 | 2 | 3
  energyMinutes: number | null
  subtasks: PersonalSubtaskItem[]
  scheduledDate: string | null
  remindAt: string | null
  repeatRule: PersonalRepeatRule
  reminderNotifiedAt: string | null
  reminderAckedAt: string | null
  snoozedUntil: string | null
  deferCount: number
  sourceStudyDocId: string | null
  sourceStudyNodeId: string | null
  completedAt: string | null
  createdAt: string
  updatedAt: string
  gentleHint?: string
  nextRecurringTodoId?: string | null
}

export interface StudySection {
  sectionId: string
  heading: string
  level: number
  pageStart: number
  pageEnd: number
  content: string
}

export interface StudyCrossDocBridge {
  docId: string
  docTitle: string
  sectionId: string
  heading: string
  pageNumber: number
  excerpt: string
  similarity: number
}

export interface StudyFeynmanAttempt {
  id: string
  explanation: string
  createdAt: string
  masteryScore: number
  verdict: string
  strengths: string[]
  jargonFlags: string[]
  logicGaps: string[]
  analogyBoost?: string
  anchorSectionId?: string
  guidingQuestion?: string
  suggestedCard?: { front: string; back: string } | null
}

export interface StudyTransferDrill {
  id: string
  kind: string
  kindLabel: string
  question: string
  hint: string
  referenceAnswer: string
  userAnswer: string
  feedback: string
  score: number | null
}

export interface StudyNodeItem {
  id: string
  documentId: string
  orderIndex: number
  dayIndex: number
  title: string
  keyConcept: string
  learningObjective: string
  sourceSectionIds: string[]
  sourcePageHint: string
  status: 'pending' | 'in_progress' | 'mastered'
  feynmanAttempts: StudyFeynmanAttempt[]
  transferDrills: StudyTransferDrill[]
  crossDocLinks: StudyCrossDocBridge[]
  linkedTodoId: string | null
  updatedAt: string
}

export interface StudyReviewCardItem {
  id: string
  documentId: string
  documentTitle?: string | null
  nodeId: string | null
  cardType: 'concept' | 'feynman_gap' | 'transfer' | 'counterexample'
  frontPrompt: string
  backAnswer: string
  sourceQuote: string
  sourceSectionId: string
  intervalDays: number
  easeFactor: number
  reviewCount: number
  nextReviewAt: string
  isDue: boolean
  lastReviewedAt: string | null
  createdAt: string
}

export interface StudyDocumentSummary {
  id: string
  goalId?: string | null
  goalTitle?: string | null
  title: string
  fileName?: string
  fileType: 'md' | 'pdf' | 'txt'
  fileSizeBytes?: number
  parseSource?: 'text' | 'ocr'
  summaryBrief?: string
  detectedKind?: string
  estimatedMinutes: number
  masteryTarget: 'overview' | 'practical' | 'transfer'
  paceMode?: 'single_session' | 'multi_day'
  paceDays?: number
  status: 'ready' | 'learning' | 'mastered' | 'archived'
  totalNodes: number
  masteredNodes: number
  dueCards?: number
  createdAt?: string
  updatedAt: string
}

export interface StudyDocumentDetail extends StudyDocumentSummary {
  tocSections: StudySection[]
  masteryNotesMd: string
  nodes: StudyNodeItem[]
  reviewCards: StudyReviewCardItem[]
  crossDocBridges: StudyCrossDocBridge[]
}

export interface PersonalOverviewData {
  todayDate: string
  prefs: PersonalProfilePrefs
  counts: {
    now: number
    scheduled: number
    anytime: number
    inbox: number
    doneToday: number
    dueReviews: number
    activeStudyDocs: number
  }
  todayTodos: PersonalTodoItem[]
  dueReminders: PersonalTodoItem[]
  anytimeSuggestions: PersonalTodoItem[]
  goals: PersonalGoalItem[]
  recentStudyDocs: StudyDocumentSummary[]
  activeRules: PersonalActiveRulesSummary
}
