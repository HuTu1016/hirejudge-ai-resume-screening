from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """
    统一前后端序列化基类（AD-4）：
    - Python/DB 内部使用 snake_case
    - JSON 请求与响应自动映射前端 TypeScript 的 camelCase
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
