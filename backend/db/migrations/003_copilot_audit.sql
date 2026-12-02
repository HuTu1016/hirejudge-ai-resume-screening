-- =============================================================================
-- 智筛 (HireJudge) 增量迁移 003：Copilot 智能体问答高敏检索审计动作扩展（幂等）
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
          AND pg_get_constraintdef(oid) LIKE '%copilot_query%'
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
                    'copilot_query'
                )
            );
    END IF;
END $$;
