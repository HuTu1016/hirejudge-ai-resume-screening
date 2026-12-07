-- =============================================================================
-- 智筛 (HireJudge) 增量迁移 004：多智能体运行时、挂起审批、补偿账本、企业知识库与通用附件（幂等）
-- =============================================================================

-- 1. agent_runs：多智能体运行轨迹与污染标记表
CREATE TABLE IF NOT EXISTS agent_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id       VARCHAR(64) NOT NULL,
    role_mode       VARCHAR(24) NOT NULL CHECK (role_mode IN ('hr_admin', 'interviewer_blind')),
    view_epoch      INTEGER NOT NULL DEFAULT 1,
    token_jti       VARCHAR(64),
    execution_mode  VARCHAR(16) NOT NULL DEFAULT 'review' CHECK (execution_mode IN ('review', 'turbo')),
    user_message    TEXT NOT NULL,
    final_answer    TEXT NOT NULL DEFAULT '',
    status          VARCHAR(24) NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'awaiting_approval', 'completed', 'failed', 'cancelled')),
    steps           JSONB NOT NULL DEFAULT '[]'::jsonb,
    taint_flags     JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_tokens    INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_agent_runs_updated_at') THEN
        CREATE TRIGGER trg_agent_runs_updated_at
            BEFORE UPDATE ON agent_runs
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_agent_runs_thread_time
    ON agent_runs (thread_id, created_at DESC);

-- 2. agent_pending_actions：挂起待审批写操作表（强绑定 jti + view_epoch）
CREATE TABLE IF NOT EXISTS agent_pending_actions (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id            UUID NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    thread_id         VARCHAR(64) NOT NULL,
    action_name       VARCHAR(64) NOT NULL,
    risk_level        VARCHAR(24) NOT NULL,
    args              JSONB NOT NULL DEFAULT '{}'::jsonb,
    preview           JSONB NOT NULL DEFAULT '{}'::jsonb,
    editable_fields   JSONB NOT NULL DEFAULT '[]'::jsonb,
    bound_jti         VARCHAR(64),
    bound_view_epoch  INTEGER NOT NULL DEFAULT 1,
    status            VARCHAR(16) NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'approved', 'rejected', 'expired', 'voided')),
    decision_note     TEXT,
    decided_at        TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_pending_thread_status
    ON agent_pending_actions (thread_id, status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_agent_pending_jti_status
    ON agent_pending_actions (bound_jti, status);

-- 3. agent_action_ledger：写操作补偿撤销账本表
CREATE TABLE IF NOT EXISTS agent_action_ledger (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id             UUID REFERENCES agent_runs(id) ON DELETE SET NULL,
    thread_id          VARCHAR(64),
    action_name        VARCHAR(64) NOT NULL,
    args               JSONB NOT NULL DEFAULT '{}'::jsonb,
    result             JSONB NOT NULL DEFAULT '{}'::jsonb,
    compensation       JSONB,
    undo_deadline      TIMESTAMPTZ,
    undone             BOOLEAN NOT NULL DEFAULT FALSE,
    undone_at          TIMESTAMPTZ,
    operator_username  VARCHAR(64) NOT NULL DEFAULT 'hr_admin',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_ledger_thread_time
    ON agent_action_ledger (thread_id, created_at DESC);

-- 4. kb_documents / kb_chunks：企业制度与通用知识库（复用 BGE 512 维向量）
CREATE TABLE IF NOT EXISTS kb_documents (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title         VARCHAR(200) NOT NULL,
    source_name   VARCHAR(255) NOT NULL DEFAULT '',
    category      VARCHAR(64) NOT NULL DEFAULT 'general',
    content_text  TEXT NOT NULL DEFAULT '',
    chunk_count   INTEGER NOT NULL DEFAULT 0,
    uploaded_by   VARCHAR(64) NOT NULL DEFAULT 'hr_admin',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id  UUID NOT NULL REFERENCES kb_documents(id) ON DELETE CASCADE,
    chunk_index  INTEGER NOT NULL CHECK (chunk_index >= 0),
    chunk_text   TEXT NOT NULL,
    embedding    VECTOR(512),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_kb_chunks_doc_order UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_kb_chunks_embedding_hnsw
    ON kb_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- 5. agent_files：通用办公附件句柄表（供 DataAgent 分析 Excel/CSV/Word/PDF/MD）
CREATE TABLE IF NOT EXISTS agent_files (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stored_path    TEXT NOT NULL,
    original_name  VARCHAR(255) NOT NULL,
    file_ext       VARCHAR(16) NOT NULL,
    mime           VARCHAR(120) NOT NULL DEFAULT 'application/octet-stream',
    size_bytes     INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 10485760),
    role_mode      VARCHAR(24) NOT NULL DEFAULT 'interviewer_blind',
    owner_jti      VARCHAR(64),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. agent_memories：带偏见过滤的长期工作偏好表（严禁参与简历评分）
CREATE TABLE IF NOT EXISTS agent_memories (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    scope       VARCHAR(64) NOT NULL DEFAULT 'global',
    mem_key     VARCHAR(120) NOT NULL,
    mem_value   TEXT NOT NULL,
    updated_by  VARCHAR(64) NOT NULL DEFAULT 'hr_admin',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_agent_memories_scope_key UNIQUE (scope, mem_key)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_agent_memories_updated_at') THEN
        CREATE TRIGGER trg_agent_memories_updated_at
            BEFORE UPDATE ON agent_memories
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

-- 7. screenings 扩展批处理规则深审轨迹列
ALTER TABLE screenings
    ADD COLUMN IF NOT EXISTS review_trace JSONB NOT NULL DEFAULT '{}'::jsonb;

-- 8. pii_audit_logs.action 扩展多智能体执行、撤销、模式切换与联网检索审计动作（幂等）
DO $$
DECLARE
    v_conname TEXT;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'pii_audit_logs'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%agent_action_execute%'
    ) THEN
        FOR v_conname IN
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'pii_audit_logs'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%action%'
        LOOP
            EXECUTE format('ALTER TABLE pii_audit_logs DROP CONSTRAINT %I', v_conname);
        END LOOP;

        ALTER TABLE pii_audit_logs
            ADD CONSTRAINT chk_pii_audit_logs_action CHECK (
                action IN (
                    'unlock_pii',
                    'export_unmasked_excel',
                    'score_override',
                    'score_override_reset',
                    'force_rescreen',
                    'send_interview_invite',
                    'send_rejection_email',
                    'send_interview_result',
                    'talent_pool_revive',
                    'offer_create',
                    'offer_approve',
                    'offer_reject',
                    'offer_remind',
                    'offer_send_email',
                    'copilot_query',
                    'agent_action_execute',
                    'agent_action_undo',
                    'execution_mode_change',
                    'agent_web_search'
                )
            );
    END IF;
END $$;
