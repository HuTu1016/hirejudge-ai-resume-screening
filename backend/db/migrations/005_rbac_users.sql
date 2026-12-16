-- 005_rbac_users.sql
-- 方案 B：统一登录入口 + 四角色 RBAC（admin / hr / interviewer / approver）+ 岗位成员可见性 + 审计/会话到人归属
-- 全部 DDL 幂等执行，不破坏既有业务数据。

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(64) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name VARCHAR(80) NOT NULL,
    department VARCHAR(80) NOT NULL DEFAULT '综合业务部',
    role VARCHAR(24) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_users_role CHECK (role IN ('admin', 'hr', 'interviewer', 'approver'))
);

CREATE INDEX IF NOT EXISTS idx_users_role_active ON users(role, is_active);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_users_updated_at') THEN
        CREATE TRIGGER trg_users_updated_at
        BEFORE UPDATE ON users
        FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

-- 岗位协作与数据可见范围表（admin/hr 默认看全量岗位；interviewer/approver 仅可见已分配岗位）
CREATE TABLE IF NOT EXISTS job_members (
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    member_role VARCHAR(24) NOT NULL DEFAULT 'interviewer',
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (job_id, user_id),
    CONSTRAINT chk_job_members_role CHECK (member_role IN ('owner', 'interviewer', 'approver'))
);

CREATE INDEX IF NOT EXISTS idx_job_members_user ON job_members(user_id);

-- 审计日志与智能体会话补充真实操作人归属（可空，兼容迁移前存量记录）
ALTER TABLE pii_audit_logs ADD COLUMN IF NOT EXISTS operator_user_id UUID;
ALTER TABLE pii_audit_logs ADD COLUMN IF NOT EXISTS operator_name VARCHAR(80);
CREATE INDEX IF NOT EXISTS idx_pii_audit_operator ON pii_audit_logs(operator_user_id, created_at DESC);

ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS user_id UUID;
CREATE INDEX IF NOT EXISTS idx_agent_runs_user_thread ON agent_runs(user_id, thread_id, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'agent_thread_meta') THEN
        ALTER TABLE agent_thread_meta ADD COLUMN IF NOT EXISTS user_id UUID;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = 'agent_memories') THEN
        ALTER TABLE agent_memories ADD COLUMN IF NOT EXISTS user_id UUID;
    END IF;
END $$;
