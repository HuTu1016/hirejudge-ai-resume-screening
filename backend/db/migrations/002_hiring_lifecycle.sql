-- =============================================================================
-- 智筛 (HireJudge) 增量迁移 002：招聘全生命周期闭环（幂等可重复执行）
-- 覆盖：
--   1. screenings 扩展 pipeline_stage / interview_questions / interview_feedback / interview_schedule
--   2. pii_audit_logs 扩展 action 审计枚举
--   3. 新增 email_outbox_logs / talent_pool_entries / offer_records / offer_approval_steps
-- =============================================================================

-- 1. 扩展 screenings 表支持全流程流转与 P0 级 5 题面试题库
ALTER TABLE screenings
    ADD COLUMN IF NOT EXISTS pipeline_stage VARCHAR(32) NOT NULL DEFAULT 'screened';

ALTER TABLE screenings
    ADD COLUMN IF NOT EXISTS interview_questions JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE screenings
    ADD COLUMN IF NOT EXISTS interview_feedback JSONB;

ALTER TABLE screenings
    ADD COLUMN IF NOT EXISTS interview_schedule JSONB;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_screenings_pipeline_stage'
    ) THEN
        ALTER TABLE screenings
            ADD CONSTRAINT chk_screenings_pipeline_stage CHECK (
                pipeline_stage IN (
                    'screened',
                    'interview_invited',
                    'interview_passed',
                    'interview_rejected',
                    'offer_approval',
                    'offer_ready',
                    'offer_sent'
                )
            );
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_screenings_job_stage
    ON screenings (job_id, pipeline_stage);

-- 2. 扩展 pii_audit_logs.action 允许的新增审计动作类型（幂等且不回退后续迁移扩展的新动作）
DO $$
DECLARE
    v_conname TEXT;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'pii_audit_logs'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%offer_send_email%'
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
                    'offer_send_email'
                )
            );
    END IF;
END $$;

-- 3. email_outbox_logs：QQ 邮箱发件与沙盒预演留痕表（永不存明文邮箱，仅存脱敏收件人）
CREATE TABLE IF NOT EXISTS email_outbox_logs (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id             UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    resume_id          UUID REFERENCES resumes(id) ON DELETE SET NULL,
    candidate_code     VARCHAR(32),
    email_type         VARCHAR(32) NOT NULL CHECK (
                           email_type IN (
                               'interview_invite',
                               'screening_reject',
                               'interview_pass',
                               'interview_reject',
                               'offer_letter',
                               'approval_remind'
                           )
                       ),
    recipient_masked   VARCHAR(160) NOT NULL,
    subject            VARCHAR(255) NOT NULL,
    body_html          TEXT NOT NULL,
    body_text          TEXT NOT NULL DEFAULT '',
    meeting_info       JSONB,
    attachment_name    VARCHAR(255),
    delivery_mode      VARCHAR(24) NOT NULL DEFAULT 'simulated'
                       CHECK (delivery_mode IN ('smtp_qq', 'simulated')),
    status             VARCHAR(24) NOT NULL DEFAULT 'simulated_sent'
                       CHECK (status IN ('sent', 'simulated_sent', 'failed')),
    error_message      TEXT,
    operator_username  VARCHAR(64) NOT NULL DEFAULT 'hr_admin',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_email_outbox_job_time
    ON email_outbox_logs (job_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_email_outbox_resume_type
    ON email_outbox_logs (resume_id, email_type, status);

-- 4. talent_pool_entries：企业人才库沉淀表（消除淘汰简历吃灰，复用 pgvector 跨岗召回）
CREATE TABLE IF NOT EXISTS talent_pool_entries (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resume_id          UUID NOT NULL UNIQUE REFERENCES resumes(id) ON DELETE CASCADE,
    source_job_id      UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    candidate_code     VARCHAR(32) NOT NULL,
    school_plaintext   VARCHAR(255) NOT NULL DEFAULT '',
    matched_skills     JSONB NOT NULL DEFAULT '[]'::jsonb,
    ai_summary         TEXT NOT NULL DEFAULT '',
    last_score         NUMERIC(5, 2) NOT NULL DEFAULT 0.0,
    eliminated_stage   VARCHAR(24) NOT NULL DEFAULT 'screening'
                       CHECK (eliminated_stage IN ('screening', 'interview', 'manual')),
    elimination_reason TEXT NOT NULL DEFAULT '',
    tags               JSONB NOT NULL DEFAULT '[]'::jsonb,
    status             VARCHAR(24) NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'revived')),
    revived_to_job_id  UUID REFERENCES jobs(id) ON DELETE SET NULL,
    revived_resume_id  UUID REFERENCES resumes(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_talent_pool_updated_at') THEN
        CREATE TRIGGER trg_talent_pool_updated_at
            BEFORE UPDATE ON talent_pool_entries
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_talent_pool_status_time
    ON talent_pool_entries (status, updated_at DESC);

-- 5. offer_records：录用定薪与电子 Offer 主表
CREATE TABLE IF NOT EXISTS offer_records (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offer_number            VARCHAR(40) NOT NULL UNIQUE,
    job_id                  UUID NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    resume_id               UUID NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
    candidate_code          VARCHAR(32) NOT NULL,
    job_title               VARCHAR(160) NOT NULL,
    department              VARCHAR(120) NOT NULL DEFAULT '',
    job_level               VARCHAR(40) NOT NULL DEFAULT 'P6',
    base_salary_monthly     INTEGER NOT NULL CHECK (base_salary_monthly > 0),
    bonus_months            NUMERIC(4, 1) NOT NULL DEFAULT 2.0 CHECK (bonus_months >= 0),
    annual_package_estimate INTEGER NOT NULL CHECK (annual_package_estimate > 0),
    probation_months        INTEGER NOT NULL DEFAULT 3 CHECK (probation_months >= 0 AND probation_months <= 6),
    probation_salary_ratio  INTEGER NOT NULL DEFAULT 100 CHECK (probation_salary_ratio >= 80 AND probation_salary_ratio <= 100),
    expected_onboard_date   DATE NOT NULL,
    work_location           VARCHAR(120) NOT NULL DEFAULT '上海 / 远程混合',
    remarks                 TEXT NOT NULL DEFAULT '',
    status                  VARCHAR(24) NOT NULL DEFAULT 'pending_approval'
                            CHECK (status IN ('pending_approval', 'approved', 'rejected', 'sent')),
    docx_file_path          TEXT,
    rendered_html           TEXT NOT NULL DEFAULT '',
    remind_count            INTEGER NOT NULL DEFAULT 0 CHECK (remind_count >= 0),
    last_reminded_at        TIMESTAMPTZ,
    created_by              VARCHAR(64) NOT NULL DEFAULT 'hr_admin',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_offer_records_updated_at') THEN
        CREATE TRIGGER trg_offer_records_updated_at
            BEFORE UPDATE ON offer_records
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_offer_records_job_status
    ON offer_records (job_id, status, updated_at DESC);

-- 6. offer_approval_steps：Offer 二级审批链节点明细表
CREATE TABLE IF NOT EXISTS offer_approval_steps (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    offer_id       UUID NOT NULL REFERENCES offer_records(id) ON DELETE CASCADE,
    step_order     INTEGER NOT NULL CHECK (step_order >= 1),
    approver_role  VARCHAR(64) NOT NULL,
    approver_name  VARCHAR(64) NOT NULL,
    approver_email VARCHAR(160) NOT NULL DEFAULT '',
    status         VARCHAR(24) NOT NULL DEFAULT 'waiting'
                   CHECK (status IN ('waiting', 'pending', 'approved', 'rejected')),
    comment        TEXT NOT NULL DEFAULT '',
    acted_at       TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_offer_approval_step_order UNIQUE (offer_id, step_order)
);

CREATE INDEX IF NOT EXISTS idx_offer_approval_steps_offer
    ON offer_approval_steps (offer_id, step_order ASC);
