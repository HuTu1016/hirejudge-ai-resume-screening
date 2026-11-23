from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql://hirejudge:hirejudge_dev_pwd@127.0.0.1:5433/hirejudge"
    redis_url: str = "redis://127.0.0.1:6379/0"
    pii_vault_aes_key: str = "hirejudge_local_32byte_aes_key!!"

    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    primary_model: str = "qwen-plus"
    jury_models: str = "qwen-plus,deepseek-v3,glm-5.2"
    dash_fallback_model: str = "moonshot-v1-8k"

    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    batch_concurrency: int = 3
    enable_eval_lab: bool = True
    upload_dir: str = "uploads"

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
        # 兼容 postgresql+asyncpg:// 与 postgresql:// 两种写法
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def jury_model_list(self) -> list[str]:
        return [m.strip() for m in self.jury_models.split(",") if m.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
