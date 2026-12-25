-- 006_multi_workbench.sql
-- OmniWork 多工作台底座：普通成员角色(member)、个人工作台钉选偏好、会话/知识库/记忆/附件工作台作用域（全幂等）

-- 1. 扩展 users.role 允许 'member'（普通办公成员，仅使用默认通用工作台及后续获授权台）
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'users'::regclass AND conname = 'chk_users_role'
    ) THEN
        ALTER TABLE users DROP CONSTRAINT chk_users_role;
    END IF;
    ALTER TABLE users
        ADD CONSTRAINT chk_users_role
        CHECK (role IN ('admin', 'hr', 'interviewer', 'approver', 'member'));
END $$;

-- 2. 个人工作台钉选与上次落点偏好表
CREATE TABLE IF NOT EXISTS user_workbench_prefs (
    user_id            UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    pinned_workbenches JSONB NOT NULL DEFAULT '["general"]'::jsonb,
    last_workbench     VARCHAR(32) NOT NULL DEFAULT 'general',
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger WHERE tgname = 'trg_user_workbench_prefs_updated_at'
    ) THEN
        CREATE TRIGGER trg_user_workbench_prefs_updated_at
            BEFORE UPDATE ON user_workbench_prefs
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

-- 3. 会话记录按工作台隔离（存量老会话默认归属 'hiring'，避免污染默认通用台）
ALTER TABLE agent_runs
    ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(32) NOT NULL DEFAULT 'hiring';

CREATE INDEX IF NOT EXISTS idx_agent_runs_user_ws_thread
    ON agent_runs (user_id, workspace_id, thread_id, created_at DESC);

-- 4. 知识库、办公习惯与附件支持作用域标签（存量默认 'global' 全平台共享）
ALTER TABLE kb_documents
    ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(32) NOT NULL DEFAULT 'global';

CREATE INDEX IF NOT EXISTS idx_kb_documents_ws_created
    ON kb_documents (workspace_id, created_at DESC);

ALTER TABLE agent_memories
    ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(32) NOT NULL DEFAULT 'global';

ALTER TABLE agent_files
    ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(32) NOT NULL DEFAULT 'global';
