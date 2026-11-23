-- =============================================================================
-- 智筛（HireJudge）— PostgreSQL 16 + pgvector 生产级物理建表脚本
-- 版本：v2.0 (严格对齐 PRD v2.0 §8 & addendum.md)
-- 特性：
--   1. 11 张物理表完整覆写 9 大业务域（含独立隔离区表与批处理明细表）
--   2. candidate_pii_vault 物理隔离 AES-GCM 隐私金库
--   3. pii_audit_logs 禁用级联删除 + 触发器物理防篡改
--   4. screenings.effective_score 自动生成存储列 + 榜单复合索引
--   5. resume_chunks.embedding VECTOR(512) + HNSW 余弦相似度索引
--   6. next_candidate_code(job_id) 岗位内原子连续编号函数（隔离件不占号）
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- -----------------------------------------------------------------------------
-- 通用触发器：自动更新 updated_at 时间戳
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 1. jobs：岗位库与三段式筛选规则表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title               VARCHAR(160) NOT NULL,
    department          VARCHAR(120) NOT NULL DEFAULT '',
    description         TEXT NOT NULL DEFAULT '',
    -- 结构化能力与 JD 拆解缓存：{ required_skills, preferred_skills, min_years, min_education, core_responsibilities }
    structured_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- 一票否决硬门槛：{ enabled, min_education, min_years, knockout_skills, cap_score: 50.0, summary }
    hard_filters        JSONB NOT NULL DEFAULT '{"enabled": false, "cap_score": 50.0, "summary": ""}'::jsonb,
    -- 四维评分权重（0~100 整数，总和必须为 100）：{ skill: 45, project: 25, experience: 15, education: 15 }
    scoring_weights     JSONB NOT NULL DEFAULT '{"skill": 45, "project": 25, "experience": 15, "education": 15}'::jsonb,
    -- 岗位关联的风控红线关键词列表
    redline_keywords    JSONB NOT NULL DEFAULT '[]'::jsonb,
    vector_degraded     BOOLEAN NOT NULL DEFAULT FALSE,
    status              VARCHAR(20) NOT NULL DEFAULT 'active'
                        CHECK (status IN ('draft', 'active', 'archived')),
    -- 岗位内原子递增计数器，供有效入库简历分配连续编号 CAND-001, CAND-002...
    next_candidate_seq  INTEGER NOT NULL DEFAULT 0 CHECK (next_candidate_seq >= 0),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_jobs_weights_sum CHECK (
        COALESCE((scoring_weights->>'skill')::INT, -1) >= 0 AND
        COALESCE((scoring_weights->>'project')::INT, -1) >= 0 AND
        COALESCE((scoring_weights->>'experience')::INT, -1) >= 0 AND
        COALESCE((scoring_weights->>'education')::INT, -1) >= 0 AND
        (
            (scoring_weights->>'skill')::INT +
            (scoring_weights->>'project')::INT +
            (scoring_weights->>'experience')::INT +
            (scoring_weights->>'education')::INT
        ) = 100
    )
);

CREATE TRIGGER trg_jobs_updated_at
    BEFORE UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_jobs_status_updated ON jobs (status, updated_at DESC);

-- 岗位内原子分配连续 CAND-XXX 编号函数（仅有效非重复简历入库时调用）
CREATE OR REPLACE FUNCTION next_candidate_code(p_job_id UUID)
RETURNS VARCHAR AS $$
DECLARE
    v_seq INTEGER;
BEGIN
    UPDATE jobs
    SET next_candidate_seq = next_candidate_seq + 1
    WHERE id = p_job_id
    RETURNING next_candidate_seq INTO v_seq;

    IF v_seq IS NULL THEN
        RAISE EXCEPTION 'Job not found: %', p_job_id;
    END IF;

    RETURN 'CAND-' || LPAD(v_seq::TEXT, 3, '0');
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 2. resumes：脱敏简历主表（仅存半掩码展示值、占位符全文与明文院校学历）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS resumes (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id                   UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    candidate_code           VARCHAR(32) NOT NULL,
    file_name                VARCHAR(255) NOT NULL,
    file_type                VARCHAR(16) NOT NULL CHECK (file_type IN ('pdf', 'docx', 'txt')),
    file_size_bytes          INTEGER NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 10485760),
    parse_source             VARCHAR(16) NOT NULL DEFAULT 'text' CHECK (parse_source IN ('text', 'ocr')),
    -- 双层防重哈希：content_hash 防完全重复提交；candidate_identity_hash 识别同人更新版简历
    content_hash             CHAR(64) NOT NULL,
    candidate_identity_hash  CHAR(64),
    -- 半掩码展示信息（如 { real_name_masked: "张*", phone_masked: "138****1234", email_masked: "z***@qq.com" }）
    masked_display_profile   JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- 明文保留的院校与学历摘要（直接服务教育背景算分与盲筛展示）
    school_plaintext         VARCHAR(255) NOT NULL DEFAULT '',
    education_plaintext      VARCHAR(255) NOT NULL DEFAULT '',
    -- 100% 脱敏后的全文本与分段结构（含 evidences 证据锚点供前端抽屉左屏渲染）
    sanitized_full_text      TEXT NOT NULL,
    sanitized_sections       JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- 固定标准中文简历抽取 Schema（ResumeAgent 输出）
    extracted_data           JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_years              NUMERIC(4, 1) NOT NULL DEFAULT 0.0 CHECK (total_years >= 0),
    is_archived              BOOLEAN NOT NULL DEFAULT FALSE,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_resumes_job_code UNIQUE (job_id, candidate_code),
    CONSTRAINT uq_resumes_job_content_hash UNIQUE (job_id, content_hash)
);

CREATE TRIGGER trg_resumes_updated_at
    BEFORE UPDATE ON resumes
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_resumes_job_identity
    ON resumes (job_id, candidate_identity_hash)
    WHERE candidate_identity_hash IS NOT NULL AND is_archived = FALSE;

-- -----------------------------------------------------------------------------
-- 3. candidate_pii_vault：物理隔离的 AES-GCM 隐私加密金库表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS candidate_pii_vault (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resume_id           UUID NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    placeholder         VARCHAR(32) NOT NULL,  -- 如 <PERSON_1>, <PHONE_1>, <ID_CARD_1>
    entity_type         VARCHAR(24) NOT NULL
                        CHECK (entity_type IN ('PERSON', 'PHONE', 'EMAIL', 'WECHAT', 'QQ', 'URL', 'ID_CARD')),
    -- 仅头部联系区主身份为 TRUE，正文旁人名（如导师）为 FALSE，防止污染主档案或导出表
    is_primary_contact  BOOLEAN NOT NULL DEFAULT TRUE,
    -- AES-GCM 12字节随机 Nonce + 密文 + 16字节 Auth Tag
    nonce               BYTEA NOT NULL CHECK (octet_length(nonce) = 12),
    ciphertext          BYTEA NOT NULL,
    -- 归一化实体哈希，实现同简历内共指复用同一占位符序号
    value_hash          CHAR(64) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_pii_vault_resume_placeholder UNIQUE (resume_id, placeholder)
);

CREATE INDEX IF NOT EXISTS idx_pii_vault_resume_primary
    ON candidate_pii_vault (resume_id, is_primary_contact);

-- -----------------------------------------------------------------------------
-- 4. resume_chunks：pgvector 512维章节向量切片表（BAAI/bge-small-zh-v1.5）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS resume_chunks (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resume_id    UUID NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    chunk_index  INTEGER NOT NULL CHECK (chunk_index >= 0),
    page_number  INTEGER NOT NULL DEFAULT 1 CHECK (page_number >= 1),
    section_type VARCHAR(24) NOT NULL DEFAULT 'other'
                 CHECK (section_type IN ('experience', 'education', 'skills', 'projects', 'summary', 'other')),
    chunk_text   TEXT NOT NULL,
    char_start   INTEGER NOT NULL CHECK (char_start >= 0),
    char_end     INTEGER NOT NULL CHECK (char_end >= char_start),
    embedding    VECTOR(512),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_resume_chunks_order UNIQUE (resume_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_resume_chunks_resume_section
    ON resume_chunks (resume_id, section_type);

-- HNSW 余弦相似度向量索引（支撑单候选人过滤下的毫秒级语义检索）
CREATE INDEX IF NOT EXISTS idx_resume_chunks_embedding_hnsw
    ON resume_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- -----------------------------------------------------------------------------
-- 5. screenings：候选人评估结果、三模型盲评仲裁与人工覆写表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS screenings (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resume_id               UUID NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    job_id                  UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    model_mode              VARCHAR(8) NOT NULL DEFAULT '1M' CHECK (model_mode IN ('1M', '3M')),
    -- 确定性裁决与安全风控状态
    knockout_failed         BOOLEAN NOT NULL DEFAULT FALSE,
    failed_dealbreakers     JSONB NOT NULL DEFAULT '[]'::jsonb,
    has_prompt_injection    BOOLEAN NOT NULL DEFAULT FALSE,
    payload_sanitized_diff  TEXT,  -- 仅触发注入/敏感清洗时留存，严格限 hr_admin 接口返回
    -- 分数体系（ai_score 原始共识分，override_score 人工校准分，effective_score 自动生成列）
    ai_score                NUMERIC(5, 2) NOT NULL CHECK (ai_score >= 0 AND ai_score <= 100),
    override_score          NUMERIC(5, 2) CHECK (override_score IS NULL OR (override_score >= 0 AND override_score <= 100)),
    effective_score         NUMERIC(5, 2) GENERATED ALWAYS AS (COALESCE(override_score, ai_score)) STORED,
    tier                    VARCHAR(16) NOT NULL CHECK (tier IN ('强烈推荐', '建议复核', '不予推荐')),
    status_badge            VARCHAR(32) CHECK (
                                status_badge IS NULL OR
                                status_badge IN ('calibrated', 'model_divergence', 'rule_changed', 'prompt_injection', 'knockout_failed')
                            ),
    -- 四维得分（{ skill, project, experience, education }）与完整引用/核验明细
    dimension_scores        JSONB NOT NULL DEFAULT '{"skill": 0, "project": 0, "experience": 0, "education": 0}'::jsonb,
    dimension_breakdown     JSONB NOT NULL DEFAULT '[]'::jsonb,
    matched_skills          JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- SummaryAgent 输出：单句摘要、带 [E1] 索引的匹配理由、风险提示（含 risk_flags 与红线词命中）
    ai_summary              TEXT NOT NULL DEFAULT '',
    recommend_reasons       JSONB NOT NULL DEFAULT '[]'::jsonb,
    risk_points             JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- 三模型仲裁详情（[{ model, score, tier, dimensions }]）与覆写留痕
    model_disagreements     JSONB,
    jury_status             VARCHAR(16) NOT NULL DEFAULT 'single'
                            CHECK (jury_status IN ('single', 'consensus', 'diverged', 'partial', 'failed')),
    override_reason         TEXT,
    override_high_risk_ack  BOOLEAN NOT NULL DEFAULT FALSE,
    override_stale          BOOLEAN NOT NULL DEFAULT FALSE,
    rules_snapshot          JSONB NOT NULL DEFAULT '{}'::jsonb,
    -- 乐观锁版本号，支撑人工校准并发冲突返回 HTTP 409 并保留前端草稿
    version                 INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_screenings_resume_job UNIQUE (resume_id, job_id)
);

CREATE TRIGGER trg_screenings_updated_at
    BEFORE UPDATE ON screenings
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 榜单主排序与漏斗过滤高频复合索引
CREATE INDEX IF NOT EXISTS idx_screenings_job_rank
    ON screenings (job_id, effective_score DESC, ai_score DESC);

CREATE INDEX IF NOT EXISTS idx_screenings_job_tier
    ON screenings (job_id, tier);

-- -----------------------------------------------------------------------------
-- 6. privacy_mask_rules：双轨自定义关键词屏蔽与风控红线表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS privacy_mask_rules (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_track  VARCHAR(24) NOT NULL CHECK (rule_track IN ('privacy_mask', 'risk_redline')),
    keyword     VARCHAR(120) NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    note        VARCHAR(255) NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_privacy_rules_track_keyword
    ON privacy_mask_rules (rule_track, LOWER(keyword));

CREATE TRIGGER trg_privacy_mask_rules_updated_at
    BEFORE UPDATE ON privacy_mask_rules
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 7. pii_audit_logs：不可篡改合规审计日志表（物理禁止 UPDATE / DELETE 与级联删除）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pii_audit_logs (
    id              BIGSERIAL PRIMARY KEY,
    job_id          UUID NOT NULL,  -- 刻意不建 ON DELETE CASCADE 外键，归档/清岗永久留痕
    candidate_code  VARCHAR(32),
    action          VARCHAR(40) NOT NULL
                    CHECK (action IN ('unlock_pii', 'export_unmasked_excel', 'score_override', 'score_override_reset', 'force_rescreen')),
    role_mode       VARCHAR(24) NOT NULL CHECK (role_mode IN ('hr_admin', 'interviewer_blind')),
    view_epoch      INTEGER NOT NULL DEFAULT 1,
    reason          TEXT NOT NULL DEFAULT '',
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_job_time
    ON pii_audit_logs (job_id, created_at DESC);

CREATE OR REPLACE FUNCTION forbid_audit_log_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'pii_audit_logs is append-only and immutable (operation: %)', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_pii_audit_logs_immutable
    BEFORE UPDATE OR DELETE ON pii_audit_logs
    FOR EACH ROW EXECUTE FUNCTION forbid_audit_log_mutation();

-- -----------------------------------------------------------------------------
-- 8. background_tasks：异步批处理/重算/仲裁任务主表（PostgreSQL 真相源 + Redis 加速）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS background_tasks (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id        UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    task_type     VARCHAR(24) NOT NULL CHECK (task_type IN ('batch_ingest', 'recalculate', 'arbitrate')),
    status        VARCHAR(16) NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    total_items   INTEGER NOT NULL DEFAULT 0 CHECK (total_items >= 0),
    done_items    INTEGER NOT NULL DEFAULT 0 CHECK (done_items >= 0),
    error_message TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_background_tasks_updated_at
    BEFORE UPDATE ON background_tasks
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_background_tasks_job_running
    ON background_tasks (job_id, status)
    WHERE status IN ('queued', 'running');

-- -----------------------------------------------------------------------------
-- 9. batch_task_items：批处理单文件微阶段状态子表（严格对齐前端 BatchQueueItem）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS batch_task_items (
    id                           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                     UUID NOT NULL REFERENCES background_tasks(id) ON DELETE CASCADE,
    job_id                       UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    display_code                 VARCHAR(32) NOT NULL,
    original_filename            VARCHAR(255) NOT NULL,
    stored_file_path             TEXT,
    stage                        VARCHAR(32) NOT NULL DEFAULT 'uploading'
                                 CHECK (stage IN (
                                     'uploading',
                                     'ocr_parsing',
                                     'pii_masking',
                                     'scoring',
                                     'completed',
                                     'person_conflict',
                                     'prompt_injection_locked',
                                     'timeout_failed'
                                 )),
    progress                     INTEGER NOT NULL DEFAULT 0 CHECK (progress >= 0 AND progress <= 100),
    conflict_target_candidate_id UUID REFERENCES resumes(id) ON DELETE SET NULL,
    result_resume_id             UUID REFERENCES resumes(id) ON DELETE SET NULL,
    error_message                TEXT,
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_batch_task_items_updated_at
    BEFORE UPDATE ON batch_task_items
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_batch_task_items_batch
    ON batch_task_items (batch_id, created_at ASC);

-- -----------------------------------------------------------------------------
-- 10. quarantined_documents：无效文档隔离区表（严格对齐前端 QuarantineDocument，不占 CAND 号）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS quarantined_documents (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id               UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source_batch_id      UUID REFERENCES background_tasks(id) ON DELETE SET NULL,
    masked_filename      VARCHAR(255) NOT NULL,
    stored_file_path     TEXT NOT NULL,
    reason_code          VARCHAR(24) NOT NULL
                         CHECK (reason_code IN ('encrypted_pdf', 'not_a_resume', 'parse_error')),
    reason_text          TEXT NOT NULL,
    rescreened_batch_id  UUID REFERENCES background_tasks(id) ON DELETE SET NULL,
    resolved             BOOLEAN NOT NULL DEFAULT FALSE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_quarantined_documents_updated_at
    BEFORE UPDATE ON quarantined_documents
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE INDEX IF NOT EXISTS idx_quarantined_docs_job_active
    ON quarantined_documents (job_id, resolved, created_at DESC);

-- -----------------------------------------------------------------------------
-- 11. eval_runs：Prompt V1/V2/V3 与 promptfoo 9 项门控评测快照表
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eval_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prompt_version  VARCHAR(32) NOT NULL,  -- 如 "V1", "V2", "V3"
    dataset_name    VARCHAR(120) NOT NULL DEFAULT 'golden-dataset.jsonl',
    providers       JSONB NOT NULL DEFAULT '["qwen-plus", "deepseek-v3", "glm-5.2"]'::jsonb,
    gate_results    JSONB NOT NULL DEFAULT '{}'::jsonb,   -- { GATE-1: { value, passed }, ... }
    failed_samples  JSONB NOT NULL DEFAULT '[]'::jsonb,
    overall_passed  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_version_time
    ON eval_runs (prompt_version, created_at DESC);
