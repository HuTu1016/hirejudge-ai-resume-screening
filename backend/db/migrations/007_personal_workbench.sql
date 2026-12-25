-- =============================================================================
-- OmniWork 增量迁移 007：高瑞杰的工作台（grj）个人成长与行动空间（全幂等）
-- 包含 8 张按 user_id 严格隔离的物理表：
--   1. personal_profiles      个人核心宪章 ME.md、版本快照与工作台偏好
--   2. personal_rules         Dot 定制体系（场景规则 .mdc / 快捷技能 / 个人习惯记忆）
--   3. personal_goals         短期 / 长期目标双层进度树
--   4. personal_todos         想法/任务/计划 × 灵感/立马/特定时间/有空 + 桌面提醒状态
--   5. study_documents        Markdown / PDF 学习资料专题与内化笔记
--   6. study_chunks           按章节页码切分的 512 维向量切片（HNSW，支撑原文锚定与跨文档联想桥）
--   7. study_nodes            定制化学习路线关卡（费曼检验 / 一题三变迁移 / 跨文档连结）
--   8. study_review_cards     轻量 SM-2 间隔复习微卡（独立留在学习工坊）
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. personal_profiles：个人核心宪章 ME.md、历史版本快照与偏好
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS personal_profiles (
    user_id               UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    constitution_md       TEXT NOT NULL DEFAULT '',
    constitution_enabled  BOOLEAN NOT NULL DEFAULT TRUE,
    version               INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    version_history       JSONB NOT NULL DEFAULT '[]'::jsonb,
    prefs                 JSONB NOT NULL DEFAULT '{"dailyOverloadLimit": 5, "defaultFocusMinutes": 25, "desktopNotifyEnabled": false}'::jsonb,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_personal_profiles_updated_at') THEN
        CREATE TRIGGER trg_personal_profiles_updated_at
            BEFORE UPDATE ON personal_profiles
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

-- -----------------------------------------------------------------------------
-- 2. personal_rules：Dot 配置体系（rule=.mdc 场景规则 / command=/技能 / habit=个人习惯）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS personal_rules (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        VARCHAR(16) NOT NULL CHECK (kind IN ('rule', 'command', 'habit')),
    name        VARCHAR(120) NOT NULL,
    slug        VARCHAR(80) NOT NULL DEFAULT '',
    description VARCHAR(300) NOT NULL DEFAULT '',
    content_md  TEXT NOT NULL,
    apply_mode  VARCHAR(16) NOT NULL DEFAULT 'always'
                CHECK (apply_mode IN ('always', 'scene', 'manual')),
    scenes      TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    aliases     TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    source      VARCHAR(24) NOT NULL DEFAULT 'manual'
                CHECK (source IN ('manual', 'template', 'imported', 'explicit_chat', 'suggested_accepted')),
    priority    SMALLINT NOT NULL DEFAULT 50 CHECK (priority BETWEEN 0 AND 100),
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_personal_rules_updated_at') THEN
        CREATE TRIGGER trg_personal_rules_updated_at
            BEFORE UPDATE ON personal_rules
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_personal_rules_user_active
    ON personal_rules (user_id, enabled, kind, priority DESC, updated_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS uq_personal_rules_user_kind_slug
    ON personal_rules (user_id, kind, LOWER(slug))
    WHERE slug <> '';

-- -----------------------------------------------------------------------------
-- 3. personal_goals：短期 / 长期目标双层进度树
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS personal_goals (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    parent_goal_id  UUID REFERENCES personal_goals(id) ON DELETE SET NULL,
    horizon         VARCHAR(16) NOT NULL DEFAULT 'short_term'
                    CHECK (horizon IN ('short_term', 'long_term')),
    title           VARCHAR(200) NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    target_date     DATE,
    status          VARCHAR(16) NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'completed', 'archived')),
    progress_mode   VARCHAR(16) NOT NULL DEFAULT 'auto'
                    CHECK (progress_mode IN ('auto', 'manual')),
    manual_progress SMALLINT NOT NULL DEFAULT 0 CHECK (manual_progress BETWEEN 0 AND 100),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_personal_goals_updated_at') THEN
        CREATE TRIGGER trg_personal_goals_updated_at
            BEFORE UPDATE ON personal_goals
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_personal_goals_user_status
    ON personal_goals (user_id, status, horizon, target_date NULLS LAST);

-- -----------------------------------------------------------------------------
-- 4. personal_todos：极简心流待办（形态 × 时机桶 + 目标挂靠 + 提醒状态）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS personal_todos (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id               UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    goal_id               UUID REFERENCES personal_goals(id) ON DELETE SET NULL,
    title                 VARCHAR(240) NOT NULL,
    notes                 TEXT NOT NULL DEFAULT '',
    item_type             VARCHAR(16) NOT NULL DEFAULT 'task'
                          CHECK (item_type IN ('idea', 'task', 'plan')),
    bucket                VARCHAR(16) NOT NULL DEFAULT 'now'
                          CHECK (bucket IN ('inbox', 'now', 'scheduled', 'anytime')),
    status                VARCHAR(16) NOT NULL DEFAULT 'todo'
                          CHECK (status IN ('todo', 'done', 'dropped')),
    priority              SMALLINT NOT NULL DEFAULT 2 CHECK (priority BETWEEN 1 AND 3),
    energy_minutes        SMALLINT CHECK (energy_minutes IS NULL OR (energy_minutes > 0 AND energy_minutes <= 480)),
    subtasks              JSONB NOT NULL DEFAULT '[]'::jsonb,
    scheduled_date        DATE,
    remind_at             TIMESTAMPTZ,
    repeat_rule           VARCHAR(24) NOT NULL DEFAULT 'none'
                          CHECK (repeat_rule IN ('none', 'daily', 'weekdays', 'weekly', 'monthly')),
    reminder_notified_at  TIMESTAMPTZ,
    reminder_acked_at     TIMESTAMPTZ,
    snoozed_until         TIMESTAMPTZ,
    defer_count           SMALLINT NOT NULL DEFAULT 0 CHECK (defer_count >= 0),
    source_study_doc_id   UUID,
    source_study_node_id  UUID,
    completed_at          TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_personal_todos_updated_at') THEN
        CREATE TRIGGER trg_personal_todos_updated_at
            BEFORE UPDATE ON personal_todos
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_personal_todos_active_bucket
    ON personal_todos (user_id, bucket, priority ASC, scheduled_date NULLS LAST, created_at DESC)
    WHERE status = 'todo';

CREATE INDEX IF NOT EXISTS idx_personal_todos_due_remind
    ON personal_todos (user_id, remind_at ASC)
    WHERE status = 'todo' AND remind_at IS NOT NULL AND reminder_acked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_personal_todos_goal
    ON personal_todos (user_id, goal_id, status)
    WHERE goal_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_personal_todos_completed_time
    ON personal_todos (user_id, completed_at DESC)
    WHERE status = 'done';

-- -----------------------------------------------------------------------------
-- 5. study_documents：Markdown / PDF 学习专题主表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS study_documents (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    goal_id            UUID REFERENCES personal_goals(id) ON DELETE SET NULL,
    title              VARCHAR(200) NOT NULL,
    file_name          VARCHAR(255) NOT NULL,
    file_type          VARCHAR(16) NOT NULL CHECK (file_type IN ('md', 'pdf', 'txt')),
    file_size_bytes    INTEGER NOT NULL DEFAULT 0 CHECK (file_size_bytes >= 0 AND file_size_bytes <= 20971520),
    parse_source       VARCHAR(16) NOT NULL DEFAULT 'text' CHECK (parse_source IN ('text', 'ocr')),
    raw_text           TEXT NOT NULL,
    toc_sections       JSONB NOT NULL DEFAULT '[]'::jsonb,
    summary_brief      TEXT NOT NULL DEFAULT '',
    detected_kind      VARCHAR(32) NOT NULL DEFAULT 'concept',
    estimated_minutes  SMALLINT NOT NULL DEFAULT 20 CHECK (estimated_minutes BETWEEN 1 AND 600),
    mastery_target     VARCHAR(24) NOT NULL DEFAULT 'practical'
                       CHECK (mastery_target IN ('overview', 'practical', 'transfer')),
    pace_mode          VARCHAR(24) NOT NULL DEFAULT 'single_session'
                       CHECK (pace_mode IN ('single_session', 'multi_day')),
    pace_days          SMALLINT NOT NULL DEFAULT 1 CHECK (pace_days BETWEEN 1 AND 30),
    status             VARCHAR(20) NOT NULL DEFAULT 'ready'
                       CHECK (status IN ('ready', 'learning', 'mastered', 'archived')),
    mastery_notes_md   TEXT NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_study_documents_updated_at') THEN
        CREATE TRIGGER trg_study_documents_updated_at
            BEFORE UPDATE ON study_documents
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_study_documents_user_status
    ON study_documents (user_id, status, updated_at DESC);

-- -----------------------------------------------------------------------------
-- 6. study_chunks：512 维语义切片表（支撑原文锚定与跨文档联想桥）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS study_chunks (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id  UUID NOT NULL REFERENCES study_documents(id) ON DELETE CASCADE,
    user_id      UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chunk_index  INTEGER NOT NULL CHECK (chunk_index >= 0),
    section_id   VARCHAR(64) NOT NULL DEFAULT '',
    heading      VARCHAR(200) NOT NULL DEFAULT '',
    page_number  INTEGER NOT NULL DEFAULT 1 CHECK (page_number >= 1),
    chunk_text   TEXT NOT NULL,
    embedding    VECTOR(512),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_study_chunks_doc_order UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_study_chunks_user_doc
    ON study_chunks (user_id, document_id, chunk_index);

CREATE INDEX IF NOT EXISTS idx_study_chunks_embedding_hnsw
    ON study_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- -----------------------------------------------------------------------------
-- 7. study_nodes：定制化学习路线节点（费曼检验 / 一题三变 / 跨文档联想桥）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS study_nodes (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id         UUID NOT NULL REFERENCES study_documents(id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    order_index         SMALLINT NOT NULL CHECK (order_index >= 0),
    day_index           SMALLINT NOT NULL DEFAULT 1 CHECK (day_index >= 1),
    title               VARCHAR(200) NOT NULL,
    key_concept         TEXT NOT NULL DEFAULT '',
    learning_objective  TEXT NOT NULL DEFAULT '',
    source_section_ids  JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_page_hint    VARCHAR(48) NOT NULL DEFAULT '',
    status              VARCHAR(20) NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'in_progress', 'mastered')),
    feynman_attempts    JSONB NOT NULL DEFAULT '[]'::jsonb,
    transfer_drills     JSONB NOT NULL DEFAULT '[]'::jsonb,
    cross_doc_links     JSONB NOT NULL DEFAULT '[]'::jsonb,
    linked_todo_id      UUID REFERENCES personal_todos(id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_study_nodes_doc_order UNIQUE (document_id, order_index)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_study_nodes_updated_at') THEN
        CREATE TRIGGER trg_study_nodes_updated_at
            BEFORE UPDATE ON study_nodes
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_study_nodes_user_doc
    ON study_nodes (user_id, document_id, order_index ASC);

-- -----------------------------------------------------------------------------
-- 8. study_review_cards：轻量 SM-2 间隔复习微卡（独立留在学习工坊）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS study_review_cards (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    document_id        UUID NOT NULL REFERENCES study_documents(id) ON DELETE CASCADE,
    node_id            UUID REFERENCES study_nodes(id) ON DELETE SET NULL,
    card_type          VARCHAR(24) NOT NULL DEFAULT 'transfer'
                       CHECK (card_type IN ('concept', 'feynman_gap', 'transfer', 'counterexample')),
    front_prompt       TEXT NOT NULL,
    back_answer        TEXT NOT NULL,
    source_quote       TEXT NOT NULL DEFAULT '',
    source_section_id  VARCHAR(64) NOT NULL DEFAULT '',
    interval_days      SMALLINT NOT NULL DEFAULT 1 CHECK (interval_days >= 1),
    ease_factor        NUMERIC(3, 2) NOT NULL DEFAULT 2.50 CHECK (ease_factor >= 1.30 AND ease_factor <= 3.50),
    review_count       SMALLINT NOT NULL DEFAULT 0 CHECK (review_count >= 0),
    next_review_at     TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '1 day'),
    last_reviewed_at   TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_study_review_cards_due
    ON study_review_cards (user_id, next_review_at ASC);

CREATE INDEX IF NOT EXISTS idx_study_review_cards_doc
    ON study_review_cards (user_id, document_id, created_at DESC);
