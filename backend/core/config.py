from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class ModelSlot:
    """单个多厂商免费模型槽位（唯一键为 provider/model）。"""

    provider: str  # "modelscope" | "teleai" | "dashscope"
    model: str
    api_key: str
    base_url: str
    disable_thinking: bool = False

    @property
    def slot_id(self) -> str:
        return f"{self.provider}/{self.model}"

    @property
    def thinking_extra_body(self) -> dict[str, object] | None:
        if not self.disable_thinking:
            return None
        if self.provider == "teleai":
            return {"thinking": {"type": "disabled"}}
        if self.provider in ("dashscope", "modelscope"):
            return {"enable_thinking": False}
        return None


def _is_valid_api_key(key: str) -> bool:
    cleaned = (key or "").strip()
    return (
        bool(cleaned)
        and not cleaned.startswith("sk-your-")
        and not cleaned.startswith("sk-replace-")
        and not cleaned.startswith("ms-your-")
        and not cleaned.startswith("ms-replace-")
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql://hirejudge:hirejudge_dev_pwd@127.0.0.1:5433/hirejudge"
    redis_url: str = "redis://127.0.0.1:6379/0"
    pii_vault_aes_key: str = "hirejudge_local_32byte_aes_key!!"

    # 生产级 HR 管理员 JWT 认证与公网安全配置（严禁仅凭伪造 Header 越权）
    jwt_secret_key: str = "hirejudge_hs256_jwt_signing_secret_2026_change_me"
    jwt_expire_minutes: int = 480
    admin_username: str = "hr_admin"
    admin_password: str = "HireJudge@2026"
    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_seconds: int = 300
    cors_allow_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    cors_allow_origin_regex: str = ""
    enable_api_docs: bool = True
    frontend_dist_dir: str = ""
    allow_iframe_embed: bool = False

    # 第一优先（如配置）：魔搭社区 ModelScope API-Inference（OpenAI 兼容接口）
    modelscope_api_key: str = ""
    modelscope_base_url: str = "https://api-inference.modelscope.cn/v1"
    modelscope_models: str = "deepseek-ai/DeepSeek-V4.1-Flash-1214:auto"

    # 第二优先：天翼 AI 开放平台（星辰大模型）
    teleai_api_key: str = ""
    teleai_base_url: str = "https://api-maas.teleai.com.cn/v1"
    teleai_models: str = "Xing4.1-Preview"

    # 第二优先：阿里云百炼免费模型轮换池（到期日优先）
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    free_model_pool: str = "qwen3.8-omni-flash,kimi-k3.1-pro,qwen4-max"
    primary_model: str = "Xing4.1-Preview"
    jury_models: str = "Xing4.1-Preview,qwen3.8-omni-flash,kimi-k3.1-pro,qwen4-max"
    dash_fallback_model: str = "qwen4-max"
    llm_timeout_seconds: float = 35.0

    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    low_memory_mode: bool = False
    batch_concurrency: int = 3
    enable_eval_lab: bool = True
    upload_dir: str = "uploads"

    # 多智能体运行时、执行权限闸门与规则深审配置
    agent_max_steps: int = 12
    agent_max_delegations: int = 8
    agent_token_budget: int = 80000
    agent_parallel_limit: int = 3
    turbo_ttl_minutes: int = 30
    turbo_allow_external: bool = False
    undo_window_minutes: int = 10
    web_search_provider: str = "auto"
    tavily_api_key: str = ""
    lark_cli_bin: str = ""
    lark_cli_timeout_seconds: float = 30.0
    lark_app_id: str = ""
    lark_app_secret: str = ""
    lark_brand: str = "feishu"
    dingtalk_cli_bin: str = ""
    dingtalk_cli_timeout_seconds: float = 30.0
    wecom_cli_bin: str = ""
    wecom_cli_timeout_seconds: float = 30.0
    cli_vault_dir: str = ""
    mineru_api_url: str = ""
    mineru_api_key: str = ""
    deep_review_score_band: str = "75,85"
    deep_review_min_page_chars: int = 80

    # QQ 邮箱 SMTP SSL 通知配置（未配授权码或 SMTP_DRY_RUN=true 时自动走安全沙盒预演模式）
    company_name: str = "智筛 HireJudge 招聘团队"
    qq_mail_user: str = ""
    qq_mail_auth_code: str = ""
    qq_mail_from_name: str = "智筛 HireJudge 招聘团队"
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    smtp_dry_run: bool = True

    @property
    def qq_mail_ready(self) -> bool:
        """是否已配置有效 QQ 邮箱授权码且关闭沙盒预演模式。"""
        user = (self.qq_mail_user or "").strip()
        code = (self.qq_mail_auth_code or "").strip()
        return (
            not self.smtp_dry_run
            and bool(user)
            and "@" in user
            and bool(code)
            and not code.startswith("replace-")
        )

    @field_validator("pii_vault_aes_key")
    @classmethod
    def validate_aes_key_bytes(cls, value: str) -> str:
        byte_len = len(value.encode("utf-8"))
        if byte_len not in (16, 32):
            raise ValueError(
                f"PII_VAULT_AES_KEY 必须为 16 或 32 字节 UTF-8 字符串，当前为 {byte_len} 字节"
            )
        return value

    @property
    def aes_key_bytes(self) -> bytes:
        return self.pii_vault_aes_key.encode("utf-8")

    @property
    def asyncpg_dsn(self) -> str:
        raw = self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1).strip()
        # Neon Serverless 默认连接串可能携带 asyncpg 不识别的 channel_binding 参数，需安全剥离同时保留 sslmode
        parts = urlsplit(raw)
        if not parts.query:
            return raw
        filtered = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() != "channel_binding"
        ]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), parts.fragment))

    @property
    def psycopg_dsn(self) -> str:
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def deep_review_band_tuple(self) -> tuple[float, float]:
        parts = [p.strip() for p in (self.deep_review_score_band or "75,85").split(",") if p.strip()]
        if len(parts) >= 2:
            try:
                lo, hi = float(parts[0]), float(parts[1])
                return (min(lo, hi), max(lo, hi))
            except ValueError:
                pass
        return (75.0, 85.0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_allow_origins.split(",") if o.strip()]

    @property
    def modelscope_model_list(self) -> list[str]:
        return [m.strip() for m in self.modelscope_models.split(",") if m.strip()]

    @property
    def teleai_model_list(self) -> list[str]:
        return [m.strip() for m in self.teleai_models.split(",") if m.strip()]

    @property
    def jury_model_list(self) -> list[str]:
        return [m.strip() for m in self.jury_models.split(",") if m.strip()]

    @property
    def dashscope_free_model_list(self) -> list[str]:
        raw = [m.strip() for m in self.free_model_pool.split(",") if m.strip()]
        seen: set[str] = set()
        ordered: list[str] = []
        for item in raw:
            if item and item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    @property
    def ordered_model_slots(self) -> list[ModelSlot]:
        """
        返回跨平台全局有序免费模型槽位：
        1. 魔搭社区 ModelScope API-Inference（若已配置有效 Token）；
        2. 天翼 AI 开放平台（Xing4.1-Preview，自动关闭冗余思维链以节省免费额度并提速）；
        3. 阿里云百炼免费模型池（按到期日优先顺序）。
        """
        slots: list[ModelSlot] = []
        seen: set[str] = set()

        if _is_valid_api_key(self.modelscope_api_key):
            for m in self.modelscope_model_list:
                sid = f"modelscope/{m}"
                if sid not in seen:
                    seen.add(sid)
                    slots.append(
                        ModelSlot(
                            provider="modelscope",
                            model=m,
                            api_key=self.modelscope_api_key.strip(),
                            base_url=self.modelscope_base_url.strip(),
                            disable_thinking=True,
                        )
                    )

        if _is_valid_api_key(self.teleai_api_key):
            for m in self.teleai_model_list:
                sid = f"teleai/{m}"
                if sid not in seen:
                    seen.add(sid)
                    slots.append(
                        ModelSlot(
                            provider="teleai",
                            model=m,
                            api_key=self.teleai_api_key.strip(),
                            base_url=self.teleai_base_url.strip(),
                            disable_thinking=True,
                        )
                    )

        if _is_valid_api_key(self.dashscope_api_key):
            for m in self.dashscope_free_model_list:
                sid = f"dashscope/{m}"
                if sid not in seen:
                    seen.add(sid)
                    slots.append(
                        ModelSlot(
                            provider="dashscope",
                            model=m,
                            api_key=self.dashscope_api_key.strip(),
                            base_url=self.dashscope_base_url.strip(),
                            disable_thinking=True,
                        )
                    )

        return slots

    @property
    def free_model_list(self) -> list[str]:
        """兼容属性：返回全局有序免费模型的 slot_id 列表（若未配任何 Key 则回退默认列表）。"""
        slots = self.ordered_model_slots
        if slots:
            return [s.slot_id for s in slots]
        return [f"teleai/{m}" for m in self.teleai_model_list] + [
            f"dashscope/{m}" for m in self.dashscope_free_model_list
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
