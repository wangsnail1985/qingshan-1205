"""Per-turn system-prompt hint for the WordCraft document open in the dashboard.

The dashboard sends ``office_document`` with a chat turn when the right-side
WordCraft editor has a workspace ``.docx`` open. The model needs to know the
exact path and that writing tasks should go into that file so the editor
refreshes, instead of only answering in chat.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from langgraph.config import get_config

_HINT_MARK = "WordCraft 文档编辑"


def _active_office_document() -> str:
    cfg = get_config().get("configurable") or {}
    raw = cfg.get("office_document")
    return raw.strip() if isinstance(raw, str) and raw.strip() else ""


def _office_hint(path: str) -> str:
    return (
        f"## {_HINT_MARK}\n"
        f"用户当前在右侧 WordCraft 编辑器中打开了工作区文档 `{path}`。"
        "当用户要求写、起草、改写、续写、翻译或修改短文、文章、报告、信件、总结等文档内容时，"
        f'必须调用 office_update_docx 把结果写入 `{path}`（整篇重写用 mode="replace"，'
        '在文末追加用 mode="append"），让打开的 WordCraft 编辑器自动刷新；不要只在聊天中输出全文。'
        "目标文档一律以上面这个路径为准，不要根据历史对话里的其他文件名猜测。"
        "写入前如需了解当前内容或保留用户手动修改，先调用 office_read_docx 读取。"
        "保存后用一两句话简短说明已写入哪个文档。"
    )


def _with_office_hint(request: ModelRequest[Any]) -> ModelRequest[Any]:
    path = _active_office_document()
    if not path:
        return request
    base = request.system_message
    if base is None:
        return request.override(system_message=SystemMessage(content=_office_hint(path)))
    content = base.content if isinstance(base.content, str) else str(base.content)
    if _HINT_MARK in content:
        return request
    merged = f"{content}\n\n{_office_hint(path)}" if content else _office_hint(path)
    return request.override(system_message=base.model_copy(update={"content": merged}))


class OfficeHintMiddleware(AgentMiddleware[Any, Any]):
    """Tell the model which WordCraft document is open and to write results into it."""

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(_with_office_hint(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(_with_office_hint(request))


__all__ = ["OfficeHintMiddleware"]
