"""Per-turn system-prompt hint for the WordCraft document open in the dashboard.

The dashboard sends ``office_document`` (and optional ``office_selection``)
with a chat turn when the right-side WordCraft editor has a workspace ``.docx``
open. The model needs to know the exact path and the selected text so writing
tasks land in that file and the editor refreshes, instead of only answering in
chat.
"""

from __future__ import annotations

import json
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


def _active_office_selection() -> dict[str, Any] | None:
    cfg = get_config().get("configurable") or {}
    raw = cfg.get("office_selection")
    if isinstance(raw, dict) and isinstance(raw.get("text"), str) and raw["text"].strip():
        return raw
    return None


def _selection_block(selection: dict[str, Any]) -> str:
    text = str(selection.get("text") or "").strip()
    if not text:
        return ""
    if len(text) > 12_000:
        text = text[:12_000] + "…"
    pos_note = ""
    anchor = selection.get("anchor")
    focus = selection.get("focus")
    if isinstance(anchor, dict) and isinstance(focus, dict):
        try:
            pos_note = (
                f"（选区起点 {json.dumps(anchor, ensure_ascii=False)}，"
                f"终点 {json.dumps(focus, ensure_ascii=False)}）"
            )
        except (TypeError, ValueError):
            pos_note = ""
    return (
        "### 用户当前选中的内容\n"
        "用户在文档编辑器中选中了下面这段内容（当用户说“选中部分”“这段”“选区”时即指这段；"
        "表格选区是单元格区域，幻灯片选区是形状文本）：\n"
        f"<selection{pos_note}>\n{text}\n</selection>\n"
        "如果用户要求改写、润色、翻译、续写或修改选中的内容：先读取当前文档确认上下文，"
        "只修改选中部分，其余保持原样，然后写回当前文件（.docx 用 office_read_docx + "
        "office_update_docx 全文写回或 office_apply_edits 定点替换；.pptx 用 deck_edit_pptx "
        "的 set_shape_text；.xlsx 用 grid_edit_xlsx 的 set_cells）。"
    )


def _office_hint(path: str, selection: dict[str, Any] | None = None) -> str:
    hint = (
        f"## {_HINT_MARK}\n"
        f"用户当前在右侧 WordCraft 编辑器中打开了工作区文档 `{path}`。"
        "当用户要求写、起草、续写、翻译或修改短文、文章、报告、信件、总结等文档内容时，"
        f'调用 office_update_docx 把结果写入 `{path}`：默认用 mode="append"（在文末追加，'
        '不破坏现有内容与格式）；仅当用户明确要求替换整篇内容时才用 mode="rewrite"'
        "（会丢失图片、页眉页脚、批注等复杂格式）。不要只在聊天中输出全文。"
        "写入前必须先调用 office_read_docx 读取，并把读取结果里的 sha256 作为 "
        "base_sha256 传给 office_update_docx；若返回 conflict 冲突错误，说明用户"
        "刚在编辑器里保存过，必须重新读取最新内容并把你的改动合并进去，不要覆盖。"
        "对 .docx 需要精确改写/插入个别段落且保留图片、页眉、批注时，优先用 "
        "office_apply_edits（edits 为 JSON 操作数组，find/text 用纯文本）；"
        ".pptx 用 deck_read_pptx + deck_edit_pptx（形状文本框/位置尺寸/增删页）；.xlsx 用 "
        "grid_read_xlsx + grid_edit_xlsx（单元格/行列/样式/工作表）；.pdf 用 "
        "pdf_read_pdf + pdf_edit_pdf（删除/保留/旋转/重排/合并页，replace_text 可改文本层文字）。"
        "每次 AI 写入都会自动保存快照，用户要求撤销时用 office_list_versions + "
        "office_restore_docx 回滚。\n"
        "定位用户在页面上画的框/图形：先 pdf_read_pdf，从 pageDetails.annotations 里读"
        "批注的 type/color/rect，把文字/内容放进对应 rect 内。"
        "写完用一次 pdf_read_pdf 验证即可；若同一问题连续尝试 3 次仍失败，"
        "停止尝试，向用户说明已尝试的办法与失败原因并询问下一步，不要无限重试。"
        "目标文档一律以上面这个路径为准，不要根据历史对话里的其他文件名猜测。"
        "保存后用一两句话简短说明已写入哪个文档。"
    )
    if selection:
        block = _selection_block(selection)
        if block:
            hint = f"{hint}\n\n{block}"
    return hint


def _insert_hint_before_last_user(messages: list[Any], hint: str) -> list[Any]:
    """Put the hint right before the latest user message so history cannot drown it.

    Any hint inserted by an earlier model call in the same turn is removed
    first, so multi-tool turns carry exactly one copy (issue list §4.5).
    """
    stripped: list[Any] = []
    for item in messages:
        if isinstance(item, SystemMessage):
            content = item.content if isinstance(item.content, str) else str(item.content)
            if _HINT_MARK in content:
                continue
        elif isinstance(item, dict):
            role = str(item.get("role") or "")
            text = item.get("content")
            text = text if isinstance(text, str) else str(text or "")
            if role == "system" and _HINT_MARK in text:
                continue
        stripped.append(item)
    note = SystemMessage(content=hint)
    for idx in range(len(stripped) - 1, -1, -1):
        item = stripped[idx]
        if isinstance(item, dict):
            role = str(item.get("role") or "")
        else:
            role = str(getattr(item, "type", "") or getattr(item, "role", "") or "")
        if role in ("human", "user"):
            return [*stripped[:idx], note, *stripped[idx:]]
    return [*stripped, note]


def _with_office_hint(request: ModelRequest[Any]) -> ModelRequest[Any]:
    path = _active_office_document()
    if not path:
        return request
    selection = _active_office_selection()
    hint = _office_hint(path, selection)
    msgs = list(request.messages or [])
    msgs = _insert_hint_before_last_user(msgs, hint)
    base = request.system_message
    if base is None:
        return request.override(
            system_message=SystemMessage(content=hint),
            messages=msgs,
        )
    content = base.content if isinstance(base.content, str) else str(base.content)
    if _HINT_MARK in content:
        return request.override(messages=msgs)
    merged = f"{content}\n\n{hint}" if content else hint
    return request.override(
        system_message=base.model_copy(update={"content": merged}),
        messages=msgs,
    )


class OfficeHintMiddleware(AgentMiddleware[Any, Any]):
    """Tell the model which WordCraft document is open and what is selected."""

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
