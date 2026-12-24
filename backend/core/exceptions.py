from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class HireJudgeError(Exception):
    """统一业务异常：严格输出 {"detail": "...", "code": "..."} 信封。"""

    def __init__(self, status_code: int, detail: str, code: str = "API_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


class AllFreeModelsExhaustedError(HireJudgeError):
    """天翼 AI 与阿里云百炼免费模型池中所有模型的免费额度均已耗尽时抛出的明确业务异常。"""

    def __init__(
        self,
        exhausted_models: list[str],
        detail: str | None = None,
    ):
        models_text = "、".join(exhausted_models) if exhausted_models else "无可用模型"
        message = detail or (
            "AI 评估服务额度已用尽（额度不够），请联系系统管理员补充配额；"
            f"已入库候选人的查看、调权排序与邮件通知不受影响。（当前已耗尽通道：{models_text}）"
        )
        super().__init__(
            status_code=402,
            detail=message,
            code="ALL_FREE_QUOTA_EXHAUSTED",
        )
        self.exhausted_models = list(exhausted_models)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(HireJudgeError)
    async def handle_hirejudge_error(_request: Request, exc: HireJudgeError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code},
        )
