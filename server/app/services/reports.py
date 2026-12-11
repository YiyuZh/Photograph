"""报告结构：Prompt 要求的输出格式、回填结果的解析、报告导出。

解析顺序：先找回答末尾的 JSON（用 json_repair 容错），找不到再按 Markdown 标题拆分。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import json_repair
from markdown_it import MarkdownIt

from zhishe_contract import TaskType


@dataclass(frozen=True)
class SectionSpec:
    key: str
    title: str
    aliases: tuple[str, ...]
    kind: str  # text / tags / list / suggestions / color / segments


SECTIONS: dict[TaskType, list[SectionSpec]] = {
    TaskType.REFERENCE: [
        SectionSpec("summary", "总体结论", ("总体结论", "总体风格判断", "总体判断", "总结", "结论", "概述"), "text"),
        SectionSpec("style_tags", "风格标签", ("风格标签", "标签"), "tags"),
        SectionSpec("color", "调色推测", ("调色推测", "调色", "色彩", "颜色"), "color"),
        SectionSpec("structure", "剪辑结构分析", ("剪辑结构", "结构分析", "节奏", "剪辑"), "text"),
        SectionSpec("segments", "片段拆解", ("片段拆解", "分镜", "镜头拆解", "片段"), "segments"),
        SectionSpec("ai_hints", "疑似 AI 生成片段提示", ("AI 生成", "AI生成", "AI"), "list"),
        SectionSpec("reshoot", "仿拍方案", ("仿拍", "复刻", "拍摄方案", "拍摄建议"), "list"),
    ],
    TaskType.IMPROVE: [
        SectionSpec("summary", "总体判断", ("总体判断", "总体结论", "总结", "结论", "概述"), "text"),
        SectionSpec("must_fix", "必须改", ("必须改", "必须修改", "必改"), "suggestions"),
        SectionSpec("should_fix", "建议改", ("建议改", "建议修改"), "suggestions"),
        SectionSpec("optional", "可选优化", ("可选优化", "可选", "锦上添花"), "suggestions"),
        SectionSpec("color", "调色建议", ("调色建议", "调色", "色彩"), "list"),
        SectionSpec("editing", "剪辑建议", ("剪辑建议", "剪辑", "节奏"), "list"),
        SectionSpec("style", "风格提升建议", ("风格提升", "风格"), "list"),
    ],
}

FIELD_LABELS = {
    "problem": "问题",
    "reason": "原因",
    "fix": "怎么改",
    "expected": "改完的效果",
    "range": "时间段",
    "content": "画面内容",
    "purpose": "作用",
    "style": "风格判断",
    "reasons": "判断依据",
    "params": "参数建议",
    "lut": "LUT / 调色方向",
}

JSON_EXAMPLES: dict[TaskType, dict[str, Any]] = {
    TaskType.REFERENCE: {
        "summary": "一句话结论",
        "style_tags": ["标签1", "标签2"],
        "color": {"style": "可能的风格", "reasons": ["判断依据"], "params": ["色温/对比/高光/阴影/饱和度等参数建议"], "lut": "可选 LUT 或调色方向"},
        "structure": "剪辑结构与节奏分析",
        "segments": [{"range": "0:00-0:04", "content": "画面内容", "purpose": "在整体中的作用"}],
        "ai_hints": ["疑似 AI 生成的片段与理由，没有就写空数组"],
        "reshoot": ["仿拍需要准备的镜头和拍法"],
    },
    TaskType.IMPROVE: {
        "summary": "一句话总体判断",
        "must_fix": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "should_fix": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "optional": [{"problem": "问题", "reason": "原因", "fix": "怎么改", "expected": "改完的效果"}],
        "color": ["调色建议"],
        "editing": ["剪辑建议"],
        "style": ["风格提升建议"],
        "tags": ["概括这支视频的标签"],
    },
}


def output_format(task_type: TaskType) -> str:
    """要求模型按固定标题作答，并在最后附一段 JSON，方便回填时自动整理。"""
    headings = "\n".join(f"## {spec.title}" for spec in SECTIONS[task_type])
    example = json.dumps(JSON_EXAMPLES[task_type], ensure_ascii=False, indent=2)
    return (
        "请先用 Markdown 按下面的标题依次作答：\n\n"
        f"{headings}\n\n"
        "全部写完后，在回答最后用一个 ```json 代码块把同样的内容整理成下面的结构（字段名保持英文，内容用中文）：\n\n"
        f"```json\n{example}\n```"
    )


# ---------- 解析 ----------

_md = MarkdownIt("commonmark")
_FENCE = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.DOTALL)
_NUMBERING = re.compile(r"^[\s#>*_`]*(?:第?[0-9一二三四五六七八九十]+[、.．)）:：章节部分]?)?\s*")


def _normalize(heading: str) -> str:
    return re.sub(r"[\s*_`：:（）()【】\[\]]", "", _NUMBERING.sub("", heading))


def _match_section(heading: str, specs: list[SectionSpec]) -> SectionSpec | None:
    normalized = _normalize(heading).lower()
    for spec in specs:  # 先找完整标题，再找别名
        if _normalize(spec.title).lower() in normalized:
            return spec
    for spec in specs:
        if any(_normalize(alias).lower() in normalized for alias in spec.aliases):
            return spec
    return None


def _json_payload(text: str) -> dict[str, Any] | None:
    blocks = _FENCE.findall(text) or [text]
    for block in reversed(blocks):
        try:
            data = json_repair.loads(block)
        except Exception:  # noqa: BLE001 - json_repair 对极端输入会抛各种异常
            continue
        if isinstance(data, dict) and data:
            return data
    return None


def _strip_json_block(text: str) -> str:
    matches = list(_FENCE.finditer(text))
    return (text[: matches[-1].start()] + text[matches[-1].end() :]).strip() if matches else text


def _exact_names(specs: list[SectionSpec]) -> set[str]:
    return {_normalize(name) for spec in specs for name in (spec.title, *spec.aliases)}


_INLINE_BOLD = re.compile(r"\*\*(.{1,24}?)\*\*\s*[：:]\s*(.+)")


def _pseudo_heading(content: str, specs: list[SectionSpec]) -> tuple[SectionSpec, str] | None:
    """很多模型用“**必须改**”“**风格标签**：夜景、街拍”或单独一行“1. 总体判断”代替标题。

    返回 (段落, 同一行里标题后面的内容)。
    """
    content = content.strip()
    bold = re.fullmatch(r"\*\*(.{1,24}?)\*\*[：:]?", content)
    if bold:
        spec = _match_section(bold.group(1), specs)
        return (spec, "") if spec else None
    inline = _INLINE_BOLD.fullmatch(content)
    if inline and _normalize(inline.group(1)) in _exact_names(specs):
        return _match_section(inline.group(1), specs), inline.group(2).strip()
    bare = content.rstrip("：:")
    if len(bare) <= 16 and _normalize(bare) in _exact_names(specs):
        return _match_section(bare, specs), ""
    return None


def _heading_sections(text: str, specs: list[SectionSpec]) -> dict[str, str]:
    lines = text.splitlines()
    tokens = _md.parse(text)
    headings: list[tuple[int, int, SectionSpec | None, str]] = []
    for index, token in enumerate(tokens):
        if not token.map:
            continue
        if token.type == "heading_open":
            headings.append((token.map[0], token.map[1], _match_section(tokens[index + 1].content, specs), ""))
        elif token.type == "paragraph_open" and token.map[1] - token.map[0] == 1:
            found = _pseudo_heading(tokens[index + 1].content, specs)
            if found is not None:
                headings.append((token.map[0], token.map[1], *found))
    sections: dict[str, str] = {}
    for position, (start, end, spec, inline) in enumerate(headings):
        if spec is None:
            continue
        stop = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        body = "\n".join([inline, *lines[end:stop]]).strip()
        if body:
            sections[spec.key] = (sections.get(spec.key, "") + "\n\n" + body).strip()
    return sections


def _tags_from_text(text: str) -> list[str]:
    items = re.findall(r"^\s*[-*+]\s*(.+)$", text, re.MULTILINE) or re.split(r"[,，、/|｜\n]+", text)
    tags = []
    for item in items:
        tag = re.sub(r"[#*`\[\]]", "", item).strip().strip("。.")
        if tag and len(tag) <= 16 and tag not in tags:
            tags.append(tag)
    return tags[:12]


def detect_type(text: str, data: dict[str, Any] | None) -> TaskType | None:
    scores = {}
    for task_type, specs in SECTIONS.items():
        keys = {spec.key for spec in specs} - {"summary", "color"}
        if data:
            scores[task_type] = len(keys & set(data))
        else:
            scores[task_type] = sum(any(alias in text for alias in spec.aliases) for spec in specs if spec.key in keys)
    best = max(scores, key=scores.get)
    others = [score for task_type, score in scores.items() if task_type != best]
    return best if scores[best] > max(others, default=0) else None


def parse_result(text: str, task_type: TaskType) -> dict[str, Any]:
    """返回 {"method", "sections", "tags", "detected_type", "markdown"}。"""
    specs = SECTIONS[task_type]
    keys = {spec.key for spec in specs}
    data = _json_payload(text)
    if data is not None and len(keys & set(data)) >= 2:
        sections = {key: data[key] for key in keys if data.get(key) not in (None, "", [], {})}
        method = "json"
        markdown = _strip_json_block(text)
    else:
        markdown = text.strip()
        sections = _heading_sections(markdown, specs)
        method = "headings" if sections else "raw"
        data = None
    tags_source = sections.get("style_tags") if task_type is TaskType.REFERENCE else (data or {}).get("tags")
    if isinstance(tags_source, str):
        tags = _tags_from_text(tags_source)
    else:
        tags = [str(tag).strip() for tag in tags_source or [] if str(tag).strip()][:12]
    detected = detect_type(text, data if method == "json" else None)
    return {
        "method": method,
        "sections": sections,
        "tags": tags,
        "detected_type": detected.value if detected else None,
        "markdown": markdown,
    }


# ---------- 导出 ----------


def _value_markdown(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        lines = []
        for item in value:
            if isinstance(item, dict):
                parts = [f"**{FIELD_LABELS.get(k, k)}**：{_inline(v)}" for k, v in item.items() if v not in (None, "", [])]
                lines.append("- " + "；".join(parts))
            else:
                lines.append(f"- {_inline(item)}")
        return "\n".join(lines)
    if isinstance(value, dict):
        return "\n".join(f"- **{FIELD_LABELS.get(k, k)}**：{_inline(v)}" for k, v in value.items() if v not in (None, "", []))
    return str(value)


def _inline(value: Any) -> str:
    if isinstance(value, list):
        return "、".join(_inline(item) for item in value)
    if isinstance(value, dict):
        return "；".join(f"{FIELD_LABELS.get(k, k)}：{_inline(v)}" for k, v in value.items())
    return str(value).strip()


def section_markdown(task_type: TaskType, structured: dict[str, Any]) -> list[tuple[SectionSpec, str]]:
    sections = structured.get("sections", {})
    return [(spec, _value_markdown(sections[spec.key])) for spec in SECTIONS[task_type] if spec.key in sections]


def export_markdown(title: str, task_type: TaskType, tags: list[str], structured: dict[str, Any], header_lines: list[str]) -> str:
    lines = [f"# {title}", "", f"类型：{task_type.label}"]
    if tags:
        lines.append("标签：" + "、".join(tags))
    lines += ["", *header_lines, ""]
    rendered = section_markdown(task_type, structured)
    if rendered:
        for spec, body in rendered:
            lines += [f"## {spec.title}", "", body, ""]
    else:
        lines += [structured.get("markdown", ""), ""]
    return "\n".join(lines).rstrip() + "\n"
