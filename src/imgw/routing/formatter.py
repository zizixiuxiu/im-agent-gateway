from __future__ import annotations

import re

_INTERNAL_META_RE = re.compile(r"\[trace=.*?\]", re.DOTALL)


def _cap_markdown_table(block: str, max_data_rows: int) -> tuple[str, int]:
    """Keep header + separator + at most max_data_rows data lines; return (trimmed, data_row_count)."""
    lines = block.splitlines()
    table_indices = [idx for idx, line in enumerate(lines) if line.strip().startswith("|")]
    if len(table_indices) < 3:
        return block, 0

    header_end = table_indices[1]  # header + separator
    data_indices = [idx for idx in table_indices if idx > header_end]
    data_count = len(data_indices)
    if data_count <= max_data_rows:
        return block, data_count

    keep_until = data_indices[max_data_rows - 1]
    trimmed: list[str] = []
    omitted = data_count - max_data_rows
    for idx, line in enumerate(lines):
        if idx in data_indices and idx > keep_until:
            continue
        trimmed.append(line)
        if idx == keep_until:
            trimmed.append(f"…（移动端仅展示前 {max_data_rows} 行，其余 {omitted} 行已折叠）")
    return "\n".join(trimmed), data_count


def format_mobile_answer(
    raw_answer: str,
    *,
    max_secondary_rows: int = 5,
    collapse_single_row_appendix: bool = True,
) -> str:
    """Optimize verbose agent Markdown into crisp, 1-screen mobile IM readability.

    Rules:
    1. Strip internal telemetry tags (`[trace=...]`).
    2. Split appendix sections by `### ` headers cleanly.
    3. Collapse redundant 1-row scalar SQL appendix sections when a primary conclusion already exists.
    4. Cap secondary table sections at `max_secondary_rows` rows so mobile chats never flood.
    """
    cleaned = _INTERNAL_META_RE.sub("", raw_answer).strip()
    if not cleaned:
        return "暂无可展示结果。"

    sections = [s.strip() for s in re.split(r"(?=^### )", cleaned, flags=re.MULTILINE) if s.strip()]
    if len(sections) <= 1:
        trimmed, _ = _cap_markdown_table(cleaned, max_secondary_rows)
        return trimmed

    out: list[str] = [sections[0]]
    table_seen = 0
    for sec in sections[1:]:
        trimmed, data_rows = _cap_markdown_table(sec, max_secondary_rows)
        if collapse_single_row_appendix and data_rows == 1 and out[0]:
            continue
        table_seen += 1
        out.append(trimmed)

    return "\n\n".join(out)
