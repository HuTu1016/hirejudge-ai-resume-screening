from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class HireJudgeError(Exception):
    """统一业务异常：严格输出 {"detail": "...", "code": "..."} 信封。"""

    def __init__(self, status_code: int, detail: str, code: str = "API_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(HireJudgeError)
    async def handle_hirejudge_error(_request: Request, exc: HireJudgeError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code},
        )
