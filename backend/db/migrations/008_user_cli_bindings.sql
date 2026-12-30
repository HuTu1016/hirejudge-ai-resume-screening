-- =============================================================================
-- OmniWork 增量迁移 008：外部办公 CLI（钉钉 / 飞书）按平台用户强隔离凭据金库（全幂等）
-- 核心安全设计：
--   1. 以 (user_id, provider) 为联合主键，物理关联 users(id) ON DELETE CASCADE；
--   2. 凭据包（隔离沙箱内 config + file-DEK keychain 压缩包）经服务端 AES-256-GCM
--      绑定 AAD="cli_vault:<provider>:<user_id>" 加密落库，跨用户无法解密；
--   3. 支撑无状态云端容器（魔搭创空间 / Render）重启后按需透明还原各用户独立登录态。
-- 回滚方式：DROP TABLE IF EXISTS user_cli_bindings;
-- =============================================================================

CREATE TABLE IF NOT EXISTS user_cli_bindings (
    user_id          UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider         VARCHAR(24) NOT NULL CHECK (provider IN ('dingtalk', 'wecom', 'lark')),
    status           VARCHAR(24) NOT NULL DEFAULT 'disconnected'
                     CHECK (status IN ('pending', 'connected', 'expired', 'disconnected')),
    account_label    VARCHAR(160) NOT NULL DEFAULT '',
    org_name         VARCHAR(160) NOT NULL DEFAULT '',
    corp_id          VARCHAR(128) NOT NULL DEFAULT '',
    external_user_id VARCHAR(128) NOT NULL DEFAULT '',
    bundle_nonce     BYTEA,
    bundle_cipher    BYTEA,
    bundle_sha256    VARCHAR(64) NOT NULL DEFAULT '',
    last_verified_at TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, provider)
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger WHERE tgname = 'trg_user_cli_bindings_updated_at'
    ) THEN
        CREATE TRIGGER trg_user_cli_bindings_updated_at
            BEFORE UPDATE ON user_cli_bindings
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_user_cli_bindings_provider_status
    ON user_cli_bindings (provider, status, updated_at DESC);
