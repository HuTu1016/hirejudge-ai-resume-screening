"""
导入全部子智能体受控工具模块，并在模块加载期立即执行 R2 能力隔离全局断言。
"""

from agents.runtime.registry import REGISTRY, assert_domain_capability_isolation
from agents.tools import (
    data_tools,
    job_tools,
    matching_tools,
    outreach_tools,
    personal_tools,
    research_tools,
    resume_tools,
    summary_tools,
)

assert_domain_capability_isolation(REGISTRY)

__all__ = [
    "REGISTRY",
    "job_tools",
    "resume_tools",
    "matching_tools",
    "summary_tools",
    "outreach_tools",
    "personal_tools",
    "data_tools",
    "research_tools",
]
