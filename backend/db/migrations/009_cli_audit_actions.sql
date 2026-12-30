-- =============================================================================
-- OmniWork 增量迁移 009：扩展 pii_audit_logs.action 审计动作枚举，纳入三端 CLI（飞书/钉钉/企业微信）
-- 说明：
--   此前 004_agent_runtime.sql 的 CHECK 约束未包含三端 CLI 读查询与扫码认证动作，
--   导致 write_agent_audit_log 记录 lark_cli_* / dingtalk_cli_* / wecom_cli_* 时被约束拦截。
--   本迁移幂等重建 chk_pii_audit_logs_action，零改动存量数据。
-- 回滚方式：删除新增三端 CLI 审计行后按 004_agent_runtime.sql 重建原 19 项 CHECK 约束。
-- =============================================================================

DO $$
DECLARE
    v_conname TEXT;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'pii_audit_logs'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%wecom_cli_auth_logout%'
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
                    'agent_web_search',
                    'lark_cli_read',
                    'lark_cli_auth_init_new',
                    'lark_cli_auth_login_start',
                    'lark_cli_auth_login_complete',
                    'lark_cli_auth_logout',
                    'dingtalk_cli_read',
                    'dingtalk_cli_auth_login_start',
                    'dingtalk_cli_auth_logout',
                    'wecom_cli_read',
                    'wecom_cli_auth_login_start',
                    'wecom_cli_auth_logout'
                )
            );
    END IF;
END $$;
